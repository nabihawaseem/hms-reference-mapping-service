from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

from models.source_models import ParsedSourceRow
from pipeline.ingest import filter_style_rows, prepare_source_rows
from utils.decorators import log_step, time_execution

_CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "normalization_rules.json"
_PACK_SIZE_PATTERN = re.compile(r"\b(\d+)\s*(PK|PP|PPK)\b")
_FEATURE_STOPWORDS = {"PK", "PP", "PPK", "SOCK", "SOCKS"}
_COLORS = (
    "BLACK",
    "BLUE",
    "BROWN",
    "GREEN",
    "GREY",
    "GRAY",
    "MULTI",
    "NAVY",
    "PINK",
    "PURPLE",
    "RED",
    "WHITE",
    "YELLOW",
)
_SEGMENTS = (
    "BABY",
    "KIDS",
    "BOYS",
    "GIRLS",
    "LADIES",
    "WOMEN",
    "MENS",
    "MEN",
)
_LENGTH_CATEGORIES = (
    "TRAINER LINER",
    "TRAINER",
    "LOW CUT",
    "NO SHOW",
    "KNEE HIGH",
    "CREW",
    "ANKLE",
    "QUARTER",
    "SNEAKER",
    "LINER",
)


@lru_cache(maxsize=1)
def _load_normalization_rules() -> dict[str, object]:
    with _CONFIG_PATH.open("r", encoding="utf-8") as file_handle:
        return json.load(file_handle)


def _normalize_text(description: str) -> str:
    normalized = description.upper().strip()
    return re.sub(r"\s+", " ", normalized)


def _expand_abbreviations(description: str) -> str:
    rules = _load_normalization_rules()
    replace_map = rules.get("replace_map", {})
    expanded = description

    if not isinstance(replace_map, dict):
        return expanded

    for abbreviation, replacement in replace_map.items():
        pattern = re.compile(rf"\b{re.escape(str(abbreviation).upper())}\b")
        expanded = pattern.sub(str(replacement).upper(), expanded)

    return re.sub(r"\s+", " ", expanded).strip()


def _extract_pack_size(description: str) -> str | None:
    match = _PACK_SIZE_PATTERN.search(description)
    if not match:
        return None
    return f"{match.group(1)}PK"


def _extract_single_value(description: str, choices: tuple[str, ...]) -> str | None:
    for choice in choices:
        if re.search(rf"\b{re.escape(choice)}\b", description):
            return choice
    return None


def _consume_used_terms(description: str, terms: list[str]) -> list[str]:
    tokens = description.split()
    remaining_tokens = tokens.copy()

    for term in terms:
        if not term:
            continue
        for token in term.split():
            if token in remaining_tokens:
                remaining_tokens.remove(token)

    return remaining_tokens


def _extract_features(
    description: str,
    pack_size: str | None,
    color: str | None,
    segment: str | None,
    length_category: str | None,
) -> list[str]:
    used_terms = [value for value in (pack_size, color, segment, length_category) if value]
    remaining_tokens = _consume_used_terms(description, used_terms)

    features: list[str] = []
    for token in remaining_tokens:
        if token.isdigit() or token in _FEATURE_STOPWORDS:
            continue
        if token not in features:
            features.append(token)

    return features


def _build_canonical_description(description: str) -> str:
    return description


def parse_description(description: str) -> dict[str, Any]:
    """Apply normalization and rule-based attribute extraction to a description."""
    normalized_text = _normalize_text(description)
    expanded_text = _expand_abbreviations(normalized_text)

    pack_size = _extract_pack_size(expanded_text)
    color = _extract_single_value(expanded_text, _COLORS)
    segment = _extract_single_value(expanded_text, _SEGMENTS)
    length_category = _extract_single_value(expanded_text, _LENGTH_CATEGORIES)
    features = _extract_features(
        expanded_text,
        pack_size=pack_size,
        color=color,
        segment=segment,
        length_category=length_category,
    )

    return {
        "normalized_description": normalized_text,
        "canonical_description": _build_canonical_description(expanded_text),
        "pack_size": pack_size,
        "color": color,
        "segment": segment,
        "length_category": length_category,
        "features": features,
    }


@time_execution
@log_step
def parse_rows(rows: list[ParsedSourceRow]) -> list[ParsedSourceRow]:
    """Normalize and enrich parsed source rows with rule-based attributes."""
    parsed_rows: list[ParsedSourceRow] = []

    for row in rows:
        parsed_description = parse_description(row.raw_description)

        parsed_rows.append(
            row.model_copy(
                update={
                    "canonical_description": parsed_description["canonical_description"],
                    "pack_size": parsed_description["pack_size"],
                    "color": parsed_description["color"],
                    "segment": parsed_description["segment"],
                    "length_category": parsed_description["length_category"],
                    "features": parsed_description["features"],
                }
            )
        )

    return parsed_rows


def parse_source_records(frame: pd.DataFrame) -> list[ParsedSourceRow]:
    """Convert a dataframe into normalized parsed source rows."""
    return parse_rows(prepare_source_rows(filter_style_rows(frame)))
