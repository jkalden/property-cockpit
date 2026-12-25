"""Command line. Every command that touches data reads COCKPIT_DATA_DIR and checks it first (paths.py).

  init-data PATH [--demo]      create a new data folder (real: encrypted database, key into the secret store)
  set-passphrase               the web login
  set-secret NAME              type a secret into the secret store (see secretstore.TYPED for the names)
  secrets                      where each secret comes from, never its value
  check                        self-test of folder, database, encryption and keyring
  serve [--port N]             the web app on 127.0.0.1
  backup [--to DIR]            one encrypted backup (DIR or COCKPIT_BACKUP_DIR)
  restore FILE TARGET          restore into an empty folder and verify; --install-key puts the key in the store,
                               --schluessel-an-pipe hands it to a pipe (server: | systemd-creds encrypt ...)
  pruefpunkte-import FILE      open questions from a private YAML file (outside every repository)
  ki-freigabe [--erteilen|--entziehen]   release F7: may documents of this folder go to the Anthropic API
  mail-einrichten --user ADDR --host SERVER   the mailbox to read (IMAP, read only); mail-abruf reads it once
  bank-einrichten NAME ...     a bank login for FinTS (PIN into the secret store); bank-abruf NAME downloads once
  demo [--port N]              invented family in a throwaway folder, prints a one-time passphrase

Secrets are typed at a hidden prompt (getpass). They never appear on screen, in the shell history or in a log.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path

from . import __version__, audit, auth, paths, secretstore
from . import backup as BK
from . import db as DB

LOOPBACK = ("127.0.0.1", "::1", "localhost")


def _ask_twice(label: str, min_len: int) -> str:
    a = getpass.getpass(f"{label}: ")
    if len(a) < min_len:
        raise SystemExit(f"Zu kurz: mindestens {min_len} Zeichen.")
    if getpass.getpass(f"{label} (Wiederholung): ") != a:
        raise SystemExit("Die Eingaben stimmen nicht überein.")
    return a


def cmd_init_data(args) -> int:
    kind = "demo" if args.demo else "real"
    key = None
    if kind == "real":
        if not secretstore.writable(secretstore.DB_KEY):
            raise SystemExit("Kein beschreibbarer Tresor (keyring). Echte Daten brauchen ihn für den Datenbankschlüssel.")
        key = DB.new_key()
    lay = paths.init_data_dir(Path(args.path), kind)
    if key is not None and not secretstore.put(secretstore.DB_KEY, key, scope=lay.data_id):
        raise SystemExit("Der Datenbankschlüssel ließ sich nicht im Tresor ablegen. Abbruch; der Ordner ist noch leer "
                         "bis auf die Markierungsdatei und kann gelöscht werden.")
    DB.create(lay, key)
    with DB.session(lay) as con:
        audit.log(con, "init_data", actor=audit.OWNER, note=f"kind={kind}")
    print(f"Datenordner angelegt: {lay.root}")
    print(f"Art: {kind}, Kennung: {lay.data_id}, Datenbank verschlüsselt: {DB.is_encrypted(lay.db)}")
    print(f"Als Nächstes: $env:{paths.DATA_ENV} = \"{lay.root}\"  und dann  python -m cockpit set-passphrase")
    return 0


def cmd_set_passphrase(args) -> int:
    lay = paths.current()
    pw = _ask_twice("Neue Passphrase für die Anmeldung", auth.MIN_LEN)
    auth.set_passphrase(lay, pw)
    with DB.session(lay) as con:
        audit.log(con, "set_passphrase", actor=audit.OWNER)
    print("Passphrase gesetzt.")
    return 0


def cmd_set_secret(args) -> int:
    name = args.name
    if not secretstore.writable(name):
        raise SystemExit(f"{name} kommt aus einer Umgebungsvariablen oder Datei ({secretstore.source(name)}) "
                         "oder es gibt keinen Tresor; nicht gespeichert.")
    min_len = {secretstore.BACKUP_PASS: BK.MIN_PASSPHRASE, secretstore.WEBHOOK_SECRET: 32,
               secretstore.ANTHROPIC_KEY: 20, secretstore.IMAP_PASSWORD: 6,
               secretstore.FINTS_PRODUKT: 10}.get(name, 16)
    value = _ask_twice(name, min_len)
    if not secretstore.put(name, value):
        raise SystemExit("Speichern im Tresor fehlgeschlagen.")
    try:
        with DB.session() as con:
            audit.log(con, "set_secret", actor=audit.OWNER, note=name)
    except (paths.DataDirError, DB.DatabaseError):
        pass
    print(f"{name} im Tresor gespeichert ({secretstore.backend_name()}).")
    if name == secretstore.BACKUP_PASS:
        print("Schreib diese Passphrase auf Papier und bewahre sie getrennt vom Rechner auf. "
              "Ohne sie lässt sich kein Backup wiederherstellen.")
    return 0


def cmd_secrets(args) -> int:
    scope = None
    try:
        scope = paths.current().data_id
    except paths.DataDirError:
        pass
    print(f"Tresor: {secretstore.backend_name()}")
    for row in secretstore.describe(scope=scope):
        print(f"  {row['name']:<20} gesetzt={'ja' if row['set'] else 'nein':<5} Quelle={row['source']}")
    return 0


def cmd_check(args) -> int:
    report: dict = {"version": __version__}
    lay = paths.current()
    report["data_dir"] = str(lay.root)
    report["kind"] = lay.kind
    report["inside_git_repo"] = paths.inside_git_repo(lay.root) is not None
    report["keyring"] = secretstore.selftest()
    with DB.session(lay) as con:
        report["schema_version"] = con.execute("PRAGMA user_version").fetchone()[0]
        report["integrity"] = con.execute("PRAGMA integrity_check").fetchone()[0]
        if lay.encrypted:
            report["cipher_version"] = con.execute("PRAGMA cipher_version").fetchone()[0]
    report["db_encrypted"] = DB.is_encrypted(lay.db)
    report["passphrase_set"] = auth.passphrase_set(lay)
    ok = report["integrity"] == "ok" and (report["db_encrypted"] or lay.kind == "demo")
    report["ok"] = ok
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if ok else 1


def _serve(port: int, host: str) -> None:
    if host not in LOOPBACK:
        raise SystemExit("Die App lauscht nur auf localhost. Zugriff vom Handy kommt über Tailscale Serve.")
    import uvicorn

    from .app import create_app
    uvicorn.run(create_app(), host=host, port=port, log_level="info", proxy_headers=False)


def cmd_serve(args) -> int:
    paths.current()
    _serve(args.port, args.host)
    return 0


def cmd_backup(args) -> int:
    lay = paths.current()
    target = args.to or os.environ.get("COCKPIT_BACKUP_DIR")
    if not target:
        raise SystemExit("Kein Ziel: --to ORDNER oder COCKPIT_BACKUP_DIR setzen.")
    out = BK.create(lay, Path(target), BK.passphrase())
    print(f"Backup geschrieben: {out} ({out.stat().st_size} Bytes)")
    return 0


def cmd_restore(args) -> int:
    if args.schluessel_an_pipe and sys.stdout.isatty():
        raise SystemExit("--schluessel-an-pipe nur in eine Pipe, z. B. | systemd-creds encrypt --name=db_key - DATEI; "
                         "der Schlüssel erscheint nie auf dem Bildschirm.")
    pw = secretstore.get(secretstore.BACKUP_PASS) or getpass.getpass("Backup-Passphrase: ")
    rep = BK.restore(Path(args.file), Path(args.target), pw, install_key=args.install_key,
                     key_out=sys.stdout.buffer if args.schluessel_an_pipe else None)
    out = sys.stderr if args.schluessel_an_pipe else sys.stdout      # stdout carries only the key then
    print(json.dumps(rep, indent=2, ensure_ascii=False), file=out)
    print("Wiederherstellung geprüft: alle Prüfsummen stimmen, Datenbank lässt sich öffnen, integrity_check = ok.",
          file=out)
    return 0


def cmd_pruefpunkte_import(args) -> int:
    """Open questions from a private YAML file (a list of {kuerzel, frage, blockiert, antwort, erledigt}; an entry with
    `erledigt: true` is closed with its answer as if answered in the app). The file must lie outside
    every git repository, because it holds real names. Existing short names are skipped, so a rerun is harmless."""
    import yaml

    from . import stammdaten as S
    src = Path(args.file).resolve()
    if paths.inside_git_repo(src) is not None:
        raise SystemExit("Die Datei liegt in einem Git-Repo. Echte Prüfpunkte gehören in den privaten Ordner.")
    items = yaml.safe_load(src.read_text(encoding="utf-8")) or []
    if not isinstance(items, list):
        raise SystemExit("Erwartet wird eine Liste von Einträgen mit kuerzel, frage und blockiert.")
    lay = paths.current()
    new = skipped = 0
    with DB.session(lay) as con:
        for it in items:
            k = str(it.get("kuerzel") or "").strip()
            if k and con.execute("SELECT 1 FROM pruefpunkt WHERE kuerzel=?", (k,)).fetchone():
                skipped += 1
                continue
            antwort = str(it.get("antwort") or "")
            rid = S.create(con, "pruefpunkt", {"kuerzel": k, "frage": str(it.get("frage") or ""),
                                               "blockiert": str(it.get("blockiert") or ""), "antwort": antwort})
            if it.get("erledigt"):                        # answered and closed, with date and audit entry
                S.answer(con, rid, antwort)
            new += 1
    print(f"{new} Prüfpunkte angelegt, {skipped} schon vorhanden.")
    return 0


def cmd_ki_freigabe(args) -> int:
    """Freigabe F7: whether documents of this data folder may go to the Anthropic API. Recorded with date in the
    database and the audit log, like lease-desk's --allow-api. Read Anthropic's data processing terms first."""
    lay = paths.current()
    with DB.session(lay) as con:
        if args.entziehen:
            with DB.tx(con):
                con.execute("DELETE FROM settings WHERE key='ki_freigabe'")
                audit.log(con, "ki_freigabe", actor=audit.OWNER, note="entzogen")
            print("KI-Freigabe entzogen. Dokumente landen ohne Vorschlag in der Prüfung.")
            return 0
        if not args.erteilen:
            r = con.execute("SELECT value_json FROM settings WHERE key='ki_freigabe'").fetchone()
            print(f"KI-Freigabe: {'erteilt am ' + json.loads(r[0]) if r else 'nicht erteilt'}")
            return 0
        if not secretstore.get(secretstore.ANTHROPIC_KEY):
            raise SystemExit("Zuerst den API-Schlüssel ablegen: python -m cockpit set-secret anthropic_api_key")
        with DB.tx(con):
            con.execute("INSERT OR REPLACE INTO settings(key, value_json, updated_at) VALUES ('ki_freigabe', ?, ?)",
                        (json.dumps(DB.now_utc()), DB.now_utc()))
            audit.log(con, "ki_freigabe", actor=audit.OWNER, note="erteilt")
    print("KI-Freigabe erteilt: Texte und Bilder aus dem Eingang gehen an die Anthropic-API. In Texten werden "
          "Passwörter, PINs und TANs vorher geschwärzt; Fotos und Scans gehen als Bild zur Abschrift, geschwärzt "
          "wird danach in der Abschrift.")
    return 0


def cmd_mail_einrichten(args) -> int:
    from . import mail
    lay = paths.current()
    with DB.session(lay) as con:
        mail.konfig_setzen(con, mail.Konfig(host=args.host, port=args.port, user=args.user, ordner=args.ordner,
                                            ab=args.ab or ""))
    print(f"Postfach eingetragen: {args.user} auf {args.host}:{args.port}, Ordner {args.ordner}.")
    if not secretstore.get(secretstore.IMAP_PASSWORD):
        print("Jetzt das IMAP-Passwort in den Tresor: python -m cockpit set-secret imap_password")
    return 0


def cmd_mail_abruf(args) -> int:
    from . import jobs
    res = jobs.run(paths.current(), "mail", "knopf")
    print(res["ergebnis"] if res["ok"] else f"Fehler: {res['fehler']}")
    return 0 if res["ok"] else 1


def cmd_bank_einrichten(args) -> int:
    """A bank login: the bank's FinTS address and the login name go into the database, the PIN into the OS secret
    store (bank_pin-<name>). Take the FinTS address and bank code from the bank's own page or letter."""
    from . import bank
    lay = paths.current()
    z = bank.Zugang(name=args.name, bank=args.bank or "", blz=args.blz, server=args.server, benutzer=args.benutzer,
                    kunde=args.kunde or "", tan_verfahren=args.tan_verfahren or "", tan_medium=args.tan_medium or "")
    with DB.session(lay) as con:
        try:
            bank.zugang_setzen(con, z)
        except bank.BankFehler as e:
            raise SystemExit(f"Nicht gespeichert: {e}")
    print(f"Bankzugang {z.name} eingetragen: BLZ {z.blz}, {z.server}.")
    if args.ohne_pin:
        return 0
    if not secretstore.writable(secretstore.BANK_PIN):
        raise SystemExit("Kein beschreibbarer Tresor für die PIN (oder COCKPIT_BANK_PIN ist gesetzt).")
    pin = _ask_twice(f"PIN für {z.name}", 5)
    if not secretstore.put(secretstore.BANK_PIN, pin, scope=z.name):
        raise SystemExit("Speichern im Tresor fehlgeschlagen.")
    with DB.session(lay) as con:
        audit.log(con, "set_secret", actor=audit.OWNER, note=f"bank_pin-{z.name}")
    print("PIN im Tresor gespeichert. Abgerufen werden nur Konten mit IBAN und „Abruf: FinTS“ in den Stammdaten.")
    if not secretstore.get(secretstore.FINTS_PRODUKT):
        print("Es fehlt noch die FinTS-Produkt-ID: python -m cockpit set-secret fints_produkt_id")
    return 0


def cmd_bank_abruf(args) -> int:
    """One download at the terminal; asks for the approval in the banking app (or a TAN) when the bank wants one."""
    from . import bank
    lay = paths.current()
    try:
        s = bank.starten(lay, args.name)
        while not s.fertig:
            print(s.anfrage.text)
            if s.anfrage.mit_bild:
                bank.abbrechen(s.vorgang)
                raise SystemExit("Dieses TAN-Verfahren zeigt ein Bild; bitte ein App-Verfahren wählen.")
            if s.anfrage.decoupled:
                input("In der Banking-App freigeben, dann Enter drücken … ")
                s = bank.weiter(lay, s.vorgang, None)
            else:
                s = bank.weiter(lay, s.vorgang, getpass.getpass("TAN: "))
    except bank.BankFehler as e:
        print(f"Fehler: {e}", file=sys.stderr)
        return 1
    e = s.ergebnis
    print(f"{e['neu']} neu, {e['doppelt']} schon vorhanden, {e['fehler']} nicht lesbar; "
          f"{len(e['unbekannt'])} weitere(s) Konto/Konten nicht abgerufen (nicht als FinTS-Konto eingetragen).")
    return 0


def cmd_demo(args) -> int:
    from . import leasedesk
    from .samples import leasedesk_demo, load_family, load_into
    base = Path(tempfile.mkdtemp(prefix="cockpit-demo-"))
    lay = paths.init_data_dir(base / "data", "demo")
    DB.create(lay, None)
    os.environ[paths.DATA_ENV] = str(lay.root)
    # the demo reads its own invented lease-desk database, never the one configured for real data
    os.environ[leasedesk.ENV] = str(leasedesk_demo.build(base / "lease-desk-demo.db"))
    family = load_family()
    pw = secrets.token_urlsafe(12)
    auth.set_passphrase(lay, pw)
    from datetime import date

    from . import csvimport
    from .samples import kontoauszug_demo
    csv_path = base / "kontoauszug-demo.csv"
    csv_path.write_bytes(kontoauszug_demo.build(date.today()))
    with DB.session(lay) as con:
        audit.log(con, "init_data", note="kind=demo")
        ids = load_into(con, lay, family)
        audit.log(con, "demo_family", note=f"{family['name']}: {len(family['personen'])} Personen, "
                                            f"{len(family['objekte'])} Objekte")
        # the account statement is imported, but nothing is assigned: the proposals wait for confirmation
        konto = ids["konto:Mietkonto Hafenkante"]
        data = csv_path.read_bytes()
        rows = csvimport.rows_of(csvimport.decode(data)[0], ";")
        p = csvimport.Profil(**kontoauszug_demo.PROFIL, trennzeichen=";", kodierung="cp1252")
        p.kopf = csvimport.kopf(rows[p.kopfzeile])
        csvimport.save_profil(con, konto, p)
        csvimport.importieren(con, konto, csvimport.parse(rows, p), csv_path.name, csvimport.sha256(data))
        from . import mail
        mail.konfig_setzen(con, mail.Konfig(host="postfach.example", user="postfach@mail.example", ab="2026-11-01"))
        from . import bank
        bank.zugang_setzen(con, bank.Zugang(name="beispielbank", bank="Beispielbank (erfunden)", blz="00000000",
                                            server="https://fints.beispielbank.example/", benutzer="demo"))
        # the statement covers the last three months, so that is where rent control starts
        y, m = divmod(date.today().year * 12 + date.today().month - 1 - 3, 12)
        con.execute("INSERT INTO settings(key, value_json, updated_at) VALUES ('mieten_ab', ?, ?)",
                    (f'"{y:04d}-{m + 1:02d}"', DB.now_utc()))
    from . import mail as mail_mod
    from . import vorschlag
    res = mail_mod.abrufen(lay)                          # the invented demo mailbox, no network
    vorschlag.verarbeiten(lay, res["dokumente"], llm=None)
    print(f"Demo-Datenordner: {lay.root}")
    print(f"Erfundener Kontoauszug zum Ausprobieren des Imports: {csv_path}")
    print(f"Demo passphrase {pw}")
    _serve(args.port, "127.0.0.1")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cockpit", description="Property cockpit")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("init-data")
    s.add_argument("path")
    s.add_argument("--demo", action="store_true")
    s.set_defaults(fn=cmd_init_data)
    sub.add_parser("set-passphrase").set_defaults(fn=cmd_set_passphrase)
    s = sub.add_parser("set-secret")
    s.add_argument("name", choices=secretstore.TYPED)
    s.set_defaults(fn=cmd_set_secret)
    sub.add_parser("secrets").set_defaults(fn=cmd_secrets)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8040)
    s.add_argument("--host", default="127.0.0.1")
    s.set_defaults(fn=cmd_serve)
    s = sub.add_parser("backup")
    s.add_argument("--to")
    s.set_defaults(fn=cmd_backup)
    s = sub.add_parser("restore")
    s.add_argument("file")
    s.add_argument("target")
    s.add_argument("--install-key", action="store_true")
    s.add_argument("--schluessel-an-pipe", action="store_true",
                   help="Server ohne Tresor: den Datenbankschlüssel in eine Pipe schreiben (nie auf den Bildschirm)")
    s.set_defaults(fn=cmd_restore)
    s = sub.add_parser("pruefpunkte-import")
    s.add_argument("file")
    s.set_defaults(fn=cmd_pruefpunkte_import)
    s = sub.add_parser("ki-freigabe")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--erteilen", action="store_true")
    g.add_argument("--entziehen", action="store_true")
    s.set_defaults(fn=cmd_ki_freigabe)
    s = sub.add_parser("mail-einrichten")
    s.add_argument("--user", required=True, help="die Mail-Adresse des Postfachs")
    s.add_argument("--host", required=True, help="IMAP-Server des Anbieters, z. B. imap.example")
    s.add_argument("--port", type=int, default=993)
    s.add_argument("--ordner", default="INBOX")
    s.add_argument("--ab", help="erster Tag, ab dem beim allerersten Abruf gelesen wird (JJJJ-MM-TT)")
    s.set_defaults(fn=cmd_mail_einrichten)
    sub.add_parser("mail-abruf").set_defaults(fn=cmd_mail_abruf)
    s = sub.add_parser("bank-einrichten")
    s.add_argument("name", help="kurzer Name des Zugangs, z. B. hausbank")
    s.add_argument("--blz", required=True)
    s.add_argument("--server", required=True, help="FinTS-Adresse der Bank (https://…)")
    s.add_argument("--benutzer", required=True, help="Benutzer-/Anmeldename")
    s.add_argument("--kunde", help="Kundenkennung, falls die Bank eine eigene verlangt")
    s.add_argument("--tan-verfahren", help="Nummer des TAN-Verfahrens (dreistellig); ohne Angabe nennt der erste "
                   "Abruf die angebotenen")
    s.add_argument("--tan-medium", help="Name des TAN-Geräts, falls die Bank einen verlangt")
    s.add_argument("--bank", help="Anzeigename")
    s.add_argument("--ohne-pin", action="store_true", help="PIN nicht jetzt abfragen")
    s.set_defaults(fn=cmd_bank_einrichten)
    s = sub.add_parser("bank-abruf")
    s.add_argument("name")
    s.set_defaults(fn=cmd_bank_abruf)
    s = sub.add_parser("demo")
    s.add_argument("--port", type=int, default=8041)
    s.set_defaults(fn=cmd_demo)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except (paths.DataDirError, DB.DatabaseError, BK.BackupError, BK.BadBackup) as e:
        print(f"Fehler: {e}", file=sys.stderr)
        return 2
