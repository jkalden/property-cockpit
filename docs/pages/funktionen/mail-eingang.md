---
title: Mail-Eingang
type: funktion
status: stabil
updated: 2026-12-25
code: [cockpit/mail.py, cockpit/samples/postfach_demo.py, cockpit/jobs.py, cockpit/web_eingang.py, cockpit/cli.py, tests/test_mail.py, tests/test_guards.py]
quellen: []
---

# Mail-Eingang

## Zweck

Das Cockpit liest ein IMAP-Postfach, nur lesend. Mails zugelassener Absender werden Dokumente im
[eingang-und-karten](eingang-und-karten.md); von allen anderen bleibt höchstens eine Kopfzeile. Senden kann das Cockpit nicht.

## Ablauf

1. Am Rechner: `mail-einrichten --user <Adresse> --host <Server> [--port] [--ordner] [--ab JJJJ-MM-TT]` und das IMAP-Passwort
   mit `set-secret imap_password` in den Tresor ([befehle](../referenz/befehle.md)).
2. Abruf stündlich als Job `mail` ([ablaeufe-und-n8n](../system/ablaeufe-und-n8n.md)), per `mail-abruf` oder „jetzt lesen“ auf `/eingang`. Neue
   Dokumente gehen sofort in die Verarbeitung.
3. Auf `/eingang` stehen Mails unbekannter Absender mit Absender, Betreff und Datum. Je Zeile: „Zulassen“ oder
   „Ignorieren“, für die Adresse oder die ganze `@domain`.
4. Die Prüfliste meldet wartende unbekannte Absender und den letzten Abruffehler.

## Regeln im Code

**Die Tür** (`NurLesen`): Die IMAP-Verbindung ist nur über diese Klasse erreichbar. Sie lässt durch: `login`,
`select` nur mit `readonly=True` (EXAMINE), `UID SEARCH`, `UID FETCH` genau mit den zwei erlaubten Abfragen
(`HEADER_FETCH` mit Größe und den Kopfzeilen From, Subject, Date, Message-ID; `BODY.PEEK[]`), `response`, `logout`.
Alles andere wirft `MailFehler`, bevor es gesendet wird. `BODY.PEEK` setzt kein `\Seen`.

**Absender** (`entscheidung`, `absender_entscheiden`)
- Zugelassen sind Adressen oder Domains aus dem Feld „Mail-Absender“ einer Partei ([stammdaten](stammdaten.md)) und alles, was der
  Eigentümer auf der Seite zugelassen hat (`mail_absender`). Eine genaue Adresse schlägt eine Domain.
- Zugelassen: ganze Mail holen. Der Text (HTML ohne Script/Style, höchstens 20 000 Zeichen) wird mit
  „Von/Betreff/Datum“ ein Dokument der Form `notiz`; jeder Anhang vom Typ PDF, JPEG, PNG, HEIC/HEIF ein weiteres
  Dokument (`eingang.aufnehmen`, mit Prüfung der ersten Bytes). Erfassungsdatum ist das Datum der Mail.
- Ignoriert: nichts wird gespeichert; beim Ignorieren werden wartende Kopfzeilen dieses Musters gelöscht.
- Unbekannt: nur Absender, Name, Betreff, Datum in `mail`, Status `unbekannt`. Kein Text, kein Modell. Wird der
  Absender später zugelassen, holt der nächste Abruf die wartenden Mails ganz.

**Startdatum**: Beim allerersten Abruf eines Ordners sucht das Cockpit `SINCE` dem `--ab`-Datum, ohne Angabe 14 Tage
zurück. Danach `UID <letzte+1>:*`. Höchstens 200 Mails je Lauf; der Rest kommt beim nächsten.

**Doppelte vermeiden**: `mail_sync` merkt je Ordner `uidvalidity` und `letzte_uid`. Ändert der Server die
UIDVALIDITY, wird wieder ab Startdatum gesucht; die eindeutige `message_id` verhindert Dubletten (ohne Message-ID:
Ersatz aus dem Hash der Kopfzeilen).

**Größe**: Mails über 25 MB (laut `RFC822.SIZE`) von zugelassenen Absendern werden nicht geholt, Status `zu_gross`.

**Fehler**: Anmeldefehler werden nur mit dem Typ der Ausnahme vermerkt, nie mit dem Passwort. Andere Fehler landen in
`mail_sync.letzter_fehler`, der nächste Lauf versucht es neu. Ohne Passwort im Tresor oder ohne Einrichtung bricht der
Abruf mit klarer Meldung ab.

**Server**: nennt der Eigentümer (`--host`, keine Vorgabe); Port 993, SSL mit Standard-Zertifikatsprüfung.

**Demo-Postfach** (`samples/postfach_demo.py`): Ein Datenordner der Art `demo` liest immer das erfundene Postfach und
öffnet nie eine Netzverbindung. Es antwortet wie imaplib, protokolliert jeden Befehl und enthält vier Mails: zwei von
bekannten Parteien der Beispielfamilie (Kanzlei Beispiel, Kistenlager Nord), zwei unbekannte (Werbung).

## Daten

`settings.mail` (Host, Port, Benutzer, Ordner, Startdatum), `mail` (Status `unbekannt`, `zugelassen`, `verarbeitet`,
`zu_gross`), `mail_absender`, `mail_sync`, `dokument.quelle = 'mail'` und `dokument.mail_id`. Protokoll:
`mail_konfig`, `mail_absender`, `mail_gelesen`.

## Grenzen und offene Punkte

- Mails mit Status `zu_gross` erscheinen nirgends in der Oberfläche und nicht in der Jobmeldung. Wird ein bisher
  unbekannter Absender zugelassen, wird seine Mail ohne Größenprüfung geholt.
- Zugelassene, noch nicht geholte Mails werden nur mit der aktuellen UIDVALIDITY gesucht; nach einem Wechsel bleiben
  sie liegen.
- Der Status `ignoriert` steht im Schema, wird aber nie geschrieben.

Siehe [backlog.md](../../backlog.md).

## Tests

- `tests/test_mail.py`: Kopfzeile ohne Text bei Unbekannten, Mail mit Anhang wird zwei Dokumente, Ignorieren ohne
  Spur, Zulassen holt nach, Fortsetzen und UIDVALIDITY-Wechsel, nie ein schreibender Befehl, die Tür lehnt alles
  andere ab, Anmeldefehler ohne Passwort, HTML und Größengrenze, Injection-Mail, Entwurf nur als Text, Demo-Postfach,
  Seiten.
- `tests/test_guards.py`: `test_mail_reader_never_writes` (Quelltext ohne STORE, COPY, MOVE, EXPUNGE …, ohne smtplib),
  `imaplib` nur in `mail.py`.

## Verwandte Seiten

[eingang-und-karten](eingang-und-karten.md) · [ki-stufen-und-kosten](ki-stufen-und-kosten.md) · [grundregeln](../referenz/grundregeln.md) · [externe-quellen](../referenz/externe-quellen.md)
