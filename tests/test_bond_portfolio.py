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
