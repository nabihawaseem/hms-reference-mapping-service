from __future__ import annotations

from models.match_models import MatchCandidate


def rerank_matches(candidates: list[MatchCandidate]) -> list[MatchCandidate]:
    """Sort matches by score as a stand-in for LLM reranking."""
    return sorted(candidates, key=lambda candidate: candidate.score, reverse=True)
