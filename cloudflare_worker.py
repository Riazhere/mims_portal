"""Cloudflare Python Worker entry point for the Flask portal."""
import json
import logging
import re
import secrets
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

from js import Object
from pyodide.ffi import to_js
from workers import Response, WorkerEntrypoint, wsgi

from accounts import InstructorAccounts
from app import create_app
from storage.d1_storage import D1Storage
from storage import StorageError

logger = logging.getLogger(__name__)
IMPORT_TOKEN_PATH = re.compile(r"^/admin/class/[a-z0-9-]{1,60}/import/([0-9a-f]{32})$")
UPLOAD_TTL_SECONDS = 24 * 60 * 60
CLASS_VERSION_LIMIT = 50
BACKUP_LIMIT = 30


class WorkerConfigurationError(RuntimeError):
    """A required Cloudflare binding or secret is missing or invalid."""


class ConcurrentUpdateError(RuntimeError):
    """D1 rejected a stale write because another request changed the record."""


class RequestPersistence:
    """Collects file operations while the synchronous Flask app handles a request."""

    def __init__(self):
        self.pending_imports = {}
        self.imports_to_save = set()
        self.deleted_imports = set()
        self.backup = None

    def save_upload(self, token, sheets):
        self.pending_imports[token] = {"created_at": time.time(), "sheets": sheets}
        self.imports_to_save.add(token)
        self.deleted_imports.discard(token)

    def load_upload(self, token):
        value = self.pending_imports.get(token)
        if not value or time.time() - value["created_at"] > UPLOAD_TTL_SECONDS:
            self.delete_upload(token)
            raise StorageError("The upload has expired. Please choose the file again.")
        return value["sheets"]

    def delete_upload(self, token):
        self.pending_imports.pop(token, None)
        self.imports_to_save.discard(token)
        self.deleted_imports.add(token)

    def save_backup(self, filename, content):
        self.backup = (filename, content)


def _js_object(values):
    return to_js(values, dict_converter=Object.fromEntries)


def _binding_text(env, name, default=""):
    value = getattr(env, name, default)
    return "" if value is None else str(value)


def _changes(result):
    return int(result.meta.changes)


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        try:
            environment = self._settings()
            storage, accounts = await self._load_state()
            request_state = RequestPersistence()
            await self._load_pending_import(request, request_state)

            app = create_app(
                {
                    "CLOUDFLARE_WORKERS": True,
                    "PRODUCTION": True,
                    "DATA_DIR": "Cloudflare D1 and R2",
                },
                storage=storage,
                accounts=accounts,
                environment=environment,
            )
            app.extensions["cloudflare_request"] = request_state
            response = await wsgi.fetch(app, request, self.env)
            await self._commit(storage, accounts, request_state)
            return response
        except WorkerConfigurationError as error:
            logger.error("Cloudflare portal configuration error: %s", error)
            return Response("The portal is not configured. Check its Worker secrets.", status=503)
        except ConcurrentUpdateError:
            return Response(
                "This record changed in another request. Reload the page and try again.",
                status=409,
            )
        except Exception:
            logger.exception("Cloudflare portal request or persistence failed.")
            return Response(
                "The request could not be saved or completed. Refresh before retrying.",
                status=503,
            )

    def _settings(self):
        values = {
            "ADMIN_USERNAME": _binding_text(self.env, "ADMIN_USERNAME", "Riaz Ijaz"),
            "ADMIN_PASSWORD_HASH": _binding_text(self.env, "ADMIN_PASSWORD_HASH"),
            "SECRET_KEY": _binding_text(self.env, "SECRET_KEY"),
            "APP_TIMEZONE": _binding_text(self.env, "APP_TIMEZONE", "Asia/Karachi"),
            "PRODUCTION": "true",
            "ATTENDANCE_RECOGNITION_PERCENT": _binding_text(
                self.env, "ATTENDANCE_RECOGNITION_PERCENT", "70"),
            "MARKS_RECOGNITION_PERCENT": _binding_text(
                self.env, "MARKS_RECOGNITION_PERCENT", "60"),
        }
        if not values["ADMIN_PASSWORD_HASH"]:
            raise WorkerConfigurationError("ADMIN_PASSWORD_HASH is missing.")
        if len(values["SECRET_KEY"]) < 32:
            raise WorkerConfigurationError("SECRET_KEY must contain at least 32 characters.")
        return values

    async def _load_state(self):
        db = self.env.DB
        class_result = await db.prepare(
            "SELECT id, name, version FROM classes"
        ).all()
        class_data = {}
        class_versions = {}
        for row in class_result.results:
            class_id = str(row.id)
            class_data[class_id] = {
                "id": class_id,
                "name": str(row.name),
                "students": [],
                "attendance": {},
                "assessments": [],
                "marks": {},
            }
            class_versions[class_id] = int(row.version)

        student_result = await db.prepare(
            "SELECT class_id, id, roll, name FROM students"
        ).all()
        for row in student_result.results:
            class_data[str(row.class_id)]["students"].append({
                "id": str(row.id),
                "roll": str(row.roll),
                "name": str(row.name),
            })

        attendance_result = await db.prepare(
            "SELECT class_id, day, student_id, status FROM attendance"
        ).all()
        for row in attendance_result.results:
            data = class_data[str(row.class_id)]
            data["attendance"].setdefault(str(row.day), {})[str(row.student_id)] = str(row.status)

        assessment_result = await db.prepare(
            "SELECT class_id, id, type, title, total FROM assessments"
        ).all()
        for row in assessment_result.results:
            class_id = str(row.class_id)
            class_data[class_id]["assessments"].append({
                "id": str(row.id),
                "type": str(row.type),
                "title": str(row.title),
                "total": float(row.total),
            })

        marks_result = await db.prepare(
            "SELECT class_id, assessment_id, student_id, obtained FROM marks"
        ).all()
        for row in marks_result.results:
            class_data[str(row.class_id)]["marks"].setdefault(
                str(row.assessment_id), {})[str(row.student_id)] = float(row.obtained)

        rows = [
            (class_id, data, class_versions[class_id])
            for class_id, data in class_data.items()
        ]
        setting_result = await db.prepare(
            "SELECT value, version FROM portal_settings WHERE name = ?"
        ).bind("instructors").all()
        setting_rows = list(setting_result.results)
        if setting_rows:
            instructor_data = json.loads(str(setting_rows[0].value))
            instructor_version = int(setting_rows[0].version)
        else:
            instructor_data = []
            instructor_version = None
        return D1Storage(rows), _D1InstructorAccounts(
            instructor_data, instructor_version)

    async def _load_pending_import(self, request, request_state):
        match = IMPORT_TOKEN_PATH.fullmatch(urlparse(request.url).path)
        if not match:
            return
        token = match.group(1)
        value = await self.env.R2.get(f"pending-imports/{token}.json")
        if value is None:
            return
        payload = json.loads(await value.text())
        if time.time() - float(payload["created_at"]) > UPLOAD_TTL_SECONDS:
            await self.env.R2.delete(f"pending-imports/{token}.json")
            return
        request_state.pending_imports[token] = payload

    async def _commit(self, storage, accounts, request_state):
        db, bucket = self.env.DB, self.env.R2
        changes = storage.pending_changes()

        for change in changes:
            if change["previous"] is not None:
                await self._save_class_version(bucket, change["id"], change["previous"])

        for change in changes:
            results = await db.batch(self._class_statements(db, change))
            if _changes(results[0]) != 1:
                raise ConcurrentUpdateError
            storage.mark_committed(change["id"])

        if accounts.dirty:
            value = json.dumps(accounts.backup_records(), separators=(",", ":"))
            if accounts.version is None:
                result = await db.prepare(
                    "INSERT INTO portal_settings (name, value, version) "
                    "VALUES ('instructors', ?, 1) ON CONFLICT(name) DO NOTHING"
                ).bind(value).run()
            else:
                result = await db.prepare(
                    "UPDATE portal_settings SET value = ?, version = version + 1, "
                    "updated_at = CURRENT_TIMESTAMP "
                    "WHERE name = 'instructors' AND version = ?"
                ).bind(value, accounts.version).run()
            if _changes(result) != 1:
                raise ConcurrentUpdateError
            accounts.version = 1 if accounts.version is None else accounts.version + 1
            accounts.mark_committed()

        for token in request_state.deleted_imports:
            await bucket.delete(f"pending-imports/{token}.json")
        for token in request_state.imports_to_save:
            payload = request_state.pending_imports[token]
            await bucket.put(f"pending-imports/{token}.json", json.dumps(payload))

        if request_state.backup:
            filename, content = request_state.backup
            await bucket.put(f"backups/{filename}", content)
            await self._trim_objects(bucket, "backups/", BACKUP_LIMIT)

    def _class_statements(self, db, change):
        class_id, version = change["id"], change["version"]
        token = secrets.token_hex(16)
        if change["deleted"]:
            return [db.prepare(
                "DELETE FROM classes WHERE id = ? AND version = ?"
            ).bind(class_id, version)]

        data = change["data"]
        if version is None:
            parent = db.prepare(
                "INSERT INTO classes (id, name, version, write_token) VALUES (?, ?, 1, ?) "
                "ON CONFLICT(id) DO NOTHING"
            ).bind(class_id, data["name"], token)
        else:
            parent = db.prepare(
                "UPDATE classes SET name = ?, version = version + 1, write_token = ?, "
                "updated_at = CURRENT_TIMESTAMP WHERE id = ? AND version = ?"
            ).bind(data["name"], token, class_id, version)

        statements = [parent]
        guard = (
            "EXISTS (SELECT 1 FROM classes WHERE id = ? AND write_token = ?)"
        )
        for table in ("marks", "attendance", "assessments", "students"):
            statements.append(db.prepare(
                f"DELETE FROM {table} WHERE class_id = ? AND {guard}"
            ).bind(class_id, class_id, token))

        statements.extend(self._insert_rows(
            db, "students", ("class_id", "id", "roll", "name"),
            [(class_id, s["id"], s["roll"], s["name"]) for s in data["students"]],
            class_id, token,
        ))
        statements.extend(self._insert_rows(
            db, "assessments", ("class_id", "id", "type", "title", "total"),
            [(class_id, a["id"], a["type"], a["title"], a["total"])
             for a in data["assessments"]],
            class_id, token,
        ))
        statements.extend(self._insert_rows(
            db, "attendance", ("class_id", "day", "student_id", "status"),
            [(class_id, day, student_id, status)
             for day, record in data["attendance"].items()
             for student_id, status in record.items()],
            class_id, token,
        ))
        statements.extend(self._insert_rows(
            db, "marks", ("class_id", "assessment_id", "student_id", "obtained"),
            [(class_id, assessment_id, student_id, value)
             for assessment_id, record in data["marks"].items()
             for student_id, value in record.items()],
            class_id, token,
        ))
        return statements

    @staticmethod
    def _insert_rows(db, table, columns, rows, class_id, token):
        return [
            db.prepare(sql).bind(*bindings)
            for sql, bindings in D1Storage.guarded_insert_statements(
                table, columns, rows, class_id, token)
        ]

    async def _save_class_version(self, bucket, class_id, data):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        prefix = f"versions/{class_id}/"
        await bucket.put(f"{prefix}{stamp}.json", json.dumps(data, separators=(",", ":")))
        await self._trim_objects(bucket, prefix, CLASS_VERSION_LIMIT)

    async def _trim_objects(self, bucket, prefix, limit):
        result = await bucket.list(_js_object({"prefix": prefix, "limit": 1000}))
        keys = sorted(str(item.key) for item in result.objects)
        for key in keys[:-limit]:
            await bucket.delete(key)

    async def scheduled(self, controller, env, ctx):
        result = await env.R2.list(_js_object({
            "prefix": "pending-imports/",
            "limit": 1000,
        }))
        now = time.time()
        for item in result.objects:
            if now - float(item.uploaded.getTime()) / 1000 > UPLOAD_TTL_SECONDS:
                await env.R2.delete(str(item.key))


class _D1InstructorAccounts(InstructorAccounts):
    def __init__(self, records, version):
        self.version = version
        super().__init__(records=records)
