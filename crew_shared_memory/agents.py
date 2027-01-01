"""Three Crew-style helpers that share one memory.

The helpers follow the ready-made helper kinds in Netie Crew (Inbox, Operations,
and a meetings helper). Each one handles work that arrives through its own
channel, but all three read and write the same Meko datapack.

The decision logic here is plain Python rules, not a language model. That keeps
the demo repeatable and free to run. What is being shown is the memory flow:
search before solving, save only what a person approved, and reuse it across
helpers.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .layer import Hit

FIX_RE = re.compile(r"FIX\[([a-z0-9-]+)\]\s*(.*)", re.S)

# agent_id written into Meko, so every memory says which helper wrote it
HELPERS = {
    "mail": ("crew:inbox", "Inbox helper"),
    "task": ("crew:operations", "Operations helper"),
    "meeting": ("crew:meetings", "Meetings helper"),
}


def _find_fix(hits: list[Hit], topic: str):
    for h in hits:
        parsed = parse_fix(h)
        if parsed and parsed[0] == topic:
            return (h, parsed[1])
    return None


def fix_text(topic: str, resolution: str) -> str:
    return f"FIX[{topic}] {resolution}"


def parse_fix(hit: Hit) -> tuple[str, str] | None:
    """Return (topic, resolution) if the hit is a saved fix."""
    if hit.source == "conversation":
        return None  # raw chat is not an approved fix
    m = FIX_RE.search(hit.text or "")
    if not m:
        return None
    return m.group(1), m.group(2).strip()


@dataclass
class Outcome:
    item_id: str
    channel: str
    helper: str
    topic: str
    mode: str  # "reused" | "solved" | "solved_not_saved"
    answer: str
    steps: list[str]
    reused_from: str = ""
    reused_source: str = ""
    memory_id: str = ""
    context_chars: int = 0
    seconds: float = 0.0
    correct: bool = False
    conversation_id: str = ""
    trace_message_id: str = ""
    hits_seen: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def est_context_tokens(self) -> int:
        return round(self.context_chars / 4)


Reviewer = Callable[[dict[str, Any], str], bool]


def scripted_reviewer(item: dict[str, Any], proposed: str) -> bool:
    """Stands in for the person who approves a fix. Uses the sample data's decision."""
    return item.get("human_decision", "approve") == "approve"


class CrewHelper:
    def __init__(self, channel: str, layer: Any, conversation_id: str, shared: bool = True):
        self.channel = channel
        self.agent_id, self.name = HELPERS[channel]
        self.layer = layer
        self.conversation_id = conversation_id
        self.shared = shared  # False = baseline: the helper cannot see shared memory

    def handle(self, item: dict[str, Any], reviewer: Reviewer = scripted_reviewer) -> Outcome:
        t0 = time.perf_counter()
        steps = [f"{self.name} reads the {self.channel} item"]
        topic = item["topic"]
        query = f"{item['customer']}: {item['text']}"
        context_chars = 0
        hits: list[Hit] = []

        # 1. Search before solving
        if self.shared:
            hits = self.layer.search(query, self.conversation_id, self.agent_id)
            context_chars += sum(len(h.text) for h in hits)
            steps.append("search shared memory and knowledge in Meko (context_search)")
        else:
            steps.append("no shared memory in this run (baseline)")

        found = _find_fix(hits, topic)
        # Local Meko search sometimes returns nothing for a fix that is stored (see README,
        # "Known issue"). Before treating this as a new issue, check the datapack's exact
        # list of saved and promoted memories for this topic.
        if self.shared and not found and hasattr(self.layer, "list_saved_fixes"):
            listed = self.layer.list_saved_fixes(self.conversation_id, self.agent_id)
            found = _find_fix(listed, topic)
            if found:
                steps.append("search showed no saved fix; found it in the datapack's memory list (memory_get_all)")

        if found:
            hit, resolution = found
            steps.append(f"reuse the approved fix saved earlier by {hit.written_by or 'another helper'}")
            answer = resolution
            mode = "reused"
            reasoning = (f"Found an approved fix for {topic} in shared {hit.source.replace('_', ' ')}, "
                         f"written by {hit.written_by or 'another helper'}. Reused it instead of working it out again.")
            out = Outcome(item["id"], self.channel, self.agent_id, topic, mode, answer, steps,
                          reused_from=hit.written_by, reused_source=hit.source, context_chars=context_chars,
                          conversation_id=self.conversation_id, hits_seen=len(hits))
        else:
            # 2. Solve it the long way: check the policy, look at the record, draft the fix
            steps += ["check the company policy", "look up the customer record", "draft the fix"]
            proposed = item["resolution"]
            steps.append("ask a person to approve the fix")
            approved = reviewer(item, proposed)
            memory_id = ""
            if approved and self.shared:
                memory_id = self.layer.save_memory(
                    fix_text(topic, proposed), self.conversation_id, self.agent_id,
                    {"kind": "approved_fix", "topic": topic, "customer": item["customer"],
                     "status": "approved", "learned_from": self.channel, "item_id": item["id"]},
                )
                steps.append("save the approved fix to shared memory (memory_add)")
                mode = "solved"
                reasoning = f"No approved fix for {topic} was found. Worked it out, a person approved it, and it was saved for every helper."
            elif approved:
                mode = "solved"
                reasoning = f"No shared memory in this run. Worked out the fix for {topic} from scratch."
            else:
                mode = "solved_not_saved"
                reasoning = f"Worked out a fix for {topic}, but the person did not approve it, so nothing was saved to shared memory."
                steps.append("person rejected the fix; nothing saved")
            answer = proposed
            out = Outcome(item["id"], self.channel, self.agent_id, topic, mode, answer, steps,
                          memory_id=memory_id, context_chars=context_chars,
                          conversation_id=self.conversation_id, hits_seen=len(hits))

        out.correct = out.answer.strip() == item["resolution"].strip()
        if out.mode == "reused" and any("memory_get_all" in st for st in steps):
            out.notes.append("found_by_list_fallback")

        # 3. Record the turn with its reasoning and plan, so the decision can be traced
        out.trace_message_id = self.layer.record_turn(
            self.conversation_id, self.agent_id, f"[{item['id']}] {query}", out.answer, reasoning, steps,
            {"item_id": item["id"], "topic": topic, "mode": out.mode},
        )
        out.seconds = time.perf_counter() - t0
        return out
