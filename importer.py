"""Reads YOUR existing Excel register and works out what each column means.

Expected layout: one row per student, one column per date or test, e.g.
    Roll No | Name | 01/12/2026 | 02/12/2026 | Quiz 1 (10) | Assignment 1 (20)
Nothing here saves data. The teacher checks the guesses on screen first.
"""
import re
from datetime import date, datetime
from io import BytesIO

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from storage import StorageError

MAX_ROWS, MAX_COLS = 1000, 300

STATUS_WORDS = {"p": "Present", "present": "Present", "1": "Present", "✓": "Present", "✔": "Present",
                "a": "Absent", "absent": "Absent", "0": "Absent", "✗": "Absent", "✘": "Absent",
                "l": "Leave", "leave": "Leave"}
# Day comes before month (01/02/2026 = 1 February)
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y",
                "%d-%b-%Y", "%d-%b-%y", "%d %b %Y", "%d %B %Y")


def as_text(value):
    """Turn any cell value into tidy text."""
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, float) and value.is_integer():
        value = int(value)                      # roll 7.0 -> "7"
    return " ".join(str(value).split())


def read_sheets(content):
    """Return {sheet name: list of rows of text} from the uploaded bytes."""
    try:
        # data_only=True gives the results of formulas, not the formulas
        book = load_workbook(BytesIO(content), data_only=True, read_only=True)
        sheets = {}
        for ws in book.worksheets:
            rows = []
            for row in ws.iter_rows(max_row=MAX_ROWS + 1, max_col=MAX_COLS + 1, values_only=True):
                cells = [as_text(v) for v in row]
                while cells and not cells[-1]:
                    cells.pop()
                rows.append(cells)
            while rows and not rows[-1]:
                rows.pop()
            if len(rows) > MAX_ROWS or any(len(r) > MAX_COLS for r in rows):
                raise StorageError(f"Sheet '{ws.title}' is too big (limit {MAX_ROWS} rows, "
                                   f"{MAX_COLS} columns).")
            if rows:
                sheets[ws.title] = rows
    except StorageError:
        raise
    except Exception:
        raise StorageError("That file could not be read. Use an .xlsx file "
                           "(in Excel: File > Save As > Excel Workbook).") from None
    if not sheets:
        raise StorageError("The file is empty.")
    return sheets


def find_header_row(rows):
    """The heading row is the first one (of the top 15) that mentions 'name'."""
    for number, row in enumerate(rows[:15]):
        if any("name" in cell.casefold() for cell in row):
            return number
    return 0


def parse_date(text):
    for pattern in DATE_FORMATS:
        try:
            found = datetime.strptime(text, pattern).date()
        except ValueError:
            continue
        if 2000 <= found.year <= 2100:
            return found.isoformat()
    return ""


def is_roll_header(title):
    """Recognize common roll-number and serial-number headings."""
    low = title.casefold().strip()
    if re.fullmatch(r"(?:s\s*#|s\.?\s*no\.?|sr\.?\s*no\.?|serial(?:\s*(?:no\.?|number))?|index)",
                    low):
        return True
    return bool(re.search(r"\broll\b|reg(istration)?\.?\s*(no|#)|"
                          r"student\s*(id|no|number)|admission\s*(no|number)", low))


def guess_columns(rows, header):
    """Suggest a meaning for every column. The teacher can change any of them."""
    width = max(len(r) for r in rows[header:])
    columns, used = [], set()
    for index in range(width):
        title = rows[header][index] if index < len(rows[header]) else ""
        values = [r[index] for r in rows[header + 1:] if index < len(r) and r[index]]
        low = title.casefold()
        col = {"index": index, "letter": get_column_letter(index + 1), "header": title,
               "sample": ", ".join(values[:3]), "role": "ignore", "date": "",
               "title": title, "total": "", "notice": ""}

        if not title:
            if values:
                col["notice"] = "No heading; this column will be skipped."
            columns.append(col)
            continue

        # "Quiz 1 (10)", "Quiz 1 /10" or "Quiz 1 out of 10"
        match = re.search(r"(?:\(\s*/?|/|out of)\s*(\d+(?:\.\d+)?)\s*(?:marks)?\)?\s*$", low)
        if match and not parse_date(title):
            col["total"] = match.group(1)
            col["title"] = title[:match.start()].strip(" -:") or title

        if "roll" not in used and is_roll_header(low):
            col["role"] = "roll"
        elif "name" not in used and "name" in low and "father" not in low:
            col["role"] = "name"
        elif parse_date(title):
            col["role"], col["date"] = "date", parse_date(title)
        elif re.search(r"total|percent|%|present|absent|leave|grade", low):
            pass                                  # calculated columns are skipped
        elif values and "quiz" in low:
            col["role"] = "Quiz"
        elif values and "assign" in low:
            col["role"] = "Assignment"
        elif values and "mid" in low:
            col["role"] = "Midterm"
        elif values and all(v.casefold() in ("p", "a", "l", "present", "absent", "leave")
                            for v in values):
            col["role"] = "date"                  # P/A column: teacher adds the date
            if not col["date"]:
                col["notice"] = "Attendance values found, but a date is needed."
        used.add(col["role"])
        columns.append(col)
    return columns


def build_plan(rows, header, choices):
    """Turn the teacher's column choices into clean data plus a list of problems.

    choices = {column index: {"role": ..., "date": ..., "title": ..., "total": ...}}
    """
    problems, students, dates, tests = [], [], {}, []
    roles = {i: c["role"] for i, c in choices.items()}
    name_cols = [i for i, r in roles.items() if r == "name"]
    roll_cols = [i for i, r in roles.items() if r == "roll"]
    if len(name_cols) != 1 or len(roll_cols) > 1:
        raise StorageError("Choose exactly one Name column, and at most one Roll No column.")

    for i, choice in choices.items():
        letter = get_column_letter(i + 1)
        if choice["role"] == "date":
            day = choice["date"]
            if not day:
                problems.append(f"Column {letter}: enter the date.")
            elif day in dates.values():
                problems.append(f"Column {letter}: the date {day} is used twice.")
            dates[i] = day
        elif choice["role"] in ("Quiz", "Assignment", "Midterm"):
            tests.append({"column": i, "letter": letter, "type": choice["role"],
                          "title": choice["title"].strip(), "total": choice["total"].strip(),
                          "marks": {}})

    for number, row in enumerate(rows[header + 1:], start=header + 2):   # Excel row no.
        def cell(i):
            return row[i] if i < len(row) else ""

        name = cell(name_cols[0])
        if not name or name.casefold() in ("total", "total marks"):
            continue
        key = len(students)
        student = {"row": number, "name": name, "attendance": {},
                   "roll": cell(roll_cols[0]) if roll_cols else ""}
        students.append(student)

        for i, day in dates.items():
            text = cell(i)
            if text in ("", "-"):
                continue
            status = STATUS_WORDS.get(text.casefold())
            if status:
                student["attendance"][day] = status
            else:
                problems.append(f"Cell {get_column_letter(i + 1)}{number}: '{text}' is not "
                                "P, A or L.")

        for test in tests:
            text = cell(test["column"])
            if text.casefold() in ("", "-", "a", "ab", "absent"):
                continue                          # no mark entered
            if "/" in text:                       # "8/10"
                text, _, total = (part.strip() for part in text.partition("/"))
                if not test["total"]:
                    test["total"] = total
                elif total != test["total"]:
                    problems.append(f"Cell {test['letter']}{number}: total {total} differs "
                                    f"from {test['total']}.")
            test["marks"][key] = text

    if not students:
        problems.append("No students were found under the heading row.")
    return {"students": students, "tests": tests, "dates": sorted(dates.values()),
            "problems": problems}
