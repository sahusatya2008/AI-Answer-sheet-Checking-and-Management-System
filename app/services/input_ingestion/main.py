from fastapi import FastAPI, HTTPException

from app.common.config import settings
from app.common.domain import (
    FeedbackRequest,
    FeedbackResponse,
    OcrRequest,
    OcrResponse,
    PipelineRequest,
    PipelineResponse,
    PlagiarismRequest,
    PlagiarismResponse,
    SemanticRequest,
    SemanticResponse,
    EvaluationRequest,
    EvaluationResponse,
    AuditRequest,
)
from app.common.service_client import service_client


app = FastAPI(title="Input Ingestion Service")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "input_ingestion"}


@app.post("/ingest", response_model=PipelineResponse)
async def ingest(request: PipelineRequest) -> PipelineResponse:
    async with service_client() as client:
        ocr_response = await client.post(
            f"{settings.service_urls['ocr_engine']}/ocr/process",
            json=OcrRequest(source_type=request.source_type, raw_text=request.student_answer, file_path=request.file_path).model_dump(),
        )
        ocr_response.raise_for_status()
        ocr = OcrResponse(**ocr_response.json())

        extracted_text = ocr.extracted_text or request.student_answer
        if not extracted_text:
            raise HTTPException(status_code=422, detail="No usable answer text could be extracted.")

        semantic_response = await client.post(
            f"{settings.service_urls['semantic_engine']}/semantic/analyze",
            json=SemanticRequest(
                question_text=request.question_text,
                model_answer=request.model_answer,
                student_answer=extracted_text,
            ).model_dump(),
        )
        semantic_response.raise_for_status()
        semantic = SemanticResponse(**semantic_response.json())

        evaluation_response = await client.post(
            f"{settings.service_urls['evaluation_engine']}/evaluate",
            json=EvaluationRequest(
                answer_type=request.answer_type,
                question_text=request.question_text,
                model_answer=request.model_answer,
                student_answer=extracted_text,
                scheme=request.scheme,
                semantic_analysis=semantic,
            ).model_dump(mode="json"),
        )
        evaluation_response.raise_for_status()
        evaluation = EvaluationResponse(**evaluation_response.json())

        feedback_response = await client.post(
            f"{settings.service_urls['feedback_engine']}/feedback/generate",
            json=FeedbackRequest(
                question_text=request.question_text,
                model_answer=request.model_answer,
                student_answer=extracted_text,
                evaluation=evaluation,
                semantic_analysis=semantic,
            ).model_dump(mode="json"),
        )
        feedback_response.raise_for_status()
        feedback = FeedbackResponse(**feedback_response.json())

        plagiarism_response = await client.post(
            f"{settings.service_urls['plagiarism_engine']}/plagiarism/check",
            json=PlagiarismRequest(
                question_id=0,
                student_answer=extracted_text,
                model_answer=request.model_answer,
                peer_answers=request.peer_answers,
            ).model_dump(),
        )
        plagiarism_response.raise_for_status()
        plagiarism = PlagiarismResponse(**plagiarism_response.json())

        audit_response = await client.post(
            f"{settings.service_urls['audit_engine']}/audit/log",
            json=AuditRequest(
                submission_id=request.submission_id,
                original_answer=request.student_answer,
                extracted_text=extracted_text,
                evaluation=evaluation,
                feedback=feedback,
                plagiarism=plagiarism,
                confidence=evaluation.confidence,
            ).model_dump(mode="json"),
        )
        audit_response.raise_for_status()
        audit_payload = audit_response.json()

    return PipelineResponse(
        extracted_text=extracted_text,
        ocr=ocr,
        semantic_analysis=semantic,
        evaluation=evaluation,
        feedback=feedback,
        plagiarism=plagiarism,
        audit_log_path=audit_payload["audit_log_path"],
    )
