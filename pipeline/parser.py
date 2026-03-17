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
<<<<<<< HEAD
=======
_PACK_TOKEN_PATTERN = re.compile(r"^\d+(?:PK|PP|PPK)$")
_TECHNICAL_TOKEN_PATTERNS = (
    re.compile(r"^\d+(?:\.\d+)?$"),
    re.compile(r"^\d+(?:N|G|MM|CM)$"),
    re.compile(r"^\d+(?:PK|PP|PPK)(?:/\d+(?:PK|PP|PPK))+$"),
    re.compile(r"^\d+(?:\.\d+)?\"?[A-Z]{1,4}$"),
    re.compile(r"^[A-Z]{1,5}\d+[A-Z0-9\"./-]*$"),
)
>>>>>>> 0bed516 (Performed: EDA on data)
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
<<<<<<< HEAD
=======
_NOISE_PHRASES = (
    ("PRIMARK", "COTTON", "PROJECT"),
    ("RECYCLED", "POLYESTER"),
    ("COMFORT", "TOE"),
    ("FLATSEAM",),
)
_NOISE_MARKERS = {"PROGRAM", "PROJECT", "PROMO", "PROMOTIONAL", "COMMERCIAL"}
_TECHNICAL_MARKERS = {"SC", "DC", "PH", "NID", "STCL", "CL"}
_LENGTH_ABBREVIATION_REPLACE_MAP = {
    "AS": "ANKLE",
    "TL": "TRAINER LINER",
    "QTR": "QUARTER",
}
_LENGTH_PHRASE_NORMALIZATION_RULES = (
    (re.compile(r"\bTRAINER\s+LINERS?\b"), "TRAINER LINER"),
    (re.compile(r"\bANKLE\s+SOCKS?\b"), "ANKLE"),
    (re.compile(r"\bQUARTER\s+SOCKS?\b"), "QUARTER"),
    (re.compile(r"\bCREW\s+SOCKS?\b"), "CREW"),
)
_CUSTOMER_PROGRAM_MARKERS = {
    "CUSTOMER",
    "CUST",
    "CLIENT",
    "PROGRAM",
    "PROJECT",
    "PROMO",
    "PROMOTIONAL",
    "COMMERCIAL",
}
_STRONG_IDENTITY_PHRASES = (
    ("TRAINER", "LINER"),
    ("CREW",),
    ("TRAINER",),
    ("ANKLE",),
    ("QUARTER",),
    ("ARCH",),
    ("CUSHION",),
    ("THERMAL",),
    ("CORE",),
)
>>>>>>> 0bed516 (Performed: EDA on data)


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
<<<<<<< HEAD
        return expanded
=======
        replace_map = {}
>>>>>>> 0bed516 (Performed: EDA on data)

    for abbreviation, replacement in replace_map.items():
        pattern = re.compile(rf"\b{re.escape(str(abbreviation).upper())}\b")
        expanded = pattern.sub(str(replacement).upper(), expanded)

<<<<<<< HEAD
=======
    for abbreviation, replacement in _LENGTH_ABBREVIATION_REPLACE_MAP.items():
        pattern = re.compile(rf"\b{re.escape(abbreviation)}\b")
        expanded = pattern.sub(replacement, expanded)

    for pattern, replacement in _LENGTH_PHRASE_NORMALIZATION_RULES:
        expanded = pattern.sub(replacement, expanded)

>>>>>>> 0bed516 (Performed: EDA on data)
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


<<<<<<< HEAD
=======
def _tokenize(description: str) -> list[str]:
    return [token for token in description.split() if token]


def _append_unique(items: list[str], value: str | None) -> None:
    if value and value not in items:
        items.append(value)


def _token_key(token: str) -> str:
    return token.strip(".,;:()[]{}").upper()


def _token_match_key(token: str) -> str:
    return _token_key(token).replace("'", "")


def _value_token_keys(value: str | None) -> set[str]:
    if not value:
        return set()

    keys = {_token_match_key(token) for token in value.split() if token}
    if "MEN" in keys:
        keys.add("MENS")
    if "MENS" in keys:
        keys.add("MEN")
    if "WOMEN" in keys:
        keys.add("WOMENS")
    if "WOMENS" in keys:
        keys.add("WOMEN")
    return keys


def _find_phrase_indexes(tokens: list[str], phrases: tuple[tuple[str, ...], ...]) -> set[int]:
    indexes: set[int] = set()
    token_keys = [_token_match_key(token) for token in tokens]

    for phrase in phrases:
        phrase_keys = [_token_match_key(part) for part in phrase]
        phrase_length = len(phrase_keys)
        if phrase_length == 0 or phrase_length > len(token_keys):
            continue

        for start_index in range(len(token_keys) - phrase_length + 1):
            if token_keys[start_index:start_index + phrase_length] == phrase_keys:
                indexes.update(range(start_index, start_index + phrase_length))

    return indexes


def _is_technical_token(token: str, pack_size: str | None) -> bool:
    token_key = _token_key(token)
    if not token_key:
        return False
    if token_key in _TECHNICAL_MARKERS:
        return True
    if _PACK_TOKEN_PATTERN.fullmatch(token_key):
        return pack_size is None or token_key != pack_size
    if '"' in token_key:
        return True
    return any(pattern.fullmatch(token_key) for pattern in _TECHNICAL_TOKEN_PATTERNS)


def _trusted_identity_feature_keys(features: list[str]) -> set[str]:
    trusted: set[str] = set()

    for feature in features:
        token_key = _token_match_key(feature)
        if not token_key:
            continue
        if token_key in _NOISE_MARKERS or token_key in _CUSTOMER_PROGRAM_MARKERS:
            continue
        if _is_technical_token(feature, pack_size=None):
            continue
        alpha_only = re.sub(r"[^A-Z]", "", token_key)
        if len(alpha_only) < 3:
            continue
        trusted.add(token_key)

    return trusted


def _classify_tokens(
    tokens: list[str],
    pack_size: str | None,
    color: str | None,
    segment: str | None,
    length_category: str | None,
    features: list[str],
) -> tuple[list[str], list[str], list[str]]:
    identity_tokens: list[str] = []
    variation_tokens: list[str] = []
    noise_tokens: list[str] = []

    phrase_noise_indexes = _find_phrase_indexes(tokens, _NOISE_PHRASES)
    strong_identity_indexes = _find_phrase_indexes(tokens, _STRONG_IDENTITY_PHRASES)
    identity_keys = set()
    identity_keys.update(_value_token_keys(pack_size))
    identity_keys.update(_value_token_keys(segment))
    identity_keys.update(_value_token_keys(length_category))
    identity_keys.update(_trusted_identity_feature_keys(features))
    for index in strong_identity_indexes:
        if 0 <= index < len(tokens):
            identity_keys.add(_token_match_key(tokens[index]))
    color_keys = _value_token_keys(color)

    for index, token in enumerate(tokens):
        token_match_key = _token_match_key(token)
        if not token_match_key:
            continue

        if index in phrase_noise_indexes:
            _append_unique(noise_tokens, token)
            continue

        if token_match_key in _CUSTOMER_PROGRAM_MARKERS:
            _append_unique(noise_tokens, token)
            continue

        if token_match_key in identity_keys:
            _append_unique(identity_tokens, token)
            continue

        if token_match_key in _NOISE_MARKERS or _is_technical_token(token, pack_size=pack_size):
            _append_unique(noise_tokens, token)
            continue

        if token_match_key in color_keys:
            _append_unique(variation_tokens, token)
            continue

        _append_unique(variation_tokens, token)

    return identity_tokens, variation_tokens, noise_tokens


def _build_family_signature(
    pack_size: str | None,
    segment: str | None,
    length_category: str | None,
    identity_tokens: list[str],
    color: str | None,
) -> str | None:
    signature_parts: list[str] = []
    consumed_keys: set[str] = set()

    for value in (pack_size, segment, length_category):
        if value:
            _append_unique(signature_parts, value)
            consumed_keys.update(_value_token_keys(value))

    for token in identity_tokens:
        token_match_key = _token_match_key(token)
        if token_match_key and token_match_key not in consumed_keys:
            _append_unique(signature_parts, token)
            consumed_keys.add(token_match_key)

    if color:
        _append_unique(signature_parts, color)

    if not signature_parts:
        return None
    return "|".join(signature_parts)


def _build_retrieval_keys(
    family_signature: str | None,
    pack_size: str | None,
    segment: str | None,
    length_category: str | None,
    identity_tokens: list[str],
) -> list[str]:
    retrieval_keys: list[str] = []

    _append_unique(retrieval_keys, family_signature)
    for value in (pack_size, segment, length_category):
        _append_unique(retrieval_keys, value)

    if pack_size or segment or length_category:
        combined = "|".join(
            [value for value in (pack_size, segment, length_category) if value]
        )
        _append_unique(retrieval_keys, combined)

    for token in identity_tokens:
        _append_unique(retrieval_keys, token)

    return retrieval_keys


>>>>>>> 0bed516 (Performed: EDA on data)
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
<<<<<<< HEAD

    return {
        "normalized_description": normalized_text,
=======
    tokens = _tokenize(expanded_text)
    identity_tokens, variation_tokens, noise_tokens = _classify_tokens(
        tokens=tokens,
        pack_size=pack_size,
        color=color,
        segment=segment,
        length_category=length_category,
        features=features,
    )
    family_signature = _build_family_signature(
        pack_size=pack_size,
        segment=segment,
        length_category=length_category,
        identity_tokens=identity_tokens,
        color=color,
    )
    retrieval_keys = _build_retrieval_keys(
        family_signature=family_signature,
        pack_size=pack_size,
        segment=segment,
        length_category=length_category,
        identity_tokens=identity_tokens,
    )

    return {
        "normalized_description": expanded_text,
>>>>>>> 0bed516 (Performed: EDA on data)
        "canonical_description": _build_canonical_description(expanded_text),
        "pack_size": pack_size,
        "color": color,
        "segment": segment,
        "length_category": length_category,
        "features": features,
<<<<<<< HEAD
=======
        "tokens": tokens,
        "identity_tokens": identity_tokens,
        "variation_tokens": variation_tokens,
        "noise_tokens": noise_tokens,
        "family_signature": family_signature,
        "retrieval_keys": retrieval_keys,
>>>>>>> 0bed516 (Performed: EDA on data)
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
<<<<<<< HEAD
=======
                    "normalized_description": parsed_description["normalized_description"],
>>>>>>> 0bed516 (Performed: EDA on data)
                    "canonical_description": parsed_description["canonical_description"],
                    "pack_size": parsed_description["pack_size"],
                    "color": parsed_description["color"],
                    "segment": parsed_description["segment"],
                    "length_category": parsed_description["length_category"],
                    "features": parsed_description["features"],
<<<<<<< HEAD
=======
                    "tokens": parsed_description["tokens"],
                    "identity_tokens": parsed_description["identity_tokens"],
                    "variation_tokens": parsed_description["variation_tokens"],
                    "noise_tokens": parsed_description["noise_tokens"],
                    "family_signature": parsed_description["family_signature"],
                    "retrieval_keys": parsed_description["retrieval_keys"],
>>>>>>> 0bed516 (Performed: EDA on data)
                }
            )
        )

    return parsed_rows


def parse_source_records(frame: pd.DataFrame) -> list[ParsedSourceRow]:
    """Convert a dataframe into normalized parsed source rows."""
    return parse_rows(prepare_source_rows(filter_style_rows(frame)))
