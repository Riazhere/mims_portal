"""Request-local class state backed by Cloudflare D1 at the Worker boundary."""
import copy
import json
import zipfile
from io import BytesIO

from .base import PortalStorage, StorageError
from .excel_storage import ExcelStorage


class D1Storage(PortalStorage):
    """A synchronous PortalStorage snapshot; the Worker commits its changes to D1."""

    def __init__(self, rows):
        super().__init__()
        self._classes = {}
        self._versions = {}
        for class_id, data, version in rows:
            record = json.loads(data) if isinstance(data, str) else copy.deepcopy(data)
            if record.get("id") != class_id:
                raise ValueError("A D1 class record has a mismatched id.")
            self._classes[class_id] = record
            self._versions[class_id] = int(version)
        self._original = copy.deepcopy(self._classes)
        self._dirty = set()
        self._deleted = set()
        self.broken_files = ()

    def class_ids(self):
        return list(self._classes)

    def get_class(self, class_id):
        try:
            return copy.deepcopy(self._classes[class_id])
        except KeyError:
            raise StorageError("That class no longer exists.") from None

    def save_class(self, c):
        self._classes[c["id"]] = copy.deepcopy(c)
        self._dirty.add(c["id"])
        self._deleted.discard(c["id"])

    def delete_class(self, class_id):
        self.get_class(class_id)
        del self._classes[class_id]
        self._dirty.add(class_id)
        self._deleted.add(class_id)

    def pending_changes(self):
        return [
            {
                "id": class_id,
                "version": self._versions.get(class_id),
                "data": copy.deepcopy(self._classes.get(class_id)),
                "previous": copy.deepcopy(self._original.get(class_id)),
                "deleted": class_id in self._deleted,
            }
            for class_id in sorted(self._dirty)
        ]

    @staticmethod
    def guarded_insert_statements(table, columns, rows, class_id, token):
        """Build D1 inserts guarded by this request's successful class-version claim."""
        max_rows = (100 - 2) // len(columns)
        column_sql = ", ".join(columns)
        for start in range(0, len(rows), max_rows):
            chunk = rows[start:start + max_rows]
            values_sql = ", ".join(
                "(" + ", ".join("?" for _ in columns) + ")"
                for _ in chunk
            )
            sql = (
                f"WITH incoming({column_sql}) AS (VALUES {values_sql}) "
                f"INSERT INTO {table} ({column_sql}) "
                "SELECT * FROM incoming WHERE EXISTS "
                "(SELECT 1 FROM classes WHERE id = ? AND write_token = ?)"
            )
            bindings = [value for row in chunk for value in row]
            bindings.extend((class_id, token))
            yield sql, bindings

    def mark_committed(self, class_id):
        if class_id in self._deleted:
            self._classes.pop(class_id, None)
            self._versions.pop(class_id, None)
            self._original.pop(class_id, None)
        else:
            self._versions[class_id] = self._versions.get(class_id, 0) + 1
            self._original[class_id] = copy.deepcopy(self._classes[class_id])
        self._dirty.discard(class_id)
        self._deleted.discard(class_id)

    def export_class(self, class_id):
        c = self.get_class(class_id)
        buffer = BytesIO()
        ExcelStorage._to_workbook(c).save(buffer)
        return f"{class_id}.xlsx", buffer.getvalue()

    def export_all(self, instructor_records=None):
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for class_id in sorted(self._classes):
                filename, content = self.export_class(class_id)
                archive.writestr(filename, content)
            if instructor_records:
                archive.writestr("instructors.json", json.dumps(
                    {"instructors": instructor_records}, indent=2))
        return buffer.getvalue()
