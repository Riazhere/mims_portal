# MIMS Attendance & Marks Portal
Independent project by Riaz Ijaz; not owned, managed, or officially endorsed by Modern Institute of Medical Sciences.

## 1. Folder structure
```
mims_portal/
├── app.py                  Starts the app, security checks, error messages
├── server.py               Local WSGI entry point for hosted Flask services
├── cloudflare_worker.py    Cloudflare Worker entry point
├── config.py               Reads settings from .env
├── auth.py                 Login, logout, @admin_required
├── admin.py                Teacher pages: classes, students, attendance, marks, downloads
├── student.py              Public read-only search
├── accounts.py             Hashed instructor accounts and class assignments
├── recognition.py          Attendance and assessment commendations
├── importer.py             Reads your existing Excel registers
├── instructor.json         Public creator profile
├── requirements-render.txt Python packages for traditional Flask hosts
├── .env.example            Settings template (copy to .env)
├── .gitignore              Keeps .env and student data off GitHub
├── .python-version         Python version for Render
├── render.yaml             Render settings
├── storage/
│   ├── __init__.py
│   ├── base.py             Rules for classes, attendance, marks (knows nothing about Excel)
│   ├── excel_storage.py    Reads and writes the .xlsx files
│   └── d1_storage.py       Request-local class snapshot for Cloudflare D1
├── migrations/             Cloudflare D1 relational schema
├── scripts/                Local password-hash and data-export helpers
├── pyproject.toml          Cloudflare Python Worker dependencies
├── wrangler.toml           Cloudflare D1 and Worker configuration
├── templates/
│   ├── base.html           Navbar, logo, footer, toasts, confirm box
│   ├── about.html          Public creator profile
│   ├── about_portal.html   Public portal information
│   ├── _instructor.html
│   ├── home.html           Student search and summary cards
│   ├── login.html
│   ├── error.html
│   └── admin/
│       ├── dashboard.html
│       ├── gradebook.html
│       ├── class_base.html
│       ├── students.html
│       ├── student_edit.html
│       ├── attendance.html
│       ├── import.html
│       ├── import_columns.html
│       ├── instructors.html
│       └── marks.html
├── static/
│   ├── css/style.css
│   ├── js/app.js
│   └── images/             Put mims_logo.png here
├── tests/                  Automatic checks
└── data/                   Created on first run: classes/, backups/, trash/, imports/
```

## 2. Run on your computer
You need Python 3.10 or newer (on Windows, tick "Add Python to PATH" while installing)
and an internet connection (Bootstrap loads from a CDN).

1. Unzip the project and open a terminal inside the `mims_portal` folder.
2. Create and activate a virtual environment, then install the packages.

Windows (Command Prompt):
```
python -m venv venv
venv\Scripts\activate
pip install -r requirements-render.txt
copy .env.example .env
```
macOS / Linux:
```
python3 -m venv venv
source venv/bin/activate
pip install -r requirements-render.txt
cp .env.example .env
```
3. **Logo:** save your image as `static/images/mims_logo.png` (square PNG, about 256 x 256).
4. **Settings:** open `.env` and set a unique owner password of at least 16 characters, then
   generate a persistent session key with `python -c "import secrets; print(secrets.token_hex(32))"`
   and put it in `SECRET_KEY`. Never share `.env`; changing the key logs out all users.
5. **About the Creator:** edit the creator profile in `instructor.json`.
6. Start it with `python app.py` and open http://127.0.0.1:5000. Press Ctrl+C to stop.
7. Log in with username `Riaz Ijaz` and your password.

Optional check: `python -m unittest -v`

## 3. Daily use
- **First time:** Dashboard > Create class > add students (one by one, or paste many as `Roll, Name`).
- **Attendance:** Take attendance > Mark All Present > change the exceptions > Save.
- **Past date:** pick it in the date box, or click it under "Saved dates", then Update.
- **Gradebook:** Dashboard > choose a class > Gradebook to see all students, attendance percentages and assessment marks.
- **Marks:** Marks tab > add a test with its total > type obtained marks > Save. An empty box means "not entered". Use Import Excel to upload marks from a spreadsheet.
- **Instructor accounts:** the owner opens **Manage instructor access** to create individual
  logins and assign classes. Instructors can only see their assigned classes; the owner
  retains account management and backup access.
- **Recognition:** students meeting the configured 70% attendance or 60% quiz/assignment
  category average receive positive commendations in the student portal and gradebook.
  Categories without recorded marks do not receive a commendation.
- **Backup:** "Download backup (all classes)" on the owner Dashboard. Do this every week and
  store the ZIP on a different device or secure cloud drive.

Attendance % = Present ÷ saved class sessions. Every student in a class shares the same
session total. A missing status is shown as "Not recorded" (not Absent) but is not Present
for the percentage; Leave does not count as Present. The calculation is in
`attendance_summary` in `storage/base.py`.

When running locally or on a traditional Flask host, changes are written to Excel
when you press a Save, Add or Delete button. The Cloudflare deployment writes class
records and temporary Excel imports to D1. Owner backups are downloaded directly by the
browser and are not retained by the Worker. D1 Time Travel provides point-in-time recovery
for the last 7 days on the Free plan.
Ticking a box alone does not save it; the page warns you if you try to leave.

The Student Portal, About the Creator, and About this Portal are separate public pages.
Student lookup requires a name, class, and assigned instructor, and displays attendance and marks;
these records are therefore not private.
The instructor gradebook, student records and marks tools require Teacher Login.

## Import your existing Excel registers
Create the class, open its **Import Excel** tab and upload the file. The portal detects common
student/roll headings, attendance dates and assessment columns, then shows a preview to confirm.
Layout: one heading row and one row per student; column headings should identify dates or tests.

| Roll No | Name | 01/12/2026 | 02/12/2026 | Quiz 1 (10) | Assignment 1 (20) |
|---|---|---|---|---|---|
| 1 | Ayesha Khan | P | A | 8 | 17 |

- Attendance cells: `P`/`Present`/`1`, `A`/`Absent`/`0`, `L`/`Leave`. Empty = skipped.
- Dates are read as day/month/year. You can correct any date on screen.
- Put the total in the heading, such as `Quiz 1 (10)`, or type it on screen.
- Total and percentage columns are ignored; the portal calculates its own.
- The preview is checked automatically. Unheaded columns containing data are skipped and flagged.
  Nothing is saved until you press **Import now**.
- Importing again updates matching students, dates and tests instead of duplicating them.
  Values in the file replace what is in the portal. Empty cells erase nothing.
- One sheet at a time. Files must be `.xlsx` (or `.xlsm`), up to 5 MB.
- Download a backup before importing into a class that already has data.

The code is in `importer.py` (reading) and `import_records` in `storage/base.py` (merging).

## 4. How data flows
```
Browser (form)  →  Flask route  →  storage/base.py  →  excel_storage.py  →  .xlsx file
Browser (page)  ←  HTML template ←  Python dictionary ←──────────────────────┘
```
Example, saving attendance:
1. You press **Save**. The browser sends the date, one `status_<student id>` value per
   student, and a hidden security token.
2. `app.py` checks the token. `admin.py` checks that you are logged in.
3. `save_attendance` loads the class as a dictionary, validates the values and changes it.
4. `save_class` writes a temporary workbook, saves the previous version in
   `data/backups/versions/<class-id>/` (up to 50 copies per class) and `data/backups`,
   then swaps the new one in. A crash cannot leave a half-written file.
5. Flask redirects back to the page and a green toast appears.

A student search follows the same path but only reads.

**Inside each class workbook:** `Summary` (easy to read), `Info`, `Students`, `Attendance`,
`Assessments`, `Marks`. Treat downloaded files as copies: edit data in the app, because
the app rebuilds the workbook and drops your own formatting or formulas.

**Restore a workbook version:** stop the app, first make a copy of the current workbook, then
copy the desired version from `data/backups/versions/<class-id>/` into `data/classes/` using
the original `<class-id>.xlsx` filename. The downloadable ZIP contains every current class
workbook and `instructors.json` (password hashes and class assignments); keep it private.
Local backups cannot protect against disk loss, so keep a downloaded copy off the computer.

**Local data locations:** by default, class workbooks are in `data/classes/`; the most recent
pre-save copies are in `data/backups/`, older versions in `data/backups/versions/`, deleted
classes in `data/trash/`, pending imports in `data/imports/`, and instructor-account metadata
in `data/instructors.json`. Set `DATA_DIR` in `.env` to move all of these together.

**Cloudflare data locations:** class records, instructor-account hashes, and temporary
Excel-import data are stored in D1. Pending imports are deleted after 24 hours. The owner
backup ZIP is returned to your browser and is not retained in Cloudflare storage. D1 Time
Travel keeps a 7-day recovery window on the Free plan; download backups regularly and store
them somewhere separate from Cloudflare. The Worker does not use the local `data/` folder.

**Switching to SQLite later:** write `storage/sqlite_storage.py` as a subclass of
`PortalStorage` with `class_ids`, `get_class`, `save_class`, `delete_class` and the two
export methods, then change one line in `app.py`. Existing Excel data also needs a
one-time copy script (read with `ExcelStorage`, save with the new class).

## 5. Put it online

### Read first: privacy
Students do not have individual accounts. Anyone who can access the site and knows a student's
name, class, and assigned instructor can retrieve that student's attendance and marks. Search
attempts are rate-limited, but this is not authentication or private access control. A student
login or one-time access code would be needed for stronger protection. Check that your institute
permits publishing attendance and marks through this lookup.

### Option A: PythonAnywhere (free, keeps your files)
1. Create a free account at pythonanywhere.com. Your address will be `USERNAME.pythonanywhere.com`.
2. **Files** tab: upload `mims_portal.zip`.
3. **Consoles > Bash**:
```
unzip mims_portal.zip
cd mims_portal
mkvirtualenv mims --python=python3.12
pip install -r requirements-render.txt
cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
nano .env
```
4. In `.env` set: `PRODUCTION=true`, a **new** `ADMIN_PASSWORD` (16+ characters),
   `SECRET_KEY=` the long text printed above, and `FLASK_DEBUG=false`.
5. **Web** tab > Add a new web app > **Manual configuration** > Python 3.12.
6. On the same tab set:
   - Source code: `/home/USERNAME/mims_portal`
   - Virtualenv: `/home/USERNAME/.virtualenvs/mims`
   - Static files: URL `/static/` → `/home/USERNAME/mims_portal/static`
   - Force HTTPS: on
7. Open the **WSGI configuration file** link, replace everything with:
```python
import sys
sys.path.insert(0, "/home/USERNAME/mims_portal")
from server import app as application
```
8. Press **Reload** and open your address. If it fails, read the **Error log** on the Web tab.

A free web app expires after one month unless you log in and extend it from the Web tab.
Free accounts also have daily CPU and disk limits; check the current figures on their site.

### Option B: Render (needs a paid instance to keep data)
Render's **free** web services lose local files when they restart, redeploy or sleep, so
your Excel files would disappear. Use a paid instance with a persistent disk.
1. Put the project in a **private** GitHub repository (`.gitignore` leaves out `.env` and `data/`).
2. In Render choose **New > Blueprint** and select the repository. `render.yaml` sets up the
   disk, the start command and HTTPS settings. Review the price before confirming.
3. When asked, type a new `ADMIN_PASSWORD` (16+ characters).
4. Keep one instance and `--workers 1`; Excel files are not made for several servers.

A logo or `instructor.json` change must be committed and pushed to appear.

### Option C: Cloudflare Workers with D1 (Free plan)

This option runs the existing Flask pages through Cloudflare's Python WSGI adapter.
D1 stores classes, students, attendance, marks, instructor accounts, and short-lived
Excel imports. It does not use R2 or require an R2 subscription. Class-version snapshots
and stored ZIP copies are not retained; use D1's 7-day Time Travel recovery and download
owner backups regularly. The Cloudflare runtime uses Python 3.13. Keep `.python-version`
at 3.12 for Render; the commands below explicitly select Python 3.13 for this Worker.
Workers Free and D1 have usage and storage limits; requests can fail when those limits are
reached. See Cloudflare's [Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/)
and [D1 limits](https://developers.cloudflare.com/d1/platform/limits/).

**Windows note:** Keep the project on the same drive as uv's cache (usually `C:`).
Pyodide can fail with `ModuleNotFoundError: No module named 'python'` when the
project and cache are on different drives. For this project on `E:`, use a code-only
copy on `C:` or run the commands from WSL. Do not copy `.env`, `.dev.vars`, or `data/`.

1. Install Node.js and `uv`, then run `uv sync --python 3.13`.
2. Create the Cloudflare resources:
   ```powershell
   uv run --python 3.13 pywrangler d1 create mims-portal
   ```
   Copy the D1 `database_id` returned by the first command into `wrangler.toml`.
3. Apply the schema and create the required secrets:
   ```powershell
   uv run --python 3.13 pywrangler d1 migrations apply mims-portal --remote
   uv run --python 3.13 python scripts\hash_worker_password.py
   uv run --python 3.13 pywrangler secret put ADMIN_PASSWORD_HASH
   uv run --python 3.13 pywrangler secret put SECRET_KEY
   ```
   Paste the generated password hash into the first secret prompt. Generate a new
   persistent session key locally with
   `uv run --python 3.13 python -c "import secrets; print(secrets.token_hex(32))"`
   and paste that into the second prompt. Never commit either value.
4. For local Worker testing, copy `.dev.vars.example` to `.dev.vars`, use a separate
   test password hash and key, then run:
   ```powershell
   uv run --python 3.13 pywrangler d1 migrations apply mims-portal --local
   uv run --python 3.13 pywrangler dev
   ```
   Open the local address printed by Wrangler. When it works, deploy with:
   ```powershell
   uv run --python 3.13 pywrangler deploy
   ```
5. To migrate existing local Excel records, stop edits in the old portal and first make
   an owner backup ZIP. Create a SQL file **outside this project**:
   ```powershell
   uv run --python 3.13 python scripts\export_excel_to_d1.py --output "$env:TEMP\mims-portal-migration.sql"
   ```
   Only after checking the destination D1 database is empty, apply that file:
   ```powershell
   uv run --python 3.13 pywrangler d1 execute mims-portal --remote --file "$env:TEMP\mims-portal-migration.sql"
   ```
   This explicitly uploads student names, attendance, marks, and instructor password
   hashes to Cloudflare. Confirm you are allowed to store these records there. Keep the
   original `data/` folder and its backups unchanged until the deployed portal has been
   checked; then securely remove the temporary SQL file. The export refuses output paths
   inside the project to help keep student data out of Git.
6. The student lookup remains public and shows marks/attendance to visitors who know
   the student's name, class, and assigned instructor. Add Cloudflare rate-limiting
   rules for `/search` and `/login` before public launch; the app's in-memory limiter
   does not coordinate across Worker isolates.

Cloudflare runs the Worker on HTTPS by default. Do not copy `.env`, `.dev.vars`, `data/`,
or the generated migration SQL into the public repository.

### Safety checklist
- [ ] Unique owner password of at least 16 characters; instructors have separate accounts
- [ ] `PRODUCTION=true`, long `SECRET_KEY`, debug off, address starts with `https://`
- [ ] `.env` and `data/` never uploaded to GitHub
- [ ] Weekly backup downloaded and stored privately
- [ ] Log out on shared computers

## 6. Common problems
| Problem | Fix |
|---|---|
| `ADMIN_PASSWORD is not set` | Copy `.env.example` to `.env` |
| `No module named flask` | Activate the virtual environment, then `pip install -r requirements-render.txt` |
| "NOT saved. Close the Excel file" | Close that class file in Excel and save again |
| Logged out after restart | Put a `SECRET_KEY` in `.env` |
| Login page repeats online or locally | `PRODUCTION=true` needs HTTPS; use `false` on your computer |
| Page looks unstyled | Check the internet connection (Bootstrap CDN) |
