from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

from app.common.config import DATABASE_PATH, ensure_runtime_dirs
from app.common.domain import AnswerType, Role, StrictnessLevel
from app.common.security import hash_password


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def db_cursor() -> Iterator[sqlite3.Cursor]:
    ensure_runtime_dirs()
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    try:
        cursor = connection.cursor()
        yield cursor
        connection.commit()
    finally:
        connection.close()


def init_db() -> None:
    with db_cursor() as cursor:
        cursor.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS exams (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                subject TEXT NOT NULL,
                strictness TEXT NOT NULL,
                teacher_id INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exam_id INTEGER NOT NULL,
                prompt TEXT NOT NULL,
                model_answer TEXT NOT NULL,
                answer_type TEXT NOT NULL,
                max_marks REAL NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS marking_schemes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                question_id INTEGER NOT NULL UNIQUE,
                scheme_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                question_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL,
                source_type TEXT NOT NULL,
                original_answer TEXT NOT NULL,
                extracted_text TEXT DEFAULT '',
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS evaluations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                submission_id INTEGER NOT NULL UNIQUE,
                score REAL NOT NULL,
                max_score REAL NOT NULL,
                confidence REAL NOT NULL,
                needs_human_review INTEGER NOT NULL,
                evaluation_json TEXT NOT NULL,
                feedback_json TEXT NOT NULL,
                plagiarism_json TEXT NOT NULL,
                audit_log_path TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
    seed_demo_data()


def row_to_dict(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    return dict(row) if row is not None else None


def seed_demo_data() -> None:
    with db_cursor() as cursor:
        existing = cursor.execute("SELECT COUNT(*) AS total FROM users").fetchone()["total"]
        if existing:
            return
        now = _utc_now()
        teacher_password = hash_password("Teacher@123")
        student_password = hash_password("Student@123")
        admin_password = hash_password("Admin@123")
        cursor.execute(
            "INSERT INTO users(name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
            ("System Admin", "admin@checker.local", admin_password, Role.ADMIN.value, now),
        )
        cursor.execute(
            "INSERT INTO users(name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
            ("Demo Teacher", "teacher@checker.local", teacher_password, Role.TEACHER.value, now),
        )
        cursor.execute(
            "INSERT INTO users(name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
            ("Demo Student", "student@checker.local", student_password, Role.STUDENT.value, now),
        )
        teacher_id = cursor.execute("SELECT id FROM users WHERE email = ?", ("teacher@checker.local",)).fetchone()["id"]
        cursor.execute(
            "INSERT INTO exams(title, subject, strictness, teacher_id, created_at) VALUES (?, ?, ?, ?, ?)",
            ("AI Evaluation Demo Exam", "Science", StrictnessLevel.BALANCED.value, teacher_id, now),
        )
        exam_id = cursor.lastrowid
        cursor.execute(
            """
            INSERT INTO questions(exam_id, prompt, model_answer, answer_type, max_marks, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                exam_id,
                "Explain the water cycle and why evaporation matters.",
                "The water cycle describes evaporation, condensation, precipitation, and collection. Evaporation is essential because it moves water from the earth's surface into the atmosphere and starts the cycle.",
                AnswerType.SUBJECTIVE.value,
                10.0,
                now,
            ),
        )
        question_id = cursor.lastrowid
        scheme = {
            "question_id": question_id,
            "strictness": StrictnessLevel.BALANCED.value,
            "partial_marking": True,
            "max_marks": 10.0,
            "steps": [
                {"name": "cycle_definition", "marks": 3.0, "description": "Defines the overall cycle."},
                {"name": "evaporation_role", "marks": 3.0, "description": "Explains evaporation."},
                {"name": "remaining_stages", "marks": 2.0, "description": "Mentions condensation and precipitation."},
                {"name": "clarity", "marks": 2.0, "description": "Clear reasoning and structure."},
            ],
            "rubric_weights": {
                "correctness": 0.4,
                "completeness": 0.3,
                "clarity": 0.15,
                "logical_structure": 0.15,
            },
        }
        cursor.execute(
            "INSERT INTO marking_schemes(question_id, scheme_json, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (question_id, json.dumps(scheme), now, now),
        )


def create_user(name: str, email: str, password_hash_value: str, role: str) -> Dict[str, Any]:
    with db_cursor() as cursor:
        cursor.execute(
            "INSERT INTO users(name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
            (name, email.lower(), password_hash_value, role, _utc_now()),
        )
        user_id = cursor.lastrowid
        row = cursor.execute("SELECT id, name, email, role FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row)


def get_user_by_email(email: str) -> Optional[Dict[str, Any]]:
    with db_cursor() as cursor:
        return row_to_dict(cursor.execute("SELECT * FROM users WHERE email = ?", (email.lower(),)).fetchone())


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    with db_cursor() as cursor:
        return row_to_dict(cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())


def list_users() -> List[Dict[str, Any]]:
    with db_cursor() as cursor:
        rows = cursor.execute("SELECT id, name, email, role, created_at FROM users ORDER BY id").fetchall()
        return [dict(row) for row in rows]


def list_exams_for_user(role: str, user_id: int) -> List[Dict[str, Any]]:
    with db_cursor() as cursor:
        if role == Role.TEACHER.value:
            rows = cursor.execute("SELECT * FROM exams WHERE teacher_id = ? ORDER BY id DESC", (user_id,)).fetchall()
        else:
            rows = cursor.execute("SELECT * FROM exams ORDER BY id DESC").fetchall()
        return [dict(row) for row in rows]


def create_exam(title: str, subject: str, strictness: str, teacher_id: int) -> Dict[str, Any]:
    with db_cursor() as cursor:
        cursor.execute(
            "INSERT INTO exams(title, subject, strictness, teacher_id, created_at) VALUES (?, ?, ?, ?, ?)",
            (title, subject, strictness, teacher_id, _utc_now()),
        )
        exam_id = cursor.lastrowid
        row = cursor.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
        return dict(row)


def create_question(exam_id: int, prompt: str, model_answer: str, answer_type: str, max_marks: float) -> Dict[str, Any]:
    with db_cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO questions(exam_id, prompt, model_answer, answer_type, max_marks, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (exam_id, prompt, model_answer, answer_type, max_marks, _utc_now()),
        )
        question_id = cursor.lastrowid
        row = cursor.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
        return dict(row)


def list_questions(exam_id: Optional[int] = None) -> List[Dict[str, Any]]:
    with db_cursor() as cursor:
        if exam_id is None:
            rows = cursor.execute("SELECT * FROM questions ORDER BY id DESC").fetchall()
        else:
            rows = cursor.execute("SELECT * FROM questions WHERE exam_id = ? ORDER BY id DESC", (exam_id,)).fetchall()
        return [dict(row) for row in rows]


def get_question(question_id: int) -> Optional[Dict[str, Any]]:
    with db_cursor() as cursor:
        row = cursor.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
        return row_to_dict(row)


def get_exam(exam_id: int) -> Optional[Dict[str, Any]]:
    with db_cursor() as cursor:
        row = cursor.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
        return row_to_dict(row)


def upsert_marking_scheme(question_id: int, scheme_json: Dict[str, Any]) -> Dict[str, Any]:
    with db_cursor() as cursor:
        existing = cursor.execute("SELECT id FROM marking_schemes WHERE question_id = ?", (question_id,)).fetchone()
        now = _utc_now()
        payload = json.dumps(scheme_json)
        if existing:
            cursor.execute(
                "UPDATE marking_schemes SET scheme_json = ?, updated_at = ? WHERE question_id = ?",
                (payload, now, question_id),
            )
        else:
            cursor.execute(
                "INSERT INTO marking_schemes(question_id, scheme_json, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (question_id, payload, now, now),
            )
        row = cursor.execute("SELECT * FROM marking_schemes WHERE question_id = ?", (question_id,)).fetchone()
        result = dict(row)
        result["scheme_json"] = json.loads(result["scheme_json"])
        return result


def get_marking_scheme(question_id: int) -> Optional[Dict[str, Any]]:
    with db_cursor() as cursor:
        row = cursor.execute("SELECT * FROM marking_schemes WHERE question_id = ?", (question_id,)).fetchone()
        if not row:
            return None
        result = dict(row)
        result["scheme_json"] = json.loads(result["scheme_json"])
        return result


def create_submission(question_id: int, student_id: int, source_type: str, original_answer: str) -> Dict[str, Any]:
    with db_cursor() as cursor:
        now = _utc_now()
        cursor.execute(
            """
            INSERT INTO submissions(question_id, student_id, source_type, original_answer, extracted_text, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (question_id, student_id, source_type, original_answer, "", "queued", now, now),
        )
        submission_id = cursor.lastrowid
        row = cursor.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
        return dict(row)


def update_submission(submission_id: int, *, extracted_text: Optional[str] = None, status: Optional[str] = None) -> None:
    with db_cursor() as cursor:
        current = get_submission(submission_id)
        if not current:
            return
        cursor.execute(
            """
            UPDATE submissions
            SET extracted_text = ?, status = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                extracted_text if extracted_text is not None else current["extracted_text"],
                status if status is not None else current["status"],
                _utc_now(),
                submission_id,
            ),
        )


def get_submission(submission_id: int) -> Optional[Dict[str, Any]]:
    with db_cursor() as cursor:
        row = cursor.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
        return row_to_dict(row)


def save_evaluation(
    submission_id: int,
    score: float,
    max_score: float,
    confidence: float,
    needs_human_review: bool,
    evaluation_json: Dict[str, Any],
    feedback_json: Dict[str, Any],
    plagiarism_json: Dict[str, Any],
    audit_log_path: str,
) -> None:
    with db_cursor() as cursor:
        cursor.execute(
            """
            INSERT OR REPLACE INTO evaluations(
                submission_id, score, max_score, confidence, needs_human_review,
                evaluation_json, feedback_json, plagiarism_json, audit_log_path, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                submission_id,
                score,
                max_score,
                confidence,
                1 if needs_human_review else 0,
                json.dumps(evaluation_json),
                json.dumps(feedback_json),
                json.dumps(plagiarism_json),
                audit_log_path,
                _utc_now(),
            ),
        )


def get_submission_details(submission_id: int) -> Optional[Dict[str, Any]]:
    with db_cursor() as cursor:
        row = cursor.execute(
            """
            SELECT
                s.*,
                q.prompt AS question_prompt,
                q.model_answer AS model_answer,
                q.answer_type AS answer_type,
                q.max_marks AS question_max_marks,
                u.name AS student_name,
                e.score AS eval_score,
                e.max_score AS eval_max_score,
                e.confidence AS eval_confidence,
                e.needs_human_review AS eval_needs_human_review,
                e.evaluation_json AS evaluation_json,
                e.feedback_json AS feedback_json,
                e.plagiarism_json AS plagiarism_json,
                e.audit_log_path AS audit_log_path
            FROM submissions s
            JOIN questions q ON q.id = s.question_id
            JOIN users u ON u.id = s.student_id
            LEFT JOIN evaluations e ON e.submission_id = s.id
            WHERE s.id = ?
            """,
            (submission_id,),
        ).fetchone()
        if not row:
            return None
        result = dict(row)
        for key in ("evaluation_json", "feedback_json", "plagiarism_json"):
            if result.get(key):
                result[key] = json.loads(result[key])
        return result


def list_submissions_for_student(student_id: int) -> List[Dict[str, Any]]:
    with db_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT s.id, s.status, s.created_at, s.question_id, q.prompt, e.score, e.max_score, e.confidence
            FROM submissions s
            JOIN questions q ON q.id = s.question_id
            LEFT JOIN evaluations e ON e.submission_id = s.id
            WHERE s.student_id = ?
            ORDER BY s.id DESC
            """,
            (student_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def list_review_queue() -> List[Dict[str, Any]]:
    with db_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT s.id, s.status, q.prompt, u.name AS student_name, e.confidence, e.score, e.max_score
            FROM evaluations e
            JOIN submissions s ON s.id = e.submission_id
            JOIN questions q ON q.id = s.question_id
            JOIN users u ON u.id = s.student_id
            WHERE e.needs_human_review = 1
            ORDER BY e.confidence ASC, s.id DESC
            """
        ).fetchall()
        return [dict(row) for row in rows]


def list_peer_answers(question_id: int, exclude_submission_id: int) -> List[str]:
    with db_cursor() as cursor:
        rows = cursor.execute(
            """
            SELECT extracted_text
            FROM submissions
            WHERE question_id = ? AND id != ? AND extracted_text != ''
            ORDER BY id DESC
            LIMIT 25
            """,
            (question_id, exclude_submission_id),
        ).fetchall()
        return [row["extracted_text"] for row in rows]
