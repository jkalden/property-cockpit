"""Lines the app must never cross, checked on its own source and on the whole repository (PLAN.md section 5.6)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PKG = REPO / "cockpit"
SKIP_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", "build", "dist", "data", "secrets"}
TEXT_SUFFIXES = {".py", ".html", ".css", ".js", ".md", ".yaml", ".yml", ".toml", ".txt", ".json", ".cfg", ""}
IGNORED = {"PLAN.md"}                         # private plan: only in the private repository, never in the demo


def _src():
    for p in PKG.rglob("*.py"):
        yield p, p.read_text(encoding="utf-8")


def _code(s: str) -> str:
    s = re.sub(r'"""[\s\S]*?"""', "", s)                    # docstrings may explain why
    return re.sub(r"#.*", "", s)


def _repo_files():
    for p in REPO.rglob("*"):
        rel = p.relative_to(REPO)
        if not p.is_file() or SKIP_DIRS & set(rel.parts) or p.name in IGNORED or p.name.startswith("Zeiterfassung"):
            continue
        if p.suffix.lower() in TEXT_SUFFIXES or p.name in (".gitignore", ".gitattributes", "LICENSE"):
            yield p, p.read_bytes().decode("utf-8", errors="replace")


@pytest.mark.parametrize("mod", ["smtplib", "imaplib", "poplib", "ftplib", "telnetlib", "subprocess", "webbrowser",
                                 "fints", "requests", "urllib.request", "http.client", "httpx", "socket",
                                 "anthropic", "importlib"])
def test_no_module_that_could_send_or_start_a_process(mod):
    """Each library that talks to the outside is allowed in exactly one file, on purpose: the Anthropic SDK in ki.py,
    IMAP in mail.py, FinTS in bank_fints.py. Everything else that could send or start a process is refused."""
    pat = re.compile(rf"^\s*(?:import|from)\s+(?:[\w.]+\s*,\s*)*{re.escape(mod)}\b", re.M)
    allowed = {"anthropic": {"ki.py", "ki_frage.py"}, "imaplib": {"mail.py"},   # one door per purpose, on purpose
               "fints": {"bank_fints.py"}}.get(mod, set())
    for p, s in _src():
        if p.name in allowed:
            continue
        assert not pat.search(s), (p.relative_to(REPO), mod)


def test_mail_reader_never_writes():
    """Grundregel 2 and 3: the mailbox is read, never changed, and the cockpit cannot send mail."""
    code = _code((PKG / "mail.py").read_text(encoding="utf-8"))
    for verb in ("STORE", "COPY", "MOVE", "EXPUNGE", "APPEND", "DELETE", "RENAME", "CREATE", "SUBSCRIBE",
                 "SETACL", "UID EXPUNGE"):
        assert not re.search(rf"[\"'(]\s*{verb}\b(?!\s+FROM)", code), verb       # SQL "DELETE FROM" is not IMAP
    # every method called on an IMAP connection object is one of the reading five
    called = set(re.findall(r"\b_?imap\.(\w+)\(", code))
    assert called and called <= {"login", "select", "uid", "response", "logout"}, called
    for call in (".sendmail(", ".send_message(", ".starttls("):
        assert call not in code, call
    assert not re.search(r"BODY\[(?!HEADER)", code.replace("BODY.PEEK[", "")), "a FETCH without PEEK sets \\Seen"
    assert "readonly=True" in code
    for p, s in _src():
        assert "smtplib" not in _code(s), p


def test_bank_reader_never_pays():
    """Grundregel 2 and 4: bank access is read only. No payment call of the FinTS library appears anywhere, and the
    door in bank_fints.py calls nothing on the client but the reading methods."""
    for p, s in _src():
        code = _code(s)
        for name in ("sepa_transfer", "simple_sepa_transfer", "sepa_debit", "approve_vop_response", "add_payee",
                     "instant_payment", "standing_order", "dauerauftrag", "ueberweis", "lastschrift"):
            assert name not in code.lower(), (p.relative_to(REPO), name)
    code = _code((PKG / "bank_fints.py").read_text(encoding="utf-8"))
    called = set(re.findall(r"\b(?:self\._c|c)\.(\w+)\(", code))
    assert called and called <= {"__enter__", "__exit__", "get_sepa_accounts", "get_balance", "get_transactions",
                                 "send_tan", "deconstruct",
                                 # choosing the TAN method and medium (reads the bank's offer, changes nothing there)
                                 "fetch_tan_mechanisms", "get_tan_mechanisms", "get_current_tan_mechanism",
                                 "set_tan_mechanism", "is_tan_media_required", "get_tan_media", "set_tan_medium"
                                 }, called
    assert not re.search(r"\bclient\.\w+\(", code)                 # only through the door
    assert "TAN nur für eine eigene Leseanfrage" in code


def test_models_get_no_tools():
    """The models that read documents get no tool of any kind (Grundregel 3)."""
    code = _code((PKG / "ki.py").read_text(encoding="utf-8"))
    assert "tools" not in code and "tool_choice" not in code and "mcp_servers" not in code


def test_the_question_model_gets_only_the_read_only_tools():
    """Frag Claude: exactly the six client tools of frage.py, run on a read-only connection; no server tool, no
    MCP, no document text."""
    api = _code((PKG / "ki_frage.py").read_text(encoding="utf-8"))
    assert "tools=werkzeuge" in api and "mcp_servers" not in api and "web_search" not in api
    assert "code_execution" not in api and "tool_choice" not in api
    frage = _code((PKG / "frage.py").read_text(encoding="utf-8"))
    assert 'readonly=True' in frage and "PRAGMA query_only=ON" in frage
    writes = re.findall(r"\b(INSERT|UPDATE|DELETE|REPLACE|CREATE|DROP|ALTER|ATTACH)\b", frage)
    assert writes == ["INSERT"] and "INSERT INTO ki_lauf" in frage      # only the cost log, on its own connection
    assert not re.search(r"FROM\s+dokument|JOIN\s+dokument", frage)      # tools never read document text
    from cockpit import frage as F
    assert {w["name"] for w in F.WERKZEUGE} == set(F.AUSFUEHREN) and len(F.WERKZEUGE) == 6
    assert all("type" not in w for w in F.WERKZEUGE)


@pytest.mark.parametrize("call", ["os.system", "Popen", "startfile", "ShellExecute", "__import__", "exec(", "eval("])
def test_no_process_and_no_dynamic_code(call):
    for p, s in _src():
        assert call not in _code(s), (p.relative_to(REPO), call)


def test_keyring_only_in_the_secret_store():
    for p, s in _src():
        if p.name == "secretstore.py":
            continue
        assert not re.search(r"^\s*(import keyring|from keyring)", s, re.M), p
        assert "keyring." not in _code(s), p


def test_sqlcipher_only_in_db():
    for p, s in _src():
        if p.name == "db.py":
            continue
        assert "sqlcipher" not in _code(s), p


def test_lease_desk_reader_never_writes():
    code = _code((PKG / "leasedesk.py").read_text(encoding="utf-8"))
    for word in ("INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER", "ATTACH", "VACUUM"):
        assert not re.search(rf"\b{word}\b", code, re.I), word
    assert not re.search(r"replace\s+into|\.commit\(|executescript", code, re.I)
    assert "mode=ro" in code


def test_no_drive_letters_or_registry_in_the_package():
    for p, s in _src():
        code = _code(s)
        assert "win" + "reg" not in code and "HK" + "CU" not in code, p
        assert not re.search(r"[A-Za-z]:\\\\", code), p


def test_server_binds_only_to_loopback():
    from cockpit import cli
    assert set(cli.LOOPBACK) == {"127.0.0.1", "::1", "localhost"}
    with pytest.raises(SystemExit):
        cli._serve(8040, "0.0.0.0")


def test_no_address_outside_example_domains():
    pat = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,})")
    ok = re.compile(r"(?:^|\.)example$|^users\.noreply\.github\.com$|^anthropic\.com$", re.I)
    bad = []
    for p, s in _repo_files():
        for m in pat.finditer(s):
            if not ok.search(m.group(1)):
                bad.append(f"{p.relative_to(REPO)}: {m.group(0)}")
    assert not bad, bad


def test_no_iban_or_tax_number_in_the_repository():
    iban = re.compile(r"\bDE\d{2}(?:\s?\d{4}){4}\s?\d{2}\b")
    steuernr = re.compile(r"\b\d{2,3}/\d{3}/\d{4,5}\b")
    bad = []
    for p, s in _repo_files():
        if iban.search(s) or steuernr.search(s):
            bad.append(str(p.relative_to(REPO)))
    assert not bad, bad


def test_tests_cannot_reach_the_network():
    import socket
    import urllib.request

    from conftest import NetworkBlocked
    with pytest.raises(NetworkBlocked):
        urllib.request.urlopen("https://www.example.org/", timeout=2)
    s = socket.socket()
    try:
        with pytest.raises(NetworkBlocked):
            s.connect(("192.0.2.10", 443))                    # TEST-NET-1, never routable
    finally:
        s.close()
