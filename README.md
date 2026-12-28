# MIMS Attendance & Marks Portal

A web application for recording student attendance and marks at the
Modern Institute of Medical Sciences (MIMS).

## Why this project
It replaces separate Excel registers with one simple portal for teachers, and gives
students an easy way to check their own record.

## Features
**For teachers**
- Manage classes and students
- Mark daily attendance as Present, Absent or Leave, with "Mark All Present"
- Record quiz, assignment and midterm marks
- View a gradebook for each class
- Import existing Excel registers, with a preview before saving
- Download Excel copies and backups

**For students**
- Search by name after choosing the class and instructor
- View attendance, marks and commendations (read-only)

**For the portal owner**
- Create instructor accounts and assign classes to them

## How it works
```
Teacher / Student  ->  Flask application  ->  Excel workbook (one per class)
```
Only logged-in teachers can change records. The student pages are read-only.

## Built with
Python, Flask, openpyxl, Bootstrap 5, HTML, CSS and JavaScript.

## Run it locally
1. Install the packages: `pip install -r requirements-render.txt`
2. Copy `.env.example` to `.env` and fill in your own private values.
3. Start the app: `python app.py`
4. Open http://127.0.0.1:5000

## Privacy
Never commit `.env`, student spreadsheets or backups. Use made-up names in screenshots
and examples. Student records should only be published with the institute's permission.

## Author
Developed by Riaz Ijaz.

&copy; 2026 Riaz Ijaz. All Rights Reserved.
