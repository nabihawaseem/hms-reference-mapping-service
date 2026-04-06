from __future__ import annotations

import unittest

import pandas as pd

from models.match_models import MatchCandidate, MatchResult
from models.proxy_models import ProxyItem
from models.source_models import ParsedSourceRow
from pipeline.parser import parse_description
from pipeline.ro_builder import DTL_SHEET, MST_SHEET, build_ro_payload, build_ro_payloads


def _make_source_row(row_id: str, description: str) -> ParsedSourceRow:
    parsed = parse_description(description)
    return ParsedSourceRow(
        row_id=row_id,
        raw_description=description,
        canonical_description=parsed["canonical_description"],
        pack_size=parsed["pack_size"],
        color=parsed["color"],
        segment=parsed["segment"],
        length_category=parsed["length_category"],
        features=list(parsed["features"]),
    )


def _make_proxy_item(proxy_id: int, description: str, proxy_code: str) -> ProxyItem:
    parsed = parse_description(description)
    return ProxyItem(
        proxy_id=proxy_id,
        proxy_code=proxy_code,
        description=parsed["normalized_description"],
        canonical_description=parsed["canonical_description"],
        pack_size=parsed["pack_size"],
        color=parsed["color"],
        segment=parsed["segment"],
        length_category=parsed["length_category"],
        features=list(parsed["features"]),
    )


def _make_match_result(
    row_id: str,
    proxy_id: int,
    *,
    gen_id: int | None,
    gen_ids: list[int],
    enrichment_status: str,
    ndl_id: int | None = None,
    ndl_desc: str | None = None,
    prodcatg_id: int | None = None,
) -> MatchResult:
    return MatchResult(
        row_id=row_id,
        status="matched",
        decision_stage="exact_match",
        match_type="exact_match",
        selected_proxy=proxy_id,
        confidence=1.0,
        reason="exact_match",
        top_candidates=[
            MatchCandidate(
                row_id=row_id,
                proxy_id=proxy_id,
                score=1.0,
                rank=1,
                matched_attributes=["canonical_description"],
                missing_attributes=[],
                conflicting_attributes=[],
            )
        ],
        gen_id=gen_id,
        ndl_id=ndl_id,
        ndl_desc=ndl_desc,
        prodcatg_id=prodcatg_id,
        gen_ids=list(gen_ids),
        ndl_ids=[ndl_id] if ndl_id is not None else [],
        ndl_descs=[ndl_desc] if ndl_desc is not None else [],
        prodcatg_ids=[prodcatg_id] if prodcatg_id is not None else [],
        enrichment_attempted=True,
        enrichment_status=enrichment_status,
        enrichment_pxitem_code="PX-0020",
        debug_fields={},
    )


class ROBuilderEnrichmentTests(unittest.TestCase):
    def test_build_ro_payload_uses_enriched_gen_fields(self) -> None:
        source_row = _make_source_row("row-0001", "BETA 3PK BLACK CREW SPORT SOCKS")
        proxy_item = _make_proxy_item(20, "BETA 3PK BLACK CREW SPORT SOCKS", proxy_code="PX-0020")
        match_result = _make_match_result(
            source_row.row_id,
            proxy_item.proxy_id,
            gen_id=2,
            gen_ids=[2],
            enrichment_status="accepted",
            ndl_id=14,
            ndl_desc="RG-SPORT",
            prodcatg_id=1,
        )

        payload_dict = build_ro_payload([match_result], [source_row], [proxy_item])
        mst_frame = payload_dict[MST_SHEET]

        self.assertEqual(len(mst_frame), 1)
        self.assertEqual(mst_frame.loc[0, "PROG_ID"], 2)
        self.assertEqual(mst_frame.loc[0, "GEN_IDS"], "2")
        self.assertEqual(mst_frame.loc[0, "GEN_ID_STATUS"], "accepted")
        self.assertEqual(mst_frame.loc[0, "NDL_ID"], 14)
        self.assertEqual(mst_frame.loc[0, "NDL_DESC"], "RG-SPORT")
        self.assertEqual(mst_frame.loc[0, "PRODCATG_ID"], 1)

    def test_build_ro_payload_includes_all_gen_ids_when_multiple(self) -> None:
        source_row = _make_source_row("row-0002", "BETA 3PK BLACK CREW SPORT SOCKS")
        proxy_item = _make_proxy_item(20, "BETA 3PK BLACK CREW SPORT SOCKS", proxy_code="PX-0020")
        match_result = _make_match_result(
            source_row.row_id,
            proxy_item.proxy_id,
            gen_id=None,
            gen_ids=[7, 19],
            enrichment_status="ambiguous_gen_id",
            ndl_id=None,
            ndl_desc=None,
            prodcatg_id=None,
        )

        payload_dict = build_ro_payload([match_result], [source_row], [proxy_item])
        mst_frame = payload_dict[MST_SHEET]

        self.assertEqual(len(mst_frame), 1)
        self.assertTrue(pd.isna(mst_frame.loc[0, "PROG_ID"]))
        self.assertEqual(mst_frame.loc[0, "GEN_IDS"], "7 | 19")
        self.assertEqual(mst_frame.loc[0, "GEN_ID_STATUS"], "ambiguous_gen_id")

        payloads = build_ro_payloads([source_row], [match_result], [proxy_item])
        self.assertEqual(len(payloads), 1)
        self.assertIsNone(payloads[0].roentry_mst.prog_id)
        self.assertEqual(payloads[0].roentry_mst.gen_ids, [7, 19])
        self.assertEqual(payloads[0].roentry_mst.gen_id_status, "ambiguous_gen_id")
        self.assertIsNone(payloads[0].roentry_mst.ndl_desc)

    def test_build_ro_payload_includes_pair_pack_and_adjusted_month_values(self) -> None:
        source_row = _make_source_row("row-0003", "5PK BLACK CREW SOCKS")
        source_row = source_row.model_copy(
            update={
                "pair_pack": 5,
                "monthly_values": {
                    "January": 20000.0,
                    "March": 37500.0,
                    "April": 22500.0,
                },
                "monthly_adjusted_values": {
                    "January_adj": 8333.333333333334,
                    "March_adj": 15625.0,
                    "April_adj": 9375.0,
                },
            }
        )
        proxy_item = _make_proxy_item(20, "5PK BLACK CREW SOCKS", proxy_code="PX-0020")
        match_result = _make_match_result(
            source_row.row_id,
            proxy_item.proxy_id,
            gen_id=2,
            gen_ids=[2],
            enrichment_status="accepted",
        )

        payload_dict = build_ro_payload([match_result], [source_row], [proxy_item])
        dtl_frame = payload_dict[DTL_SHEET]

        self.assertEqual(len(dtl_frame), 1)
        self.assertEqual(dtl_frame.loc[0, "PAIR_PACK"], 5)
        self.assertEqual(dtl_frame.loc[0, "January"], 20000.0)
        self.assertAlmostEqual(dtl_frame.loc[0, "January_adj"], 8333.333333333334)
        self.assertAlmostEqual(dtl_frame.loc[0, "March_adj"], 15625.0)
        self.assertAlmostEqual(dtl_frame.loc[0, "April_adj"], 9375.0)


if __name__ == "__main__":
    unittest.main()
