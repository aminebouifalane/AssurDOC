"""Client MCP intégré à l'agent.

MCP_TRANSPORT=stdio (défaut) : lance le serveur MCP comme sous-processus et dialogue en JSON-RPC.
MCP_TRANSPORT=inprocess : appelle directement les fonctions (tests unitaires rapides).
Chaque appel transmet un jeton d'appelant signé : le serveur refait ses propres contrôles.
"""
import asyncio
import json
import os
import sys
import threading
from functools import lru_cache

from .auth import User, caller_token
from .settings import ROOT

ALLOWED_TOOLS = {"get_claims_history", "get_open_claims", "create_claim"}  # liste blanche


class StdioMCPClient:
    """La session MCP vit dans UNE tâche asyncio dédiée (exigence d'anyio) : ouverte au démarrage,
    fermée proprement quand on lui signale l'arrêt."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.session = None
        self._ready = threading.Event()
        self._stop = None
        self._task = asyncio.run_coroutine_threadsafe(self._runner(), self.loop)
        if not self._ready.wait(timeout=15):
            raise RuntimeError("Le serveur MCP n'a pas démarré.")
        import atexit
        atexit.register(self.close)

    async def _runner(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        self._stop = asyncio.Event()
        params = StdioServerParameters(command=sys.executable, args=["-m", "assurdoc.mcp_server.server"],
                                       env={**os.environ, "PYTHONPATH": str(ROOT)}, cwd=str(ROOT))
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                self.session = session
                self._ready.set()
                await self._stop.wait()
        self.session = None

    async def _call(self, name, args):
        res = await self.session.call_tool(name, args)
        if res.structuredContent:
            data = res.structuredContent
            return data.get("result", data) if isinstance(data, dict) else data
        return json.loads(res.content[0].text)

    def call(self, name: str, args: dict) -> dict:
        return asyncio.run_coroutine_threadsafe(self._call(name, args), self.loop).result(timeout=30)

    def close(self):
        if self._stop is None or self.session is None:
            return
        self.loop.call_soon_threadsafe(self._stop.set)
        try:
            self._task.result(timeout=10)
        except Exception:
            pass
        self.loop.call_soon_threadsafe(self.loop.stop)

    def list_tools(self) -> list[str]:
        async def _lt():
            return [t.name for t in (await self.session.list_tools()).tools]
        return asyncio.run_coroutine_threadsafe(_lt(), self.loop).result(timeout=30)


class InProcessMCPClient:
    def call(self, name: str, args: dict) -> dict:
        from .mcp_server.server import TOOLS
        return TOOLS[name](**args)

    def list_tools(self):
        from .mcp_server.server import TOOLS
        return list(TOOLS)


@lru_cache(maxsize=1)
def _transport():
    if os.environ.get("MCP_TRANSPORT", "stdio") == "inprocess":
        return InProcessMCPClient()
    try:
        return StdioMCPClient()
    except Exception as e:  # ex. sous-processus bloqué sous Windows : on garde le service disponible
        from .security import audit
        audit("mcp_stdio_unavailable", error=type(e).__name__, fallback="inprocess")
        return InProcessMCPClient()


def call_tool(user: User, name: str, **args) -> dict:
    if name not in ALLOWED_TOOLS:
        raise ValueError(f"Outil non autorisé : {name}")
    return _transport().call(name, {**args, "caller_token": caller_token(user)})