"""Teacher-only pages: classes, students, attendance, marks and downloads."""
import json
import re
import secrets
import time
from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

from flask import (Blueprint, abort, current_app, flash, redirect, render_template,
                   request, send_file, session, url_for)

from auth import admin_required, owner_required
from importer import build_plan, find_header_row, guess_columns, read_sheets
from recognition import performance_badges
from storage import ASSESSMENT_TYPES, STATUSES, StorageError, check_date
from storage.base import attendance_summary, roll_order

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def store():
    return current_app.storage


def today():
    """Today's date in the institute's time zone, as YYYY-MM-DD."""
    return datetime.now(ZoneInfo(current_app.config["APP_TIMEZONE"])).date().isoformat()


@admin_bp.before_request
def check_instructor_scope():
    if not session.get("is_admin") or session.get("role") != "instructor":
        return
    instructor_id = session.get("instructor_id")
    if not current_app.accounts.is_active(instructor_id, session.get("auth_version")):
        session.clear()
        return
    class_id = (request.view_args or {}).get("class_id")
    if class_id and not current_app.accounts.has_class(instructor_id, class_id):
        abort(403)


# ---------------------------------------------------------------- classes
@admin_bp.route("/")
@admin_required
def dashboard():
    classes = store().list_classes()
    if session.get("role") == "instructor":
        instructor_id = session["instructor_id"]
        classes = [c for c in classes
                   if current_app.accounts.has_class(instructor_id, c["id"])]
    return render_template("admin/dashboard.html", classes=classes, today=today(),
                           broken=store().broken_files, data_dir=current_app.config["DATA_DIR"])


@admin_bp.route("/class/<class_id>/gradebook")
@admin_required
def gradebook(class_id):
    c = store().get_class(class_id)
    assessments = c["assessments"]
    rows = []
    for student in sorted(c["students"], key=roll_order):
        attendance = attendance_summary(c, student["id"])
        marks_by_type = {kind: [] for kind in ASSESSMENT_TYPES}
        for assessment in assessments:
            marks_by_type[assessment["type"]].append(
                (assessment["title"],
                 c["marks"].get(assessment["id"], {}).get(student["id"]),
                 assessment["total"])
            )
        rows.append({
            "student": student,
            "attendance": attendance,
            "marks": [c["marks"].get(a["id"], {}).get(student["id"])
                      for a in assessments],
            "recognition": performance_badges(
                attendance, marks_by_type,
                current_app.config["ATTENDANCE_RECOGNITION_PERCENT"],
                current_app.config["MARKS_RECOGNITION_PERCENT"],
            ),
        })
    return render_template("admin/gradebook.html", c=c, rows=rows,
                           assessments=assessments, tab="gradebook")


@admin_bp.route("/classes", methods=["POST"])
@admin_required
@owner_required
def create_class():
    class_id = store().create_class(request.form.get("name", ""))
    flash("Class created. Now add your students.", "success")
    return redirect(url_for("admin.students", class_id=class_id))


@admin_bp.route("/class/<class_id>/rename", methods=["POST"])
@admin_required
def rename_class(class_id):
    store().rename_class(class_id, request.form.get("name", ""))
    flash("Class renamed.", "success")
    return redirect(url_for("admin.students", class_id=class_id))


@admin_bp.route("/class/<class_id>/delete", methods=["POST"])
@admin_required
@owner_required
def delete_class(class_id):
    store().delete_class(class_id)
    flash("Class deleted. A copy was kept in the data/trash folder.", "success")
    return redirect(url_for("admin.dashboard"))


def selected_class_ids():
    selected = request.form.getlist("class_ids")
    available = set(store().class_ids())
    if any(class_id not in available for class_id in selected):
        raise StorageError("Choose only existing classes.")
    return selected


@admin_bp.route("/instructors", methods=["GET", "POST"])
@admin_required
@owner_required
def instructors():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        if username.casefold() == current_app.config["ADMIN_USERNAME"].casefold():
            raise StorageError("That username is reserved for the portal owner.")
        current_app.accounts.create(username, request.form.get("password", ""),
                                    selected_class_ids())
        flash("Instructor account created. Share its initial password privately.", "success")
        return redirect(url_for("admin.instructors"))

    return render_template("admin/instructors.html", instructors=current_app.accounts.list(),
                           classes=store().list_classes())


@admin_bp.route("/instructors/<instructor_id>", methods=["POST"])
@admin_required
@owner_required
def update_instructor(instructor_id):
    current_app.accounts.update(
        instructor_id,
        selected_class_ids(),
        request.form.get("active") == "on",
        request.form.get("password", ""),
    )
    flash("Instructor access updated.", "success")
    return redirect(url_for("admin.instructors"))


# ---------------------------------------------------------------- students
@admin_bp.route("/class/<class_id>/students", methods=["GET", "POST"])
@admin_required
def students(class_id):
    if request.method == "POST":
        if "bulk" in request.form:     # many students, one "Roll, Name" per line
            rows = []
            for line in request.form["bulk"].splitlines():
                if line.strip():
                    roll, _, name = line.replace("\t", ",").partition(",")
                    rows.append((roll, name))
        else:                          # one student
            rows = [(request.form.get("roll", ""), request.form.get("name", ""))]
        count = store().add_students(class_id, rows)
        flash(f"{count} student(s) added and saved.", "success")
        return redirect(url_for("admin.students", class_id=class_id))

    return render_template("admin/students.html", c=store().get_class(class_id), tab="students")


@admin_bp.route("/class/<class_id>/students/<student_id>", methods=["GET", "POST"])
@admin_required
def edit_student(class_id, student_id):
    c = store().get_class(class_id)
    student = next((s for s in c["students"] if s["id"] == student_id), None)
    if student is None:
        raise StorageError("That student no longer exists.")

    if request.method == "POST":
        try:
            store().update_student(class_id, student_id,
                                   request.form.get("roll", ""), request.form.get("name", ""))
        except StorageError as error:  # stay on the form so nothing is lost
            flash(str(error), "danger")
            student = {**student, "roll": request.form.get("roll", ""),
                       "name": request.form.get("name", "")}
        else:
            flash("Student updated.", "success")
            return redirect(url_for("admin.students", class_id=class_id))

    return render_template("admin/student_edit.html", c=c, s=student, tab="students")


@admin_bp.route("/class/<class_id>/students/<student_id>/delete", methods=["POST"])
@admin_required
def delete_student(class_id, student_id):
    store().remove_student(class_id, student_id)
    flash("Student removed.", "success")
    return redirect(url_for("admin.students", class_id=class_id))


# ---------------------------------------------------------------- attendance
@admin_bp.route("/class/<class_id>/attendance", methods=["GET", "POST"])
@admin_required
def attendance(class_id):
    try:
        date = check_date(request.values.get("date") or today())
    except StorageError:
        date = today()

    if request.method == "POST":
        if date > today():
            raise StorageError("You cannot mark attendance for a future date.")
        c = store().get_class(class_id)
        # Each student has radio buttons named "status_<student id>".
        marks = {s["id"]: request.form.get(f"status_{s['id']}") for s in c["students"]}
        saved = store().save_attendance(class_id, date, marks)
        missing = len(c["students"]) - saved
        flash(f"Attendance saved for {date}: {saved} student(s).", "success")
        if missing:
            flash(f"{missing} student(s) are still not marked.", "warning")
        return redirect(url_for("admin.attendance", class_id=class_id, date=date))

    c = store().get_class(class_id)
    return render_template("admin/attendance.html", c=c, date=date, today=today(),
                           record=c["attendance"].get(date, {}), statuses=STATUSES,
                           past_dates=sorted(c["attendance"], reverse=True), tab="attendance")


@admin_bp.route("/class/<class_id>/attendance/delete", methods=["POST"])
@admin_required
def delete_attendance(class_id):
    date = request.form.get("date", "")
    store().delete_attendance(class_id, date)
    flash(f"Attendance for {date} deleted.", "success")
    return redirect(url_for("admin.attendance", class_id=class_id))


# ---------------------------------------------------------------- marks
def marks_page(class_id, assessment_id, typed=None):
    """Show the marks screen. 'typed' keeps what you entered after an error."""
    c = store().get_class(class_id)
    selected = next((a for a in c["assessments"] if a["id"] == assessment_id), None)
    if selected is None and c["assessments"]:
        selected = c["assessments"][-1]     # newest by default
    return render_template("admin/marks.html", c=c, selected=selected, typed=typed,
                           types=ASSESSMENT_TYPES, tab="marks")


@admin_bp.route("/class/<class_id>/marks")
@admin_required
def marks(class_id):
    return marks_page(class_id, request.args.get("a"))


@admin_bp.route("/class/<class_id>/marks/new", methods=["POST"])
@admin_required
def new_assessment(class_id):
    try:
        new_id = store().add_assessment(class_id, request.form.get("type", ""),
                                        request.form.get("title", ""),
                                        request.form.get("total", ""))
    except StorageError as error:
        flash(str(error), "danger")
        return redirect(url_for("admin.marks", class_id=class_id))
    flash("Test added. Enter the obtained marks and save.", "success")
    return redirect(url_for("admin.marks", class_id=class_id, a=new_id))


@admin_bp.route("/class/<class_id>/marks/<assessment_id>", methods=["POST"])
@admin_required
def save_marks(class_id, assessment_id):
    c = store().get_class(class_id)
    obtained = {s["id"]: request.form.get(f"mark_{s['id']}", "") for s in c["students"]}
    try:
        store().save_marks(class_id, assessment_id, request.form.get("title", ""),
                           request.form.get("total", ""), obtained)
    except StorageError as error:
        flash(str(error), "danger")
        return marks_page(class_id, assessment_id, typed=request.form)
    flash("Marks saved.", "success")
    return redirect(url_for("admin.marks", class_id=class_id, a=assessment_id))


@admin_bp.route("/class/<class_id>/marks/<assessment_id>/delete", methods=["POST"])
@admin_required
def delete_assessment(class_id, assessment_id):
    store().delete_assessment(class_id, assessment_id)
    flash("Test and its marks deleted.", "success")
    return redirect(url_for("admin.marks", class_id=class_id))


# ---------------------------------------------------------------- import
def upload_path(token):
    """Where an uploaded sheet waits until you confirm the import."""
    if not re.fullmatch(r"[0-9a-f]{32}", token or ""):
        raise StorageError("Please upload the file again.")
    folder = current_app.config["DATA_DIR"] / "imports"
    return folder / f"{token}.json"


def save_upload(token, sheets):
    request_state = current_app.extensions.get("cloudflare_request")
    if request_state is not None:
        request_state.save_upload(token, sheets)
        return
    path = upload_path(token)
    path.parent.mkdir(parents=True, exist_ok=True)
    for old in path.parent.glob("*.json"):
        if time.time() - old.stat().st_mtime > 86400:
            old.unlink(missing_ok=True)
    path.write_text(json.dumps(sheets), "utf-8")


def load_upload(token):
    request_state = current_app.extensions.get("cloudflare_request")
    if request_state is not None:
        return request_state.load_upload(token)
    path = upload_path(token)
    if not path.exists():
        raise StorageError("The upload has expired. Please choose the file again.")
    return json.loads(path.read_text("utf-8"))


def delete_upload(token):
    request_state = current_app.extensions.get("cloudflare_request")
    if request_state is not None:
        request_state.delete_upload(token)
        return
    upload_path(token).unlink(missing_ok=True)


@admin_bp.route("/class/<class_id>/import", methods=["GET", "POST"])
@admin_required
def import_excel(class_id):
    """Step 1: choose a file."""
    c = store().get_class(class_id)
    if request.method == "POST":
        file = request.files.get("file")
        try:
            if not file or not file.filename.lower().endswith((".xlsx", ".xlsm")):
                raise StorageError("Choose an .xlsx file. Open old .xls or .csv files in "
                                   "Excel and use Save As > Excel Workbook.")
            sheets = read_sheets(file.read())
        except StorageError as error:
            flash(str(error), "danger")
            return redirect(url_for("admin.import_excel", class_id=class_id))
        token = secrets.token_hex(16)
        save_upload(token, sheets)
        return redirect(url_for("admin.import_columns", class_id=class_id, token=token))
    return render_template("admin/import.html", c=c, tab="import_excel")


@admin_bp.route("/class/<class_id>/import/<token>", methods=["GET", "POST"])
@admin_required
def import_columns(class_id, token):
    """Step 2: review detected columns, check the result, then confirm."""
    c = store().get_class(class_id)
    sheets = load_upload(token)
    sheet = request.values.get("sheet")
    if sheet not in sheets:
        sheet = next(iter(sheets))
    rows = sheets[sheet]
    header = request.values.get("header", type=int)
    header = find_header_row(rows) if header is None else min(max(header - 1, 0), len(rows) - 1)
    columns = guess_columns(rows, header)
    report = None

    if request.method == "POST":
        choices = {}
        for col in columns:                     # keep what the teacher selected
            i = col["index"]
            for field in ("role", "date", "title", "total"):
                col[field] = request.form.get(f"{field}_{i}", col[field])
            choices[i] = col
        confirm = request.form.get("action") == "import"
        try:
            plan = build_plan(rows, header, choices)
            report = store().import_records(class_id, plan, today(), save=confirm)
        except StorageError as error:
            flash(str(error), "danger")
        else:
            if confirm and not report["problems"]:
                flash(f"Imported: {len(report['new'])} new student(s), {report['attendance']} "
                      f"attendance entries, {report['marks']} marks.", "success")
                if len(sheets) == 1:
                    delete_upload(token)
                    return redirect(url_for("admin.students", class_id=class_id))
                return redirect(url_for("admin.import_columns", class_id=class_id,
                                        token=token, sheet=sheet))
    else:
        try:
            plan = build_plan(rows, header, {col["index"]: col for col in columns})
            report = store().import_records(class_id, plan, today(), save=False)
        except StorageError as error:
            flash(str(error), "danger")

    return render_template("admin/import_columns.html", c=c, token=token, sheets=list(sheets),
                           sheet=sheet, header=header + 1, columns=columns, report=report,
                           tab="import_excel")


# ---------------------------------------------------------------- downloads
@admin_bp.route("/class/<class_id>/download")
@admin_required
def download_class(class_id):
    filename, content = store().export_class(class_id)
    return send_file(BytesIO(content), as_attachment=True, download_name=filename)


@admin_bp.route("/backup")
@admin_required
@owner_required
def backup():
    """One Excel file per class, packed in a single zip."""
    filename = f"MIMS_backup_{today()}.zip"
    content = store().export_all(current_app.accounts.backup_records())
    request_state = current_app.extensions.get("cloudflare_request")
    if request_state is not None:
        request_state.save_backup(filename, content)
    return send_file(BytesIO(content), as_attachment=True, download_name=filename)
