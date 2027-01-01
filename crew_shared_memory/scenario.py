"""Run the sample workload with and without shared memory, and write the results."""

from __future__ import annotations

import json
import os
import statistics
import subprocess
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .agents import HELPERS, CrewHelper, Outcome
from .layer import MekoLayer, StandInLayer

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def load_items() -> list[dict[str, Any]]:
    return json.loads((DATA / "work_items.json").read_text(encoding="utf-8"))["items"]


def local_meko_token(meko_bin: str, data_dir: str) -> str:
    out = subprocess.run([meko_bin, "token", "--data-dir", data_dir], capture_output=True, text=True, timeout=30)
    return out.stdout.strip()


def make_layer(backend: str, datapack_name: str) -> Any:
    """backend: 'local-meko' (open-source Meko on this machine), 'meko-cloud', or 'standin'."""
    if backend == "standin":
        return StandInLayer()
    if backend == "local-meko":
        url = os.environ.get("MEKO_MCP_URL", "http://127.0.0.1:17777/mcp")
        token = os.environ.get("MEKO_TOKEN") or local_meko_token(
            os.environ.get("MEKO_BIN", str(ROOT / "vendor/meko-1.20261215.0/bin/meko")),
            os.environ.get("MEKO_DATA_DIR", str(ROOT / "vendor/meko-data")),
        )
        return MekoLayer(url, token, datapack_name, label="Meko (local open-source, real Meko engine)")
    if backend == "meko-cloud":
        key = os.environ.get("MEKO_API_KEY", "")
        if not key:
            raise SystemExit("MEKO_API_KEY is not set. Create a free key at cloud.mekodata.ai (Settings > API Keys).")
        url = os.environ.get("MEKO_MCP_URL", "https://mcp.mekodata.ai/mcp")
        return MekoLayer(url, key, datapack_name, label="Meko Cloud")
    raise SystemExit(f"Unknown backend {backend!r}")


def run_pass(layer: Any, items: list[dict[str, Any]], shared: bool, run_tag: str) -> list[Outcome]:
    helpers = {}
    for channel, (agent_id, name) in HELPERS.items():
        cid = layer.start_conversation(agent_id, f"{run_tag}-{channel}", title=f"{name} ({'shared' if shared else 'baseline'})")
        helpers[channel] = CrewHelper(channel, layer, cid, shared=shared)
    return [helpers[item["channel"]].handle(item) for item in items]


def summarise(outcomes: list[Outcome], first_ids: set[str]) -> dict[str, Any]:
    def block(rows: list[Outcome]) -> dict[str, Any]:
        if not rows:
            return {"items": 0}
        return {
            "items": len(rows),
            "avg_steps": round(statistics.mean(len(o.steps) for o in rows), 2),
            "avg_seconds": round(statistics.mean(o.seconds for o in rows), 3),
            "avg_est_context_tokens": round(statistics.mean(o.est_context_tokens for o in rows), 1),
            "correct": sum(o.correct for o in rows),
        }

    repeats = [o for o in outcomes if o.item_id not in first_ids]
    firsts = [o for o in outcomes if o.item_id in first_ids]
    return {
        "all": block(outcomes),
        "first_time": block(firsts),
        "repeat": block(repeats),
        "reused": sum(o.mode == "reused" for o in outcomes),
        "reused_from_another_helper": sum(o.mode == "reused" and o.reused_from and o.reused_from != o.helper for o in outcomes),
        "solved_not_saved": sum(o.mode == "solved_not_saved" for o in outcomes),
        "reused_via_list_fallback": sum("found_by_list_fallback" in o.notes for o in outcomes),
    }


def first_occurrences(items: list[dict[str, Any]]) -> set[str]:
    seen, first = set(), set()
    for it in items:
        if it["topic"] not in seen:
            seen.add(it["topic"])
            first.add(it["id"])
    return first


def run(backend: str, out_dir: Path, promote: bool = True) -> dict[str, Any]:
    items = load_items()
    tag = uuid.uuid4().hex[:6]
    started = time.strftime("%Y-%m-%d %H:%M:%S %Z")

    # Shared-memory run: one fresh datapack so earlier runs do not leak in.
    shared_layer = make_layer(backend, f"netie-crew-shared-{tag}")
    setup_cid = shared_layer.start_conversation("crew:setup", f"{tag}-setup", "Setup")
    kb = shared_layer.upload_knowledge(str(DATA / "company_policy.md"), setup_cid)
    shared_out = run_pass(shared_layer, items, shared=True, run_tag=f"{tag}-shared")

    # Baseline: same items, same helpers, shared memory switched off.
    base_layer = make_layer(backend, f"netie-crew-baseline-{tag}")
    base_out = run_pass(base_layer, items, shared=False, run_tag=f"{tag}-base")

    first_ids = first_occurrences(items)
    result: dict[str, Any] = {
        "backend": backend,
        "context_layer": shared_layer.label,
        "started_local_time": started,
        "items": len(items),
        "topics": len({i["topic"] for i in items}),
        "knowledge_upload": {k: kb.get(k) for k in ("state", "filename", "already_uploaded", "stand_in") if k in kb},
        "shared": summarise(shared_out, first_ids),
        "baseline": summarise(base_out, first_ids),
        "shared_rows": [asdict(o) | {"steps_count": len(o.steps), "est_context_tokens": o.est_context_tokens} for o in shared_out],
        "baseline_rows": [asdict(o) | {"steps_count": len(o.steps), "est_context_tokens": o.est_context_tokens} for o in base_out],
    }

    # Learning step: promote the approved fixes into the datapack's shared knowledge.
    if promote:
        ids = [o.memory_id for o in shared_out if o.memory_id]
        pcid = shared_layer.start_conversation("crew:owner", f"{tag}-promote", "Promote approved fixes")
        result["promotion"] = shared_layer.promote(ids, pcid, "crew:owner") if ids else {}
        # After promotion the fixes live in shared knowledge; check another helper still finds one.
        ocid = shared_layer.start_conversation("crew:operations", f"{tag}-after-promote", "After promotion")
        check = CrewHelper("task", shared_layer, ocid, shared=True).handle(dict(items[12], id="P01"))
        result["after_promotion_check"] = {"item": "Tan Brothers Hardware delivery task", "mode": check.mode,
                                           "reused_from": check.reused_from, "reused_source": check.reused_source}

    report_md = render_report(result)
    art_cid = shared_layer.start_conversation("crew:setup", f"{tag}-artifact", "Results report")
    art = shared_layer.put_artifact(f"contextcon-results-{backend}.md", report_md.encode("utf-8"), "text/markdown", art_cid, "crew:setup")
    result["report_artifact"] = {k: art.get(k) for k in ("artifact_id", "content_hash", "filename", "stand_in") if k in art}
    result["datapack_metrics"] = shared_layer.metrics(setup_cid)

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"results_{backend}.json").write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
    (out_dir / f"results_{backend}.md").write_text(report_md, encoding="utf-8")
    return result


def render_report(r: dict[str, Any]) -> str:
    s, b = r["shared"], r["baseline"]
    fence = chr(96) * 3
    shared_name = "Shared memory (Meko)" if "Meko" in r["context_layer"] else "Shared memory (stand-in)"
    lines = [
        f"# Results: Netie Crew shared memory ({r['context_layer']})",
        "",
        f"Run started {r['started_local_time']} (box local time, SGT). {r['items']} sample work items across {r['topics']} topics, "
        "handled by three helpers: Inbox (mail), Operations (tasks) and Meetings (meeting notes).",
        "",
        "Sample data only. Selat Parts Trading and all customers are made up. The helpers use plain rules, not a language model, "
        "so 'steps' counts the actions each helper takes and 'context tokens' is an estimate (characters of retrieved context / 4), "
        "not a billed LLM token count.",
        "",
        "| Run | Items | Avg steps, first time | Avg steps, repeat | Repeats reused from memory | Reused from a different helper | Correct answers | Avg seconds per item |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, x in ((shared_name, s), ("Baseline, no shared memory", b)):
        lines.append(
            f"| {name} | {x['all']['items']} | {x['first_time']['avg_steps']} | {x['repeat']['avg_steps']} | "
            f"{x['reused']} of {x['repeat']['items']} | {x['reused_from_another_helper']} | {x['all']['correct']} of {x['all']['items']} | {x['all']['avg_seconds']} |"
        )
    lines += ["", "## Item by item, shared-memory run", "",
              "| Item | Channel | Helper | Topic | Result | Reused from | Steps |", "|---|---|---|---|---|---|---|"]
    for o in r["shared_rows"]:
        rf = f"{o['reused_from']} ({o['reused_source'].replace('_', ' ')})" if o["mode"] == "reused" else ""
        lines.append(f"| {o['item_id']} | {o['channel']} | {o['helper']} | {o['topic']} | {o['mode']} | {rf} | {o['steps_count']} |")
    lines += ["", f"Repeats reused through the memory-list fallback instead of search: "
              f"{s.get('reused_via_list_fallback', 0)} of {s['reused']} (see README, Known issue)."]
    if r.get("promotion"):
        p = r["promotion"]
        lines += ["", "## Promotion to shared knowledge", "",
                  f"Approved fixes promoted: {len(p.get('inserted_ids', []))}.",
                  f"Check after promotion: {json.dumps(r.get('after_promotion_check', {}))}"]
    if r.get("report_artifact"):
        lines += ["", f"This report was also stored in the datapack as an artifact: {json.dumps(r['report_artifact'])}"]
    if r.get("datapack_metrics"):
        lines += ["", "Datapack metrics reported by the context layer:", "", fence + "json", json.dumps(r["datapack_metrics"], indent=2), fence]
    return "\n".join(lines) + "\n"
