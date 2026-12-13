"""Rank literal catalogue matches ahead of one-edit color name matches."""

import re

_NAME_WORDS = re.compile(r"[^\W_]+")
_HEX_CODE = re.compile(r"[0-9a-f]{6}")
_MIN_WORD_LENGTH = 4


def _within_one_edit(first: str, second: str) -> bool:
    """Allow one inserted, deleted, replaced or transposed character."""
    if len(first) > len(second):
        first, second = second, first
    if len(second) - len(first) > 1:
        return False
    for index, (left, right) in enumerate(zip(first, second)):
        if left == right:
            continue
        if len(first) < len(second):
            return first[index:] == second[index + 1 :]
        return first[index + 1 :] == second[index + 1 :] or (
            first[index : index + 2] == second[index : index + 2][::-1]
            and first[index + 2 :] == second[index + 2 :]
        )
    return True


def search_rank(
    query: str,
    name: str,
    manufacturer: str,
    filament_type: str,
    parent_type: str | None,
    hex_color: str,
) -> int | None:
    """Count corrections in a case-folded query, or return None on a mismatch."""
    text = f"{manufacturer} {name} {filament_type} {parent_type or ''} {hex_color}"
    text = text.casefold()
    rank = 0
    name_words = None
    for term in query.split():
        if term in text:
            continue
        if (
            len(term) < _MIN_WORD_LENGTH
            or not term.isalpha()
            or _HEX_CODE.fullmatch(term)
        ):
            return None
        if name_words is None:
            name_words = [
                word
                for word in _NAME_WORDS.findall(name.casefold())
                if len(word) >= _MIN_WORD_LENGTH and word.isalpha()
            ]
        if not any(_within_one_edit(term, word) for word in name_words):
            return None
        rank += 1
    return rank
