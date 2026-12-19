import test from 'node:test';
import assert from 'node:assert/strict';
import board from '../../components/monitor/board.mjs';

function render(saved, ids, ready = false) {
  const events = [];
  let value = saved;
  const previous = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  Object.defineProperty(globalThis, 'localStorage', {configurable: true, value: {
    getItem: () => value,
    setItem: (_, next) => { value = next; }
  }});
  try {
    board({
      parentElement: {querySelector: () => ({dataset: {}})},
      data: {ids, ready},
      setTriggerValue: (key, payload) => events.push([key, payload]),
      setStateValue: () => assert.fail('Unexpected storage failure')
    });
    return {events, value};
  } finally {
    if (previous) Object.defineProperty(globalThis, 'localStorage', previous);
    else delete globalThis.localStorage;
  }
}

test('missing or identical browser defaults require no round trip', () => {
  const ids = ['SPX', 'NVDA'];
  const expected = {events: [], value: JSON.stringify(ids)};
  for (const saved of [null, 'invalid', expected.value]) {
    assert.deepEqual(render(saved, ids), expected);
  }
});

test('restore a custom or empty board before saving changes', () => {
  for (const ids of [[], ['AAPL', 'SPX']]) {
    const saved = JSON.stringify(ids);
    assert.deepEqual(render(saved, ['SPX']), {events: [['loaded', {ids}]], value: saved});
    assert.deepEqual(render(saved, ['NVDA'], true), {events: [], value: '["NVDA"]'});
  }
});
