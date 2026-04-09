from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[2]
RUNTIME_DIR = ROOT_DIR / "runtime"
UPLOAD_DIR = RUNTIME_DIR / "uploads"
AUDIT_DIR = RUNTIME_DIR / "audit"
LOG_DIR = RUNTIME_DIR / "logs"
DATA_DIR = RUNTIME_DIR / "data"
DATABASE_PATH = DATA_DIR / "ai_checker.sqlite3"
TEMPLATE_DIR = ROOT_DIR / "templates"
STATIC_DIR = ROOT_DIR / "static"


SERVICE_PORTS = {
    "gateway": 8000,
    "input_ingestion": 8010,
    "ocr_engine": 8011,
    "semantic_engine": 8012,
    "evaluation_engine": 8013,
    "marking_scheme_engine": 8014,
    "feedback_engine": 8015,
    "plagiarism_engine": 8016,
    "audit_engine": 8017,
}


@dataclass
class Settings:
    app_name: str = "AI Answer Sheet Checker"
    secret_key: str = os.getenv("AICHECKER_SECRET_KEY", "change-this-in-production")
    token_expiry_minutes: int = int(os.getenv("AICHECKER_TOKEN_EXPIRY_MINUTES", "720"))
    arbitration_gap: float = float(os.getenv("AICHECKER_ARBITRATION_GAP", "0.15"))
    low_confidence_threshold: float = float(os.getenv("AICHECKER_LOW_CONFIDENCE_THRESHOLD", "0.62"))
    enable_transformer_semantics: bool = os.getenv("AICHECKER_ENABLE_TRANSFORMERS", "0") == "1"
    enable_real_ocr: bool = os.getenv("AICHECKER_ENABLE_REAL_OCR", "0") == "1"
    host: str = os.getenv("AICHECKER_HOST", "127.0.0.1")
    service_urls: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.service_urls:
            self.service_urls = {
                name: os.getenv(f"AICHECKER_{name.upper()}_URL", f"http://{self.host}:{port}")
                for name, port in SERVICE_PORTS.items()
            }


settings = Settings()


def ensure_runtime_dirs() -> None:
    for directory in (RUNTIME_DIR, UPLOAD_DIR, AUDIT_DIR, LOG_DIR, DATA_DIR):
        directory.mkdir(parents=True, exist_ok=True)

