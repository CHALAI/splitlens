'use strict';
/* Pair previews never mutate the review. The host applies both decisions in a
 * single step only after both reasons pass the same validation as one text. */
function pairReview({$, el, set, error, short, units, inspect, drawRoute, readout, current, apply}) {
  const panel = $('pair-panel'), suggestions = $('suggested-pairs');
  const selectors = [$('pair-a'), $('pair-b')], inputs = [$('reason-a'), $('reason-b')];
  let graph, search, test, drafts, prior;
  const members = id => graph.candidates.find(c => c.id === id).members;
  const records = ids => ids.map(id => ({row:graph.rows[id]}));
  const state = id => current().choices.get(id);

  function load(data) {
    graph = data;
    $('pair-tip').hidden = $('pair-current').hidden = graph.candidates.length < 2;
    for (const select of selectors) select.replaceChildren();
    if (graph.candidates.length < 2) return;
    search = graph.findPairs();
    const best = search.matches[0];
    if (best) {
      const [a, b] = best.ids;
      set('pair-note', `In the original split, #${a} and #${b} score 0 alone. Ignoring both disconnects ${units(best.joint, 'training row')}.`);
    } else {
      set('pair-note', 'Compare two messages to see how their paths to evaluation interact.');
    }
    const count = search.checked.length;
    if (!search.complete) $('pair-note').append(` Checked the first ${count} of ${search.eligible} zero-impact texts.`);
    const scanned = search.complete ? `all ${count}` : `the first ${count} of ${search.eligible}`;
    set('pair-search', `Checked ${count * (count - 1) / 2} pairs among ${scanned} zero-impact texts in queue order. ` +
      `Found ${units(search.matches.length, 'pair')} with a combined effect on training rows. ` +
      'Suggestions rank by rows disconnected, then by source ID. A manual comparison can test any two messages.');
    suggestions.replaceChildren(new Option('Choose a suggestion', ''));
    for (const [index, match] of search.matches.entries()) {
      suggestions.add(new Option('#' + match.ids.join(' + #') + ' · ' + units(match.joint, 'row'), index));
    }
    suggestions.hidden = !search.matches.length;
    $('search-details').open = false;
  }

  function open(item) {
    const match = search.matches.find(m => !item || m.ids.includes(item.id));
    const a = item?.id || match?.ids[0] || graph.candidates[0].id;
    const b = match?.ids.find(id => id !== a) || graph.candidates.find(c => c.id !== a).id;
    for (const select of selectors) {
      if (!select.length) select.replaceChildren(...graph.candidates.map(({id}) =>
        new Option('#' + id + ' · ' + short(graph.rows[id].raw, 100), id)));
    }
    drafts = new Map();
    panel.showModal();
    compare(a, b);
    panel.scrollTop = 0;
  }

  function compare(a, b) {
    test = graph.pair(a, b, current().choices);
    const index = search.matches.findIndex(m => m.ids.includes(a) && m.ids.includes(b));
    suggestions.value = index < 0 ? '' : String(index);
    suggestions.hidden = !search.matches.length || search.matches.length === 1 && index === 0;
    const {others, base, first, second, both, exposed, joint, jointOnly, overlap} = test;
    error('pair-error');
    const counts = $('pair-counts');
    counts.replaceChildren();
    readout(counts, 'Keep both', base.count);
    readout(counts, 'Ignore #' + a, first.count);
    readout(counts, 'Ignore #' + b, second.count);
    readout(counts, 'Ignore both', both.count);
    set('pair-gain', joint ? joint + ' fewer' : 'No change');
    $('pair-gain').classList.toggle('flat', !joint);
    const impact = [];
    if (jointOnly.length) impact.push(units(jointOnly.length, 'row') + (jointOnly.length === 1 ? ' stays' : ' stay') + ' linked unless both messages are ignored.');
    if (overlap.length) impact.push('Ignoring either message alone disconnects the same ' + units(overlap.length, 'row') + '.');
    if (!impact.length) impact.push(joint ? 'The individual effects add up.' : 'No training rows disconnect.');
    set('pair-change', impact.join(' '));
    set('pair-eval', 'Eval linked ' + exposed.join(' → '));
    $('other-ignores').hidden = !others.length;
    set('other-ignores', units(others.length, 'other text') + (others.length === 1 ? ' stays' : ' stay') + ' ignored in all four cases.');
    for (const [i, id] of test.ids.entries()) {
      selectors[i].value = String(id);
      $(i ? 'view-b' : 'view-a').setAttribute('aria-label', 'Matches for #' + id);
      const saved = state(id);
      const caption = saved ? (saved.action === 'keep' ? 'kept' : 'ignored') : 'undecided';
      set('reason-title-' + (i ? 'b' : 'a'), `Reason for #${id} · ${caption}`);
      inputs[i].value = drafts.get(id) ?? (saved?.action === 'ignore' ? saved.reason : '');
    }
    const kept = test.ids.filter(id => state(id)?.action === 'keep');
    const already = test.ids.every(id => state(id)?.action === 'ignore');
    set('apply-pair', already ? 'Update reasons' : 'Ignore both');
    set('pair-disclaimer', kept.length ? 'Applying replaces the keep decision for #' + kept.join(' and #') + '.' :
      already ? 'Both messages are already ignored. You can edit the reasons here.' :
        'Preview only. Enter both reasons to apply. All source rows stay in place.');
    prior = null;
    affected();
  }

  function affected() {
    const list = $('pair-rows'), changed = test.changed;
    list.replaceChildren();
    set('affected-title', 'Affected training rows (' + changed.length + ')');
    $('all-affected').hidden = !changed.length;
    $('pair-routes').hidden = !changed.length;
    if (!changed.length) {
      // If a third path keeps the same groups connected, let the reviewer
      // follow it even though neither of the selected texts can break it.
      const touched = new Set(test.ids.flatMap(members).map(id => graph.rows[id].group).filter(g => g >= 0));
      const survivor = graph.train.find(id => test.both.next[id] && touched.has(graph.rows[id].group));
      list.append(el('p', survivor ? `Row #${survivor} belongs to a group that uses one of these messages. It still reaches evaluation after both are ignored.` :
        'No training row loses its last path. Inspect where these messages occur or choose another pair.'));
      if (survivor) {
        $('pair-routes').hidden = false;
        routes(survivor);
      }
      return;
    }
    const rows = changed.map(id => {
      const row = graph.rows[id];
      const button = el('button');
      const name = el('strong', '#' + id + ' · ' + short(row.key || '(no group)', 42));
      const description = el('span', short(row.raw || '(blank text)', 90));
      description.dir = 'auto';
      button.append(name, description);
      button.dataset.row = id;
      button.onclick = () => routes(id, button);
      return button;
    });
    list.replaceChildren(...rows);
    const witness = test.jointOnly[0] || changed[0];
    const button = rows[changed.indexOf(witness)];
    routes(witness, button);
    list.scrollTop = button.offsetTop;
  }

  function routes(id, button) {
    if (prior) prior.removeAttribute('aria-current');
    button?.setAttribute('aria-current', 'true');
    prior = button;
    set('routes-title', 'Paths from row #' + id);
    const [a,b] = test.ids;
    $('route-base').onclick = () => inspect('Keep both', 'One path from this training row to evaluation.',
      SplitGraph.path(graph, test.base, id));
    function show(key, ignored, trace) {
      const chain = $('chain-' + key), route = $('route-' + key);
      const path = SplitGraph.path(graph, trace, id);
      set('heading-' + key, 'Ignore #' + ignored + ' only');
      route.setAttribute('aria-label', 'Inspect path ignoring #' + ignored);
      chain.replaceChildren();
      route.hidden = !path.length;
      if (path.length) {
        drawRoute(chain, path);
        route.onclick = () => inspect('Ignore #' + ignored + ' only', 'A path still reaches evaluation.', path);
      } else chain.append(el('span', 'No route to evaluation.'));
    }
    show('a', a, test.first);
    show('b', b, test.second);
    const surviving = SplitGraph.path(graph, test.both, id);
    set('route-end', surviving.length ? 'Ignore both · Still linked' : 'Ignore both · No route to evaluation');
    $('route-both').hidden = !surviving.length;
    $('route-both').onclick = () => inspect('Ignore both', 'A third route keeps this row linked.', surviving);
  }

  $('compare-pair').onclick = () => open();
  $('pair-current').onclick = () => open(current().selected);
  $('all-affected').onclick = () => inspect('Affected training rows', 'These rows lose every route when both texts are ignored.', records(test.changed));
  suggestions.onchange = () => {
    if (suggestions.value) compare(...search.matches[Number(suggestions.value)].ids);
  };
  for (const [i, select] of selectors.entries()) {
    select.onchange = () => {
      const ids = selectors.map(s => Number(s.value));
      if (ids[0] === ids[1]) ids[1-i] = test.ids[i];
      compare(...ids);
    };
    inputs[i].oninput = () => drafts.set(test.ids[i], inputs[i].value);
    $(i ? 'view-b' : 'view-a').onclick = () => {
      const id = test.ids[i];
      inspect('Matches for #' + id, 'All occurrences of this normalized text.', records(members(id)));
    };
  }
  $('pair-review').onsubmit = event => {
    event.preventDefault();
    const reasons = inputs.map(node => node.value);
    const missing = reasons.findIndex(reason => !SplitGraph.reasonValid(reason));
    if (missing >= 0) {
      error('pair-error', 'Enter a reason for #' + test.ids[missing] + ' (up to 2,000 characters).');
      inputs[missing].focus();
      return;
    }
    if (apply(test.ids, reasons)) panel.close();
  };
  return {load};
}
