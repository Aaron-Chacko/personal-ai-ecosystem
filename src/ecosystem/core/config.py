"""Settings loaded from .env and config/*.toml. Nothing secret is stored here."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class TaskRoute:
    model: str
    effort: str
    max_tokens: int
    est_cost_usd: float


@dataclass(frozen=True)
class Settings:
    root: Path
    data_dir: Path
    db_path: Path
    api_host: str
    api_port: int
    default_monthly_budget_usd: float
    backend: str  # "claude_code" or "api"
    routes: dict[str, TaskRoute]
    pricing: dict[str, dict[str, float]]

    @property
    def api_url(self) -> str:
        return f"http://{self.api_host}:{self.api_port}"


def load_toml(name: str) -> dict:
    with open(ROOT / "config" / name, "rb") as f:
        return tomllib.load(f)


@lru_cache
def get_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    models = load_toml("models.toml")
    data_dir = Path(os.environ.get("ECOSYSTEM_DATA_DIR") or ROOT / "data")
    backend = os.environ.get("ECOSYSTEM_LLM_BACKEND") or models.get("backend", "api")
    if backend not in ("api", "claude_code"):
        raise ValueError(f"Unknown model backend '{backend}'. Use \"api\" or \"claude_code\" in config/models.toml.")
    return Settings(
        root=ROOT,
        data_dir=data_dir,
        db_path=data_dir / "ecosystem.db",
        # Loopback only: the API has no authentication and holds personal financial data.
        api_host="127.0.0.1",
        api_port=int(os.environ.get("ECOSYSTEM_API_PORT") or 8020),
        default_monthly_budget_usd=float(models.get("default_monthly_budget_usd", 5.0)),
        backend=backend,
        routes={name: TaskRoute(**cfg) for name, cfg in models["tasks"].items()},
        pricing=models["pricing"],
    )


def has_api_credentials() -> bool:
    load_dotenv(ROOT / ".env")
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
