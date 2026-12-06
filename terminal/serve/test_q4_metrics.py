"""serve/test_q4_metrics.py - Qwen4's experts in VRAM reach /metrics under the names the monitors read (the story-engine fork).

    python -m pytest terminal/serve/test_q4_metrics.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from serve import q4_metrics  # noqa: E402
from strata_cli import overview  # noqa: E402


class ExpertView(unittest.TestCase):
    def test_the_info_counts_become_the_monitor_fields(self):
        self.assertEqual(q4_metrics.expert_view({"vram_experts": "9454", "host_experts": "786"}),
                         {"expert_slots": 9454, "experts": 10240})

    def test_all_in_vram(self):
        self.assertEqual(q4_metrics.expert_view({"vram_experts": 10240, "host_experts": 0}),
                         {"expert_slots": 10240, "experts": 10240})

    def test_nothing_without_the_counts_or_with_the_engines_own(self):
        for info in ({}, None, {"host_experts": "5"}, {"vram_experts": "x"}, {"vram_experts": "-1"}, {"vram_experts": True},
                     {"vram_experts": "9454", "expert_slots": 1644}):
            self.assertEqual(q4_metrics.expert_view(info), {}, info)

    def test_the_overview_draws_it(self):
        engine = {"model": "Qwen4-35B-A3B-Balanced.strata", "max_context": 49152, "vram_experts": "9454", "host_experts": "786"}
        engine.update(q4_metrics.expert_view(engine))
        model = overview.build({"live": {"state": "idle"}, "engine": engine})
        self.assertEqual(model["experts"]["slots"], 9454.0)
        self.assertEqual(model["experts"]["total"], 10240.0)


if __name__ == "__main__":
    unittest.main()
