"""StudyQA web backend (FastAPI).

Run:  python -m backend.main      (or: uvicorn backend.main:app --port 8000)
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ai_agent import telemetry
from ai_agent.agent import StudyQAAgent
from mcp_server.errors import AdmissionError

from .api import auth, conversations, demo, documents, oversight, programs, students
from .api.deps import csrf_protect
from .services.auth_service import AuthError

if sys.platform == "win32":  # psycopg's async driver needs the selector event loop on Windows
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
STATUS = {"invalid_input": 422, "not_found": 404, "conflict": 409, "authentication_failed": 401,
          "database_unavailable": 503, "authorization_failed": 403, "transition_not_allowed": 409}


@asynccontextmanager
async def lifespan(app: FastAPI):
    from .security import _secret
    _secret()  # fail fast if SECRET_KEY is missing
    telemetry.setup()
    agent = StudyQAAgent()
    await agent.start()
    app.state.agent = agent
    try:
        yield
    finally:
        await agent.stop()


app = FastAPI(title="StudyQA", version="1.0.0", lifespan=lifespan, dependencies=[Depends(csrf_protect)])


@app.exception_handler(AdmissionError)
async def domain_error(_: Request, exc: AdmissionError):
    return JSONResponse(status_code=STATUS.get(exc.code, 400), content={"error": exc.to_dict()})


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content={"error": detail})


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    errs = [{"field": ".".join(str(x) for x in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"error": {"code": "invalid_input", "message": "Invalid request.",
                                                            "details": {"errors": errs}}})


@app.get("/api/health")
async def health(request: Request):
    return await request.app.state.agent.status()


for r in (auth.router, students.router, conversations.router, programs.router, documents.router, oversight.router, demo.router):
    app.include_router(r)

app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.get("/{path:path}", include_in_schema=False)
async def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, {"code": "not_found", "message": "Unknown API route."})
    return FileResponse(FRONTEND / "index.html")


def main() -> None:
    import selectors

    import uvicorn
    config = uvicorn.Config(app, host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8000")), loop="none")
    # uvicorn would pick the Proactor loop on Windows; psycopg's async pool needs a selector loop.
    try:
        asyncio.run(uvicorn.Server(config).serve(),
                    loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()))
    except KeyboardInterrupt:
        pass  # Ctrl-C: uvicorn has already shut down cleanly


if __name__ == "__main__":
    main()
