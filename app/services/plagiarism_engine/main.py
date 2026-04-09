from fastapi import FastAPI

from app.common.ai import detect_plagiarism
from app.common.domain import PlagiarismRequest, PlagiarismResponse


app = FastAPI(title="Plagiarism Detection Engine")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "plagiarism_engine"}


@app.post("/plagiarism/check", response_model=PlagiarismResponse)
def plagiarism_check(request: PlagiarismRequest) -> PlagiarismResponse:
    return detect_plagiarism(request.student_answer, request.model_answer, request.peer_answers)

