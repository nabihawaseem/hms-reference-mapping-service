from __future__ import annotations

import unittest

from models.match_models import MatchCandidate, MatchResult
from models.source_models import ParsedSourceRow
from pipeline.exception_handler import handle_exception_rows
from pipeline.parser import parse_description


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
        normalized_description=parsed["normalized_description"],
        tokens=list(parsed["tokens"]),
        identity_tokens=list(parsed["identity_tokens"]),
        variation_tokens=list(parsed["variation_tokens"]),
        noise_tokens=list(parsed["noise_tokens"]),
        family_signature=parsed["family_signature"],
        retrieval_keys=list(parsed["retrieval_keys"]),
    )


def _make_match_result(
    *,
    row_id: str,
    selected_conflicts: list[str],
    source_tied: bool,
    auto_selected: bool,
    score_gap: float | None,
) -> MatchResult:
    return MatchResult(
        row_id=row_id,
        status="matched",
        decision_stage="direct_match",
        match_type="direct_match",
        selected_proxy=1001,
        confidence=0.93,
        score_gap=score_gap,
        reason="direct_match",
        top_candidates=[
            MatchCandidate(
                row_id=row_id,
                proxy_id=1001,
                score=0.93,
                rank=1,
                matched_attributes=["pack_size", "length_category", "identity:CORE"],
                missing_attributes=[],
                conflicting_attributes=list(selected_conflicts),
            ),
            MatchCandidate(
                row_id=row_id,
                proxy_id=1002,
                score=0.61 if not source_tied else 0.93,
                rank=2,
                matched_attributes=["pack_size", "length_category"],
                missing_attributes=["identity:CORE"],
                conflicting_attributes=[],
            ),
        ],
        debug_fields={
            "top_score_tied": source_tied,
            "auto_selected_by_high_score_rule": auto_selected,
            "gap_autoselect_min_gap": 0.08,
        },
    )


class ExceptionHandlerSoftConflictTests(unittest.TestCase):
    def test_soft_proxy_only_audience_conflict_is_ignored_for_clear_winner_without_segment(self) -> None:
        source_row = _make_source_row("row-0001", "5PK CORE TRAINER SOCKS")
        match_result = _make_match_result(
            row_id=source_row.row_id,
            selected_conflicts=["family_conflict:proxy_only_audience:men"],
            source_tied=False,
            auto_selected=True,
            score_gap=0.32,
        )

        exception_rows = handle_exception_rows([source_row], [match_result], proxy_items=None)

        self.assertEqual(exception_rows, [])

    def test_proxy_only_audience_conflict_still_blocks_when_source_has_segment(self) -> None:
        source_row = _make_source_row("row-0002", "5PK MEN CORE TRAINER SOCKS")
        match_result = _make_match_result(
            row_id=source_row.row_id,
            selected_conflicts=["family_conflict:proxy_only_audience:men"],
            source_tied=False,
            auto_selected=True,
            score_gap=0.32,
        )

        exception_rows = handle_exception_rows([source_row], [match_result], proxy_items=None)

        self.assertEqual(len(exception_rows), 1)
        self.assertEqual(exception_rows[0].failure_stage, "conflicting_attributes")

    def test_proxy_only_audience_conflict_still_blocks_when_top_score_is_tied(self) -> None:
        source_row = _make_source_row("row-0003", "5PK CORE TRAINER SOCKS")
        match_result = _make_match_result(
            row_id=source_row.row_id,
            selected_conflicts=["family_conflict:proxy_only_audience:men"],
            source_tied=True,
            auto_selected=False,
            score_gap=0.0,
        )

        exception_rows = handle_exception_rows([source_row], [match_result], proxy_items=None)

        self.assertEqual(len(exception_rows), 1)
        self.assertEqual(exception_rows[0].failure_stage, "conflicting_attributes")

    def test_mixed_conflicts_remain_hard_conflicts(self) -> None:
        source_row = _make_source_row("row-0004", "5PK CORE TRAINER SOCKS")
        match_result = _make_match_result(
            row_id=source_row.row_id,
            selected_conflicts=[
                "family_conflict:proxy_only_audience:men",
                "family_conflict:length_category_mismatch",
            ],
            source_tied=False,
            auto_selected=True,
            score_gap=0.32,
        )

        exception_rows = handle_exception_rows([source_row], [match_result], proxy_items=None)

        self.assertEqual(len(exception_rows), 1)
        self.assertEqual(exception_rows[0].failure_stage, "conflicting_attributes")


if __name__ == "__main__":
    unittest.main()
