"""Opt-in connected check. Run from the repository root with python -m tests.connected_market_smoke."""
from datetime import datetime, timedelta, timezone
from math import isfinite
from time import perf_counter
from unittest.mock import patch

from core.models import TerminalState
from core.state import demo_book
from services import market_data
from services.market_monitor import MarketService


def check():
    failures = []
    now = datetime.now(timezone.utc)

    def verify(key, source, stamp, price, good):
        valid = good and isfinite(price) and now - timedelta(days=7) <= stamp <= now + timedelta(minutes=5)
        print(f'{key} | {source} | {stamp.isoformat()} | {price:g} | {"OK" if valid else "FAIL"}')
        if not valid:
            failures.append(key)

    service = MarketService()
    for symbol in ('SPY', 'US10Y'):
        result = service.quote(symbol)
        q = result.value
        if not q:
            print(symbol, result.status)
            failures.append(symbol)
            continue
        verify(symbol, q.source, q.observed_at, q.price, result.status == 'fresh')

    fetch_curve = market_data.fetch_curve

    def trace_curve(code):
        started = perf_counter()
        try:
            curve = fetch_curve(code)
        except Exception as exc:
            reason = getattr(exc, 'reason', exc)
            print(f'Curve {code} | {type(reason).__name__} | HTTP {getattr(exc, "code", "n/a")} | '
                  f'{perf_counter()-started:.2f}s')
            raise
        print(f'Curve {code} | {len(curve["history"])} complete rows | {perf_counter()-started:.2f}s')
        return curve

    state = TerminalState(demo_book())
    for refresh in (False, True):
        start = perf_counter()
        with (
            patch.object(market_data, 'read_url', wraps=market_data.read_url) as reads,
            patch.object(market_data, 'fetch_curve', trace_curve),
        ):
            market_data.ensure_market(state, refresh=refresh)
        if len({call.args[0] for call in reads.call_args_list}) != 8 or reads.call_count != 8:
            failures.append('book request count')
        if state.market.revision != (2 if refresh else 1):
            failures.append('book revision')
        marker = 'refresh' if refresh else 'initial'
        print(marker, 'reads', reads.call_count, 'revision', state.market.revision, f'{perf_counter()-start:.2f}s')
        for code in ('USD', 'EUR'):
            curve = state.market.curves[code]
            history = curve['history']
            stamp = history.index[-1].to_pydatetime().replace(tzinfo=timezone.utc)
            ok = (curve['source'] == 'PUBLIC' and not curve.get('stale') and
                  list(history.columns) == market_data.TENORS and len(history) >= 2 and
                  curve['as_of'] == stamp.date().isoformat())
            verify(f'{marker} {code} 10Y (%)', curve['provider'], stamp, history.iloc[-1][10], ok)
        quote = state.market.provenance['SPY']
        stamp = datetime.fromisoformat(quote['as_of']).astimezone(timezone.utc)
        verify(f'{marker} SPY', quote['provider'], stamp, quote['price'],
               quote['source'] == 'PUBLIC' and not quote.get('stale'))
        incomplete = [k for k, v in state.market.provenance.items()
                      if v['source'] != 'PUBLIC' or v.get('stale')]
        if incomplete:
            print('Incomplete book quotes', ', '.join(incomplete))
            failures.extend(incomplete)
    if failures:
        raise SystemExit('Live gate incomplete: ' + ', '.join(dict.fromkeys(failures)))
    print('Live gate passed')


if __name__ == '__main__':
    check()
