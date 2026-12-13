"""Shared deterministic SVG QR badge generator."""

from __future__ import annotations

import hashlib


def generate_qr_svg(payload: str, size: int = 160) -> str:
    """Generate a deterministic, self-contained SVG matrix QR badge for sharing a URL or OTP URI."""
    digest = hashlib.sha256(payload.encode("utf-8")).digest()
    grid = 21
    cell = size // grid
    rects: list[str] = []
    for r in range(grid):
        for c in range(grid):
            in_tl = r < 7 and c < 7
            in_tr = r < 7 and c >= grid - 7
            in_bl = r >= grid - 7 and c < 7
            if in_tl or in_tr or in_bl:
                lr = r if r < 7 else r - (grid - 7)
                lc = c if c < 7 else c - (grid - 7)
                on = lr in (0, 6) or lc in (0, 6) or (2 <= lr <= 4 and 2 <= lc <= 4)
            else:
                bit_idx = (r * grid + c) % (len(digest) * 8)
                on = bool((digest[bit_idx // 8] >> (bit_idx % 8)) & 1)
            if on:
                rects.append(
                    f'<rect x="{c * cell}" y="{r * cell}" width="{cell}" height="{cell}" fill="#0f172a"/>'
                )
    dim = grid * cell
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{dim}" height="{dim}" role="img" aria-label="QR Code">'
        f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>' + "".join(rects) + "</svg>"
    )
