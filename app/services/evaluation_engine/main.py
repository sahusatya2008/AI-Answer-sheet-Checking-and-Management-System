from fastapi import FastAPI

from app.common.ai import evaluate_answer
from app.common.domain import EvaluationRequest, EvaluationResponse


app = FastAPI(title="Answer Evaluation Engine")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "evaluation_engine"}


@app.post("/evaluate", response_model=EvaluationResponse)
def evaluate(request: EvaluationRequest) -> EvaluationResponse:
    return evaluate_answer(request)

