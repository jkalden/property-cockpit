"""An invented mailbox for the demo and the tests: an object that answers like imaplib does, with a few invented
mails. It logs every command it receives, so the tests can show that the cockpit only reads. A demo data folder
always reads this mailbox; the demo never opens a network connection."""
from __future__ import annotations

import re
from email.message import EmailMessage


def mail(von: str, betreff: str, text: str, datum: str = "Tue, 01 Dec 2026 09:30:00 +0100", mid: str = "",
         html: bool = False, pdf: bytes | None = None) -> bytes:
    m = EmailMessage()
    m["From"] = von
    m["To"] = "postfach@mail.example"
    m["Subject"] = betreff
    m["Date"] = datum
    m["Message-ID"] = mid or f"<{abs(hash((von, betreff, text))) % 10**12}@mail.example>"
    if html:
        m.set_content(f"<html><body><p>{text}</p><script>x()</script></body></html>", subtype="html")
    else:
        m.set_content(text)
    if pdf:
        m.add_attachment(pdf, maintype="application", subtype="pdf", filename="rechnung.pdf")
    return bytes(m)


class Postfach:
    def __init__(self, mails: dict[int, bytes], uidvalidity: int = 7, password: str = "demo-passwort"):
        self.mails, self.uv, self.password, self.log = dict(mails), uidvalidity, password, []

    def login(self, user, pw):
        self.log.append("LOGIN")
        if pw != self.password:
            raise Exception("[AUTHENTICATIONFAILED] invalid credentials")
        return "OK", [b"ok"]

    def select(self, box, readonly=False):
        self.log.append(f"{'EXAMINE' if readonly else 'SELECT'} {box}")
        return "OK", [str(len(self.mails)).encode()]

    def response(self, code):
        return code, [str(self.uv).encode()]

    def uid(self, cmd, *args):
        self.log.append(f"UID {cmd} {' '.join(str(a) for a in args if a is not None)}")
        if cmd == "SEARCH":
            m = re.match(r"UID (\d+):\*", args[-1])
            uids = [u for u in self.mails if not m or u >= int(m.group(1))]
            return "OK", [" ".join(str(u) for u in sorted(uids)).encode()]
        if cmd == "FETCH":
            uid, items = int(args[0]), args[1]
            raw = self.mails[uid]
            if "HEADER.FIELDS" in items:
                head = raw.split(b"\n\n", 1)[0] + b"\n\n"
                return "OK", [(f"1 (UID {uid} RFC822.SIZE {len(raw)} BODY[HEADER] {{{len(head)}}}".encode(), head),
                              b")"]
            return "OK", [(f"1 (UID {uid} BODY[] {{{len(raw)}}}".encode(), raw), b")"]
        raise ValueError(cmd)

    # a real server would obey these; the cockpit's read-only door never calls them (tests check the log)
    def store(self, *a):
        self.log.append("STORE")

    def expunge(self):
        self.log.append("EXPUNGE")

    def logout(self):
        self.log.append("LOGOUT")


def demo_postfach() -> Postfach:
    return Postfach({
        101: mail("Kanzlei Beispiel Steuerberatung <kanzlei@steuer.example>", "Unterlagen Einkommensteuer 2025",
                  "Sehr geehrter Herr Harmsen,\nfür die Erklärung 2025 fehlen noch die Belege zu den "
                  "Erhaltungsaufwendungen.\nBitte senden Sie uns die Unterlagen bis zum 15.01.2027.\n"
                  "Mit freundlichen Grüßen\nKanzlei Beispiel (erfunden)"),
        102: mail("Kistenlager Nord <info@kistenlager.example>", "Dach Lagerhalle undicht",
                  "Hallo,\nseit dem Sturm tropft es in der Lagerhalle Hafenkante 3 durch das Dach.\n"
                  "Bitte schicken Sie einen Dachdecker.\nKistenlager Nord (erfunden)"),
        103: mail("Sonnenstrom Vertrieb <vertrieb@sonne.example>", "Ihr Angebot für eine Solaranlage",
                  "Jetzt Förderung sichern ..."),
        104: mail("Möbelhaus <news@moebel.example>", "Nur heute: 30 % auf alles", "..."),
    }, password="demo-passwort")
