from __future__ import annotations

import re

_MONTH_TOKEN_PATTERN = (
    r"(?:"
    r"JAN(?:UARY)?|"
    r"FEB(?:RUARY)?|"
    r"MAR(?:CH)?|"
    r"APR(?:IL)?|"
    r"MAY|"
    r"JUN(?:E)?|"
    r"JUL(?:Y)?|"
    r"AUG(?:UST)?|"
    r"SEP(?:T(?:EMBER)?)?|"
    r"OCT(?:OBER)?|"
    r"NOV(?:EMBER)?|"
    r"DEC(?:EMBER)?"
    r")"
)
DATE_TOKEN_RE = re.compile(
    rf"^\d{{1,2}}(?:\s*[-/]\s*|\s+){_MONTH_TOKEN_PATTERN}$",
    re.IGNORECASE,
)
DATE_WORD_RE = re.compile(
    rf"^(?:WC|WE|TO|\d{{1,2}}|{_MONTH_TOKEN_PATTERN}|\d{{1,2}}(?:\s*[-/]\s*|\s+){_MONTH_TOKEN_PATTERN})$",
    re.IGNORECASE,
)
DEPT_TOKEN_RE = re.compile(r"^D\d+$", re.IGNORECASE)
NUMERIC_TOKEN_RE = re.compile(r"^(?:\d{1,3}(?:,\d{3})*|\d+)$")
PERIOD_TOKEN_RE = re.compile(r"^Period$", re.IGNORECASE)
TOTAL_TOKEN_RE = re.compile(r"^Total$", re.IGNORECASE)

DATE_BAND_LOOKBACK = 75.0
DATE_BAND_BUFFER = 10.0
DEFAULT_COLUMN_MARGIN = 40.0
NUMERIC_CLUSTER_TOLERANCE = 8.0
