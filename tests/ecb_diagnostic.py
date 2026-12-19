"""One bounded ECB comparison for the release review. Never supplies app data."""
from io import StringIO
from time import perf_counter
from unittest.mock import patch

import pandas as pd

from services import market_data as md


def probe(label, url, timeout=5, single=False):
    started = perf_counter()
    status, size = 'none', 0
    open_url = md.urlopen

    def observe(request, **kwargs):
        nonlocal status
        kwargs['timeout'] = timeout
        response = open_url(request, **kwargs)
        status = response.status
        return response

    try:
        with patch.object(md, 'urlopen', observe):
            data = md.read_url(url)
        size = len(data.encode('utf-8'))
        rows = pd.read_csv(StringIO(data))
        if single:
            frame = rows.set_index(pd.to_datetime(rows.TIME_PERIOD))[['OBS_VALUE']].dropna().sort_index()
            if not rows.KEY.str.endswith('.SR_10Y').all():
                raise ValueError('Wrong series')
        else:
            frame = md.parse_ecb_csv(data)
        result = (f'raw={len(rows)} aligned={len(frame)} first={frame.index[0].date()} '
                  f'last={frame.index[-1].date()} 10Y={float(frame.iloc[-1][10]) if not single else float(frame.iloc[-1, 0]):g}')
        return frame
    except Exception as exc:
        status = getattr(exc, 'code', status)
        result = type(getattr(exc, 'reason', exc)).__name__
        return None
    finally:
        print(f'ECB probe {label} timeout={timeout} HTTP={status} bytes={size} '
              f'elapsed={perf_counter()-started:.2f}s {result}', flush=True)


def compare():
    with patch.object(md, 'read_url', side_effect=OSError) as read:
        try:
            md.fetch_curve('EUR')
        except OSError:
            pass
    full = read.call_args.args[0]
    prefix = full.split('&startPeriod=')[0]
    probe('short', prefix + '&lastNObservations=5')
    candidate = probe('003', full)
    main = probe('main', full.replace('&detail=dataonly', ''))
    if candidate is not None and main is not None:
        print('ECB probe equal histories', candidate.equals(main))
    if candidate is None and main is None:
        single = full.split('SR_1Y+')[0] + 'SR_10Y?' + full.split('?')[1]
        probe('10Y', single, single=True)
        if probe('extended', full, timeout=15) is None:
            probe('history-count', prefix + '&lastNObservations=800', timeout=10)


if __name__ == '__main__':
    compare()
