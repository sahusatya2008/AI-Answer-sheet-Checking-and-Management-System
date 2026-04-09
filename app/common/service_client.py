from __future__ import annotations

from contextlib import asynccontextmanager

import httpx


@asynccontextmanager
async def service_client() -> httpx.AsyncClient:
    async with httpx.AsyncClient(timeout=60.0) as client:
        yield client

