"""Public snapshot isolation, session UI replay and navigation regressions."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from core.models import TerminalState
from core.securities import SECURITIES
from core.state import demo_book
from services import market_data as md
from services.market_monitor import MarketCache, chart_quote


def test_refresh_is_explicit_and_never_uses_another_sessions_revision(monkeypatch):
    context = md.PublicContext()
    monkeypatch.setattr(md, 'load_public_context', context.read)
    calls = []

    def fetch():
        calls.append(1)
        return {('quote', 'SPY'): dict(source='PUBLIC', price=500 + len(calls), as_of='2026-01-15'),
                ('quote', 'EURUSD'): dict(source='PUBLIC', price=1.2)}

    monkeypatch.setattr(md, '_fetch_public_context', fetch)
    a, b = TerminalState(demo_book()), TerminalState(demo_book())
    md.ensure_market(a)
    a.market.provenance['EURUSD'] = dict(price=1.4, source='USER INPUT')
    md.ensure_market(b)
    md.ensure_market(a)
    assert len(calls) == 1 and b.market.fx['EUR'] == 1.2
    a.risk.results['old'] = 1
    md.ensure_market(a, refresh=True)
    assert a.market.fx['EUR'] == 1.4 and not a.risk.results
    md.ensure_market(b, refresh=True)
    assert a.market.revision == b.market.revision == 2
    assert (a.market.spots['SPY'], b.market.spots['SPY']) == (502, 503)
    assert len(calls) == 3


def test_expiry_failure_and_recovery_keep_observation_dates(monkeypatch):
    context = md.PublicContext()
    key = ('curve', 'USD')
    clock = [0.]
    monkeypatch.setattr(md, 'monotonic', lambda: clock[0])
    observations = iter([{key: dict(history=pd.DataFrame([[3.]]), as_of='2026-01-15')},
                         {key: None}, {key: dict(as_of='2026-01-20')}])
    monkeypatch.setattr(md, '_fetch_public_context', lambda: next(observations))
    private_copy = context.read()[key]['history']
    private_copy.iloc[0, 0] = 9.
    assert private_copy.iloc[0, 0] == 9.
    clock[0] = 899.
    assert context.read()[key]['history'].iloc[0, 0] == 3.
    clock[0] = 900.
    last = context.read()[key]
    assert last['stale'] and last['as_of'] == '2026-01-15'
    assert context.read(refresh=True)[key] == dict(as_of='2026-01-20')


def test_overlapping_refreshes_share_one_fetch(monkeypatch):
    context = md.PublicContext()
    started, joined = Event(), Event()
    calls = []

    def clock():
        if started.is_set():
            joined.set()
        return 2. if calls else 1.

    def fetch():
        started.set()
        assert joined.wait(5)
        calls.append(1)
        return {('quote', 'SPY'): {'price': 501.}}

    monkeypatch.setattr(md, 'monotonic', clock)
    monkeypatch.setattr(md, '_fetch_public_context', fetch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(context.read, True)
        assert started.wait(5)
        second = pool.submit(context.read, True)
        assert first.result() == second.result()
        assert first.result() is not second.result()
    assert len(calls) == 1


@pytest.mark.parametrize('ticker, boundary', [('NVDA', '2026-07-14 04:00Z'),
                                              ('NIKKEI', '2026-07-13 15:00Z'),
                                              ('US10Y', '2026-07-14 00:00Z')])
def test_previous_close_precedes_local_midnight(ticker, boundary):
    index = pd.date_range(end=pd.Timestamp(boundary) + pd.Timedelta(hours=1), periods=3, freq='h')
    frame = pd.DataFrame({'close': [101., 102., 103.]}, index=index)
    assert chart_quote(SECURITIES[ticker], (frame, {}, {})).previous_close == 101.


def test_overview_replay_uses_current_inputs_and_preferences():
    app = AppTest.from_file(str(Path('app.py').resolve()), default_timeout=30)
    app.query_params.update(page='overview', security='SPX')
    app.run()

    def charts():
        assert not app.error and not app.exception
        specs = [c.proto.spec for c in app.get('plotly_chart')]
        assert len(specs) == 4
        return specs

    original = charts()
    app.run()
    assert charts() == original
    state = app.session_state.terminal
    state.market.spots['SPY'] += 10
    state.market.revision += 1
    app.run()
    changed = charts()
    assert changed[0] == original[0] and changed[-1] != original[-1]
    app.selectbox(key='global_theme').set_value('light').run()
    light = charts()
    assert light[0] != changed[0]
    app.selectbox(key='global_language').set_value('fr').run()
    assert charts()[0] != light[0]
    assert app.query_params['security'] == ['SPX']
    assert app.query_params['lang'] == ['fr'] and app.query_params['theme'] == ['light']
    assert app.session_state.terminal.market.spots['SPY'] == 560.


def test_ticker_callback_preserves_existing_query_and_book():
    app = AppTest.from_string("""
import streamlit as st
from core.state import get_state
from components.market_ticker import _ticker_clicked
get_state()
st.session_state.market_ticker = {'clicked': 'NVDA'}
_ticker_clicked()
""", default_timeout=30)
    app.query_params.update(page='analytics', lang='fr', theme='light')
    app.run()
    assert not app.exception
    assert app.query_params['page'] == ['security']
    assert app.query_params['security'] == ['NVDA']
    assert app.query_params['lang'] == ['fr'] and app.query_params['theme'] == ['light']
    assert app.session_state.terminal.book.positions.equals(demo_book().positions)


def test_slow_provider_cannot_block_unrelated_cache_keys():
    cache = MarketCache()
    started, release = Event(), Event()

    def slow():
        started.set()
        release.wait(5)
        return 'first'

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(cache.get, 1, slow)
        try:
            assert started.wait(5)
            # These keys used to share one of 32 striped locks.
            other = pool.submit(cache.get, 33, lambda: 'other')
            assert other.result(timeout=2).value == 'other'
        finally:
            release.set()
        assert first.result().value == 'first'


def test_valid_public_snapshot_remains_available_during_refresh(monkeypatch):
    context = md.PublicContext()
    key = ('quote', 'SPY')
    monkeypatch.setattr(md, '_fetch_public_context', lambda: {key: {'price': 500.}})
    context.read()
    started, release = Event(), Event()

    def slow():
        started.set()
        release.wait(5)
        return {key: {'price': 505.}}

    monkeypatch.setattr(md, '_fetch_public_context', slow)
    with ThreadPoolExecutor(max_workers=2) as pool:
        update = pool.submit(context.read, True)
        try:
            assert started.wait(5)
            assert pool.submit(context.read).result(timeout=2)[key]['price'] == 500.
        finally:
            release.set()
        assert update.result()[key]['price'] == 505.
        assert context.read()[key]['price'] == 505.
