"""Swagger / OpenAPI texts and examples. Kept out of the routers so they stay readable."""

import json
from functools import cache
from importlib.resources import files
from typing import Any

from hisba_ai.entrypoints.api.schemas import ErrorOut

DESCRIPTION = """
Checks whether a shop's promotion is honest: **the advertised "before" price must not exceed the
lowest price of the 30 days before the promotion started.**

### Frontend flow

1. **Photo** of a price tag / banner → `POST /v1/checks/photo` (multipart, field `image`).
   **QR** on a shelf label (scanned by the app) → `POST /v1/checks/code`.
2. Show `title`, `summary`, `rules[].message` and a chart of `history` with
   `analysis.referencePrice` and the window `analysis.windowStart … windowEnd`.
3. `verdict = ambiguous_product` → let the user pick one of `candidates`, then
   `POST /v1/checks/manual` with `productId` (and the prices from `claim`).
4. `needsReview = true` → show `claim` prices for confirmation; if corrected, resend through
   `POST /v1/checks/manual`.

**AI chat about a promotion** (from the "Aksiyalar" list, ids from hisba-main
`/api/promotions`): `POST /v1/promotions/{promotionId}/explain` with an optional
`{"question": "..."}`. Show `answer` as the assistant message; `answerSource` tells whether the
model wrote it (`ai`) or the fixed-text fallback was used (`template`).

Reference data (verdict labels and colours, upload limit): `GET /v1/meta`, load once.

### Conventions

* JSON is **camelCase**. Money is a **decimal string** (`"3000000"`); never parse it through a
  float. Times are UTC ISO-8601.
* Every error is `{"error": "<code>", "detail": "<reason>"}` (see `ErrorOut`).
* Texts (`title`, `summary`, `message`) are Uzbek and ready to show; `verdict`, `rules[].code`
  and `rules[].status` are stable codes for logic and icons.
"""

TAGS: list[dict[str, Any]] = [
    {
        "name": "checks",
        "description": "Check a promotion. Every endpoint returns the same `CheckReport`.",
    },
    {
        "name": "promotions",
        "description": "AI chat about promotions hisba-main detected. Code decides the verdict, "
        "the language model only explains it from checked facts.",
    },
    {"name": "meta", "description": "Reference data for the UI."},
    {"name": "health", "description": "Liveness probe."},
]


@cache
def _example(name: str) -> dict[str, Any]:
    text = (files("hisba_ai.entrypoints.api") / "examples" / f"{name}.json").read_text("utf-8")
    data: dict[str, Any] = json.loads(text)
    return data


def violation_example() -> dict[str, Any]:
    """A real report produced by the service (fake history, real code path)."""
    return _example("check_report_violation")


def explanation_example() -> dict[str, Any]:
    """A real explanation produced by the service (fake promotion, real code path)."""
    return _example("promotion_explanation")


def _error_example(error: str, detail: str) -> dict[str, Any]:
    return {"error": error, "detail": detail}


def error_responses(*codes: int) -> dict[int | str, dict[str, Any]]:
    """OpenAPI ``responses`` for the given status codes, all with the ``ErrorOut`` shape."""
    catalogue: dict[int, tuple[str, dict[str, dict[str, Any]]]] = {
        404: (
            "Unknown promotion id (or the row is not on sale)",
            {
                "not_found": {
                    "value": _error_example(
                        "promotion_not_found", "promotion 0193a1b2-... not found"
                    )
                }
            },
        ),
        413: (
            "Upload larger than `maxUploadMb`",
            {"too_large": {"value": _error_example("image_too_large", "image is too large")}},
        ),
        422: (
            "Unusable input",
            {
                "invalid_request": {
                    "summary": "Request validation",
                    "value": _error_example("invalid_request", "newPrice: Input should be > 0"),
                },
                "image_rejected": {
                    "summary": "Not an image / too small",
                    "value": _error_example("image_rejected", "file is not a readable image"),
                },
                "not_a_promotion": {
                    "summary": "Photo has no price",
                    "value": _error_example(
                        "not_a_promotion", "the photo shows no price tag, banner or product page"
                    ),
                },
                "unsupported_code": {
                    "summary": "QR of an untracked site",
                    "value": _error_example(
                        "unsupported_code", "the code does not point to a product on a tracked site"
                    ),
                },
            },
        ),
        502: (
            'A dependency failed: show "try again later"',
            {
                "extraction_failed": {
                    "summary": "Vision model failed or quota exhausted",
                    "value": _error_example(
                        "extraction_failed", "vision model quota is exhausted, try again later"
                    ),
                },
                "upstream_failed": {
                    "summary": "hisba-main unavailable",
                    "value": _error_example("upstream_failed", "hisba-main is unreachable"),
                },
            },
        ),
    }
    out: dict[int | str, dict[str, Any]] = {}
    for code in codes:
        description, examples = catalogue[code]
        out[code] = {
            "model": ErrorOut,
            "description": description,
            "content": {"application/json": {"examples": examples}},
        }
    return out


def explanation_response() -> dict[int | str, dict[str, Any]]:
    return {
        200: {
            "description": "Chat answer about the promotion",
            "content": {"application/json": {"example": explanation_example()}},
        }
    }


def report_response() -> dict[int | str, dict[str, Any]]:
    return {
        200: {
            "description": "Check result",
            "content": {"application/json": {"example": violation_example()}},
        }
    }
