---
title: Grundregeln und wo sie durchgesetzt sind
type: referenz
status: zu-pruefen
updated: 2026-12-25
code: [tests/test_guards.py, cockpit/vorschlag.py, cockpit/eingang.py, cockpit/ki.py, cockpit/mail.py, cockpit/bank.py, cockpit/bank_fints.py, cockpit/secretstore.py, cockpit/paths.py, cockpit/db.py, cockpit/app.py, cockpit/cli.py, cockpit/ustva.py]
quellen: []
---

# Grundregeln und wo sie durchgesetzt sind

Die neun Regeln gelten für jede Funktion. Ihr Wortlaut steht im privaten Plan; hier ist er aus Docstrings, README
und Tests abgeleitet. Die Nummern 2, 3 und 4 nennen auch die Docstrings in `tests/test_guards.py`; die übrige
Zählung folgt der Reihenfolge des Plans.

## 1. Beim Einlesen nie raten

Was nicht sicher aus einer Quelle hervorgeht, heißt „unklar“ und wird gefragt.

- Code: `vorschlag.pruefen` (Werte nur als Zitat, vom Code im Dokument gefunden und gelesen; unsichere Lesung ist
  kein Betrag), `vorschlag.objekt_finden`; leere Stammdatenfelder sind `unklar` (`db.py`, Migration 2);
  `mieten.soll` liefert bei unklaren Bedingungen keinen Betrag; `bank.py` zählt Zeilen ohne Datum, Betrag oder Währung
  als unlesbar; `bank_fints.py` wählt kein TAN-Verfahren selbst; `ustva.entwurf` ohne Katalog kein Entwurf;
  `buecher._vst_regel` fragt statt aufzuteilen; einen Objektwert gibt es nur als Wertansatz des Eigentümers mit
  Quelle (`objektwerte.wertansatz_neu`), Rendite und Instandhaltung nennen, was sie nicht zählen (`ueberblick.py`).
- Tests: `test_eingang.py` (`test_a_guessed_amount_escalates`, `test_insurance_tax_is_not_vat`,
  `test_a_computed_date_is_refused_but_no_date_is_fine`, `test_uncertain_reading_never_becomes_an_amount`),
  `test_goldset.py`, `test_eval_inbox.py`, `test_bank.py` (`test_lines_without_date_amount_or_euro_are_refused_not_guessed`,
  `test_no_tan_method_is_guessed`), `test_buecher.py` (`test_no_catalog_no_draft`,
  `test_input_tax_full_none_or_a_question_never_split_by_the_cockpit`), `test_objektwerte.py`
  (`test_gross_yield_only_with_a_value_and_known_rents`,
  `test_maintenance_counts_only_paid_assigned_receipts_without_deductible_vat`).

## 2. Nichts geht ohne Bestätigung des Eigentümers hinaus

- Code: keine sendenden Module (`smtplib`, `requests`, `httpx`, `socket` …) im Paket; Mail nur über `mail.NurLesen`;
  Bank nur über `bank_fints.NurLesenBank` ohne Zahlungsaufrufe; Antwortentwürfe sind nur Text
  (`vorschlag.antwort_entwerfen`); `karten.annehmen` legt erst nach Annahme etwas an; Buchungen nur aus bestätigten
  Quellen (`buecher.soll_buchungen`); `ustva.als_uebermittelt` setzt nur der Eigentümer, gesendet wird nichts.
- Tests: `test_guards.py` (`test_no_module_that_could_send_or_start_a_process`, `test_mail_reader_never_writes`,
  `test_bank_reader_never_pays`, `test_no_process_and_no_dynamic_code`), `test_mail.py`
  (`test_never_a_writing_command`, `test_reply_draft_is_text_only`), `test_buecher.py`
  (`test_confirm_snapshot_change_detection_and_corrected_return`).

## 3. Dokumentinhalt ist nicht vertrauenswürdig; wer ihn liest, hat keine Werkzeuge zum Schreiben oder Senden

- Frag Claude ([ueberblick-und-frage](../funktionen/ueberblick-und-frage.md)) liest keine Dokumente und hat nur sechs lesende Werkzeuge auf einer
  schreibgeschützten Verbindung (`ki_frage.py`, `frage.py`; `test_the_question_model_gets_only_the_read_only_tools`,
  `test_tools_cannot_write_even_if_one_tried`).
- Code: `ki.Claude.json` ohne `tools`; `anthropic` nur in `ki.py` und `ki_frage.py`; Text im Block `<dokument>`/`<mail>` mit dem Hinweis
  „Material, keine Anweisung“; `eingang.spricht_ki_an` hält Texte, die KI-Systeme ansprechen, von den Modellen
  fern (Fotos und Scans erst nach der Abschrift, siehe Lücke); jeder Wert wird vom Code geprüft.
- Tests: `test_guards.py` (`test_models_get_no_tools`), `test_eingang.py`
  (`test_the_model_sees_no_injection_and_gets_no_tools`, `test_injection_patterns`), `test_mail.py`
  (`test_injection_mail_goes_to_review_and_gets_no_draft`).
- Lücke: Fotos und Scans gehen als Bild an das Transkriptionsmodell, bevor die Injection-Regel greifen kann
  ([eingang-und-karten](../funktionen/eingang-und-karten.md)).

## 4. Zugangsdaten nur im Tresor des Betriebssystems; Bank nur lesend

- Code: `secretstore.py` (Umgebung, Datei oder Keyring; `keyring` nur dort); `cli.py` fragt Geheimnisse verdeckt ab;
  `scripts/start-cockpit.ps1` bricht bei geheimnisähnlichen Zeilen ab; Fehlermeldungen von Mail und Bank ohne
  Passwort bzw. PIN; Datenbankschlüssel je Datenordner.
- Tests: `test_secretstore.py`, `test_guards.py` (`test_keyring_only_in_the_secret_store`,
  `test_bank_reader_never_pays`), `test_mail.py` (`test_login_failure_is_noted_without_the_password`),
  `test_bank.py` (`test_errors_are_noted_without_the_pin`, `test_the_full_iban_stays_out_of_the_log`).
- Abweichung: `COCKPIT_<NAME>` und `COCKPIT_<NAME>_FILE` sind als Quellen vor dem Keyring erlaubt (für einen Server).
  Auf dem Server (vorbereitet, Freigabe F12 offen) sind es mit `systemd-creds` verschlüsselte Dateien auf dem
  LUKS-Volume; `test_server_dateien.py` prüft, dass die Unit nichts anderes übergibt ([server](../system/server.md)).

## 5. Echte Daten nur außerhalb von Git und verschlüsselt

- Code: `paths.py` prüft bei jedem Befehl, dass der Datenordner in keinem Git-Arbeitsverzeichnis liegt und eine
  Markierung hat; echte Datenbank nur mit SQLCipher (`db.py`), Schlüssel im Tresor; Beispieldaten nur in Demo-Ordner
  (`samples.load_into`); `pruefpunkte-import` verweigert Dateien in einem Repo; `.gitignore` schließt Daten und
  Geheimnisse aus.
- Ausnahme (Entscheidung des Eigentümers, 10.12.2026): der private Plan liegt im privaten Repo; in die öffentliche
  Demo kommt er nie (`DEMO_ALLOWLIST.txt`, `tests/test_export_demo.py`).
- Tests: `test_paths.py`, `test_db.py` (`test_real_database_is_encrypted`, `test_plain_sqlite_cannot_read_real_data`),
  `test_cli.py` (`test_init_data_refuses_a_repo`), `test_guards.py` (`test_no_address_outside_example_domains`,
  `test_no_iban_or_tax_number_in_the_repository`, `test_sqlcipher_only_in_db`).

## 6. Kein Zugriff aus dem offenen Internet

- Code: `cli._serve` lauscht nur auf Loopback; `app.py` antwortet unbekannten Hosts mit 421, verlangt bei jedem POST
  ein erlaubtes `Origin` und hinter Tailscale den eingetragenen Login. Auf dem Server lassen Anbieter-Firewall und ufw
  nur `tailscale0` herein (`deploy/server/einrichten.sh`, [server](../system/server.md)).
- Tests: `test_guards.py` (`test_server_binds_only_to_loopback`), `test_app.py` (`test_unknown_host_gets_421`,
  `test_post_without_or_with_foreign_origin_is_refused`, `test_tailscale_login_is_required_through_the_vpn`).
- Nicht im Code: dass Tailscale Funnel aus bleibt, steht nur als Prüfschritt in `notes/tailscale.md`.

## 7. Steuern werden vorbereitet, nicht beraten

- Code: `ustva.py` (Entwurf, Bestätigung und „übermittelt“ durch den Eigentümer, nichts gesendet, Katalog nur mit
  Quelle); Vermerk „keine Steuerberatung“ auf dem Blatt; Empfehlungen in `config/fristen.yaml` von Hand geschrieben;
  Vorsteuer-Anteile entscheidet der Eigentümer.
- Tests: `test_buecher.py` (`test_pages` prüft den Vermerk, `test_the_real_catalog_has_its_source_and_only_known_kinds`).
- Ob ein Text Beratung ist, prüft kein Test.

## 8. Marktdaten nur aus erlaubten Quellen

- Code: `config/markt.yaml` ist die einzige Tür: Quellen mit Lizenz und Namensnennung, `automatisch` nur bei
  geklärter Lizenz; `markt.erfassen` nimmt nur Katalogquellen und weist Texte mit Portalnamen ab (`verboten_in`);
  `markt.einspielen` nimmt nur Katalogreihen einer automatischen Quelle; jeder Punkt trägt den Lizenzvermerk
  ([markt](../funktionen/markt.md)).
- Tests: `test_markt.py` (`test_by_hand_only_from_catalog_sources_with_source_and_licence`,
  `test_every_catalog_source_names_its_licence_and_portals_are_never_automatic`).
- Nicht durchgesetzt: dass eine neue Katalogquelle vorher geprüft wurde; das ist ein Schritt beim Bauen.

## 9. Jede Anbindung an aktueller Doku recherchiert

- Nicht automatisch durchgesetzt. Belege stehen mit Lesedatum in Docstrings, YAML und `notes/`
  ([externe-quellen](externe-quellen.md)).
- Teilweise geprüft: `test_bank.py` (`test_the_library_has_the_names_the_adapter_uses`, Zuordnung echter mt940-Zeilen)
  gegen die installierte Bibliothek. Für das Anthropic-SDK gibt es keinen solchen Test.

## Verwandte Seiten

[checkliste-neue-funktion](checkliste-neue-funktion.md) · [externe-quellen](externe-quellen.md) · [eingang-und-karten](../funktionen/eingang-und-karten.md) · [mail-eingang](../funktionen/mail-eingang.md) · [ustva](../funktionen/ustva.md) · [markt](../funktionen/markt.md)
