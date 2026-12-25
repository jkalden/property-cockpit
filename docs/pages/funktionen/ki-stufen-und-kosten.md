---
title: KI-Stufen und Kosten
type: funktion
status: zu-pruefen
updated: 2026-12-25
code: [cockpit/ki.py, cockpit/config/ki.yaml, cockpit/vorschlag.py, cockpit/cli.py, tests/test_eingang.py, tests/test_guards.py]
quellen: ["cockpit/config/ki.yaml: Preise laut claude-api skill, Current Models, Stand 2026-11-03"]
---

# KI-Stufen und Kosten

## Zweck

`cockpit/ki.py` ruft Claude für den Eingang auf (für „Frag Claude“ tut das `ki_frage.py`, siehe
[ueberblick-und-frage](ueberblick-und-frage.md)): eine Anfrage hinein, ein JSON-Objekt heraus, Kosten
protokolliert, keine Werkzeuge. Was eine gültige Antwort ist, entscheidet der Code in [eingang-und-karten](eingang-und-karten.md), nicht
das Modell.

## Ablauf

1. Der Eigentümer legt den Schlüssel in den Tresor (`set-secret anthropic_api_key`) und erteilt die Freigabe F7
   (`ki-freigabe --erteilen`), siehe [befehle](../referenz/befehle.md).
2. Danach gehen Eingangsdokumente an die Stufen; die Eingangsseite zeigt „KI bisher: n Aufrufe, x USD“
   (`ki.nutzung`).
3. `ki-freigabe` ohne Schalter zeigt den Stand, `--entziehen` nimmt die Freigabe zurück.

## Regeln im Code

**Stufen und Modelle** (`config/ki.yaml`, gelesen von `ki.stufen()` und `ki.transkription()`)

| Stufe | Modell | effort |
|---|---|---|
| haiku | `claude-haiku-5-5` | low |
| sonnet | `claude-sonnet-5-5` | medium |
| opus | `claude-opus-5-5` | high |
| Transkription | `claude-sonnet-5-5` | medium |

Preise je Million Token stehen in derselben Datei mit dem Vermerk „as published on 2026-11-03“. Weiter dort:
`budget_usd_pro_lauf: 0.50` und `max_zeichen: 12000` (Text an ein Modell wird darauf gekürzt). Antwortentwürfe
nutzen die zweite Stufe (`ki.stufen()[1]`).

**Strukturierte Ausgabe**: `Claude.json` schickt `output_config` mit `effort` und `format: json_schema`; das Schema
steht beim Aufrufer (`vorschlag.SCHEMA`, `TRANSKRIPTION_SCHEMA`, `ENTWURF_SCHEMA`, jeweils
`additionalProperties: false`).

**Nie Werkzeuge**: Der Aufruf hat kein `tools`, `tool_choice` oder `mcp_servers`; `anthropic` darf nur in `ki.py`
und `ki_frage.py` importiert werden. Dokumenttext steht im Block `<dokument>` bzw. `<mail>`, mit dem Satz, dass er Material ist.

**Ablehnung und Fehler**
- Sonnet und Opus laufen über `client.beta.messages.create` mit Beta `server-side-fallback-2026-07-01` und
  `fallbacks="default"`; Haiku über `messages.create` ohne Fallback (laut Docstring: serverseitiger Ersatz bei
  Ablehnung).
- `stop_reason == "refusal"` ergibt `fehler="abgelehnt"`, `max_tokens` „Antwort abgeschnitten“, kaputtes JSON „kein
  gültiges JSON“. Das ist eine Antwort ohne Daten: Der Eingang geht eine Stufe höher bzw. zur Prüfliste.
- Technische Fehler (400, Schlüssel ungültig, Rate-Limit, andere Statuscodes, keine Verbindung) werfen `KiFehler`.
  Das Dokument bleibt `neu` mit Fehlertext und kommt im nächsten Lauf wieder dran. SDK-Einstellung: 2 Wiederholungen,
  120 s Zeitlimit.

**Budget je Lauf** (`ki.Budget`): Vor jedem nicht gecachten Aufruf wird geprüft, ob das Budget schon verbraucht ist;
dann `KiFehler` und `verarbeiten` bricht den Lauf ab. Der letzte Aufruf kann das Budget also überschreiten.

**Cache** (`ki.gecacht`, Tabelle `ki_cache`): Schlüssel ist SHA-256 über Modell, effort, System-Prompt, Inhalt und
Schema. Dieselbe Anfrage wird nie zweimal bezahlt. Auch Ablehnungen und abgeschnittene Antworten werden gecacht und
nicht erneut gefragt; nur `KiFehler` nicht.

**Kostenprotokoll** (`ki_lauf`): je echtem Aufruf Dokument, Stufe, Modell aus der Antwort, Zweck (`vorschlag`,
`transkription`, `entwurf`), Tokens, `kosten_usd`, `stop_reason`, Ergebnis, Dauer. Die Kosten rechnet `ki.kosten`
aus Input- und Output-Tokens mit den Preisen der Stufe aus `ki.yaml`, nicht aus einer Abrechnung von Anthropic.

**Aufnahme und Wiedergabe** (`ki.Aufnahme`): Antworten nach Anfrage-Hash als Datei in `eval/recordings/`. `replay`
fragt nie das Netz und wirft bei fehlender Aufnahme; `record` fragt das innere Modell und speichert. Nur für
erfundene Dokumente, siehe [goldset-und-messung](goldset-und-messung.md).

**Freigabe F7** (`cli.cmd_ki_freigabe`, `vorschlag.llm_fuer`)
- `--erteilen` verlangt einen Schlüssel im Tresor (oder `COCKPIT_ANTHROPIC_API_KEY`), schreibt `settings.ki_freigabe`
  mit Zeitstempel und einen Protokolleintrag. Die Freigabe gilt je Datenordner, weil sie in dessen Datenbank steht.
- `llm_fuer` gibt nur mit Freigabe und Schlüssel ein `ki.Claude` zurück, sonst `None`.
- Ohne Freigabe: kein Modellaufruf, kein `ki_lauf`. Jedes Dokument wird eine Prüfkarte „KI ist aus“, Fotos und Scans
  bleiben ohne Abschrift, Antwortentwürfe antworten mit 409, die Eingangsseite zeigt einen Hinweis.
  `cockpit demo` verarbeitet ausdrücklich ohne Modell.

## Daten

`settings` (`ki_freigabe`), `ki_lauf`, `ki_cache`, Werte `modell` und `begruendung` im `vorschlag_json` der Karte.

## Grenzen und offene Punkte

- Die Parameter `output_config` (effort, format), die Beta-Kennung und `fallbacks` sind durch keinen Test gegen das
  installierte SDK geprüft; `ki.Claude` selbst hat keinen Test. Eine Quelle für die Fallback-Beta steht nicht im Repo.
- Antwortet nach einem Fallback ein anderes Modell, rechnet `kosten` trotzdem mit dem Preis der Stufe.
- Gecachte Ablehnungen werden nie neu gefragt; einen Weg, den Cache zu leeren, gibt es nicht.
- Die Preise sind eine Abschrift mit Datum; vor dem Vertrauen in eine Kostenzahl prüfen (Kommentar in `ki.yaml`).
- Live gemessen am 22.12.2026: 0,0104 USD je Dokument, ein Lauf, 22 erfundene Dokumente ([goldset-und-messung](goldset-und-messung.md)).

Siehe [backlog.md](../../backlog.md).

## Tests

- `tests/test_eingang.py`: Eskalation bei Ablehnung und Unsicherheit, Kosten und Cache
  (`test_cost_is_logged_and_answers_are_cached`), Budget, API-Fehler, keine Freigabe.
- `tests/test_guards.py`: `test_models_get_no_tools`, `anthropic` nur in `ki.py` und `ki_frage.py`.
- `tests/test_eval_inbox.py`: Messlauf mit dem Orakel statt Modell.

## Verwandte Seiten

[eingang-und-karten](eingang-und-karten.md) · [goldset-und-messung](goldset-und-messung.md) · [befehle](../referenz/befehle.md) · [externe-quellen](../referenz/externe-quellen.md) · [grundregeln](../referenz/grundregeln.md)
