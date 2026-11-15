"""
Request guard: rejects values the database cannot store, before any route runs.

Two kinds of input used to crash routes with HTTP 500 (and leak SQL text):

1. Whole numbers outside PostgreSQL's INTEGER range, e.g.
   GET /api/articles/99999999999999999999999 or {"article_ids": [1, 10**20]}.
2. Text containing a zero byte (NUL), which PostgreSQL text columns cannot hold.

Both are answered with a clear HTTP 422 instead. The check covers the URL path,
the query string and JSON bodies, so every route is protected in one place.
"""

import json
from typing import Any, Optional
from urllib.parse import unquote

from fastapi import Request
from fastapi.responses import JSONResponse

# Largest value a PostgreSQL INTEGER column (all our IDs) can hold
MAX_DB_INTEGER = 2_147_483_647

TOO_LARGE = f"A number is too large (the limit is {MAX_DB_INTEGER})."
ZERO_BYTE = "Text must not contain a zero byte (NUL) character."


def is_too_large_number(text: str) -> bool:
    """True for text that is a whole number outside the database range."""
    digits = text[1:] if text.startswith("-") else text
    # isascii() too: isdigit() alone accepts characters like '²' that int() rejects
    return digits.isascii() and digits.isdigit() and int(digits) > MAX_DB_INTEGER


def find_text_problem(text: str) -> Optional[str]:
    """Checks one piece of URL text (a path part or a query value)."""
    if "\x00" in text:
        return ZERO_BYTE
    if is_too_large_number(text):
        return TOO_LARGE
    return None


def find_json_problem(value: Any) -> Optional[str]:
    """Walks a parsed JSON value and returns the first problem, or None."""
    if isinstance(value, bool):
        return None  # True/False are ints in Python, but never too large
    if isinstance(value, int):
        return TOO_LARGE if abs(value) > MAX_DB_INTEGER else None
    if isinstance(value, str):
        return ZERO_BYTE if "\x00" in value else None
    if isinstance(value, list):
        items = value
    elif isinstance(value, dict):
        items = list(value.keys()) + list(value.values())
    else:
        return None  # floats and null are fine
    for item in items:
        problem = find_json_problem(item)
        if problem:
            return problem
    return None


async def find_request_problem(request: Request) -> Optional[str]:
    """Returns why this request cannot be handled, or None when it is fine."""
    for part in unquote(request.url.path).split("/"):
        problem = find_text_problem(part)
        if problem:
            return problem

    for _name, value in request.query_params.multi_items():
        problem = find_text_problem(value)
        if problem:
            return problem

    content_type = request.headers.get("content-type", "")
    if request.method in ("POST", "PUT", "PATCH") and "json" in content_type:
        body = await request.body()
        try:
            parsed = json.loads(body)
        except (ValueError, RecursionError):
            return None  # not valid JSON: FastAPI answers that with its own 422
        try:
            return find_json_problem(parsed)
        except RecursionError:
            return "The request body is nested too deeply."
    return None


async def request_guard(request: Request, call_next):
    """HTTP middleware: answer 422 for unusable values, otherwise continue."""
    problem = await find_request_problem(request)
    if problem:
        return JSONResponse(status_code=422, content={"detail": problem})
    return await call_next(request)
