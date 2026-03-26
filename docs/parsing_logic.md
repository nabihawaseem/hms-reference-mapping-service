# Parsing Logic

## Parsing surface

Parsing behavior is split into two layers:

- Layout parsing: `pipeline/parsing/*` + `pipeline/ingest.py`
- Description parsing: `pipeline/parser.py`

The same description parser (`parse_description`) is applied to source rows and proxy rows.

## 1) Layout parsing from PDF

`pipeline.ingest.load_pdf()` calls `DynamicPDFTableParser.parse_pdf(file_path, page_number=1)`.

### Header detection (`pipeline/parsing/header.py`)

- Finds a row containing repeated `Period` tokens.
- Builds ordered period columns (`Period N`) and total column.
- Assigns x-boundaries to each numeric column.
- Extracts period date tokens from a lookback band above header.
- Produces period date metadata:
  - raw start/end tokens
  - normalized start/end
  - month name and month number
- Emits header validation flags when date tokens are missing/unparsed.

### Row parsing (`pipeline/parsing/rows.py`)

- Clusters words into rows by y-position.
- Separates descriptor words from numeric words by first numeric column.
- Extracts:
  - `dept_id` (`D\d+`)
  - style description tokens
  - period amounts and total
- Handles auxiliary descriptor columns by inferring text-column starts and selecting the style column.
- Adds per-row validation flags:
  - `duplicate_total_value`
  - `duplicate_amount:<period>`

### Row and document validation (`pipeline/parsing/validation.py`)

- Per row:
  - `missing_total`
  - `total_mismatch:<sum>!=<total>`
- Per document:
  - compares computed totals vs grand total row
  - emits flags like `grand_total_mismatch:<period>:...`

### Ingest dataframe output (`pipeline/ingest.py`)

Each row includes:

- `row_id`, `dept_id`, `raw_description`
- `period_amounts` (dict)
- `period_amount_records` (list with period/date metadata)
- `row_total`
- `source_y`, `source_top`, `source_bottom`
- `validation_flags`

Document model is stored in `frame.attrs["source_document"]`.

## 2) Style-row filtering and cleanup

`filter_style_rows()` removes non-style content before description parsing.

### Header/metadata suppression

Filters out rows matching patterns like:

- `STYLE DESCRIPTION`
- `GRAND TOTAL`
- `SUPPLIER`
- `QTYEUROPE`
- `DEPT STYLE DESCRIPTION`
- `AW26 SOCKS KEYLINES`

### Style gate

Row must contain pack-size token matching:

- `\b\d+\s*(PK|PP|PPK)\b`

### Cleanup transforms

- Extract leading dept prefix from description (`D15 ...`).
- Remove trailing numeric tokens.
- Remove known trailing terms:
  - `FLATSEAM`
  - `COMFORT TOE`
  - `PRIMARK COTTON PROJECT`
  - `RECYCLED POLYESTER`
- Remove duplicate trailing color token when color already appears earlier.

## 3) Description parsing (`pipeline/parser.py`)

### Normalization and replacement

`parse_description(description)` does:

1. uppercase + trim + collapse spaces
2. config replacement map from `config/normalization_rules.json`
3. default replacements (`AS`, `TL`, `QTR`) if not present in config
4. phrase normalization:
  - `TRAINER LINERS` -> `TRAINER LINER`
  - `ANKLE SOCKS` -> `ANKLE`
  - `QUARTER SOCKS` -> `QUARTER`
  - `CREW SOCKS` -> `CREW`

### Structured extraction

- `pack_size` from `\b(\d+)\s*(PK|PP|PPK)\b` (normalized to `NPK`)
- first matching `color`
- first matching `segment`
- first matching `length_category`
- `features` from remaining tokens after consuming structured terms

### Token grouping

- `tokens`: full tokenized normalized text
- `identity_tokens`: strong family-defining terms
- `variation_tokens`: weaker differentiators
- `noise_tokens`: program/technical/noise terms

Noise handling includes phrase-level suppression (e.g. `PRIMARK COTTON PROJECT`, `RECYCLED POLYESTER`), technical markers, and technical token patterns.

### Retrieval fields

- `family_signature`:
  - combines structured values + remaining identity + color
- `retrieval_keys`:
  - family signature
  - individual structured fields
  - structured composite key
  - identity tokens

### Canonical field

- `canonical_description` is currently the normalized expanded string (no additional semantic rewrite layer).

## Output contract

`parse_source_records(frame)` returns `ParsedSourceRow` objects with:

- original row metadata from layout parsing
- normalized description fields
- token groupings
- retrieval keys and family signature

These fields are the direct input for matching, retrieval, exception diagnostics, and payload export.
