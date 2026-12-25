(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  const set = (id, value) => { $(id).textContent = value; };
  const short = (value, limit = 84) => value.length > limit ? value.slice(0, limit - 1) + '…' : value;
  const units = (n, word) => n + ' ' + word + (n === 1 ? '' : 's');
  const status = {ignore: 'Ignored', keep: 'Kept', undecided: 'Undecided'};
  const formatDay = new Intl.DateTimeFormat('en-US', {dateStyle: 'medium', timeZone: 'UTC'});
  const demoFields = {time: 'date', group: 'account', text: 'text', label: 'label',
    cutoff: '2025-06-16', gap_days: 2};
  const demo = {name: 'Dispatch tickets', data: SplitInput.parse(exampleCSV, 'csv')};
  let source, graph, fields, inputId, selected, scenario, visible;
  let choices = new Map(), filter = 'all', timer;
  const action = item => choices.get(item.id)?.action || 'undecided';
  const radios = $('decision').elements.action;
  const dirty = () => selected && (radios.value !== action(selected) ||
    $('reason').value !== (choices.get(selected.id)?.reason || ''));
  function error(id, message = '') {
    $(id).hidden = !message;
    set(id, message);
  }
  function notify(message) {
    clearTimeout(timer);
    set('notice', message);
    timer = setTimeout(() => set('notice', ''), 4300);
  }

  // Render a small overview even for 5,000 rows. Counts remain exact.
  function strip(id, count, total) {
    const cells = Math.min(total, 36);
    $(id).replaceChildren(...Array.from({length: cells}, (_, i) =>
      el('i', undefined, i < Math.round(cells * count / total) ? 'on' : '')));
  }
  function readout(container, title, value) {
    const item = el('div', title);
    item.prepend(el('b', value));
    container.append(item);
  }

  function coverage() {
    const {applied, exposed, ignored} = scenario;
    const result = $('result');
    result.replaceChildren();
    readout(result, 'Texts ignored', ignored.length);
    readout(result, 'Train linked', graph.baseline.count + ' → ' + applied.count);
    readout(result, 'Eval linked', graph.baseline.exposed + ' → ' + exposed);
    readout(result, 'Train disconnected', graph.baseline.count - applied.count);
    set('base-info', `Group IDs alone link ${graph.floor} of ${graph.train.length} training rows to evaluation. All ${graph.evaluation.length} evaluation rows remain fixed.`);
    $('labels').hidden = !fields.label;
    if (!fields.label) return;
    labelRows();
    const missing = scenario.coverage.filter(c => c.eval && !c.applied).length;
    set('labels-note', missing ? `${missing} evaluation ${missing === 1 ? 'label would be' : 'labels would be'} absent from training under the applied decisions.` :
      'Every evaluation label would still have training examples under the applied decisions.');
  }

  let first = 0;
  function labelRows() {
    const query = $('find-label').value.toLowerCase();
    const matches = query ? scenario.coverage.filter(c => c.name.toLowerCase().includes(query)) : scenario.coverage;
    const end = Math.min(first + 100, matches.length);
    $('label-pager').hidden = scenario.coverage.length <= 100;
    $('back-label').disabled = first === 0;
    $('more-label').disabled = end === matches.length;
    set('label-range', matches.length ? `${first + 1}–${end} of ${matches.length}` : 'No match');
    $('coverage-rows').replaceChildren(...matches.slice(first, end).map(label => {
      const tr = el('tr'), name = el('th', short(label.name));
      name.scope = 'row';
      name.title = label.name;
      name.dir = 'auto';
      tr.append(name);
      for (const key of ['total', 'withLink', 'without', 'applied', 'eval']) {
        const gain = key === 'without' && label.without > label.withLink;
        const empty = key === 'applied' && !label.applied && label.eval;
        tr.append(el('td', label[key] + (gain ? ' ↑' : ''), gain ? 'gain' : empty ? 'loss' : ''));
      }
      return tr;
    }));
  }
  $('back-label').onclick = () => { first -= 100; labelRows(); };
  $('more-label').onclick = () => { first += 100; labelRows(); };
  $('find-label').oninput = () => { first = 0; labelRows(); };

  function pathStart(item) {
    // Prefer a witness changed by this decision. Otherwise show a surviving
    // route from the same training record so the alternative is inspectable.
    const linked = item.members.find(id => graph.rows[id].split === 'train' && scenario.withLink.next[id]);
    const groups = new Set(item.members.map(id => graph.rows[id].group).filter(index => index >= 0));
    return scenario.changed[0] || linked ||
      graph.train.find(id => groups.has(graph.rows[id].group) && scenario.withLink.next[id]) ||
      item.members.find(id => graph.rows[id].split === 'train');
  }

  function evidence() {
    const id = pathStart(selected);
    const alternative = id && !scenario.changed.length && scenario.without.next[id];
    const path = SplitGraph.path(graph, alternative ? scenario.without : scenario.withLink, id);
    set('path-title', alternative ? 'Still linked when ignored' : 'Evidence path');
    const chain = $('chain');
    chain.replaceChildren();
    if (!path.length) {
      chain.append(el('p', 'No training row loses its last path to evaluation. Inspect the matches or trace another training row.'));
      return;
    }
    drawRoute(chain, path);
  }
  function drawRoute(chain, path) {
    const nodes = path.length <= 3 ? path : [path[0], path[1], path[path.length - 1]];
    for (const {row, link} of nodes) {
      const node = el('div', undefined, 'node ' + row.split);
      const name = el('b', row.key || 'No group');
      name.dir = 'auto';
      node.title = row.date + ' · ' + row.raw;
      node.append(el('span', row.split[0].toUpperCase() + row.split.slice(1) + ' #' + row.id), name);
      chain.append(node);
      if (link) {
        const skipped = path.length > 3 && row.id === path[1].row.id;
        chain.append(el('span', skipped ? '+' + (path.length - 3) + ' rows' : link === 'text' ? 'Text' : 'Group', 'edge'));
      }
    }
  }

  function decision() {
    const choice = choices.get(selected.id);
    radios.value = action(selected);
    $('reason').value = choice?.reason || '';
    error('decision-error');
    $('state').className = 'badge ' + action(selected);
    set('state', status[action(selected)]);
  }
  function preview() {
    const item = selected;
    $('detail').hidden = !item;
    $('empty').hidden = !!item;
    if (!item) {
      set('empty', graph.candidates.length ? 'No texts match this filter. Choose All texts to continue.' :
        'No nonempty text appears in more than one group. Group links can still connect training to evaluation. See the counts below.');
      return;
    }
    const position = visible.indexOf(item);
    $('previous').disabled = position <= 0;
    $('next').disabled = position === visible.length - 1;
    set('rank', `Text ${position + 1} of ${visible.length}`);
    set('excerpt', short(graph.rows[item.id].raw, 130));
    set('stats', `#${item.id} · ${item.members.length} rows across ${item.groups} groups`);
    const {withLink, without, changed, ignored} = scenario;
    const total = graph.train.length;
    set('reduction', changed.length ? changed.length + ' fewer' : 'No change');
    $('reduction').classList.toggle('flat', changed.length === 0);
    strip('bar-with', withLink.count, total);
    strip('bar-without', without.count, total);
    set('before', withLink.count + ' / ' + total);
    set('after', without.count + ' / ' + total);
    const others = ignored.filter(id => id !== item.id).length;
    const restored = fields.label ? scenario.coverage.filter(c => !c.withLink && c.without).length : 0;
    const hints = [];
    if (others) hints.push(units(others, 'other text') + ' ignored');
    if (restored) hints.push(units(restored, 'label') + ' would return after a purge');
    if (!hints.length) hints.push('Preview only. All rows stay in the data.');
    set('preview', hints.join(' · '));
    evidence();
    decision();
  }

  function queue() {
    const list = $('items'), max = graph.candidates[0]?.impact || 1;
    const buttons = visible.map(item => {
      const button = el('button', undefined, 'item');
      const title = el('span', short(graph.rows[item.id].raw, 150));
      title.dir = 'auto';
      const bar = el('progress');
      bar.max = max;
      bar.value = item.impact;
      bar.setAttribute('aria-hidden', 'true');
      const outcome = action(item) === 'undecided' ? units(item.members.length, 'row') : status[action(item)];
      const info = el('small', '#' + item.id + ' · ' + units(item.groups, 'group') + ' · ' + outcome);
      button.append(title, el('b', item.impact), info, bar);
      button.setAttribute('aria-current', String(item === selected));
      button.setAttribute('aria-label', title.textContent + ', ' + info.textContent +
        ', ' + units(item.impact, 'training row') + ' disconnected');
      button.addEventListener('click', () => choose(item, true));
      return button;
    });
    list.replaceChildren(...buttons);
    if (!buttons.length) list.append(el('p', graph.candidates.length ? 'No matches for this filter.' : 'No shared texts.'));
    set('total', graph.candidates.length);
    set('done', choices.size + ' of ' + graph.candidates.length + ' reviewed');
    $('progress').max = graph.candidates.length || 1;
    $('progress').value = choices.size;
    showSelection();
  }
  function showSelection() {
    const list = $('items');
    const previous = list.querySelector('[aria-current="true"]');
    if (previous) previous.setAttribute('aria-current','false');
    if (selected) {
      const button = list.children[visible.indexOf(selected)];
      button.setAttribute('aria-current','true');
      const bounds = list.getBoundingClientRect(), rect = button.getBoundingClientRect();
      if (rect.top < bounds.top) list.scrollTop += rect.top - bounds.top;
      if (rect.bottom > bounds.bottom) list.scrollTop += rect.bottom - bounds.bottom;
    }
  }

  function render(item) {
    visible = graph.candidates.filter(c => filter === 'all' || filter === action(c));
    selected = visible.includes(item) ? item : visible[0];
    scenario = graph.scenario(choices, selected?.id);
    queue();
    preview();
    coverage();
  }
  function choose(item, fromQueue = false) {
    if (!item || selected === item && !fromQueue) return;
    if (selected !== item) {
      if (dirty() && !confirm('Discard the unapplied decision?')) return;
      selected = item;
      scenario = graph.scenario(choices, selected.id);
      showSelection();
      preview();
      coverage();
    }
    if (fromQueue) {
      $('detail').tabIndex = -1;
      $('detail').focus({preventScroll:true});
      if (matchMedia('(max-width:815px)').matches) $('detail').scrollIntoView();
    }
  }
  $('previous').onclick = () => choose(visible[visible.indexOf(selected) - 1]);
  $('next').onclick = () => choose(visible[visible.indexOf(selected) + 1]);
  $('filter').onchange = () => {
    if (dirty() && !confirm('Discard the unapplied decision?')) {
      $('filter').value = filter;
      return;
    }
    filter = $('filter').value;
    render(selected);
  };
  $('decision').onsubmit = event => {
    event.preventDefault();
    const next = radios.value;
    const reason = $('reason').value;
    if (next !== 'undecided' && !SplitGraph.reasonValid(reason)) {
      error('decision-error', 'Enter a reason before applying this decision (up to 2,000 characters).');
      $('reason').focus();
      return;
    }
    if (next === 'undecided') {
      if (reason && !confirm('Clear the reason and return this text to undecided?')) return;
      choices.delete(selected.id);
    } else choices.set(selected.id, {action: next, reason});
    render(selected);
    notify(status[next] + ' · ' + scenario.applied.count + ' of ' + graph.train.length + ' training rows linked');
  };

  // Source rows and paths are paginated separately from the compact preview.
  let records = [], page = 0;
  function listRecords() {
    const start = page * 10, end = Math.min(start + 10, records.length);
    $('records').replaceChildren(...records.slice(start, end).map(({row, link}) => {
      const block = el('div', undefined, 'record');
      const raw = el('p', row.raw || '(blank text)');
      raw.dir = 'auto';
      block.append(el('strong', '#' + row.id + ' · ' + row.split + ' · ' + row.date),
        el('p', (row.key || '(no group)') + (row.tag ? ' / ' + row.tag : '')), raw);
      if (link) block.append(el('small', link === 'text' ? '↓ Same normalized text' : '↓ Same group ID'));
      return block;
    }));
    $('back').disabled = !page;
    $('more').disabled = end === records.length;
    $('back').hidden = $('more').hidden = records.length <= 10;
    set('slice', records.length ? `${start + 1}–${end} of ${records.length}` : 'No route to evaluation.');
    $('inspect').scrollTop = 0;
  }
  $('back').onclick = () => { page--; listRecords(); };
  $('more').onclick = () => { page++; listRecords(); };
  function inspect(title, description, entries) {
    set('inspect-title', title);
    set('evidence-controls', description);
    records = entries;
    page = 0;
    listRecords();
    $('inspect').showModal();
  }
  $('matches').onclick = () => inspect('Matching source rows',
    'One match for every occurrence of this normalized text.',
    selected.members.map(id => ({row: graph.rows[id]})));
  $('paths').onclick = () => {
    set('inspect-title', 'Trace a training row');
    const label = el('label', 'Training row');
    const picker = el('select'), mode = el('select');
    mode.setAttribute('aria-label', 'Text policy');
    mode.add(new Option('With text', 'withLink'));
    mode.add(new Option('Text ignored', 'without'));
    for (const id of graph.train) {
      const state = !scenario.withLink.next[id] ? 'Already separate' :
        scenario.without.next[id] ? 'Still linked' : 'Would disconnect';
      picker.add(new Option(`#${id} · ${short(graph.rows[id].key, 36) || '(no group)'} · ${state}`, id));
    }
    picker.value = String(pathStart(selected) || graph.train[0]);
    if (!scenario.changed.length && scenario.without.next[picker.value]) mode.value = 'without';
    label.append(picker);
    const summary = el('p');
    $('evidence-controls').replaceChildren(label, mode, summary);
    function refresh() {
      const id = Number(picker.value);
      records = SplitGraph.path(graph, scenario[mode.value], id);
      summary.textContent = records.length ? 'One shortest route from training to evaluation.' :
        'No route from this row to evaluation under the selected policy.';
      if (!records.length) records.push({row: graph.rows[id]});
      page = 0;
      listRecords();
    }
    picker.onchange = mode.onchange = refresh;
    refresh();
    $('inspect').showModal();
  };
  const pairs = pairReview({
    $, el, set, error, short, units, inspect, drawRoute, readout,
    current: () => ({selected, choices}),
    apply(ids, reasons) {
      if (dirty() && !confirm('Discard edits in the single-text review and apply this pair?')) return false;
      ids.forEach((id, i) => choices.set(id, {action: 'ignore', reason: reasons[i]}));
      $('filter').value = filter = 'all';
      render(graph.candidates.find(c => c.id === ids[0]));
      notify('Both ignored · ' + scenario.applied.count + ' of ' + graph.train.length + ' training rows linked');
      return true;
    }
  });
  $('method').onclick = () => $('guide').showModal();
  for (const button of document.querySelectorAll('.close')) button.onclick = () => button.closest('dialog').close();

  function download(name, data, type) {
    const link = el('a');
    link.href = URL.createObjectURL(new Blob([data], {type}));
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  }
  async function read(file, mib) {
    if (file.size > mib * 1024 * 1024) throw new Error(`File exceeds ${mib} MiB.`);
    try {
      return new TextDecoder('utf-8', {fatal:true}).decode(await file.arrayBuffer());
    } catch { throw new Error('Could not read this file. Use UTF-8 encoding.'); }
  }
  $('getcsv').onclick = () => download('dispatch-tickets.csv', exampleCSV, 'text/csv');
  $('export').onclick = () => {
    if (dirty() && !confirm('Export applied decisions only? The current edits have not been applied.')) return;
    download('splitlens-review.json', JSON.stringify(SplitGraph.review(graph, inputId, choices), null, 2), 'application/json');
  };
  $('import').onclick = () => $('review-file').click();
  $('review-file').onchange = async event => {
    const file = event.target.files[0];
    if (!file) return;
    event.target.value = '';
    try {
      const data = SplitInput.json(await read(file, 32));
      const imported = SplitGraph.readReview(data, graph, inputId);
      if ((choices.size || dirty()) && !confirm('Replace the decisions in this tab with the imported review?')) return;
      choices = imported;
      $('filter').value = filter = 'all';
      render(graph.candidates.find(item => !choices.has(item.id)));
      notify(units(choices.size, 'decision') + ' imported');
    } catch (e) { notify(e.message); }
  };

  // Mapping is staged. A parse or validation failure never replaces an audit.
  let pending, request = 0;
  const keys = ['time', 'group', 'text', 'label'];
  function suggestDate() {
    const field = $('map-time').value;
    const dates = [];
    for (const row of pending.data) {
      try { dates.push(SplitInput.stamp(SplitInput.trim(row[field])).slice(0,10)); }
      catch { /* The analysis reports invalid rows. */ }
    }
    dates.sort();
    $('cutoff').value = dates[Math.floor(dates.length * .8)] || '';
  }
  function setup(file, config) {
    pending = file;
    error('setup-error');
    set('pending', short(file.name) + ' · ' + units(file.data.length, 'row'));
    const names = Object.keys(file.data[0]);
    const guesses = {
      time: /^(date|time|timestamp|created_at|datetime)$/i,
      group: /^(account|user|author|customer|group|story)(_?id)?$/i,
      text: /^(text|title|body|message|headline|content)$/i,
      label: /^(label|class|category|intent|target)$/i,
    };
    for (const key of keys) {
      const select = $('map-' + key);
      select.replaceChildren(new Option(key === 'label' ? 'No label' : 'Choose a field', ''));
      for (const name of names) select.add(new Option(name, name));
      select.value = config?.[key] ?? names.find(name => guesses[key].test(name)) ?? '';
    }
    $('gap-days').value = config?.gap_days ?? 0;
    if (config) $('cutoff').value = config.cutoff;
    else suggestDate();
    $('run').disabled = false;
  }
  $('map-time').onchange = suggestDate;
  $('open').onclick = $('split').onclick = () => {
    request++;
    $('upload-data').value = '';
    setup(source, fields);
    $('settings').showModal();
  };
  $('demo').onclick = () => {
    request++;
    $('upload-data').value = '';
    setup(demo, demoFields);
  };
  $('upload-data').onchange = async event => {
    const file = event.target.files[0];
    if (!file) return;
    const token = ++request;
    $('run').disabled = true;
    try {
      const data = SplitInput.parse(await read(file, 2), file.name.split('.').pop().toLowerCase());
      if (token === request) setup({name: file.name, data});
    } catch (e) {
      if (token === request) {
        error('setup-error', e.message);
        set('pending', 'Choose another file');
        event.target.value = '';
      }
    }
  };
  $('config').onsubmit = async event => {
    event.preventDefault();
    const token = ++request;
    const config = {cutoff: SplitInput.trim($('cutoff').value), gap_days: $('gap-days').valueAsNumber};
    for (const key of keys) config[key] = $('map-' + key).value;
    $('run').disabled = true;
    error('setup-error');
    try {
      const id = await fingerprint(pending.data);
      if (token !== request || !$('settings').open) return;
      const nextGraph = SplitGraph.build(pending.data, config);
      const same = (id ? id === inputId : pending === source) && JSON.stringify(graph.settings) === JSON.stringify(nextGraph.settings);
      if ((dirty() || choices.size && !same) && !confirm('Continue? Changing this split clears decisions that no longer apply. Unapplied edits will be lost.')) return;
      if (!same) choices = new Map();
      install(pending, id, config, nextGraph);
      $('settings').close();
      window.scrollTo(0,0);
    } catch (e) { error('setup-error', e.message); }
    finally { if (token === request) $('run').disabled = false; }
  };

  function install(file, id, config, analysis) {
    source = file;
    inputId = id;
    first = 0;
    $('find-label').value = '';
    fields = config;
    graph = analysis;
    pairs.load(graph);
    set('filename', file.name);
    $('filename').title = file.name;
    $('sample').hidden = file !== demo;
    $('export').disabled = $('import').disabled = !id;
    error('fatal', id ? '' : 'Open this page locally or over HTTPS to import and export reviews.');
    set('train', graph.train.length);
    set('eval', graph.evaluation.length);
    set('gap', file.data.length - graph.train.length - graph.evaluation.length);
    const date = graph.settings.cutoff;
    const display = date.endsWith('T00:00:00Z') ? formatDay.format(new Date(date)) : date;
    set('date', 'Cutoff ' + display + ' · ' + config.gap_days + 'd gap');
    error('warning', graph.emptyText || graph.emptyGroup ?
      `Blank fields skip their own links. Empty text on ${units(graph.emptyText,'row')}, empty group on ${units(graph.emptyGroup,'row')}.` : '');
    $('filter').value = filter = 'all';
    render();
  }

  async function fingerprint(data) {
    return globalThis.crypto?.subtle ? SplitInput.digest(data) : null;
  }
  fingerprint(demo.data).then(id => {
    install(demo, id, demoFields, SplitGraph.build(demo.data, demoFields));
    if (location.hash === '#pair') $('compare-pair').click();
  })
    .catch(e => error('fatal', e.message));
})();
