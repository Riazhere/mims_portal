"""Automatic checks. Run from the project folder:  python -m unittest -v"""
import io
import os
import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

from recognition import performance_badges

# Test settings, so the tests never touch your real password or data
os.environ.update(ADMIN_PASSWORD="test-password-only", ADMIN_USERNAME="Riaz Ijaz",
                  PRODUCTION="false",
                  SECRET_KEY="test-session-secret-that-is-at-least-32-chars",
                  DATA_DIR=tempfile.mkdtemp())

from app import create_app  # noqa: E402


class PortalTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.app = create_app({"DATA_DIR": Path(self.folder.name), "TESTING": True})
        self.client = self.app.test_client()
        self.store = self.app.storage
        from student import search_attempts
        search_attempts.clear()

    def tearDown(self):
        self.folder.cleanup()

    def token(self):
        page = self.client.get("/login", follow_redirects=True).text
        return re.search(r'name="csrf_token" value="(\w+)"', page).group(1)

    def post(self, url, **data):
        data["csrf_token"] = self.token()
        return self.client.post(url, data=data, follow_redirects=True)

    def login(self):
        return self.post("/login", username="Riaz Ijaz", password="test-password-only")

    def make_class(self):
        self.login()
        self.post("/admin/classes", name="Anatomy")
        cid = self.store.list_classes()[0]["id"]
        self.post(f"/admin/class/{cid}/students", bulk="2, Bilal Ahmed\n1, Ayesha Khan")
        return cid, [s["id"] for s in self.store.get_class(cid)["students"]]

    def test_admin_pages_need_login(self):
        for url in ("/admin/", "/admin/backup", "/admin/class/x/marks",
                    "/admin/class/x/gradebook", "/admin/instructors"):
            self.assertIn("/login", self.client.get(url).headers["Location"])

    def test_csp_allows_bootstrap_source_map_connections(self):
        response = self.client.get("/")
        policy = response.headers["Content-Security-Policy"]
        self.assertIn("connect-src 'self' https://cdn.jsdelivr.net", policy)

    def test_about_is_separate_from_student_portal(self):
        home = self.client.get("/")
        about = self.client.get("/about")
        portal = self.client.get("/about-portal")

        self.assertEqual(about.status_code, 200)
        self.assertEqual(portal.status_code, 200)
        self.assertIn('href="/about"', home.text)
        self.assertIn('href="/about-portal"', home.text)
        self.assertIn("Computer Science", about.text)
        self.assertIn("UET Taxila", about.text)
        self.assertIn('href="https://www.linkedin.com/in/riaz-ijaz-452225399/"', about.text)
        self.assertIn("LinkedIn profile", about.text)
        self.assertNotIn('href="https://www.linkedin.com/in/riaz-ijaz-452225399/"', home.text)
        self.assertIn("not owned, operated, or officially endorsed", portal.text)
        self.assertIn("does not require an individual login", portal.text)

    def test_creator_profile_falls_back_when_profile_file_is_unavailable(self):
        with patch("app.BASE_DIR", Path(self.folder.name)):
            home = self.client.get("/")
            about = self.client.get("/about")

        self.assertIn('Created by <a href="/about">Riaz Ijaz</a>', home.text)
        self.assertIn("Created independently by Riaz Ijaz", about.text)
        self.assertIn("Creator of this independent attendance and marks portal.", about.text)
        self.assertIn(
            'href="https://www.linkedin.com/in/riaz-ijaz-452225399/"',
            about.text,
        )

    def test_worker_uses_logo_from_assets_binding_without_local_file(self):
        with patch("app.BASE_DIR", Path(self.folder.name)):
            worker_app = create_app({
                "CLOUDFLARE_WORKERS": True,
                "DATA_DIR": Path(self.folder.name),
                "TESTING": True,
            })
            response = worker_app.test_client().get("/login")

        self.assertEqual(response.status_code, 200)
        self.assertIn('src="/images/mims_logo.png"', response.text)

    def test_gradebook_shows_class_roster_marks_and_attendance(self):
        cid, (ayesha, bilal) = self.make_class()
        base = f"/admin/class/{cid}"
        self.post(f"{base}/attendance", date="2020-01-01",
                  **{f"status_{ayesha}": "Present", f"status_{bilal}": "Absent"})

        self.post(f"{base}/marks/new", type="Quiz", title="Quiz 1", total="10")
        quiz = self.store.get_class(cid)["assessments"][0]
        self.post(f"{base}/marks/{quiz['id']}", title="Quiz 1", total="10",
                  **{f"mark_{ayesha}": "8", f"mark_{bilal}": "6"})

        self.post(f"{base}/marks/new", type="Assignment", title="Assignment 1", total="20")
        assignment = self.store.get_class(cid)["assessments"][1]
        self.post(f"{base}/marks/{assignment['id']}", title="Assignment 1", total="20",
                  **{f"mark_{ayesha}": "18", f"mark_{bilal}": "15"})

        page = self.client.get(f"{base}/gradebook")
        self.assertEqual(page.status_code, 200)
        for text in ("Ayesha Khan", "Bilal Ahmed", "100%", "0%", "Quiz 1",
                     "Assignment 1", "8", "18", "Upload Excel",
                     "Attendance commendation", "Quiz achievement",
                     "Assignment achievement"):
            self.assertIn(text, page.text)
        self.assertIn(f'href="{base}/import"', page.text)

    def test_instructor_accounts_are_scoped_and_owner_managed(self):
        assigned, _ = self.make_class()
        self.post("/admin/classes", name="Physiology")
        unassigned = next(c["id"] for c in self.store.list_classes()
                          if c["id"] != assigned)
        page = self.post("/admin/instructors", username="Instructor One",
                         password="A-long-instructor-password-123", class_ids=assigned)
        self.assertIn("Instructor account created", page.text)
        self.assertNotIn("password_hash", page.text)

        self.post("/logout")
        self.post("/login", username="Instructor One",
                  password="A-long-instructor-password-123")
        dashboard = self.client.get("/admin/").text
        self.assertIn("Anatomy", dashboard)
        self.assertNotIn("Physiology", dashboard)
        self.assertEqual(self.client.get(f"/admin/class/{assigned}/gradebook").status_code, 200)
        self.assertEqual(self.client.get(f"/admin/class/{unassigned}/gradebook").status_code, 403)
        self.assertEqual(self.client.get("/admin/backup").status_code, 403)
        self.assertEqual(self.client.get("/admin/instructors").status_code, 403)
        account_id = self.app.accounts.list()[0]["id"]
        self.app.accounts.update(account_id, [assigned], True,
                                 password="New-long-instructor-password-456")
        self.assertEqual(self.client.get("/admin/").status_code, 302)

        self.post("/login", username="Riaz Ijaz", password="test-password-only")
        backup = zipfile.ZipFile(io.BytesIO(self.client.get("/admin/backup").data))
        self.assertIn("instructors.json", backup.namelist())
        self.post(f"/admin/instructors/{account_id}")
        self.post("/logout")
        locked = self.post("/login", username="Instructor One",
                           password="New-long-instructor-password-456")
        self.assertIn("Wrong username or password", locked.text)

    def test_student_search_uses_name_class_and_assigned_instructor(self):
        cid, _ = self.make_class()
        self.app.accounts.create("Instructor One", "A-long-instructor-password-123", [cid])
        instructor_id = self.app.accounts.list()[0]["id"]
        home = self.client.get("/")
        self.assertNotIn('name="roll"', home.text)
        self.assertIn('name="class_id"', home.text)
        self.assertIn('name="instructor_id"', home.text)
        result = self.post("/search", q="Ayesha", class_id=cid, instructor_id=instructor_id)
        self.assertIn("Ayesha Khan", result.text)
        self.assertNotIn("Bilal Ahmed", result.text)

        self.post("/admin/classes", name="Physiology")
        other_class = next(c["id"] for c in self.store.list_classes() if c["id"] != cid)
        invalid_pair = self.post("/search", q="Ayesha", class_id=other_class,
                                 instructor_id=instructor_id)
        self.assertIn("assigned to it", invalid_pair.text)

    def test_recognition_thresholds_and_unrecorded_marks(self):
        badges = performance_badges(
            {"percent": 70.0},
            {"Quiz": [("Quiz 1", 6, 10)],
             "Assignment": [("Assignment 1", None, 20)],
             "Midterm": [("Midterm", 10, 10)]},
            70, 60,
        )
        self.assertEqual([badge["label"] for badge in badges],
                         ["Attendance commendation", "Quiz achievement"])

    def test_attendance_total_is_shared_by_class(self):
        cid, (ayesha, bilal) = self.make_class()
        base = f"/admin/class/{cid}"
        self.post(f"{base}/attendance", date="2020-01-01",
                  **{f"status_{ayesha}": "Present"})
        self.post(f"{base}/attendance", date="2020-01-02",
                  **{f"status_{bilal}": "Present"})

        page = self.client.get(f"{base}/gradebook").text
        self.assertEqual(page.count("1 / 2"), 2)
        self.assertEqual(page.count("50%"), 2)
        self.assertEqual(page.count("Not recorded: 1"), 2)

    def test_class_saves_keep_versioned_workbook_backups(self):
        cid, (student_id, _) = self.make_class()
        self.post(f"/admin/class/{cid}/attendance", date="2000-01-01",
                  **{f"status_{student_id}": "Present"})
        versions = Path(self.folder.name) / "backups" / "versions" / cid
        self.assertEqual(len(list(versions.glob("*.xlsx"))), 2)

    def test_wrong_password_and_missing_csrf(self):
        self.assertIn("Wrong username", self.post("/login", username="Riaz Ijaz", password="no").text)
        self.client.post("/login", data={"username": "Riaz Ijaz", "password": "test-password-only"})
        self.assertEqual(self.client.get("/admin/").status_code, 302)

    def test_full_workflow(self):
        cid, (ayesha, bilal) = self.make_class()
        base = f"/admin/class/{cid}"

        page = self.post(f"{base}/attendance", date="2026-01-05",
                         **{f"status_{ayesha}": "Present", f"status_{bilal}": "Absent"})
        self.assertIn("Attendance saved", page.text)
        self.post(f"{base}/attendance", date="2026-01-06", **{f"status_{ayesha}": "Leave"})
        self.post(f"{base}/attendance", date="2026-01-05",       # edit a past date
                  **{f"status_{ayesha}": "Present", f"status_{bilal}": "Present"})

        self.post(f"{base}/marks/new", type="Quiz", title="Quiz 1", total="10")
        aid = self.store.get_class(cid)["assessments"][0]["id"]
        bad = self.post(f"{base}/marks/{aid}", title="Quiz 1", total="10", **{f"mark_{ayesha}": "11"})
        self.assertIn("more than the total", bad.text)
        self.assertIn('value="11"', bad.text)                    # typed value is kept
        self.post(f"{base}/marks/{aid}", title="Quiz 1", total="10", **{f"mark_{ayesha}": "8.5"})

        card = self.post("/search", q="aye", class_id=cid, instructor_id="owner").text
        for text in ("Ayesha Khan", "8.5 / 10", "50%", "2026-01-06"):
            self.assertIn(text, card)
        self.assertNotIn("Bilal", card)

        download = self.client.get(f"{base}/download")
        book = load_workbook(io.BytesIO(download.data))
        self.assertEqual(book["Summary"]["B2"].value, "Ayesha Khan")
        archive = zipfile.ZipFile(io.BytesIO(self.client.get("/admin/backup").data))
        self.assertEqual(archive.namelist(), [f"{cid}.xlsx"])

        self.post(f"{base}/students/{bilal}/delete")
        self.assertEqual(len(self.store.get_class(cid)["students"]), 1)
        self.post(f"{base}/marks/{aid}/delete")
        self.post(f"{base}/attendance/delete", date="2026-01-06")
        self.post(f"{base}/delete")
        self.assertEqual(self.store.list_classes(), [])

    def test_bad_input_changes_nothing(self):
        cid, _ = self.make_class()
        page = self.post(f"/admin/class/{cid}/students", roll="1", name="Copy")
        self.assertIn("already used", page.text)
        page = self.post(f"/admin/class/{cid}/attendance", date="2099-01-01")
        self.assertIn("future date", page.text)
        self.assertEqual(len(self.store.get_class(cid)["students"]), 2)

    def test_formula_and_html_stay_as_text(self):
        cid, _ = self.make_class()
        self.post(f"/admin/class/{cid}/students", roll="3", name='=HYPERLINK("x") <script>')
        sheet = load_workbook(self.store._path(cid))["Students"]
        self.assertEqual(sheet["C4"].data_type, "s")
        self.assertNotIn(
            "<script> ",
            self.post("/search", q="hyperlink", class_id=cid, instructor_id="owner").text,
        )

    def upload(self, cid, rows):
        book, buffer = Workbook(), io.BytesIO()
        for row in rows:
            book.active.append(row)
        book.save(buffer)
        buffer.seek(0)
        page = self.post(f"/admin/class/{cid}/import", file=(buffer, "register.xlsx"))
        return page.request.path, page.text

    def test_import_register(self):
        cid, (ayesha, _) = self.make_class()
        rows = [["MIMS Register"],
                ["Roll No", "Student Name", "01/12/2026", "02/12/2026", "Quiz 1 (10)", "Total %"],
                [1, "Ayesha Khan", "P", "L", 8, 90],
                [7, "Hina Malik", "A", "P", "6/10", 60]]
        url, page = self.upload(cid, rows)
        form = dict(re.findall(r'name="((?:date|title|total)_\d+)" value="([^"]*)"', page))
        for i, role in re.findall(r'name="role_(\d+)".*?value="(\w+)" selected', page, re.S):
            form[f"role_{i}"] = role
        self.assertEqual([form[f"role_{i}"] for i in range(6)],
                         ["roll", "name", "date", "date", "Quiz", "ignore"])
        form.update(sheet="Sheet", header="2")

        self.assertIn("Ready to import", self.post(url, action="check", **form).text)
        self.assertEqual(len(self.store.get_class(cid)["students"]), 2)   # nothing saved yet

        self.post(url, action="import", **form)
        c = self.store.get_class(cid)
        self.assertEqual(len(c["students"]), 3)
        self.assertEqual(c["attendance"]["2026-12-01"][ayesha], "Present")
        self.assertEqual(c["marks"][c["assessments"][0]["id"]][ayesha], 8)

    def test_import_detects_columns_without_manual_mapping(self):
        cid, _ = self.make_class()
        rows = [
            ["Attendance Register"],
            ["S#", "Name", "Present", "Attendance %", "Quiz 1 (/20)", "Quiz 2",
             "2020-01-01", ""],
            [3, "Clara Student", 1, 100, 8, "", "P", "P"],
        ]
        url, page = self.upload(cid, rows)

        self.assertIn("Ready to import", page)
        self.assertIn("No heading; this column will be skipped.", page)
        self.assertIsNotNone(re.search(r'name="role_0".*?value="roll" selected', page, re.S))

        self.post(url, action="import", sheet="Sheet", header="2")
        c = self.store.get_class(cid)
        clara = next(s for s in c["students"] if s["name"] == "Clara Student")
        self.assertEqual(clara["roll"], "3")
        self.assertEqual(c["attendance"]["2020-01-01"][clara["id"]], "Present")
        assessment = next(a for a in c["assessments"] if a["title"] == "Quiz 1")
        self.assertEqual(c["marks"][assessment["id"]][clara["id"]], 8)

    def test_import_with_a_problem_saves_nothing(self):
        cid, _ = self.make_class()
        url, _page = self.upload(cid, [["Roll", "Name", "Quiz 1"], [1, "Someone Else", 5]])
        page = self.post(url, action="import", sheet="Sheet", header="1", role_0="roll",
                         role_1="name", role_2="Quiz", title_2="Quiz 1", total_2="10")
        self.assertIn("already belongs to", page.text)
        self.assertEqual(self.store.get_class(cid)["assessments"], [])


if __name__ == "__main__":
    unittest.main()
