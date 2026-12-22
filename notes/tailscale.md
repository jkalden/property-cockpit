# Zugriff vom iPhone über Tailscale (Freigabe F6)

Konto, Installation und alle Bedingungen erledigst du selbst. Claude legt kein Konto an und akzeptiert nichts.
Quellen: tailscale.com/kb/1312/serve, /kb/1242/tailscale-serve, /kb/1153/enabling-https (gelesen am 02.12.2026).

## Was dabei herauskommt

- Das Cockpit lauscht weiter nur auf 127.0.0.1:8040. Tailscale Serve reicht es als
  `https://<pc-name>.<tailnet>.ts.net` an Geräte in deinem Tailnet weiter, mit gültigem Zertifikat.
- Aus dem Internet ist nichts erreichbar; kein Port am Router wird geöffnet.
- Zusätzlich zur Passphrase lässt das Cockpit nur Anfragen herein, für die Tailscale deinen Login bestätigt
  (Header `Tailscale-User-Login`, den Serve selbst setzt und fremde Kopien davon entfernt). Das gilt auch am PC
  selbst: Ist der Login-Schutz an, öffnest du das Cockpit auch dort über die `ts.net`-Adresse, nicht über
  `127.0.0.1`. Grund: Hinter Serve kommt jede Anfrage von 127.0.0.1, und den Host-Namen wählt der Absender selbst,
  daran lässt sich „lokal“ also nicht sicher erkennen.

## Schritte

1. Tailscale für Windows von tailscale.com installieren und mit deinem Konto anmelden.
2. Tailscale-App auf dem iPhone installieren, mit demselben Konto anmelden.
3. Im Admin-Bereich (login.tailscale.com) unter **DNS**: MagicDNS einschalten, dann **Enable HTTPS**.
   Dabei bestätigst du, dass Gerätenamen in einem öffentlichen Zertifikatsprotokoll erscheinen. Das ist der Preis
   für ein gültiges HTTPS-Zertifikat. Wähle den Gerätenamen des PCs deshalb neutral, ohne Namen oder Firma.
4. In einer PowerShell auf dem PC:

   ```powershell
   tailscale serve --bg 8040
   ```

   Beim ersten Mal führt Tailscale durch eine Zustimmung im Browser. `--bg` hält die Freigabe dauerhaft, auch
   über Neustarts.
5. Prüfen:

   ```powershell
   tailscale serve status
   ```

   ```powershell
   tailscale funnel status
   ```

   Serve zeigt die `https://…ts.net`-Adresse. **Funnel muss leer sein.** Funnel würde das Cockpit ins
   offene Internet stellen. Falls dort etwas steht: `tailscale funnel reset`.
6. In der eigenen `cockpit.env` (Vorlage: `deploy/cockpit.env.example`) eintragen:

   ```
   COCKPIT_ALLOWED_HOSTS=<pc-name>.<tailnet>.ts.net
   COCKPIT_SECURE_COOKIE=1
   COCKPIT_TAILSCALE_LOGIN=<dein Tailscale-Login>
   ```

   und das Cockpit neu starten (`scripts/start-cockpit.ps1`).

## Prüfschritt Meilenstein 5

- iPhone im Mobilfunknetz, Tailscale an: `https://<pc-name>.<tailnet>.ts.net` öffnet die Anmeldung.
- Tailscale aus: die Adresse ist nicht erreichbar.
- Am PC öffnet `https://<pc-name>.<tailnet>.ts.net` die Anmeldung; `http://127.0.0.1:8040` antwortet mit 403,
  solange `COCKPIT_TAILSCALE_LOGIN` gesetzt ist.
- Heute, Mieten, Kalender, Prüfliste und Mehr sind am iPhone mit einer Hand bedienbar.

## Abschalten

```powershell
tailscale serve reset
```
