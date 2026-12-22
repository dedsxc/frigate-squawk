"""HTTP input: POST /webhook/frigate (a Frigate review payload) and GET /healthz."""

from __future__ import annotations

import hmac
import json
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from frigate_squawk.service import SquawkService

MAX_BODY_BYTES = 64 * 1024
TOKEN_HEADER = "X-Squawk-Token"


def _authorized(request: Request, token: str) -> bool:
    given = request.headers.get(TOKEN_HEADER, "")
    return hmac.compare_digest(given.encode(), token.encode())


def create_app(service: SquawkService, token: str | None = None) -> FastAPI:
    """Build the app. When "token" is set, the webhook needs a matching X-Squawk-Token."""
    app = FastAPI(title="frigate-squawk", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/webhook/frigate")
    async def webhook(request: Request) -> JSONResponse:
        if token is not None and not _authorized(request, token):
            return JSONResponse({"detail": "unauthorized"}, status_code=401)

        declared = request.headers.get("content-length", "")
        if declared.isascii() and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            return JSONResponse({"detail": "body too large"}, status_code=413)
        body = bytearray()
        async for chunk in request.stream():  # also covers chunked bodies with no length
            body += chunk
            if len(body) > MAX_BODY_BYTES:
                return JSONResponse({"detail": "body too large"}, status_code=413)

        try:
            payload: Any = json.loads(body)
        except (ValueError, RecursionError):  # RecursionError: deeply nested JSON
            return JSONResponse({"detail": "body is not valid JSON"}, status_code=422)
        if not isinstance(payload, dict):
            return JSONResponse({"detail": "body must be a JSON object"}, status_code=422)

        outcome = await service.handle_event(payload)
        return JSONResponse({"result": outcome.value})

    return app
