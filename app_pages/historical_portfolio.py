import pandas as pd
import streamlit as st

from core.monitor_copy import tr
from engines import portfolio_risk_engine as engine
from services.historical_portfolio import analyze, read_prices
from reports.excel_exporter import generate_portfolio_risk_report

STATE = "historical_portfolio_inputs"


def clear_dataset_inputs():
    st.session_state[STATE].clear()
    st.session_state["hp_dataset_revision"] = st.session_state.get("hp_dataset_revision", 0) + 1


def capture_upload():
    uploaded = st.session_state["hp_upload_" + str(st.session_state.get("hp_generation", 0))]
    saved = st.session_state[STATE]
    clear_dataset_inputs()
    if uploaded is not None:
        saved.update(payload=uploaded.getvalue(), name=uploaded.name)


def render(state):
    saved = st.session_state.setdefault(STATE, {})
    st.title(tr("Historical portfolio risk", "Risque historique du portefeuille"))
    st.file_uploader(tr("Upload historical prices (CSV)", "Importer les prix historiques (CSV)"),
                     type=["csv"], key="hp_upload_" + str(st.session_state.get("hp_generation", 0)), on_change=capture_upload)
    source = (tr("User-provided prices, unverified", "Prix fournis, non vérifiés") + " · " + saved["name"]
              if "payload" in saved else tr("Synthetic sample", "Exemple synthétique"))
    st.info(source)
    if "payload" in saved and st.button(tr("Use synthetic sample", "Utiliser l’exemple synthétique"), key="hp_reset"):
        clear_dataset_inputs()
        st.session_state["hp_generation"] = st.session_state.get("hp_generation", 0) + 1
        st.rerun()
    try:
        prices = read_prices(saved.get("payload"))
    except (UnicodeError, pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        st.error(tr("Cannot read price CSV", "Lecture du CSV impossible") + f" · {exc}")
        return
    st.dataframe(prices.tail(20))
    frequency = engine.analyze_price_frequency(prices)
    returns = engine.calculate_asset_returns(prices)
    st.caption(tr("Detected frequency", "Fréquence détectée") + f" · {frequency.inferred_frequency}")
    for warning in frequency.warnings:
        st.warning(warning)

    revision = st.session_state.get("hp_dataset_revision", 0)
    suffix = f":{revision}" if revision else ""

    def number(key, label, minimum, maximum, default, step):
        saved[key] = st.number_input(label, minimum, maximum, min(saved.get(key, default), maximum),
                                     step, key="hp_input_" + key + suffix)
        return saved[key]

    modes = ["Auto-detect", "Daily", "Weekly", "Monthly", "Quarterly", "Annual", "Custom"]
    mode = st.selectbox(tr("Annualization", "Annualisation"), modes, index=modes.index(saved.get("mode", modes[0])),
                        key="hp_mode" + suffix)
    saved["mode"] = mode
    custom = number("custom", tr("Periods per year", "Périodes par an"), 1, 1000, 252, 1) if mode == "Custom" else None
    horizon = number("horizon", tr("Risk horizon (observations)", "Horizon (observations)"), 1,
                     max(1, min(60, len(returns) // 5)), 1, 1)
    rf = number("rf", tr("Annual risk-free rate (%)", "Taux sans risque annuel (%)"), -5., 20., 2., .25)
    st.caption(tr("Long-only weights are normalized and rebalanced each observation. Use adjusted prices in a common currency.",
                  "Poids positifs normalisés et rééquilibrés à chaque observation. Utiliser des prix ajustés dans une devise commune."))
    cols = st.columns(min(returns.shape[1], 4))
    weights = {}
    for i, asset in enumerate(returns):
        with cols[i % len(cols)]:
            weights[asset] = number("weight_" + asset, asset + " (%)", 0., 100., 100. / len(returns.columns), 1.)
    summary, wealth, dd, tables = analyze(prices, returns, frequency, mode, custom, weights, rf / 100, horizon, source)
    st.caption(f"{summary.periods_per_year} " + tr("periods/year · compounded loss horizon", "périodes/an · horizon de perte composée") + f" = {horizon}")
    metrics = [(tr("Arithmetic annual return", "Rendement annuel arithmétique"), summary.annualized_return),
               ("CAGR", summary.cagr), (tr("Annual volatility", "Volatilité annuelle"), summary.annualized_volatility),
               ("Sharpe", summary.sharpe_ratio), ("VaR 95%", summary.historical_var_95), ("CVaR 95%", summary.historical_cvar_95),
               (tr("Best period", "Meilleure période"), summary.best_period_return),
               (tr("Worst period", "Pire période"), summary.worst_period_return), ("Max drawdown", summary.max_drawdown)]
    for i, (label, value) in enumerate(metrics):
        if i % 3 == 0:
            columns = st.columns(3)
        columns[i % 3].metric(label, "N/A" if pd.isna(value) else format(value, ".2f" if label == "Sharpe" else ".2%"))
    for label, series in [(tr("Wealth (initial capital = 1)", "Capital (base 1)"), wealth), ("Drawdown", dd)]:
        st.subheader(label)
        st.line_chart(series)
    for label, key in [(tr("Normalized weights", "Poids normalisés"), "weights_df"),
                       (tr("Volatility contributions", "Contributions à la volatilité"), "risk_contribution_df"),
                       (tr("Return correlations", "Corrélations des rendements"), "correlation_matrix"),
                       (tr("Assumed stress shocks", "Hypothèses de choc"), "stress_df")]:
        st.subheader(label)
        st.dataframe(tables[key])
    st.download_button(tr("Download risk report", "Télécharger le rapport"), lambda: generate_portfolio_risk_report(**tables),
                       "portfolio_risk_report.xlsx", key="hp_report")
