"""Opt-in connected check. Run from the repository root with python -m tests.connected_market_smoke."""
from datetime import datetime, timedelta, timezone
from math import isfinite
from time import perf_counter
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

import numpy as np

from core.models import TerminalState
from core.state import demo_book
from services import market_data
from services.market_monitor import MarketService


def historical_coverage(history):
    """Allow holidays and the 756-row cap, reject short samples and large gaps."""
    dates = history.index
    return (list(history.columns) == market_data.TENORS and 700 <= len(history) <= 756
            and dates.is_unique and dates.is_monotonic_increasing
            and (dates[-1] - dates[0]).days >= 1000
            and (dates[1:] - dates[:-1]).max() <= timedelta(days=10)
            and np.isfinite(history.to_numpy()).all())


def check():
    failures = []
    now = datetime.now(timezone.utc)
    previous = {}

    def verify(resource, source, stamp, price, good, phase='monitor'):
        valid = good and isfinite(price) and now - timedelta(days=7) <= stamp <= now + timedelta(minutes=5)
        key = f'{phase} {resource}'
        # Demo and stale dates cannot set a lower bound for a recovered feed.
        # An invalid first read still fails the gate independently.
        if phase == 'initial' and valid:
            previous[resource] = stamp
        elif phase == 'refresh' and resource in previous:
            valid = valid and stamp >= previous[resource]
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
        provider = 'Yahoo Finance' if symbol == 'SPY' else 'US Treasury'
        verify(symbol, q.source, q.observed_at, q.price,
               result.status == 'fresh' and q.source.startswith(provider))

    fetch_curve = market_data.fetch_curve

    def trace_curve(code):
        started = perf_counter()
        try:
            curve = fetch_curve(code)
        except Exception as exc:
            reason = exc if hasattr(exc, 'code') else getattr(exc, 'reason', exc)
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
        urls = [urlsplit(call.args[0]) for call in reads.call_args_list]
        symbols = [unquote(u.path.rsplit('/', 1)[-1]) for u in urls
                   if u.hostname == 'query1.finance.yahoo.com']
        if (len(urls) != 8 or sorted(symbols) != sorted(market_data.SYMBOLS.values())
                or sum(u.hostname == 'fred.stlouisfed.org' for u in urls) != 1
                or sum(u.hostname == 'data-api.ecb.europa.eu' for u in urls) != 1):
            failures.append('book request set')
        if state.market.revision != (2 if refresh else 1):
            failures.append('book revision')
        marker = 'refresh' if refresh else 'initial'
        print(marker, 'reads', reads.call_count, 'revision', state.market.revision, f'{perf_counter()-start:.2f}s')
        for code in ('USD', 'EUR'):
            curve = state.market.curves[code]
            history = curve['history']
            stamp = history.index[-1].to_pydatetime().replace(tzinfo=timezone.utc)
            print(marker, code, 'rows', len(history), 'from', history.index[0].date(),
                  'to', stamp.date(), curve['source'], curve['basis'])
            provider, basis = (('ECB AAA', 'zero_coupon') if code == 'EUR' else
                               ('Federal Reserve H.15 / FRED', 'constant_maturity'))
            ok = (curve['source'] == 'PUBLIC' and not curve.get('stale') and
                  curve['provider'] == provider and curve['basis'] == basis and
                  historical_coverage(history) and
                  curve['as_of'] == stamp.date().isoformat())
            verify(f'{code} 10Y (%)', curve['provider'], stamp, history.iloc[-1][10], ok, marker)
        for symbol in market_data.SYMBOLS:
            quote = state.market.provenance[symbol]
            stamp = datetime.fromisoformat(quote['as_of'])
            if stamp.tzinfo is None:  # Date-only demo records must still be logged as failures.
                stamp = stamp.replace(tzinfo=timezone.utc)
            verify(symbol, quote['provider'], stamp, quote['price'],
                   quote['source'] == 'PUBLIC' and quote['provider'] == 'Yahoo Finance'
                   and not quote.get('stale') and quote['price'] > 0, marker)
    if failures:
        raise SystemExit('Live gate incomplete: ' + ', '.join(dict.fromkeys(failures)))
    print('Live gate passed')


if __name__ == '__main__':
    check()
