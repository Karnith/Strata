"""serve/q4_metrics.py - Qwen4's expert placement in /metrics under the names the monitors read.

The story-engine fork (docs/STORY_ENGINE_PLAN.md).  The Strata engine reports its expert cache as `expert_slots` (experts in
VRAM), `experts` and `expert_cache_mib`; the Terminal's Overview, the web page and the app draw "Experts in VRAM" from them.
Qwen4's strata-q4-lite says where its routed experts live in its INFO line instead, under other names:

    vram_experts=9454 host_experts=786      (experts in VRAM, experts read from pinned host memory)

so the monitors showed "--" for it.  This gives /metrics' engine block `expert_slots` (the experts in VRAM) and `experts`
(all of them) for such an engine.  Display only: nothing is served differently, and an engine that reports `expert_slots`
itself keeps its own figures.
"""
from __future__ import annotations


def _int(v):
    if isinstance(v, bool):
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def expert_view(info) -> dict:
    """The fields to add to /metrics' engine block for a q4 engine's INFO (empty when it has none, or has its own)."""
    if not isinstance(info, dict) or info.get("expert_slots") is not None:
        return {}
    vram, host = _int(info.get("vram_experts")), _int(info.get("host_experts"))
    if vram is None:
        return {}
    return {"expert_slots": vram, "experts": vram + (host or 0)}
