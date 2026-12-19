from pathlib import Path
import streamlit as st
import streamlit.components.v2 as components
from core.securities import SECURITIES,TICKER_IDS
from core.market_formatting import level,move
from core.v2_theme import TOKENS
from core.monitor_copy import tr
from services.market_monitor import get_market_service

def _ticker_clicked():
    # Process navigation in the event callback, before the parallel render.
    from components.global_header import open_security
    open_security(st.session_state.market_ticker.get('clicked'))


@st.fragment(run_every=300, parallel=True)
def render_ticker():
    if st.session_state.get('market_ticker', {}).get('clicked') in SECURITIES:
        st.rerun(scope='app')
    data, _ = get_market_service().preview(TICKER_IDS)
    items=[]
    for id,result in data.items():
        s=SECURITIES[id];q=result.value
        from components.market_ui import status_text
        status=status_text(result,s)
        if q:status=q.source+' · '+status
        items.append(dict(id=id,name=s.name,level=level(s,q.price if q else None),move=move(s,q),sign='positive' if q and q.change is not None and q.change>0 else 'negative' if q and q.change is not None and q.change<0 else '',detail=f'{s.name} · {status}'))
    st.caption(tr('Delayed / indicative · ticker refreshes every 5 min · pages refresh on interaction','Différé / indicatif · ticker actualisé toutes les 5 min · pages actualisées lors des interactions'))
    path=Path(__file__).with_name('monitor')
    comp=components.component('mat_market_ticker',html='<div class="ticker" aria-label="Market ticker"></div>',css=(path/'ticker.css').read_text(),js=(path/'ticker.mjs').read_text())
    comp(key='market_ticker',height='content',data={'pending':any(r.status=='pending' for r in data.values()),'items':items,'tokens':TOKENS[st.session_state.terminal.ui.theme]},on_clicked_change=_ticker_clicked, on_progress_change=lambda: None)
