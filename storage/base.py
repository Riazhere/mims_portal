"""All the rules about classes, students, attendance and marks.

This file does not know about Excel. A class is a plain Python dictionary:

    {"id": "anatomy-1a2b", "name": "Anatomy",
     "students":    [{"id": "...", "roll": "1", "name": "Ali"}],
     "attendance":  {"2026-01-31": {student_id: "Present"}},
     "assessments": [{"id": "...", "type": "Quiz", "title": "Quiz 1", "total": 10.0}],
     "marks":       {assessment_id: {student_id: 8.0}}}

To switch to SQLite, write a subclass that provides the five methods marked
"STORAGE SPECIFIC" at the bottom. Nothing else in the app has to change.
"""
import math
import re
import threading
import uuid
from contextlib import contextmanager
from datetime import date

STATUSES = ("Present", "Absent", "Leave")
ASSESSMENT_TYPES = ("Quiz", "Assignment", "Midterm")


class StorageError(Exception):
    """An error with a message that is safe to show to the user."""


def clean_text(value, label, limit=80):
    """Trim spaces, remove invisible characters and refuse empty text."""
    text = "".join(ch for ch in str(value or "") if ch.isprintable() or ch.isspace())
    text = " ".join(text.split())
    if not text:
        raise StorageError(f"{label} cannot be empty.")
    if len(text) > limit:
        raise StorageError(f"{label} is too long (maximum {limit} characters).")
    return text


def to_number(value, label):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise StorageError(f"{label} must be a number.") from None
    if not math.isfinite(number) or number < 0 or number > 10000:
        raise StorageError(f"{label} must be between 0 and 10000.")
    return number


def check_date(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise StorageError("Please choose a valid date.") from None


def roll_order(student):
    """Sort roll numbers naturally: 2 comes before 10."""
    parts = re.split(r"(\d+)", student["roll"].casefold())
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in parts]


def attendance_summary(c, student_id):
    """Summarize attendance against the class-wide set of saved sessions."""
    history = [(day, rec[student_id]) for day, rec in sorted(c["attendance"].items(), reverse=True)
               if student_id in rec]
    counts = {status: sum(1 for _, s in history if s == status) for status in STATUSES}
    total = len(c["attendance"])
    percent = round(counts["Present"] * 100 / total, 1) if total else None
    return {"total": total, "marked": len(history), "unmarked": total - len(history),
            "percent": percent, "history": history, **counts}


class PortalStorage:
    def __init__(self):
        # Only one change at a time, so two clicks cannot overwrite each other.
        self.lock = threading.RLock()

    @contextmanager
    def editing(self, class_id):
        """Load a class, let the caller change it, then save it automatically."""
        with self.lock:
            c = self.get_class(class_id)
            yield c
            self.save_class(c)       # skipped if an error was raised above

    # ------------------------------------------------------------ classes
    def list_classes(self):
        classes = []
        for class_id in self.class_ids():
            try:
                classes.append(self.get_class(class_id))
            except StorageError:
                pass                 # reported through self.broken_files
        return sorted(classes, key=lambda c: c["name"].casefold())

    def _check_class_name(self, name, ignore_id=None):
        name = clean_text(name, "Class name", 60)
        if any(c["name"].casefold() == name.casefold() and c["id"] != ignore_id
               for c in self.list_classes()):
            raise StorageError("A class with that name already exists.")
        return name

    def create_class(self, name):
        with self.lock:
            name = self._check_class_name(name)
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30] or "class"
            class_id = f"{slug}-{uuid.uuid4().hex[:6]}"
            self.save_class({"id": class_id, "name": name, "students": [],
                             "attendance": {}, "assessments": [], "marks": {}})
            return class_id

    def rename_class(self, class_id, name):
        with self.editing(class_id) as c:
            c["name"] = self._check_class_name(name, ignore_id=class_id)

    # ------------------------------------------------------------ students
    @staticmethod
    def _check_student(c, roll, name, ignore_id=None):
        roll = clean_text(roll, "Roll number", 30)
        name = clean_text(name, f"Name (roll {roll})")
        if any(s["roll"].casefold() == roll.casefold() and s["id"] != ignore_id
               for s in c["students"]):
            raise StorageError(f"Roll number {roll} is already used in this class.")
        return roll, name

    def add_students(self, class_id, rows):
        """rows = [(roll, name), ...]. If one row is wrong, nothing is added."""
        if not rows:
            raise StorageError("There was nothing to add.")
        with self.editing(class_id) as c:
            for roll, name in rows:
                roll, name = self._check_student(c, roll, name)
                c["students"].append({"id": uuid.uuid4().hex[:10], "roll": roll, "name": name})
        return len(rows)

    def update_student(self, class_id, student_id, roll, name):
        with self.editing(class_id) as c:
            roll, name = self._check_student(c, roll, name, ignore_id=student_id)
            for s in c["students"]:
                if s["id"] == student_id:
                    s.update(roll=roll, name=name)

    def remove_student(self, class_id, student_id):
        with self.editing(class_id) as c:
            c["students"] = [s for s in c["students"] if s["id"] != student_id]
            for record in list(c["attendance"].values()) + list(c["marks"].values()):
                record.pop(student_id, None)
            c["attendance"] = {d: r for d, r in c["attendance"].items() if r}

    # ------------------------------------------------------------ attendance
    def save_attendance(self, class_id, day, statuses):
        """statuses = {student_id: "Present"/"Absent"/"Leave" or None}."""
        day = check_date(day)
        with self.editing(class_id) as c:
            known = {s["id"] for s in c["students"]}
            record = {sid: st for sid, st in statuses.items() if sid in known and st in STATUSES}
            if not record:
                raise StorageError("Nothing was marked, so nothing was saved.")
            c["attendance"][day] = record
        return len(record)

    def delete_attendance(self, class_id, day):
        with self.editing(class_id) as c:
            if c["attendance"].pop(day, None) is None:
                raise StorageError("There is no attendance saved for that date.")

    # ------------------------------------------------------------ marks
    @staticmethod
    def _find_assessment(c, assessment_id):
        for a in c["assessments"]:
            if a["id"] == assessment_id:
                return a
        raise StorageError("That test no longer exists.")

    @staticmethod
    def _check_assessment(c, kind, title, total, ignore_id=None):
        title = clean_text(title, "Title", 60)
        total = to_number(total, "Total marks")
        if total <= 0:
            raise StorageError("Total marks must be more than 0.")
        if any(a["type"] == kind and a["title"].casefold() == title.casefold()
               and a["id"] != ignore_id for a in c["assessments"]):
            raise StorageError(f"A {kind.lower()} called '{title}' already exists.")
        return title, total

    def add_assessment(self, class_id, kind, title, total):
        if kind not in ASSESSMENT_TYPES:
            raise StorageError("Choose Quiz, Assignment or Midterm.")
        with self.editing(class_id) as c:
            title, total = self._check_assessment(c, kind, title, total)
            new_id = uuid.uuid4().hex[:10]
            c["assessments"].append({"id": new_id, "type": kind, "title": title, "total": total})
        return new_id

    def save_marks(self, class_id, assessment_id, title, total, obtained):
        """obtained = {student_id: text}. An empty box means 'not entered'."""
        with self.editing(class_id) as c:
            a = self._find_assessment(c, assessment_id)
            title, total = self._check_assessment(c, a["type"], title, total, ignore_id=a["id"])
            marks = {}
            for s in c["students"]:
                text = str(obtained.get(s["id"], "")).strip()
                if not text:
                    continue
                value = to_number(text, f"Marks of {s['name']}")
                if value > total:
                    raise StorageError(f"Marks of {s['name']} are more than the total ({total:g}).")
                marks[s["id"]] = value
            a.update(title=title, total=total)
            c["marks"][assessment_id] = marks

    def delete_assessment(self, class_id, assessment_id):
        with self.editing(class_id) as c:
            a = self._find_assessment(c, assessment_id)
            c["assessments"].remove(a)
            c["marks"].pop(assessment_id, None)

    # ------------------------------------------------------------ import from Excel
    def import_records(self, class_id, plan, today, save=False):
        """Merge a plan made by importer.py into a class.

        With save=False it only reports what WOULD happen. Nothing is saved if
        there is even one problem. Empty cells never erase existing data.
        """
        problems = list(plan["problems"])
        report = {"new": [], "matched": 0, "attendance": 0, "marks": 0, "changed": 0,
                  "problems": problems}

        def attempt(function, *args, where=""):
            try:
                return function(*args)
            except StorageError as error:
                problems.append(f"{where}{error}")

        with self.lock:
            c = self.get_class(class_id)
            by_roll = {s["roll"].casefold(): s for s in c["students"]}
            taken = set(by_roll) | {s["roll"].casefold() for s in plan["students"]}
            ids, seen, next_roll = {}, set(), 1

            for key, row in enumerate(plan["students"]):
                where = f"Row {row['row']}: "
                name = attempt(clean_text, row["name"], "Name", where=where)
                if name is None:
                    continue
                student = None
                if row["roll"]:
                    student = by_roll.get(row["roll"].casefold())
                    if student and student["name"].casefold() != name.casefold():
                        problems.append(f"{where}roll {row['roll']} already belongs to "
                                        f"{student['name']}, not {name}.")
                        continue
                else:        # no roll number: match by name, else give the next number
                    same = [s for s in c["students"] if s["name"].casefold() == name.casefold()]
                    if len(same) > 1:
                        problems.append(f"{where}two students are called {name}. Add Roll No.")
                        continue
                    student = same[0] if same else None

                if student is None:
                    roll = row["roll"]
                    if not roll:
                        while str(next_roll) in taken:
                            next_roll += 1
                        roll = str(next_roll)
                        taken.add(roll)
                    checked = attempt(self._check_student, c, roll, name, where=where)
                    if not checked:
                        continue
                    student = {"id": uuid.uuid4().hex[:10], "roll": checked[0], "name": checked[1]}
                    c["students"].append(student)
                    by_roll[student["roll"].casefold()] = student
                    report["new"].append(f"{student['roll']} - {student['name']}")
                else:
                    report["matched"] += 1

                if student["id"] in seen:
                    problems.append(f"{where}{name} appears more than once in the sheet.")
                seen.add(student["id"])
                ids[key] = student["id"]

                for day, status in row["attendance"].items():
                    if attempt(check_date, day, where=where) is None:
                        continue
                    if day > today:
                        problems.append(f"{where}{day} is a future date.")
                        continue
                    old = c["attendance"].setdefault(day, {}).get(student["id"])
                    report["changed"] += old is not None and old != status
                    c["attendance"][day][student["id"]] = status
                    report["attendance"] += 1

            used_tests = set()
            for test in plan["tests"]:
                where = f"Column {test['letter']}: "
                title = attempt(clean_text, test["title"], "Title", 60, where=where)
                total = attempt(to_number, test["total"], "Total marks", where=where)
                if title is None or total is None:
                    continue
                if total <= 0:
                    problems.append(f"{where}total marks must be more than 0.")
                    continue
                if (test["type"], title.casefold()) in used_tests:
                    problems.append(f"{where}'{title}' is used for two columns.")
                    continue
                used_tests.add((test["type"], title.casefold()))

                a = next((a for a in c["assessments"] if a["type"] == test["type"]
                          and a["title"].casefold() == title.casefold()), None)
                if a is None:
                    a = {"id": uuid.uuid4().hex[:10], "type": test["type"],
                         "title": title, "total": total}
                    c["assessments"].append(a)
                marks = c["marks"].setdefault(a["id"], {})
                a["total"] = total
                for key, text in test["marks"].items():
                    if key not in ids:
                        continue
                    cell = f"Cell {test['letter']}{plan['students'][key]['row']}: "
                    value = attempt(to_number, text, "Marks", where=cell)
                    if value is None:
                        continue
                    old = marks.get(ids[key])
                    report["changed"] += old is not None and old != value
                    marks[ids[key]] = value
                    report["marks"] += 1
                if any(value > total for value in marks.values()):
                    problems.append(f"{where}some marks are more than the total ({total:g}).")

            if save and not problems:
                self.save_class(c)
        return report

    # ------------------------------------------------------------ student search
    def search_students(self, query, class_id="", roll=""):
        """Find students by part of their name. Returns ready-to-show cards."""
        words = query.casefold().split()
        results = []
        for c in self.list_classes():
            if class_id and c["id"] != class_id:
                continue
            for s in c["students"]:
                if not all(w in s["name"].casefold() for w in words):
                    continue
                if roll and s["roll"].casefold() != roll.casefold():
                    continue
                marks = {kind: [(a["title"], c["marks"].get(a["id"], {}).get(s["id"]), a["total"])
                                for a in c["assessments"] if a["type"] == kind]
                         for kind in ASSESSMENT_TYPES}
                results.append({"class_name": c["name"], "student": s, "marks": marks,
                                "attendance": attendance_summary(c, s["id"])})
        return results

    # ------------------------------------------------------------ STORAGE SPECIFIC
    broken_files = ()

    def class_ids(self):
        raise NotImplementedError

    def get_class(self, class_id):
        raise NotImplementedError

    def save_class(self, c):
        raise NotImplementedError

    def delete_class(self, class_id):
        raise NotImplementedError

    def export_class(self, class_id):
        """Return (file name, bytes) of an Excel copy of one class."""
        raise NotImplementedError

    def export_all(self):
        """Return the bytes of a zip holding every class."""
        raise NotImplementedError
