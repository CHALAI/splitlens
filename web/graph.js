/* A row belongs to at most two hyperedges. Visiting each bucket once per
 * traversal preserves every alternative path without building pairwise links. */
const SplitGraph = ((input) => {
  'use strict';

  function build(source, fields) {
    const {time, group, text, label, gap_days} = fields;
    const cutoff = input.stamp(fields.cutoff);
    const names = [time, group, text];
    if (label) names.push(label);
    if (names.some(n => !n || !input.trim(n)) || new Set(names).size !== names.length) {
      throw new Error('Choose a different column for each field.');
    }
    if (!Number.isInteger(gap_days) || gap_days < 0 || gap_days > 3652058) {
      throw new Error('Enter a whole number of gap days, zero or greater.');
    }
    // Lexicographic order works after normalizing to UTC with fixed precision.
    const stampKey = stamp => stamp.replace(/(\.\d{6})?Z$/, (_, f) => f || '.000000');
    const end = stampKey(cutoff);
    const day = new Date(end.slice(0, 10));
    day.setUTCDate(day.getUTCDate() - gap_days);
    if (!(day.getUTCFullYear() >= 1)) throw new Error('The gap precedes year 1.');
    const start = day.toISOString().slice(0, 10) + end.slice(10);
    const groups = new Map(), texts = new Map(), buckets = [];
    function join(map, key, id) {
      if (!key) return -1;
      if (!map.has(key)) map.set(key, buckets.push([]) - 1);
      const index = map.get(key);
      buckets[index].push(id);
      return index;
    }

    const rows = [null], train = [], evaluation = [];
    let emptyGroup = 0, emptyText = 0;
    for (const data of source) {
      const id = rows.length;
      function field(name, role) {
        if (!Object.hasOwn(data, name)) throw new Error(`Row ${id} is missing the ${role} field.`);
        const value = data[name] ?? '';
        if (role !== 'text' && Number.isSafeInteger(value)) return String(value);
        if (typeof value !== 'string') throw new Error(`Invalid ${role} value in row ${id}.`);
        return role === 'text' ? value : input.trim(value);
      }
      const date = field(time, 'time');
      let when;
      try { when = stampKey(input.stamp(date)); }
      catch { throw new Error(`Invalid date in row ${id}. Use YYYY-MM-DD or a timestamp with seconds and a time zone.`); }
      const raw = field(text, 'text'), normalized = input.normalize(raw);
      const key = field(group, 'group'), tag = label ? field(label, 'label') : '';
      if (label && !tag) throw new Error(`Missing label in row ${id}. Fill it or choose no label.`);
      if (!key) emptyGroup++;
      if (!normalized) emptyText++;
      const split = when < start ? 'train' : when < end ? 'gap' : 'eval';
      if (split === 'train') train.push(id);
      if (split === 'eval') evaluation.push(id);
      rows.push({id, date, split, key, tag, raw,
        group: join(groups, key, id), text: join(texts, normalized, id)});
    }
    if (!train.length || !evaluation.length) throw new Error(
      'Choose a cutoff and gap that leave at least one row in both training and evaluation.');

    const candidates = [];
    for (const index of texts.values()) {
      const members = buckets[index];
      if (members.length < 2) continue;
      const distinct = new Set(members.map(id => rows[id].group < 0 ? -id : rows[id].group));
      if (distinct.size > 1) candidates.push({id: members[0], members, groups: distinct.size});
    }

    function trace(ignored, reverse = false) {
      const seen = new Uint8Array(buckets.length);
      for (const id of ignored) seen[rows[id].text] = 1;
      const next = new Int32Array(rows.length);
      const queue = (reverse ? train : evaluation).slice();
      for (const id of queue) next[id] = -1;
      for (let i = 0; i < queue.length; i++) {
        const id = queue[i], row = rows[id];
        for (const edge of [row.group, row.text]) {
          if (edge < 0 || seen[edge]) continue;
          seen[edge] = 1;
          for (const member of buckets[edge]) {
            if (next[member]) continue;
            next[member] = id;
            queue.push(member);
          }
        }
      }
      let count = 0;
      for (const id of (reverse ? evaluation : train)) if (next[id]) count++;
      return {next, count};
    }

    const baseline = trace([]);
    baseline.exposed = trace([], true).count;
    for (const bridge of candidates) {
      bridge.impact = baseline.count - trace([bridge.id]).count;
    }
    candidates.sort((a, b) => b.impact - a.impact || b.groups - a.groups || a.id - b.id);
    const floor = trace(candidates.map(item => item.id)).count;

    const bridgeIds = new Set(candidates.map(c => c.id));
    const ignoredIds = choices => [...choices].filter(([, c]) => c.action === 'ignore').map(([id]) => id);

    // Discovery is independent of the review. A bounded prefix keeps initial
    // loading predictable even when thousands of templates have no solo effect.
    function findPairs(limit = 20) {
      if (!Number.isInteger(limit) || limit < 2 || limit > 64) throw new Error('Choose 2 to 64 texts.');
      const eligible = candidates.filter(c => !c.impact);
      const checked = eligible.slice(0, limit).map(c => c.id);
      const matches = [];
      for (let i = 0; i < checked.length; i++) {
        for (let j = i + 1; j < checked.length; j++) {
          const ids = [checked[i], checked[j]].sort((a, b) => a - b);
          const joint = baseline.count - trace(ids).count;
          if (joint) matches.push({ids, joint});
        }
      }
      matches.sort((a, b) => b.joint - a.joint || a.ids[0] - b.ids[0] || a.ids[1] - b.ids[1]);
      return {eligible:eligible.length, checked, matches, complete:checked.length === eligible.length};
    }

    // Each intervention changes only the given pair. Keep predecessor trees
    // for all four states so the UI can trace the same row in each one.
    function pair(a, b, choices = new Map()) {
      if (a === b || !bridgeIds.has(a) || !bridgeIds.has(b)) throw new Error('Choose two different shared texts.');
      const others = ignoredIds(choices).filter(id => id !== a && id !== b);
      const base = others.length ? trace(others) : baseline;
      const first = trace([...others, a]), second = trace([...others, b]);
      const both = trace([...others, a, b]);
      const individual = [base.count - first.count, base.count - second.count];
      const joint = base.count - both.count;
      const changed = train.filter(id => base.next[id] && !both.next[id]);
      const jointOnly = changed.filter(id => first.next[id] && second.next[id]);
      const overlap = changed.filter(id => !first.next[id] && !second.next[id]);
      const exposed = [others.length ? trace(others, true).count : baseline.exposed,
        trace([...others, a, b], true).count];
      return {ids:[a, b], others, base, first, second, both, individual, joint, changed,
        jointOnly, overlap, exposed, interaction:joint - individual[0] - individual[1]};
    }

    function scenario(choices, selected) {
      const ignored = ignoredIds(choices);
      const excluding = ignored.filter(id => id !== selected);
      const withLink = excluding.length ? trace(excluding) : baseline;
      const without = selected ? trace([...excluding, selected]) : withLink;
      const applied = ignored.length === excluding.length ? withLink : without;
      const exposed = ignored.length ? trace(ignored, true).count : baseline.exposed;
      const coverage = new Map(), changed = [];
      for (const row of rows.slice(1)) {
        if (!coverage.has(row.tag)) coverage.set(row.tag, {name: row.tag, total: 0,
          baseline: 0, applied: 0, withLink: 0, without: 0, eval: 0});
        const tag = coverage.get(row.tag);
        if (row.split === 'eval') tag.eval++;
        if (row.split !== 'train') continue;
        tag.total++;
        if (!baseline.next[row.id]) tag.baseline++;
        if (!applied.next[row.id]) tag.applied++;
        if (!withLink.next[row.id]) tag.withLink++;
        if (!without.next[row.id]) tag.without++;
        if (withLink.next[row.id] && !without.next[row.id]) changed.push(row.id);
      }
      return {withLink, without, applied, exposed, changed, ignored, coverage: [...coverage.values()]};
    }
    return {rows, train, evaluation, candidates, baseline, floor, scenario, pair, findPairs, emptyGroup, emptyText,
      settings: {time, group, text, cutoff, gap_days}};
  }

  function path(graph, trace, id) {
    const result = [];
    while (id > 0 && trace.next[id]) {
      const row = graph.rows[id], next = graph.rows[trace.next[id]];
      const link = !next ? null : row.group >= 0 && row.group === next.group ? 'group' : 'text';
      result.push({row, link});
      id = trace.next[id];
    }
    return result;
  }

  const format = 'splitlens/impact-review-v1';
  function reasonValid(reason) {
    return typeof reason === 'string' && reason.length <= 2000 && input.trim(reason) &&
      !/[\uD800-\uDFFF]/u.test(reason);
  }
  function readReview(data, graph, inputId) {
    const exact = (obj, keys) => obj && typeof obj === 'object' &&
      Object.keys(obj).length === keys.length && keys.every(k => Object.hasOwn(obj, k));
    if (!exact(data, ['format', 'input_id', 'settings', 'choices']) ||
        data.format !== format || !Array.isArray(data.choices)) {
      throw new Error('Choose a SplitLens impact review JSON file.');
    }
    const keys = Object.keys(graph.settings);
    if (data.input_id !== inputId || !exact(data.settings, keys) ||
        keys.some(k => data.settings[k] !== graph.settings[k])) {
      throw new Error('This review belongs to different data or split settings. Open the same data and settings first.');
    }
    const allowed = new Set(graph.candidates.map(c => c.id)), choices = new Map();
    for (const choice of data.choices) {
      if (!exact(choice, ['id', 'action', 'reason']) || !allowed.delete(choice.id) ||
          !['ignore', 'keep'].includes(choice.action) || !reasonValid(choice.reason)) {
        throw new Error('Invalid decision. Check text IDs, duplicates, actions and reasons.');
      }
      choices.set(choice.id, {action: choice.action, reason: choice.reason});
    }
    return choices;
  }
  function review(graph, inputId, choices) {
    return {format, input_id: inputId, settings: graph.settings,
      choices: [...choices].map(([id, c]) => ({id, action: c.action, reason: c.reason}))};
  }
  return {build, path, readReview, reasonValid, review};
})(typeof module !== 'undefined' ? require('./input.js') : SplitInput);

if (typeof module !== 'undefined') module.exports = SplitGraph;
