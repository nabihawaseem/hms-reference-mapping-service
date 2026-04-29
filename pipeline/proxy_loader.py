from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field

from customer_scope import CUSTOMER_ID
from db.oracle_connection import get_connection, get_connection_diagnostics
from models.proxy_models import ProxyItem
from pipeline.parser import parse_description
from utils.decorators import log_step, time_execution
from utils.logger import get_logger

logger = get_logger(__name__)

_MASTER_TABLE = "SMPL.FR_PXITEM_MST"
_DETAIL_TABLE = "SMPL.FR_PXITEM_DTL"
_CUSTOMER_PROGRAM_TABLE = "SMPL.FR_CUSTPROG_MST"

_JOIN_KEY_CANDIDATES = (
    ("TRANMST_PK", "TRANMST_PK"),
    ("TRANMST_PK", "TRANMST_FK"),
    ("TRANMST_PK", "MST_TRANMST_PK"),
    ("PXITEM_ID", "PXITEM_ID"),
    ("FR_PXITEM_ID", "FR_PXITEM_ID"),
    ("PROXY_ID", "PROXY_ID"),
    ("ITEM_ID", "ITEM_ID"),
)
_PROXY_ID_CANDIDATES = (
    "TRANMST_PK",
    "PXITEM_ID",
    "FR_PXITEM_ID",
    "PROXY_ID",
    "ITEM_ID",
    "ID",
)
_PROXY_CODE_CANDIDATES = (
    "PXITEM_CD",
    "PXITEM_CODE",
    "PROXY_CODE",
    "ITEM_CD",
    "ITEM_CODE",
    "CODE",
)
_DESCRIPTION_CANDIDATES = (
    "PXITEM_DESC",
    "DESCRIPTION",
    "ITEM_DESC",
    "PROXY_DESC",
    "DESCR",
    "DESC_TXT",
)
_PROG_ID_CANDIDATES = ("PROG_ID", "PROGRAM_ID")
_CUSTOMER_ID_CANDIDATES = ("CUST_ID", "CUSTOMER_ID", "CUSTID")
_NDL_ID_CANDIDATES = ("NDL_ID",)
_PRODCATG_ID_CANDIDATES = ("PRODCATG_ID", "PROD_CATG_ID", "PRODUCT_CATEGORY_ID")
_PROXY_ITEMS_CACHE: tuple[ProxyItem, ...] | None = None
_PROXY_CATALOG_SOURCE = (
    f"oracle://{_MASTER_TABLE}+{_DETAIL_TABLE}?customer_id={CUSTOMER_ID}"
)
_PROXY_ITEMS_LAST_LOAD_INFO: dict[str, Any] = {
    "status": "not_loaded",
    "load_succeeded": False,
    "source": _PROXY_CATALOG_SOURCE,
    "catalog_size": 0,
    "master_row_count": 0,
    "detail_row_count": 0,
    "used_process_cache": False,
    "force_refresh": False,
    "last_error": None,
    "last_loaded_at": None,
}
_PROXY_PLAN_ATTRIBUTES_SQL = """
SELECT DISTINCT
    p.GEN_ID,
    p.NDL_ID,
    p.PRODCATG_ID
FROM SMPL.FR_PXITEM_MST m
JOIN SMPL.FR_PXITEM_DTL d
    ON d.TRANMSTPK_FK = m.TRANMST_PK
JOIN SMPL.VW_PLAN_DTL p
    ON p.TRANDTL_PK = d.TRANDTLPK_FK
JOIN SMPL.FR_CUSTPROG_MST c
    ON c.PROG_ID = m.PROG_ID
WHERE m.PXITEM_CODE = :pxitem_code
  AND c.CUST_ID = :cust_id
"""


class ProxyPlanAttributes(BaseModel):
    gen_id: int | None = None
    ndl_id: int | None = None
    prodcatg_id: int | None = None
    gen_ids: list[int] = Field(default_factory=list)
    ndl_ids: list[int] = Field(default_factory=list)
    prodcatg_ids: list[int] = Field(default_factory=list)
    enrichment_status: str = "not_found"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _update_last_load_info(
    *,
    status: str,
    load_succeeded: bool,
    catalog_size: int,
    master_row_count: int = 0,
    detail_row_count: int = 0,
    used_process_cache: bool,
    force_refresh: bool,
    last_error: str | None = None,
) -> None:
    global _PROXY_ITEMS_LAST_LOAD_INFO
    _PROXY_ITEMS_LAST_LOAD_INFO = {
        "status": status,
        "load_succeeded": load_succeeded,
        "source": _PROXY_CATALOG_SOURCE,
        "catalog_size": catalog_size,
        "master_row_count": master_row_count,
        "detail_row_count": detail_row_count,
        "used_process_cache": used_process_cache,
        "force_refresh": force_refresh,
        "last_error": last_error,
        "last_loaded_at": _utc_now_iso(),
    }


def get_proxy_catalog_load_info() -> dict[str, Any]:
    return dict(_PROXY_ITEMS_LAST_LOAD_INFO)


def _summarize_connection_diagnostics(connection_diagnostics: dict[str, Any]) -> str:
    availability = connection_diagnostics.get("availability")
    if availability == "driver_missing":
        return (
            "Oracle driver 'oracledb' is not installed. "
            "Install it in the runtime environment before starting the service."
        )
    if availability == "incomplete_settings":
        return (
            "Oracle connection settings are incomplete. Missing: "
            f"{connection_diagnostics.get('missing_settings', [])}"
        )
    return "Oracle connection is unavailable."


def _normalize_column_name(column: str) -> str:
    return str(column).strip().upper()


def _pick_column(columns: list[str], candidates: tuple[str, ...]) -> str | None:
    normalized_columns = {_normalize_column_name(column): column for column in columns}
    for candidate in candidates:
        normalized_candidate = _normalize_column_name(candidate)
        if normalized_candidate in normalized_columns:
            return normalized_columns[normalized_candidate]
    return None


def _unique_columns(columns: list[str | None]) -> list[str]:
    ordered_columns: list[str] = []
    for column in columns:
        if column and column not in ordered_columns:
            ordered_columns.append(column)
    return ordered_columns


def _describe_table(connection: Any, table_name: str) -> list[str]:
    cursor = connection.cursor()
    try:
        cursor.execute(f"SELECT * FROM {table_name} WHERE 1 = 0")
        return [_normalize_column_name(item[0]) for item in cursor.description or []]
    finally:
        cursor.close()


def _fetch_rows(
    connection: Any,
    table_name: str,
    columns: list[str],
    *,
    where_clause: str | None = None,
    bind_params: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    if not columns:
        return []

    select_list = ", ".join(columns)
    query = f"SELECT {select_list} FROM {table_name}"
    if where_clause:
        query = f"{query} WHERE {where_clause}"
    cursor = connection.cursor()
    try:
        if bind_params:
            cursor.execute(query, bind_params)
        else:
            cursor.execute(query)
        column_names = [_normalize_column_name(item[0]) for item in cursor.description or []]
        return [dict(zip(column_names, row)) for row in cursor.fetchall()]
    finally:
        cursor.close()


def _build_customer_scope_clause(
    *,
    columns: list[str],
    prog_id_column: str | None,
) -> str | None:
    customer_id_column = _pick_column(columns, _CUSTOMER_ID_CANDIDATES)
    if customer_id_column is not None:
        return f"{customer_id_column} = :cust_id"

    if prog_id_column is not None:
        return (
            "EXISTS ("
            f"SELECT 1 FROM {_CUSTOMER_PROGRAM_TABLE} c "
            f"WHERE c.PROG_ID = {prog_id_column} AND c.CUST_ID = :cust_id"
            ")"
        )

    return None


def _build_detail_customer_scope_clause(
    *,
    detail_columns: list[str],
    detail_prog_id_column: str | None,
    detail_join_key: str | None,
    master_join_key: str | None,
) -> str | None:
    customer_id_column = _pick_column(detail_columns, _CUSTOMER_ID_CANDIDATES)
    if customer_id_column is not None:
        return f"{customer_id_column} = :cust_id"

    if detail_prog_id_column is not None:
        return (
            "EXISTS ("
            f"SELECT 1 FROM {_CUSTOMER_PROGRAM_TABLE} c "
            f"WHERE c.PROG_ID = {detail_prog_id_column} AND c.CUST_ID = :cust_id"
            ")"
        )

    if detail_join_key is not None and master_join_key is not None:
        return (
            "EXISTS ("
            f"SELECT 1 FROM {_MASTER_TABLE} m "
            f"JOIN {_CUSTOMER_PROGRAM_TABLE} c ON c.PROG_ID = m.PROG_ID "
            f"WHERE c.CUST_ID = :cust_id AND m.{master_join_key} = {detail_join_key}"
            ")"
        )

    return None


def _resolve_join_keys(
    master_columns: list[str],
    detail_columns: list[str],
) -> tuple[str, str] | None:
    master_column_set = {_normalize_column_name(column) for column in master_columns}
    detail_column_set = {_normalize_column_name(column) for column in detail_columns}
    for master_key, detail_key in _JOIN_KEY_CANDIDATES:
        normalized_master_key = _normalize_column_name(master_key)
        normalized_detail_key = _normalize_column_name(detail_key)
        if normalized_master_key in master_column_set and normalized_detail_key in detail_column_set:
            return normalized_master_key, normalized_detail_key
    return None


def _build_detail_lookup(
    detail_rows: list[dict[str, Any]],
    detail_join_key: str | None,
) -> dict[str, list[dict[str, Any]]]:
    lookup: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if detail_join_key is None:
        return lookup

    for row in detail_rows:
        key_value = row.get(detail_join_key)
        if key_value is None:
            continue
        lookup[str(key_value)].append(row)

    return lookup


def _first_value(rows: list[dict[str, Any]], column: str | None) -> Any:
    if column is None:
        return None

    for row in rows:
        value = row.get(column)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        return value

    return None


def _to_optional_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return int(value)
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
    return int(value)


def _normalize_proxy_code_value(proxy_code: str | None) -> str | None:
    if proxy_code is None:
        return None

    normalized_proxy_code = str(proxy_code).strip().upper()
    return normalized_proxy_code or None


def _to_optional_plan_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return int(value)
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return None
        return int(cleaned)
    return int(value)


def _sorted_unique_ints(values: list[int | None]) -> list[int]:
    return sorted({value for value in values if value is not None})


def get_proxy_plan_attributes(pxitem_code: str) -> ProxyPlanAttributes:
    """Fetch downstream plan attributes for one proxy code via the authoritative join path."""
    normalized_pxitem_code = _normalize_proxy_code_value(pxitem_code)
    if normalized_pxitem_code is None:
        return ProxyPlanAttributes(enrichment_status="not_found")

    connection = get_connection()
    if connection is None:
        logger.warning(
            "Oracle connection unavailable while enriching proxy code '%s'.",
            normalized_pxitem_code,
        )
        return ProxyPlanAttributes(enrichment_status="not_found")

    try:
        cursor = connection.cursor()
        try:
            cursor.execute(
                _PROXY_PLAN_ATTRIBUTES_SQL,
                {
                    "pxitem_code": normalized_pxitem_code,
                    "cust_id": CUSTOMER_ID,
                },
            )
            rows = cursor.fetchall()
        finally:
            cursor.close()
    finally:
        connection.close()

    if not rows:
        return ProxyPlanAttributes(enrichment_status="not_found")

    gen_ids = _sorted_unique_ints([_to_optional_plan_int(row[0]) for row in rows])
    ndl_ids = _sorted_unique_ints([_to_optional_plan_int(row[1]) for row in rows])
    prodcatg_ids = _sorted_unique_ints([_to_optional_plan_int(row[2]) for row in rows])

    gen_id = gen_ids[0] if len(gen_ids) == 1 else None
    ndl_id = ndl_ids[0] if len(ndl_ids) == 1 else None
    prodcatg_id = prodcatg_ids[0] if len(prodcatg_ids) == 1 else None

    if len(gen_ids) > 1:
        enrichment_status = "ambiguous_gen_id"
    elif len(gen_ids) == 1:
        enrichment_status = "accepted"
    else:
        enrichment_status = "not_found"

    return ProxyPlanAttributes(
        gen_id=gen_id,
        ndl_id=ndl_id,
        prodcatg_id=prodcatg_id,
        gen_ids=gen_ids,
        ndl_ids=ndl_ids,
        prodcatg_ids=prodcatg_ids,
        enrichment_status=enrichment_status,
    )


def _build_proxy_item(
    master_row: dict[str, Any],
    detail_rows: list[dict[str, Any]],
    proxy_id_column: str,
    proxy_code_column: str | None,
    description_column_master: str | None,
    description_column_detail: str | None,
    prog_id_column: str | None,
    ndl_id_column: str | None,
    prodcatg_id_column: str | None,
) -> ProxyItem | None:
    description_value = _first_value(detail_rows, description_column_detail)
    if description_value is None:
        description_value = _first_value([master_row], description_column_master)
    if description_value is None:
        return None

    proxy_id = _to_optional_int(master_row.get(proxy_id_column))
    if proxy_id is None:
        return None

    parsed = parse_description(str(description_value))
    proxy_code_value = _first_value([master_row], proxy_code_column)

    return ProxyItem(
        proxy_id=proxy_id,
        proxy_code=str(proxy_code_value or proxy_id),
        description=str(parsed["normalized_description"]),
        canonical_description=str(parsed["canonical_description"]),
        pack_size=parsed["pack_size"],
        color=parsed["color"],
        segment=parsed["segment"],
        length_category=parsed["length_category"],
        features=list(parsed["features"]),
        normalized_description=parsed["normalized_description"],
        tokens=list(parsed["tokens"]),
        identity_tokens=list(parsed["identity_tokens"]),
        variation_tokens=list(parsed["variation_tokens"]),
        noise_tokens=list(parsed["noise_tokens"]),
        family_signature=parsed["family_signature"],
        retrieval_keys=list(parsed["retrieval_keys"]),
        prog_id=_to_optional_int(_first_value([master_row], prog_id_column)),
        ndl_id=_to_optional_int(_first_value([master_row], ndl_id_column)),
        prodcatg_id=_to_optional_int(_first_value([master_row], prodcatg_id_column)),
    )


def _clone_proxy_items(items: tuple[ProxyItem, ...]) -> list[ProxyItem]:
    return [item.model_copy(deep=True) for item in items]


def clear_proxy_items_cache() -> None:
    """Clear process-local proxy item cache used by load_proxy_items."""
    global _PROXY_ITEMS_CACHE
    _PROXY_ITEMS_CACHE = None
    _update_last_load_info(
        status="cache_cleared",
        load_succeeded=False,
        catalog_size=0,
        used_process_cache=False,
        force_refresh=False,
    )


@time_execution
@log_step
def load_proxy_items(force_refresh: bool = False) -> list[ProxyItem]:
    """Load proxy items from Oracle, using an optional process-local cache."""
    global _PROXY_ITEMS_CACHE
    if not force_refresh and _PROXY_ITEMS_CACHE is not None:
        cached_count = len(_PROXY_ITEMS_CACHE)
        logger.info(
            "Proxy catalog load reused process cache from '%s' with %d items.",
            _PROXY_CATALOG_SOURCE,
            cached_count,
        )
        _update_last_load_info(
            status="loaded_from_process_cache",
            load_succeeded=True,
            catalog_size=cached_count,
            master_row_count=cached_count,
            used_process_cache=True,
            force_refresh=force_refresh,
        )
        return _clone_proxy_items(_PROXY_ITEMS_CACHE)

    logger.info(
        "Loading proxy catalog from '%s' (force_refresh=%s).",
        _PROXY_CATALOG_SOURCE,
        force_refresh,
    )
    connection = get_connection()
    if connection is None:
        connection_diagnostics = get_connection_diagnostics()
        connection_error = _summarize_connection_diagnostics(connection_diagnostics)
        logger.error(
            "Proxy catalog load failed before query execution. source='%s' "
            "dotenv_path=%s details=%s",
            _PROXY_CATALOG_SOURCE,
            connection_diagnostics.get("dotenv_path"),
            connection_error,
        )
        _update_last_load_info(
            status="connection_unavailable",
            load_succeeded=False,
            catalog_size=0,
            used_process_cache=False,
            force_refresh=force_refresh,
            last_error=connection_error,
        )
        return []

    try:
        master_columns = _describe_table(connection, _MASTER_TABLE)
        try:
            detail_columns = _describe_table(connection, _DETAIL_TABLE)
        except Exception as exc:
            logger.warning(
                "Unable to describe detail table %s. Continuing with master only. Details: %s",
                _DETAIL_TABLE,
                exc,
            )
            detail_columns = []

        proxy_id_column = _pick_column(master_columns, _PROXY_ID_CANDIDATES)
        if proxy_id_column is None:
            raise ValueError(
                f"Unable to identify proxy ID column in {_MASTER_TABLE}. "
                f"Detected columns: {master_columns}"
            )

        join_keys = _resolve_join_keys(master_columns, detail_columns)
        master_join_key, detail_join_key = join_keys if join_keys else (None, None)
        description_column_master = _pick_column(master_columns, _DESCRIPTION_CANDIDATES)
        description_column_detail = _pick_column(detail_columns, _DESCRIPTION_CANDIDATES)
        if description_column_master is None and description_column_detail is None:
            raise ValueError("Unable to identify a proxy description column in master/detail tables.")

        proxy_code_column = _pick_column(master_columns, _PROXY_CODE_CANDIDATES)
        prog_id_column = _pick_column(master_columns, _PROG_ID_CANDIDATES)
        ndl_id_column = _pick_column(master_columns, _NDL_ID_CANDIDATES)
        prodcatg_id_column = _pick_column(master_columns, _PRODCATG_ID_CANDIDATES)
        master_customer_scope_clause = _build_customer_scope_clause(
            columns=master_columns,
            prog_id_column=prog_id_column,
        )
        if master_customer_scope_clause is None:
            logger.error(
                "Unable to enforce customer filter CUST_ID=%s for %s; "
                "neither customer-id nor program-id columns are available. "
                "Returning no proxy items.",
                CUSTOMER_ID,
                _MASTER_TABLE,
            )
            return []

        master_rows = _fetch_rows(
            connection,
            _MASTER_TABLE,
            _unique_columns(
                [
                    proxy_id_column,
                    master_join_key,
                    proxy_code_column,
                    description_column_master,
                    prog_id_column,
                    ndl_id_column,
                    prodcatg_id_column,
                ]
            ),
            where_clause=master_customer_scope_clause,
            bind_params={"cust_id": CUSTOMER_ID},
        )
        if detail_join_key and description_column_detail:
            detail_prog_id_column = _pick_column(detail_columns, _PROG_ID_CANDIDATES)
            detail_customer_scope_clause = _build_detail_customer_scope_clause(
                detail_columns=detail_columns,
                detail_prog_id_column=detail_prog_id_column,
                detail_join_key=detail_join_key,
                master_join_key=master_join_key,
            )
            if detail_customer_scope_clause is None:
                logger.warning(
                    "Unable to enforce customer filter CUST_ID=%s for %s. "
                    "Skipping detail-row fetch to avoid cross-customer reads.",
                    CUSTOMER_ID,
                    _DETAIL_TABLE,
                )
                detail_rows = []
            else:
                detail_select_columns = _unique_columns(
                    [detail_join_key, description_column_detail, detail_prog_id_column]
                )
                try:
                    detail_rows = _fetch_rows(
                        connection,
                        _DETAIL_TABLE,
                        detail_select_columns,
                        where_clause=detail_customer_scope_clause,
                        bind_params={"cust_id": CUSTOMER_ID},
                    )
                except Exception as exc:
                    logger.warning(
                        "Unable to fetch detail rows from %s. Continuing with master only. Details: %s",
                        _DETAIL_TABLE,
                        exc,
                    )
                    detail_rows = []
        else:
            detail_rows = []
    except Exception as exc:
        _update_last_load_info(
            status="load_failed",
            load_succeeded=False,
            catalog_size=0,
            used_process_cache=False,
            force_refresh=force_refresh,
            last_error=str(exc),
        )
        logger.exception(
            "Proxy catalog load raised an error for source '%s'.",
            _PROXY_CATALOG_SOURCE,
        )
        raise
    finally:
        connection.close()

    detail_lookup = _build_detail_lookup(detail_rows, detail_join_key)
    proxy_items: list[ProxyItem] = []

    for master_row in master_rows:
        detail_matches = []
        if master_join_key is not None:
            detail_matches = detail_lookup.get(str(master_row.get(master_join_key)), [])
        proxy_item = _build_proxy_item(
            master_row=master_row,
            detail_rows=detail_matches,
            proxy_id_column=proxy_id_column,
            proxy_code_column=proxy_code_column,
            description_column_master=description_column_master,
            description_column_detail=description_column_detail,
            prog_id_column=prog_id_column,
            ndl_id_column=ndl_id_column,
            prodcatg_id_column=prodcatg_id_column,
        )
        if proxy_item is not None:
            proxy_items.append(proxy_item)

    _PROXY_ITEMS_CACHE = tuple(item.model_copy(deep=True) for item in proxy_items)
    _update_last_load_info(
        status="loaded",
        load_succeeded=True,
        catalog_size=len(proxy_items),
        master_row_count=len(master_rows),
        detail_row_count=len(detail_rows),
        used_process_cache=False,
        force_refresh=force_refresh,
        last_error=None,
    )
    logger.info(
        "Proxy catalog load completed from '%s': master_rows=%d detail_rows=%d "
        "catalog_size=%d cache_initialized=%s",
        _PROXY_CATALOG_SOURCE,
        len(master_rows),
        len(detail_rows),
        len(proxy_items),
        _PROXY_ITEMS_CACHE is not None,
    )
    return proxy_items

def find_proxy_item_by_code(
    proxy_code: str,
    proxy_items: list[ProxyItem] | None = None,
) -> ProxyItem | None:
    """Resolve one proxy item by code through the canonical proxy loader path."""
    normalized_target = _normalize_proxy_code_value(proxy_code)
    if normalized_target is None:
        return None

    def _find_in_items(items: list[ProxyItem]) -> ProxyItem | None:
        matched_items = [
            proxy_item
            for proxy_item in items
            if _normalize_proxy_code_value(proxy_item.proxy_code) == normalized_target
        ]
        if len(matched_items) > 1:
            raise ValueError(
                "Multiple proxy items share proxy_code "
                f"'{normalized_target}'. Cannot resolve cache hit deterministically."
            )
        if not matched_items:
            return None
        return matched_items[0]

    if proxy_items is not None:
        matched_proxy = _find_in_items(proxy_items)
        if matched_proxy is not None:
            return matched_proxy

    return _find_in_items(load_proxy_items())
