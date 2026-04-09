from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.database import Exam, Question, User
from app.common.security import hash_password


def seed_demo_data(session: Session) -> None:
    has_users = session.scalar(select(User.id))
    if has_users:
        return

    admin = User(
        full_name="Platform Admin",
        email="admin@aichecker.local",
        password_hash=hash_password("AdminPass123"),
        role="admin",
    )
    teacher = User(
        full_name="Aarav Sharma",
        email="teacher@aichecker.local",
        password_hash=hash_password("TeacherPass123"),
        role="teacher",
    )
    student = User(
        full_name="Maya Patel",
        email="student@aichecker.local",
        password_hash=hash_password("StudentPass123"),
        role="student",
    )
    reviewer = User(
        full_name="Quality Reviewer",
        email="reviewer@aichecker.local",
        password_hash=hash_password("ReviewerPass123"),
        role="reviewer",
    )
    session.add_all([admin, teacher, student, reviewer])
    session.flush()

    exam = Exam(
        title="Physics Midterm",
        subject="Physics",
        description="Mixed descriptive and numerical evaluation",
        teacher_id=teacher.id,
    )
    session.add(exam)
    session.flush()

    question = Question(
        exam_id=exam.id,
        prompt="Explain Ohm's law and describe how voltage, current, and resistance are related.",
        question_type="subjective",
        max_marks=10.0,
        model_answer=(
            "Ohm's law states that the current through a conductor is directly proportional "
            "to the voltage across it and inversely proportional to its resistance, expressed as V = I R. "
            "If voltage increases while resistance stays constant, current increases. If resistance increases, current decreases."
        ),
        expected_concepts_json=json.dumps(
            ["ohm", "law", "current", "voltage", "resistance", "directly", "inversely", "v", "i", "r"]
        ),
        marking_scheme_json=json.dumps(
            {
                "strictness": "balanced",
                "partial_credit": True,
                "concept_weight": 0.35,
                "semantic_weight": 0.35,
                "clarity_weight": 0.15,
                "logic_weight": 0.15,
                "step_rules": [
                    {"label": "States Ohm's law", "points": 4, "expected_evidence": "Definition of the law"},
                    {"label": "Gives V = I R relationship", "points": 3, "expected_evidence": "Formula or equation"},
                    {"label": "Explains variable interaction", "points": 3, "expected_evidence": "How current changes with voltage and resistance"},
                ],
            }
        ),
        strictness="balanced",
    )
    session.add(question)
    session.commit()
