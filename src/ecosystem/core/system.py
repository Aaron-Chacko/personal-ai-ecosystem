"""Logging setup and local resource reporting."""

from __future__ import annotations

import logging
import shutil
from logging.handlers import RotatingFileHandler

from . import claude_code, llm
from .config import get_settings, has_api_credentials


def setup_logging() -> None:
    log_dir = get_settings().data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        return
    handler = RotatingFileHandler(log_dir / "ecosystem.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(handler)
    root.setLevel(logging.INFO)


def storage_report() -> dict:
    settings = get_settings()
    data_bytes = sum(f.stat().st_size for f in settings.data_dir.rglob("*") if f.is_file())
    disk = shutil.disk_usage(settings.data_dir)
    return {
        "data_dir": str(settings.data_dir),
        "data_mb": round(data_bytes / 1e6, 2),
        "disk_free_gb": round(disk.free / 1e9, 1),
    }


def status() -> dict:
    settings = get_settings()
    return {
        "backend": settings.backend,
        "model_problem": llm.unavailable_reason(),
        "claude_code_plan": claude_code.status()["plan"] if settings.backend == "claude_code" else None,
        "api_key_configured": has_api_credentials(),
        "routes": {name: {"model": r.model, "effort": r.effort} for name, r in settings.routes.items()},
        "storage": storage_report(),
    }
