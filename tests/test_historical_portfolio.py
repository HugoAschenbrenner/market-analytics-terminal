from pathlib import Path
from io import BytesIO

import numpy as np
import openpyxl
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from engines import portfolio_risk_engine as e
from reports.excel_exporter import generate_portfolio_risk_report
from services.historical_portfolio import analyze, read_prices


def prices():
    return pd.DataFrame({"date": pd.date_range("2020-01-31", periods=16, freq="ME"),
                         "=A": 100 * np.cumprod([1, .9, .9, 1.2] * 4),
                         "B": np.linspace(100, 104, 16)})


def result(frame, mode="Auto-detect", custom=None):
    returns = e.calculate_asset_returns(frame)
    return analyze(frame, returns, e.analyze_price_frequency(frame), mode, custom,
                   {"=A": 3, "B": 1}, .02, 2, "fixture")


@pytest.mark.parametrize("bad", ["invalid date", "duplicate date", "missing", "zero", "negative"])
def test_invalid_csv(bad):
    frame = prices().astype({"date": str})
    if bad in ("invalid date", "duplicate date"):
        frame.loc[1, "date"] = "invalid" if bad == "invalid date" else frame.loc[0, "date"]
    else:
        frame.loc[1, "B"] = {"missing": np.nan, "zero": 0, "negative": -1}[bad]
    with pytest.raises(ValueError):
        result(read_prices(frame.to_csv(index=False).encode()))


@pytest.mark.parametrize("mode,custom,n", [("Auto-detect", None, 12), ("Daily", None, 252), ("Custom", 24, 24)])
def test_reconciliation(mode, custom, n):
    frame = read_prices(prices().to_csv(index=False).encode())
    summary, wealth, dd, tables = result(frame, mode, custom)
    returns = e.calculate_asset_returns(frame)
    p = returns @ [.75, .25]
    compounded = (1 + p).rolling(2).apply(np.prod).dropna() - 1
    assert summary.historical_var_95 == pytest.approx(-compounded.quantile(.05))
    assert summary.historical_cvar_95 == pytest.approx(-compounded[compounded <= compounded.quantile(.05)].mean())
    assert summary.annualized_return == pytest.approx(n * p.mean())
    assert summary.annualized_volatility == pytest.approx(np.sqrt(n) * p.std())
    assert summary.cagr == pytest.approx((1+p).prod() ** (n/len(p))-1)
    assert summary.sharpe_ratio == pytest.approx((n*p.mean()-.02)/summary.annualized_volatility)
    np.testing.assert_allclose(wealth, np.r_[1., (1+p).cumprod()])
    np.testing.assert_allclose(dd, wealth/wealth.cummax()-1)
    assert dd.iloc[1] < 0
    pd.testing.assert_frame_equal(tables["correlation_matrix"], returns.corr())
    assert tables["risk_contribution_df"].contribution_to_volatility.sum() == pytest.approx(summary.annualized_volatility)


def test_excel():
    _, _, _, tables = result(prices())
    book = openpyxl.load_workbook(BytesIO(generate_portfolio_risk_report(**tables)))
    assert book.sheetnames == ["Portfolio_Summary","Weights","Risk_Contribution","Correlation_Matrix",
                               "Stress_Scenarios","Portfolio_Returns","Drawdown","Methodology"]
    row = next(r for r in book["Weights"].rows if any(c.value == "=A" for c in r))
    assert row[0].data_type == "s" and row[1].value == .75


def test_flat_prices():
    summary, _, dd, _ = result(prices().assign(**{"=A": 100, "B": 100}))
    assert summary.annualized_volatility == 0 and np.isnan(summary.sharpe_ratio)
    assert (dd == 0).all()


@pytest.mark.parametrize("lang,theme", [("fr","light"),("en","dark")])
def test_workspace_roundtrip(lang, theme):
    app = AppTest.from_file(str(Path("app.py").resolve()), default_timeout=60)
    app.query_params.update(version="v2", page="historical-risk", lang=lang, theme=theme)
    app.run()
    assert not app.exception and not app.error
    import copy
    book = copy.deepcopy(app.session_state["terminal"].book)
    app.session_state["historical_portfolio_inputs"].update(payload=prices().to_csv(index=False).encode(), name="monthly.csv")
    app.run()
    app.number_input(key="hp_input_rf").set_value(4.).run()
    app.query_params["page"] = "welcome"
    app.run()
    app.query_params["page"] = "historical-risk"
    app.run()
    assert not app.exception and not app.error
    assert "monthly.csv" in app.info[0].value
    assert app.number_input(key="hp_input_rf").value == 4.
    current = app.session_state["terminal"].book
    pd.testing.assert_frame_equal(current.positions, book.positions)
    assert {k:v for k,v in vars(current).items() if k != "positions"} == {k:v for k,v in vars(book).items() if k != "positions"}


@pytest.mark.parametrize("payload", [b"\xff\xfeinvalid", b'date,A,B\n"unterminated', b""])
def test_bad_upload_has_error_and_no_report(payload):
    app = AppTest.from_file(str(Path("app.py").resolve()), default_timeout=60)
    app.query_params.update(version="v2", page="historical-risk")
    app.session_state["historical_portfolio_inputs"] = {"payload": payload, "name": "bad.csv"}
    app.run()
    assert not app.exception
    assert any("Cannot read price CSV" in err.value for err in app.error)
    assert not app.metric and not app.get("download_button")
