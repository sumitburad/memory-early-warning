// Public dashboard: reads data/latest.json (deterministic results) and data/summary.json (the weekly note).
(function () {
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const fmt = (v, dp = 1) => (v == null || isNaN(v) ? '—' : (+v).toLocaleString('en-US', { maximumFractionDigits: dp, minimumFractionDigits: 0 }));
  const sgn = (v, dp = 1) => (v == null || isNaN(v) ? '—' : (v > 0 ? '+' : '') + fmt(v, dp));
  const money = (v) => (v == null || isNaN(v) ? '—' : '$' + (+v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
  const safeUrl = (u) => (/^https:\/\//.test(u || '') ? u : null);
  const HZ = { near: 'Next 1–2 quarters', far: 'Quarters 3–4' };
  const MEANING = { Red: 'upward cost pressure', Amber: 'mixed signals', Green: 'easing: flat to down', 'No call': 'fewer than two signal groups have current data' };
  const ARROW = (v) => (v == null ? '◌' : v > 0 ? '▲' : v < 0 ? '▼' : '●');
  const CODE = (v) => (v == null ? 'wait' : v > 0 ? 'up' : v < 0 ? 'down' : 'flat');
  const pctl = (xs, p) => { const s = [...xs].sort((a, b) => a - b); if (!s.length) return null; const k = (s.length - 1) * p, lo = Math.floor(k), hi = Math.ceil(k); return s[lo] + (s[hi] - s[lo]) * (k - lo); };
  const plain = (id, parts) => { const box = $(id); if (!box) return; box.replaceChildren(el('b', null, 'In plain English. ')); for (const t of parts) box.append(el('p', null, t)); };
  let latest = null;

  function cards() {
    const box = $('cards');
    box.replaceChildren();
    for (const p of ['DRAM', 'NAND']) {
      for (const hz of ['near', 'far']) {
        const r = latest.products[p][hz];
        const st = r.state || 'No call';
        const c = el('div', 'card ' + (r.state ? st.toLowerCase() : 'nocall'));
        const head = el('div', 'label', p + ' · ' + HZ[hz]);
        if (r.state && !r.validated) head.append(el('span', 'badge', 'Not validated'));
        c.append(head);
        // the box colour shows the state; its name stays readable for screen readers only
        const m = el('div', 'meaning');
        m.append(el('span', 'sr-only', st + ': '), document.createTextNode(r.state ? MEANING[st] : 'No call: ' + MEANING[st]));
        c.append(m);
        c.append(el('div', 'small', 'Signal agreement: ' + r.confidence.toLowerCase() + (r.agreement != null ? ' (' + r.agreement + '% of voting signals point the same way)' : '') + ' · composite ' + sgn(r.composite, 2)));
        const l = r.likely || {};
        c.append(el('div', 'small', l.n ? ('History after this state (realized quarters only): median ' + sgn(l.median) + '%, middle half ' + sgn(l.p25) + '% to ' + sgn(l.p75) + '%, ' + l.n + ' cases' + (l.n < 5 ? ', thin' : '')) : 'No realized past quarters in this state.'));
        if (!r.validated) c.append(el('div', 'small', r.validation));
        if (r.pending) c.append(el('div', 'small', 'Pending change to ' + r.pending + ': needs one more weekly run to confirm.'));
        box.append(c);
      }
    }
    const names = latest.method.group_names;
    const why = (p, hz) => {
      const r = latest.products[p][hz];
      const parts = r.groups_used.map((g) => { const v = latest.products[p].groups[g].vote; return names[g].toLowerCase() + ' ' + (v == null ? 'has no data' : v > 0 ? 'points up' : v < 0 ? 'points down' : 'is neutral'); });
      return p + ', ' + HZ[hz].toLowerCase() + ': ' + parts.join(', ') + ', so the box is ' + (r.state ? r.state.toLowerCase() + ' (' + MEANING[r.state] + ')' : 'grey (no call)') + '.';
    };
    plain('cards-plain', [
      'Each box answers one question: over that period, are memory contract prices more likely to rise (red), fall or stay flat (green), or is the evidence mixed (amber)? The colour comes from counting how many signals point up and how many point down.',
      '"Not validated" means that when these rules were replayed on past years, they did not beat the simplest possible guess, "next quarter will look like the last one". Treat those boxes as a scenario to plan for, not a forecast to act on.',
      'This week: ' + why('DRAM', 'near') + ' ' + why('NAND', 'near'),
    ]);
  }

  function readingsTable() {
    const tb = document.querySelector('#rd tbody');
    tb.replaceChildren();
    const PW = { up: '▲ pushes costs up', down: '▼ eases costs', neutral: '● neutral', unknown: '○ no clear reading' };
    for (const p of ['DRAM', 'NAND']) {
      const r = latest.readings[p];
      const tr = el('tr');
      tr.append(el('td', 'nm', p));
      for (const k of ['level', 'momentum', 'supply']) {
        const td = el('td');
        td.dataset.label = { level: 'Price level against contract', momentum: 'Momentum', supply: 'Supply and availability' }[k];
        const code = r[k].pressure === 'neutral' ? 'flat' : r[k].pressure === 'unknown' ? 'none' : r[k].pressure;
        td.append(el('span', 'chip ' + code, PW[r[k].pressure]));
        for (const line of r[k].lines) td.append(el('div', 'subl', line));
        tr.append(td);
      }
      tb.append(tr);
    }
  }

  function gateTable() {
    const tb = document.querySelector('#gt tbody');
    tb.replaceChildren();
    const ST = { Yes: 'down', 'Not yet': 'flat', Watch: 'flat', No: 'up', Unknown: 'none', 'Check internally': 'none', Check: 'none', 'Compare quotes': 'none' };
    for (const p of ['DRAM', 'NAND']) {
      for (const g of latest.readings[p].gate) {
        const tr = el('tr');
        tr.append(el('td', 'nm', p), el('td', null, g.rule), el('td', null, g.test));
        const st = el('td');
        st.append(el('span', 'chip ' + (ST[g.status] || 'none'), g.status));
        tr.append(st, el('td', 'subl', g.evidence));
        tb.append(tr);
      }
    }
  }

  function scorecard() {
    const box = $('sc');
    box.replaceChildren();
    const names = latest.method.group_names;
    const LEAD = { tightness: '3–6 months ahead', demand: '6–12 months ahead', capacity: '12–30 months ahead', corroboration: 'same quarter' };
    const COUNTS = { tightness: 'both horizons', demand: 'quarters 3–4', capacity: 'quarters 3–4', corroboration: 'next 1–2 quarters' };
    const sentences = [];
    for (const p of ['DRAM', 'NAND']) {
      const pr = latest.products[p];
      box.append(el('h3', null, p));
      const t = el('table', 'sig');
      const hr = el('tr');
      for (const c of ['Group', 'Signals and their votes', 'Group vote', 'Counts toward']) hr.append(el('th', null, c));
      const th = el('thead'); th.append(hr); t.append(th);
      const tb = el('tbody');
      for (const g of Object.keys(names)) {
        const tr = el('tr');
        const c1 = el('td'); c1.dataset.label = 'Group';
        c1.append(el('div', 'nm', names[g]), el('div', 'subl', LEAD[g]));
        const c2 = el('td'); c2.dataset.label = 'Signals';
        for (const i of latest.indicators.filter((x) => x.group === g && x.products.includes(p))) {
          const why = i.vote == null ? (i.z == null ? ' (building history)' : ' (too old)') : '';
          c2.append(el('span', 'chip ' + CODE(i.vote), ARROW(i.vote) + ' ' + i.name + why), document.createTextNode(' '));
        }
        const v = pr.groups[g];
        const c3 = el('td'); c3.dataset.label = 'Group vote';
        c3.append(el('span', 'chip ' + CODE(v.vote), ARROW(v.vote) + ' ' + (v.vote == null ? 'no data' : v.vote > 0 ? 'up' : v.vote < 0 ? 'down' : 'neutral')));
        c3.append(el('div', 'subl', v.tally.up + ' up · ' + v.tally.down + ' down · ' + v.tally.neutral + ' neutral'));
        const c4 = el('td', 'subl', COUNTS[g]); c4.dataset.label = 'Counts toward';
        tr.append(c1, c2, c3, c4);
        tb.append(tr);
      }
      t.append(tb);
      box.append(t);
      for (const hz of ['near', 'far']) {
        const r = pr[hz];
        const vs = r.groups_used.map((g) => pr.groups[g].vote).filter((x) => x != null);
        const line = HZ[hz] + ': average of ' + r.groups_used.map((g) => names[g] + ' ' + (pr.groups[g].vote == null ? 'n/a' : sgn(pr.groups[g].vote, 0))).join(', ')
          + ' = ' + sgn(r.composite, 2) + ' → ' + (r.state ? r.state + ' (' + MEANING[r.state] + ')' : 'no call') + (r.validated ? '' : ' · not validated');
        box.append(el('p', 'formula', line));
        const up = vs.filter((x) => x > 0).length, dn = vs.filter((x) => x < 0).length;
        sentences.push(p + ', ' + HZ[hz].toLowerCase() + ': ' + up + ' of the ' + r.groups_used.length + ' groups point up and ' + dn + ' point down, so the average is ' + sgn(r.composite, 2) + ' and the box is ' + (r.state ? r.state.toLowerCase() : 'grey') + '.');
      }
      const ctx = latest.indicators.filter((x) => !(x.group in names) && x.products.includes(p)).map((x) => x.name);
      if (ctx.length) box.append(el('p', 'subl', 'Shown for context, not counted: ' + ctx.join(', ') + '.'));
    }
    plain('sc-plain', [
      'Think of it as a vote. Each signal compares its latest reading with its own recent past and votes up (costs likely to rise), down (likely to ease) or neutral. Signals that tend to move together sit in one group, and each group casts one vote, the side most of its signals took, so a single odd reading cannot swing the result.',
      'For each period we average the group votes: +1 means every group points up, −1 every group points down, 0 means they cancel out. Above +0.4 is red, below −0.1 green, and anything between amber.',
      ...sentences,
    ]);
  }

  const outCharts = {};
  function outlook() {
    const tb = document.querySelector('#qq tbody');
    tb.replaceChildren();
    const pubs = latest.published_forecasts || [];
    const range = (f) => (f.low == null ? f.note : (f.low === 0 ? '0%' : sgn(f.low, 0) + '%') + ' to ' + (f.high === 0 ? '0%' : sgn(f.high, 0) + '%'));
    for (const p of ['DRAM', 'NAND']) {
      const o = latest.replay.outlook[p];
      const pr = latest.products[p];
      const hd = el('tr', 'grouprow');
      const hc = el('td', null, p);
      hc.colSpan = 7;
      hd.append(hc);
      tb.append(hd);
      for (const r of o.rows) {
        const tr = el('tr');
        const status = r.h <= 2 ? (pr.near.validated ? 'Validated' : 'Not validated') : r.h <= 4 ? (pr.far.validated ? 'Validated' : 'Not validated') : 'History only';
        const pub = pubs.filter((f) => f.product === p && f.quarter === r.quarter);
        tr.append(el('td', null, r.quarter), el('td', 'n', r.n));
        if (r.n) {
          tr.append(el('td', 'n', sgn(r.qoq_median) + '%'), el('td', null, sgn(r.median) + '% (' + sgn(r.p25) + '% to ' + sgn(r.p75) + '%)'), el('td', 'n', r.rise_share + '%'));
        } else {
          tr.append(el('td', 'n', '—'), el('td', null, 'too few cases'), el('td', 'n', '—'));
        }
        tr.append(el('td', null, pub.length ? pub.map((f) => range(f) + ' (' + f.segment + ')').join('; ') : '—'));
        tr.append(el('td', null, status));
        tb.append(tr);
      }
      const fc = o.rows.reduce((a, r) => a + (r.forecast_points || 0), 0);
      $('out-note-' + p).textContent = o.analogs.length + ' past quarter ends matched (' + o.match + '): ' + o.analogs.join(', ') + '. Dashed line: median after all past quarter ends. The axis shows the middle 80% of past cases, so the most extreme paths run off it.'
        + (fc ? ' ' + fc + ' of the quarter values used are TrendForce forecasts, because no realized figure was published for them.' : '');
      if (typeof Chart === 'undefined') continue;
      const labels = o.rows.map((r) => r.quarter);
      const at = (arr) => labels.map((_, k) => (arr[k] == null ? null : arr[k]));
      const ds = o.paths.map((x) => ({ label: 'after ' + x.from, data: at(x.cum), borderColor: 'rgba(128,128,128,0.35)', borderWidth: 1, pointRadius: 0, tension: 0, spanGaps: false }));
      ds.push({ label: 'Middle half of matched cases', data: at(o.rows.map((r) => r.p75)), borderColor: 'transparent', backgroundColor: 'rgba(47,111,219,0.15)', pointRadius: 0, fill: '+1' });
      ds.push({ label: 'Middle half (bottom)', data: at(o.rows.map((r) => r.p25)), borderColor: 'transparent', pointRadius: 0, fill: false });
      ds.push({ label: 'Median of matched cases', data: at(o.rows.map((r) => r.median)), borderColor: '#2f6fdb', borderWidth: 3, pointRadius: 3, tension: 0 });
      ds.push({ label: 'Median after all quarters', data: at(o.rows.map((r) => r.all_quarters_median)), borderColor: '#999', borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0 });
      const pf = pubs.filter((f) => f.product === p && f.low != null && labels.includes(f.quarter) && /^(Conventional|NAND)/.test(f.segment));
      for (const f of pf) ds.push({ label: 'Published forecast ' + f.quarter + ': ' + range(f), data: labels.map((q) => (q === f.quarter ? (f.low + f.high) / 2 : null)), borderColor: '#c98a00', backgroundColor: '#c98a00', pointRadius: 7, pointStyle: 'rectRot', showLine: false });
      if (outCharts[p]) outCharts[p].destroy();
      outCharts[p] = new Chart($('c-out-' + p), {
        type: 'line', data: { labels, datasets: ds },
        options: { maintainAspectRatio: false, interaction: { mode: 'nearest', intersect: false },
          plugins: { legend: { labels: { filter: (it) => !/^after |Middle half \(bottom\)/.test(it.text) } } },
          scales: { y: { min: Math.floor((Math.min(0, ...o.rows.filter((r) => r.n).map((r) => r.p10)) - 10) / 10) * 10,
            max: Math.ceil((Math.max(0, ...o.rows.filter((r) => r.n).map((r) => r.p90)) + 10) / 10) * 10,
            title: { display: true, text: '% change in contract price from now' } } } },
      });
    }
  }

  function accuracy() {
    const bt = latest.backtest;
    const tb = document.querySelector('#acc tbody');
    tb.replaceChildren();
    const sent = [];
    for (const p of ['DRAM', 'NAND']) {
      for (const hz of ['near', 'far']) {
        const b = bt[p][hz], a = b.actual;
        const tr = el('tr');
        const st = el('td');
        st.append(el('span', 'chip ' + (b.validated ? 'down' : 'wait'), b.validated ? 'Validated' : 'Not validated'));
        const of = (rate, hits, n) => (rate == null ? '—' : rate + '% (' + hits + ' of ' + n + ')');
        tr.append(el('td', 'nm', p), el('td', null, HZ[hz]), st,
          el('td', 'n', of(a.hit_rate, a.hits, a.calls)),
          el('td', 'n', of(a.persistence_hit_rate, a.persistence_hits, a.persistence_calls)),
          el('td', 'n', a.spot_only.calls ? of(a.spot_only.hit_rate, a.spot_only.hits, a.spot_only.calls) : 'too little history'),
          el('td', 'n', a.missed_increases), el('td', 'n', a.false_alarms),
          el('td', 'n', a.windows + ' (' + a.calls + ')'));
        tb.append(tr);
        const right = a.hit_rate == null ? 0 : Math.round(a.hit_rate * a.calls / 100);
        sent.push(p + ', ' + HZ[hz].toLowerCase() + ': on past quarters whose outcome is known, the rules made ' + a.calls + ' calls and were right ' + right + (right === 1 ? ' time' : ' times')
          + (a.hit_rate != null ? ' (' + a.hit_rate + '%)' : '') + '. On the same dates, assuming "the next quarters look like the last one" was right '
          + (a.persistence_hit_rate == null ? 'an unknown share' : a.persistence_hit_rate + '%') + ' of the time. The rules missed ' + a.missed_increases + ' price rise' + (a.missed_increases === 1 ? '' : 's') + ' of 3% or more and raised ' + a.false_alarms + ' false alarm' + (a.false_alarms === 1 ? '' : 's') + '. ' + (b.validated ? 'That beats the simple rule, so the horizon is validated.' : 'That does not beat the simple rule, so the horizon is not validated.'));
      }
    }
    const ap = (p, hz) => bt[p][hz].all_published;
    $('acc-note').textContent = 'Including quarters where TrendForce only ever published a forecast, the hit rates would be DRAM ' + ap('DRAM', 'near').hit_rate + '% and ' + ap('DRAM', 'far').hit_rate + '%, NAND ' + ap('NAND', 'near').hit_rate + '% and ' + ap('NAND', 'far').hit_rate
      + '% (next 1–2 quarters and quarters 3–4). Neighbouring windows share a quarter, so there are about half as many independent tests as windows. The two-week confirmation rule needs weekly data, which only starts in October 2025, so it is not tested here. Spot prices, the inputs that move today\'s calls most, only start in October 2025, so the replay mostly tests the slower signals.';
    plain('acc-plain', [
      'We went back to the end of every quarter since 2016, ran the same rules using only the data that had been published by that day, and checked what contract prices actually did next. It is like grading a weather forecast against the weather that followed.',
      'A "call" is a red box (prices will rise 3% or more) or a green box (they will not). Amber makes no call. We compare the hit rate with a simple rule anyone could use: "the next quarters will look like the last one". A horizon is marked validated only if it beat that rule, on at least eight calls.',
      ...sent,
    ]);
    const mx = document.querySelector('#mx tbody');
    mx.replaceChildren();
    for (const p of ['DRAM', 'NAND']) {
      for (const hz of ['near', 'far']) {
        const m = bt[p][hz].actual.matrix;
        for (const st of ['Red', 'Amber', 'Green', 'No call']) {
          if (!m[st]) continue;
          const v = latest.replay.ledger.filter((r) => r.product === p && r.horizon === hz && (r.state || 'No call') === st && r.basis === 'actual').map((r) => r.realized);
          const tr = el('tr');
          tr.append(el('td', 'nm', p), el('td', null, HZ[hz]), el('td', null, st), el('td', 'n', m[st].up), el('td', 'n', m[st].flat), el('td', 'n', m[st].down),
            el('td', null, v.length ? sgn(pctl(v, 0.5)) + '% (' + sgn(pctl(v, 0.25)) + '% to ' + sgn(pctl(v, 0.75)) + '%)' : '—'));
          mx.append(tr);
        }
      }
    }
    const tp = document.querySelector('#tp tbody');
    tp.replaceChildren();
    for (const p of ['DRAM', 'NAND']) {
      for (const t of latest.replay.turns[p]) {
        const tr = el('tr');
        tr.append(el('td', 'nm', p), el('td', null, t.type === 'downturn' ? 'Prices turned down' : 'Prices turned up'), el('td', null, t.quarter + (t.basis === 'forecast' ? ' (published forecast)' : '')),
          el('td', 'n', sgn(t.change) + '%'), el('td', null, t.state_before || 'no call'),
          el('td', null, t.lead_quarters ? 'Warned ' + t.lead_quarters + ' quarter' + (t.lead_quarters > 1 ? 's' : '') + ' ahead' : 'No warning'));
        tp.append(tr);
      }
    }
    const lg = document.querySelector('#lg tbody');
    lg.replaceChildren();
    const mark = (c, h) => (c ? c + (h == null ? '' : h ? ' ✓' : ' ✗') : '—');
    for (const r of [...latest.replay.ledger].reverse()) {
      const tr = el('tr');
      const i = r.inputs || {};
      tr.append(el('td', null, r.forecast_date), el('td', null, r.product), el('td', null, HZ[r.horizon]), el('td', null, r.target),
        el('td', 'subl', 'filings ' + (i.filings_published_by || '—') + ' · revenue ' + (i.revenue_to || '—') + ' · spot ' + (i.spot_to || 'none')),
        el('td', null, r.state || 'no call'), el('td', null, mark(r.model_call, r.model_hit)), el('td', null, mark(r.persistence_call, r.persistence_hit)),
        el('td', null, mark(r.spot_call, r.spot_hit)), el('td', 'n', r.realized == null ? '—' : sgn(r.realized) + '%'),
        el('td', null, r.basis === 'actual' ? 'realized' : r.basis === 'forecast' ? 'uses a published forecast' : 'not known yet'), el('td', null, r.outcome || '—'));
      lg.append(tr);
    }
  }

  function note(s) {
    const t = (s && s.text) || {};
    $('note-by').textContent = s ? (s.source === 'gemini'
      ? 'Written by Google Gemini (' + s.model + ') from the aggregated numbers on this page; every number it used was checked against them' + (s.tokens ? ' · ' + s.tokens.toLocaleString() + ' tokens' : '') + '.'
      : 'Written by fixed rules (no AI). ' + (s.note || '')) : '';
    $('note-headline').textContent = t.headline || '';
    $('note-states').textContent = t.states || '';
    $('note-summary').textContent = t.summary || '';
    $('note-dram').textContent = t.dram || '';
    $('note-nand').textContent = t.nand || '';
    $('note-likely').textContent = t.likely_scenario || '';
    $('note-watch').replaceChildren(...(t.watch || []).map((x) => el('li', null, x)));
    $('note-caveats').textContent = t.caveats || '';
  }

  const CHIP = { up: '▲', down: '▼', flat: '●', wait: '◌', none: '○', manual: '✎', outcome: '◆', 'ctx-up': '▲', 'ctx-down': '▼', 'ctx-flat': '●' };
  const voteWord = (v) => (v == null ? 'no data' : v > 0 ? '▲ up' : v < 0 ? '▼ eases' : '● neutral');

  function signals() {
    const box = $('sig');
    box.replaceChildren();
    const kinds = {};
    for (const sec of latest.signal_sections || []) {
      const wrap = el('div', 'sec');
      const h = el('h3', null, sec.title + ' ');
      h.append(el('span', 'lead', sec.lead));
      wrap.append(h);
      let note = sec.counts ? 'Counts toward ' + sec.counts + '.' : (sec.key === 'outcome' ? 'Not an input.' : 'Shown for context; not scored.');
      if (sec.group_votes) {
        const d = sec.group_votes.DRAM || {}, n = sec.group_votes.NAND || {};
        const one = (g) => voteWord(g.vote) + (g.driver ? ', led by ' + g.driver : '');
        note += ' Group reading now: ' + (d.vote === n.vote && d.driver === n.driver
          ? one(d) + ', for DRAM and NAND.'
          : 'DRAM ' + one(d) + ' · NAND ' + one(n) + '.');
      }
      wrap.append(el('p', 'secnote', note));
      const t = el('table', 'sig');
      const hr = el('tr');
      for (const c of ['Signal', 'Latest', 'Previous', 'Push on costs', 'What it means']) hr.append(el('th', null, c));
      const thead = el('thead');
      thead.append(hr);
      t.append(thead);
      const tb = el('tbody');
      for (const r of sec.rows) {
        kinds[r.kind] = (kinds[r.kind] || 0) + 1;
        const tr = el('tr', 'k-' + r.kind);
        const c1 = el('td');
        c1.dataset.label = 'Signal';
        const nm = el('div', 'nm', r.name);
        nm.append(el('span', 'tag', r.component));
        if (r.strongest_for && r.strongest_for.length) nm.append(el('span', 'tag star', '★ leads the ' + r.strongest_for.join(' and ') + ' group'));
        c1.append(nm);
        if (r.framework && r.framework !== r.name) c1.append(el('div', 'subl', r.framework));
        tr.append(c1);
        for (const [lab, rd] of [['Latest', r.latest], ['Previous', r.previous]]) {
          const c = el('td', 'rd');
          c.dataset.label = lab;
          if (rd) { c.append(el('div', null, rd.display)); c.append(el('div', 'subl', rd.date)); } else c.append(el('div', 'subl', '—'));
          tr.append(c);
        }
        const c4 = el('td');
        c4.dataset.label = 'Push on costs';
        c4.append(el('span', 'chip ' + r.impact.code, (CHIP[r.impact.code] ? CHIP[r.impact.code] + ' ' : '') + r.impact.label));
        tr.append(c4);
        const c5 = el('td');
        c5.dataset.label = 'What it means';
        c5.append(el('div', null, r.meaning));
        const d = el('details');
        d.append(el('summary', null, 'Details and source'));
        const dl = el('dl');
        for (const [k, v] of Object.entries(r.details || {})) {
          if (v == null || v === '') continue;
          dl.append(el('dt', null, k));
          dl.append(el('dd', null, typeof v === 'number' ? fmt(v, 2) : String(v)));
        }
        d.append(dl);
        const src = el('div', 'src');
        for (const [label, url] of r.sources || []) {
          const u = safeUrl(url);
          if (!u) continue;
          const a = el('a', null, label);
          a.href = u; a.rel = 'noopener'; a.target = '_blank';
          src.append(a);
        }
        d.append(src);
        c5.append(d);
        tr.append(c5);
        tb.append(tr);
      }
      t.append(tb);
      wrap.append(t);
      box.append(wrap);
    }
    $('sig-count').textContent = (kinds.scored || 0) + ' scored signals, ' + ((kinds.context || 0) + (kinds.manual || 0)) + ' shown for context, '
      + (kinds.placeholder || 0) + ' placeholders with no free feed, and the outcome.';
  }

  function fetchTable() {
    const tb = document.querySelector('#fetch tbody');
    tb.replaceChildren();
    for (const [k, v] of Object.entries(latest.fetch || {})) {
      const r = el('tr');
      r.append(el('td', null, k), el('td', v.ok ? 'ok' : 'bad', v.ok ? 'ok' : 'failed'));
      const d = v.ok ? (v.latest || v.latest_period_end || (v.as_of && v.as_of.join(', ')) || (v.rows != null ? v.rows + ' rows' : '')) : (v.error || '');
      r.append(el('td', null, String(d).slice(0, 160)));
      tb.append(r);
    }
  }

  function charts() {
    if (!window.Chart) return;
    const css = getComputedStyle(document.documentElement);
    const col = (n) => css.getPropertyValue(n).trim();
    Chart.defaults.color = col('--muted');
    Chart.defaults.borderColor = col('--line');
    const byId = Object.fromEntries(latest.indicators.map((i) => [i.id, i]));
    const COL = { ddr4: '#2f6fdb', ddr5: '#7a4fd6', nand: '#1a9e77' };
    const series = [['spot_ddr4', COL.ddr4], ['spot_ddr5', COL.ddr5], ['spot_wafer', COL.nand]].filter(([id]) => byId[id] && byId[id].history.length);
    // dots on every reading, so a series with only a few weeks of history still shows
    const line = (label, pts, c, extra) => Object.assign({ label, data: pts, borderColor: c, backgroundColor: c, pointRadius: 2.5, pointHoverRadius: 5, borderWidth: 2, tension: 0, spanGaps: true }, extra || {});
    const dates = (sets) => [...new Set(sets.flatMap((d) => d.data.map((p) => p.x)))].sort();
    const spotSets = series.map(([id, c]) => line(byId[id].name, byId[id].history.map(([d, v]) => ({ x: d, y: v })), c));
    new Chart($('c-spot'), {
      type: 'line',
      data: { datasets: spotSets },
      options: { maintainAspectRatio: false, parsing: true, interaction: { mode: 'nearest', intersect: false },
        scales: { x: { type: 'category', labels: dates(spotSets), ticks: { maxTicksLimit: 8 } }, y: { title: { display: true, text: '$' } } } },
    });
    $('spot-notes').replaceChildren(...series.filter(([id]) => byId[id].history.length < 8).map(([id]) => {
      const h = byId[id].history;
      return el('li', null, byId[id].name + ': ' + h.length + (h.length === 1 ? ' weekly reading' : ' weekly readings') + ' so far, from ' + h[0][0]
        + '. The free price board shows only the current price and no history, so this line grows by one point each Monday.');
    }));
    const pc = (latest.price_compare || {}).items || [];
    const usd = (it) => (it.unit === '$ per 512Gb' ? ' per 512Gb' : ' per chip');
    const cSets = pc.filter((it) => it.contract.length).map((it) => line(it.name + ' contract', it.contract.map(([d, v]) => ({ x: d, y: v, src: it.basis })), COL[it.id], { borderDash: [6, 4], pointRadius: 4, stepped: 'before' }));
    if (cSets.length) {
      new Chart($('c-contract-usd'), {
        type: 'line',
        data: { datasets: cSets },
        options: { maintainAspectRatio: false, interaction: { mode: 'nearest', intersect: false },
          scales: { x: { type: 'category', labels: dates(cSets) }, y: { title: { display: true, text: '$' }, beginAtZero: true } } },
      });
    }
    const tb = document.querySelector('#pc tbody');
    tb.replaceChildren();
    for (const it of pc) {
      const s = it.spot[it.spot.length - 1], c = it.contract[it.contract.length - 1], sp = it.spread[it.spread.length - 1];
      const r = el('tr');
      r.append(el('td', null, it.name));
      r.append(el('td', 'n', s ? money(s[1]) + usd(it) + ' (' + s[0] + ')' : '—'));
      r.append(el('td', 'n', c ? money(c[1]) + usd(it) + ' (' + c[0] + ')' : 'no free data'));
      r.append(el('td', 'n', sp ? sgn(sp[1]) + '%' : '—'));
      const b = el('td', null, it.basis + ' ');
      for (const [label, url] of it.sources || []) {
        const u = safeUrl(url);
        if (!u) continue;
        const a = el('a', null, label);
        a.href = u; a.rel = 'noopener'; a.target = '_blank';
        b.append(a, document.createTextNode(' '));
      }
      r.append(b);
      tb.append(r);
    }
    const sSets = pc.filter((it) => it.spread.length).map((it) => line(it.name, it.spread.map(([d, v, cd, cv]) => ({ x: d, y: v, cd, cv })), COL[it.id]));
    if (sSets.length) {
      new Chart($('c-spread'), {
        type: 'line',
        data: { datasets: sSets },
        options: { maintainAspectRatio: false, interaction: { mode: 'nearest', intersect: false },
          plugins: { tooltip: { callbacks: { afterLabel: (ctx) => 'vs contract price of ' + ctx.raw.cd + ' (' + money(ctx.raw.cv) + ')' } } },
          scales: { x: { type: 'category', labels: dates(sSets), ticks: { maxTicksLimit: 8 } }, y: { title: { display: true, text: '% spot above contract' } } } },
      });
    }
    $('spread-notes').replaceChildren(...pc.map((it) => el('li', null, it.name + ': ' + (it.spread.length
      ? it.spread.length + (it.spread.length === 1 ? ' week' : ' weeks') + ' with a recent contract price, latest ' + sgn(it.spread[it.spread.length - 1][1]) + '% on ' + it.spread[it.spread.length - 1][0] + '.'
      : (it.contract.length ? 'no spot week yet within two months of a published contract price.' : 'no line yet: there is no free contract price to compare with.')))));
    const ch = latest.contract_history;
    const qs = [...new Set([...ch.DRAM, ...ch.NAND].map((r) => r[0]))].sort();
    const val = (p) => qs.map((q) => { const r = ch[p].find((x) => x[0] === q); return r ? r[1] : null; });
    new Chart($('c-contract'), {
      type: 'bar',
      data: { labels: qs, datasets: [{ label: 'DRAM', data: val('DRAM'), backgroundColor: '#2f6fdb' }, { label: 'NAND', data: val('NAND'), backgroundColor: '#1a9e77' }] },
      options: { maintainAspectRatio: false, scales: { x: { ticks: { maxTicksLimit: 12 } }, y: { title: { display: true, text: '% change on the quarter' } } } },
    });
  }

  function plainSwitch() {
    const b = $('plain-toggle');
    let on = true;
    try { on = localStorage.getItem('mew-plain') !== 'off'; } catch (e) { /* storage unavailable: default on */ }
    const apply = () => {
      document.body.classList.toggle('plain-off', !on);
      b.setAttribute('aria-pressed', String(on));
      b.textContent = 'Plain-English explanations: ' + (on ? 'on' : 'off');
    };
    b.addEventListener('click', () => {
      on = !on;
      try { localStorage.setItem('mew-plain', on ? 'on' : 'off'); } catch (e) { /* ignore */ }
      apply();
    });
    apply();
  }

  async function load() {
    plainSwitch();
    try {
      const [l, s] = await Promise.all([
        fetch('data/latest.json', { cache: 'no-cache' }).then((r) => r.json()),
        fetch('data/summary.json', { cache: 'no-cache' }).then((r) => r.json()).catch(() => null),
      ]);
      latest = l;
      const scored = l.indicators.filter((i) => i.group in l.method.group_names).length;
      $('meta').textContent = 'Updated ' + l.run_date + ' · next update Monday · ' + scored + ' scored signals from public sources';
      cards();
      readingsTable();
      gateTable();
      note(s);
      scorecard();
      signals();
      accuracy();
      fetchTable();
      charts();
      outlook();
      $('foot').textContent = 'Generated ' + l.generated + '. Public data only; not investment advice and not the view of any company.';
    } catch (e) {
      $('meta').textContent = 'The data could not be loaded: ' + e;
    }
  }
  load();
})();
