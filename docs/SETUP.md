# Setting up a Claude workspace for this project

This project is designed to run in **Claude Code on the web** (claude.ai/code). Each session is a fresh cloud container that clones this repository. The repository, its `CLAUDE.md`, the reports and the saved data are what carry the work from one session to the next.

## 1. Repository

- GitHub: `khalilvandian/Stock-analysis`.
- The default branch is `main`. New sessions start from it, so they already have everything. The nightly analysis commits nothing: it works through the application ([`APPLICATION.md`](APPLICATION.md)).

## 2. Cloud environment

Use the existing **Market analysis** environment, or create a new one. To edit it, open the cloud environment menu in the session's title bar and choose **Edit**.

### Two environments

- **Babak's** (for sessions working with Babak): the full key, so everything is open.
- **The nightly routine's** (for the session Airflow starts, [`ANALYSIS_RUN.md`](ANALYSIS_RUN.md)):
  the same settings with the nightly key, which opens the application's operations only.

### Environment variables

```
SEC_USER_AGENT=stock-analysis <your contact email>
STOCK_API_URL=https://stock-api-bk.azurewebsites.net
```

- `SEC_USER_AGENT` is recommended. The SEC asks automated clients to identify themselves. Without it, the code sends a generic name.
- `STOCK_API_URL` makes `stock_analysis.data` and the application's client go through the web API (a cloud session can't reach PostgreSQL).
- The email is sent by the report job on Azure, so no session needs the Brevo settings.
- Never paste keys into the chat or commit them.

### Network secret: the API key

Under *Network secrets*, add a header for the host `stock-api-bk.azurewebsites.net`: name
`X-API-Key`, value `STOCK_API_KEY` from `.env` in Babak's environment, `NIGHTLY_API_KEY` in
the nightly routine's. The network adds it to every request to that host, so the key never
appears in the session.

### Network access

The sessions need these hosts:

```
stock-api-bk.azurewebsites.net
pypi.org
files.pythonhosted.org
```

The market data sources (Yahoo, SEC, TradingView, the ECB) are needed only by the ingest job,
which runs on Azure. Web search, for the analyses' news, needs no setting.

If the environment uses a limited network level, add them under **Allowed domains** and keep **Allow package managers** ticked, or choose a broader level.

Steps: https://code.claude.com/docs/en/cloud-environments#network-access

### Setup script

No setup script is needed. The repository's SessionStart hook (`.claude/hooks/session-start.sh`) runs `uv sync` when a cloud session starts. PDFs are rendered by the report job; to render one in a session, Chrome or Chromium is needed (`CHROME_PATH`, or the browser found on the path; the cloud image has Chromium).

## 3. Starting a session

1. Go to claude.ai/code and start a new session.
2. Pick the repository `khalilvandian/Stock-analysis` and the **Market analysis** environment.
3. Claude reads `CLAUDE.md` automatically.

A good first message:

> Read README.md, CLAUDE.md and reports/README.md. Check how fresh the database is, run the absolute-values screen for the watch list, and tell me what changed since the last reports.

Refreshing the data takes about 2 minutes. The first SEC download is about 250 MB, cached in `.cache/sec/`.

## 4. A Claude chat Project (optional)

A Project in the Claude chat app is useful for discussion, and for keeping the reports at hand as reference. It cannot run the scripts or refresh data; use Claude Code sessions for that.

1. Create a project named "Stock Analysis".
2. Add as project knowledge:
   - `README.md`
   - `CLAUDE.md`
   - `reports/README.md` and the reports you want
   - `config/absolute_values.toml`

   Add them via the GitHub integration if it's available, or by uploading the files.
3. Paste these project instructions:

> This project analyses listed companies, starting with the US utilities sector, using the code in github.com/khalilvandian/Stock-analysis. Always start with absolute values and their history (price, market value, DCF fair value, debt total/net/short/long, cash, revenue, EBITDA, net income, EPS, operating cash flow, capex, free cash flow) before ratios, scores or summaries. Prefer medians over averages for growth. Weight debt health most (cash vs short-term debt, cash vs long-term debt, net debt/EBITDA, interest cover), then profitability and cash, then cheapness. State the data date and the caveats. Nothing is investment advice.

## 5. Connected tools

- **GitHub:** must stay connected so sessions can push. If a push is refused, reconnect at https://claude.ai/connect-github.
- **Web search:** built into Claude. It's used for company guidance and deal research.
- **Artifacts:** used to publish the dashboards. Republishing an existing page keeps its link only when done from the session that published it, or by passing the page's URL.

## 6. Security notes

- The FMP key pasted into the original chat should be revoked in the FMP account (FMP is no longer used).
- An early commit of `analysis/history.py` included the owner's email address as the SEC contact. The current code reads it from `SEC_USER_AGENT` instead, but the old value remains in git history. Rewriting history can remove it if needed.

## Database access from cloud sessions

Cloud sessions can't connect to PostgreSQL (their network only carries web traffic), so they use
the web API `stock-api-bk` (docs/DATABASE.md, "The web API"); `Data.open()` switches to it on
its own. Per cloud environment, once:

1. **Environment variable** (*Edit* → *Environment variables*):
   `STOCK_API_URL=https://stock-api-bk.azurewebsites.net`
2. **Network secret** (*Edit* → *Network secrets* → *Add secret*): allowed website
   `stock-api-bk.azurewebsites.net`, header `X-API-Key`, no prefix, value `STOCK_API_KEY` from
   `.env` on Babak's PC (also in the gitignored `.env.cloud`). The proxy attaches it outside the
   session, so the key is never visible there. No database passwords go into the environment.
3. **Test** in a new session:
   `uv run python -c "from stock_analysis.data import Data; print(Data.open().status())"`
   prints the schema version and company count; a `401` means the secret is missing or on
   another environment.
