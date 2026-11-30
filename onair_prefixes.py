"""Case-sensitive lookup in sorted, distinct identifiers."""
from bisect import bisect_left


def unique_prefix(keys, token):
    """Return the only matching key, or None for missing or ambiguous prefixes."""
    return classify_prefix(keys, token)[0]


def classify_prefix(keys, token):
    """Return the unique key and whether multiple identifiers match."""
    index = bisect_left(keys, token)
    if index == len(keys) or not keys[index].startswith(token):
        return None, False
    # All matches are contiguous. A second match immediately follows the first.
    if index + 1 < len(keys) and keys[index + 1].startswith(token):
        return None, True
    return keys[index], False
