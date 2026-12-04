"""Contractual bond risk from a standalone CSV portfolio."""
from datetime import date
from io import BytesIO
from pathlib import Path

import pandas as pd
import streamlit as st

from core.monitor_copy import tr
from reports.excel_exporter import generate_fixed_income_risk_report
from engines import fixed_income_engine as fi

STATE = "bond_portfolio_inputs"
SAMPLE = Path(__file__).resolve().parents[1] / "data/sample_bonds.csv"
MODES = ("Solve YTM from clean price", "Audit supplied YTM against quote")


def read_bonds(payload):
    return fi.load_bond_data(SAMPLE) if payload is None else pd.read_csv(BytesIO(payload))


def capture_upload(key):
    uploaded = st.session_state[key]
    reset()
    if uploaded is not None:
        st.session_state[STATE].update(payload=uploaded.getvalue(), name=uploaded.name)


def reset():
    old = st.session_state[STATE]
    st.session_state[STATE] = {"revision": old["revision"] + 1}


def render(state):
    saved = st.session_state.setdefault(STATE, {"revision": 0})
    prefix = f"bond_{saved['revision']}_"
    st.title(tr("Bond portfolio risk", "Risque obligataire contractuel"))
    st.caption(tr("Upload contractual bond terms. Coupon and yield are decimals. Prices and accrual are points per 100 of nominal.",
                  "Importer les contrats obligataires. Coupon et rendement en décimal. Prix et intérêts courus en points pour 100 de nominal."))
    # Keep the uploader across a replacement, rotate it on an explicit sample reset.
    key = "bond_upload_" + str(st.session_state.get("bond_upload_version", 0))
    st.file_uploader(tr("Bond CSV", "CSV obligataire"), type=["csv"], key=key, on_change=capture_upload, args=(key,))
    if "name" in saved:
        st.info(tr("User-provided, unverified", "Données fournies, non vérifiées") + " · " + saved["name"])
        if st.button(tr("Use synthetic sample", "Utiliser l’exemple synthétique"), key="bond_sample"):
            reset()
            st.session_state["bond_upload_version"] = st.session_state.get("bond_upload_version", 0) + 1
            st.rerun()
    else:
        st.info(tr("Synthetic sample", "Exemple synthétique"))
    try:
        bonds = read_bonds(saved.get("payload"))
    except (ValueError, UnicodeError) as exc:
        st.error(str(exc))
        return
    with st.expander(tr("CSV fields and source data", "Champs CSV et données source")):
        st.code(", ".join(fi.REQUIRED_BOND_COLUMNS))
        st.dataframe(bonds)

    def choice(name, label, options, default, labels=None):
        saved[name] = st.selectbox(label, options, index=options.index(saved.get(name, default)),
                                   key=prefix+name, format_func=(labels or {}).get if labels else str)
        return saved[name]

    saved["date"] = st.date_input(tr("Valuation / settlement date", "Date de valorisation / règlement"),
                                  value=saved.get("date", date.today()), key=prefix+"date")
    mode_labels = {MODES[0]: tr("Solve YTM", "Calculer le rendement implicite"),
                   MODES[1]: tr("Audit supplied YTM", "Auditer le rendement fourni")}
    mode = saved["mode"] = st.radio(
        tr("Yield convention", "Convention de rendement"), MODES,
        index=MODES.index(saved.get("mode", MODES[0])), format_func=mode_labels.get,
        key=prefix+"mode", horizontal=True,
    )
    day = choice("day", tr("Default day count", "Base de calcul par défaut"), ["ACT/ACT","ACT/365F","30/360"], "ACT/ACT")
    policy = choice("policy", tr("When-issued policy", "Titres avant émission"), ["Flag","Reject"], "Flag",
                    {"Flag":tr("Flag", "Signaler"), "Reject":tr("Reject", "Rejeter")})
    saved["tol"] = st.number_input(tr("Tolerance (points per 100)", "Tolérance (points pour 100)"), min_value=0.,
                                   value=saved.get("tol", .01), step=.01, format="%.4f", key=prefix+"tol")
    st.caption(tr("Dates follow contractual maturity and coupon frequency. CSV day-count overrides take precedence.",
                  "Les dates suivent la maturité et la fréquence contractuelles. La base du CSV prime sur le défaut."))
    try:
        local = fi.calculate_bond_risk_metrics(bonds, valuation_date=saved["date"], pricing_mode=mode,
                    default_day_count_convention=day, when_issued_policy=policy, reconciliation_tolerance_per_100=saved["tol"])
        currencies = sorted(local.currency.str.upper().unique())
        base = choice("base", tr("Base currency", "Devise de base"), currencies, "EUR" if "EUR" in currencies else currencies[0])
        st.caption(tr("Manual FX assumptions. Enter base currency units per local unit.",
                      "Hypothèses de change manuelles. Saisir les unités de devise de base pour une unité locale."))
        rates = {base: 1.}
        for ccy in currencies:
            if ccy != base:
                pair = f"{ccy}_{base}"
                default = {("USD","EUR"): .92, ("EUR","USD"): 1.087}.get((ccy,base), 1.)
                saved[pair] = st.number_input(f"1 {ccy} → {base}", min_value=.000001, value=saved.get(pair,default),
                                              step=.01, format="%.6f", key=prefix+pair)
                rates[ccy] = saved[pair]
        risk = fi.apply_fx_conversion(local, base_currency=base, fx_rates=rates)
        summary = fi.summarize_portfolio(risk, base_currency=base)
    except (ValueError, TypeError, OverflowError) as exc:
        st.error(str(exc))
        return
    a,b,c = st.columns(3)
    a.metric(tr("Full market value", "Valeur coupon couru inclus"), f"{summary.total_full_market_value:,.2f} {base}")
    b.metric(f"DV01 ({base}/bp)", f"{summary.total_dv01:,.2f}")
    c.metric(f"CS01 ({base}/bp)", f"{risk.cs01_base.sum():,.2f}")
    st.caption(tr("Reconciled quotes", "Prix réconciliés") + f" · {risk.price_reconciled.sum()}/{len(risk)}")
    if not risk.price_reconciled.all():
        st.warning(tr("Quote/YTM mismatch. Inspect model and quoted prices below.",
                      "Écart prix/rendement. Comparer le prix du modèle et la cotation ci-dessous."))
    if risk.schedule_status.str.contains("When-issued").any():
        st.warning(tr("When-issued contracts included", "Contrats avant émission inclus"))
    st.subheader(tr("Contract pricing and risk", "Valorisation et risque par contrat"))
    st.dataframe(risk)
    st.subheader(tr("Currency exposures", "Expositions par devise"))
    currency = fi.build_currency_exposure_table(risk)
    st.dataframe(currency)
    st.subheader(tr("Contractual DV01 buckets", "DV01 par tranche contractuelle"))
    buckets = fi.calculate_dv01_by_bucket(risk)
    st.dataframe(buckets)
    st.subheader(tr("Credit curve exposure", "Exposition par courbe de crédit"))
    st.caption(tr("Eligible CS01 uses direct +1 bp cash-flow repricing. Parallel spread proxy; no OAS adjustment.",
                  "Le CS01 éligible revalorise les flux après +1 pb de spread parallèle, sans ajustement OAS."))
    credit = fi.build_credit_spread_exposure_table(risk)
    st.dataframe(credit)

    st.subheader(tr("Scenario P&L", "P&L des scénarios"))
    st.caption(tr("Rate scenarios apply duration and convexity to full values in base currency using contractual maturity buckets. Spread stress scales eligible CS01 by the curve shock.",
                  "Les scénarios de taux appliquent duration et convexité aux valeurs coupon couru inclus en devise de base, par tranche contractuelle. Le stress crédit applique le choc de chaque courbe au CS01 éligible."))
    bucket_note = tr(
        "Steepener shocks are +10/+15/+25/+35 bp across 0–2Y, 2–5Y, 5–10Y and 10Y+. The flattener reverses that sequence. Each bond receives one bucket shock. These are whole-bond approximations, not key-rate DV01s.",
        "Chocs de pentification de +10/+15/+25/+35 pb sur 0–2 ans, 2–5 ans, 5–10 ans et 10 ans et plus. L’aplatissement inverse cet ordre. Chaque obligation reçoit un choc unique par tranche, sans calcul de sensibilité aux nœuds de courbe.",
    )
    st.caption(bucket_note)
    shocks = {}
    for curve in sorted(risk.loc[risk.credit_spread_eligible, "credit_curve_key"].unique()):
        field = "spread_" + curve
        shocks[curve] = saved[field] = st.number_input(
            f"{curve} · " + tr("spread shock (bp)", "choc de spread (pb)"),
            value=saved.get(field, 50.), step=5., key=prefix+field)
    scenarios = fi.calculate_scenario_pnl(risk, credit_spread_shocks_bps=shocks)
    worst = fi.identify_worst_scenario(scenarios)
    commentary = fi.generate_fixed_income_commentary(risk, buckets, scenarios)
    st.dataframe(scenarios)
    st.metric(tr("Worst scenario", "Pire scénario") + " · " + worst["scenario_name"],
              f"{worst['estimated_pnl']:,.2f} {base}")
    with st.expander(tr("Desk commentary", "Commentaire de risque")):
        for line in commentary:
            st.text(line)

    st.subheader(tr("DV01 hedge and linear sensitivity", "Couverture DV01 et sensibilité linéaire"))
    field = "hedge_" + base
    saved[field] = st.number_input(tr("Hedge DV01 per unit", "DV01 unitaire de couverture") + f" ({base}/bp)",
                                   min_value=0., value=saved.get(field, 75.), step=5., key=prefix+field)
    if saved[field] <= 0:
        st.error(tr("Hedge DV01 must be positive.", "Le DV01 de couverture doit être positif."))
        return
    units = fi.calculate_hedge_units(summary.total_dv01, saved[field])
    saved["move"] = st.slider(tr("Parallel yield move (bp)", "Choc parallèle (pb)"),
                              -100, 100, saved.get("move", 25), 5, key=prefix+"move")
    linear = fi.estimate_pnl_from_yield_move(summary.total_dv01, saved["move"])
    st.metric(tr("Approximate offsetting units", "Unités de couverture approximatives"), f"{units:,.2f}")
    st.metric(tr("Linear P&L", "P&L linéaire"), f"{linear:,.2f} {base}")
    st.caption(tr("Educational hedge size. Linear P&L uses −DV01 × yield move in bp and omits convexity.",
                  "Dimensionnement indicatif. Le P&L linéaire vaut −DV01 × choc en pb et exclut la convexité."))
    notes = [
        bucket_note,
        "Source: " + ("User-provided, unverified: " + saved["name"] if "name" in saved else "Synthetic sample"),
        f"Valuation / settlement: {saved['date']}; pricing: {mode}; default day count: {day}; when-issued: {policy}; tolerance: {saved['tol']} points per 100.",
        f"Base: {base}. FX in base units per local unit: {rates}.",
        f"Eligible credit curve shocks (bp): {shocks}. Credit P&L is linear in repriced CS01.",
        f"Educational hedge: {units} units at {saved[field]} {base}/bp per unit. Linear P&L at {saved['move']} bp: {linear} {base}.",
    ]
    report = dict(summary=fi.portfolio_summary_to_dict(summary), risk_df=risk, bucket_df=buckets,
                  scenario_df=scenarios, commentary=commentary+notes, currency_df=currency, credit_exposure_df=credit)
    st.download_button(tr("Download fixed income report", "Télécharger le rapport obligataire"),
                       lambda: generate_fixed_income_risk_report(**report), "fixed_income_risk_report.xlsx",
                       on_click="ignore", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key=prefix+"report")
