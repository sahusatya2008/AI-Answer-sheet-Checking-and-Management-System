from fastapi import FastAPI

from app.common.ai import run_hybrid_ocr
from app.common.domain import OcrRequest, OcrResponse


app = FastAPI(title="OCR Engine")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "ocr_engine"}


@app.post("/ocr/process", response_model=OcrResponse)
def process_ocr(request: OcrRequest) -> OcrResponse:
    return run_hybrid_ocr(request.raw_text, request.file_path)

