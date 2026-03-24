from __future__ import annotations

import unittest

from models.match_models import MatchCandidate, MatchResult
from models.source_models import ParsedSourceRow
from pipeline.exception_handler import handle_exception_rows


def _source_row(row_id: str, raw_description: str) -> ParsedSourceRow:
    return ParsedSourceRow(
        row_id=row_id,
        raw_description=raw_description,
        canonical_description=raw_description.upper(),
        family_signature="5PK|ANKLE",
        identity_tokens=["5PK", "ANKLE"],
    )


def _candidate(
    row_id: str,
    proxy_id: int,
    score: float,
    rank: int,
    *,
    conflicts: list[str] | None = None,
) -> MatchCandidate:
    return MatchCandidate(
        row_id=row_id,
        proxy_id=proxy_id,
        score=score,
        rank=rank,
        matched_attributes=[],
        missing_attributes=[],
        conflicting_attributes=conflicts or [],
    )


class ExceptionHandlerConflictTests(unittest.TestCase):
    def test_matched_row_with_conflicts_only_in_non_selected_candidates_is_not_exception(self) -> None:
        row_id = "row-0001"
        source_rows = [_source_row(row_id, "BS 5PK BLACK SPORT TERRY AS")]
        match_results = [
            MatchResult(
                row_id=row_id,
                status="matched",
                decision_stage="direct_match",
                match_type="direct_match",
                selected_proxy=3732,
                confidence=0.9919,
                reason="direct_match",
                top_candidates=[
                    _candidate(row_id, 3732, 0.9919, 1, conflicts=[]),
                    _candidate(row_id, 3733, 0.9435, 2, conflicts=[]),
                    _candidate(row_id, 3731, 0.9435, 3, conflicts=["color"]),
                ],
            )
        ]

        exception_rows = handle_exception_rows(source_rows, match_results, proxy_items=None)
        self.assertEqual(exception_rows, [])

    def test_matched_row_with_conflicts_in_selected_candidate_is_exception(self) -> None:
        row_id = "row-0002"
        source_rows = [_source_row(row_id, "BS 5PK BLACK SPORT TERRY AS")]
        match_results = [
            MatchResult(
                row_id=row_id,
                status="matched",
                decision_stage="direct_match",
                match_type="direct_match",
                selected_proxy=3732,
                confidence=0.9919,
                reason="direct_match",
                top_candidates=[
                    _candidate(row_id, 3732, 0.9919, 1, conflicts=["color"]),
                    _candidate(row_id, 3733, 0.9435, 2, conflicts=[]),
                ],
            )
        ]

        exception_rows = handle_exception_rows(source_rows, match_results, proxy_items=None)
        self.assertEqual(len(exception_rows), 1)
        self.assertIn("selected candidate", exception_rows[0].reason)


if __name__ == "__main__":
    unittest.main()
