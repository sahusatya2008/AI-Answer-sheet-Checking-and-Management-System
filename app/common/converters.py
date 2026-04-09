from __future__ import annotations

import json

from app.common.database import Exam, Question, Submission, User
from app.common.schemas import ExamPublic, MarkingScheme, QuestionPublic, SubmissionPublic, UserPublic


def user_to_public(user: User) -> UserPublic:
    return UserPublic(
        id=user.id,
        full_name=user.full_name,
        email=user.email,
        role=user.role,
        created_at=user.created_at,
    )


def exam_to_public(exam: Exam) -> ExamPublic:
    return ExamPublic(
        id=exam.id,
        title=exam.title,
        subject=exam.subject,
        description=exam.description,
        teacher_id=exam.teacher_id,
        created_at=exam.created_at,
    )


def question_to_public(question: Question) -> QuestionPublic:
    return QuestionPublic(
        id=question.id,
        exam_id=question.exam_id,
        prompt=question.prompt,
        question_type=question.question_type,
        max_marks=question.max_marks,
        model_answer=question.model_answer,
        expected_concepts=json.loads(question.expected_concepts_json or "[]"),
        marking_scheme=MarkingScheme.model_validate(json.loads(question.marking_scheme_json or "{}")),
        strictness=question.strictness,
        created_at=question.created_at,
    )


def submission_to_public(submission: Submission) -> SubmissionPublic:
    return SubmissionPublic(
        id=submission.id,
        question_id=submission.question_id,
        student_id=submission.student_id,
        answer_text=submission.answer_text,
        file_path=submission.file_path,
        extracted_text=submission.extracted_text,
        status=submission.status,
        marks_awarded=submission.marks_awarded,
        confidence=submission.confidence,
        feedback_summary=submission.feedback_summary,
        requires_human_review=bool(submission.requires_human_review),
        created_at=submission.created_at,
        updated_at=submission.updated_at,
    )
