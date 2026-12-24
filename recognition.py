"""Positive student commendations based on recorded attendance and marks."""


def performance_badges(attendance, marks, attendance_threshold, marks_threshold):
    badges = []
    attendance_percent = attendance["percent"]
    if attendance_percent is not None and attendance_percent >= attendance_threshold:
        badges.append({"label": "Attendance commendation", "percent": attendance_percent})

    for kind, label in (("Quiz", "Quiz achievement"), ("Assignment", "Assignment achievement")):
        recorded = [(obtained, total) for _title, obtained, total in marks.get(kind, [])
                    if obtained is not None and total > 0]
        possible = sum(total for _obtained, total in recorded)
        if possible:
            percent = round(sum(obtained for obtained, _total in recorded) * 100 / possible, 1)
            if percent >= marks_threshold:
                badges.append({"label": label, "percent": percent})
    return badges
