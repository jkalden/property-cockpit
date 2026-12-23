"""Writes the n8n workflow files in deploy/n8n/workflows/ (run: python deploy/n8n/workflows_bauen.py).

Node types, parameter names and type versions come from the n8n source read on 2026-12-03 (n8n 3.4.3; sources in
notes/marktdaten.md). Every workflow signs its call to the cockpit with the Crypto node and the n8n credential
"Cockpit Webhook" (type `crypto`, field `hmacSecret` = the cockpit's webhook_secret). The GENESIS token is the
credential "GENESIS Token" (type `httpHeaderAuth`, header name `username`), the bot token is "Cockpit Telegram" (type
`telegramApi`); the chat id stays empty and is filled in after the import. Credential ids are left empty: after the
import, pick the credential in each node once. Nothing here holds a secret. The files are imported unpublished
(`active: false`); the owner publishes them.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

ZIELE = {
    # desktop: n8n in Docker Desktop reaches the app on the Windows host through host.docker.internal
    "workflows": "http://host.docker.internal:8040",
    # Linux server: n8n runs in the host network (docker-compose.server.yml) and calls the app on loopback
    "workflows-server": "http://127.0.0.1:8040",
}
APP = ZIELE["workflows"]
HOOK_CRED = {"crypto": {"id": None, "name": "Cockpit Webhook"}}
GENESIS_CRED = {"httpHeaderAuth": {"id": None, "name": "GENESIS Token"}}
TELEGRAM_CRED = {"telegramApi": {"id": None, "name": "Cockpit Telegram"}}
GENESIS = "https://genesis.destatis.de/genesisWS/rest/2020/data/table"
BUNDESBANK = "https://api.statistiken.bundesbank.de/rest/data/"


class Bau:
    """Collects the nodes and connections of one workflow."""

    def __init__(self, wf: str, titel: str):
        self.wf, self.titel, self.nodes, self.conn = wf, titel, [], {}

    def node(self, name: str, typ: str, version, pos: tuple[int, int], params: dict, cred: dict | None = None,
             nach: str | None = None) -> str:
        n = {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"cockpit-n8n/{self.wf}/{name}")), "name": name, "type": typ,
             "typeVersion": version, "position": list(pos), "parameters": params}
        if cred:
            n["credentials"] = cred
        self.nodes.append(n)
        if nach:
            self.conn.setdefault(nach, {"main": [[]]})["main"][0].append({"node": name, "type": "main", "index": 0})
        return name

    def json(self) -> dict:
        return {"name": self.titel, "nodes": self.nodes, "connections": self.conn,
                "settings": {"executionOrder": "v1", "timezone": "Europe/Berlin"}, "active": False}

    # building blocks
    def zeitplan(self, regel: dict) -> str:
        return self.node("Zeitplan", "n8n-nodes-base.scheduleTrigger", 1.4, (0, 0), {"rule": {"interval": [regel]}})

    def code(self, name: str, pos, js: str, nach: str) -> str:
        return self.node(name, "n8n-nodes-base.code", 2, pos,
                         {"mode": "runOnceForAllItems", "language": "javaScript", "jsCode": js}, nach=nach)

    def signieren(self, name: str, pos, nach: str) -> str:
        return self.node(name, "n8n-nodes-base.crypto", 2, pos,
                         {"action": "hmac", "type": "SHA256", "binaryData": False, "value": "={{ $json.nachricht }}",
                          "dataPropertyName": "signatur", "encoding": "hex"}, HOOK_CRED, nach)

    def an_cockpit(self, name: str, pos, pfad: str, nach: str, timeout_ms: int = 60000,
                   body: str | None = None) -> str:
        p = {"method": "POST", "url": APP + pfad, "sendHeaders": True, "specifyHeaders": "keypair",
             "headerParameters": {"parameters": [
                 {"name": "X-Cockpit-Timestamp", "value": "={{ $json.ts }}"},
                 {"name": "X-Cockpit-Signature", "value": "=sha256={{ $json.signatur }}"}]},
             "options": {"timeout": timeout_ms, "response": {"response": {"neverError": True, "fullResponse": True}}}}
        if body:
            p.update({"sendBody": True, "contentType": "json", "specifyBody": "json", "jsonBody": body})
        return self.node(name, "n8n-nodes-base.httpRequest", 4.5, pos, p, nach=nach)

    def telegram(self, pos, nach: str) -> str:
        """Sends $json.text to the owner's chat. Outgoing only: no workflow listens to the bot."""
        return self.node("Telegram", "n8n-nodes-base.telegram", 1.2, pos,
                         {"resource": "message", "operation": "sendMessage", "chatId": "", "text": "={{ $json.text }}",
                          "additionalFields": {"appendAttribution": False}}, TELEGRAM_CRED, nach)

    def pruefen(self, name: str, pos, nach: str) -> str:
        return self.code(name, pos,
                         "const r = $input.first().json;\n"
                         "if (r.statusCode !== 200) {\n"
                         "  throw new Error(`Cockpit antwortet ${r.statusCode}: ${JSON.stringify(r.body).slice(0, 300)}`);\n"
                         "}\nreturn [{ json: r.body }];", nach)


def _zeitstempel(nachricht_js: str) -> str:
    return ("const ts = String(Math.floor(Date.now() / 1000));\n"
            f"return $input.all().map(i => ({{ json: {{ ...i.json, ts, nachricht: {nachricht_js} }} }}));")


# ── the app's runs (cockpit/jobs.py) ─────────────────────────────────────────────────────────────────────────────────

ABLAEUFE = {
    "fristen": ({"field": "days", "daysInterval": 1, "triggerAtHour": 5, "triggerAtMinute": 0}, 60000),
    "backup": ({"field": "days", "daysInterval": 1, "triggerAtHour": 2, "triggerAtMinute": 30}, 600000),
    "eingang": ({"field": "hours", "hoursInterval": 6, "triggerAtMinute": 10}, 600000),
    "mail": ({"field": "hours", "hoursInterval": 1, "triggerAtMinute": 20}, 300000),
    "bank": ({"field": "hours", "hoursInterval": 12, "triggerAtMinute": 40}, 300000),
}


def ablauf(name: str) -> dict:
    regel, timeout = ABLAEUFE[name]
    b = Bau(f"ablauf-{name}", f"Cockpit Ablauf {name}")
    s = b.zeitplan(regel)
    s = b.code("Zeitstempel", (220, 0), _zeitstempel(f"`${{ts}}.{name}`"), s)
    s = b.signieren("Signieren", (440, 0), s)
    s = b.an_cockpit("Cockpit aufrufen", (660, 0), f"/api/hooks/job/{name}", s, timeout)
    b.pruefen("Antwort prüfen", (880, 0), s)
    return b.json()


def tagesuebersicht() -> dict:
    b = Bau("tagesuebersicht", "Cockpit Tagesübersicht")
    s = b.zeitplan({"field": "days", "daysInterval": 1, "triggerAtHour": 7, "triggerAtMinute": 0})
    s = b.code("Zeitstempel", (220, 0), _zeitstempel("`${ts}.tagesuebersicht`"), s)
    s = b.signieren("Signieren", (440, 0), s)
    s = b.an_cockpit("Übersicht holen", (660, 0), "/api/hooks/tagesuebersicht", s)
    s = b.pruefen("Antwort prüfen", (880, 0), s)
    b.telegram((1100, 0), s)
    return b.json()


# One message when the app stops answering and one when it is back. The state is stored after sending, so a message
# that could not be sent is tried again an hour later. n8n keeps it for published runs only, not for manual ones.
WAECHTER_JS = """const laeuft = $input.first().json.statusCode === 200;
const vorher = $getWorkflowStaticData('global').laeuft ?? true;
if (laeuft === vorher) return [];
const text = laeuft ? 'Cockpit läuft wieder.' : 'Cockpit antwortet nicht. Läuft die App, ist das Datenlaufwerk entsperrt?';
return [{ json: { laeuft, text } }];"""
MERKEN_JS = """$getWorkflowStaticData('global').laeuft = $('Änderung prüfen').first().json.laeuft;
return [];"""


def waechter() -> dict:
    b = Bau("waechter", "Cockpit Wächter")
    s = b.zeitplan({"field": "hours", "hoursInterval": 1, "triggerAtMinute": 5})
    s = b.node("Healthz", "n8n-nodes-base.httpRequest", 4.5, (220, 0),
               {"method": "GET", "url": APP + "/healthz",
                "options": {"timeout": 15000, "response": {"response": {"neverError": True, "fullResponse": True,
                                                                         "responseFormat": "text",
                                                                         "outputPropertyName": "body"}}}}, nach=s)
    b.nodes[-1]["onError"] = "continueRegularOutput"      # a stopped app is a connection error, not a status code
    s = b.code("Änderung prüfen", (440, 0), WAECHTER_JS, s)
    s = b.telegram((660, 0), s)
    b.code("Merken", (880, 0), MERKEN_JS, s)
    return b.json()


# ── the market check run: fetch the raw answer, hash it, sign, deliver (cockpit/markt.py) ───────────────────────────

def _bundesbank_abruf(b: Bau, reihe: str, pos, nach: str) -> str:
    flow, key = "BBIM1", "M.DE.B.A2C.P.R.A.2250.EUR.N"
    return b.node(f"Abruf {reihe}", "n8n-nodes-base.httpRequest", 4.5, pos,
                  {"method": "GET", "url": f"{BUNDESBANK}{flow}/{key}", "sendQuery": True, "specifyQuery": "keypair",
                   "queryParameters": {"parameters": [{"name": "format", "value": "sdmx_csv"},
                                                      {"name": "lastNObservations", "value": "36"}]},
                   "options": {"timeout": 60000, "response": {"response": {"responseFormat": "text",
                                                                           "outputPropertyName": "inhalt"}}}},
                  nach=nach)


def _genesis_abruf(b: Bau, reihe: str, tabelle: str, pos, nach: str) -> str:
    return b.node(f"Abruf {reihe}", "n8n-nodes-base.httpRequest", 4.5, pos,
                  {"method": "POST", "url": GENESIS, "authentication": "genericCredentialType",
                   "genericAuthType": "httpHeaderAuth", "sendBody": True, "contentType": "form-urlencoded",
                   "specifyBody": "keypair",
                   "bodyParameters": {"parameters": [{"name": "name", "value": tabelle},
                                                     {"name": "area", "value": "all"},
                                                     {"name": "startyear", "value": "={{ $now.year - 3 }}"},
                                                     {"name": "language", "value": "de"}]},
                   "options": {"timeout": 120000, "response": {"response": {"responseFormat": "text",
                                                                            "outputPropertyName": "inhalt"}}}},
                  GENESIS_CRED, nach)


def markt() -> dict:
    b = Bau("markt", "Cockpit Markt-Prüflauf (alle 14 Tage)")
    start = b.zeitplan({"field": "days", "daysInterval": 14, "triggerAtHour": 6, "triggerAtMinute": 15})
    reihen = [("bbk_bauzins_10j", None), ("destatis_vpi", "61111-0002"), ("destatis_haeuserpreis", "61262-0002")]
    for i, (reihe, tabelle) in enumerate(reihen):
        y = i * 200
        s = (_bundesbank_abruf(b, reihe, (220, y), start) if tabelle is None
             else _genesis_abruf(b, reihe, tabelle, (220, y), start))
        s = b.node(f"Hash {reihe}", "n8n-nodes-base.crypto", 2, (440, y),
                   {"action": "hash", "type": "SHA256", "binaryData": False, "value": "={{ $json.inhalt }}",
                    "dataPropertyName": "inhalt_sha", "encoding": "hex"}, nach=s)
        s = b.code(f"Zeitstempel {reihe}", (660, y), _zeitstempel(f"`${{ts}}.markt.{reihe}.${{i.json.inhalt_sha}}`"), s)
        s = b.signieren(f"Signieren {reihe}", (880, y), s)
        s = b.an_cockpit(f"Liefern {reihe}", (1100, y), f"/api/hooks/markt/{reihe}", s,
                         body="={{ JSON.stringify({ inhalt: $json.inhalt }) }}")
        b.pruefen(f"Antwort prüfen {reihe}", (1320, y), s)
    return b.json()


def alle(app: str | None = None) -> dict[str, dict]:
    """All workflows for one target; `app` is the cockpit's base URL as n8n sees it."""
    global APP
    alt, APP = APP, app or ZIELE["workflows"]
    try:
        out = {f"ablauf-{n}.json": ablauf(n) for n in ABLAEUFE}
        out["tagesuebersicht.json"] = tagesuebersicht()
        out["waechter.json"] = waechter()
        out["markt-pruefung.json"] = markt()
    finally:
        APP = alt
    return out


def main() -> None:
    for ordner, app in ZIELE.items():
        ziel = Path(__file__).parent / ordner
        ziel.mkdir(exist_ok=True)
        for name, wf in alle(app).items():
            (ziel / name).write_text(json.dumps(wf, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                                    newline="\n")
            print(ziel / name)


if __name__ == "__main__":
    main()
