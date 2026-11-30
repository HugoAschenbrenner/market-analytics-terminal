"""Adapt the historical price engine to the specialized workbook and V2 view."""
from io import BytesIO

import pandas as pd

from engines import portfolio_risk_engine as engine


def read_prices(payload):
    return pd.read_csv(BytesIO(payload)) if payload is not None else engine.build_sample_price_data()


def analyze(prices, returns, frequency, mode, custom, weights, rf, horizon, source):
    periods = engine.resolve_periods_per_year(mode, frequency.inferred_periods_per_year, custom)
    label = frequency.inferred_frequency if mode == "Auto-detect" else mode
    weights = engine.normalize_weights(weights)
    portfolio = engine.calculate_portfolio_returns(returns, weights)
    summary = engine.summarize_portfolio_risk(
        returns, weights, risk_free_rate=rf, periods_per_year=periods,
        frequency_label=label, var_horizon_periods=horizon,
    )
    metadata = engine.portfolio_risk_summary_to_dict(summary)
    metadata.update(source=source, risk_free_rate=rf, detected_frequency=frequency.inferred_frequency,
                    detected_periods_per_year=frequency.inferred_periods_per_year,
                    median_spacing_days=frequency.median_spacing_days, maximum_gap_days=frequency.maximum_gap_days,
                    data_quality_status=frequency.data_quality_status, data_quality_warnings=" | ".join(frequency.warnings))
    dd = engine.calculate_drawdown_series(portfolio)
    workbook = dict(summary=metadata, weights_df=pd.Series(weights, name="weight").rename_axis("asset").reset_index(),
                    portfolio_returns_df=portfolio.rename("portfolio_return").rename_axis("date").reset_index(),
                    drawdown_df=dd.rename_axis("date").reset_index(),
                    risk_contribution_df=engine.calculate_risk_contribution(returns, weights, periods_per_year=periods),
                    correlation_matrix=engine.calculate_correlation_matrix(returns),
                    stress_df=engine.calculate_stress_scenario_table(weights))
    initial = pd.Timestamp(pd.to_datetime(prices["date"]).min())
    wealth = pd.concat([pd.Series([1.], index=[initial]), engine.calculate_cumulative_return_series(portfolio)])
    drawdown = pd.concat([pd.Series([0.], index=[initial]), dd])
    return summary, wealth, drawdown, workbook
