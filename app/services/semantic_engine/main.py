from fastapi import FastAPI

from app.common.ai import analyze_semantics
from app.common.domain import SemanticRequest, SemanticResponse


app = FastAPI(title="Semantic Understanding Engine")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "semantic_engine"}


@app.post("/semantic/analyze", response_model=SemanticResponse)
def semantic_analyze(request: SemanticRequest) -> SemanticResponse:
    return analyze_semantics(request.question_text, request.model_answer, request.student_answer)

