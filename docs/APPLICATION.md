# The application

Issue #60. The application is the set of named operations under `/app` on the web API
(`stock-api-bk`, [`api/operations.py`](../api/operations.py)). Claude works on the analyses,
the watch list and the standing guide through them. Every call is checked and logged, and a
refusal says exactly what is wrong.

The session that Airflow starts every night ([`ANALYSIS_RUN.md`](ANALYSIS_RUN.md)) has
**only** these operations. It doesn't commit, push, build PDFs, send email, or read or write
the database any other way. Babak, Claude working with Babak, the scripts and the site also
use them, and they keep the general routes as well (`/query`, `/execute`, the database).
The rule is "no ability taken away": each thing the old evening session did by hand is now an
operation. What needs no judgement (rendering, checking, emailing, publishing) is done by
Airflow after Claude submits ([`ORCHESTRATION.md`](ORCHESTRATION.md)).

## Who calls, with which key

| Key (header `X-API-Key`) | Logged as | Who | What it opens |
|---|---|---|---|
| `STOCK_API_KEY` | `scripts` | Babak, Claude working with Babak, the scripts, the site's workflow | Every operation, plus the general routes in `api/app.py` (`/query`, `/execute`) |
| `NIGHTLY_API_KEY` | `nightly` | The Claude session Airflow starts | Every operation except the recipients (403). The general routes answer 403 |

- The keys are App Service settings on `stock-api-bk` and lines in `.env` (never committed).
- In Claude's cloud sessions the key comes from the environment's network settings, not from
  a file: a secret header `X-API-Key` for the host `stock-api-bk.azurewebsites.net`. Babak's own
  environment ("Stock Analysis") sends the full key. The nightly routine's environment sends the
  nightly key.
- A missing or wrong key is refused with 401. `/health` and `/quotes` need no key.

## The client

`claude/client.py`, run as `uv run python -m claude app COMMAND`. Each command is one
operation, and every answer is JSON. A refusal prints the reasons and exits with 1.

| Command | Operation | What it does |
|---|---|---|
| `run [RUN_KEY]` | `GET /app/runs/{run_key}` (no key: `/app/runs/current`) | A run: its trading day, subjects, the sections each one needs, what is saved and what is missing |
| `numbers market\|SYMBOL` | `GET /app/numbers/{subject}` | The numbers the nightly analyses stored (`out_market_numbers`, `out_stock_numbers`) |
| `analyses SUBJECT [--limit N]` | `GET /app/analyses/{subject}` | Earlier analyses, newest first (at most 50) |
| `save RUN_KEY SUBJECT FILE.json` | `PUT /app/runs/{run_key}/analyses/{subject}` | Save one subject's analysis |
| `submit RUN_KEY [--note TEXT]` | `POST /app/runs/{run_key}/submit` | Hand the run over to Airflow |
| `request analysis\|recompute [SUBJECT ...] --reason TEXT` | `POST /app/requests` | Ask for an extra run |
| `watchlist` | `GET /app/watchlist` | The list, in order, with peers, target P/E, stakes and stored EPS overrides |
| `watchlist-history [SYMBOL]` | `GET /app/watchlist/history` | Every change: who, when, why, before and after |
| `watchlist-set SYMBOL --reason TEXT [...]` | `PUT /app/watchlist/{symbol}` | Add a stock or change it (`--peers`, `--target-pe X` or `--no-target`, `--target-note`, `--stakes`) |
| `watchlist-remove SYMBOL --reason TEXT` | `DELETE /app/watchlist/{symbol}` | Remove a stock |
| `watchlist-undo CHANGE_ID --reason TEXT` | `POST /app/watchlist/undo/{change_id}` | Put a stock back as it was before a change |
| `recipients` | `GET /app/recipients` | Who gets the reports by email (not the nightly key) |
| `recipient-add EMAIL --reason TEXT [--name NAME]` | `PUT /app/recipients` | Add someone, or give them a name |
| `recipient-remove EMAIL --reason TEXT` | `DELETE /app/recipients` | Remove someone |
| `guide` | `GET /app/guide` | The standing guide: what every run must know |
| `guide-set FILE.md --reason TEXT` | `PUT /app/guide` | A new version of the guide |
| `query "SELECT ..."` | `POST /app/query` | One read-only query |

Settings: `STOCK_API_URL` (default: the deployed API) and `STOCK_API_KEY` from `.env`; in a
cloud session the network adds the key. Airflow's run keys contain `:` and `+`; the client
URL-encodes them. In Python: `from claude.client import App` (`App().run(key)` and so on).

## Analysis runs

Airflow opens a run (`out_analysis_run`) before it starts Claude: the run key (Airflow's run
id), the trading day, and the subjects in order: `market`, each watch-list stock, `summaries`.
An extra run can have fewer subjects. Claude saves one analysis per subject and then submits.

**Saving** (`save`) takes a JSON file:

```json
{"reviewed": "2026-12-12",
 "sections": {"Verdict": "...", "Today": "...", "...": "..."},
 "corrections": [{"reported": "2026-10-28", "eps": 2.87, "reason": "...", "source": "https://..."}]}
```

It is refused (422, with every problem listed) unless:

- the subject belongs to the run, and the run isn't submitted (409 once it is);
- the sections are exactly the subject's, none empty, none over 20,000 characters:

  | Subject | Sections |
  |---|---|
  | a stock | Verdict, Today, Summary, Business, Risks, News, What to watch |
  | `market` | Verdict, Summary, What happened, Why it happened, What it means, Stocks to look at, What to watch, Sources |
  | `summaries` | Verdict, Analysis |

- `reviewed` (the day of the run, Italy time) lies between the trading day and tomorrow (UTC);
- the text passes the content checks of `stock_analysis.notes_check`: News items dated
  (`- YYYY-MM-DD:`), newest first, at most 10, each one from 19 November 2026 on with a source
  link; every What to watch
  item with a coming date or "(ongoing)"; no past date described as coming; the market's
  Sources with at least 3 links;
- corrections only for a stock, one per report date, each with a number, a reason and a source.

Saving the same subject again replaces it until the run is submitted. **Submitting** is
refused (409) while a subject is missing; a second submit changes nothing.

**EPS corrections** are Claude's view of a quarter's one-off (a tax release, a stake
revaluation). They are kept with the analysis, shown in the report next to the stored figures
(adjusted EPS, P/E and entry price with the corrections, labelled as Claude's), and carried
by the next run. The stored figures never change. The overrides entered before issue #60 stay
in `user_eps_override` and are part of the stored numbers.

**Extra runs** (`request`): `analysis` analyses again with the numbers stored; `recompute`
first runs the nightly analyses again (`db nightly`). Subjects must be on the watch list, or
be `market` or `summaries`; none means all. Airflow's `stock_analysis` DAG takes the oldest
waiting request every 15 minutes; the audit fails when one waited more than an hour
(`[analysis]` in `config/pipeline.toml`).

## The watch list

The database is the only copy (`user_watchlist`, `user_watchlist_peer`, `user_eps_override`;
`stock_analysis.watchlist.load` reads it). Changes go through the operations above, one at a
time (a database lock):

- `watchlist-set` adds a stock at the end, or changes it; a field left out keeps its value.
  Refused unless the symbol looks like one, there are 1 to 25 peers, none repeated and none the
  stock itself, the target P/E is between 1 and 200 (or none: Babak prefers no targets, so a
  stock without one is compared with its own history), and the stakes per share are 0 or more.
  A change that changes nothing isn't recorded.
- A stock not in the database yet gets a warning: the next ingest fetches it, and it gets its
  first analysis once its numbers exist.
- Every change is kept in `user_watchlist_change` (who, when, the action, the reason, the
  settings before and after). `watchlist-undo` puts back the settings from before a change.
  It is refused when the stock changed again later: undo the newest change first.

## Who gets the report email

`user_report_recipient`: one email per person, so nobody sees the others' addresses. At most
20 (Brevo's free plan allows 300 emails a day, alerts included). A removed person stays in the
table, inactive. The last person can't be removed. Addresses go in through these operations
only, never into the repository, which is public. The nightly key can't read or change the
list (403), whatever a web page or a note asks. Changes are made when Babak asks.

## The standing guide

What every run must know: Babak's preferences, how each stock is valued, the mistakes made
before. It is kept in `out_note` under the subject `guide`, one row per version, and every
version is kept. A run reads all of it first and updates it when it learned something lasting.
A new version shorter than half the present one is refused (send the whole text); the same
text again changes nothing. The first version came from the old evening session's handover
(kept as the note `handover-guide`).

## Reads

`query` runs one `SELECT` or `WITH` statement as `stock_reader`, in a read-only transaction
with a 30-second limit, up to 5,000 rows by default. The SQL is logged.

## The log

Every call of an operation, refused or not, is a row in `ops_api_call`: when, the caller
(`scripts` or `nightly`), the method and path, the status, and a detail: the SQL of a query,
the reason for a guide or recipient change, or the refusal. For example, the night's calls:

```bash
uv run python -m claude app query "SELECT at, operation, status, detail FROM ops_api_call WHERE caller = 'nightly' ORDER BY at DESC LIMIT 50"
```

## Tables

Migration `016_application.sql` ([`DATABASE.md`](DATABASE.md)): `out_analysis_run`,
`out_analysis`, `user_report_recipient`, `out_report_email`, `user_watchlist_change`,
`ops_run_request`, `ops_api_call`.

## Changing it

- An operation goes in `api/operations.py`, its command in `claude/client.py`, its test in
  `tests/test_db.py` (the `test_app_*` tests run the API against the local test database).
- `api/` deploys as a folder on its own: `deploy.yml` copies `notes_check.py` next to
  `operations.py`, so the checks are the same ones the tests run.
- Merging to `main` deploys it. A new key or setting is an App Service setting on
  `stock-api-bk`.
