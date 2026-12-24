CREATE TABLE IF NOT EXISTS classes (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    write_token TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
) STRICT;

CREATE TABLE IF NOT EXISTS students (
    class_id TEXT NOT NULL,
    id TEXT NOT NULL,
    roll TEXT NOT NULL,
    name TEXT NOT NULL,
    PRIMARY KEY (class_id, id),
    FOREIGN KEY (class_id) REFERENCES classes(id) ON DELETE CASCADE
) STRICT;

CREATE TABLE IF NOT EXISTS attendance (
    class_id TEXT NOT NULL,
    day TEXT NOT NULL,
    student_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Present', 'Absent', 'Leave')),
    PRIMARY KEY (class_id, day, student_id),
    FOREIGN KEY (class_id, student_id) REFERENCES students(class_id, id) ON DELETE CASCADE
) STRICT;

CREATE TABLE IF NOT EXISTS assessments (
    class_id TEXT NOT NULL,
    id TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('Quiz', 'Assignment', 'Midterm')),
    title TEXT NOT NULL,
    total REAL NOT NULL CHECK (total > 0),
    PRIMARY KEY (class_id, id),
    FOREIGN KEY (class_id) REFERENCES classes(id) ON DELETE CASCADE
) STRICT;

CREATE TABLE IF NOT EXISTS marks (
    class_id TEXT NOT NULL,
    assessment_id TEXT NOT NULL,
    student_id TEXT NOT NULL,
    obtained REAL NOT NULL CHECK (obtained >= 0),
    PRIMARY KEY (class_id, assessment_id, student_id),
    FOREIGN KEY (class_id, assessment_id) REFERENCES assessments(class_id, id)
        ON DELETE CASCADE,
    FOREIGN KEY (class_id, student_id) REFERENCES students(class_id, id)
        ON DELETE CASCADE
) STRICT;

CREATE TABLE IF NOT EXISTS portal_settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL CHECK (json_valid(value)),
    version INTEGER NOT NULL CHECK (version > 0),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
) STRICT;
