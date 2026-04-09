from __future__ import annotations

import re
from statistics import mean
from typing import Any, Dict, List, Optional, Tuple

from app.common.domain import (
    AnswerType,
    AuditRequest,
    EvaluationBreakdown,
    EvaluationRequest,
    EvaluationResponse,
    FeedbackRequest,
    FeedbackResponse,
    MarkingScheme,
    OcrRequest,
    OcrResponse,
    PlagiarismRequest,
    PlagiarismResponse,
    SemanticRequest,
    SemanticResponse,
)
from app.common.ai import build_exam_summary, build_question_analysis, repair_ocr_artifacts
from app.common.service_client import service_client
from app.common.config import settings
from app.common.db import get_marking_scheme


def _question_variants(question_number: str, index: int) -> List[str]:
    raw = (question_number or "").strip()
    fallback = str(index + 1)
    variants = [raw] if raw else []
    if raw.lower().startswith("q"):
        variants.append(raw[1:].strip())
    if raw and not raw.lower().startswith("q"):
        variants.append("Q" + raw)
    variants.extend([fallback, "Q" + fallback])
    cleaned = []
    for item in variants:
        candidate = item.strip()
        if candidate and candidate not in cleaned:
            cleaned.append(candidate)
    return cleaned


def split_answers_by_question(extracted_text: str, questions: List[Dict[str, Any]]) -> Dict[int, str]:
    extracted_text = repair_ocr_artifacts(extracted_text)
    if not extracted_text.strip():
        return {int(question["id"]): "" for question in questions}

    markers: List[Tuple[int, int, int]] = []
    for index, question in enumerate(questions):
        question_id = int(question["id"])
        for variant in _question_variants(str(question.get("question_number") or ""), index):
            escaped = re.escape(variant)
            pattern = re.compile(rf"(?im)^\s*(?:q(?:uestion)?\s*)?{escaped}\s*(?:ans(?:wer)?)?\s*[-:.)]*\s*")
            match = pattern.search(extracted_text)
            if match:
                markers.append((match.start(), match.end(), question_id))
                break

    if not markers:
        if len(questions) == 1:
            return {int(questions[0]["id"]): extracted_text.strip()}
        return {int(question["id"]): "" for question in questions}

    markers.sort(key=lambda item: item[0])
    answers = {int(question["id"]): "" for question in questions}
    for index, (_, end_pos, question_id) in enumerate(markers):
        next_start = markers[index + 1][0] if index + 1 < len(markers) else len(extracted_text)
        segment = extracted_text[end_pos:next_start].strip()
        answers[question_id] = segment
    return answers


def _blank_evaluation(max_marks: float, reason: str) -> Dict[str, Any]:
    return EvaluationResponse(
        score=0.0,
        max_score=max_marks,
        confidence=0.2,
        needs_human_review=True,
        arbitration_used=False,
        summary=reason,
        breakdown=EvaluationBreakdown(
            correctness=0.0,
            completeness=0.0,
            clarity=0.0,
            logical_structure=0.0,
            step_breakdown=[],
        ),
        rationales=[reason],
    ).model_dump(mode="json")


def _blank_feedback(reason: str, model_answer: str) -> Dict[str, Any]:
    return FeedbackResponse(
        mistakes=[reason],
        correct_method=model_answer,
        improvement_suggestions=["Answer the question under its question number marker so the evaluator can map it correctly."],
        positive_notes=["A manual review may be useful if the answer exists but the OCR or structure did not capture it."],
    ).model_dump(mode="json")


def _blank_plagiarism() -> Dict[str, Any]:
    return PlagiarismResponse(
        peer_similarity_max=0.0,
        copied_from_model_answer=False,
        risk_level="low",
        matched_samples=[],
    ).model_dump(mode="json")


def _resolve_scheme(question: Dict[str, Any]) -> MarkingScheme:
    stored = get_marking_scheme(int(question["id"]))
    if stored:
        payload = stored["scheme_json"]
        payload["max_marks"] = float(question["max_marks"])
        payload["question_id"] = int(question["id"])
        return MarkingScheme(**payload)
    return MarkingScheme(question_id=int(question["id"]), max_marks=float(question["max_marks"]))


async def _service_json(url: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    async with service_client() as client:
        response = await client.post(url, json=payload)
        response.raise_for_status()
        return response.json()


async def evaluate_exam_attempt_by_services(
    *,
    attempt: Dict[str, Any],
    exam: Dict[str, Any],
    exam_set: Optional[Dict[str, Any]],
    questions: List[Dict[str, Any]],
    peer_texts: List[str],
) -> Dict[str, Any]:
    question_paper_ocr: Optional[Dict[str, Any]] = None

    async with service_client() as client:
        ocr_payload = OcrRequest(
            source_type="handwritten",
            raw_text=(attempt.get("answer_text_hint") or "").strip() or None,
            file_path=attempt["answer_sheet_path"],
        ).model_dump()
        ocr_response = await client.post(f"{settings.service_urls['ocr_engine']}/ocr/process", json=ocr_payload)
        ocr_response.raise_for_status()
        ocr = OcrResponse(**ocr_response.json())

        if exam_set and exam_set.get("question_paper_path"):
            qp_response = await client.post(
                f"{settings.service_urls['ocr_engine']}/ocr/process",
                json=OcrRequest(source_type="question_paper", raw_text=None, file_path=exam_set["question_paper_path"]).model_dump(),
            )
            if qp_response.status_code == 200:
                question_paper_ocr = qp_response.json()

        extracted_text = repair_ocr_artifacts((ocr.extracted_text or attempt.get("answer_text_hint") or "").strip())
        answers_map = split_answers_by_question(extracted_text, questions)

        question_reports: List[Dict[str, Any]] = []
        audit_paths: List[str] = []
        scores: List[float] = []
        confidences: List[float] = []

        for index, question in enumerate(questions, start=1):
            answer_text = answers_map.get(int(question["id"]), "").strip()
            scheme = _resolve_scheme(question)
            if not answer_text:
                evaluation = _blank_evaluation(float(question["max_marks"]), "No readable answer was mapped to this question.")
                feedback = _blank_feedback("No readable answer was mapped to this question.", question["model_answer"])
                plagiarism = _blank_plagiarism()
                semantic = SemanticResponse(
                    semantic_similarity=0.0,
                    concept_coverage=0.0,
                    missing_concepts=[],
                    detected_concepts=[],
                    paraphrase_match=False,
                    clarity_score=0.0,
                    structure_score=0.0,
                ).model_dump(mode="json")
            else:
                semantic_payload = SemanticRequest(
                    question_text=question["prompt"],
                    model_answer=question["model_answer"],
                    student_answer=answer_text,
                ).model_dump()
                semantic_json = await _service_json(f"{settings.service_urls['semantic_engine']}/semantic/analyze", semantic_payload)
                semantic_model = SemanticResponse(**semantic_json)

                evaluation_payload = EvaluationRequest(
                    answer_type=AnswerType(question["answer_type"]),
                    question_text=question["prompt"],
                    model_answer=question["model_answer"],
                    student_answer=answer_text,
                    scheme=scheme,
                    semantic_analysis=semantic_model,
                ).model_dump(mode="json")
                evaluation = await _service_json(f"{settings.service_urls['evaluation_engine']}/evaluate", evaluation_payload)

                feedback_payload = FeedbackRequest(
                    question_text=question["prompt"],
                    model_answer=question["model_answer"],
                    student_answer=answer_text,
                    evaluation=EvaluationResponse(**evaluation),
                    semantic_analysis=semantic_model,
                ).model_dump(mode="json")
                feedback = await _service_json(f"{settings.service_urls['feedback_engine']}/feedback/generate", feedback_payload)

                plagiarism_payload = PlagiarismRequest(
                    question_id=int(question["id"]),
                    student_answer=answer_text,
                    model_answer=question["model_answer"],
                    peer_answers=peer_texts,
                ).model_dump()
                plagiarism = await _service_json(f"{settings.service_urls['plagiarism_engine']}/plagiarism/check", plagiarism_payload)
                semantic = semantic_json

            audit_payload = AuditRequest(
                submission_id=(int(attempt["id"]) * 1000) + index,
                original_answer=answer_text,
                extracted_text=answer_text,
                evaluation=EvaluationResponse(**evaluation),
                feedback=FeedbackResponse(**feedback),
                plagiarism=PlagiarismResponse(**plagiarism),
                confidence=float(evaluation["confidence"]),
            ).model_dump(mode="json")
            audit_json = await _service_json(f"{settings.service_urls['audit_engine']}/audit/log", audit_payload)
            audit_paths.append(audit_json["audit_log_path"])

            question_reports.append(
                {
                    "question_id": int(question["id"]),
                    "question_number": question.get("question_number") or f"Q{index}",
                    "prompt": question["prompt"],
                    "model_answer": question["model_answer"],
                    "checking_notes": question.get("checking_notes") or "",
                    "max_marks": float(question["max_marks"]),
                    "student_answer": answer_text,
                    "semantic_analysis": semantic,
                    "evaluation": evaluation,
                    "feedback": feedback,
                    "plagiarism": plagiarism,
                    "analysis": build_question_analysis(
                        question_text=question["prompt"],
                        model_answer=question["model_answer"],
                        student_answer=answer_text,
                        evaluation=EvaluationResponse(**evaluation),
                        semantic=SemanticResponse(**semantic),
                        feedback=FeedbackResponse(**feedback),
                        answer_type=AnswerType(question["answer_type"]),
                        checking_notes=question.get("checking_notes") or "",
                        ocr_confidence=float(ocr.confidence),
                    ),
                    "audit_log_path": audit_json["audit_log_path"],
                }
            )
            scores.append(float(evaluation["score"]))
            confidences.append(float(evaluation["confidence"]))

    max_score = round(sum(float(question["max_marks"]) for question in questions), 2)
    score = round(sum(scores), 2)
    avg_confidence = round(mean(confidences) if confidences else float(ocr.confidence), 4)
    needs_human_review = bool(ocr.needs_human_review or any(item["evaluation"]["needs_human_review"] for item in question_reports))

    totals = {
        "score": score,
        "max_score": max_score,
        "confidence": avg_confidence,
        "needs_human_review": needs_human_review,
        "ocr_confidence": float(ocr.confidence),
    }

    return {
        "ocr": ocr.model_dump(mode="json"),
        "question_paper_ocr": question_paper_ocr,
        "extracted_text": extracted_text,
        "question_reports": question_reports,
        "rules_text": exam.get("rules_text", ""),
        "audit_log_paths": audit_paths,
        "summary": build_exam_summary(question_reports, score, max_score, float(ocr.confidence)),
        "totals": totals,
    }
