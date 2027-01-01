"""Minimal MCP client over Streamable HTTP, standard library only.

Meko is reached through its MCP endpoint, which is the documented way to connect
programmatically (https://docs.mekodata.ai/use-meko/connect/programmatic/):

* Meko Cloud:  https://mcp.mekodata.ai/mcp   with "Authorization: Bearer mko_tkn_..."
* Local Meko:  http://127.0.0.1:7777/mcp     with the token printed by `meko token`

Only the calls this prototype needs are implemented: initialize, tools/list, tools/call.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any


class MekoError(RuntimeError):
    """A Meko call failed or returned an error payload."""


class MekoMCPClient:
    def __init__(self, url: str, token: str, timeout: float = 60.0, client_name: str = "netie-crew-contextcon"):
        if not url:
            raise ValueError("Meko MCP url is required")
        if not token:
            raise ValueError("Meko token / API key is required")
        self.url = url
        self._token = token
        self.timeout = timeout
        self.client_name = client_name
        self.session_id: str | None = None
        self.protocol_version = "2025-03-26"
        self._next_id = 0
        self.server_info: dict[str, Any] = {}

    # ---- transport -----------------------------------------------------
    def _post(self, body: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, str]]:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "netie-crew-contextcon/0.1",
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        req = urllib.request.Request(self.url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            raise MekoError(f"HTTP {e.code} from Meko MCP: {detail}") from None
        except urllib.error.URLError as e:
            raise MekoError(f"Cannot reach Meko MCP at {self.url}: {e.reason}") from None
        if hdrs.get("mcp-session-id"):
            self.session_id = hdrs["mcp-session-id"]
        if "id" not in body:
            return None, hdrs
        ctype = hdrs.get("content-type", "")
        if "text/event-stream" in ctype:
            for line in raw.splitlines():
                if line.startswith("data:"):
                    msg = json.loads(line[5:].strip())
                    if msg.get("id") == body["id"]:
                        return msg, hdrs
            raise MekoError("No JSON-RPC response in the event stream")
        return (json.loads(raw) if raw.strip() else None), hdrs

    def _request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        self._next_id += 1
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": self._next_id, "method": method}
        if params is not None:
            body["params"] = params
        msg, _ = self._post(body)
        if msg is None:
            raise MekoError(f"Empty response to {method}")
        if "error" in msg:
            raise MekoError(f"{method} failed: {msg['error']}")
        return msg.get("result")

    # ---- MCP ------------------------------------------------------------
    def initialize(self) -> dict[str, Any]:
        result = self._request(
            "initialize",
            {
                "protocolVersion": self.protocol_version,
                "capabilities": {},
                "clientInfo": {"name": self.client_name, "version": "0.1"},
            },
        )
        self.server_info = result or {}
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self.server_info

    def list_tools(self) -> list[dict[str, Any]]:
        return (self._request("tools/list", {}) or {}).get("tools", [])

    def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        """Call a Meko tool and return its decoded payload.

        Meko returns the payload as JSON text inside content[0].text (and the same
        string inside structuredContent.result). Tool-level errors come back as a
        payload with an "error" key.
        """
        result = self._request("tools/call", {"name": name, "arguments": arguments}) or {}
        if result.get("isError"):
            raise MekoError(f"{name}: {json.dumps(result)[:400]}")
        payload: Any = None
        sc = result.get("structuredContent")
        if isinstance(sc, dict) and "result" in sc:
            payload = sc["result"]
        elif result.get("content"):
            payload = result["content"][0].get("text")
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:
                pass
        if isinstance(payload, dict) and payload.get("error"):
            raise MekoError(f"{name}: {payload.get('error')}: {payload.get('detail', '')}")
        return payload
