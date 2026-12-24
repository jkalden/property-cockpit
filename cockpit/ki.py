"""Calling Claude for the inbox: one request in, one JSON object out, cost logged, no tools.

- The model gets NO tool of any kind. It answers in a fixed JSON schema (structured outputs, `output_config.format`);
  what counts as a valid answer is decided by code (vorschlag.py), not by the model.
- Document text is untrusted. It is passed inside <dokument> tags with an explicit statement that it is data, and a
  text that addresses an AI system is never sent at all; a photo or scan has by then been transcribed (eingang.py).
- Sonnet and Opus calls carry the server-side refusal fallback (`fallbacks: "default"`); Haiku has none. A refusal
  that remains is returned as such, and the inbox escalates or sends the document to the review list.
- Every call is appended to `ki_lauf` with model, tokens and cost. Answers are cached by the hash of the request, so
  the same document is never paid for twice.
- The API key comes from the secret store (`anthropic_api_key`), never from the repository or a prompt.

Three implementations share one interface: `Claude` (the real API), `Aufnahme` (record/replay of answers for the
invented goldset, so the measurement replays without network) and, in the tests, a scripted fake. The demo uses
none: its documents get rule-based cards only, and scans without text go to review.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional, Protocol

import yaml

from . import db as DB
from . import paths, secretstore

FALLBACK_BETA = "server-side-fallback-2026-07-01"


@dataclass(frozen=True)
class Stufe:
    name: str
    modell: str
    effort: str
    preis_in: Decimal
    preis_out: Decimal


@dataclass
class Antwort:
    data: Optional[dict]
    modell: str
    stop_reason: str
    input_tokens: int = 0
    output_tokens: int = 0
    kosten_usd: Decimal = Decimal(0)
    fehler: Optional[str] = None
    aus_cache: bool = False
    dauer_ms: int = 0


class KiFehler(RuntimeError):
    """The API could not be reached or refused the request for a technical reason (not a content refusal)."""


class LLM(Protocol):
    def json(self, stufe: Stufe, system: str, content: list, schema: dict, max_tokens: int = 4000) -> Antwort: ...


def config() -> dict:
    with open(paths.PKG_DIR / "config" / "ki.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _stufe(d: dict) -> Stufe:
    return Stufe(d["name"], d["modell"], d["effort"], Decimal(str(d["preis_in"])), Decimal(str(d["preis_out"])))


def stufen() -> list[Stufe]:
    return [_stufe(s) for s in config()["stufen"]]


def transkription() -> Stufe:
    return _stufe(config()["transkription"])


def kosten(stufe: Stufe, tin: int, tout: int) -> Decimal:
    return (Decimal(tin) * stufe.preis_in + Decimal(tout) * stufe.preis_out) / Decimal(1_000_000)


def request_key(stufe: Stufe, system: str, content: list, schema: dict) -> str:
    blob = json.dumps({"m": stufe.modell, "e": stufe.effort, "s": system, "c": content, "f": schema},
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class Claude:
    """The real API. Constructed only when a key is in the secret store."""

    def __init__(self, api_key: Optional[str] = None):
        import anthropic
        key = api_key or secretstore.get(secretstore.ANTHROPIC_KEY)
        if not key:
            raise KiFehler("kein Anthropic-API-Schlüssel im Tresor (python -m cockpit set-secret anthropic_api_key)")
        self._anthropic = anthropic
        self.client = anthropic.Anthropic(api_key=key, max_retries=2, timeout=120.0)

    def json(self, stufe: Stufe, system: str, content: list, schema: dict, max_tokens: int = 4000) -> Antwort:
        a = self._anthropic
        params: dict[str, Any] = dict(
            model=stufe.modell, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": stufe.effort, "format": {"type": "json_schema", "schema": schema}},
        )
        t0 = time.monotonic()
        try:
            if stufe.modell.startswith("claude-haiku"):
                resp = self.client.messages.create(**params)
            else:
                resp = self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **params)
        except a.BadRequestError as e:
            raise KiFehler(f"Anfrage abgelehnt (400): {e.message}") from e
        except a.AuthenticationError as e:
            raise KiFehler("API-Schlüssel ungültig") from e
        except a.RateLimitError as e:
            raise KiFehler("Rate-Limit erreicht, später erneut") from e
        except a.APIStatusError as e:
            raise KiFehler(f"API-Fehler {e.status_code}") from e
        except a.APIConnectionError as e:
            raise KiFehler("keine Verbindung zur API") from e
        ms = int((time.monotonic() - t0) * 1000)
        tin, tout = resp.usage.input_tokens, resp.usage.output_tokens
        ant = Antwort(None, resp.model, resp.stop_reason or "", tin, tout, kosten(stufe, tin, tout), dauer_ms=ms)
        if resp.stop_reason == "refusal":
            ant.fehler = "abgelehnt"
            return ant
        if resp.stop_reason == "max_tokens":
            ant.fehler = "Antwort abgeschnitten"
            return ant
        text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), None)
        try:
            ant.data = json.loads(text) if text else None
        except json.JSONDecodeError:
            ant.fehler = "kein gültiges JSON"
        if ant.data is None and not ant.fehler:
            ant.fehler = "leere Antwort"
        return ant


@dataclass
class Aufnahme:
    """Record/replay of answers, keyed by the request hash. `modus`: "replay" (missing -> KiFehler, never the
    network), or "record" (missing -> ask `inner`, store the answer). Only for invented documents: the folder lives in
    the repository (eval/recordings)."""
    ordner: Path
    modus: str = "replay"
    inner: Optional[LLM] = None
    neu: list = field(default_factory=list)

    def json(self, stufe: Stufe, system: str, content: list, schema: dict, max_tokens: int = 4000) -> Antwort:
        key = request_key(stufe, system, content, schema)
        p = Path(self.ordner) / f"{key}.json"
        if p.exists():
            rec = json.loads(p.read_text(encoding="utf-8"))
            return Antwort(rec["data"], rec["modell"], rec["stop_reason"], rec["input_tokens"], rec["output_tokens"],
                           Decimal(rec["kosten_usd"]), rec.get("fehler"), aus_cache=False)
        if self.modus != "record" or self.inner is None:
            raise KiFehler(f"keine Aufnahme für diese Anfrage ({key[:12]})")
        ant = self.inner.json(stufe, system, content, schema, max_tokens)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"data": ant.data, "modell": ant.modell, "stop_reason": ant.stop_reason,
                                 "input_tokens": ant.input_tokens, "output_tokens": ant.output_tokens,
                                 "kosten_usd": str(ant.kosten_usd), "fehler": ant.fehler, "stufe": stufe.name},
                                ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        self.neu.append(p.name)
        return ant


class Budget:
    def __init__(self, max_usd: Decimal):
        self.max_usd, self.used = max_usd, Decimal(0)

    def check(self) -> None:
        if self.used >= self.max_usd:
            raise KiFehler(f"Budget dieses Laufs ({self.max_usd} USD) erreicht")

    def add(self, usd: Decimal) -> None:
        self.used += usd


def gecacht(con, llm: LLM, stufe: Stufe, system: str, content: list, schema: dict, budget: Budget,
            dokument_id: Optional[int], zweck: str, max_tokens: int = 4000) -> Antwort:
    """Ask once per distinct request; log every real call with its cost."""
    key = request_key(stufe, system, content, schema)
    r = con.execute("SELECT antwort_json FROM ki_cache WHERE key=?", (key,)).fetchone()
    if r is not None:
        rec = json.loads(r[0])
        return Antwort(rec["data"], rec["modell"], rec["stop_reason"], fehler=rec.get("fehler"), aus_cache=True)
    budget.check()
    ant = llm.json(stufe, system, content, schema, max_tokens)
    budget.add(ant.kosten_usd)
    with DB.tx(con):
        con.execute("INSERT INTO ki_lauf(dokument_id, stufe, modell, zweck, input_tokens, output_tokens, kosten_usd, "
                    "stop_reason, ergebnis, dauer_ms, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (dokument_id, stufe.name, ant.modell, zweck, ant.input_tokens, ant.output_tokens,
                     str(ant.kosten_usd), ant.stop_reason, ant.fehler or "ok", ant.dauer_ms, DB.now_utc()))
        con.execute("INSERT OR REPLACE INTO ki_cache(key, antwort_json, created_at) VALUES (?,?,?)",
                    (key, json.dumps({"data": ant.data, "modell": ant.modell, "stop_reason": ant.stop_reason,
                                      "fehler": ant.fehler}, ensure_ascii=False), DB.now_utc()))
    return ant


def nutzung(con) -> dict:
    r = con.execute("SELECT count(*), coalesce(sum(input_tokens),0), coalesce(sum(output_tokens),0) FROM ki_lauf"
                    ).fetchone()
    usd = sum((Decimal(x[0]) for x in con.execute("SELECT kosten_usd FROM ki_lauf")), Decimal(0))
    return {"aufrufe": r[0], "input_tokens": r[1], "output_tokens": r[2], "kosten_usd": usd}
