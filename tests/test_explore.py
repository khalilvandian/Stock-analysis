"""The ticker explorer (issue #20): analysis/explore.py turns database rows into per-ticker
JSON, and analysis/site.py builds the explorer pages from it. No network: the queries are
answered from fixture rows."""

import importlib.util
import json
import math
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


explore = load("explore_under_test", "analysis/explore.py")


def fund(item, ptype, fy, fp, end, value):
    return {
        "symbol": "ABC",
        "item": item,
        "period_type": ptype,
        "fiscal_year": fy,
        "fiscal_period": fp,
        "period_end": end,
        "source": "sec",
        "value": value,
    }


FUNDAMENTALS = [
    # two fiscal years of flows
    fund("revenue", "FY", 2024, "FY", "2024-12-31", 100.0),
    fund("revenue", "FY", 2025, "FY", "2025-12-31", 121.0),
    fund("net_income", "FY", 2024, "FY", "2024-12-31", 10.0),
    fund("net_income", "FY", 2025, "FY", "2025-12-31", 12.0),
    fund("eps_diluted", "FY", 2024, "FY", "2024-12-31", 1.0),
    fund("eps_diluted", "FY", 2025, "FY", "2025-12-31", 1.2),
    fund("operating_cf", "FY", 2025, "FY", "2025-12-31", 20.0),
    fund("capex", "FY", 2025, "FY", "2025-12-31", -5.0),
    # the balance sheet at the fourth quarter's end
    fund("equity", "I", 2025, "Q4", "2025-12-31", 60.0),
    fund("cash", "I", 2025, "Q4", "2025-12-31", 8.0),
    fund("total_debt", "I", 2025, "Q4", "2025-12-31", 30.0),
    fund("shares_outstanding", "I", 2025, "Q4", "2025-12-31", 10.0),
    fund("equity", "I", 2025, "Q3", "2025-09-30", 58.0),
    # three quarters of 2025; the fourth is only in the 10-K
    fund("revenue", "Q", 2025, "Q1", "2025-03-31", 28.0),
    fund("revenue", "Q", 2025, "Q2", "2025-06-30", 30.0),
    fund("revenue", "Q", 2025, "Q3", "2025-09-30", 31.0),
]


def test_annual_takes_flows_from_fy_and_the_balance_sheet_at_q4():
    a = explore.annual(FUNDAMENTALS)
    assert a["years"] == [2024, 2025]
    assert a["period_end"] == ["2024-12-31", "2025-12-31"]
    assert a["items"]["revenue"] == [100.0, 121.0]
    assert a["items"]["equity"] == [None, 60.0]  # Q3's 58 is not a year-end value


def test_quarterly_derives_the_missing_fourth_quarter():
    q = explore.quarterly(FUNDAMENTALS)
    assert q["period_end"] == ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"]
    assert q["items"]["revenue"] == [28.0, 30.0, 31.0, 32.0]  # 121 - 28 - 30 - 31
    assert q["label"][-1] == "Q4 FY2025"
    assert ["2025-12-31", "revenue"] in q["derived"]
    assert q["items"]["equity"][2] == 58.0


def test_growth_and_ratios_by_year():
    a = explore.annual(FUNDAMENTALS)
    weekly = [["2024-12-27", 20.0, 20.0], ["2025-12-26", 24.0, 24.0]]
    r = explore.annual_ratios(a, weekly)
    assert r["pe"] == [20.0, 20.0]  # 20 / 1.0 and 24 / 1.2
    assert r["market_cap"][0] is None  # 2024 has no share count
    assert r["market_cap"][1] == 240.0
    assert r["net_debt"][1] == 22.0
    assert r["roe"][1] == pytest.approx(0.2)
    g = explore.growth({**a, "years": [2024, 2025]})
    assert g == {}  # fewer years than the shortest span


def test_average_price_uses_the_fiscal_years_month_end_closes():
    monthly = [[f"2024-{m:02d}-01", 10.0] for m in range(1, 13)]
    monthly += [[f"2025-{m:02d}-01", float(m)] for m in range(1, 13)]
    # calendar year: January to December 2025
    assert explore.average_price(monthly, "2025-12-31") == pytest.approx(6.5)
    # a September year end (as Stage 2): October 2024 to September 2025
    assert explore.average_price(monthly, "2025-09-27") == pytest.approx((30 + 45) / 12)
    # fewer than nine months: no average
    assert explore.average_price(monthly[:20], "2025-12-31") is None
    assert explore.average_price(monthly, None) is None


def test_quantile_matches_pandas_linear():
    assert explore.quantile([10.0, 20.0, 30.0, 40.0, 50.0], 0.25) == 20.0
    assert explore.quantile([4.0, 1.0, 3.0, 2.0], 0.25) == pytest.approx(1.75)
    assert explore.quantile([], 0.25) is None


def test_ratio_history_on_the_average_price():
    years = list(range(2016, 2026))
    a = {
        "years": years,
        "period_end": [f"{y}-12-31" for y in years],
        "items": {i: [None] * len(years) for i in explore.FLOWS + explore.INSTANTS},
    }
    eps = [1.0, 1.0, -0.5, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0]  # 2018 is a loss
    a["items"]["eps_diluted"] = eps
    a["items"]["revenue"] = [100.0] * len(years)
    a["items"]["shares_outstanding"] = [10.0] * len(years)
    # the price averages 10, 11, ... 19 over the years
    monthly = [[f"{y}-{m:02d}-01", 10.0 + k] for k, y in enumerate(years) for m in range(1, 13)]
    h = explore.ratio_history(a, monthly)
    assert h["series"]["avg_price"][0] == 10.0
    assert h["series"]["pe"][2] is None  # a loss has no P/E
    assert h["series"]["pe"][-1] == 19.0
    assert h["series"]["ps"][-1] == pytest.approx(19 * 10 / 100)


def test_monthly_bands_median_low_and_cheap_over_ten_years():
    # 130 months with an EPS of 1 and closes 1 ... 130: the last 120 months are 11 ... 130
    monthly = [[f"{2015 + i // 12}-{i % 12 + 1:02d}-01", float(i + 1), None] for i in range(130)]
    for row in monthly:
        row[2] = row[0][:8] + "28"
    rows = [ttm_row("eps_diluted", "2014-12-31", "2015-01-01", 1.0)]
    pe = explore.monthly_ratios(monthly, rows)["bands"]["pe"]
    assert pe["months"] == 120 and pe["low"] == 11.0 and pe["high"] == 130.0
    assert pe["median"] == 70.5
    assert pe["cheap"] == pytest.approx(11 + 119 * 0.25)  # the bottom quarter


def ttm_row(item, end, filed, value):
    return {"symbol": "ABC", "item": item, "period_end": end, "filed": filed, "value": value}


def test_monthly_ratios_use_what_was_filed_by_each_month_end():
    monthly = [
        ["2025-01-01", 20.0, "2025-01-31"],
        ["2025-02-01", 22.0, "2025-02-28"],
        ["2025-03-01", 24.0, "2025-03-31"],
        ["2025-04-01", 30.0, "2025-04-30"],
    ]
    rows = [
        ttm_row("eps_diluted", "2024-09-30", "2024-11-01", 1.0),
        # Q4 filed in mid-February: from the February month end
        ttm_row("eps_diluted", "2024-12-31", "2025-02-15", 2.0),
        # Q4 restated in April: the corrected figure, from Q4's first publication (#49)
        ttm_row("eps_diluted", "2024-12-31", "2025-04-10", 1.5),
        # an older period filed late does not replace a newer one
        ttm_row("eps_diluted", "2024-06-30", "2025-03-05", 9.0),
        ttm_row("revenue", "2024-12-31", "2025-02-15", 100.0),
        ttm_row("shares_outstanding", "2024-12-31", "2025-02-15", 10.0),
        ttm_row("operating_cf", "2024-12-31", "2025-02-15", 30.0),
        ttm_row("capex", "2024-12-31", "2025-02-15", -10.0),
        ttm_row("equity", "2024-12-31", "2025-02-15", -5.0),
        ttm_row("ebitda", "2024-12-31", "2025-02-15", 50.0),
        ttm_row("total_debt", "2024-12-31", "2025-02-15", 40.0),
        ttm_row("cash", "2024-12-31", "2025-02-15", 10.0),
    ]
    m = explore.monthly_ratios(monthly, rows)
    assert m["month"] == ["2025-01", "2025-02", "2025-03", "2025-04"]
    assert m["pe"] == [20.0, 14.6667, 16.0, 20.0]  # 20/1, then 22, 24, 30 / 1.5
    assert m["ps"] == [None, 2.2, 2.4, 3.0]  # no revenue or shares known in January
    assert m["pfcf"] == [None, 11.0, 12.0, 15.0]  # market value / (30 - 10) free cash flow
    assert m["pb"] == [None] * 4  # negative equity has no price / book
    assert m["ev_ebitda"] == [None, 5.0, 5.4, 6.6]  # (220 + 40 - 10) / 50 in February
    assert set(m["bands"]) == {"pe", "ps", "pfcf", "ev_ebitda"}
    assert m["bands"]["pe"]["median"] == 18.0 and "cheap" not in m["bands"]["pe"]  # 4 months


def test_pe_on_eps_from_continuing_operations():
    """#49: P/E is price over EPS from continuing operations where the company reports it (JNJ
    2023: 5.20, while total EPS with the Kenvue gain was 13.76), else diluted EPS."""
    monthly = [["2024-02-01", 160.0, "2024-02-29"]]
    rows = [ttm_row("eps_diluted", "2023-12-31", "2024-02-15", 13.76),
            ttm_row("eps_continuing", "2023-12-31", "2024-02-15", 5.20)]  # fmt: skip
    assert explore.monthly_ratios(monthly, rows)["pe"] == [round(160 / 5.20, 4)]
    only_total = explore.monthly_ratios(monthly, rows[:1])["pe"]
    assert only_total == [round(160 / 13.76, 4)]
    assert explore.pe_eps({"eps_continuing": None, "eps_diluted": 2.0}) == 2.0


def test_enterprise_value_and_its_ebitda_as_data_providers_define_them():
    """#51: + leases, minority interests, preferred stock; - cash and marketable securities
    (short and long term); the EBITDA adds lease costs and equity-method income. A part not
    reported counts as 0; without total debt there is no value. #52: book value is equity
    less preferred stock (JPMorgan's $26bn, a tenth of its equity in 2016)."""
    g = {"total_debt": 40.0, "cash": 10.0, "short_term_investments": 5.0,
         "long_term_marketable_securities": 20.0, "operating_lease_liability": 8.0,
         "finance_lease_liability": 2.0, "minority_interest": 3.0, "preferred_stock": 7.0,
         "ebitda": 50.0, "lease_cost": 4.0, "equity_income": 6.0, "equity": 107.0}  # fmt: skip
    assert explore.enterprise_value(g, 200.0) == 200 + 40 + 8 + 2 + 3 + 7 - 10 - 5 - 20
    assert explore.enterprise_value({"cash": 10.0}, 200.0) is None
    assert explore.enterprise_value({"total_debt": 0.0}, 200.0) == 200.0
    assert explore.ebitda_for_ev(g) == 60.0
    assert explore.ebitda_for_ev({"lease_cost": 4.0}) is None
    assert explore.common_equity(g) == 100.0 and explore.common_equity({}) is None


def test_monthly_ev_leaves_out_a_part_not_reported_for_over_a_year():
    """A lease liability last reported in 2023 is not carried into 2025 (PART_MAX_AGE)."""
    monthly = [["2025-03-01", 10.0, "2025-03-31"]]
    rows = [ttm_row("shares_outstanding", "2024-12-31", "2025-02-15", 10.0),
            ttm_row("ebitda", "2024-12-31", "2025-02-15", 10.0),
            ttm_row("total_debt", "2024-12-31", "2025-02-15", 20.0),
            ttm_row("cash", "2024-12-31", "2025-02-15", 10.0),
            ttm_row("operating_lease_liability", "2023-09-30", "2023-11-01", 50.0),
            ttm_row("preferred_stock", "2024-12-31", "2025-02-15", 5.0),
            ttm_row("equity", "2024-12-31", "2025-02-15", 25.0)]  # fmt: skip
    m = explore.monthly_ratios(monthly, rows)
    assert m["ev_ebitda"] == [11.5]  # (100 + 20 + 5 - 10) / 10, the old leases left out
    assert m["pb"] == [5.0]  # 100 / (25 - 5)


def test_enterprise_value_parts_match_the_stock_rows():
    """explore.py (standard library only) keeps its own copy of the lists stocks.py uses."""
    from stock_analysis import stocks

    assert explore.EV_ADD == stocks.EV_ADD
    assert explore.EV_SUBTRACT == stocks.EV_SUBTRACT
    assert explore.EBITDA_ADD == stocks.EBITDA_ADD
    assert explore.PART_MAX_AGE == stocks.PART_MAX_AGE


def test_monthly_ratios_start_at_the_first_month_with_a_value():
    monthly = [["2016-01-01", 10.0, "2016-01-29"], ["2016-02-01", 11.0, "2016-02-29"]]
    m = explore.monthly_ratios(monthly, [ttm_row("eps_diluted", "2015-12-31", "2016-02-10", 1.0)])
    assert m["month"] == ["2016-02"] and m["pe"] == [11.0]


def test_snapshot_and_ratios_skip_meaningless_multiples():
    ttm = [
        {"item": "net_income", "value": -5.0, "period_end": "2025-12-31"},
        {"item": "eps_diluted", "value": -0.5, "period_end": "2025-12-31"},
        {"item": "revenue", "value": 100.0, "period_end": "2025-12-31"},
        {"item": "shares_outstanding", "value": 10.0, "period_end": "2025-12-31"},
        {"item": "equity", "value": 50.0, "period_end": "2025-12-31"},
        {"item": "total_debt", "value": 20.0, "period_end": "2025-12-31"},
        {"item": "cash", "value": 5.0, "period_end": "2025-12-31"},
    ]
    s = explore.snapshot(ttm, 12.0)
    assert s["market_cap"] == 120.0 and s["net_debt"] == 15.0 and s["enterprise_value"] == 135.0
    r = explore.ratios(s)
    assert r["pe"] is None  # a loss has no P/E
    assert r["ps"] == pytest.approx(1.2)
    assert r["pfcf"] is None  # no free cash flow
    assert r["debt_to_assets"] is None  # no total assets


def test_rsi_and_technicals():
    rising = [float(i) for i in range(1, 40)]
    assert explore.rsi(rising) == 100.0
    zigzag = [10.0, 11.0] * 20
    assert 40 < explore.rsi(zigzag) < 60
    daily = [[f"2026-01-{d:02d}", 10.0 + d, 1000] for d in range(1, 29)]
    t = explore.technicals(daily, [])
    assert t["sma20"] == pytest.approx(sum(10.0 + d for d in range(9, 29)) / 20)
    assert t["high52"] == 38.0 and t["low52"] == 11.0 and t["volume"] == 1000


def test_dividends_yield_streak_and_frequency():
    rows = [
        {"date": f"{y}-{m:02d}-15", "dividend": 0.1 * (y - 2019)}
        for y in range(2020, 2026)
        for m in (3, 6, 9, 12)
    ]
    d = explore.dividends(rows, "2025-12-31", 20.0, 2.0)
    assert d["ttm"] == pytest.approx(2.4)  # 4 x 0.6 in the last 12 months
    assert d["yield"] == pytest.approx(0.12) and d["payout"] == pytest.approx(1.2)
    assert d["per_year_count"] == 4 and d["last"] == ["2025-12-15", pytest.approx(0.6)]
    assert d["growth_streak"] == 4  # 2021..2024 each above the year before (2025 is this year)
    assert explore.dividends([], "2025-12-31", 20.0, 2.0) == {}


def test_earnings_next_report_and_beat_rate():
    rows = [
        {"report_date": "2025-08-01", "eps_estimate": 1.0, "eps_reported": 1.1, "surprise_pct": 10},
        {"report_date": "2025-11-01", "eps_estimate": 1.2, "eps_reported": 1.1, "surprise_pct": -8},
        {
            "report_date": "2026-02-01",
            "eps_estimate": 1.3,
            "eps_reported": None,
            "surprise_pct": None,
        },
    ]
    e = explore.earnings(rows, "2025-12-01")
    assert e["next"] == {"date": "2026-02-01", "eps_estimate": 1.3}
    assert len(e["history"]) == 2 and e["beat_rate"] == 0.5


def test_screener_keeps_selected_fields():
    rows = [
        {
            "run_date": "2026-11-13",
            "stage": 1,
            "symbol": "ABC",
            "category": "stalwart",
            "status": "pass",
            "rank_in_sector": None,
            "close": 10.0,
            "cheap_price": None,
            "detail_json": json.dumps({"piotroski_f_score_ttm": 7, "secret": 1, "failed": ""}),
        }
    ]
    s = explore.screener(rows)
    assert s["stage1"]["piotroski_f_score_ttm"] == 7 and "secret" not in s["stage1"]
    assert "failed" not in s["stage1"]  # empty values are left out


def test_valuation_graham_and_own_pe():
    snap = {"eps_diluted": 2.0, "book_per_share": 10.0, "price": 30.0}
    v = explore.valuation(snap, {"pe": [10.0, 20.0, 30.0, None]}, [], None)
    assert v["graham_number"] == pytest.approx(math.sqrt(22.5 * 2 * 10), rel=1e-5)
    assert v["pe_median_10y"] == 20.0 and v["pe_low_10y"] == 10.0
    assert v["price_at_median_pe"] == 40.0 and v["pe_years"] == 3


def fake_query(sql: str) -> list[dict]:
    """Answers each of the explorer's queries with fixture rows."""
    if "FROM core_company c\nLEFT JOIN core_index_member" in sql:
        return [
            {
                "symbol": "ABC",
                "name": "Abc Corp",
                "exchange": "NYSE",
                "sector": "Utilities",
                "industry": "Electric",
                "currency": "USD",
                "cik": 1,
                "sp500_since": "2020-01-01",
            },
            {
                "symbol": "bad symbol",
                "name": None,
                "exchange": None,
                "sector": None,
                "industry": None,
                "currency": None,
                "cik": None,
                "sp500_since": None,
            },
        ]
    if "v_fundamental_latest" in sql:
        assert "'ABC'" in sql and "bad symbol" not in sql
        return FUNDAMENTALS
    if "core_fundamental_ttm" in sql:
        return [
            {
                "symbol": "ABC",
                "item": "eps_diluted",
                "period_end": "2025-12-31",
                "filed": "2026-02-01",
                "basis": "fy",
                "value": 1.2,
            }
        ]
    if "date_trunc('week'" in sql:
        return [{"symbol": "ABC", "date": "2025-12-26", "close": 24.0, "adj_close": 24.0}]
    if "date_trunc('month'" in sql:
        return [
            {
                "symbol": "ABC",
                "month": f"2025-{m:02d}-01",
                "day": f"2025-{m:02d}-28",
                "close": 20.0 + m,
            }
            for m in range(1, 13)
        ]
    if "p.volume" in sql:
        return [
            {"symbol": "ABC", "date": "2026-01-02", "close": 25.0, "volume": 100},
            {"symbol": "ABC", "date": "2026-01-05", "close": 26.0, "volume": 200},
        ]
    if "p.dividend > 0" in sql:
        return [{"symbol": "ABC", "date": "2025-06-01", "dividend": 0.5}]
    if "raw_yahoo_earnings" in sql:
        return [
            {
                "symbol": "ABC",
                "report_date": "2026-02-10",
                "eps_estimate": 0.4,
                "eps_reported": None,
                "surprise_pct": None,
            }
        ]
    if "out_screener_result" in sql or "out_valuation" in sql:
        return []
    if "user_watchlist" in sql:
        return [{"symbol": "ABC"}]
    raise AssertionError(f"unexpected query: {sql[:80]}")


def test_export_writes_one_file_per_ticker_and_an_index(tmp_path):
    idx = explore.export(tmp_path, query=fake_query, today="2026-01-06")
    files = sorted(p.name for p in (tmp_path / "tickers").iterdir())
    assert files == ["ABC.json", "index.json"]  # the bad symbol is skipped
    t = json.loads((tmp_path / "tickers/ABC.json").read_text(encoding="utf-8"))
    assert t["asof"] == "2026-01-05" and t["snapshot"]["price"] == 26.0
    assert t["profile"]["watchlist"] is True
    assert t["earnings"]["next"]["date"] == "2026-02-10"
    # FY2025's P/E on its average month-end close (26.5) over its EPS (1.2)
    assert t["ratio_history"]["series"]["pe"][-1] == pytest.approx(26.5 / 1.2, rel=1e-5)
    assert t["valuation"]["pe_median_10y"] == pytest.approx(26.5 / 1.2, rel=1e-5)
    row = idx["tickers"][0]
    assert row["symbol"] == "ABC" and row["pe"] == pytest.approx(26 / 1.2, rel=1e-5)
    assert idx["asof"] == "2026-01-05"


def test_in_list_rejects_anything_but_tickers():
    assert explore.in_list(["BRK.B", "BF-B"]) == "'BRK.B', 'BF-B'"
    with pytest.raises(ValueError):
        explore.in_list(["A'; DROP TABLE x; --"])


def test_site_builds_the_explorer_pages(tmp_path, monkeypatch):
    import sys

    site = load("site_explore_under_test", "analysis/site.py")
    sys.path.insert(0, str(ROOT / "analysis"))
    import explore as site_explore  # the module site.py imports

    monkeypatch.delenv("STOCK_EXPLORE", raising=False)
    monkeypatch.setattr(site, "db", lambda: fake_query)  # the database, faked
    real = site_explore.export
    monkeypatch.setattr(
        site_explore, "export", lambda out, query: real(out, query=query, today="2026-01-06")
    )
    monkeypatch.setattr(site, "ANALYSES", tmp_path / "analyses")
    monkeypatch.setattr(site, "CONFIG", tmp_path / "watchlist.toml")
    (tmp_path / "analyses").mkdir()
    (tmp_path / "watchlist.toml").write_text("")
    out = site.build(tmp_path / "_site")
    assert (out / "explorer.js").exists() and (out / "tickers/ABC.json").exists()
    tickers = (out / "tickers.html").read_text(encoding="utf-8")
    assert 'href="ticker.html?s=ABC"' in tickers and "<summary>Explore</summary>" in tickers
    assert "Utilities" in (out / "sectors.html").read_text(encoding="utf-8")
    calendar = (out / "calendar.html").read_text(encoding="utf-8")
    assert "Tuesday 10 February 2026" in calendar and "$0.40" in calendar
    assert 'src="explorer.js"' in (out / "ticker.html").read_text(encoding="utf-8")


def test_site_without_explorer_data_says_so(tmp_path, monkeypatch):
    site = load("site_explore_off", "analysis/site.py")
    monkeypatch.setenv("STOCK_EXPLORE", "off")
    monkeypatch.setattr(site, "db", lambda: None)
    monkeypatch.setattr(site, "ANALYSES", tmp_path / "analyses")
    monkeypatch.setattr(site, "CONFIG", tmp_path / "watchlist.toml")
    (tmp_path / "analyses").mkdir()
    (tmp_path / "watchlist.toml").write_text("")
    out = site.build(tmp_path / "_site")
    assert "No explorer data in this build" in (out / "tickers.html").read_text(encoding="utf-8")
    assert not (out / "tickers").exists()
