from __future__ import annotations

from collections.abc import Sequence

from .models import Word


def avg_x(words: Sequence[Word]) -> float:
    return sum(word.x_center for word in words) / len(words)


def avg_y(words: Sequence[Word]) -> float:
    return sum(word.y_center for word in words) / len(words)


def join_row_text(words: Sequence[Word]) -> str:
    return " ".join(word.text for word in words)


def looks_like_grand_total(words: Sequence[Word]) -> bool:
    row_text = join_row_text(words).lower()
    return "grand" in row_text and "total" in row_text


def cluster_rows(words: Sequence[Word], y_tolerance: float) -> list[list[Word]]:
    if not words:
        return []

    ordered_words = sorted(words, key=lambda word: (word.y_center, word.x0))
    rows: list[list[Word]] = [[ordered_words[0]]]
    current_y = ordered_words[0].y_center

    for word in ordered_words[1:]:
        if abs(word.y_center - current_y) <= y_tolerance:
            rows[-1].append(word)
            current_y = avg_y(rows[-1])
            continue

        rows[-1].sort(key=lambda item: item.x0)
        rows.append([word])
        current_y = word.y_center

    rows[-1].sort(key=lambda item: item.x0)
    return rows
