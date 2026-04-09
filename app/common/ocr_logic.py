from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

from app.common.config import settings
from app.common.schemas import OCRRequest, OCRResponse
from app.common.text_utils import semantic_similarity


def _read_plain_text(path: Path) -> str:
    if path.suffix.lower() in {".txt", ".md", ".csv"}:
        return path.read_text(encoding="utf-8", errors="ignore")
    return ""


def _easyocr_extract(path: Path) -> Tuple[str, float]:
    try:
        import easyocr  # type: ignore
    except ImportError:
        return "", 0.0
    reader = easyocr.Reader(["en"], gpu=False)
    results = reader.readtext(str(path), detail=1, paragraph=True)
    text = "\n".join(item[1] for item in results).strip()
    if not results:
        return text, 0.0
    confidence = sum(float(item[2]) for item in results) / len(results)
    return text, round(confidence, 4)


def _tesseract_extract(path: Path) -> Tuple[str, float]:
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
    except ImportError:
        return "", 0.0
    try:
        text = pytesseract.image_to_string(Image.open(path)).strip()
    except Exception:
        return "", 0.0
    base_confidence = 0.68 if text else 0.0
    return text, base_confidence


def process_ocr(request: OCRRequest) -> OCRResponse:
    provider_chain: List[str] = []
    extracted_text = request.answer_text.strip()
    confidence = 0.98 if extracted_text else 0.0
    retry_recommended = False
    requires_human_review = False

    if request.file_path:
        path = Path(request.file_path)
        if path.exists():
            plain_text = _read_plain_text(path)
            if plain_text:
                provider_chain.append("plain-text-reader")
                if semantic_similarity(extracted_text or plain_text, plain_text) < 0.4:
                    extracted_text = plain_text
                confidence = max(confidence, 0.99)
            else:
                easy_text, easy_conf = _easyocr_extract(path)
                if easy_text:
                    provider_chain.append("easyocr")
                    extracted_text = easy_text if easy_conf >= confidence else extracted_text or easy_text
                    confidence = max(confidence, easy_conf)
                tess_text, tess_conf = _tesseract_extract(path)
                if tess_text:
                    provider_chain.append("tesseract")
                    if tess_conf > confidence or not extracted_text:
                        extracted_text = tess_text
                        confidence = max(confidence, tess_conf)
                if confidence < settings.ocr_confidence_threshold and easy_text and tess_text:
                    similarity = semantic_similarity(easy_text, tess_text)
                    if similarity > 0.75:
                        extracted_text = easy_text if len(easy_text) >= len(tess_text) else tess_text
                        confidence = round((easy_conf + tess_conf + similarity) / 3, 4)
                retry_recommended = confidence < settings.ocr_confidence_threshold
        else:
            provider_chain.append("missing-file")

    if not provider_chain:
        provider_chain.append("direct-text-input")

    if confidence < settings.ocr_confidence_threshold:
        requires_human_review = True

    return OCRResponse(
        extracted_text=extracted_text,
        confidence=round(confidence, 4),
        provider_chain=provider_chain,
        retry_recommended=retry_recommended,
        requires_human_review=requires_human_review,
    )
