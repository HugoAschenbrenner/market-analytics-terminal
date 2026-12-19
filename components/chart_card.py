import plotly.graph_objects as go
import streamlit as st
from core.i18n import t
from core.charting import chart
from services.market_data import curve_overlay

def curve_chart(state,history=False,height=280):
    _draw_curves(state.market.curves, history, height, state.ui.language, state.ui.theme)


@st.cache_data(scope='session', max_entries=4, show_spinner=False)
def _draw_curves(curves, history, height, language, theme):
    fig=go.Figure()
    for currency,payload in curves.items():
        for days,label in ([(0,'latest'),(7,'week'),(30,'month')] if history else [(0,'latest')]):
            series=curve_overlay(payload,days)
            if series is not None:
                fig.add_scatter(x=series.index,y=series.values,name=f'{currency} · {t(label)}' if history else currency,line=dict(dash='solid' if days==0 else 'dash' if days==7 else 'dot'))
    fig.update_layout(title=t('curve'),xaxis_title=t('tenor'),yaxis_title=t('yield'))
    chart(fig,height=height)
