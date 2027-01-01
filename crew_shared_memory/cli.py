#!/usr/bin/env python3
"""Netie Crew shared memory demo.

  python3 -m crew_shared_memory run --backend standin
  python3 -m crew_shared_memory run --backend local-meko
  MEKO_API_KEY=... python3 -m crew_shared_memory run --backend meko-cloud
  python3 -m crew_shared_memory story --backend local-meko
"""

from __future__ import annotations

import argparse
import uuid
from pathlib import Path

from .agents import CrewHelper
from .scenario import ROOT, load_items, make_layer, run


def story(backend: str) -> None:
    """Short walkthrough: one fix learned by the Inbox helper, reused by Operations and Meetings."""
    items = {i["id"]: i for i in load_items()}
    layer = make_layer(backend, f"netie-crew-story-{uuid.uuid4().hex[:6]}")
    print(f"Context layer: {layer.label}\n")
    tag = uuid.uuid4().hex[:6]
    helpers = {}
    for ch in ("mail", "task", "meeting"):
        h = CrewHelper(ch, layer, "", shared=True)
        h.conversation_id = layer.start_conversation(h.agent_id, f"{tag}-{ch}")
        helpers[ch] = h
    for wid in ("W01", "W13", "W23", "W35"):
        it = items[wid]
        o = helpers[it["channel"]].handle(it)
        print(f"{wid} [{it['channel']}] {o.helper}: {it['text']}")
        for n, s in enumerate(o.steps, 1):
            print(f"   {n}. {s}")
        print(f"   -> {o.mode}: {o.answer}")
        if o.mode == "reused":
            print(f"   -> reused a fix written by {o.reused_from}, found in {o.reused_source.replace('_', ' ')}")
        print()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["run", "story"])
    ap.add_argument("--backend", default="standin", choices=["standin", "local-meko", "meko-cloud"])
    ap.add_argument("--out", default=str(ROOT / "results"))
    ap.add_argument("--no-promote", action="store_true")
    a = ap.parse_args()
    if a.command == "story":
        story(a.backend)
        return
    r = run(a.backend, Path(a.out), promote=not a.no_promote)
    print(f"Context layer: {r['context_layer']}")
    for name in ("shared", "baseline"):
        x = r[name]
        print(f"{name:9s} first-time avg steps {x['first_time']['avg_steps']}, repeat avg steps {x['repeat']['avg_steps']}, "
              f"reused {x['reused']}/{x['repeat']['items']}, correct {x['all']['correct']}/{x['all']['items']}")
    if r.get("after_promotion_check"):
        print("after promotion:", r["after_promotion_check"])
    print(f"written: {Path(a.out) / ('results_' + a.backend + '.md')}")


if __name__ == "__main__":
    main()
