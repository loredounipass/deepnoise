"""
Pure word-wrapping and caret-mapping utilities for DearPyGui text surfaces.

Dear ImGui's ``InputTextMultiline`` does not natively word-wrap long lines and
locks its internal edit buffer while focused. Using ``dpg.add_text`` with these
pure wrapping + coordinate helpers guarantees live, frame-accurate word wrapping
and exact caret/selection positioning without horizontal overflow.
"""

from typing import Callable, List, Tuple


def wrap_text_with_map(
    raw_text: str,
    max_width: float,
    measure_fn: Callable[[str], float],
) -> Tuple[str, List[int]]:
    """Wraps ``raw_text`` to fit within ``max_width`` pixels.

    Returns ``(wrapped_text, raw_map)`` where ``len(raw_map) == len(wrapped_text) + 1``
    and ``raw_map[i]`` gives the corresponding offset in ``raw_text``.
    """
    if not raw_text:
        return "", [0]
    if max_width <= 0:
        return raw_text, list(range(len(raw_text) + 1))

    out_chars: List[str] = []
    raw_map: List[int] = []

    def _emit_slice(start_idx: int, end_idx: int):
        for r_idx in range(start_idx, end_idx):
            out_chars.append(raw_text[r_idx])
            raw_map.append(r_idx)

    def _emit_space_break(space_idx: int):
        out_chars.append("\n")
        raw_map.append(space_idx)

    def _emit_synthetic_break(raw_idx: int):
        out_chars.append("\n")
        raw_map.append(raw_idx)

    total_len = len(raw_text)
    para_start = 0

    while para_start <= total_len:
        nl_pos = raw_text.find("\n", para_start)
        para_end = total_len if nl_pos == -1 else nl_pos

        line_start = para_start
        while line_start < para_end:
            if measure_fn(raw_text[line_start:para_end]) <= max_width:
                _emit_slice(line_start, para_end)
                break

            last_space_idx = -1
            pos = line_start
            overflowed = False

            while pos < para_end:
                sp_idx = raw_text.find(" ", pos, para_end)
                seg_end = para_end if sp_idx == -1 else sp_idx

                if seg_end > line_start and measure_fn(raw_text[line_start:seg_end]) <= max_width:
                    if sp_idx != -1:
                        if measure_fn(raw_text[line_start : sp_idx + 1]) <= max_width:
                            last_space_idx = sp_idx
                            pos = sp_idx + 1
                            continue
                        _emit_slice(line_start, sp_idx)
                        _emit_space_break(sp_idx)
                        line_start = sp_idx + 1
                        overflowed = True
                        break
                    pos = seg_end
                else:
                    if last_space_idx >= line_start:
                        _emit_slice(line_start, last_space_idx)
                        _emit_space_break(last_space_idx)
                        line_start = last_space_idx + 1
                        overflowed = True
                        break

                    if sp_idx == line_start:
                        _emit_space_break(sp_idx)
                        line_start = sp_idx + 1
                        overflowed = True
                        break

                    lo = line_start + 1
                    hi = seg_end
                    best = lo
                    while lo <= hi:
                        mid = (lo + hi) // 2
                        if measure_fn(raw_text[line_start:mid]) <= max_width:
                            best = mid
                            lo = mid + 1
                        else:
                            hi = mid - 1

                    _emit_slice(line_start, best)
                    if best < para_end:
                        if raw_text[best] == " ":
                            _emit_space_break(best)
                            line_start = best + 1
                        else:
                            _emit_synthetic_break(best)
                            line_start = best
                    else:
                        line_start = best
                    overflowed = True
                    break

            if not overflowed:
                _emit_slice(line_start, para_end)
                break

        if nl_pos == -1:
            break
        out_chars.append("\n")
        raw_map.append(nl_pos)
        para_start = nl_pos + 1

    raw_map.append(total_len)
    return "".join(out_chars), raw_map


def apply_wrapped_edit(
    prev_raw: str,
    prev_wrapped: str,
    prev_map: List[int],
    new_wrapped: str,
) -> str:
    """Projects an edit made on ``prev_wrapped`` back onto ``prev_raw``."""
    if new_wrapped == prev_wrapped:
        return prev_raw
    if not prev_wrapped or len(prev_map) != len(prev_wrapped) + 1:
        return new_wrapped

    p = 0
    limit = min(len(prev_wrapped), len(new_wrapped))
    while p < limit and prev_wrapped[p] == new_wrapped[p]:
        p += 1

    s = 0
    max_s = min(len(prev_wrapped) - p, len(new_wrapped) - p)
    while (
        s < max_s
        and prev_wrapped[len(prev_wrapped) - 1 - s] == new_wrapped[len(new_wrapped) - 1 - s]
    ):
        s += 1

    raw_start = prev_map[p]
    raw_end = prev_map[len(prev_wrapped) - s]
    inserted = new_wrapped[p : len(new_wrapped) - s]
    return prev_raw[:raw_start] + inserted + prev_raw[raw_end:]


def raw_to_wrapped_index(raw_idx: int, raw_map: List[int]) -> int:
    """Maps a raw character offset to its corresponding wrapped index."""
    if not raw_map:
        return 0
    clamped = max(0, min(raw_idx, raw_map[-1]))
    # Find the first wrapped position whose raw offset reaches clamped.
    # For a synthetic mid-word newline at clamped, prefer the position after '\n'
    # when typing moves into the next line.
    best = 0
    for w_idx, r_val in enumerate(raw_map):
        if r_val <= clamped:
            best = w_idx
        else:
            break
    return best


def wrapped_line_bounds(wrapped_text: str) -> List[Tuple[int, int]]:
    """Returns ``[(start, end), ...]`` character ranges for each visual line."""
    bounds: List[Tuple[int, int]] = []
    start = 0
    total = len(wrapped_text)
    while start <= total:
        nl = wrapped_text.find("\n", start)
        if nl == -1:
            bounds.append((start, total))
            break
        bounds.append((start, nl))
        start = nl + 1
    return bounds


def wrapped_index_to_line_col(
    wrapped_idx: int, bounds: List[Tuple[int, int]]
) -> Tuple[int, int]:
    """Converts a wrapped index into ``(line_index, column_offset)``."""
    for li, (ls, le) in enumerate(bounds):
        if wrapped_idx <= le:
            return li, max(0, wrapped_idx - ls)
    last_li = max(0, len(bounds) - 1)
    ls, le = bounds[last_li]
    return last_li, max(0, le - ls)


def x_to_column(
    line_text: str, target_x: float, measure_fn: Callable[[str], float]
) -> int:
    """Finds the nearest character column in ``line_text`` for pixel offset ``target_x``."""
    if target_x <= 0 or not line_text:
        return 0
    prev_w = 0.0
    for col in range(1, len(line_text) + 1):
        cur_w = measure_fn(line_text[:col])
        if cur_w >= target_x:
            return col - 1 if (target_x - prev_w) < (cur_w - target_x) else col
        prev_w = cur_w
    return len(line_text)
