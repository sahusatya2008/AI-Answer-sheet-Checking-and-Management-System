from fastapi import FastAPI, HTTPException

from app.common.domain import AuditRequest
from app.common.storage import storage


app = FastAPI(title="Explainability and Audit Engine")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "audit_engine"}


@app.post("/audit/log")
def audit_log(request: AuditRequest) -> dict:
    payload = request.model_dump()
    path = storage.write_audit_log(request.submission_id, payload)
    return {"status": "logged", "audit_log_path": path}


@app.get("/audit/explain/{submission_id}")
def audit_explain(submission_id: int) -> dict:
    payload = storage.read_audit_log(submission_id)
    if not payload:
        raise HTTPException(status_code=404, detail="Audit log not found.")
    return payload

