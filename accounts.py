"""Persistent, hashed credentials and class assignments for additional instructors."""
import copy
import json
import os
import re
import secrets
import threading
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

from storage import StorageError

MIN_PASSWORD_LENGTH = 16


class InstructorAccounts:
    def __init__(self, data_dir=None, records=None):
        self.path = Path(data_dir) / "instructors.json" if data_dir is not None else None
        self._memory_records = copy.deepcopy(records or []) if self.path is None else None
        self.dirty = False
        self.lock = threading.RLock()
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._read()

    def _read(self):
        if self.path is None:
            return copy.deepcopy(self._memory_records)
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text("utf-8"))
            instructors = data["instructors"]
            if not isinstance(instructors, list):
                raise ValueError
            for instructor in instructors:
                if (not isinstance(instructor, dict)
                        or not re.fullmatch(r"[0-9a-f]{32}", instructor.get("id", ""))
                        or not isinstance(instructor.get("username"), str)
                        or not isinstance(instructor.get("class_ids"), list)
                        or not isinstance(instructor.get("password_hash"), str)
                        or not isinstance(instructor.get("active", True), bool)):
                    raise ValueError
                instructor.setdefault("auth_version", 0)
                if (not isinstance(instructor["auth_version"], int)
                        or isinstance(instructor["auth_version"], bool)
                        or instructor["auth_version"] < 0):
                    raise ValueError
            return instructors
        except (OSError, json.JSONDecodeError, KeyError, ValueError, TypeError):
            raise RuntimeError("The instructor account file is damaged. Restore it from a backup.") from None

    def _write(self, instructors):
        if self.path is None:
            self._memory_records = copy.deepcopy(instructors)
            self.dirty = True
            return
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps({"instructors": instructors}, indent=2), "utf-8")
            os.replace(temporary, self.path)
        except OSError:
            temporary.unlink(missing_ok=True)
            raise StorageError("Instructor account changes could not be saved.") from None

    def authenticate(self, username, password, fallback_hash):
        with self.lock:
            instructors = self._read()
            account = next((item for item in instructors
                            if item["username"].casefold() == username.casefold()), None)
            password_hash = account["password_hash"] if account else fallback_hash
            password_ok = check_password_hash(password_hash, password)
            if account and account.get("active", True) and password_ok:
                return {"id": account["id"], "username": account["username"],
                        "auth_version": account["auth_version"]}
            return None

    def create(self, username, password, class_ids):
        username = " ".join(username.split())
        if not 2 <= len(username) <= 60:
            raise StorageError("Instructor username must be 2 to 60 characters.")
        if len(password) < MIN_PASSWORD_LENGTH:
            raise StorageError(f"Use an instructor password with at least {MIN_PASSWORD_LENGTH} characters.")
        if not class_ids:
            raise StorageError("Assign at least one class to this instructor.")
        with self.lock:
            instructors = self._read()
            if any(item["username"].casefold() == username.casefold() for item in instructors):
                raise StorageError("That instructor username is already in use.")
            account = {"id": secrets.token_hex(16), "username": username,
                       "password_hash": generate_password_hash(password),
                       "class_ids": sorted(set(class_ids)), "active": True,
                       "auth_version": 0}
            self._write([*instructors, account])
            return {"id": account["id"], "username": account["username"]}

    def update(self, instructor_id, class_ids, active, password=""):
        if password and len(password) < MIN_PASSWORD_LENGTH:
            raise StorageError(f"Use an instructor password with at least {MIN_PASSWORD_LENGTH} characters.")
        with self.lock:
            instructors = self._read()
            account = next((item for item in instructors if item["id"] == instructor_id), None)
            if account is None:
                raise StorageError("That instructor account no longer exists.")
            account["class_ids"] = sorted(set(class_ids))
            account["active"] = active
            if password:
                account["password_hash"] = generate_password_hash(password)
                account["auth_version"] += 1
            self._write(instructors)

    def list(self):
        with self.lock:
            return [{key: value for key, value in item.items()
                     if key not in ("password_hash", "auth_version")}
                    for item in self._read()]

    def backup_records(self):
        """Return the private account records for an owner-only backup."""
        with self.lock:
            return self._read()

    def mark_committed(self):
        self.dirty = False

    def has_class(self, instructor_id, class_id):
        with self.lock:
            account = next((item for item in self._read()
                            if item["id"] == instructor_id and item.get("active", True)), None)
            return bool(account and class_id in account["class_ids"])

    def is_active(self, instructor_id, auth_version):
        with self.lock:
            return any(item["id"] == instructor_id and item.get("active", True)
                       and item["auth_version"] == auth_version
                       for item in self._read())
