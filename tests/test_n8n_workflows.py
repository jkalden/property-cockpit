"""The n8n workflow files: generated, without secrets or environment access, and in step with the app (hook paths,
run names, signed messages, catalog series)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

from cockpit import jobs
from cockpit import markt as MK

N8N = Path(__file__).resolve().parents[1] / "deploy" / "n8n"
sys.path.insert(0, str(N8N))
import workflows_bauen as WB  # noqa: E402

ERLAUBT = {"n8n-nodes-base.scheduleTrigger", "n8n-nodes-base.code", "n8n-nodes-base.crypto",
           "n8n-nodes-base.httpRequest"}


@pytest.mark.parametrize("ordner,app", sorted(WB.ZIELE.items()))
def test_the_files_are_what_the_generator_writes(ordner, app):
    erwartet = WB.alle(app)
    dateien = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (N8N / ordner).glob("*.json")}
    assert dateien == erwartet, "python deploy/n8n/workflows_bauen.py ausführen"
    urls = {n["parameters"]["url"] for wf in erwartet.values() for n in wf["nodes"] if "url" in n["parameters"]}
    assert all(u.startswith(app) or not u.startswith("http://") or "8040" not in u for u in urls)


def test_the_server_variant_stays_on_loopback():
    s = (N8N / "docker-compose.server.yml").read_text(encoding="utf-8")
    assert s.count("network_mode: host") == 2 and "N8N_LISTEN_ADDRESS: 127.0.0.1" in s
    assert "ports:" not in s and 'N8N_BLOCK_ENV_ACCESS_IN_NODE: "true"' in s
    assert WB.ZIELE["workflows-server"].startswith("http://127.0.0.1:")


@pytest.mark.parametrize("name,wf", sorted(WB.alle().items()))
def test_no_secret_no_env_only_known_nodes(name, wf):
    text = json.dumps(wf)
    assert "$env" not in text and "process.env" not in text and "require(" not in text
    assert not wf["active"]
    for n in wf["nodes"]:
        assert n["type"] in ERLAUBT, n["type"]
        for cred in (n.get("credentials") or {}).values():
            assert cred["id"] is None                                # picked by the owner after the import
        assert set(n["credentials"]) <= {"crypto", "httpHeaderAuth"} if n.get("credentials") else True
    namen = {n["name"] for n in wf["nodes"]}
    for quelle, ziel in wf["connections"].items():
        assert quelle in namen and all(z["node"] in namen for z in ziel["main"][0])
    # every call to the cockpit is signed
    for n in wf["nodes"]:
        url = n["parameters"].get("url", "")
        if url.startswith(WB.APP + "/api/hooks/"):
            heads = {h["name"] for h in n["parameters"]["headerParameters"]["parameters"]}
            assert heads == {"X-Cockpit-Timestamp", "X-Cockpit-Signature"}


def test_paths_names_and_messages_match_the_app():
    from cockpit.app import create_app  # noqa: F401  (routes are registered in create_app)
    for name in WB.ABLAEUFE:
        assert name in jobs.JOBS
        wf = WB.ablauf(name)
        code = next(n for n in wf["nodes"] if n["name"] == "Zeitstempel")["parameters"]["jsCode"]
        assert f"`${{ts}}.{name}`" in code                           # jobs.check_hook signs "<ts>.<name>"
    auto = {r["id"] for r in MK.reihen().values() if MK.quellen()[r["quelle"]]["automatisch"]}
    m = WB.markt()
    geliefert = {re.search(r"/api/hooks/markt/(\w+)$", n["parameters"]["url"]).group(1) for n in m["nodes"]
                 if n["parameters"].get("url", "").startswith(WB.APP + "/api/hooks/markt/")}
    assert geliefert == auto
    for reihe in auto:                                               # jobs.markt_nachricht
        code = next(n for n in m["nodes"] if n["name"] == f"Zeitstempel {reihe}")["parameters"]["jsCode"]
        assert f"`${{ts}}.markt.{reihe}.${{i.json.inhalt_sha}}`" in code
        h = next(n for n in m["nodes"] if n["name"] == f"Hash {reihe}")["parameters"]
        assert (h["action"], h["type"], h["encoding"]) == ("hash", "SHA256", "hex")
    t = WB.tagesuebersicht()
    assert "`${ts}.tagesuebersicht`" in next(n for n in t["nodes"] if n["name"] == "Zeitstempel")["parameters"]["jsCode"]


def test_the_compose_file_keeps_env_access_blocked_and_holds_no_secret():
    compose = (N8N / "docker-compose.yml").read_text(encoding="utf-8")
    assert 'N8N_BLOCK_ENV_ACCESS_IN_NODE: "true"' in compose and "127.0.0.1:5690:5678" in compose
    assert "COCKPIT_WEBHOOK_SECRET" not in compose
    beispiel = (N8N / ".env.example").read_text(encoding="utf-8")
    assert all(z.split("=", 1)[1] == "" for z in beispiel.splitlines() if z.startswith("N8N_") and "KEY" in z)
