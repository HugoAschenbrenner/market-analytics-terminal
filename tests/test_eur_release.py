"""Offline release checks for Analytics and the connected history guard."""
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from services import market_data as md


def test_eur_analytics_demo_recovery_and_stale_refresh(monkeypatch):
    context = md.PublicContext()
    monkeypatch.setattr(md, 'load_public_context', context.read)
    dates = pd.bdate_range(end='2026-09-08', periods=756)
    csv = 'TIME_PERIOD,DATA_TYPE_FM,OBS_VALUE\n' + '\n'.join(
        f'{day.date()},SR_{y}Y,{2+y/100}' for day in dates for y in md.TENORS)
    requests = []

    def fixture(url):
        if 'data-api.ecb.europa.eu' in url:
            requests.append(url)
            if len(requests) == 2:
                return csv
        raise TimeoutError()

    monkeypatch.setattr(md, 'read_url', fixture)
    app = AppTest.from_file(str(Path('app.py').resolve()), default_timeout=30)
    app.query_params.update(page='analytics')
    app.run()

    def eur():
        assert not app.exception and not app.error
        return app.session_state.terminal.market.curves['EUR']

    def refresh():
        next(b for b in app.button if b.label == 'Refresh context').click().run()

    assert eur()['source'] == 'SYNTHETIC'
    assert any('Synthetic inputs' in c.value and 'EUR' in c.value for c in app.caption)
    refresh()
    live = eur()
    assert live['source'] == 'PUBLIC' and live['provider'] == 'ECB AAA'
    assert live['basis'] == 'zero_coupon' and live['as_of'] == '2026-09-08'
    assert any('ECB AAA' in c.value and live['as_of'] in c.value for c in app.caption)
    assert len(live['history']) == 756 and len(app.get('plotly_chart')) == 3
    assert next(m.value for m in app.metric if m.label.startswith('EUR 2s10s')) == '8.0 / 25.0 bp'
    refresh()
    old = eur()
    assert old['stale'] and old['as_of'] == live['as_of']
    pd.testing.assert_frame_equal(old['history'], live['history'])
    assert any('Refresh failed' in c.value and 'EUR' in c.value for c in app.caption)
    assert len(requests) == 3 and len(set(requests)) == 1


def test_release_check_rejects_diagnostic_samples_and_incomplete_histories():
    from tests.connected_market_smoke import historical_coverage
    history = pd.DataFrame(2., index=pd.bdate_range(end='2026-09-08', periods=756),
                           columns=md.TENORS)
    assert historical_coverage(history)
    assert not historical_coverage(history.tail(5))
    assert not historical_coverage(history.drop(history.index[200:220]))
    assert not historical_coverage(history.drop(columns=30))
    history.iloc[-1, 0] = float('nan')
    assert not historical_coverage(history)
