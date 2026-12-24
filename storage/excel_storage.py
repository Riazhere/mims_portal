"""Keeps each class in its own Excel workbook: data/classes/<class id>.xlsx

Sheets: Summary (for humans), Info, Students, Attendance, Assessments, Marks.
The app reads all sheets except Summary, which is rebuilt on every save.
"""
import copy
import json
import logging
import os
import re
import shutil
import zipfile
from datetime import datetime
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from .base import PortalStorage, StorageError, attendance_summary, roll_order

VALID_ID = re.compile(r"^[a-z0-9-]{1,60}$")   # blocks tricks such as "../"


class ExcelStorage(PortalStorage):
    def __init__(self, data_dir):
        super().__init__()
        self._cache = {}   # class id -> (file version, data), so searches stay fast
        root = Path(data_dir)
        self.folder = root / "classes"
        self.backups = root / "backups"   # previous version of each workbook
        self.version_backups = self.backups / "versions"
        self.trash = root / "trash"       # deleted classes
        for path in (self.folder, self.backups, self.version_backups, self.trash):
            path.mkdir(parents=True, exist_ok=True)

    def _path(self, class_id):
        if not VALID_ID.match(class_id or ""):
            raise StorageError("Unknown class.")
        return self.folder / f"{class_id}.xlsx"

    def class_ids(self):
        ids, broken = [], []
        for path in self.folder.glob("*.xlsx"):
            if not VALID_ID.match(path.stem):
                continue                   # e.g. Excel's "~$" temporary files
            try:
                self.get_class(path.stem)
                ids.append(path.stem)
            except StorageError:
                broken.append(path.name)
        self.broken_files = broken
        return ids

    # ------------------------------------------------------------ reading
    def get_class(self, class_id):
        path = self._path(class_id)
        with self.lock:
            if not path.exists():
                raise StorageError("That class no longer exists.")
            try:
                # Re-read the workbook only if the file changed since last time.
                info = path.stat()
                version = (info.st_mtime_ns, info.st_size)
                if self._cache.get(class_id, (None, None))[0] != version:
                    # Read from memory so the file is never left open (Windows).
                    wb = load_workbook(BytesIO(path.read_bytes()), data_only=True)
                    self._cache[class_id] = (version, self._from_workbook(class_id, wb))
                # A copy, so unsaved edits can never change the cached data.
                return copy.deepcopy(self._cache[class_id][1])
            except Exception:
                logging.exception("Could not read %s", path)
                raise StorageError(f"Could not read {path.name}. Restore it from "
                                   "the data/backups folder.") from None

    @staticmethod
    def _from_workbook(class_id, wb):
        def rows(sheet):
            return wb[sheet].iter_rows(min_row=2, values_only=True)

        c = {"id": class_id, "name": str(wb["Info"]["B1"].value),
             "students": [], "attendance": {}, "assessments": [], "marks": {}}
        for sid, roll, name in rows("Students"):
            c["students"].append({"id": str(sid), "roll": str(roll), "name": str(name)})
        for day, sid, _roll, _name, status in rows("Attendance"):
            c["attendance"].setdefault(str(day), {})[str(sid)] = str(status)
        for aid, kind, title, total in rows("Assessments"):
            c["assessments"].append({"id": str(aid), "type": str(kind),
                                     "title": str(title), "total": float(total)})
        for aid, sid, _roll, _name, _title, obtained in rows("Marks"):
            c["marks"].setdefault(str(aid), {})[str(sid)] = float(obtained)
        c["students"].sort(key=roll_order)
        return c

    # ------------------------------------------------------------ writing
    @staticmethod
    def _add_sheet(wb, title, header, data):
        ws = wb.create_sheet(title)
        for row_number, row in enumerate([header, *data], start=1):
            for column, value in enumerate(row, start=1):
                cell = ws.cell(row=row_number, column=column, value=value)
                # Keep all text as text: a name starting "=" must not be a formula.
                if isinstance(value, str):
                    cell.data_type = "s"
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="54215F")
        for index in range(1, len(header) + 1):
            ws.column_dimensions[get_column_letter(index)].width = 18
        ws.freeze_panes = "A2"

    @classmethod
    def _to_workbook(cls, c):
        wb = Workbook()
        wb.remove(wb.active)
        students = sorted(c["students"], key=roll_order)
        by_id = {s["id"]: s for s in students}

        # Summary: one readable row per student.
        header = ["Roll No", "Name", "Classes", "Present", "Absent", "Leave", "Attendance %"]
        header += [f"{a['title']} ({a['type']}, /{a['total']:g})" for a in c["assessments"]]
        summary = []
        for s in students:
            att = attendance_summary(c, s["id"])
            summary.append([s["roll"], s["name"], att["total"], att["Present"], att["Absent"],
                            att["Leave"], att["percent"]]
                           + [c["marks"].get(a["id"], {}).get(s["id"]) for a in c["assessments"]])
        cls._add_sheet(wb, "Summary", header, summary)

        info = wb.create_sheet("Info")
        info.append(["Class name", c["name"]])
        info["B1"].data_type = "s"
        info.column_dimensions["A"].width = info.column_dimensions["B"].width = 25

        cls._add_sheet(wb, "Students", ["Student ID", "Roll No", "Name"],
                       [[s["id"], s["roll"], s["name"]] for s in students])
        cls._add_sheet(wb, "Attendance", ["Date", "Student ID", "Roll No", "Name", "Status"],
                       [[day, sid, by_id[sid]["roll"], by_id[sid]["name"], status]
                        for day, record in sorted(c["attendance"].items())
                        for sid, status in record.items() if sid in by_id])
        cls._add_sheet(wb, "Assessments", ["Test ID", "Type", "Title", "Total"],
                       [[a["id"], a["type"], a["title"], a["total"]] for a in c["assessments"]])
        cls._add_sheet(wb, "Marks",
                       ["Test ID", "Student ID", "Roll No", "Name", "Title", "Obtained"],
                       [[a["id"], sid, by_id[sid]["roll"], by_id[sid]["name"], a["title"], mark]
                        for a in c["assessments"]
                        for sid, mark in c["marks"].get(a["id"], {}).items() if sid in by_id])
        return wb

    def save_class(self, c):
        path = self._path(c["id"])
        temp = path.with_suffix(".tmp")
        with self.lock:
            try:
                self._to_workbook(c).save(temp)
                if path.exists():
                    version_folder = self.version_backups / path.stem
                    version_folder.mkdir(parents=True, exist_ok=True)
                    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                    shutil.copy2(path, version_folder / f"{stamp}.xlsx")
                    shutil.copy2(path, self.backups / path.name)
                    versions = sorted(version_folder.glob("*.xlsx"), reverse=True)
                    for old in versions[50:]:
                        old.unlink()
                os.replace(temp, path)   # swap in one step: no half-written files
                self._cache.pop(c["id"], None)
            except OSError:
                logging.exception("Could not save %s", path)
                temp.unlink(missing_ok=True)
                raise StorageError("NOT saved. Close the Excel file if it is open, "
                                   "then try again.") from None

    def delete_class(self, class_id):
        path = self._path(class_id)
        with self.lock:
            if not path.exists():
                raise StorageError("That class no longer exists.")
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            try:
                os.replace(path, self.trash / f"{class_id}_{stamp}.xlsx")
            except OSError:
                raise StorageError("Close the Excel file, then try again.") from None

    # ------------------------------------------------------------ downloads
    def export_class(self, class_id):
        with self.lock:
            self.get_class(class_id)     # makes sure it exists and is readable
            return f"{class_id}.xlsx", self._path(class_id).read_bytes()

    def export_all(self, instructor_records=None):
        buffer = BytesIO()
        with self.lock, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in self.folder.glob("*.xlsx"):
                if VALID_ID.match(path.stem):
                    archive.write(path, path.name)
            if instructor_records is None:
                accounts = self.folder.parent / "instructors.json"
                if accounts.exists():
                    archive.write(accounts, "instructors.json")
            elif instructor_records:
                archive.writestr("instructors.json", json.dumps(
                    {"instructors": instructor_records}, indent=2))
        return buffer.getvalue()
