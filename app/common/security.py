from __future__ import annotations

import base64
import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

import jwt

from app.common.config import settings


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt_bytes = os.urandom(16) if salt is None else base64.b64decode(salt.encode("utf-8"))
    hashed = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_bytes, 120_000)
    return f"{base64.b64encode(salt_bytes).decode('utf-8')}${base64.b64encode(hashed).decode('utf-8')}"


def verify_password(password: str, stored_hash: str) -> bool:
    salt, expected = stored_hash.split("$", 1)
    candidate = hash_password(password, salt=salt)
    return hmac.compare_digest(candidate, stored_hash)


def create_access_token(subject: str, role: str, expires_minutes: Optional[int] = None) -> str:
    ttl_minutes = settings.token_expiry_minutes if expires_minutes is None else expires_minutes
    expires = _utc_now() + timedelta(minutes=ttl_minutes)
    payload = {"sub": subject, "role": role, "exp": expires, "iat": _utc_now()}
    return jwt.encode(payload, settings.secret_key, algorithm="HS256")


def decode_access_token(token: str) -> Dict:
    return jwt.decode(token, settings.secret_key, algorithms=["HS256"])
