from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.common.config import AUDIT_DIR
from app.common.database import EvaluationLog
from app.common.schemas import AuditRequest, AuditResponse


def persist_audit(request: AuditRequest, session: Session) -> AuditResponse:
    stored_stages = []
    for stage, payload in request.stage_payloads.items():
        session.add(
            EvaluationLog(
                submission_id=request.submission_id,
                stage=stage,
                payload_json=json.dumps(payload, indent=2, sort_keys=True, default=str),
            )
        )
        stored_stages.append(stage)
    session.commit()

    audit_path = AUDIT_DIR / f"submission_{request.submission_id}.json"
    audit_path.write_text(
        json.dumps(request.stage_payloads, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )
    return AuditResponse(stored_stages=stored_stages, audit_path=str(audit_path))
