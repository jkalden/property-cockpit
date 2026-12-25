# property-cockpit

A private web app for a family that lets out a few properties. It shows what came in, what is missing, what is due and
what to do next: rents against the bank statement, receipts, deadlines, VAT returns and the worksheets for the annual
tax returns.

It only proposes. Nothing is booked until the owner confirms it, and the app never pays, files or mails anything. Two
optional parts send data out once the owner has switched them on: inbox documents, and questions with the data needed to
answer them, go to the Anthropic API, and a daily summary (counts only) goes to Telegram through n8n.

Letters and receipts are read by Claude models (Haiku first, then Sonnet and Opus); code checks what they quote, and
the result is [measured](#measuring-the-inbox) on invented documents. Stack: Python, FastAPI, Jinja2 without
JavaScript, SQLite with SQLCipher, the Anthropic API, FinTS, IMAP and n8n. Built with Claude Code.

The interface and the docs are in German, because the tax forms and deadlines are German. All data in this repository
is invented: the family, the tenants, the documents, the bank statements.

## Try it

Needs Python 3.12 or newer.

```
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -e ".[test]"
python -m cockpit demo            # invented family, prints a one-time passphrase; http://127.0.0.1:8041
python -m pytest -q               # no network, no API key
```

The demo needs no account and no API key, and never opens a network connection.

| Today | Rent control | Overview |
|---|---|---|
| [![Start page with due dates, missing rents and open questions](docs/screenshots/today.png)](docs/screenshots/today.png) | [![Payments matched to leases, each waiting for confirmation](docs/screenshots/rent-control.png)](docs/screenshots/rent-control.png) | [![Rent received per month and key figures per property](docs/screenshots/overview.png)](docs/screenshots/overview.png) |
| What is due, which rents are missing, what waits for a decision. The red box is expected: the demo has no scheduler, so its recurring runs count as overdue | A payment is proposed only for a known payer and the exact amount, with the reason | Rents from confirmed payments only (here after confirming the proposals); property values are the owner's own entries |

## What it does

Everything below is built and tested, most of it only with invented data so far; the move to a server is prepared, not
done.

| Area | What it does |
|---|---|
| Foundation | Encrypted database (SQLCipher), secrets in the OS keyring, append-only audit log, login with lockout, encrypted backups with a restore drill |
| Master data | Legal entities, properties, units, dated holdings with computed shares, VAT option per unit, tax and bank accounts, parties, open questions; "unknown" is a valid value everywhere |
| Leases | Leases with dated terms; values taken over read-only, with quote, page and file hash, from [lease-desk](https://github.com/jkalden/lease-desk), my tool that reads lease PDFs |
| Deadlines | VAT returns, annual returns, disclosure, lease dates; holiday shift for three states (Hamburg, Lower Saxony, Schleswig-Holstein); tasks, appointments, calendar subscription |
| Rent control | Target per lease and month, CSV import with a column mapping per account, proposals only for a known payer and the exact amount, owner confirms |
| Phone | Layout for small screens, no JavaScript; access through a VPN (Tailscale Serve) with HTTPS |
| Inbox | Photos, scans, PDFs and notes; rules, then model tiers without tools; the model quotes, code finds the quote in the text and reads amounts and dates itself (for photos and scans: in the model's transcription); cards the owner accepts or discards |
| Mail | IMAP read-only; unknown senders as a header line only until the owner allows them; reply drafts as text |
| Bank | FinTS read-only (balances and transactions), TAN approval in the app, 90-day reminder |
| Books and VAT | Bookings from confirmed rent and receipts; VAT pre-return drafts with the derivation of every figure, a sheet to type into the tax portal |
| Annual returns | Worksheets for the annual VAT return, the rental income form and the partnership return, line by line with the bookings behind each; the owner's answers where a tax judgment is needed; split to partners; export package for the tax adviser |
| Overview | Figures per property with caveats, rent inflow chart, gross yield on the owner's own valuation, maintenance per m², lease terms and next rent change, measures with linked receipts, people side by side |
| Ask Claude | Questions in plain words, answered by a model with six read-only tools on a read-only database; every number in the answer must appear in a tool result or in the question, otherwise the answer becomes "not in the data"; so far tested with a scripted model only |
| Market | Market figures only from allowed sources with licence note; own rent against market ranges; an n8n check run delivers raw answers the app parses and checks |
| Runs | n8n as the clock for every recurring run, signed hooks, a warning when a run is overdue, every run startable by hand |
| Server | Prepared: Debian, Tailscale only, LUKS volume unlocked by hand, secrets as systemd credentials, rollout of a commit over SSH |

How it is built and why: [docs/index.md](docs/index.md) (in German). Rules for the docs:
[docs/CLAUDE.md](docs/CLAUDE.md).

## Measuring the inbox

Thirty invented documents (photos, scans, PDFs, notes, one prompt injection) with their correct values were written
and locked by hash before the first line of processing code ([eval/goldset](eval/goldset)). Development happened in a
private repository, so this order is not visible in the public history. Scoring is deterministic: amounts as numbers,
dates as dates; no model grades a model. The table is generated from the result files
(`python -m eval.readme_tabelle`), and a test fails when it differs from them.

<!-- eval:start -->
| Run | Documents | Fields right / missing / wrong | Field accuracy | To review | Decided by | Cost per document |
|---|---|---|---|---|---|---|
| 2026-12-02 oracle (perfect answers; measures the code's checks, not a model), split all, goldset d37bbd7409ca | 30 | 268 / 2 / 0 of 270 | 99.3% | 10% | haiku 27, review list 2, rule 1 | 0.00000 USD |
| 2026-12-22 record (live Anthropic API), split test, goldset d37bbd7409ca | 22 | 187 / 3 / 8 of 198 | 94.4% | 14% | haiku 11, opus 3, review list 2, rule 1, sonnet 5 | 0.01038 USD |
<!-- eval:end -->

"Missing" means the card left a field empty that has a value in the document, the safe kind of error; "wrong" means a
different value, or a value where none belongs. "Decided by" names the model tier whose proposal passed the checks,
"review list" when none did, and "rule" when code decided without a model.

The oracle run gives perfect model answers and so shows what the code's checks keep or discard. The live run asks the
real models, on the 22 documents of the test split only. It is a single run, reported as it came out:

- 14 of 22 documents came out with every field right. All amounts and VAT lines were right.
- The 8 wrong values sit in 7 documents. Three wrong senders (two with a letter marked as illegible, one craftsman
  taken for the sender), two properties guessed from a street or account name, a cash-discount date taken as the due
  date, an appointment date taken as the document date, and one letter that went to review instead of becoming a task.
- On 6 of these 7 documents the checks in the code raised no problem. That is why the owner confirms every card.
- The run cost 0.23 USD. Nearly all of it went to reading photos and scans and to the few documents that needed the
  larger models.

The model answers are stored in [eval/recordings](eval/recordings); `python -m eval.run_inbox --llm replay` scores them
again without a key and without cost, and prints the same figures as the live run above.

## Real data

Real data lives in a folder outside every git repository, ideally on an encrypted drive. The app checks this on
every command and refuses otherwise.

```
python -m cockpit init-data X:\path\to\data          # creates the folder and an encrypted database
$env:COCKPIT_DATA_DIR = "X:\path\to\data"
python -m cockpit set-passphrase                     # the web login
python -m cockpit set-secret backup_passphrase       # keep a paper copy
python -m cockpit check
python -m cockpit serve                              # http://127.0.0.1:8040
python -m cockpit backup --to Y:\backups
python -m cockpit restore Y:\backups\cockpit-....pcb X:\path\to\empty-folder
```

Optional parts, each switched on separately: `ki-freigabe` (inbox proposals by the Anthropic API), `mail-einrichten`
(IMAP), `bank-einrichten` (FinTS), n8n for the schedule ([deploy/n8n](deploy/n8n/README.md)), a server
([deploy/server](deploy/server/README.md)). All commands:
[docs/pages/referenz/befehle.md](docs/pages/referenz/befehle.md).

- The database is encrypted with SQLCipher. Its key is 32 random bytes in the OS keyring (Windows Credential
  Manager; macOS is untested, Linux needs the server setup), one entry per data folder; nobody types or sees it.
- Secrets are read from `COCKPIT_<NAME>`, `COCKPIT_<NAME>_FILE` or the keyring, never from the repository.
- A backup is one AES-256-GCM encrypted file. It holds the database with its key, the documents and the web login, so
  the backup passphrase alone restores them; `restore` checks every hash and the database's integrity. Bank PIN, mail
  password and API keys are not in it and have to be entered again.
- The app listens on 127.0.0.1 only. A browser on another device reaches it through a VPN; requests for unknown host
  names get 421, and every POST must carry an `Origin` of an allowed host, except the hooks for n8n, which are signed.
- Mail and bank are read-only by construction, and tests check the source for writing or sending calls. Models that
  read documents get no tools; the question feature gets read-only tools on a read-only connection.

## Limits

- **Small measurement:** one live run on 22 invented documents (see above). Real post will look different, and wrong
  values can pass the checks unnoticed.
- **Personal data:** with the AI switched on, letters and receipts go to the Anthropic API, and so do the tenants'
  names and booking lines a question needs. Passwords, PINs and TANs are blacked out in text, not in images. Whether
  that is allowed for your data is yours to check.
- **Photos and scans always reach a model**, because it has to read them first. The rule that withholds documents
  addressing an AI system works on the text, so for an image it applies only after the transcription.
- **"Ask Claude" has not answered a real question yet.** Its number check compares digits only: it accepts a number that
  stood in the question, and it cannot tell whether a number is attached to the right thing.
- **Not proven in daily use:** the acceptance runs with real data (bank login, mailbox, a VAT return next to the
  hand-made one) are still open.
- **No tax advice.** The worksheets show how each figure comes about; the owner checks them and files them by hand.
  There is no XML export for the tax portal: the format description is not public, and the app does not guess it.
- **Tax forms by year:** the VAT pre-return for 2026, the annual VAT return for 2025 and 2026, the rental income form
  and the partnership return for 2025. For any other year the app makes no draft, so from January 2027 the pre-return
  needs the new form first.
- **The demo runs without a model.** Its mails from known senders, and anything you upload, become review cards marked
  "KI ist aus" (AI is off) for the owner to fill in.
- German tax law only, one user, no roles.
- Official statistics from Destatis are stored as raw answers until a parser is built from a real one.
- The server setup has not run on a server; the watchdog has not had to report a real outage yet.

## License

MIT
