from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from app.common.config import AUDIT_DIR, UPLOAD_DIR, ensure_runtime_dirs


class LocalStorage:
    def __init__(self) -> None:
        ensure_runtime_dirs()

    def save_upload(self, filename: str, content: bytes) -> str:
        safe_name = filename.replace("/", "_").replace("\\", "_")
        destination = UPLOAD_DIR / safe_name
        destination.write_bytes(content)
        return str(destination)

    def read_text(self, path: str) -> str:
        file_path = Path(path)
        if not file_path.exists():
            return ""
        if file_path.suffix.lower() in {".txt", ".md", ".csv"}:
            return file_path.read_text(encoding="utf-8", errors="ignore")
        if file_path.suffix.lower() == ".pdf":
            try:
                from pypdf import PdfReader  # type: ignore

                reader = PdfReader(str(file_path))
                contents = []
                for page in reader.pages:
                    contents.append(page.extract_text() or "")
                return "\n".join(item.strip() for item in contents if item.strip())
            except Exception:
                return ""
        return ""

    def write_audit_log(self, submission_id: int, payload: dict[str, Any]) -> str:
        destination = AUDIT_DIR / f"submission_{submission_id}.json"
        destination.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return str(destination)

    def read_audit_log(self, submission_id: int) -> Dict[str, Any]:
        file_path = AUDIT_DIR / f"submission_{submission_id}.json"
        if not file_path.exists():
            return {}
        return json.loads(file_path.read_text(encoding="utf-8"))


storage = LocalStorage()
