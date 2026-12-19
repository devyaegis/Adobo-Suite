"""Word shingles and winnowing (Schleimer et al., 2003)."""
from __future__ import annotations

import hashlib

K = 5  # words per shingle
W = 4  # winnowing window; any shared run of >= K+W-1 = 8 words is guaranteed to be found


def h64(s: str) -> int:
    return int.from_bytes(hashlib.blake2b(s.encode(), digest_size=8).digest(), "big", signed=True)


def shingle_hashes(norms: list[str], k: int = K) -> list[int]:
    return [h64(" ".join(norms[i : i + k])) for i in range(len(norms) - k + 1)]


def winnow(hashes: list[int], w: int = W) -> list[tuple[int, int]]:
    """Return (hash, position) fingerprints."""
    if not hashes:
        return []
    if len(hashes) <= w:
        i = min(range(len(hashes)), key=lambda j: hashes[j])
        return [(hashes[i], i)]
    out, last = [], -1
    for s in range(len(hashes) - w + 1):
        window = hashes[s : s + w]
        m = min(window)
        pos = s + max(j for j, h in enumerate(window) if h == m)
        if pos != last:
            out.append((m, pos))
            last = pos
    return out


def position_index(hashes: list[int]) -> dict[int, list[int]]:
    idx: dict[int, list[int]] = {}
    for i, h in enumerate(hashes):
        idx.setdefault(h, []).append(i)
    return idx
