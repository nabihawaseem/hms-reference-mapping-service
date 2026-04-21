from __future__ import annotations

import re
from typing import Any

from db.oracle_connection import get_connection

from proxy_enrichment.common import (
    build_ps_lookup_key,
    get_row_value,
    to_clean_text,
    to_optional_int,
    unique_non_null_values,
)

PXITEM_SQL = """
SELECT TRANMST_PK
FROM SMPL.FR_PXITEM_MST
WHERE PXITEM_CODE = :proxy_code
"""

PLAN_SQL = """
SELECT
    p.SMPL_REF_NO,
    p.ART_ID,
    p.SIZE_ID,
    p.CLR_ID,
    p.NDL_ID
FROM SMPL.FR_PXITEM_DTL d
JOIN SMPL.VW_PLAN_DTL p
  ON p.TRANDTL_PK = d.TRANDTLPK_FK
WHERE d.TRANMSTPK_FK = :pxitem_pk
"""

PS_CANDIDATE_SQL = """
SELECT
    s.PS_CODE,
    s.STATUS,
    s.STYLE_ID,
    s.NDL_ID,
    s.PXITEM_FK
FROM SMPL.SMPL_PSCODE_MST s
WHERE s.PXITEM_FK = :pxitem_pk
  AND s.NDL_ID  = :ndl_id
"""

BATCH_PXITEM_SQL_TEMPLATE = """
SELECT PXITEM_CODE, TRANMST_PK
FROM SMPL.FR_PXITEM_MST
WHERE PXITEM_CODE IN ({in_clause})
"""

BATCH_PLAN_SQL_TEMPLATE = """
SELECT
    m.PXITEM_CODE,
    m.TRANMST_PK AS pxitem_pk,
    p.TRANDTL_PK,
    p.SMPL_REF_NO AS il_reference,
    p.ART_ID,
    p.SIZE_ID,
    p.CLR_ID,
    c.CLR_DESC,
    p.NDL_ID
FROM SMPL.FR_PXITEM_MST m
JOIN SMPL.FR_PXITEM_DTL d
    ON d.TRANMSTPK_FK = m.TRANMST_PK
JOIN SMPL.VW_PLAN_DTL p
    ON p.TRANDTL_PK = d.TRANDTLPK_FK
LEFT JOIN SMPL.SMPL_COLOR_MST c
    ON c.CLR_ID = p.CLR_ID
WHERE m.PXITEM_CODE IN ({in_clause})
ORDER BY m.PXITEM_CODE, p.SMPL_REF_NO
"""

BATCH_PS_SQL_TEMPLATE = """
SELECT
    s.PXITEM_FK,
    s.NDL_ID,
    s.PS_CODE,
    s.STATUS,
    s.STYLE_ID
FROM SMPL.SMPL_PSCODE_MST s
WHERE s.PXITEM_FK IN ({in_clause})
"""

SIZE_MASTER_SQL = """
SELECT SIZE_ID, SIZE_DESC
FROM SMPL.SMPL_SIZE_MST
"""

_DIGITS_ONLY_PATTERN = re.compile(r"^\d+$")
_PX_DIGITS_PATTERN = re.compile(r"^PX[-_\s]*0*(\d+)$", re.IGNORECASE)


def get_managed_connection(connection: Any | None) -> tuple[Any, bool]:
    if connection is not None:
        return connection, False

    conn = get_connection()
    if conn is None:
        raise RuntimeError(
            "Oracle connection unavailable. Configure ORACLE_USER, ORACLE_PASSWORD and ORACLE_DSN "
            "(or ORACLE_HOST + ORACLE_SERVICE/ORACLE_SID)."
        )
    return conn, True


def fetch_all_dicts(cursor: Any) -> list[dict[str, Any]]:
    columns = [str(item[0]) for item in (cursor.description or [])]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def build_in_clause(prefix: str, values: list[Any]) -> tuple[str, dict[str, Any]]:
    bind_names: list[str] = []
    bind_values: dict[str, Any] = {}
    for idx, value in enumerate(values):
        bind_name = f"{prefix}{idx}"
        bind_names.append(f":{bind_name}")
        bind_values[bind_name] = value
    return ", ".join(bind_names), bind_values


def _extract_proxy_numeric_token(proxy_code: Any) -> str | None:
    cleaned_proxy_code = to_clean_text(proxy_code)
    if cleaned_proxy_code is None:
        return None

    if _DIGITS_ONLY_PATTERN.match(cleaned_proxy_code):
        return str(int(cleaned_proxy_code))

    px_match = _PX_DIGITS_PATTERN.match(cleaned_proxy_code)
    if px_match:
        return str(int(px_match.group(1)))

    return None


def _build_proxy_code_variants(proxy_code: Any) -> list[str]:
    cleaned_proxy_code = to_clean_text(proxy_code)
    if cleaned_proxy_code is None:
        return []

    variants: list[str] = []

    def _add_variant(candidate: Any) -> None:
        cleaned_candidate = to_clean_text(candidate)
        if cleaned_candidate is None or cleaned_candidate in variants:
            return
        variants.append(cleaned_candidate)

    _add_variant(cleaned_proxy_code)
    numeric_token = _extract_proxy_numeric_token(cleaned_proxy_code)
    if numeric_token is not None:
        _add_variant(numeric_token)
        _add_variant(f"PX-{int(numeric_token):06d}")

    return variants


def _build_proxy_variant_lookup(
    proxy_codes: list[str],
) -> tuple[list[str], dict[str, list[str]]]:
    variant_to_input_codes: dict[str, list[str]] = {}

    for proxy_code in proxy_codes:
        for variant in _build_proxy_code_variants(proxy_code):
            variant_to_input_codes.setdefault(variant, [])
            if proxy_code not in variant_to_input_codes[variant]:
                variant_to_input_codes[variant].append(proxy_code)

    lookup_codes = list(variant_to_input_codes.keys())
    return lookup_codes, variant_to_input_codes


def _resolve_input_proxy_codes(
    db_proxy_code: Any,
    variant_to_input_codes: dict[str, list[str]],
) -> list[str]:
    cleaned_db_proxy_code = to_clean_text(db_proxy_code)
    if cleaned_db_proxy_code is None:
        return []

    resolved_input_codes: list[str] = []
    for candidate in (cleaned_db_proxy_code, _extract_proxy_numeric_token(cleaned_db_proxy_code)):
        if candidate is None:
            continue
        for input_code in variant_to_input_codes.get(candidate, []):
            if input_code not in resolved_input_codes:
                resolved_input_codes.append(input_code)

    return resolved_input_codes


def get_pxitem_pk(proxy_code: str, connection: Any | None = None) -> int | None:
    cleaned_proxy_code = to_clean_text(proxy_code)
    if cleaned_proxy_code is None:
        return None
    pxitem_map = fetch_pxitem_map([cleaned_proxy_code], connection=connection)
    return pxitem_map.get(cleaned_proxy_code)


def get_plan_rows(pxitem_pk: int, connection: Any | None = None) -> list[dict[str, Any]]:
    conn, should_close = get_managed_connection(connection)
    cursor = conn.cursor()
    try:
        cursor.execute(PLAN_SQL, {"pxitem_pk": pxitem_pk})
        return fetch_all_dicts(cursor)
    finally:
        cursor.close()
        if should_close:
            conn.close()


def get_ps_candidates(
    pxitem_pk: int,
    art_id: Any = None,
    size_id: Any = None,
    clr_id: Any = None,
    ndl_id: Any = None,
    connection: Any | None = None,
    active_only: bool = False,
) -> list[dict[str, Any]]:
    resolved_ndl_id = ndl_id
    if resolved_ndl_id is None and size_id is None and clr_id is None and art_id is not None:
        # Backward-compatible support for callers that pass (pxitem_pk, ndl_id, ...)
        resolved_ndl_id = art_id
    if resolved_ndl_id is None:
        return []

    del art_id, size_id, clr_id

    conn, should_close = get_managed_connection(connection)
    cursor = conn.cursor()
    try:
        cursor.execute(
            PS_CANDIDATE_SQL,
            {
                "pxitem_pk": pxitem_pk,
                "ndl_id": resolved_ndl_id,
            },
        )
        rows = fetch_all_dicts(cursor)
    finally:
        cursor.close()
        if should_close:
            conn.close()

    if not active_only:
        return rows
    return [row for row in rows if to_clean_text(get_row_value(row, "STATUS")) == "A"]


def fetch_size_master_map(connection: Any | None = None) -> dict[int, str]:
    conn, should_close = get_managed_connection(connection)
    cursor = conn.cursor()
    try:
        cursor.execute(SIZE_MASTER_SQL)
        rows = fetch_all_dicts(cursor)
    finally:
        cursor.close()
        if should_close:
            conn.close()

    size_map: dict[int, str] = {}
    for row in rows:
        size_id = to_optional_int(get_row_value(row, "SIZE_ID"))
        size_desc = to_clean_text(get_row_value(row, "SIZE_DESC"))
        if size_id is None or size_desc is None:
            continue
        if size_id not in size_map:
            size_map[size_id] = size_desc
    return size_map


def fetch_pxitem_map(
    proxy_codes: list[str],
    connection: Any | None = None,
) -> dict[str, int]:
    cleaned_proxy_codes = unique_non_null_values([to_clean_text(code) for code in proxy_codes])
    if not cleaned_proxy_codes:
        return {}

    lookup_codes, variant_to_input_codes = _build_proxy_variant_lookup(cleaned_proxy_codes)
    if not lookup_codes:
        return {}

    conn, should_close = get_managed_connection(connection)
    in_clause, bind_values = build_in_clause("px", lookup_codes)
    sql = BATCH_PXITEM_SQL_TEMPLATE.format(in_clause=in_clause)

    cursor = conn.cursor()
    try:
        cursor.execute(sql, bind_values)
        rows = fetch_all_dicts(cursor)
    finally:
        cursor.close()
        if should_close:
            conn.close()

    pxitem_map: dict[str, int] = {}
    for row in rows:
        proxy_code = to_clean_text(get_row_value(row, "PXITEM_CODE"))
        pxitem_pk = to_optional_int(get_row_value(row, "TRANMST_PK"))
        if proxy_code is None or pxitem_pk is None:
            continue
        for input_proxy_code in _resolve_input_proxy_codes(proxy_code, variant_to_input_codes):
            if input_proxy_code not in pxitem_map:
                pxitem_map[input_proxy_code] = pxitem_pk
    return pxitem_map


def fetch_plan_rows_batch(
    proxy_codes: list[str],
    connection: Any | None = None,
) -> dict[str, list[dict[str, Any]]]:
    cleaned_proxy_codes = unique_non_null_values([to_clean_text(code) for code in proxy_codes])
    if not cleaned_proxy_codes:
        return {}

    lookup_codes, variant_to_input_codes = _build_proxy_variant_lookup(cleaned_proxy_codes)
    if not lookup_codes:
        return {}

    conn, should_close = get_managed_connection(connection)
    in_clause, bind_values = build_in_clause("pl", lookup_codes)
    sql = BATCH_PLAN_SQL_TEMPLATE.format(in_clause=in_clause)

    cursor = conn.cursor()
    try:
        cursor.execute(sql, bind_values)
        rows = fetch_all_dicts(cursor)
    finally:
        cursor.close()
        if should_close:
            conn.close()

    plan_map: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        proxy_code = to_clean_text(get_row_value(row, "PXITEM_CODE"))
        if proxy_code is None:
            continue
        for input_proxy_code in _resolve_input_proxy_codes(proxy_code, variant_to_input_codes):
            plan_map.setdefault(input_proxy_code, []).append(row)
    return plan_map


def fetch_ps_map(
    pxitem_pks: list[int],
    connection: Any | None = None,
) -> dict[tuple[Any, Any], list[dict[str, Any]]]:
    unique_pxitem_pks = unique_non_null_values([to_optional_int(pk) for pk in pxitem_pks])
    if not unique_pxitem_pks:
        return {}

    conn, should_close = get_managed_connection(connection)
    in_clause, bind_values = build_in_clause("ps", unique_pxitem_pks)
    sql = BATCH_PS_SQL_TEMPLATE.format(in_clause=in_clause)

    cursor = conn.cursor()
    try:
        cursor.execute(sql, bind_values)
        rows = fetch_all_dicts(cursor)
    finally:
        cursor.close()
        if should_close:
            conn.close()

    ps_map: dict[tuple[Any, Any], list[dict[str, Any]]] = {}
    for row in rows:
        pxitem_pk = to_optional_int(get_row_value(row, "PXITEM_FK"))
        if pxitem_pk is None:
            continue
        key = build_ps_lookup_key(pxitem_pk, get_row_value(row, "NDL_ID"))
        ps_map.setdefault(key, []).append(row)
    return ps_map
