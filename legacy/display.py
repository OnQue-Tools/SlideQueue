"""
display.py — which screens SlideQueue uses (SlideQueue 1.7): the output screen, the presenter screen and
Presenter View, as the window's Display Setup shows them and the web remote sets them. Pure: the window
(ui.py) holds the choice, main.py remembers it in config.json, the remote server checks requests here.
"""
from __future__ import annotations


def monitors_view(monitors) -> list:
    """The screens as the remote shows them (monitors.MonitorInfo → plain dicts)."""
    return [{"label": m.label, "primary": bool(m.is_primary), "width": m.width, "height": m.height,
             "x": m.x, "y": m.y} for m in monitors]


def choose(labels: list, primary_label: str, saved: dict) -> dict:
    """A remembered choice while that screen is still there; else the first screen for the output and
    the main screen for the presenter. Presenter View is on unless it was switched off."""
    saved = saved or {}
    first = labels[0] if labels else "Monitor 1"
    out = saved.get("output") if saved.get("output") in labels else first
    pres = saved.get("presenter") if saved.get("presenter") in labels else (primary_label or first)
    view = saved.get("presenter_view")
    return {"output": out, "presenter": pres, "presenter_view": True if view is None else bool(view)}


def parse_set(body: dict, labels: list) -> dict:
    """A /display/set request: {output?, presenter?, presenter_view?}. Raises ValueError with the reason."""
    out = {}
    for key in ("output", "presenter"):
        if key in body:
            if body[key] not in labels:
                raise ValueError(f"No such screen: {body[key]}")
            out[key] = body[key]
    if "presenter_view" in body:
        if not isinstance(body["presenter_view"], bool):
            raise ValueError("presenter_view must be true or false")
        out["presenter_view"] = body["presenter_view"]
    if not out:
        raise ValueError("Nothing to change: give output, presenter or presenter_view")
    return out
