"""Export package for a tax adviser (milestone 10): one zip per entity and year, for the owner to download and hand
over himself. The cockpit sends nothing (Grundregel 2).

Contents:
- LIESMICH.txt: what is inside, how it was derived, that nothing in it is tax advice, and that the zip is NOT
  encrypted (keep it off shared drives);
- buchungen.csv: the year's bookings of the entity (cash basis; receipts by payment day, without one by invoice day,
  marked), semicolon and decimal comma for German Excel, text cells guarded against formula injection;
- angaben.csv: the owner's answers for the year (depreciation, VAT paid/refunded, kind of income) with reasons;
- arbeitsblaetter.json and ustva.json: confirmed worksheets and VAT pre-returns of the year with their derivation;
- mail-to-ledger.csv: the imported trading lines of the year, if any;
- belege/: the files of the receipts in the CSV, named by booking id and original file name.
Only files inside the data folder are read; a path that leaves it is skipped and listed in LIESMICH.txt.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from datetime import date
from pathlib import Path

from . import audit, paths
from . import buecher as B
from . import erklaerungen as E
from . import mailledger as ML


def _esc(v) -> str:
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def _eur(c) -> str:
    return "" if c is None else f"{c / 100:.2f}".replace(".", ",")


def _csv(header: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(header)
    w.writerows(rows)
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


def _name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s or "datei")[:80]


def bauen(con, lay: paths.Layout, rt: int, jahr: int, actor: str = audit.OWNER) -> tuple[str, bytes]:
    r = con.execute("SELECT * FROM rechtstraeger WHERE id=?", (rt,)).fetchone()
    if r is None:
        raise ValueError("Rechtsträger unbekannt")
    B.ableiten(con)
    buchungen = [b for b in B.liste(con, rechtstraeger_id=rt) if E._jahr_der_buchung(b) == jahr]
    zeilen, dateien, uebersprungen = [], [], []
    for b in sorted(buchungen, key=lambda x: (x["datum"] or "", x["id"])):
        datei = ""
        if b["quelle"] == "beleg":
            d = con.execute("SELECT d.rel_pfad, d.dateiname FROM beleg x JOIN dokument d ON d.id=x.dokument_id "
                            "WHERE x.id=?", (b["quelle_id"],)).fetchone()
            if d and d["rel_pfad"]:
                p = (lay.root / d["rel_pfad"]).resolve()
                if lay.root.resolve() in p.parents and p.is_file():
                    datei = f"belege/{b['id']}_{_name(d['dateiname'] or p.name)}"
                    dateien.append((datei, p))
                else:
                    uebersprungen.append(d["rel_pfad"])
        zeilen.append([b["id"], b["datum"] or "", {"zahlung": "Zahltag", "rechnung": "Rechnungsdatum (Zahltag fehlt)",
                                                   "mietmonat": "Mietmonat (Zahltag unbekannt)"}[b["datum_art"]],
                       b["rechnungsdatum"] or "", b["mietmonat"] or "", b["art"], _esc(b["objekt"]),
                       _esc(b["kategorie"]), _esc(b["text"]), _eur(b["brutto_cent"]), _eur(b["netto_cent"]),
                       _eur(b["ust_cent"]), b["ust_satz"] or "", B.STEUER_TEXT.get(b["steuer"], b["steuer"]),
                       B.VST_TEXT.get(b["vst_regel"], "") if b["vst_regel"] else "", _eur(b["vst_abziehbar_cent"]),
                       datei])
    angaben = [[a["schluessel"], a["objekt_id"] or "", _eur(a["wert_cent"]), _esc(a["text"]), _esc(a["begruendung"]),
                a["created_at"][:10]]
               for a in con.execute("SELECT * FROM steuer_angabe WHERE rechtstraeger_id=? AND jahr=? ORDER BY id",
                                    (rt, jahr))]
    blaetter = [dict(x, inhalt=json.loads(x["inhalt_json"])) for x in
                (dict(y) for y in con.execute("SELECT * FROM arbeitsblatt WHERE rechtstraeger_id=? AND jahr=? AND "
                                              "status<>'ersetzt' ORDER BY id", (rt, jahr)))]
    for x in blaetter:
        x.pop("inhalt_json", None)
    ustva = []
    for f in con.execute("SELECT f.* FROM steuerfall f JOIN steuerkonto s ON s.id=f.steuerkonto_id WHERE "
                         "s.rechtstraeger_id=? AND f.zeitraum LIKE ? AND f.status<>'ersetzt' ORDER BY f.zeitraum",
                         (rt, f"{jahr}-%")):
        werte = [dict(w) for w in con.execute("SELECT kennzahl, wert_cent, erlaeuterung FROM steuerwert WHERE "
                                               "steuerfall_id=? ORDER BY id", (f["id"],))]
        ustva.append({**dict(f), "werte": werte})
    ml = ML.summen(con, rt, jahr)
    name = f"cockpit-export-{_name(r['kuerzel'])}-{jahr}.zip"
    lies = [f"Exportpaket {r['name']} ({r['kuerzel']}), Jahr {jahr}, erstellt am {date.today().isoformat()}.",
            "", "Vorbereitet vom Cockpit des Eigentümers. Keine Steuerberatung, keine Bewertung: die Zahlen stammen aus",
            "bestätigten Mieteingängen, angenommenen Belegen und den Angaben des Eigentümers (mit Begründung).",
            "", "Inhalt:",
            f"- buchungen.csv: {len(zeilen)} Buchungen nach Zahlungsfluss (Spalte 'Datum gilt als' sagt, woher das Datum",
            "  stammt); Semikolon, Dezimalkomma; Beträge in EUR aus Sicht des Rechtsträgers (Ausgaben negativ).",
            f"- angaben.csv: {len(angaben)} Angaben des Eigentümers.",
            f"- arbeitsblaetter.json: {len(blaetter)} bestätigte Arbeitsblätter mit Herleitung.",
            f"- ustva.json: {len(ustva)} bestätigte Umsatzsteuer-Voranmeldungen mit Herleitung.",
            f"- mail-to-ledger.csv: {'Zeilen des Handels laut Import' if ml else 'kein Import für dieses Jahr'}.",
            f"- belege/: {len(dateien)} Belegdateien.", "",
            "Achtung: Diese ZIP-Datei ist nicht verschlüsselt. Nicht in geteilten Ordnern ablegen, nach der Übergabe",
            "löschen."]
    if uebersprungen:
        lies += ["", "Nicht beigefügt (Pfad außerhalb des Datenordners): " + ", ".join(uebersprungen)]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("LIESMICH.txt", "\r\n".join(lies) + "\r\n")
        z.writestr("buchungen.csv", _csv(["id", "Datum", "Datum gilt als", "Rechnungsdatum", "Mietmonat", "Art",
                                          "Objekt", "Kategorie", "Text", "Brutto", "Netto", "USt", "USt-Satz",
                                          "Steuer", "Vorsteuer-Regel", "Vorsteuer abziehbar", "Datei"], zeilen))
        z.writestr("angaben.csv", _csv(["Schlüssel", "Objekt-ID", "Betrag", "Text", "Begründung", "eingetragen am"],
                                       angaben))
        z.writestr("arbeitsblaetter.json", json.dumps(blaetter, ensure_ascii=False, indent=1, default=str))
        z.writestr("ustva.json", json.dumps(ustva, ensure_ascii=False, indent=1, default=str))
        if ml:
            z.writestr("mail-to-ledger.csv", _csv(["paid_on", "direction", "category", "description", "eur"],
                                                  [[x["paid_on"], x["direction"], _esc(x["category"]),
                                                    _esc(x["description"]), _eur(x["eur_cent"])]
                                                   for x in ml["zeilen"]]))
        for arc, p in dateien:
            z.write(Path(p), arc)
    audit.log(con, "exportpaket", actor=actor, tbl="rechtstraeger", row_id=rt,
              note=f"{jahr}: {len(zeilen)} Buchungen, {len(dateien)} Belege")
    return name, out.getvalue()
