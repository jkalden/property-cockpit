"""The API side of "Frag Claude": one model turn with the read-only tools from frage.py. The second and last file
that touches the Anthropic SDK (tests/test_guards.py). It passes exactly `frage.WERKZEUGE` (client tools the cockpit
runs itself), never a server tool or MCP server, and asks with adaptive thinking.

SDK usage as in the claude-api skill (python/claude-api/tool-use.md, manual agentic loop: `messages.create` with
`tools`, `stop_reason == "tool_use"`, `tool_result` blocks; the assistant turn is passed back unchanged).
"""
from __future__ import annotations

from typing import Optional

from . import ki, secretstore
from .frage import Runde


class ClaudeFrage:
    def __init__(self, stufe: ki.Stufe, api_key: Optional[str] = None):
        import anthropic
        key = api_key or secretstore.get(secretstore.ANTHROPIC_KEY)
        if not key:
            raise ki.KiFehler("kein Anthropic-API-Schlüssel im Tresor")
        self._a = anthropic
        self.stufe = stufe
        self.client = anthropic.Anthropic(api_key=key, max_retries=2, timeout=120.0)

    def runde(self, system: str, messages: list, werkzeuge: list) -> Runde:
        from .frage import NAMEN
        if {w["name"] for w in werkzeuge} - NAMEN or any("type" in w for w in werkzeuge):
            raise ki.KiFehler("nur die lesenden Werkzeuge aus frage.py")
        a = self._a
        try:
            resp = self.client.messages.create(model=self.stufe.modell, max_tokens=4000, system=system,
                                               messages=messages, tools=werkzeuge,
                                               thinking={"type": "adaptive"},
                                               output_config={"effort": self.stufe.effort})
        except a.BadRequestError as e:
            raise ki.KiFehler(f"Anfrage abgelehnt (400): {e.message}") from e
        except a.AuthenticationError as e:
            raise ki.KiFehler("API-Schlüssel ungültig") from e
        except a.RateLimitError as e:
            raise ki.KiFehler("Rate-Limit erreicht, später erneut") from e
        except a.APIStatusError as e:
            raise ki.KiFehler(f"API-Fehler {e.status_code}") from e
        except a.APIConnectionError as e:
            raise ki.KiFehler("keine Verbindung zur API") from e
        bloecke = []
        for b in resp.content:
            if b.type == "text":
                bloecke.append({"type": "text", "text": b.text})
            elif b.type == "tool_use":
                bloecke.append({"type": "tool_use", "id": b.id, "name": b.name, "input": dict(b.input or {})})
        return Runde(resp.content, bloecke, resp.stop_reason or "", resp.model, resp.usage.input_tokens,
                     resp.usage.output_tokens)
