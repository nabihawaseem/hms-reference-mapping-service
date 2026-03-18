# Parsing Logic

## Scope
Description processing is split across:

- `pipeline/ingest.py`: PDF extraction and row filtering
- `pipeline/parser.py`: normalization, attribute extraction, and canonicalization

The parser is used for both source descriptions and proxy descriptions.

## Normalization Rules

### Text normalization
- Convert to uppercase.
- Trim leading and trailing whitespace.
- Collapse repeated whitespace to a single space.

### Abbreviation expansion
`parse_description()` applies replacements from `config/normalization_rules.json`:

- `AS -> ANKLE`
- `TL -> TRAINER LINER`
- `QTR -> QUARTER`
- `LOWCUT -> LOW CUT`
- `PPK -> PK`

The parser also contains built-in wearable length replacements:

- `AS -> ANKLE`
- `TL -> TRAINER LINER`
- `QTR -> QUARTER`

It then normalizes some phrases:

- `TRAINER LINERS` -> `TRAINER LINER`
- `ANKLE SOCKS` -> `ANKLE`
- `QUARTER SOCKS` -> `QUARTER`
- `CREW SOCKS` -> `CREW`

## Ingestion-Time Cleanup
Before `parse_description()` runs, `pipeline/ingest.py` cleans the raw style text:

- extracts a leading department code like `D15` into `dept_id`
- removes trailing numeric tokens
- removes known trailing non-style or program phrases:
  - `FLATSEAM`
  - `COMFORT TOE`
  - `PRIMARK COTTON PROJECT`
  - `RECYCLED POLYESTER`
- removes a trailing color token if the same color already appears earlier in the description

This cleanup happens while the row is still plain text. It reduces parser noise early.

## Attribute Extraction

### Pack size
- Regex: `\b(\d+)\s*(PK|PP|PPK)\b`
- Normalized to the `NPK` format such as `5PK`

### Color
- First matching value from the hard-coded color list:
  - `BLACK`, `WHITE`, `GREY`, `GRAY`, `NAVY`, `BLUE`, `RED`, `GREEN`, `BROWN`, `YELLOW`, `PURPLE`, `PINK`, `MULTI`

### Segment
- First matching value from:
  - `BABY`, `KIDS`, `BOYS`, `GIRLS`, `LADIES`, `WOMEN`, `MENS`, `MEN`

### Length category
- First matching value from:
  - `TRAINER LINER`, `TRAINER`, `LOW CUT`, `NO SHOW`, `KNEE HIGH`, `CREW`, `ANKLE`, `QUARTER`, `SNEAKER`, `LINER`

### Features
- Built from the remaining tokens after removing already-used pack, color, segment, and length terms.
- The parser excludes:
  - digits
  - pack tokens
  - `SOCK`
  - `SOCKS`
- Features keep order and uniqueness.

## Token Classification
The parser does more than flat attribute extraction. It also splits tokens into three groups.

### Identity tokens
Identity tokens are the terms that define the item's family. They include:
- structured fields such as pack size, segment, and length
- trusted feature tokens
- strong wearable identity terms such as `TRAINER`, `LINER`, `CREW`, `ARCH`, `CUSHION`, `THERMAL`

### Variation tokens
Variation tokens are descriptive but weaker differentiators. Color usually lands here unless it is already part of a stronger identity rule.

### Noise tokens
Noise tokens include:
- program or project markers
- technical markers
- technical codes
- known noise phrases such as `PRIMARK COTTON PROJECT` and `RECYCLED POLYESTER`

This token split is important because retrieval and matching do not treat every token equally.

## Family Signature and Retrieval Keys

### Family signature
- Built from:
  - `pack_size`
  - `segment`
  - `length_category`
  - identity tokens not already consumed by those fields
  - `color`
- Stored as a pipe-delimited string.

### Retrieval keys
- Starts with the family signature.
- Adds individual structured fields.
- Adds a combined structured key such as `5PK|MENS|CREW` when present.
- Adds identity tokens.

These fields are later used by `pipeline.candidate_retriever.py` to reduce the proxy search space.

## Canonical Description Generation
- `canonical_description` is currently produced by `_build_canonical_description()`.
- That function currently returns the expanded normalized description unchanged.
- In practice, canonicalization today means:
  - uppercase
  - abbreviation-expanded
  - whitespace-normalized
- There is no synonym collapsing beyond the explicit replacement rules above.

## Filtering Non-Style Rows
`pipeline.ingest.filter_style_rows()` is the gate that decides whether a row should be parsed at all.

### Rows removed before parsing
- headers
- totals
- page metadata
- rows without a pack-size pattern

### Current implication
- The parser is intentionally conservative.
- If a style line does not contain a detectable pack size, it will be dropped before it reaches matching.
