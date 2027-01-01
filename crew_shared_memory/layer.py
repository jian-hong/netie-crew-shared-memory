"""The context layer the Crew agents talk to.

Two implementations share one interface:

* ``MekoLayer``    - real Meko, through its MCP endpoint (local open-source Meko or Meko Cloud).
* ``StandInLayer`` - LOCAL STAND-IN. A small in-process imitation used only for offline tests.
                     It is NOT Meko and its results say nothing about Meko's behaviour.
"""

from __future__ import annotations

import base64
import os
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from .mcp_client import MekoMCPClient


@dataclass
class Hit:
    """One retrieved piece of context."""

    text: str
    source: str  # "memory", "knowledge_base" or "conversation"
    written_by: str = ""
    memory_id: str = ""
    score: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class ContextLayer(Protocol):
    label: str

    def start_conversation(self, agent_id: str, session_id: str, title: str = "") -> str: ...
    def search(self, query: str, conversation_id: str, agent_id: str, limit: int = 20) -> list[Hit]: ...
    def save_memory(self, text: str, conversation_id: str, agent_id: str, metadata: dict[str, Any]) -> str: ...
    def record_turn(self, conversation_id: str, agent_id: str, user_input: str, output: str,
                    reasoning: str, plan: list[str], metadata: dict[str, Any] | None = None) -> str: ...
    def upload_knowledge(self, path: str, conversation_id: str) -> dict[str, Any]: ...
    def put_artifact(self, filename: str, content: bytes, content_type: str, conversation_id: str, agent_id: str) -> dict[str, Any]: ...
    def promote(self, memory_ids: list[str], conversation_id: str, agent_id: str) -> dict[str, Any]: ...
    def metrics(self, conversation_id: str) -> dict[str, Any]: ...


# --------------------------------------------------------------------------
# Real Meko
# --------------------------------------------------------------------------
class MekoLayer:
    def __init__(self, url: str, token: str, datapack_name: str, label: str = "Meko"):
        self.client = MekoMCPClient(url, token)
        self.client.initialize()
        self.label = label
        self.url = url
        self.datapack_name = datapack_name
        self.confirm_calls = 0
        self.datapack_id = self._ensure_datapack()

    def _ensure_datapack(self) -> str:
        boot = self.client.call_tool("conversation_create", {"agent_id": "crew:setup", "session_id": f"setup-{uuid.uuid4().hex[:8]}"})
        boot_id = boot["id"]
        packs = self.client.call_tool("datapack_list", {"conversation_id": boot_id, "limit": 0}) or []
        if isinstance(packs, dict):
            packs = packs.get("datapacks") or packs.get("results") or []
        for p in packs:
            if p.get("datapack_name") == self.datapack_name or p.get("name") == self.datapack_name:
                return p.get("datapack_id") or p.get("id")
        created = self.client.call_tool("datapack_create", {"name": self.datapack_name, "conversation_id": boot_id})
        return created.get("datapack_id") or created.get("id")

    def start_conversation(self, agent_id: str, session_id: str, title: str = "") -> str:
        args = {"agent_id": agent_id, "session_id": session_id, "datapack_id": self.datapack_id}
        if title:
            args["title"] = title
        return self.client.call_tool("conversation_create", args)["id"]

    def search(self, query: str, conversation_id: str, agent_id: str, limit: int = 20) -> list[Hit]:
        res = self.client.call_tool(
            "context_search",
            {"query": query, "conversation_id": conversation_id, "agent_id": agent_id,
             "datapack_id": self.datapack_id, "limit": limit},
        ) or {}
        results = res.get("results", res)
        hits: list[Hit] = []
        for m in results.get("memory") or []:
            md = m.get("metadata") or {}
            hits.append(Hit(text=m.get("memory", ""), source="memory", written_by=m.get("agent_id") or md.get("meko_agent_id", ""),
                            memory_id=m.get("id", ""), score=m.get("score"), metadata=md))
        for k in results.get("knowledge_base") or []:
            md = k.get("metadata_filters") or {}
            hits.append(Hit(text=k.get("chunk_text", ""), source="knowledge_base", written_by=md.get("agent_id", ""),
                            memory_id=md.get("memory_id", ""), score=k.get("rerank_score"), metadata=md))
        conv = results.get("conversation") or {}
        for c in (conv.get("hits") or []) if isinstance(conv, dict) else []:
            hits.append(Hit(text=c.get("content", ""), source="conversation", score=c.get("distance")))

        # Meko's docs say an empty or thin bucket is not proof that nothing is stored,
        # and suggest confirming with memory_search. In local runs, context_search
        # sometimes left out the saved fix for the item while returning other fixes,
        # so every lookup also asks memory_search and merges the results.
        if os.environ.get("CREW_CONFIRM", "1") != "0":  # confirm with memory_search unless switched off for measurement
            self.confirm_calls += 1
            ms = self.client.call_tool(
                "memory_search",
                {"query": query, "conversation_id": conversation_id, "agent_id": agent_id,
                 "datapack_id": self.datapack_id, "limit": limit},
            ) or {}
            seen = {h.memory_id for h in hits if h.memory_id}
            for m in ms.get("results") or []:
                if m.get("id") in seen:
                    continue
                md = m.get("metadata") or {}
                hits.append(Hit(text=m.get("memory", ""), source="memory", written_by=m.get("agent_id") or md.get("meko_agent_id", ""),
                                memory_id=m.get("id", ""), score=m.get("score"), metadata=md))
        return hits


    def list_saved_fixes(self, conversation_id: str, agent_id: str) -> list[Hit]:
        """Exact listing (memory_get_all), used only when search shows no saved fix."""
        hits: list[Hit] = []
        for promoted in (False, True):
            page = 1
            while True:
                args = {"conversation_id": conversation_id, "agent_id": agent_id, "datapack_id": self.datapack_id,
                        "page": page, "page_size": 100}
                if promoted:
                    args["promoted"] = True
                res = self.client.call_tool("memory_get_all", args) or {}
                rows = (res.get("promoted_memories") if promoted else res.get("memories")) or []
                for m in rows:
                    hits.append(Hit(text=m.get("data") or m.get("memory") or "", source="knowledge_base" if promoted else "memory",
                                    written_by=m.get("agent_id", ""), memory_id=m.get("id", "")))
                if page >= int(res.get("total_pages") or 1):
                    break
                page += 1
        return hits

    def save_memory(self, text: str, conversation_id: str, agent_id: str, metadata: dict[str, Any]) -> str:
        res = self.client.call_tool(
            "memory_add",
            {"text": text, "conversation_id": conversation_id, "agent_id": agent_id,
             "datapack_id": self.datapack_id, "metadata": json.dumps(metadata)},
        ) or {}
        rows = res.get("results") or []
        return rows[0].get("id", "") if rows else ""

    def record_turn(self, conversation_id, agent_id, user_input, output, reasoning, plan, metadata=None) -> str:
        args = {"conversation_id": conversation_id, "input": user_input, "output": output, "agent_id": agent_id,
                "reasoning": reasoning, "plan": plan[:4], "datapack_id": self.datapack_id}
        if metadata:
            args["metadata"] = json.dumps(metadata)
        res = self.client.call_tool("conversation_add_message", args) or {}
        return res.get("message_id", "")

    def upload_knowledge(self, path: str, conversation_id: str) -> dict[str, Any]:
        return self.client.call_tool("knowledgebase_upload_file", {"path": path, "conversation_id": conversation_id,
                                                                   "datapack_id": self.datapack_id}) or {}

    def put_artifact(self, filename, content, content_type, conversation_id, agent_id) -> dict[str, Any]:
        return self.client.call_tool("artifact_put", {"filename": filename, "content_base64": base64.b64encode(content).decode(),
                                                      "content_type": content_type, "conversation_id": conversation_id,
                                                      "datapack_id": self.datapack_id, "agent_id": agent_id}) or {}

    def promote(self, memory_ids, conversation_id, agent_id) -> dict[str, Any]:
        return self.client.call_tool("memory_promote", {"memory_ids": memory_ids, "conversation_id": conversation_id,
                                                        "datapack_id": self.datapack_id, "agent_id": agent_id}) or {}

    def metrics(self, conversation_id: str) -> dict[str, Any]:
        try:
            return self.client.call_tool("datapack_metrics", {"conversation_id": conversation_id, "datapack_id": self.datapack_id}) or {}
        except Exception as e:  # metrics are optional; never fail the run for them
            return {"unavailable": str(e)}


# --------------------------------------------------------------------------
# LOCAL STAND-IN (not Meko)
# --------------------------------------------------------------------------
_WORD = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if len(w) > 2}


class StandInLayer:
    """LOCAL STAND-IN for Meko. Offline tests only. Not Meko.

    Keeps memories, knowledge files and conversations in Python lists and ranks
    them by word overlap. It imitates the shape of the Meko calls, nothing more.
    """

    label = "LOCAL STAND-IN (not Meko)"

    def __init__(self) -> None:
        self.memories: list[dict[str, Any]] = []
        self.knowledge: list[dict[str, Any]] = []
        self.conversations: dict[str, dict[str, Any]] = {}
        self.promoted: list[dict[str, Any]] = []
        self.artifacts: list[dict[str, Any]] = []

    def start_conversation(self, agent_id: str, session_id: str, title: str = "") -> str:
        for cid, c in self.conversations.items():
            if c["session_id"] == session_id and c["agent_id"] == agent_id:
                return cid
        cid = uuid.uuid4().hex
        self.conversations[cid] = {"session_id": session_id, "agent_id": agent_id, "title": title, "messages": []}
        return cid

    @staticmethod
    def _rank(query: str, rows: list[tuple[str, Any]]) -> list[tuple[float, Any]]:
        q = _tokens(query)
        scored = []
        for text, row in rows:
            t = _tokens(text)
            if not q or not t:
                continue
            s = len(q & t) / len(q)
            if s > 0:
                scored.append((s, row))
        scored.sort(key=lambda x: -x[0])
        return scored

    def search(self, query: str, conversation_id: str, agent_id: str, limit: int = 20) -> list[Hit]:
        hits: list[Hit] = []
        for s, m in self._rank(query, [(m["text"], m) for m in self.memories])[:limit]:
            hits.append(Hit(m["text"], "memory", m["agent_id"], m["id"], s, dict(m["metadata"])))
        for s, k in self._rank(query, [(k["text"], k) for k in self.knowledge])[:limit]:
            hits.append(Hit(k["text"], "knowledge_base", k.get("agent_id", ""), k.get("memory_id", ""), s, dict(k.get("metadata", {}))))
        return hits


    def list_saved_fixes(self, conversation_id: str, agent_id: str) -> list[Hit]:
        hits = [Hit(m["text"], "memory", m["agent_id"], m["id"]) for m in self.memories]
        hits += [Hit(m["text"], "knowledge_base", m["agent_id"], m["id"]) for m in self.promoted]
        return hits

    def save_memory(self, text: str, conversation_id: str, agent_id: str, metadata: dict[str, Any]) -> str:
        mid = str(uuid.uuid4())
        self.memories.append({"id": mid, "text": text, "agent_id": agent_id, "conversation_id": conversation_id,
                              "metadata": dict(metadata), "created": time.time()})
        return mid

    def record_turn(self, conversation_id, agent_id, user_input, output, reasoning, plan, metadata=None) -> str:
        mid = uuid.uuid4().hex
        self.conversations[conversation_id]["messages"].append(
            {"message_id": mid, "input": user_input, "output": output, "reasoning": reasoning, "plan": plan, "metadata": metadata or {}})
        return mid

    def upload_knowledge(self, path: str, conversation_id: str) -> dict[str, Any]:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.knowledge.append({"text": text, "metadata": {"source": "file"}})
        return {"state": "completed", "stand_in": True}

    def put_artifact(self, filename, content, content_type, conversation_id, agent_id) -> dict[str, Any]:
        self.artifacts.append({"filename": filename, "size": len(content)})
        return {"filename": filename, "stand_in": True}

    def promote(self, memory_ids, conversation_id, agent_id) -> dict[str, Any]:
        moved = [m for m in self.memories if m["id"] in memory_ids]
        self.memories = [m for m in self.memories if m["id"] not in memory_ids]
        for m in moved:
            self.knowledge.append({"text": m["text"], "agent_id": m["agent_id"], "memory_id": m["id"], "metadata": {"source": "memory"}})
            self.promoted.append(m)
        return {"inserted_ids": [m["id"] for m in moved], "stand_in": True}

    def metrics(self, conversation_id: str) -> dict[str, Any]:
        return {"stand_in": True, "memories": len(self.memories), "promoted": len(self.promoted)}
