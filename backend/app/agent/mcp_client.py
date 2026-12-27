"""Genie's MCP client. It calls our OWN /mcp over HTTP with the user's token,
sending the same JSON-RPC messages that Cursor or MCP Inspector send.
So Genie gets no shortcut: every action passes the same token check and rules."""
import httpx

PROTOCOL_VERSION = "2025-06-18"
_tool_cache: list[dict] | None = None   # the tool list never changes while the server runs


class McpError(Exception):
    pass


class McpToolClient:
    def __init__(self, base_url: str, token: str, http=None,
                 extra_headers: dict | None = None, timeout: float = 30.0):
        self.url = f"{base_url.rstrip('/')}/mcp"
        self._own_http = http is None
        self.http = http or httpx.Client(timeout=timeout)
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "MCP-Protocol-Version": PROTOCOL_VERSION,
            **(extra_headers or {}),
        }
        self._next_id = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self._own_http:
            self.http.close()

    def _rpc(self, method: str, params: dict) -> dict:
        self._next_id += 1
        r = self.http.post(self.url, headers=self.headers, json={
            "jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params})
        if r.status_code != 200:
            raise McpError(f"/mcp answered HTTP {r.status_code}")
        body = r.json()
        if "error" in body:
            raise McpError(body["error"].get("message", "MCP error"))
        return body["result"]

    def list_tools(self) -> list[dict]:
        global _tool_cache
        if _tool_cache is None:
            _tool_cache = self._rpc("tools/list", {})["tools"]
        return _tool_cache

    def openai_tools(self) -> list[dict]:
        """The MCP tool list, converted to the 'tools' format LLM APIs expect.
        The tool descriptions are written once, in mcp_server.py."""
        return [{"type": "function", "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": simplify_schema(t["inputSchema"])}}
                for t in self.list_tools()]

    def call_tool(self, name: str, arguments: dict) -> dict:
        try:
            result = self._rpc("tools/call", {"name": name, "arguments": arguments})
        except (McpError, httpx.HTTPError) as e:
            return {"ok": False, "code": "TOOL_UNAVAILABLE", "message": str(e)}
        if result.get("isError"):  # e.g. an argument failed the schema (quantity 9999)
            text = (result.get("content") or [{}])[0].get("text", "Tool error")
            return {"ok": False, "code": "INVALID_ARGUMENTS", "message": text[:300]}
        return result.get("structuredContent") or {"ok": False, "code": "EMPTY_RESULT"}


def simplify_schema(schema):
    """Make a JSON schema that every provider accepts: 'X or null' becomes
    just 'X', and titles are dropped. Descriptions, limits and enums stay."""
    if isinstance(schema, list):
        return [simplify_schema(s) for s in schema]
    if not isinstance(schema, dict):
        return schema
    options = schema.get("anyOf")
    if options and len(options) == 2 and {"type": "null"} in options:
        real = next(o for o in options if o != {"type": "null"})
        merged = {**{k: v for k, v in schema.items() if k != "anyOf"}, **real}
        return simplify_schema(merged)
    return {k: simplify_schema(v) for k, v in schema.items()
            if k != "title" and not (k == "default" and v is None)}