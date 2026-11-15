"""
Tests for the request guard (app/core/request_guard.py).

Regression: numbers outside the database INTEGER range and text with a zero
byte crashed routes with HTTP 500 and leaked SQL text. They must be answered
with HTTP 422, and normal requests must keep working.
"""

import pytest
from fastapi.testclient import TestClient

from app.core.request_guard import MAX_DB_INTEGER, find_json_problem, is_too_large_number

HUGE = "99999999999999999999999"


@pytest.mark.parametrize(
    "path",
    [
        f"/api/articles/{HUGE}",
        f"/api/articles/{HUGE}/matches",
        f"/api/articles/{HUGE}/extraction",
        f"/api/stories/{HUGE}",
        f"/api/events/{HUGE}",
        f"/api/comparisons/{HUGE}",
        f"/api/reports/{HUGE}",
        f"/api/sources/{HUGE}",
        f"/api/similarity/article/{HUGE}",
        f"/api/v1/articles/{HUGE}",
        f"/api/articles?offset={HUGE}",
        f"/api/articles?source_id={HUGE}",
        "/api/articles?limit=5%00",
    ],
)
def test_get_with_unusable_value_is_422(client: TestClient, path: str):
    response = client.get(path)
    assert response.status_code == 422
    assert "SQL" not in response.text


def test_post_with_unusable_values_is_422(client: TestClient):
    huge_id = client.post(f"/api/articles/{HUGE}/detect-duplicates", json={})
    huge_in_body = client.post("/api/comparisons", json={"title": "t", "article_ids": [1, 10**20]})
    zero_byte = client.post("/api/sources", json={"name": "Zero\u0000Byte", "base_url": "https://zero.example"})
    for response in (huge_id, huge_in_body, zero_byte):
        assert response.status_code == 422
        assert "SQL" not in response.text


def test_normal_requests_still_work(client: TestClient):
    created = client.post("/api/sources", json={"name": "Guard Test Source", "base_url": "https://guard.example"})
    assert created.status_code == 201
    assert client.get(f"/api/sources/{created.json()['id']}").status_code == 200
    assert client.get("/api/articles?limit=5&offset=0").status_code == 200
    # The largest valid ID is simply "not found", and broken JSON keeps FastAPI's own 422
    assert client.get(f"/api/articles/{MAX_DB_INTEGER}").status_code == 404
    broken = client.post("/api/sources", content=b"{", headers={"Content-Type": "application/json"})
    assert broken.status_code == 422


def test_helpers():
    assert is_too_large_number(str(MAX_DB_INTEGER)) is False
    assert is_too_large_number(str(MAX_DB_INTEGER + 1)) is True
    assert is_too_large_number("-" + HUGE) is True
    assert is_too_large_number("abc") is False
    assert find_json_problem({"a": [1, {"b": True, "c": 0.5, "d": None}]}) is None
    assert find_json_problem({"a": [1, {"b": 10**12}]}) is not None
    assert find_json_problem({"bad\x00key": 1}) is not None
