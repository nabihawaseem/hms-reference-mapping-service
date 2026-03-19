from __future__ import annotations

import re

DATE_TOKEN_RE = re.compile(r"^\d{2}-[A-Za-z]{3}$")
DATE_WORD_RE = re.compile(r"^(WC|WE|to|\d{2}-[A-Za-z]{3})$", re.IGNORECASE)
DEPT_TOKEN_RE = re.compile(r"^D\d+$", re.IGNORECASE)
NUMERIC_TOKEN_RE = re.compile(r"^(?:\d{1,3}(?:,\d{3})*|\d+)$")
PERIOD_TOKEN_RE = re.compile(r"^Period$", re.IGNORECASE)
TOTAL_TOKEN_RE = re.compile(r"^Total$", re.IGNORECASE)

DATE_BAND_LOOKBACK = 75.0
DATE_BAND_BUFFER = 10.0
DEFAULT_COLUMN_MARGIN = 40.0
NUMERIC_CLUSTER_TOLERANCE = 8.0
