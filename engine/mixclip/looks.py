"""A clip's look: how its picture fills the vertical frame.

  full          the 9:16 cut fills the frame: the default, and what every clip was before there were looks
  whole         the whole picture, uncropped, in front of the same clip's 9:16 cut, blurred and darkened
  wide          a wider, almost square piece of the picture (the full height; 62% of a 16:9 video's width) over that blur
  whole-black, wide-black   the same two over plain black
Only where things go is worked out here, in 1080x1920 units; export.py draws it, and the review screen (app.js, frontBox)
works it out the same way. A picture of another shape (filmed upright, say) keeps its proportions, between the parts
Instagram covers at the top and the bottom.
"""

from __future__ import annotations

LOOKS = ("full", "whole", "wide", "whole-black", "wide-black")
CLEAR = (65, 270, 1015, 1250)   # x0 y0 x1 y1: what Instagram's name, caption and buttons leave free
WIDE = (1080, 980)              # the wider picture's size
MIDDLE = 824                    # the middle of the whole picture: a little above the frame's own
BLUR = ((270, 480), 9, 0.6)     # the size it is blurred at, how much, and how bright it stays


def even(x: float) -> int:
    return 2 * int(x / 2 + 0.5)


def front_box(look: str, src_w: float, src_h: float) -> tuple[int, int, int, int] | None:
    """(x, y, width, height) of the picture in front; None when the picture fills the frame."""
    if look not in LOOKS[1:]:
        return None
    if look.startswith("wide"):
        return 0, CLEAR[1], *WIDE
    s = min(1080 / src_w, WIDE[1] / src_h)
    w, h = min(1080, even(src_w * s)), min(WIDE[1], even(src_h * s))
    return even((1080 - w) / 2), min(max(CLEAR[1], even(MIDDLE - h / 2)), CLEAR[3] - h), w, h


def wide_window(src_w: int, src_h: int) -> tuple[int, int]:
    """(width, height) of the piece of the video the wider picture shows: its full height, or its full width if that's less."""
    w, h = even(src_h * WIDE[0] / WIDE[1]), src_h
    if w > src_w:
        w = src_w - src_w % 2
        h = min(src_h, even(w * WIDE[1] / WIDE[0]))
    return w, h


def wider(x: float, src_w: int, src_h: int) -> float:
    """A position of the 9:16 frame, as the position of the wider picture with the same middle (or as near as the edge allows)."""
    narrow, wide = min(src_w, src_h * 9 / 16), wide_window(src_w, src_h)[0]
    room = src_w - wide
    return min(1.0, max(0.0, (x * (src_w - narrow) + (narrow - wide) / 2) / room)) if room >= 1 else 0.5


def words_bottom(box: tuple[int, int, int, int]) -> int:
    """Where a line of words ends: just above the picture, or low on it when there's no room above for two rows."""
    _, y, _, h = box
    return y - 36 if y - 36 - CLEAR[1] >= 130 else min(1215, y + h - 35)
