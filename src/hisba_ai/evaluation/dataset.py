"""Labeled photo sets for the evaluation harness (format documented in ``eval/README.md``).

A case is two files with the same stem in one directory: ``<stem>.jpg|jpeg|png|webp`` (the
photo) and ``<stem>.expected.json`` (what the model should read). Files whose name starts with
``_`` are ignored (templates).
"""

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")
EXPECTED_SUFFIX = ".expected.json"

# Fields that can be scored; a field missing from the file is not scored, a JSON ``null`` means
# "the model must NOT report a value" (it must not guess).
TEXT_FIELDS = ("site_code", "brand", "model", "currency")
MONEY_FIELDS = ("old_price", "new_price", "discount_percent")
KNOWN_FIELDS = {"is_promotion_image", "promotion_start_date", "notes", *TEXT_FIELDS, *MONEY_FIELDS}


class DatasetError(ValueError):
    """The dataset directory or one of its files is malformed."""


@dataclass(frozen=True, slots=True)
class Expected:
    is_promotion_image: bool
    text: dict[str, str | None]
    money: dict[str, Decimal | None]
    # Scored only when ``score_start_date``; then ``None`` means "no date may be reported".
    score_start_date: bool = False
    promotion_start_date: date | None = None
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class Case:
    name: str
    image: Path
    expected: Expected


def load_dataset(directory: Path) -> list[Case]:
    if not directory.is_dir():
        raise DatasetError(f"not a directory: {directory}")
    cases = []
    for path in sorted(directory.iterdir()):
        if path.name.startswith("_") or path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        expected_path = path.with_name(path.stem + EXPECTED_SUFFIX)
        if not expected_path.is_file():
            raise DatasetError(f"{path.name}: missing {expected_path.name}")
        cases.append(Case(path.stem, path, _parse(expected_path)))
    return cases


def _parse(path: Path) -> Expected:
    try:
        raw: Any = json.loads(path.read_text("utf-8"))
    except json.JSONDecodeError as e:
        raise DatasetError(f"{path.name}: invalid JSON ({e})") from e
    if not isinstance(raw, dict):
        raise DatasetError(f"{path.name}: expected a JSON object")
    unknown = set(raw) - KNOWN_FIELDS
    if unknown:
        raise DatasetError(f"{path.name}: unknown fields {sorted(unknown)}")
    is_promo = raw.get("is_promotion_image", True)
    if not isinstance(is_promo, bool):
        raise DatasetError(f"{path.name}: is_promotion_image must be true or false")
    return Expected(
        is_promotion_image=is_promo,
        text={f: _text(path, f, raw[f]) for f in TEXT_FIELDS if f in raw},
        money={f: _money(path, f, raw[f]) for f in MONEY_FIELDS if f in raw},
        score_start_date="promotion_start_date" in raw,
        promotion_start_date=_date(path, raw.get("promotion_start_date")),
        notes=raw.get("notes"),
    )


def _text(path: Path, field: str, value: object) -> str | None:
    if value is not None and not isinstance(value, str):
        raise DatasetError(f"{path.name}: {field} must be a string or null")
    return value


def _money(path: Path, field: str, value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation as e:
        raise DatasetError(f"{path.name}: {field} is not a number: {value!r}") from e


def _date(path: Path, value: object) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError as e:
        raise DatasetError(f"{path.name}: promotion_start_date must be YYYY-MM-DD") from e
