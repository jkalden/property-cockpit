# n8n for the cockpit

n8n is the clock and the courier: it triggers the app's runs (`cockpit/jobs.py`), fetches public market statistics
for the app to check (`cockpit/markt.py`), picks up the daily summary, and watches that the app answers. It holds no
bank, mail or tax credential. If n8n stops, the app warns (start page, review list, `/markt`), and every run can be
started by hand on "Betrieb".

## What n8n knows

| n8n credential | type | holds | can do |
|---|---|---|---|
| Cockpit Webhook | Crypto (`hmacSecret`) | the cockpit's `webhook_secret` | start the runs in `jobs.JOBS`, deliver market answers the app checks against its catalog, fetch the daily summary (counts only) |
| GENESIS Token | Header Auth (`username` = token) | the owner's personal GENESIS token | read public Destatis tables |
| Cockpit Telegram | Telegram API | the token of the owner's own bot | write to the owner's chat; whoever has the token can also read what was written to the bot |

Environment access in expressions stays blocked (`N8N_BLOCK_ENV_ACCESS_IN_NODE=true`, the default since n8n 2.0):
unblocking it would show every variable of the n8n container, including `N8N_ENCRYPTION_KEY`, to every workflow.

## The calls

    POST {APP}/api/hooks/job/<name>              signs "<ts>.<name>"
    POST {APP}/api/hooks/markt/<series>          signs "<ts>.markt.<series>.<hex SHA-256 of the raw answer>"
         body {"inhalt": "<raw answer of the source>"}
    POST {APP}/api/hooks/tagesuebersicht         signs "<ts>.tagesuebersicht", answers {"text": ...}
    headers: X-Cockpit-Timestamp: <unix seconds>, X-Cockpit-Signature: sha256=<hex HMAC-SHA256>

The app refuses a timestamp older than 5 minutes, a wrong signature and a replayed one. It accepts the host name
`host.docker.internal` for these paths only when it is listed in `COCKPIT_WEBHOOK_HOSTS`.

## Workflows (`workflows/`, generated)

`python deploy/n8n/workflows_bauen.py` writes them; `tests/test_n8n_workflows.py` checks they are current and in step
with the app. Edit the generator, not the JSON.

| file | schedule | does |
|---|---|---|
| `ablauf-fristen.json` … `ablauf-bank.json` | as in `jobs.JOBS` | triggers one run |
| `markt-pruefung.json` | every 14 days, 06:15 | per catalog series: fetch, hash, sign, deliver |
| `tagesuebersicht.json` | daily 07:00 | fetches the summary (counts only) and sends it to the owner's Telegram chat |
| `waechter.json` | hourly | GET `/healthz`; one Telegram message when the app stops answering, one when it is back |

The app URL in the files is `http://host.docker.internal:8040`; change `APP` in the generator for another host.

## Telegram (outgoing only)

The bot sends counts and "app does not answer / is back", never names, amounts or documents: bot chats are not
end-to-end encrypted. No workflow reads messages sent to the bot, so it takes no commands; approvals stay in the
cockpit. n8n runs on the same computer as the app: when that is off, neither message comes. Silence is not an all-clear.

1. In Telegram, write `/newbot` to `@BotFather`; it returns the token. Send your new bot any message.
2. In n8n create the credential "Cockpit Telegram" (Telegram API) with the token.
3. Find your chat id in PowerShell (the token is asked for and does not end up in the history):

       $t = [pscredential]::new('x', (Read-Host -AsSecureString 'Token')).GetNetworkCredential().Password
       (Invoke-RestMethod "https://api.telegram.org/bot$t/getUpdates").result.message.chat.id | Select-Object -Unique

4. After importing `tagesuebersicht.json` and `waechter.json`, pick the credential and enter the chat id in both
   Telegram nodes. Run the summary once by hand. The watchdog remembers its last state only once it is published.

If the token leaks: `/revoke` at `@BotFather`, then enter the new one in n8n.

## Setting it up (after the owner's OK)

1. `python -m cockpit set-secret webhook_secret` – a long random value.
2. Start the app with `COCKPIT_WEBHOOK_HOSTS=host.docker.internal`.
3. `deploy/n8n/.env` from `.env.example`; `docker compose -f deploy/n8n/docker-compose.yml --env-file deploy/n8n/.env up -d`;
   open http://127.0.0.1:5690 and create the owner account there (the owner does this himself).
4. In n8n create the credentials "Cockpit Webhook" (Crypto, Hmac Secret = the webhook secret) and, with a GENESIS
   account, "GENESIS Token" (Header Auth, Name `username`, Value = the token).
5. Import the files from `workflows/`, pick the credential in every Crypto and GENESIS node, run each once by hand,
   then publish.
6. Check: the runs show "von n8n zuletzt" on "Betrieb"; `/markt` lists the deliveries; stop n8n for a day and the
   warning appears.

## Checked on the desktop (03.12.2026)

- n8n 3.4.3 and the runner started; the editor answers on http://127.0.0.1:5690, `/healthz` says ok.
- From inside the n8n container, `http://host.docker.internal:8040` reaches the app although it listens on
  127.0.0.1 only (Docker Desktop, Windows): `/healthz` and `/api/hooks/job/fristen` answered (the hook with 404 as long
  as no webhook secret is set). The app accepts that host name for the hooks and `/healthz` only, when it is listed in
  `COCKPIT_WEBHOOK_HOSTS`.

## Checked on the desktop (23.12.2026)

- `tagesuebersicht.json` and `waechter.json` imported into n8n 3.4.3 and published; the summary fetched with a signed
  call and delivered through Telegram.
- `ablauf-fristen.json` and `ablauf-backup.json` imported, run once by hand and published; the backup run wrote a new file.

## Still to verify

- The import and a run of the other workflows (inbox, mail, bank, market), the form body of the GENESIS request and the token in the `username`
  header: checked against the n8n source and the GENESIS manual, not yet against a running instance.
- A watchdog message for a real outage; so far only the logic is tested.
- GENESIS answers: the app keeps them as files (`markt-roh/` in the data folder) until a parser is built from a real
  answer. No GENESIS value is shown before that.
