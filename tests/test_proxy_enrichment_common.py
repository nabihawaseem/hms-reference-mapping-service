from __future__ import annotations

from proxy_enrichment.common import to_full_proxy_code


def test_to_full_proxy_code_formats_numeric_values() -> None:
    assert to_full_proxy_code("3732") == "PX-003732"
    assert to_full_proxy_code(3732) == "PX-003732"
    assert to_full_proxy_code("3732.0") == "PX-003732"


def test_to_full_proxy_code_normalizes_prefixed_values() -> None:
    assert to_full_proxy_code("px-003732") == "PX-003732"
    assert to_full_proxy_code("PX 3732") == "PX-003732"

