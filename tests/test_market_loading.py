"""Bounded public reads, progressive display and cache expiry."""
from datetime import datetime, timedelta, timezone
import json
from threading import Event

from services import market_monitor as monitor
from components.market_ui import status_text
from core.securities import SECURITIES


def _payload():
    return json.dumps({'chart': {'result': [{
        'timestamp': [1736179200, 1736265600],
        'indicators': {'quote': [{'close': [101., 102.]}]}
    }]}})


def test_preview_shares_inflight_jobs_and_spark_history(monkeypatch):
    release = Event()
    calls = []

    def read(url):
        calls.append(url)
        if 'GSPC' in url:
            release.wait(5)
        return _payload()

    monkeypatch.setattr(monitor, 'request_text', read)
    service = monitor.MarketService()
    try:
        # A cached neighbour must not have to wait for the missing instrument.
        assert service.quote('NVDA').value.price == 102.
        for _ in range(2):
            rows, sparks = service.preview(['SPX', 'NVDA'], sparklines=True)
            assert rows['SPX'].status == 'pending' and rows['SPX'].value is None
            assert rows['NVDA'].status == 'cached'
            assert sparks == {'NVDA': [101., 102.]}
        assert len(service.cache.pending) == 1
    finally:
        release.set()
    assert service.quote('SPX').value.price == 102.
    assert len(calls) == 2


def test_pending_stale_recovery_and_failure_backoff(monkeypatch):
    clock = [datetime(2026, 1, 15, tzinfo=timezone.utc)]
    service = monitor.MarketService(monitor.MarketCache(lambda: clock[0]))
    monkeypatch.setattr(monitor, 'request_text', lambda url: _payload())
    first = service.quote('NVDA')
    clock[0] += timedelta(seconds=301)
    release = Event()

    def fail(url):
        release.wait(5)
        raise OSError()

    monkeypatch.setattr(monitor, 'request_text', fail)
    try:
        rows, _ = service.preview(['NVDA'])
        pending = rows['NVDA']
        assert pending.status == 'pending' and pending.value.observed_at == first.value.observed_at
        assert 'Refreshing' in status_text(pending, SECURITIES['NVDA'])
    finally:
        release.set()
    stale = service.quote('NVDA')
    assert stale.status == 'stale' and stale.retrieved_at == first.retrieved_at
    monkeypatch.setattr(monitor, 'request_text', lambda url: _payload())
    assert service.preview(['NVDA'])[0]['NVDA'].status == 'stale'
    clock[0] += timedelta(seconds=61)
    assert service.quote('NVDA').status == 'fresh'


def test_unavailable_preview_has_no_price_or_sparkline():
    service = monitor.MarketService()
    assert service.quote('SPX').status == 'unavailable'
    rows, sparks = service.preview(['SPX'], sparklines=True)
    assert rows['SPX'].value is None and not sparks
    assert rows['SPX'].status == 'unavailable'


def test_failed_book_refresh_does_not_redate_prior_snapshot(monkeypatch):
    from services import market_data
    context = market_data.PublicContext()
    key = ('quote', 'SPY')
    context.latest = (0, {key: {'price': 500., 'as_of': '2025-01-03'}, 'retrieved_at': '2025-01-04'})
    monkeypatch.setattr(market_data, '_fetch_public_context', lambda: {key: None})
    result = context.read(refresh=True)
    assert result['retrieved_at'] == '2025-01-04'
    assert result[key]['as_of'] == '2025-01-03' and result[key]['stale']


def test_future_book_quote_is_rejected(monkeypatch):
    import pytest
    from services import market_data
    payload = json.loads(_payload())
    payload['chart']['result'][0]['timestamp'][-1] = int((datetime.now(timezone.utc) + timedelta(days=1)).timestamp())
    monkeypatch.setattr(market_data, 'read_url', lambda url: json.dumps(payload))
    with pytest.raises(ValueError, match='Future'):
        market_data.fetch_quote('SPY')
