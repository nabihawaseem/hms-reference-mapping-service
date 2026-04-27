# Service Architecture

## Entry Points

- `api_service.main:app`
- `mapping_core.service.map_single_description`
- `mapping_core.service.map_batch`

## Mapping Pipeline

For each input description:

1. Parse and normalize via `pipeline.parser.parse_description`.
2. Build one `ParsedSourceRow` from parsed attributes.
3. Use globally cached proxies loaded via `pipeline.proxy_loader.load_proxy_items`.
4. Run `pipeline.matcher.match_rows`.
5. Return:
   - matcher `status` (pass-through)
   - `best_match`
   - top 3 ranked candidates from `match_result.top_candidates`
   - diagnostics metadata

## Proxy Catalog Cache

`mapping_core.service` maintains process-global cache state:

- `_PROXY_CATALOG`
- `_PROXY_LOOKUP_BY_ID`
- `_PROXY_CATALOG_INITIALIZED`
- `_PROXY_CATALOG_INIT_COUNT`

Behavior:

- loaded at startup from `api_service.main`
- reused for all requests
- DB failures fall back to empty catalog while service still starts

## Mapping Cache

`pipeline.mapping_cache` maintains process-global cache state loaded from PostgreSQL:

- source table: `public.primark_proxy`
- initialized at startup from `api_service.main`
- reused for all requests (no DB calls in request path)
- cache load failures fall back to empty cache while service still starts

## Diagnostics

`diagnostics` contains:

- `parser`: extracted structured attributes (pack size, segment, tokens, etc.)
- `matching`: stage/reason/confidence/ranks/debug fields
- `proxy_cache`: initialization state and counts
