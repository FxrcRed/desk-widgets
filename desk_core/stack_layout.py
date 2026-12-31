"""Pure vertical-stack height calculation for Desk Widgets compact cards."""
import math

DEFAULT_GAP = 12
COLUMN_TOLERANCE = 24
MIN_BOTTOM_MARGIN = 16
MAX_BOTTOM_MARGIN = 24
HEALTH_FLAT_DOCK_H = 186
HEALTH_NARROW_BASE_H = 230
HEALTH_PLAN_BASE_H = 236
HEALTH_MOVE_LINE_H = 26
HEALTH_MOVE_CUE_H = 42
DDL_BASE_CHROME_H = 126
DDL_EMPTY_BODY_H = 34
DDL_GROUP_HEAD_H = 20
DDL_GROUP_GAP_H = 8
DDL_ROW_WIDE_H = 31
DDL_ROW_NARROW_H = 46


def _clamp(value: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(value)))


def estimate_ddl_compact_height(data: dict | None, width: int, min_h: int, max_h: int) -> int:
    """Estimate compact DDL window height (logical px) to hug active rows without blank void."""
    active = [d for d in ((data or {}).get("ddls") or []) if not d.get("done")]
    if not active:
        return _clamp(DDL_BASE_CHROME_H + DDL_EMPTY_BODY_H, min_h, max_h)

    groups: dict[str, int] = {}
    for item in active:
        cat = item.get("category")
        if cat not in ("billing", "project", "general"):
            cat = "general"
        groups[cat] = groups.get(cat, 0) + 1

    show_headers = len(groups) > 1 or ("general" not in groups)
    row_h = DDL_ROW_WIDE_H if width > 300 else DDL_ROW_NARROW_H
    body_h = 0
    for idx, count in enumerate(groups.values()):
        if idx > 0:
            body_h += DDL_GROUP_GAP_H
        if show_headers:
            body_h += DDL_GROUP_HEAD_H
        body_h += count * row_h

    return _clamp(DDL_BASE_CHROME_H + body_h + 6, min_h, max_h)


def estimate_health_compact_heights(
    data: dict | None, width: int, min_h: int, max_h: int
) -> tuple[int, int]:
    """Return (ideal_h, comfort_max_h) for compact Health card (logical px).

    When today's plan is masked, missing, or has no safe workout details/moves,
    keeps the calm compact dock height rather than stretching empty whitespace.
    """
    base_h = _clamp(HEALTH_FLAT_DOCK_H if width >= 310 else HEALTH_NARROW_BASE_H, min_h, max_h)
    if not data or not data.get("ok"):
        return base_h, base_h

    today = data.get("today_row")
    if not today or today.get("plan_sensitive"):
        return base_h, base_h

    ex_group = (today.get("ex_group") or "").strip()
    moves = []
    if ex_group:
        for grp in data.get("exercises") or []:
            if grp.get("sensitive"):
                continue
            if ex_group in (grp.get("title") or ""):
                moves = [it for it in (grp.get("items") or []) if not it.get("sensitive")]
                if moves:
                    break

    if moves:
        ideal = HEALTH_PLAN_BASE_H + len(moves) * HEALTH_MOVE_LINE_H + 8
        comfort = HEALTH_PLAN_BASE_H + len(moves) * HEALTH_MOVE_CUE_H + 14
        return _clamp(ideal, min_h, max_h), _clamp(max(ideal, comfort), min_h, max_h)

    detail = "" if today.get("detail_sensitive") else (today.get("detail") or "").strip()
    if detail:
        chars_per_line = max(12, int((width - 34) / 12.5))
        lines = max(1, min(6, math.ceil(len(detail) / chars_per_line)))
        ideal = HEALTH_PLAN_BASE_H + lines * 18 + 14
        return _clamp(ideal, min_h, max_h), _clamp(ideal, min_h, max_h)

    return base_h, base_h


def health_layout_signature(data: dict | None) -> tuple:
    """Stable signature of Health data fields that affect compact height."""
    if not data or not data.get("ok"):
        return (False,)
    today = data.get("today_row")
    if not today:
        return (True, None)
    plan_sens = bool(today.get("plan_sensitive", today.get("any_sensitive", False)))
    ex_group = "" if plan_sens else (today.get("ex_group") or "").strip()
    move_count = 0
    if ex_group:
        for grp in data.get("exercises") or []:
            if not grp.get("sensitive") and ex_group in (grp.get("title") or ""):
                move_count = sum(1 for it in (grp.get("items") or []) if not it.get("sensitive"))
                if move_count:
                    break
    has_safe_detail = (
        not plan_sens
        and not today.get("detail_sensitive", False)
        and bool((today.get("detail") or "").strip())
    )
    detail_len = len((today.get("detail") or "").strip()) if has_safe_detail else 0
    return (True, today.get("iso_date"), plan_sens, ex_group, move_count, detail_len)


def ddl_layout_signature(data: dict | None) -> tuple:
    """Stable signature of DDL data fields that affect compact height."""
    active = [d for d in ((data or {}).get("ddls") or []) if not d.get("done")]
    groups: dict[str, int] = {}
    for item in active:
        cat = item.get("category")
        if cat not in ("billing", "project", "general"):
            cat = "general"
        groups[cat] = groups.get(cat, 0) + 1
    return (len(active), tuple(sorted(groups.items())))


def are_vertically_stacked(cards: list[dict], tolerance: int = COLUMN_TOLERANCE) -> bool:
    """Return True when >=2 compact cards share a vertical column."""
    if len(cards) < 2:
        return False
    anchor_x = cards[0]["x"]
    anchor_w = cards[0]["w"]
    return all(
        abs(c["x"] - anchor_x) <= tolerance and abs(c["w"] - anchor_w) <= tolerance
        for c in cards[1:]
    )


def compute_stack_rects(
    cards: list[dict],
    work_area_logical: tuple[float, float, float, float],
    gap: int = DEFAULT_GAP,
) -> dict[str, tuple[int, int, int, int]]:
    """Allocate non-overlapping compact rects (x, y, w, h) inside work_area_logical.

    Each item in ``cards`` must be ordered top-to-bottom and contain:
      id, x, y, w, h, min_h, max_h, ideal_h, max_comfort_h
    """
    if not cards:
        return {}
    _, wa_top, _, wa_bottom = work_area_logical
    first = cards[0]
    col_x = int(round(first["x"]))
    col_w = int(round(first["w"]))
    top_y = int(round(max(wa_top, first["y"])))
    bottom_margin = _clamp(int(round(max(0, top_y - wa_top))), MIN_BOTTOM_MARGIN, MAX_BOTTOM_MARGIN)
    bottom_limit = int(round(wa_bottom)) - bottom_margin
    budget = max(0, bottom_limit - top_y - gap * (len(cards) - 1))

    by_id = {c["id"]: c for c in cards}
    heights: dict[str, int] = {}

    if "token" in by_id:
        tc = by_id["token"]
        heights["token"] = _clamp(tc["h"], tc["min_h"], tc["max_h"])

    other_ids = [c["id"] for c in cards if c["id"] != "token"]
    other_min = sum(by_id[k]["min_h"] for k in other_ids)
    if "token" in heights and heights["token"] + other_min > budget:
        heights["token"] = max(by_id["token"]["min_h"], budget - other_min)

    rem = max(0, budget - heights.get("token", 0))

    if "health" in by_id and "ddl" in by_id:
        hc, dc = by_id["health"], by_id["ddl"]
        ddl_target = _clamp(dc["ideal_h"], dc["min_h"], dc["max_h"])
        h_ideal = _clamp(hc["ideal_h"], hc["min_h"], hc["max_h"])
        h_comfort = _clamp(hc.get("max_comfort_h", h_ideal), h_ideal, hc["max_h"])
        dock_min = _clamp(HEALTH_FLAT_DOCK_H if col_w >= 310 else HEALTH_NARROW_BASE_H, hc["min_h"], hc["max_h"])

        if ddl_target + hc["min_h"] <= rem:
            ddl_h = ddl_target
            spare = rem - ddl_h
            # Give Health space freed by DDL up to its comfortable content ceiling (shows moves & cues).
            if h_comfort > dock_min:
                health_h = _clamp(spare, hc["min_h"], h_comfort)
            else:
                health_h = _clamp(h_ideal, hc["min_h"], spare)
        else:
            # Many DDLs: keep Health readable (prefer flat-wide dock height when room allows) and scroll DDL.
            health_h = max(hc["min_h"], min(dock_min, max(hc["min_h"], rem - dc["min_h"])))
            ddl_h = _clamp(rem - health_h, dc["min_h"], dc["max_h"])

        heights["health"] = health_h
        heights["ddl"] = ddl_h
    elif "health" in by_id:
        hc = by_id["health"]
        heights["health"] = _clamp(min(hc["max_comfort_h"], rem), hc["min_h"], hc["max_h"])
    elif "ddl" in by_id:
        dc = by_id["ddl"]
        heights["ddl"] = _clamp(min(dc["ideal_h"], rem), dc["min_h"], dc["max_h"])

    # Final safety guard against extreme short screens so bottom edge never exceeds work area.
    total = sum(heights[c["id"]] for c in cards)
    max_total = max(0, int(round(wa_bottom)) - top_y - gap * (len(cards) - 1))
    if total > max_total:
        excess = total - max_total
        for cid in ("ddl", "health", "token"):
            if excess <= 0:
                break
            if cid in heights:
                can_cut = max(0, heights[cid] - by_id[cid]["min_h"])
                cut = min(can_cut, excess)
                heights[cid] -= cut
                excess -= cut

    rects: dict[str, tuple[int, int, int, int]] = {}
    cursor_y = top_y
    for card in cards:
        cid = card["id"]
        h = heights[cid]
        rects[cid] = (col_x, cursor_y, col_w, h)
        cursor_y += h + gap
    return rects
