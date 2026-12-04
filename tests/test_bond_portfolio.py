from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from app_pages.bond_portfolio import read_bonds, STATE, MODES
from engines import fixed_income_engine as fi

DAY = date(2026, 5, 6)
CSV = b"""bond_id,issuer,currency,coupon_rate,maturity_date,issue_date,frequency,clean_price,yield_to_maturity,notional,rating,sector,spread_bps,curve_bucket,credit_spread_eligible,credit_curve_key
A,Issuer A,EUR,0.04,2030-06-30,2026-02-13,2,101.25,0.09,1000000,A,Corporate,100,2-5Y,True,EUR-CUSTOM
B,Issuer B,USD,0.02,2031-12-31,2026-08-12,1,98,0.05,500000,AAA,Sovereign,10,5-10Y,False,USD-EXCL
"""


def workspace(payload=CSV, lang="en", theme="dark"):
    app = AppTest.from_file(str(Path("app.py").resolve()), default_timeout=60)
    app.query_params.update(version="v2", page="bond-portfolio", lang=lang, theme=theme)
    app.session_state[STATE] = dict(revision=1, payload=payload, name="contract.csv", date=DAY)
    return app.run()


def test_contract_and_invalid_upload():
    raw = read_bonds(CSV)
    assert list(raw) == [*fi.REQUIRED_BOND_COLUMNS, "credit_spread_eligible", "credit_curve_key"]
    assert raw.loc[0, "issue_date"] == "2026-02-13"
    for bad in [CSV.replace(b"issue_date", b"tenor"), CSV.replace(b"101.25", b"-1")]:
        app = workspace(bad)
        assert app.error and not app.metric and not app.exception


@pytest.mark.parametrize("day", ["ACT/ACT", "ACT/365F", "30/360"])
def test_display_matches_contract_engine(day):
    app = workspace()
    app.selectbox(key="bond_1_day").set_value(day).run()
    assert not app.error and not app.exception
    raw = read_bonds(CSV)
    local = fi.calculate_bond_risk_metrics(raw, DAY, default_day_count_convention=day)
    expected = fi.apply_fx_conversion(local, base_currency="EUR", fx_rates={"EUR":1., "USD":.92})
    actual = app.dataframe[1].value
    pd.testing.assert_frame_equal(actual, expected)
    a,b = actual.itertuples(index=False)
    assert a.next_coupon_date == "2026-06-30" and a.final_cashflow_date == "2030-06-30"
    assert a.clean_market_value == 1012500 and a.dirty_price == pytest.approx(101.25+a.accrued_interest_per_100)
    assert a.price_reconciled and a.modified_duration > 0 and a.convexity > 0
    assert a.credit_curve_key == "EUR-CUSTOM" and a.cs01_base > 0
    assert b.cs01_base == 0 and b.accrued_interest_per_100 == 0
    assert b.full_market_value_base == pytest.approx(450800)
    assert app.dataframe[3].value.dv01_base.sum() == pytest.approx(expected.dv01_base.sum())


@pytest.mark.parametrize("lang,theme", [("en","dark"),("fr","light")])
def test_policy_repricing_and_navigation(lang, theme):
    app = workspace(lang=lang,theme=theme)
    book = app.session_state["terminal"].book
    positions, revision = book.positions.copy(), book.revision
    app.selectbox(key="bond_1_mode").set_value(MODES[1]).run()
    a = app.dataframe[1].value.iloc[0]
    assert a.pricing_yield_used == .09 and not a.price_reconciled
    app.number_input(key="bond_1_tol").set_value(100.).run()
    assert app.dataframe[1].value.price_reconciled.all()
    app.selectbox(key="bond_1_policy").set_value("Reject").run()
    assert app.error and not app.metric
    app.query_params["page"]="welcome"
    app.run()
    app.query_params["page"]="bond-portfolio"
    app.run()
    assert app.error and app.selectbox(key="bond_1_policy").value == "Reject"
    app.selectbox(key="bond_1_policy").set_value("Flag").run()
    app.number_input(key="bond_1_USD_EUR").set_value(.8).run()
    assert app.dataframe[1].value.iloc[1].full_market_value_base == pytest.approx(392000)
    current = app.session_state["terminal"].book
    pd.testing.assert_frame_equal(current.positions,positions)
    assert current.revision == revision


def test_scenario_attribution_and_report_snapshot(monkeypatch):
    from io import BytesIO
    import openpyxl
    import streamlit as st

    downloads = {}
    def capture(label, data, file_name, **kwargs):
        downloads[file_name] = data
    monkeypatch.setattr(st, "download_button", capture)
    app = workspace(CSV.replace(b"Issuer A", b"=1+1"))
    positions = app.session_state["terminal"].book.positions.copy()
    app.number_input(key="bond_1_spread_EUR-CUSTOM").set_value(85.).run()
    app.number_input(key="bond_1_USD_EUR").set_value(.8).run()
    app.slider(key="bond_1_move").set_value(-50).run()
    assert not app.exception and not app.error
    risk = app.dataframe[1].value
    scenarios = app.dataframe[-1].value
    expected = fi.calculate_scenario_pnl(risk, {"EUR-CUSTOM":85.})
    pd.testing.assert_frame_equal(scenarios, expected)
    a,b = risk.itertuples(index=False)
    assert b.full_market_value_base == pytest.approx(392000)
    for row, shocks in zip(scenarios.iloc[:5].itertuples(), [(25,25),(50,50),(-25,-25),(15,25),(25,15)]):
        d = -sum(bond.modified_duration*bond.full_market_value_base*bp/10000 for bond,bp in zip((a,b),shocks))
        c = sum(.5*bond.convexity*bond.full_market_value_base*(bp/10000)**2 for bond,bp in zip((a,b),shocks))
        assert row.duration_pnl == pytest.approx(d)
        assert row.convexity_pnl == pytest.approx(c)
        assert row.estimated_pnl == pytest.approx(d+c)
    assert scenarios.iloc[-1].estimated_pnl == pytest.approx(-85*a.cs01_base)
    assert b.cs01_base == 0
    worst = scenarios.loc[scenarios.estimated_pnl.idxmin()]
    metrics = {item.label:item.value for item in app.metric}
    assert metrics["Worst scenario · "+worst.scenario_name] == f"{worst.estimated_pnl:,.2f} EUR"
    dv01 = risk.dv01_base.sum()
    assert metrics["Approximate offsetting units"] == f"{dv01/75:,.2f}"
    assert metrics["Linear P&L"] == f"{50*dv01:,.2f} EUR"
    data = downloads["fixed_income_risk_report.xlsx"]()
    book = openpyxl.load_workbook(BytesIO(data))
    assert book.sheetnames == ["Summary","Bond_Level_Risk","Currency_Exposure","Credit_Spread_Exposure","DV01_Buckets","Scenario_PnL","Methodology"]
    assert any(c.value=="=1+1" and c.data_type=="s" for row in book["Bond_Level_Risk"] for c in row)
    notes = str(list(book["Summary"].values))
    assert "contract.csv" in notes and "EUR-CUSTOM" in notes and worst.scenario_name in notes
    assert "duration" in str(list(book["Methodology"].values)).lower()
    exported = pd.read_excel(BytesIO(data), sheet_name="Scenario_PnL")
    pd.testing.assert_frame_equal(exported, scenarios, check_dtype=False)
    print("004B fixture", dv01, scenarios.estimated_pnl.tolist())
    downloads.clear()
    app.number_input(key="bond_1_hedge_EUR").set_value(0.).run()
    assert app.error and "fixed_income_risk_report.xlsx" not in downloads
    pd.testing.assert_frame_equal(app.session_state["terminal"].book.positions, positions)


def test_report_tracks_valuation_inputs_across_reruns(monkeypatch):
    from io import BytesIO
    import openpyxl
    import streamlit as st

    reports = []
    def capture(label, data, file_name, **kwargs):
        if file_name == "fixed_income_risk_report.xlsx":
            reports.append(data)

    monkeypatch.setattr(st, "download_button", capture)
    app = workspace()
    controls = [
        ("date_input", "date", date(2026, 5, 20)),
        ("selectbox", "day", "30/360"),
        ("selectbox", "mode", MODES[1]),
        ("number_input", "USD_EUR", 0.8),
        ("number_input", "spread_EUR-CUSTOM", 85.0),
    ]
    previous = app.dataframe[-1].value.estimated_pnl.copy()
    for widgets, name, value in controls:
        getattr(app, widgets)(key="bond_1_" + name).set_value(value).run()
        assert not app.exception and not app.error
        current = app.dataframe[-1].value.estimated_pnl
        assert not current.equals(previous)
        previous = current.copy()
        book = openpyxl.load_workbook(BytesIO(reports[-1]()), read_only=True)
        for sheet, idx in [("Bond_Level_Risk", 1), ("Currency_Exposure", 2),
                           ("DV01_Buckets", 3), ("Credit_Spread_Exposure", 4),
                           ("Scenario_PnL", 5)]:
            header, *rows = list(book[sheet].values)
            visible = app.dataframe[idx].value
            assert len(rows) == len(visible)
            for actual, expected in zip(rows, visible[list(header)].itertuples(index=False, name=None)):
                for cell, field in zip(actual, expected):
                    if pd.isna(field) or field == "":
                        assert cell in (None, "")
                    elif isinstance(field, (int, float)):
                        assert cell == pytest.approx(field)
                    else:
                        assert cell == field
        summary = dict(book["Summary"].values)
        assert summary["Total DV01 in Base Currency per bp"] == pytest.approx(app.dataframe[1].value.dv01_base.sum())
        assert all(line.value in summary for line in app.text)
        book.close()
