from __future__ import annotations

import unittest
from unittest.mock import patch

from pipeline.proxy_loader import get_proxy_plan_attributes


class _FakeCursor:
    def __init__(self, rows: list[tuple[object, object, object]]) -> None:
        self._rows = rows
        self.query: str | None = None
        self.params: dict[str, object] | None = None
        self.closed = False

    def execute(self, query: str, params: dict[str, object]) -> None:
        self.query = query
        self.params = params

    def fetchall(self) -> list[tuple[object, object, object]]:
        return list(self._rows)

    def close(self) -> None:
        self.closed = True


class _FakeConnection:
    def __init__(self, rows: list[tuple[object, object, object]]) -> None:
        self.cursor_instance = _FakeCursor(rows)
        self.closed = False

    def cursor(self) -> _FakeCursor:
        return self.cursor_instance

    def close(self) -> None:
        self.closed = True


class ProxyPlanAttributeReductionTests(unittest.TestCase):
    def _fetch_attributes(
        self,
        rows: list[tuple[object, object, object]],
    ):
        connection = _FakeConnection(rows)
        with patch("pipeline.proxy_loader.get_connection", return_value=connection):
            attributes = get_proxy_plan_attributes("  px-0020  ")
        return attributes, connection

    def test_multiple_gen_single_ndl_single_prodcatg(self) -> None:
        attributes, connection = self._fetch_attributes(
            [
                (7, 14, 1),
                (19, 14, 1),
            ]
        )

        self.assertIsNone(attributes.gen_id)
        self.assertEqual(attributes.gen_ids, [7, 19])
        self.assertEqual(attributes.ndl_id, 14)
        self.assertEqual(attributes.ndl_ids, [14])
        self.assertEqual(attributes.prodcatg_id, 1)
        self.assertEqual(attributes.prodcatg_ids, [1])
        self.assertEqual(attributes.enrichment_status, "ambiguous_gen_id")
        self.assertTrue(connection.closed)
        self.assertTrue(connection.cursor_instance.closed)
        self.assertEqual(connection.cursor_instance.params, {"pxitem_code": "PX-0020"})
        self.assertIn("ON d.TRANMSTPK_FK = m.TRANMST_PK", connection.cursor_instance.query or "")
        self.assertIn("ON p.TRANDTL_PK = d.TRANDTLPK_FK", connection.cursor_instance.query or "")

    def test_single_gen_single_ndl_single_prodcatg(self) -> None:
        attributes, _ = self._fetch_attributes(
            [
                (2, 14, 1),
                (2, 14, 1),
                (2, None, 1),
            ]
        )

        self.assertEqual(attributes.gen_id, 2)
        self.assertEqual(attributes.gen_ids, [2])
        self.assertEqual(attributes.ndl_id, 14)
        self.assertEqual(attributes.ndl_ids, [14])
        self.assertEqual(attributes.prodcatg_id, 1)
        self.assertEqual(attributes.prodcatg_ids, [1])
        self.assertEqual(attributes.enrichment_status, "accepted")

    def test_no_rows_found(self) -> None:
        attributes, _ = self._fetch_attributes([])

        self.assertIsNone(attributes.gen_id)
        self.assertEqual(attributes.gen_ids, [])
        self.assertIsNone(attributes.ndl_id)
        self.assertEqual(attributes.ndl_ids, [])
        self.assertIsNone(attributes.prodcatg_id)
        self.assertEqual(attributes.prodcatg_ids, [])
        self.assertEqual(attributes.enrichment_status, "not_found")

    def test_multiple_values_for_all_three(self) -> None:
        attributes, _ = self._fetch_attributes(
            [
                (19, 33, 2),
                (7, 14, 1),
                (19, 14, 3),
                (7, 33, 2),
            ]
        )

        self.assertIsNone(attributes.gen_id)
        self.assertEqual(attributes.gen_ids, [7, 19])
        self.assertIsNone(attributes.ndl_id)
        self.assertEqual(attributes.ndl_ids, [14, 33])
        self.assertIsNone(attributes.prodcatg_id)
        self.assertEqual(attributes.prodcatg_ids, [1, 2, 3])
        self.assertEqual(attributes.enrichment_status, "ambiguous_gen_id")


if __name__ == "__main__":
    unittest.main()
