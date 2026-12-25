'use strict';

const {test} = require('node:test');
const assert = require('node:assert/strict');
const input = require('../input.js');
const model = require('../graph.js');
const data = input.parse(require('../sample.js'), 'csv');
const fields = {time: 'date', group: 'account', text: 'text', label: 'label', cutoff: '2025-06-16', gap_days: 2};
const graph = model.build(data, fields);
const ignore = (...ids) => new Map(ids.map(id => [id, {action: 'ignore', reason: 'Generic template'}]));

test('ranks by the count of disconnected training rows, including gap paths', () => {
  assert.deepEqual([graph.train.length, graph.evaluation.length, graph.baseline.count,
    graph.baseline.exposed, graph.floor], [20, 6, 15, 6, 1]);
  assert.deepEqual(graph.candidates.map(c => [c.id, c.impact]),
    [[1, 6], [7, 4], [20, 1], [15, 0], [11, 0], [12, 0]]);
  const preview = graph.scenario(new Map(), 1);
  assert.deepEqual(preview.changed, [1, 2, 3, 4, 5, 6]);
  assert.deepEqual(model.path(graph, preview.withLink, 2).map(s => [s.row.id, s.link]),
    [[2, 'group'], [1, 'text'], [21, 'group'], [23, null]]);
  assert.deepEqual(model.path(graph, preview.without, 2), []);
  assert.deepEqual(preview.coverage.filter(l => l.without && !l.withLink).map(l => l.name),
    ['Tracking', 'Cold chain']);
});

test('parallel text links must both be ignored, fixed group link always remains', () => {
  const first = graph.scenario(ignore(11), 11);
  assert.equal(first.applied.count, 15);
  assert.deepEqual(model.path(graph, first.without, 11).map(s => s.row.id), [11, 12, 26]);
  const second = graph.scenario(ignore(11), 12);
  assert.equal(second.without.count, 12);
  assert.equal(graph.scenario(ignore(1, 11, 12)).exposed, 3);
  assert.equal(graph.scenario(ignore(...graph.candidates.map(c => c.id))).applied.count, 1);
});

test('UTC microsecond boundaries, trimmed keys and singleton empty groups', () => {
  const source = [
    ['2025-06-01', 7, 'Straße'], ['2025-06-14T00:00:00Z', '', 'x'],
    ['2025-06-14T00:00:00.000001Z', null, 'y'], ['2025-06-16T00:00:00Z', null, '  STRASSE\n'],
    ['2025-06-16T01:00:00.000001+01:00', ' 7 ', 'z'],
  ].map(([date, account, text]) => ({date, account, text}));
  const next = model.build(source, {...fields, cutoff: '2025-06-16T00:00:00.000001Z', label: ''});
  assert.deepEqual(next.train, [1, 2]);
  assert.deepEqual(next.evaluation, [5]);
  assert.equal(next.candidates.length, 1);
  assert.equal(next.candidates[0].impact, 0);
  assert.equal(next.floor, 1);
  assert.throws(() => model.build(source, {...fields, label: 'date'}));
  assert.throws(() => model.build(source, {...fields, label: '', gap_days: -1}));
  assert.throws(() => model.build(source, {...fields, label: '', cutoff: '2025-07-01'}));
});

test('portable review omits source text and rejects unknown, duplicate or stale decisions', async () => {
  const hash = await input.digest(data);
  assert.equal(hash, 'e7196573cd8ee1ea807ae26030ae5a4ac2a82c250bf5bd0afe4e9151eea3a459');
  const choices = ignore(1, 11);
  choices.set(7, {action: 'keep', reason: 'Shared invoice'});
  const review = model.review(graph, hash, choices);
  assert(!JSON.stringify(review).includes(data[0].text));
  assert.deepEqual(model.readReview(review, graph, hash), choices);
  for (const patch of [
    {input_id: 'bad'}, {settings:{...review.settings, gap_days: 0}},
    {choices: [...review.choices, review.choices[0]]}, {choices:[{...review.choices[0], id: 2}]},
    {choices: [{id:1, action:'keep', reason:'   '}]}, {choices:[{...review.choices[0], action:'wrong'}]},
    {choices: [{id:1, action:'keep', reason:'🐇'.repeat(1001)}]}, {unexpected:1}
  ]) assert.throws(() => model.readReview({...review, ...patch}, graph, hash));
});

// Independent slow reference. Iterate over all row pairs until the entire
// evaluation-connected set stops growing.
test('random small graphs agree with exhaustive pairwise closure', () => {
  let seed = 592;
  function rand(limit) {
    seed = Math.imul(1664525, seed) + 1013904223 >>> 0;
    return seed % limit;
  }
  for (let run = 0; run < 100; run++) {
    const rows = Array.from({length:24}, (_, i) => ({
      date: i < 15 ? '2025-06-01' : i < 18 ? '2025-06-15' : '2025-06-20',
      account: String(rand(14) || ''), text: String(rand(16) || '')
    }));
    const next = model.build(rows, {...fields, label:''});
    function oracle(ignored = []) {
      const blocked = new Set(ignored.map(i => rows[i-1].text));
      const found = new Set(rows.slice(18));
      for (const a of found) for (const b of rows) {
        if ((a.account && a.account === b.account) || (a.text && !blocked.has(a.text) && a.text === b.text)) found.add(b);
      }
      return rows.slice(0,15).filter(r => found.has(r)).length;
    }
    assert.equal(next.baseline.count, oracle());
    const several = next.candidates.filter(() => rand(2)).map(c => c.id);
    assert.equal(next.scenario(ignore(...several)).applied.count, oracle(several));
    for (const c of next.candidates) assert.equal(next.baseline.count - c.impact, oracle([c.id]));
  }
});
