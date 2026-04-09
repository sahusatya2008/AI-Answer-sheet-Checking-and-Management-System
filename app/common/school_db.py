from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

from app.common.config import DATABASE_PATH, ensure_runtime_dirs
from app.common.db import get_marking_scheme, upsert_marking_scheme
from app.common.domain import AnswerType, Role, StrictnessLevel
from app.common.security import hash_password


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def school_cursor() -> Iterator[sqlite3.Cursor]:
    ensure_runtime_dirs()
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    try:
        cursor = connection.cursor()
        yield cursor
        connection.commit()
    finally:
        connection.close()


def _row(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    return dict(row) if row is not None else None


def _rows(rows: List[sqlite3.Row]) -> List[Dict[str, Any]]:
    return [dict(row) for row in rows]


def _table_columns(cursor: sqlite3.Cursor, table: str) -> List[str]:
    return [item["name"] for item in cursor.execute("PRAGMA table_info(%s)" % table).fetchall()]


def _ensure_column(cursor: sqlite3.Cursor, table: str, column: str, definition: str) -> None:
    if column not in _table_columns(cursor, table):
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_school_db() -> None:
    with school_cursor() as cursor:
        cursor.executescript(
            """
            CREATE TABLE IF NOT EXISTS classes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                section TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                homeroom_teacher_id INTEGER,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS class_students (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                class_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(class_id, student_id)
            );

            CREATE TABLE IF NOT EXISTS exam_teachers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exam_id INTEGER NOT NULL,
                teacher_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(exam_id, teacher_id)
            );

            CREATE TABLE IF NOT EXISTS exam_classes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exam_id INTEGER NOT NULL,
                class_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(exam_id, class_id)
            );

            CREATE TABLE IF NOT EXISTS exam_sets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exam_id INTEGER NOT NULL,
                set_code TEXT NOT NULL,
                question_paper_path TEXT NOT NULL,
                question_paper_name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(exam_id, set_code)
            );

            CREATE TABLE IF NOT EXISTS exam_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exam_id INTEGER NOT NULL,
                class_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL,
                set_id INTEGER NOT NULL,
                uploaded_by_admin_id INTEGER NOT NULL,
                answer_sheet_path TEXT NOT NULL,
                answer_sheet_name TEXT NOT NULL,
                answer_text_hint TEXT NOT NULL DEFAULT '',
                extracted_text TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'uploaded',
                report_json TEXT,
                total_score REAL DEFAULT 0,
                max_score REAL DEFAULT 0,
                confidence REAL DEFAULT 0,
                needs_human_review INTEGER NOT NULL DEFAULT 0,
                evaluated_by_teacher_id INTEGER,
                released_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS activity_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor_user_id INTEGER,
                action TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                entity_id INTEGER,
                details_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );
            """
        )
        _ensure_column(cursor, "users", "subject", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(cursor, "users", "roll_number", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(cursor, "users", "phone", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(cursor, "users", "status", "TEXT NOT NULL DEFAULT 'active'")
        _ensure_column(cursor, "users", "profile_notes", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(cursor, "users", "created_by", "INTEGER")

        _ensure_column(cursor, "exams", "description", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(cursor, "exams", "rules_text", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(cursor, "exams", "status", "TEXT NOT NULL DEFAULT 'draft'")
        _ensure_column(cursor, "exams", "created_by", "INTEGER")

        _ensure_column(cursor, "questions", "question_number", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(cursor, "questions", "checking_notes", "TEXT NOT NULL DEFAULT ''")
    seed_school_demo_data()


def seed_school_demo_data() -> None:
    with school_cursor() as cursor:
        now = _utc_now()
        admin = cursor.execute("SELECT * FROM users WHERE email = ?", ("admin@checker.local",)).fetchone()
        if not admin:
            cursor.execute(
                """
                INSERT INTO users(name, email, password_hash, role, created_at, subject, roll_number, phone, status, profile_notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "System Admin",
                    "admin@checker.local",
                    hash_password("Admin@123"),
                    Role.ADMIN.value,
                    now,
                    "",
                    "",
                    "",
                    "active",
                    "Seeded admin account.",
                ),
            )
        teacher = cursor.execute("SELECT * FROM users WHERE email = ?", ("teacher@checker.local",)).fetchone()
        if not teacher:
            cursor.execute(
                """
                INSERT INTO users(name, email, password_hash, role, created_at, subject, roll_number, phone, status, profile_notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "Demo Teacher",
                    "teacher@checker.local",
                    hash_password("Teacher@123"),
                    Role.TEACHER.value,
                    now,
                    "Science",
                    "",
                    "",
                    "active",
                    "Seeded teacher account.",
                ),
            )
        student = cursor.execute("SELECT * FROM users WHERE email = ?", ("student@checker.local",)).fetchone()
        if not student:
            cursor.execute(
                """
                INSERT INTO users(name, email, password_hash, role, created_at, subject, roll_number, phone, status, profile_notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "Demo Student",
                    "student@checker.local",
                    hash_password("Student@123"),
                    Role.STUDENT.value,
                    now,
                    "",
                    "SCI-001",
                    "",
                    "active",
                    "Seeded student account.",
                ),
            )

        teacher_id = cursor.execute("SELECT id FROM users WHERE email = ?", ("teacher@checker.local",)).fetchone()["id"]
        student_id = cursor.execute("SELECT id FROM users WHERE email = ?", ("student@checker.local",)).fetchone()["id"]
        admin_id = cursor.execute("SELECT id FROM users WHERE email = ?", ("admin@checker.local",)).fetchone()["id"]

        cursor.execute(
            "UPDATE users SET subject = COALESCE(NULLIF(subject, ''), 'Science'), status = 'active' WHERE id = ?",
            (teacher_id,),
        )
        cursor.execute(
            "UPDATE users SET roll_number = COALESCE(NULLIF(roll_number, ''), 'SCI-001'), status = 'active' WHERE id = ?",
            (student_id,),
        )

        classroom = cursor.execute("SELECT * FROM classes ORDER BY id LIMIT 1").fetchone()
        if not classroom:
            cursor.execute(
                "INSERT INTO classes(name, section, description, homeroom_teacher_id, created_at) VALUES (?, ?, ?, ?, ?)",
                ("Class 12", "A", "Seeded science class", teacher_id, now),
            )
            class_id = cursor.lastrowid
        else:
            class_id = classroom["id"]

        cursor.execute(
            "INSERT OR IGNORE INTO class_students(class_id, student_id, created_at) VALUES (?, ?, ?)",
            (class_id, student_id, now),
        )

        exam = cursor.execute("SELECT * FROM exams ORDER BY id LIMIT 1").fetchone()
        if not exam:
            cursor.execute(
                """
                INSERT INTO exams(title, subject, strictness, teacher_id, created_at, description, rules_text, status, created_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "AI Evaluation Demo Exam",
                    "Science",
                    StrictnessLevel.BALANCED.value,
                    teacher_id,
                    now,
                    "Seeded demo exam for platform walkthrough.",
                    "Award partial marks when concept flow is correct. Keep deductions explainable.",
                    "published",
                    admin_id,
                ),
            )
            exam_id = cursor.lastrowid
        else:
            exam_id = exam["id"]
            cursor.execute(
                """
                UPDATE exams
                SET description = CASE WHEN description = '' THEN ? ELSE description END,
                    rules_text = CASE WHEN rules_text = '' THEN ? ELSE rules_text END,
                    status = CASE WHEN status = '' THEN 'published' ELSE status END
                WHERE id = ?
                """,
                (
                    "Seeded demo exam for platform walkthrough.",
                    "Award partial marks when concept flow is correct. Keep deductions explainable.",
                    exam_id,
                ),
            )

        cursor.execute(
            "INSERT OR IGNORE INTO exam_teachers(exam_id, teacher_id, created_at) VALUES (?, ?, ?)",
            (exam_id, teacher_id, now),
        )
        cursor.execute(
            "INSERT OR IGNORE INTO exam_classes(exam_id, class_id, created_at) VALUES (?, ?, ?)",
            (exam_id, class_id, now),
        )

        existing_set = cursor.execute(
            "SELECT * FROM exam_sets WHERE exam_id = ? AND set_code = ?",
            (exam_id, "A"),
        ).fetchone()
        if not existing_set:
            cursor.execute(
                """
                INSERT INTO exam_sets(exam_id, set_code, question_paper_path, question_paper_name, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (exam_id, "A", "", "Pending upload", now),
            )

        question = cursor.execute("SELECT * FROM questions WHERE exam_id = ? ORDER BY id LIMIT 1", (exam_id,)).fetchone()
        if question:
            if not question["question_number"]:
                cursor.execute("UPDATE questions SET question_number = 'Q1' WHERE id = ?", (question["id"],))
        else:
            cursor.execute(
                """
                INSERT INTO questions(exam_id, prompt, model_answer, answer_type, max_marks, created_at, question_number, checking_notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    exam_id,
                    "Explain the water cycle and why evaporation matters.",
                    "The water cycle includes evaporation, condensation, precipitation, and collection. Evaporation matters because it moves water into the atmosphere and starts the cycle.",
                    AnswerType.SUBJECTIVE.value,
                    10.0,
                    now,
                    "Q1",
                    "Reward accurate concept coverage and logical explanation.",
                ),
            )
            question_id = cursor.lastrowid
            if not get_marking_scheme(question_id):
                upsert_marking_scheme(
                    question_id,
                    {
                        "question_id": question_id,
                        "strictness": StrictnessLevel.BALANCED.value,
                        "partial_marking": True,
                        "max_marks": 10.0,
                        "steps": [
                            {"name": "cycle_definition", "marks": 3.0, "description": "Defines the water cycle."},
                            {"name": "evaporation_role", "marks": 3.0, "description": "Explains the role of evaporation."},
                            {"name": "remaining_stages", "marks": 2.0, "description": "Mentions the other stages."},
                            {"name": "clarity", "marks": 2.0, "description": "Clear explanation and structure."},
                        ],
                        "rubric_weights": {
                            "correctness": 0.4,
                            "completeness": 0.3,
                            "clarity": 0.15,
                            "logical_structure": 0.15,
                        },
                    },
                )


def log_activity(actor_user_id: Optional[int], action: str, entity_type: str, entity_id: Optional[int], details: Dict[str, Any]) -> None:
    with school_cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO activity_logs(actor_user_id, action, entity_type, entity_id, details_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (actor_user_id, action, entity_type, entity_id, json.dumps(details), _utc_now()),
        )


def list_activity_logs(limit: int = 200) -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT l.*, u.name AS actor_name, u.role AS actor_role
            FROM activity_logs l
            LEFT JOIN users u ON u.id = l.actor_user_id
            ORDER BY l.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        payload = _rows(rows)
        for item in payload:
            item["details_json"] = json.loads(item["details_json"] or "{}")
        return payload


def list_managed_users(role: Optional[str] = None) -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        if role:
            rows = cursor.execute(
                """
                SELECT id, name, email, role, subject, roll_number, phone, status, profile_notes, created_at
                FROM users
                WHERE role = ?
                ORDER BY name
                """,
                (role,),
            ).fetchall()
        else:
            rows = cursor.execute(
                """
                SELECT id, name, email, role, subject, roll_number, phone, status, profile_notes, created_at
                FROM users
                ORDER BY role, name
                """
            ).fetchall()
        return _rows(rows)


def create_managed_user(
    name: str,
    email: str,
    password: str,
    role: str,
    subject: str = "",
    roll_number: str = "",
    phone: str = "",
    status: str = "active",
    profile_notes: str = "",
    created_by: Optional[int] = None,
) -> Dict[str, Any]:
    try:
        with school_cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO users(name, email, password_hash, role, created_at, subject, roll_number, phone, status, profile_notes, created_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    email.lower(),
                    hash_password(password),
                    role,
                    _utc_now(),
                    subject,
                    roll_number,
                    phone,
                    status,
                    profile_notes,
                    created_by,
                ),
            )
            user_id = cursor.lastrowid
    except sqlite3.IntegrityError as exc:
        raise ValueError("A user with that email already exists.") from exc
    return get_managed_user(user_id) or {}


def get_managed_user(user_id: int) -> Optional[Dict[str, Any]]:
    with school_cursor() as cursor:
        row = cursor.execute(
            """
            SELECT id, name, email, role, subject, roll_number, phone, status, profile_notes, created_at
            FROM users
            WHERE id = ?
            """,
            (user_id,),
        ).fetchone()
        return _row(row)


def update_managed_user(
    user_id: int,
    *,
    name: str,
    email: str,
    subject: str = "",
    roll_number: str = "",
    phone: str = "",
    status: str = "active",
    profile_notes: str = "",
    password: str = "",
) -> None:
    with school_cursor() as cursor:
        if password:
            cursor.execute(
                """
                UPDATE users
                SET name = ?, email = ?, subject = ?, roll_number = ?, phone = ?, status = ?, profile_notes = ?, password_hash = ?
                WHERE id = ?
                """,
                (name, email.lower(), subject, roll_number, phone, status, profile_notes, hash_password(password), user_id),
            )
        else:
            cursor.execute(
                """
                UPDATE users
                SET name = ?, email = ?, subject = ?, roll_number = ?, phone = ?, status = ?, profile_notes = ?
                WHERE id = ?
                """,
                (name, email.lower(), subject, roll_number, phone, status, profile_notes, user_id),
            )


def list_students() -> List[Dict[str, Any]]:
    return list_managed_users(Role.STUDENT.value)


def list_teachers() -> List[Dict[str, Any]]:
    return list_managed_users(Role.TEACHER.value)


def create_class_room(name: str, section: str, description: str, homeroom_teacher_id: Optional[int] = None) -> Dict[str, Any]:
    with school_cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO classes(name, section, description, homeroom_teacher_id, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (name, section, description, homeroom_teacher_id, _utc_now()),
        )
        class_id = cursor.lastrowid
    return get_class_room(class_id) or {}


def update_class_room(class_id: int, name: str, section: str, description: str, homeroom_teacher_id: Optional[int]) -> None:
    with school_cursor() as cursor:
        cursor.execute(
            """
            UPDATE classes
            SET name = ?, section = ?, description = ?, homeroom_teacher_id = ?
            WHERE id = ?
            """,
            (name, section, description, homeroom_teacher_id, class_id),
        )


def list_class_rooms() -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT c.*, u.name AS homeroom_teacher_name,
                   (SELECT COUNT(*) FROM class_students cs WHERE cs.class_id = c.id) AS student_count
            FROM classes c
            LEFT JOIN users u ON u.id = c.homeroom_teacher_id
            ORDER BY c.name, c.section
            """
        ).fetchall()
        return _rows(rows)


def get_class_room(class_id: int) -> Optional[Dict[str, Any]]:
    with school_cursor() as cursor:
        row = cursor.execute(
            """
            SELECT c.*, u.name AS homeroom_teacher_name
            FROM classes c
            LEFT JOIN users u ON u.id = c.homeroom_teacher_id
            WHERE c.id = ?
            """,
            (class_id,),
        ).fetchone()
        return _row(row)


def add_student_to_class(class_id: int, student_id: int) -> None:
    with school_cursor() as cursor:
        cursor.execute(
            "INSERT OR IGNORE INTO class_students(class_id, student_id, created_at) VALUES (?, ?, ?)",
            (class_id, student_id, _utc_now()),
        )


def remove_student_from_class(class_id: int, student_id: int) -> None:
    with school_cursor() as cursor:
        cursor.execute("DELETE FROM class_students WHERE class_id = ? AND student_id = ?", (class_id, student_id))


def list_students_for_class(class_id: int) -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT u.id, u.name, u.email, u.roll_number, u.status, u.phone
            FROM class_students cs
            JOIN users u ON u.id = cs.student_id
            WHERE cs.class_id = ?
            ORDER BY u.name
            """,
            (class_id,),
        ).fetchall()
        return _rows(rows)


def list_classes_for_student(student_id: int) -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT c.*
            FROM class_students cs
            JOIN classes c ON c.id = cs.class_id
            WHERE cs.student_id = ?
            ORDER BY c.name, c.section
            """,
            (student_id,),
        ).fetchall()
        return _rows(rows)


def list_classes_for_teacher(teacher_id: int) -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT DISTINCT c.*, u.name AS homeroom_teacher_name
            FROM classes c
            LEFT JOIN users u ON u.id = c.homeroom_teacher_id
            LEFT JOIN exam_classes ec ON ec.class_id = c.id
            LEFT JOIN exam_teachers et ON et.exam_id = ec.exam_id
            WHERE c.homeroom_teacher_id = ? OR et.teacher_id = ?
            ORDER BY c.name, c.section
            """,
            (teacher_id, teacher_id),
        ).fetchall()
        return _rows(rows)


def create_managed_exam(
    title: str,
    subject: str,
    strictness: str,
    primary_teacher_id: int,
    description: str = "",
    rules_text: str = "",
    status: str = "draft",
    created_by: Optional[int] = None,
) -> Dict[str, Any]:
    with school_cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO exams(title, subject, strictness, teacher_id, created_at, description, rules_text, status, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (title, subject, strictness, primary_teacher_id, _utc_now(), description, rules_text, status, created_by),
        )
        exam_id = cursor.lastrowid
        cursor.execute(
            "INSERT OR IGNORE INTO exam_teachers(exam_id, teacher_id, created_at) VALUES (?, ?, ?)",
            (exam_id, primary_teacher_id, _utc_now()),
        )
    return get_managed_exam(exam_id) or {}


def update_managed_exam(
    exam_id: int,
    *,
    title: str,
    subject: str,
    strictness: str,
    primary_teacher_id: int,
    description: str,
    rules_text: str,
    status: str,
) -> None:
    with school_cursor() as cursor:
        cursor.execute(
            """
            UPDATE exams
            SET title = ?, subject = ?, strictness = ?, teacher_id = ?, description = ?, rules_text = ?, status = ?
            WHERE id = ?
            """,
            (title, subject, strictness, primary_teacher_id, description, rules_text, status, exam_id),
        )
        cursor.execute(
            "INSERT OR IGNORE INTO exam_teachers(exam_id, teacher_id, created_at) VALUES (?, ?, ?)",
            (exam_id, primary_teacher_id, _utc_now()),
        )


def get_managed_exam(exam_id: int) -> Optional[Dict[str, Any]]:
    with school_cursor() as cursor:
        row = cursor.execute(
            """
            SELECT e.*, u.name AS primary_teacher_name
            FROM exams e
            LEFT JOIN users u ON u.id = e.teacher_id
            WHERE e.id = ?
            """,
            (exam_id,),
        ).fetchone()
        return _row(row)


def list_managed_exams() -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT e.*, u.name AS primary_teacher_name,
                   (SELECT COUNT(*) FROM exam_teachers et WHERE et.exam_id = e.id) AS teacher_count,
                   (SELECT COUNT(*) FROM exam_classes ec WHERE ec.exam_id = e.id) AS class_count,
                   (SELECT COUNT(*) FROM exam_attempts ea WHERE ea.exam_id = e.id) AS attempt_count
            FROM exams e
            LEFT JOIN users u ON u.id = e.teacher_id
            ORDER BY e.id DESC
            """
        ).fetchall()
        return _rows(rows)


def assign_teacher_to_exam(exam_id: int, teacher_id: int) -> None:
    with school_cursor() as cursor:
        cursor.execute(
            "INSERT OR IGNORE INTO exam_teachers(exam_id, teacher_id, created_at) VALUES (?, ?, ?)",
            (exam_id, teacher_id, _utc_now()),
        )


def assign_class_to_exam(exam_id: int, class_id: int) -> None:
    with school_cursor() as cursor:
        cursor.execute(
            "INSERT OR IGNORE INTO exam_classes(exam_id, class_id, created_at) VALUES (?, ?, ?)",
            (exam_id, class_id, _utc_now()),
        )


def list_exam_teachers(exam_id: int) -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT u.id, u.name, u.email, u.subject, u.phone
            FROM exam_teachers et
            JOIN users u ON u.id = et.teacher_id
            WHERE et.exam_id = ?
            ORDER BY u.name
            """,
            (exam_id,),
        ).fetchall()
        return _rows(rows)


def list_exam_classes(exam_id: int) -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT c.*, u.name AS homeroom_teacher_name,
                   (SELECT COUNT(*) FROM class_students cs WHERE cs.class_id = c.id) AS student_count
            FROM exam_classes ec
            JOIN classes c ON c.id = ec.class_id
            LEFT JOIN users u ON u.id = c.homeroom_teacher_id
            WHERE ec.exam_id = ?
            ORDER BY c.name, c.section
            """,
            (exam_id,),
        ).fetchall()
        return _rows(rows)


def create_exam_set(exam_id: int, set_code: str, question_paper_path: str, question_paper_name: str) -> Dict[str, Any]:
    with school_cursor() as cursor:
        cursor.execute(
            """
            INSERT OR REPLACE INTO exam_sets(exam_id, set_code, question_paper_path, question_paper_name, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (exam_id, set_code.upper(), question_paper_path, question_paper_name, _utc_now()),
        )
        row = cursor.execute(
            "SELECT * FROM exam_sets WHERE exam_id = ? AND set_code = ?",
            (exam_id, set_code.upper()),
        ).fetchone()
        return dict(row)


def list_exam_sets(exam_id: int) -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT *
            FROM exam_sets
            WHERE exam_id = ?
            ORDER BY set_code
            """,
            (exam_id,),
        ).fetchall()
        return _rows(rows)


def get_exam_set(set_id: int) -> Optional[Dict[str, Any]]:
    with school_cursor() as cursor:
        row = cursor.execute("SELECT * FROM exam_sets WHERE id = ?", (set_id,)).fetchone()
        return _row(row)


def create_exam_question(
    exam_id: int,
    question_number: str,
    prompt: str,
    model_answer: str,
    answer_type: str,
    max_marks: float,
    checking_notes: str = "",
) -> Dict[str, Any]:
    with school_cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO questions(exam_id, prompt, model_answer, answer_type, max_marks, created_at, question_number, checking_notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (exam_id, prompt, model_answer, answer_type, max_marks, _utc_now(), question_number, checking_notes),
        )
        question_id = cursor.lastrowid
        row = cursor.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
        return dict(row)


def list_exam_questions(exam_id: int) -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT *
            FROM questions
            WHERE exam_id = ?
            ORDER BY id
            """,
            (exam_id,),
        ).fetchall()
        return _rows(rows)


def create_exam_attempt(
    exam_id: int,
    class_id: int,
    student_id: int,
    set_id: int,
    uploaded_by_admin_id: int,
    answer_sheet_path: str,
    answer_sheet_name: str,
    answer_text_hint: str = "",
) -> Dict[str, Any]:
    with school_cursor() as cursor:
        now = _utc_now()
        cursor.execute(
            """
            INSERT INTO exam_attempts(
                exam_id, class_id, student_id, set_id, uploaded_by_admin_id, answer_sheet_path, answer_sheet_name,
                answer_text_hint, extracted_text, status, report_json, total_score, max_score, confidence,
                needs_human_review, evaluated_by_teacher_id, released_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                exam_id,
                class_id,
                student_id,
                set_id,
                uploaded_by_admin_id,
                answer_sheet_path,
                answer_sheet_name,
                answer_text_hint,
                "",
                "uploaded",
                None,
                0,
                0,
                0,
                0,
                None,
                None,
                now,
                now,
            ),
        )
        attempt_id = cursor.lastrowid
    return get_exam_attempt(attempt_id) or {}


def update_exam_attempt_status(attempt_id: int, status: str, extracted_text: Optional[str] = None) -> None:
    with school_cursor() as cursor:
        if extracted_text is None:
            cursor.execute(
                "UPDATE exam_attempts SET status = ?, updated_at = ? WHERE id = ?",
                (status, _utc_now(), attempt_id),
            )
        else:
            cursor.execute(
                "UPDATE exam_attempts SET status = ?, extracted_text = ?, updated_at = ? WHERE id = ?",
                (status, extracted_text, _utc_now(), attempt_id),
            )


def save_exam_attempt_report(
    attempt_id: int,
    extracted_text: str,
    report_json: Dict[str, Any],
    evaluated_by_teacher_id: int,
    release: bool = False,
) -> None:
    totals = report_json.get("totals", {})
    with school_cursor() as cursor:
        cursor.execute(
            """
            UPDATE exam_attempts
            SET extracted_text = ?, status = ?, report_json = ?, total_score = ?, max_score = ?, confidence = ?,
                needs_human_review = ?, evaluated_by_teacher_id = ?, released_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                extracted_text,
                "released" if release else "evaluated",
                json.dumps(report_json),
                totals.get("score", 0),
                totals.get("max_score", 0),
                totals.get("confidence", 0),
                1 if totals.get("needs_human_review") else 0,
                evaluated_by_teacher_id,
                _utc_now() if release else None,
                _utc_now(),
                attempt_id,
            ),
        )


def release_exam_attempt(attempt_id: int, teacher_id: int) -> None:
    with school_cursor() as cursor:
        cursor.execute(
            """
            UPDATE exam_attempts
            SET status = 'released', evaluated_by_teacher_id = ?, released_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (teacher_id, _utc_now(), _utc_now(), attempt_id),
        )


def get_exam_attempt(attempt_id: int) -> Optional[Dict[str, Any]]:
    with school_cursor() as cursor:
        row = cursor.execute(
            """
            SELECT ea.*,
                   e.title AS exam_title,
                   e.subject AS exam_subject,
                   e.description AS exam_description,
                   e.rules_text AS exam_rules_text,
                   e.status AS exam_status,
                   c.name AS class_name,
                   c.section AS class_section,
                   s.name AS student_name,
                   s.roll_number AS student_roll_number,
                   up.name AS uploaded_by_admin_name,
                   t.name AS evaluated_by_teacher_name,
                   es.set_code AS set_code,
                   es.question_paper_path AS question_paper_path,
                   es.question_paper_name AS question_paper_name
            FROM exam_attempts ea
            JOIN exams e ON e.id = ea.exam_id
            JOIN classes c ON c.id = ea.class_id
            JOIN users s ON s.id = ea.student_id
            LEFT JOIN users up ON up.id = ea.uploaded_by_admin_id
            LEFT JOIN users t ON t.id = ea.evaluated_by_teacher_id
            LEFT JOIN exam_sets es ON es.id = ea.set_id
            WHERE ea.id = ?
            """,
            (attempt_id,),
        ).fetchone()
        if not row:
            return None
        payload = dict(row)
        if payload.get("report_json"):
            payload["report_json"] = json.loads(payload["report_json"])
        return payload


def list_exam_attempts(
    exam_id: Optional[int] = None,
    class_id: Optional[int] = None,
    student_id: Optional[int] = None,
    teacher_id: Optional[int] = None,
    released_only: Optional[bool] = None,
) -> List[Dict[str, Any]]:
    conditions = []
    params: List[Any] = []
    if exam_id is not None:
        conditions.append("ea.exam_id = ?")
        params.append(exam_id)
    if class_id is not None:
        conditions.append("ea.class_id = ?")
        params.append(class_id)
    if student_id is not None:
        conditions.append("ea.student_id = ?")
        params.append(student_id)
    if teacher_id is not None:
        conditions.append("et.teacher_id = ?")
        params.append(teacher_id)
    if released_only is True:
        conditions.append("ea.status = 'released'")
    if released_only is False:
        conditions.append("ea.status != 'released'")
    where_sql = ""
    if conditions:
        where_sql = "WHERE " + " AND ".join(conditions)
    with school_cursor() as cursor:
        rows = cursor.execute(
            f"""
            SELECT DISTINCT ea.id, ea.exam_id, ea.class_id, ea.student_id, ea.status, ea.total_score, ea.max_score,
                   ea.confidence, ea.needs_human_review, ea.answer_sheet_name, ea.created_at, ea.released_at,
                   e.title AS exam_title, e.subject AS exam_subject,
                   c.name AS class_name, c.section AS class_section,
                   s.name AS student_name, s.roll_number AS student_roll_number,
                   es.set_code AS set_code
            FROM exam_attempts ea
            JOIN exams e ON e.id = ea.exam_id
            JOIN classes c ON c.id = ea.class_id
            JOIN users s ON s.id = ea.student_id
            LEFT JOIN exam_sets es ON es.id = ea.set_id
            LEFT JOIN exam_teachers et ON et.exam_id = ea.exam_id
            {where_sql}
            ORDER BY ea.updated_at DESC, ea.id DESC
            """,
            tuple(params),
        ).fetchall()
        return _rows(rows)


def list_teacher_exam_overview(teacher_id: int) -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT e.*, u.name AS primary_teacher_name,
                   (SELECT COUNT(*) FROM exam_classes ec WHERE ec.exam_id = e.id) AS class_count,
                   (SELECT COUNT(*) FROM exam_attempts ea WHERE ea.exam_id = e.id) AS attempt_count,
                   (SELECT COUNT(*) FROM exam_attempts ea WHERE ea.exam_id = e.id AND ea.status = 'released') AS released_count
            FROM exam_teachers et
            JOIN exams e ON e.id = et.exam_id
            LEFT JOIN users u ON u.id = e.teacher_id
            WHERE et.teacher_id = ?
            ORDER BY e.id DESC
            """,
            (teacher_id,),
        ).fetchall()
        return _rows(rows)


def list_exam_roster(exam_id: int) -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT c.id AS class_id, c.name AS class_name, c.section AS class_section,
                   u.id AS student_id, u.name AS student_name, u.roll_number,
                   (
                       SELECT ea.id
                       FROM exam_attempts ea
                       WHERE ea.exam_id = ? AND ea.class_id = c.id AND ea.student_id = u.id
                       ORDER BY ea.id DESC
                       LIMIT 1
                   ) AS latest_attempt_id
            FROM exam_classes ec
            JOIN classes c ON c.id = ec.class_id
            JOIN class_students cs ON cs.class_id = c.id
            JOIN users u ON u.id = cs.student_id
            WHERE ec.exam_id = ?
            ORDER BY c.name, c.section, u.name
            """,
            (exam_id, exam_id),
        ).fetchall()
        roster = _rows(rows)
        for item in roster:
            if item["latest_attempt_id"]:
                latest = get_exam_attempt(int(item["latest_attempt_id"]))
                if latest:
                    item["attempt_status"] = latest["status"]
                    item["attempt_score"] = latest["total_score"]
                    item["attempt_max_score"] = latest["max_score"]
                    item["attempt_confidence"] = latest["confidence"]
                    item["attempt_set_code"] = latest["set_code"]
                else:
                    item["attempt_status"] = "not_uploaded"
            else:
                item["attempt_status"] = "not_uploaded"
        return roster


def get_latest_exam_attempt(exam_id: int, student_id: int) -> Optional[Dict[str, Any]]:
    with school_cursor() as cursor:
        row = cursor.execute(
            """
            SELECT id
            FROM exam_attempts
            WHERE exam_id = ? AND student_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (exam_id, student_id),
        ).fetchone()
        if not row:
            return None
        return get_exam_attempt(row["id"])


def list_student_exam_view(student_id: int) -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT DISTINCT e.id AS exam_id, e.title, e.subject, e.status AS exam_status, e.description, e.rules_text,
                   c.id AS class_id, c.name AS class_name, c.section AS class_section
            FROM class_students cs
            JOIN exam_classes ec ON ec.class_id = cs.class_id
            JOIN exams e ON e.id = ec.exam_id
            JOIN classes c ON c.id = ec.class_id
            WHERE cs.student_id = ?
            ORDER BY e.id DESC
            """,
            (student_id,),
        ).fetchall()
        payload = _rows(rows)
        for item in payload:
            latest = get_latest_exam_attempt(item["exam_id"], student_id)
            if latest:
                item["attempt"] = latest
                item["attempt_status"] = latest["status"]
            else:
                item["attempt"] = None
                item["attempt_status"] = "not_attempted"
        return payload


def list_student_attempts(student_id: int) -> List[Dict[str, Any]]:
    return list_exam_attempts(student_id=student_id)


def list_review_queue() -> List[Dict[str, Any]]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT ea.id, ea.status, ea.confidence, ea.total_score AS score, ea.max_score,
                   e.title AS exam_title, s.name AS student_name, c.name AS class_name, c.section AS class_section
            FROM exam_attempts ea
            JOIN exams e ON e.id = ea.exam_id
            JOIN users s ON s.id = ea.student_id
            JOIN classes c ON c.id = ea.class_id
            WHERE ea.needs_human_review = 1
            ORDER BY ea.confidence ASC, ea.id DESC
            """
        ).fetchall()
        return _rows(rows)


def list_peer_attempt_texts(exam_id: int, exclude_attempt_id: int) -> List[str]:
    with school_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT extracted_text
            FROM exam_attempts
            WHERE exam_id = ? AND id != ? AND extracted_text != ''
            ORDER BY id DESC
            LIMIT 25
            """,
            (exam_id, exclude_attempt_id),
        ).fetchall()
        return [row["extracted_text"] for row in rows]


def get_student_profile_detail(student_id: int) -> Dict[str, Any]:
    return {
        "user": get_managed_user(student_id),
        "classes": list_classes_for_student(student_id),
        "attempts": list_student_attempts(student_id),
    }


def get_teacher_profile_detail(teacher_id: int) -> Dict[str, Any]:
    return {
        "user": get_managed_user(teacher_id),
        "classes": list_classes_for_teacher(teacher_id),
        "exams": list_teacher_exam_overview(teacher_id),
    }


def get_class_management_detail(class_id: int) -> Dict[str, Any]:
    with school_cursor() as cursor:
        exam_rows = cursor.execute(
            """
            SELECT e.id, e.title, e.subject, e.status
            FROM exam_classes ec
            JOIN exams e ON e.id = ec.exam_id
            WHERE ec.class_id = ?
            ORDER BY e.id DESC
            """,
            (class_id,),
        ).fetchall()
    return {
        "classroom": get_class_room(class_id),
        "students": list_students_for_class(class_id),
        "exams": _rows(exam_rows),
    }


def get_exam_management_detail(exam_id: int) -> Dict[str, Any]:
    return {
        "exam": get_managed_exam(exam_id),
        "teachers": list_exam_teachers(exam_id),
        "classes": list_exam_classes(exam_id),
        "sets": list_exam_sets(exam_id),
        "questions": list_exam_questions(exam_id),
        "attempts": list_exam_attempts(exam_id=exam_id),
        "roster": list_exam_roster(exam_id),
    }
