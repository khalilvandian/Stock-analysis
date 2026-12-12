# Components and entities

What the project works with: its data sources, the things it defines (absolute values,
metrics, the watch list, Lynch categories, screener types), what it produces (reports,
dated analyses, the site, the email) and the formats of its main files.

## Data sources

All sources in use are free and need no key. Only the ingest job calls them
([`INGEST.md`](INGEST.md)); the analyses read what it stored in the database. Each one's
limits and fallbacks are listed so a gap in one can be traced.

| Source | Access | What it gives | Used by | Limits | Fallback |
|---|---|---|---|---|---|
| **Yahoo Finance** (`yfinance`) | No key. Hosts `query1/query2.finance.yahoo.com`, `fc.yahoo.com` (cookie) | Daily prices (split-adjusted) with dividends and splits, statements (about 4 annual years and 5-6 quarters), earnings dates with **reported (adjusted) quarterly EPS** and estimates, the market report's indices, ETFs, rates, commodities and FX pairs | The ingest (`yahoo_prices`, `yahoo_statements`, `yahoo_earnings`, `yahoo_market`) | Unofficial: fields and the cookie/crumb handshake change; rate limits under heavy use; GAAP EBITDA and EPS include one-offs; capex can include stakes (BSX's MiRus) | SEC first for fundamentals; a failed task is retried on a later run |
| **SEC EDGAR** | No key; send `SEC_USER_AGENT`. Hosts `www.sec.gov`, `data.sec.gov` | `company_tickers.json` (ticker to CIK); **company facts** (every XBRL fact a company filed, back to 2016 here); full filings (edgartools); the bulk Financial Statement Data Sets | The ingest (`sec_tickers`, `sec_companyfacts`, `sec_xbrl`, `db import`) | US-GAAP tags only (a 20-F filer reporting in IFRS gets Yahoo's figures); tag choice varies by company (`config/db_items.toml`); values keep the share basis of the filing (the build records the split factor) | Yahoo statements fill gaps; every value records its `source` |
| **TradingView screener** | No key. `POST scanner.tradingview.com/<market>/scan` | Every listed company per market: current fundamentals, ratios, Piotroski and Altman scores, up to 20 years of yearly EPS, revenue, EBITDA and dividends (`*_fy_h`), technicals (SMA50, SMA200, RSI, 52-week range, technical rating), index membership (`indexes`) | The ingest (`tradingview`: the index members; `tradingview_watchlist`: the watch list's symbols outside the index), with every screener field (`tradingview.SCREENER_FIELDS`) kept in `raw_tv_constituent.extra_json`; also forward EPS, 1-year beta, analysts' average target and rating for the rows | Unofficial interface; field names can change (note the `ebitda_interst_cover_ttm` spelling); market values and statements in the company's own currency, prices in the trading currency (London in pence); sectors are TradingView's 20, not GICS; a delisted ticker is simply absent | The core values fill debt, cash, EBITDA, interest and cash-flow gaps; each fill is named in `filled` |
| **ECB** | No key. `data-api.ecb.europa.eu` | Daily euro reference rates, turned into US dollars per unit, plus GBX | The ingest (`ecb_rates`, `raw_ecb_rate`); read by `stocks.fx_rates` | About 30 currencies; a company whose statement or trading currency the ECB doesn't publish is dropped from the screener | None (such companies are left out) |
| **Web search** | Built into Claude | Guidance, deal terms, news for the analyses | Claude, during analyses and the nightly analysis run | Not reproducible by a script | Filings on SEC EDGAR |

## Absolute values

Screened first for every company, before any ratio or score (`config/absolute_values.toml`).

| Group | Value | Column | Unit | Yearly history column |
|---|---|---|---|---|
| Price and value | Share price | `price` | $ | `price` |
| | Market value | `market_cap` | $bn | `market_cap` |
| | DCF fair value | `dcf_fair_value` | $ | none (today only) |
| | Cash flow before growth (DCF base) | `fcff_before_growth` | $bn | `fcff_before_growth` |
| Debt and cash | Total debt | `total_debt` | $bn | `total_debt` |
| | Net debt | `net_debt` | $bn | `net_debt` |
| | Short-term debt | `short_term_debt` | $bn | `short_term_debt` |
| | Long-term debt | `long_term_debt` | $bn | `long_term_debt` |
| | Cash | `cash` | $bn | `cash` |
| Earnings | Revenue (12m) | `revenue` | $bn | `revenue` |
| | EBITDA (12m) | `ebitda` | $bn | `ebitda` |
| | Net income (12m) | `net_income` | $bn | `net_income` |
| | EPS (12m) | `eps_ttm` | $ | `eps` |
| | Forward EPS | `eps_fwd` | $ | none (today only) |
| Cash flow | Operating cash flow | `operating_cf` | $bn | `operating_cf` |
| | Capex | `capex` | $bn | `capex` |
| | Free cash flow | `free_cf` | $bn | `free_cf` |

`column` must be a column of `stock_analysis.stocks.rows()` and `history` one of
`stocks.history()`; `tests/test_absolute.py` checks both. The
screener's own absolute-values table uses TradingView's fields in US dollars
(`stock_analysis.screener.common.ABSOLUTE`).

## Metrics dictionary

Every fundamental metric the project uses (81 at the time of writing) is defined once in
`config/metrics.toml`: id, name, group, unit, direction, period, definition, formula,
source column in each table (`sector`, `stage1`, `stage2`, `watchlist`), where it is used, a
worked example and its draft vector status (core, candidate, context, derived). The readable
version is [`METRICS.md`](METRICS.md), generated by
`uv run python -m claude metrics doc`. Named sets (`proposed`, `absolute_values`,
`strict_screen`, `weighted_screen`, `stage1`, `watchlist`) select metrics for a vector.
[`DECISIONS.md`](DECISIONS.md) records the open choices and the defaults taken.

## The watch list

The stocks analysed every night, kept in the database (`user_watchlist`,
`user_watchlist_peer`, `user_eps_override`) and changed only through the application
(`python -m claude app watchlist-set | watchlist-remove | watchlist-undo`,
[`APPLICATION.md`](APPLICATION.md)), which checks every change and keeps it with its reason.

| Field | Required | Meaning |
|---|---|---|
| `symbol` | Yes | Yahoo ticker |
| `position` | Set by the application | Order in the reports and the email |
| `peers` | 1 to 25 | Sector peers for the ratios and the strict and weighted screens in the PDF |
| `target_pe` | No | Entry multiple: entry price = `target_pe` x trailing 12-month adjusted EPS. Without one there is no entry price, and the P/E is compared with the stock's own history |
| `target_note` | No | Where the target comes from and whether Babak has confirmed it |
| `stakes_per_share` | No | After-tax value of equity stakes per share. The P/E becomes (price - stakes) / adjusted EPS and the entry price `target_pe` x EPS + stakes (report 17's core P/E ex-stakes) |
| EPS overrides (`user_eps_override`) | No | Corrections entered before issue #60: replace the adjusted EPS of the quarter reported that day. New one-offs are Claude's corrections in the analysis, shown in the report, never stored here |

Current stocks (December 2026): GOOGL (22x ex-stakes, report 17; stakes $14.93 a share
after tax: Anthropic, SpaceX and other stakes), UBER (20x) and CEG (17x, added 2026-11-23).
The targets are marked "not yet confirmed by Babak". GOOGL and UBER have EPS overrides that
take out equity-stake revaluations (and UBER's tax release). Earlier stocks (BSX, BKNG,
NFLX) keep their dated analyses and appear on the site as "off the list".

## Peter Lynch's categories

From *One Up on Wall Street* (1989), chapter 7. Stage 1 puts each company in one category,
testing in this order (thresholds from `[lynch]` in `config/screeners.toml`):

| Order | Category | Test |
|---|---|---|
| 1 | No profit (not a Lynch category) | No positive EPS in any of the last 5 fiscal years. Fails Stage 1. |
| 2 | Cyclical (by industry) | Industry in `cyclical_industries` (autos, airlines, steel, metals, chemicals, oil and gas, drilling, shipping, homebuilding, chip equipment, machinery, paper, building materials, hotels and cruise lines) |
| 3 | Turnaround | Loss now (12 months or latest fiscal year), or both the 12-month and latest-year EPS more than 50% below the best of the last 5 fiscal years |
| 4 | Cyclical (by history) | EPS fell more than 30% in 3 or more of the last 10 years, and median growth is under 20% |
| 5 | Asset play | Price below book value (positive book), or net cash above 30% of market value |
| 6 | Fast grower | Median yearly EPS growth over 5 years of 20% or more |
| 7 | Stalwart | 8% to 20% |
| 8 | Slow grower | Under 8% |
| | (blank) | Fewer than 3 yearly EPS changes: "incomplete", too little history |

## Screener types

Each company gets one screener type from its TradingView industry or sector
(`[types]` in `config/screeners.toml`). The type decides which rule set applies.

| Type | Who | Rules |
|---|---|---|
| `general` | Everyone not listed below | The rules of its Lynch category |
| `banks` | Major, regional and savings banks, financial conglomerates, investment banks and brokers | `[screener.banks]`: profitable, ROE, growth. No debt rules |
| `insurers` | Multi-line, property and casualty, life and health, specialty insurance | `[screener.insurers]`: same as banks |
| `reits` | Real estate investment trusts | `[screener.reits]`: debt rules with REIT thresholds |
| `utilities` | Sector "Utilities" | Its Lynch category's rules without the Altman score |
| excluded | Investment trusts and mutual funds | Skipped: not companies to own for their earnings |

The full rule tables are in [`SCREENER.md`](SCREENER.md).

## Reports

`reports/NN-<topic>.md`, numbered in order, indexed in `reports/README.md`. Each states its
data date and the command that reproduces it. The layout is three parts:
**1. Summary** (verdict and four one-line points: cheap, strong, weak, uncertain),
**2. The numbers** (absolute values first, then history, method, ratios and screens),
**3. Analysis** (Claude's reading), then caveats and the reproduce command. A report is
updated in place, with a new date, when its analysis is redone.

## Analyses and report PDFs

Each analysis run (`out_analysis_run`, [`ANALYSIS_RUN.md`](ANALYSIS_RUN.md)) has one analysis
per subject (`out_analysis`): its sections, the day Claude reviewed them, and its EPS
corrections. The report job renders them into PDFs in Blob storage (`stockreportsbk`,
container `reports`) and records each in the database (`out_watchlist_run`,
`out_market_run`, [`DATABASE.md`](DATABASE.md)). Nothing is overwritten.

| Subject | PDF path | Sections |
|---|---|---|
| A stock | `<SYMBOL>/YYYY-MM-DD_HHMM.pdf` | Verdict, Today, Summary, Business, Risks, News, What to watch |
| The market | `market/YYYY-MM-DD_HHMM.pdf` | Verdict, Summary, What happened, Why it happened, What it means, Stocks to look at, What to watch, Sources |
| The watch-list summary | `summaries/YYYY-MM-DD_HHMM.pdf` | Verdict, Analysis |

The time in the name is when the run was submitted (Italy time). Until the clean-up,
`analyses/` in the repository still holds the PDFs and `notes.md` files of the old evening
session; the same PDFs are in Blob storage.

## The site

https://khalilvandian.github.io/Stock-analysis/, built by `analysis/site.py` (standard
library only) and published by `.github/workflows/pages.yml`: by Airflow after each night's
numbers and again after its reports, on pushes to `main` that touch the site's code,
`docs/pipeline.html` or the workflow, or by hand (`workflow_dispatch`). The top bar has four menus
(`MENU` in `analysis/site.py`; add a page there) and a "Find a ticker" box:

- **Analyses:** **Watch list** (one summary panel per stock, sidebar of current and former
  stocks; one page per stock with the verdict, key numbers, a PDF viewer over every dated
  analysis, Claude's latest analysis and the dated table) and **Summaries**.
- **Explore** (issue #20): the ticker explorer for every company in the database.
  `analysis/explore.py` exports one JSON file per ticker (`tickers/<SYMBOL>.json`) and an
  index (`tickers/index.json`) at build time, through the web API.
  - **All tickers:** search, filter by sector, sort.
  - **Ticker explorer:** `ticker.html?s=NVDA`, drawn by `analysis/explorer.js`, with these tabs:
    - Summary: absolute values first, 10-year cards, price chart, financial health, ratios
      against the sector, growth, technicals.
    - Financials: income statement, balance sheet and cash flow, annual or quarterly.
    - Ratios: against the sector and the 5-year average, then every fiscal year.
    - Fair value: own P/E history, Graham number, relative (sector multiples), our DCF.
    - Dividends, Earnings, Charts, and Screener (Stage 1 and 2).

    A tab with no data is left out.
  - **Sector valuations:** medians per sector, and each sector's companies.
  - **Earnings calendar:** the next 8 weeks of reports.

  The layout follows the free tabs of The Smart Investor Tool's metrics page, without what we
  have no source for (news, insiders, holders, segments, analyst ratings and targets).
- **Markets:** **Market reports** (latest strip and every dated report) and **Screener** (the
  latest Stage 1 pass counts by category and the top 3 per sector, from the database's
  newest screener run).
- **Project:** **Pipeline** (the diagram in `docs/pipeline.html`, shown as it is) and **Data
  coverage** (`docs/COVERAGE.md`).

The workflow copies the PDFs from Blob storage next to the pages; the analyses, the run
lists, the screener, the coverage and the explorer come from the database (the web API in the
workflow).

## The email

One email per analysis run and person, sent by the report job's `email` step
(`stock_analysis.report.email`) through Brevo's transactional email API, to everyone in
`user_report_recipient` (changed through the application, [`APPLICATION.md`](APPLICATION.md)).
The body has what failed (if anything), Claude's note on the run, the market verdict and
figures, the screener's pass counts and cheapest names, the watch-list verdict, one line per
stock, and links to every PDF on the site; every PDF of the run is attached as
`<SUBJECT>_<YYYY-MM-DD_HHMM>.pdf`. Each person gets a run once (`out_report_email`).

| Setting | Meaning |
|---|---|
| `BREVO_API_KEY` | Brevo API key |
| `WATCHLIST_EMAIL_FROM` | Sender, `Name <address>`, verified in the Brevo account |

Both are secrets of the `stock-report` job, never written into the repository. Airflow's
failure alerts are separate: they go to `PIPELINE_ALERT_TO` (or `WATCHLIST_EMAIL_TO`) on the Airflow VM.

## The schedule

Airflow starts everything ([`ORCHESTRATION.md`](ORCHESTRATION.md)): `stock_nightly` at 22:30
UTC on weekdays (the ingest's steps, the checks, Claude's analysis, the reports, the site),
`stock_analysis` every 15 minutes for extra runs, and `stock_quotes` every hour on weekdays.
The jobs and the Claude routine have no schedule of their own.

## File formats

### A recorded run (`out_watchlist_run`)

| Column | Meaning |
|---|---|
| `symbol`, `run_at` | The stock and the run's time in UTC (the dated lists show it in Rome time) |
| `file` | PDF path in the store (`<SYMBOL>/YYYY-MM-DD_HHMM.pdf`) |
| `price` | Latest close in the database |
| `eps_adj_ttm` | Trailing 12-month adjusted EPS (sum of the last four reported quarters, with overrides) |
| `pe_adj` | `(price - stakes_per_share) / eps_adj_ttm` |
| `pe_median_10y` | Median of the yearly P/E over the last 10 years |
| `target_pe`, `stakes_per_share` | From the watch list |
| `entry_price` | `target_pe x eps_adj_ttm + stakes_per_share` |
| `to_entry` | `entry_price / price - 1` (negative: the entry price is below today's price) |
| `verdict` | First sentence of the stock's Verdict in the run's analysis |

### A market report's run (`out_market_run`)

| Column | Meaning |
|---|---|
| `run_at`, `file` | As above |
| `sp500`, `sp500_day` | S&P 500 level and day change |
| `vix` | VIX level |
| `above_200d` | Share of S&P 500 stocks above their 200-day average |
| `stocks_to_look_at` | Tickers of the screener's 10 cheapest listed names, cheapest first |
| `screener_date` | Date of the screener run used |
| `screener_screened`, `screener_passed`, `screener_listed` | Companies screened in Stage 1, passed Stage 1, listed by Stage 2 |

### A screener run's Stage 1 (`out_screener_result`, stage 1)

One row per company screened; `symbol` is the ticker, `tv_symbol` (`EXCHANGE:TICKER`) and every
column below that has no field of its own are in `detail_json`. Key columns:

| Column | Meaning |
|---|---|
| `description`, `region`, `sector`, `industry` | Company name and TradingView classification |
| `type` | Screener type (general, banks, insurers, reits, utilities) |
| `category` | Lynch category (`no_profit`, `cyclical`, `turnaround`, `asset_play`, `fast_grower`, `stalwart`, `slow_grower`, or blank) |
| `rule_set` | The rules applied: the category, or banks, insurers, reits |
| `status` | `pass`, `fail` or `incomplete` |
| `failed` | Rules failed, `; ` separated |
| `missing` | Required rules with no data (status incomplete) |
| `flags` | Optional rules skipped for lack of data, and other warnings |
| `filled` | Values filled from the database's core values or derived (short-term debt as total minus long-term, net debt as debt minus cash) |
| `close`, `cap_usd_bn`, `*_usd_bn`, `eps` | Absolute values: price (trading currency), market value and statement amounts in US$ billions, 12-month diluted EPS |
| Ratios and history measures | `cash_to_short_term_debt`, `cash_to_long_term_debt`, `cash_to_total_debt`, `net_debt_to_ebitda`, `net_debt_to_avg_ebitda`, `net_cash_to_cap`, `interest_cover`, `debt_to_equity`, `price_book_fq`, `return_on_equity_fq`, growth medians, `eps_growth_3y`, `eps_vs_5y_peak`, `loss_now`, `no_profit_5y`, `eps_big_drops_10y`, `eps_avg_10y`, `recession_eps_change`, `dividend_years_10y`, `dividend_payout_ratio_ttm`, `piotroski_f_score_ttm`, `altman_z_score_ttm` |

### A screener run's Stage 2 (`out_screener_result`, stage 2)

The top `top_per_sector` (3) per region and sector, among Stage 1 passes that are cheap or
close to cheap. It carries every Stage 1 column except the yearly lists, plus Stage 2's.
Key columns:

| Column | Meaning |
|---|---|
| `tv_symbol` | TradingView symbol (index) |
| `name`, `description` | Ticker and company name |
| `region`, `sector`, `category`, `type` | As in Stage 1 |
| `close`, `currency` | Price and trading currency |
| `eps`, `eps_basis` | EPS used for the cheap price, `adjusted` (Yahoo) or `diluted` (TradingView) |
| `pe_now` | Price / EPS (in the statements' currency) |
| `pe_years`, `pe_median_10y`, `pe_low_10y` | The stock's own yearly P/E history |
| `cheap_pe` | Bottom-quartile own P/E |
| `sector_pe` | Median `pe_now` of the region and sector |
| `cheap_multiple`, `cheap_basis` | The lower of the two, and which one set it (`own history` or `sector median`) |
| `cheap_price` | `cheap_multiple x eps`, in the trading currency |
| `vs_cheap` | `close / cheap_price - 1` (the ranking measure) |
| `cheapness` | `cheap` (at or below) or `close` (up to 15% above) |
| `rank_in_sector` | 1 to 3 |
| `trend`, `rsi_read`, `in_52w_range`, `tv_rating` | Technicals, for timing only |
| `pe_vs_sector`, `ev_ebitda_vs_sector`, `fcf_yield` | Context measures, not used in the ranking |
| `sec_eps` | The SEC filing's diluted EPS for the latest fiscal year, on today's share basis (US only) |
| `why` | One line: P/E against the cheap multiple, 10-year median, leverage, growth, trend |
