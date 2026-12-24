"""FastAPI application. Run with: uv run uvicorn ecosystem.api.main:app --port 8020"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ..core import db, tasks
from ..core.llm import LLMError
from ..core.system import setup_logging
from ..finance.mf_data import DataError
from . import finance, system


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    db.init_db()
    tasks.recover_interrupted()
    yield


app = FastAPI(title="Personal AI Ecosystem", lifespan=lifespan)
app.include_router(system.router)
app.include_router(finance.router, prefix="/finance")


def _error(status: int):
    async def handler(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=status, content={"detail": str(exc).strip("'\"")})
    return handler


app.add_exception_handler(ValueError, _error(422))   # bad input or a calculation that cannot be done
app.add_exception_handler(KeyError, _error(404))     # unknown id
app.add_exception_handler(DataError, _error(502))    # an external data source failed
app.add_exception_handler(LLMError, _error(503))     # model unavailable, over budget or failed
