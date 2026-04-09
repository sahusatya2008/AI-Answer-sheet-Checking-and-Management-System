from __future__ import annotations

import httpx
from sqlalchemy.orm import Session

from app.common.audit_logic import persist_audit
from app.common.config import settings
from app.common.database import PlagiarismMatch, Question, Submission, get_question, get_submission
from app.common.feedback_logic import generate_feedback
from app.common.ocr_logic import process_ocr
from app.common.plagiarism_logic import detect_plagiarism
from app.common.schemas import (
    AuditResponse,
    AuditRequest,
    EvaluationRequest,
    EvaluationResponse,
    FeedbackRequest,
    FeedbackResponse,
    IngestionResponse,
    OCRRequest,
    OCRResponse,
    PlagiarismRequest,
    PlagiarismResponse,
    SemanticRequest,
    SemanticResponse,
)
from app.common.semantic_logic import analyze_semantics
from app.common.evaluation_logic import evaluate_answer
from app.common.service_client import post_to_service


async def run_submission_pipeline(submission_id: int, session: Session) -> IngestionResponse:
    submission = get_submission(session, submission_id)
    if not submission:
        raise ValueError(f"Submission {submission_id} not found")
    question = get_question(session, submission.question_id)
    if not question:
        raise ValueError(f"Question {submission.question_id} not found")

    submission.status = "processing"
    session.commit()

    ocr_request = OCRRequest(
        submission_id=submission.id,
        answer_text=submission.answer_text,
        file_path=submission.file_path,
    )
    if settings.use_http_services:
        try:
            ocr = await post_to_service("ocr_engine", "/api/ocr", ocr_request, OCRResponse)
        except httpx.HTTPError:
            ocr = process_ocr(ocr_request)
    else:
        ocr = process_ocr(ocr_request)

    semantic_request = SemanticRequest(
        question_prompt=question.prompt,
        model_answer=question.model_answer,
        student_answer=ocr.extracted_text or submission.answer_text,
        expected_concepts=question.expected_concepts,
    )
    if settings.use_http_services:
        try:
            semantic = await post_to_service("semantic_engine", "/api/semantic", semantic_request, SemanticResponse)
        except httpx.HTTPError:
            semantic = analyze_semantics(semantic_request)
    else:
        semantic = analyze_semantics(semantic_request)

    evaluation_request = EvaluationRequest(
        question_type=question.question_type,
        max_marks=question.max_marks,
        marking_scheme=question.marking_scheme,
        model_answer=question.model_answer,
        student_answer=ocr.extracted_text or submission.answer_text,
        semantic=semantic,
    )
    if settings.use_http_services:
        try:
            evaluation = await post_to_service("evaluation_engine", "/api/evaluate", evaluation_request, EvaluationResponse)
        except httpx.HTTPError:
            evaluation = evaluate_answer(evaluation_request)
    else:
        evaluation = evaluate_answer(evaluation_request)

    feedback_request = FeedbackRequest(
        question_prompt=question.prompt,
        model_answer=question.model_answer,
        student_answer=ocr.extracted_text or submission.answer_text,
        semantic=semantic,
        evaluation=evaluation,
    )
    if settings.use_http_services:
        try:
            feedback = await post_to_service("feedback_engine", "/api/feedback", feedback_request, FeedbackResponse)
        except httpx.HTTPError:
            feedback = generate_feedback(feedback_request)
    else:
        feedback = generate_feedback(feedback_request)

    plagiarism_request = PlagiarismRequest(
        submission_id=submission.id,
        question_id=question.id,
        student_answer=ocr.extracted_text or submission.answer_text,
    )
    if settings.use_http_services:
        try:
            plagiarism = await post_to_service("plagiarism_engine", "/api/plagiarism", plagiarism_request, PlagiarismResponse)
        except httpx.HTTPError:
            plagiarism = detect_plagiarism(plagiarism_request, session=session)
    else:
        plagiarism = detect_plagiarism(plagiarism_request, session=session)

    for match in plagiarism.matches:
        session.add(
            PlagiarismMatch(
                submission_id=submission.id,
                matched_submission_id=match.matched_submission_id,
                similarity=match.similarity,
                source_label=match.source_label,
            )
        )

    audit_request = AuditRequest(
        submission_id=submission.id,
        stage_payloads={
            "ocr": ocr.model_dump(),
            "semantic": semantic.model_dump(),
            "evaluation": evaluation.model_dump(),
            "feedback": feedback.model_dump(),
            "plagiarism": plagiarism.model_dump(),
        },
    )
    if settings.use_http_services:
        try:
            audit = await post_to_service("audit_engine", "/api/audit", audit_request, AuditResponse)
        except httpx.HTTPError:
            audit = persist_audit(audit_request, session=session)
    else:
        audit = persist_audit(audit_request, session=session)

    submission.extracted_text = ocr.extracted_text
    submission.status = "review" if (ocr.requires_human_review or evaluation.requires_human_review or plagiarism.flagged) else "completed"
    submission.marks_awarded = evaluation.total_score
    submission.confidence = min(ocr.confidence, evaluation.confidence)
    submission.feedback_summary = feedback.summary
    submission.requires_human_review = int(
        ocr.requires_human_review or evaluation.requires_human_review or plagiarism.flagged or submission.confidence < settings.review_confidence_threshold
    )
    session.commit()
    session.refresh(submission)

    return IngestionResponse(
        submission_id=submission.id,
        status=submission.status,
        extracted_text=submission.extracted_text,
        evaluation=evaluation,
        feedback=feedback,
        plagiarism=plagiarism,
        audit=audit,
    )
