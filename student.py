"""Public, read-only pages for students. Nothing here can change data."""
import time

from flask import Blueprint, current_app, render_template, request

from recognition import performance_badges

student_bp = Blueprint("student", __name__)

MAX_RESULTS = 10
MAX_SEARCHES_PER_MINUTE = 20
search_attempts = {}


@student_bp.route("/")
def home():
    classes, instructors = lookup_options()
    return render_template("home.html", classes=classes, instructors=instructors,
                           results=None, class_id="", instructor_id="")


@student_bp.route("/about")
def about():
    return render_template("about.html")


@student_bp.route("/about-portal")
def about_portal():
    return render_template("about_portal.html")


def lookup_options():
    classes = current_app.storage.list_classes()
    class_ids = [course["id"] for course in classes]
    instructors = [{
        "id": "owner",
        "username": current_app.config["ADMIN_USERNAME"],
        "class_ids": class_ids,
    }]
    instructors.extend(
        {"id": account["id"], "username": account["username"],
         "class_ids": account["class_ids"]}
        for account in current_app.accounts.list()
        if account["active"]
    )
    return classes, instructors


@student_bp.route("/search", methods=["POST"])
def search():
    classes, instructors = lookup_options()
    address = request.remote_addr or "?"
    now = time.time()
    recent = [attempt for attempt in search_attempts.get(address, [])
              if now - attempt < 60]
    if len(recent) >= MAX_SEARCHES_PER_MINUTE:
        search_attempts[address] = recent
        return render_template("home.html", classes=classes, instructors=instructors,
                               results=[], class_id="", instructor_id="",
                               message="Too many searches. Wait a minute and try again.",
                               q=""), 429
    search_attempts[address] = recent + [now]

    storage = current_app.storage
    query = " ".join(request.form.get("q", "").split())
    class_id = request.form.get("class_id", "")
    instructor_id = request.form.get("instructor_id", "")

    message, results = "", []
    course = next((course for course in classes if course["id"] == class_id), None)
    instructor = next((item for item in instructors if item["id"] == instructor_id), None)
    if course is None or instructor is None or class_id not in instructor["class_ids"]:
        message = "Select a valid class and an instructor assigned to it."
    elif len(query) < 2:
        message = "Please type at least 2 letters of your name."
    else:
        results = storage.search_students(query, class_id)
        if not results:
            message = "No student found. Check the spelling and try again."
        elif len(results) > MAX_RESULTS:
            message = f"{len(results)} students match. Type more of your name."
            results = []
        else:
            for result in results:
                result["recognition"] = performance_badges(
                    result["attendance"], result["marks"],
                    current_app.config["ATTENDANCE_RECOGNITION_PERCENT"],
                    current_app.config["MARKS_RECOGNITION_PERCENT"],
                )

    return render_template("home.html", classes=classes, instructors=instructors,
                           results=results, message=message, q=query,
                           class_id=class_id, instructor_id=instructor_id)
