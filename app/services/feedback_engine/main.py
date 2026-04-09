from fastapi import FastAPI

from app.common.ai import generate_feedback
from app.common.domain import FeedbackRequest, FeedbackResponse


app = FastAPI(title="Feedback Generation Engine")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "feedback_engine"}


@app.post("/feedback/generate", response_model=FeedbackResponse)
def feedback_generate(request: FeedbackRequest) -> FeedbackResponse:
    return generate_feedback(
        request.question_text,
        request.model_answer,
        request.student_answer,
        request.evaluation,
        request.semantic_analysis,
    )

