import html
import plotly.express as px
import streamlit as st
from core.i18n import t
from core.charting import chart
from components.kpi_card import kpis
from components.formula_panel import view_data
from components.data_status import market_strip
from components.chart_card import curve_chart
from services.book_risk import book_risk
from engines.desk_scenario_engine import scenario_summary

# Only cache the rendered bars. Revalue the book and stress scenarios before
# every lookup. Language and theme also affect the Plotly output.
@st.cache_data(scope='session', max_entries=12, show_spinner=False)
def _bar(series, title, x_label, language, theme):
    x, y = series.columns
    labels = {x: t(x_label), y: t('risk_contribution' if y == 'contribution' else y)}
    fig = px.bar(series, x=x, y=y, title=t(title), labels=labels)
    if y == 'contribution':
        fig.update_yaxes(tickformat='.1%')
    chart(fig, height=250)


def render(state):
    market_strip(state)
    risk=book_risk(state); frame=risk['marks']
    stress=scenario_summary(frame,state.market,state.book)
    worst=stress.loc[stress.pnl.idxmin()]
    kpis([('nav',risk['nav']),('es',float(risk['es'])),('dv01',float(frame.dv01.sum())),('vega',float(frame.vega.sum())),('worst_loss',float(worst.pnl)),('liquidity',float(stress.liquidity.max()))])
    st.caption(t('explain.overview_units',currency=state.book.base_currency,confidence=state.risk.confidence,horizon=state.risk.horizon))
    st.caption(t('risk.synthetic'))
    a,b=st.columns(2)
    with a: curve_chart(state,height=250)
    with b:
        _bar(risk['contributions'][['id', 'contribution']], 'risk_contribution', 'position', state.ui.language, state.ui.theme)
    a,b=st.columns(2)
    with a:
        display = stress[['scenario', 'pnl']].assign(scenario=stress.scenario.map(t))
        _bar(display, 'stress', 'scenario', state.ui.language, state.ui.theme)
    with b:
        _bar(frame[['ticker', 'delta_cash']], 'delta_cash', 'position', state.ui.language, state.ui.theme)
    st.subheader(t('top_risks'))
    gross=frame.market_value.abs().sum(); largest=frame.loc[frame.market_value.abs().idxmax()]
    insights=[t('insight.concentration',asset=largest.ticker,weight=abs(largest.market_value)/gross),t('insight.stress',scenario=t(worst.scenario),loss=worst.pnl/risk['nav'])]
    total_dv=frame.dv01.abs().sum()
    if total_dv: insights.append(t('insight.dv01',share=frame.loc[frame.maturity>=10,'dv01'].abs().sum()/total_dv))
    if (frame.asset_class=='Option').any(): insights.append(t('insight.gamma',gamma=frame.gamma_cash_1pct.sum()))
    for insight in insights: st.markdown(f'<div class="risk-line">{html.escape(insight)}</div>',unsafe_allow_html=True)
    from components.lab_dashboard import render_lab_dashboard
    render_lab_dashboard()
    view_data(frame)
