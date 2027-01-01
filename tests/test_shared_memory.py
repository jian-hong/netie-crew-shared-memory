"""Tests for the Netie Crew shared-memory prototype.

Offline tests use the LOCAL STAND-IN (not Meko). The live tests run only when a
real local Meko answers at MEKO_MCP_URL (default http://127.0.0.1:17777/mcp);
otherwise they are skipped.

  python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from crew_shared_memory.agents import CrewHelper, HELPERS, fix_text  # noqa: E402
from crew_shared_memory.layer import StandInLayer  # noqa: E402
from crew_shared_memory.scenario import first_occurrences, load_items, make_layer, run  # noqa: E402


def helpers_for(layer, shared=True, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    hs = {}
    for ch in HELPERS:
        h = CrewHelper(ch, layer, "", shared=shared)
        h.conversation_id = layer.start_conversation(h.agent_id, f"{tag}-{ch}")
        hs[ch] = h
    return hs


class SampleDataTests(unittest.TestCase):
    def test_at_least_30_items_with_repeats_across_channels(self):
        items = load_items()
        self.assertGreaterEqual(len(items), 30)
        self.assertEqual({i["channel"] for i in items}, {"mail", "task", "meeting"})
        first = first_occurrences(items)
        self.assertGreaterEqual(len(items) - len(first), 15, "need a good number of repeats")

    def test_sample_data_is_labelled_made_up(self):
        raw = json.loads((ROOT / "data/work_items.json").read_text())
        self.assertIn("made up", raw["note"])


class StandInTests(unittest.TestCase):
    """LOCAL STAND-IN (not Meko)."""

    def setUp(self):
        self.items = {i["id"]: i for i in load_items()}
        self.layer = StandInLayer()
        self.h = helpers_for(self.layer)

    def test_fix_learned_by_inbox_is_reused_by_operations_and_meetings(self):
        a = self.h["mail"].handle(self.items["W01"])
        b = self.h["task"].handle(self.items["W13"])
        c = self.h["meeting"].handle(self.items["W23"])
        self.assertEqual(a.mode, "solved")
        self.assertEqual((b.mode, b.reused_from), ("reused", "crew:inbox"))
        self.assertEqual((c.mode, c.reused_from), ("reused", "crew:inbox"))
        self.assertEqual(b.answer, a.answer)

    def test_rejected_fix_is_not_saved_or_reused(self):
        r = self.h["task"].handle(self.items["W22"])
        self.assertEqual(r.mode, "solved_not_saved")
        self.assertFalse(any("warehouse-bay" in m["text"] for m in self.layer.memories))

    def test_baseline_without_shared_memory_never_reuses(self):
        base = helpers_for(self.layer, shared=False)
        base["mail"].handle(self.items["W01"])
        b = base["task"].handle(self.items["W13"])
        self.assertEqual(b.mode, "solved")
        self.assertGreater(len(b.steps), 3)

    def test_raw_conversation_is_not_treated_as_an_approved_fix(self):
        from crew_shared_memory.layer import Hit
        from crew_shared_memory.agents import parse_fix
        self.assertIsNone(parse_fix(Hit("FIX[delivery-window] something", "conversation")))
        self.assertEqual(parse_fix(Hit(fix_text("delivery-window", "x"), "memory")), ("delivery-window", "x"))

    def test_every_turn_is_recorded_with_reasoning_and_plan(self):
        self.h["mail"].handle(self.items["W01"])
        msgs = self.layer.conversations[self.h["mail"].conversation_id]["messages"]
        self.assertEqual(len(msgs), 1)
        self.assertTrue(msgs[0]["reasoning"])
        self.assertTrue(msgs[0]["plan"])

    def test_full_run_shared_beats_baseline_on_repeats(self):
        with tempfile.TemporaryDirectory() as d:
            r = run("standin", Path(d))
        self.assertEqual(r["shared"]["reused"], r["shared"]["repeat"]["items"])
        self.assertEqual(r["baseline"]["reused"], 0)
        self.assertLess(r["shared"]["repeat"]["avg_steps"], r["baseline"]["repeat"]["avg_steps"])
        self.assertEqual(r["shared"]["all"]["correct"], r["items"])


def _local_meko_up() -> bool:
    url = urlparse(os.environ.get("MEKO_MCP_URL", "http://127.0.0.1:17777/mcp"))
    try:
        with socket.create_connection((url.hostname, url.port or 80), timeout=2):
            return True
    except OSError:
        return False


@unittest.skipUnless(_local_meko_up(), "local Meko is not running")
class LocalMekoTests(unittest.TestCase):
    """Real Meko, open-source build running on this machine."""

    def test_memory_written_by_one_helper_is_read_by_another(self):
        layer = make_layer("local-meko", f"test-crew-{uuid.uuid4().hex[:6]}")
        items = {i["id"]: i for i in load_items()}
        h = helpers_for(layer)
        a = h["mail"].handle(items["W01"])
        b = h["task"].handle(items["W13"])
        self.assertEqual(a.mode, "solved")
        self.assertTrue(a.memory_id)
        self.assertEqual(b.mode, "reused")
        self.assertEqual(b.reused_from, "crew:inbox")
        self.assertTrue(b.trace_message_id, "turn should be recorded in a Meko conversation")

    def test_promoted_fix_is_still_found_from_shared_knowledge(self):
        layer = make_layer("local-meko", f"test-crew-{uuid.uuid4().hex[:6]}")
        items = {i["id"]: i for i in load_items()}
        h = helpers_for(layer)
        a = h["mail"].handle(items["W04"])
        cid = layer.start_conversation("crew:owner", uuid.uuid4().hex[:8])
        promoted = layer.promote([a.memory_id], cid, "crew:owner")
        self.assertIn(a.memory_id, promoted.get("inserted_ids", []))
        b = h["meeting"].handle(items["W27"])
        self.assertEqual(b.mode, "reused")

    def test_full_run_reuses_every_repeat(self):
        with tempfile.TemporaryDirectory() as d:
            r = run("local-meko", Path(d))
        self.assertEqual(r["shared"]["reused"], r["shared"]["repeat"]["items"])
        self.assertEqual(r["baseline"]["reused"], 0)
        self.assertEqual(r["after_promotion_check"]["mode"], "reused")


if __name__ == "__main__":
    unittest.main()
