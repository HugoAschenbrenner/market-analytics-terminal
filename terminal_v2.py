from importlib import import_module

import streamlit as st
from core.state import get_state
from core.i18n import t, error_message
from components.global_header import global_header, footer

# Public slugs are mapped explicitly because some differ from the module name.
PAGE_MODULES = {
    'welcome': 'welcome',
    'overview': 'overview',
    'markets': 'market_monitor',
    'analytics': 'markets',
    'security': 'security',
    'world': 'world',
    'news': 'news',
    'board': 'board',
    'risk': 'risk_lab',
    'derivatives': 'derivatives_lab',
    'financing': 'financing',
    'equity-derivatives': 'equity_derivatives',
    'structured-products': 'structured_lab',
}


def render():
    state=get_state()
    book_pages=('overview','analytics','risk','derivatives','financing','structured-products')
    global_header(state)
    if state.ui.page in book_pages or state.ui.page=='equity-derivatives':
        context=st.session_state.get('security_context')
        if context:
            from core.monitor_copy import tr
            from components.global_header import open_security
            st.button(tr('← Return to security: ','← Retour à la fiche : ')+context,key='return_security',on_click=open_security,args=(context,))
    if state.ui.page in book_pages:
        from components.book_editor import book_selector
        from services.market_data import ensure_market
        from core.state import change_base_currency
        from core.monitor_copy import tr
        base = book_selector(state)
        refresh = st.session_state.get('refresh_market', False)
        if refresh or not state.market.curves:
            status = st.empty()
            if refresh:
                status.info(tr('Refreshing market data… Displayed figures are from the previous snapshot.',
                               'Actualisation en cours… Les chiffres affichés proviennent du relevé précédent.'))
                ensure_market(state, refresh=True)
                st.session_state.refresh_market = False
            else:
                status.info(tr('Loading market data…', 'Chargement des données de marché…'))
                ensure_market(state)
            status.empty()
        if base != state.book.base_currency:
            change_base_currency(state, base)
        from components.education import render_workspace_guide
        render_workspace_guide(state)
    try:
        page = import_module('app_pages.' + PAGE_MODULES[state.ui.page])
        page.render(state)
    except (ValueError,KeyError,TypeError) as exc:
        st.error(error_message(exc))
    if state.ui.page in book_pages:
        from components.report_download import render_reports
        render_reports(state)
    footer()
