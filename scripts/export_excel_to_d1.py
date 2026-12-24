"""Export the local Excel classes to a one-time D1 SQL import file."""
import argparse
import json
import os
from pathlib import Path

from accounts import InstructorAccounts
from config import BASE_DIR
from storage import ExcelStorage


def sql_text(value):
    return "'" + str(value).replace("'", "''") + "'"


def insert(table, columns, values):
    names = ", ".join(columns)
    literals = ", ".join(
        "NULL" if value is None else sql_text(value) if isinstance(value, str)
        else str(value)
        for value in values
    )
    return f"INSERT INTO {table} ({names}) VALUES ({literals});"


def statements_for_class(course):
    statements = [insert(
        "classes", ("id", "name", "version", "write_token"),
        (course["id"], course["name"], 1, "migration"),
    )]
    for student in course["students"]:
        statements.append(insert(
            "students", ("class_id", "id", "roll", "name"),
            (course["id"], student["id"], student["roll"], student["name"]),
        ))
    for assessment in course["assessments"]:
        statements.append(insert(
            "assessments", ("class_id", "id", "type", "title", "total"),
            (course["id"], assessment["id"], assessment["type"],
             assessment["title"], float(assessment["total"])),
        ))
    for day, record in course["attendance"].items():
        for student_id, status in record.items():
            statements.append(insert(
                "attendance", ("class_id", "day", "student_id", "status"),
                (course["id"], day, student_id, status),
            ))
    for assessment_id, record in course["marks"].items():
        for student_id, obtained in record.items():
            statements.append(insert(
                "marks", ("class_id", "assessment_id", "student_id", "obtained"),
                (course["id"], assessment_id, student_id, float(obtained)),
            ))
    return statements


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        required=True,
        help="SQL file path outside the project folder (contains student data)",
    )
    args = parser.parse_args()

    output = Path(args.output).expanduser().resolve()
    try:
        output.relative_to(BASE_DIR.resolve())
    except ValueError:
        pass
    else:
        parser.error("Choose a SQL output path outside the project folder.")

    data_dir = Path(os.getenv("DATA_DIR") or BASE_DIR / "data")
    storage = ExcelStorage(data_dir)
    class_ids = storage.class_ids()
    if storage.broken_files:
        parser.error(
            "Some class workbooks could not be read; resolve these before migration: "
            + ", ".join(storage.broken_files)
        )

    statements = []
    for class_id in class_ids:
        statements.extend(statements_for_class(storage.get_class(class_id)))

    accounts = InstructorAccounts(data_dir).backup_records()
    if accounts:
        statements.append(insert(
            "portal_settings", ("name", "value", "version"),
            ("instructors", json.dumps(accounts, ensure_ascii=False, separators=(",", ":")), 1),
        ))

    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with output.open("x", encoding="utf-8", newline="\n") as sql_file:
            sql_file.write("\n".join(statements))
            sql_file.write("\n")
    except FileExistsError:
        parser.error(f"{output} already exists; choose a new path.")

    print(f"Created {len(statements)} SQL statements for {len(class_ids)} classes.")
    print("The SQL file contains student records and instructor password hashes.")
    print("Keep it private and remove it after verifying the Cloudflare migration.")
    print(f"Output: {output}")


if __name__ == "__main__":
    main()
