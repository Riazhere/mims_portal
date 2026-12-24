import sqlite3
import unittest
from pathlib import Path

from flask import url_for

from accounts import InstructorAccounts
from app import create_app
from config import load_config
from scripts.export_excel_to_d1 import statements_for_class
from storage.d1_imports import (
    IMPORT_CHUNK_CHARS,
    deserialize_import,
    serialize_import,
)
from storage.d1_storage import D1Storage


class D1StorageTest(unittest.TestCase):
    def setUp(self):
        self.class_id = "anatomy-123abc"
        self.record = {
            "id": self.class_id,
            "name": "O'Connor's class",
            "students": [{"id": "student-1", "roll": "1", "name": "Ayesha O'Neil"}],
            "attendance": {"2026-01-02": {"student-1": "Present"}},
            "assessments": [{"id": "quiz-1", "type": "Quiz", "title": "Quiz 1", "total": 10.0}],
            "marks": {"quiz-1": {"student-1": 8.0}},
        }
        self.storage = D1Storage([(self.class_id, self.record, 4)])

    def test_mutations_are_staged_and_mark_committed_advances_version(self):
        self.storage.save_attendance(self.class_id, "2026-01-03", {"student-1": "Absent"})

        change = self.storage.pending_changes()[0]
        self.assertEqual(change["version"], 4)
        self.assertEqual(change["previous"]["attendance"], self.record["attendance"])
        self.assertEqual(change["data"]["attendance"]["2026-01-03"]["student-1"], "Absent")

        self.storage.mark_committed(self.class_id)
        self.assertEqual(self.storage.pending_changes(), [])
        self.storage.rename_class(self.class_id, "Renamed")
        self.assertEqual(self.storage.pending_changes()[0]["version"], 5)

    def test_deleting_a_class_keeps_its_previous_snapshot_for_backup(self):
        self.storage.delete_class(self.class_id)
        change = self.storage.pending_changes()[0]
        self.assertTrue(change["deleted"])
        self.assertEqual(change["previous"]["id"], self.class_id)

    def test_excel_exports_are_generated_from_d1_snapshot(self):
        filename, workbook_bytes = self.storage.export_class(self.class_id)
        self.assertEqual(filename, f"{self.class_id}.xlsx")
        self.assertGreater(len(workbook_bytes), 0)

        archive = self.storage.export_all([{
            "id": "instructor-1",
            "username": "Instructor",
            "password_hash": "hash",
            "class_ids": [self.class_id],
            "active": True,
            "auth_version": 0,
        }])
        self.assertIn(self.class_id.encode(), archive)
        self.assertIn(b"instructors.json", archive)

    def test_guarded_insert_sql_respects_request_token_and_bind_limit(self):
        schema = Path("migrations/0001_initial.sql").read_text(encoding="utf-8")
        db = sqlite3.connect(":memory:")
        db.executescript(schema)
        db.execute(
            "INSERT INTO classes (id, name, version, write_token) VALUES (?, ?, 1, ?)",
            (self.class_id, self.record["name"], "active-token"),
        )
        rows = [
            (self.class_id, f"student-{index}", str(index), f"Student {index}")
            for index in range(25)
        ]

        statements = list(D1Storage.guarded_insert_statements(
            "students", ("class_id", "id", "roll", "name"), rows,
            self.class_id, "active-token",
        ))
        self.assertEqual(len(statements), 2)
        self.assertLessEqual(max(len(bindings) for _, bindings in statements), 100)
        for sql, bindings in statements:
            db.execute(sql, bindings)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM students").fetchone()[0], 25)

        stale = list(D1Storage.guarded_insert_statements(
            "students", ("class_id", "id", "roll", "name"),
            [(self.class_id, "stale-student", "99", "Stale")],
            self.class_id, "stale-token",
        ))
        db.execute(*stale[0])
        self.assertEqual(db.execute("SELECT COUNT(*) FROM students").fetchone()[0], 25)

    def test_local_excel_migration_sql_preserves_quoted_text(self):
        db = sqlite3.connect(":memory:")
        db.executescript(Path("migrations/0001_initial.sql").read_text(encoding="utf-8"))
        db.executescript("\n".join(statements_for_class(self.record)))

        stored = db.execute("SELECT name FROM students").fetchone()[0]
        self.assertEqual(stored, "Ayesha O'Neil")
        self.assertEqual(db.execute("SELECT name FROM classes").fetchone()[0],
                         "O'Connor's class")


class D1PendingImportTest(unittest.TestCase):
    def test_large_unicode_import_round_trips_in_d1_sized_chunks(self):
        payload = {
            "created_at": 1.0,
            "sheets": {
                "Attendance 💜": [["student", "name"], ["1", "é" * IMPORT_CHUNK_CHARS]]
            },
        }

        chunks = serialize_import(payload)

        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(
            len(chunk.encode("utf-8")) <= IMPORT_CHUNK_CHARS for chunk in chunks
        ))
        self.assertEqual(deserialize_import(chunks), payload)

    def test_migration_creates_expiring_import_chunk_table(self):
        db = sqlite3.connect(":memory:")
        db.executescript(Path("migrations/0001_initial.sql").read_text(encoding="utf-8"))
        db.executescript(Path("migrations/0002_pending_import_chunks.sql").read_text(
            encoding="utf-8"))

        db.execute(
            "INSERT INTO pending_import_chunks (token, chunk_index, payload, created_at) "
            "VALUES (?, ?, ?, ?)",
            ("a" * 32, 0, '{"created_at":1,"sheets":{}}', 1.0),
        )
        self.assertEqual(
            db.execute("SELECT COUNT(*) FROM pending_import_chunks").fetchone()[0],
            1,
        )


class CloudflareConfigTest(unittest.TestCase):
    def test_worker_hash_avoids_needing_plaintext_password(self):
        settings = load_config({
            "ADMIN_PASSWORD_HASH": "scrypt:configured-hash",
            "SECRET_KEY": "s" * 32,
        })
        self.assertEqual(settings["ADMIN_PASSWORD_HASH"], "scrypt:configured-hash")

    def test_password_and_session_key_remain_required(self):
        with self.assertRaises(RuntimeError):
            load_config({"SECRET_KEY": "s" * 32})
        with self.assertRaises(RuntimeError):
            load_config({"ADMIN_PASSWORD": "long-enough-password", "SECRET_KEY": "short"})

    def test_worker_static_urls_match_the_assets_directory(self):
        app = create_app(
            {"CLOUDFLARE_WORKERS": True},
            storage=object(),
            accounts=InstructorAccounts(records=[]),
            environment={
                "ADMIN_PASSWORD_HASH": "scrypt:configured-hash",
                "SECRET_KEY": "s" * 32,
            },
        )
        with app.test_request_context():
            self.assertEqual(url_for("static", filename="css/style.css"), "/css/style.css")


class InMemoryInstructorAccountsTest(unittest.TestCase):
    def test_memory_backend_tracks_changes_without_writing_a_file(self):
        accounts = InstructorAccounts(records=[])
        account = accounts.create(
            "Instructor One", "A-long-instructor-password-123", ["anatomy-123abc"])
        self.assertTrue(accounts.dirty)
        self.assertEqual(accounts.backup_records()[0]["id"], account["id"])

        accounts.mark_committed()
        accounts.update(account["id"], ["anatomy-123abc"], False)
        self.assertTrue(accounts.dirty)
        self.assertFalse(accounts.list()[0]["active"])


if __name__ == "__main__":
    unittest.main()
