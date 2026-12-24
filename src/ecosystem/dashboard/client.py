"""Thin HTTP client for the local API, plus small display helpers."""

from __future__ import annotations

import httpx

from ecosystem.core.config import get_settings

BASE = get_settings().api_url


class ApiError(Exception):
    pass


def call(method: str, path: str, **kwargs):
    try:
        response = httpx.request(method, BASE + path, timeout=180, **kwargs)
    except httpx.HTTPError as e:
        raise ApiError(f"Cannot reach the API at {BASE}. Start it with scripts\\run.ps1. ({e})") from e
    is_json = response.headers.get("content-type", "").startswith("application/json")
    if response.status_code >= 400:
        detail = response.json().get("detail") if is_json else response.text
        if isinstance(detail, list):  # request validation errors
            detail = "; ".join(f"{'.'.join(str(p) for p in d['loc'][1:])}: {d['msg']}" for d in detail)
        raise ApiError(str(detail))
    return response.json() if is_json else response.text


def get(path: str, **params):
    return call("GET", path, params={k: v for k, v in params.items() if v is not None})


def post(path: str, body: dict | None = None):
    return call("POST", path, json=body or {})


def put(path: str, body: dict):
    return call("PUT", path, json=body)


def delete(path: str):
    return call("DELETE", path)


def rupees(amount: float | None) -> str:
    """Format with Indian digit grouping: 1234567 -> Rs 12,34,567."""
    if amount is None:
        return "n/a"
    sign, digits = ("-" if amount < 0 else ""), str(abs(round(amount)))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        digits = ",".join([head, *groups, tail]) if head else ",".join([*groups, tail])
    return f"{sign}₹{digits}"


def pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:g}%"
