// Public dashboard: reads data/latest.json (deterministic results) and data/summary.json (the weekly note).
(function () {
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const fmt = (v, dp = 1) => (v == null || isNaN(v) ? '—' : (+v).toLocaleString('en-US', { maximumFractionDigits: dp, minimumFractionDigits: 0 }));
  const sgn = (v, dp = 1) => (v == null || isNaN(v) ? '—' : (v > 0 ? '+' : '') + fmt(v, dp));
  const money = (v) => (v == null || isNaN(v) ? '—' : '$' + (+v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
  const safeUrl = (u) => (/^https:\/\//.test(u || '') ? u : null);
  const HZ = { near: 'Next 1–2 quarters', far: 'Quarters 3–4' };
  const qlab = (q) => (q ? 'Q' + q.slice(-1) + ' ' + q.slice(0, 4) : '');
  const qrng = (qs) => (!qs || !qs.length ? '' : qs[0].slice(0, 4) === qs[qs.length - 1].slice(0, 4)
    ? 'Q' + qs[0].slice(-1) + '–Q' + qs[qs.length - 1].slice(-1) + ' ' + qs[0].slice(0, 4) : qlab(qs[0]) + '–' + qlab(qs[qs.length - 1]));
  const hzName = (p, hz) => { const r = latest && latest.products[p][hz]; return r && r.quarters ? qrng(r.quarters) + ' (' + HZ[hz].toLowerCase() + ')' : HZ[hz]; };
  // one palette for every chart: DDR5 deep navy, DDR4 sky blue, NAND green, SSDs orange and purple
  const PAL = { ddr5: '#0b3d91', ddr4: '#4ba3e3', nand: '#1a9e77', ssd512: '#d0612c', ssd1tb: '#7a4fd6', dram: '#2f6fdb' };
  const MEANING = { Red: 'upward cost pressure', Amber: 'mixed signals', Green: 'easing: flat to down', 'No call': 'fewer than two signal groups have current data' };
  const ARROW = (v) => (v == null ? '◌' : v > 0 ? '▲' : v < 0 ? '▼' : '●');
  const CODE = (v) => (v == null ? 'wait' : v > 0 ? 'up' : v < 0 ? 'down' : 'flat');
  const pctl = (xs, p) => { const s = [...xs].sort((a, b) => a - b); if (!s.length) return null; const k = (s.length - 1) * p, lo = Math.floor(k), hi = Math.ceil(k); return s[lo] + (s[hi] - s[lo]) * (k - lo); };
  const plain = (id, parts) => { const box = $(id); if (!box) return; box.replaceChildren(el('b', null, 'In plain English. ')); for (const t of parts) box.append(el('p', null, t)); };
  let latest = null;

  function execSummary() {
    const E = latest.executive;
    if (!E) return;
    const MONS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const rd = latest.run_date;
    $('exec-meta').textContent = 'Run of ' + (+rd.slice(8, 10)) + ' ' + MONS[+rd.slice(5, 7) - 1] + ' ' + rd.slice(0, 4) + '. Built by fixed rules from the readings below; no AI. Colours show where memory contract prices are likely to head in each quarter.';
    const tl = $('timeline');
    tl.replaceChildren();
    tl.append(el('div', 'tl-h tl-p', ''));
    E.timeline.forEach((q, i) => tl.append(el('div', 'tl-h' + (i === 0 ? ' tl-now' : ''), i === 0 ? q + ' · now' : q)));
    const WORD = { Red: 'Rising cost pressure', Amber: 'Mixed signals', Green: 'Easing, flat to down' };
    for (const p of ['DRAM', 'NAND']) {
      tl.append(el('div', 'tl-p', p));
      const now = el('div', 'tl-now-cell');
      const pubs = E.now_published[p] || [];
      now.append(el('div', 'tl-small', 'In progress. Published:'));
      for (const f of pubs) now.append(el('div', 'tl-small', f.segment + ' ' + sgn(f.low, 0) + '% to ' + sgn(f.high, 0) + '%'));
      if (!pubs.length) now.append(el('div', 'tl-small', 'no published figure'));
      tl.append(now);
      for (const hz of ['near', 'far']) {
        const r = latest.products[p][hz];
        const b = el('div', 'band ' + (r.state ? r.state.toLowerCase() : 'nocall') + (r.state && !r.validated ? ' nv' : ''));
        b.style.gridColumn = hz === 'near' ? '3 / span 2' : '5 / span 2';
        b.append(el('div', 'bq', qrng(r.quarters) + ' · ' + HZ[hz].toLowerCase()));
        b.append(el('div', 'bs', r.state ? WORD[r.state] : 'No call'));
        const a = (latest.backtest[p] || {})[hz] ? latest.backtest[p][hz].actual : null;
        b.append(el('div', 'bv', (r.validated ? 'Validated' : 'Not yet validated') + (a && a.calls ? ' · right ' + a.hits + ' of ' + a.calls + ' in past cycles' : '')));
        if (hz === 'near') {
          const pf = (latest.published_forecasts || []).filter((f) => f.product === p && r.quarters && f.quarter === r.quarters[0] && f.low != null && /^(Conventional|NAND)/.test(f.segment))[0];
          if (pf) b.append(el('div', 'bp', 'TrendForce ' + qlab(pf.quarter) + ': ' + sgn(pf.low, 0) + '% to ' + sgn(pf.high, 0) + '%'));
        }
        tl.append(b);
      }
    }
    const ul = $('exec-lines');
    ul.replaceChildren();
    for (const l of E.lines) {
      const li = el('li', 'ex-' + l.key);
      li.append(el('b', null, l.head + ' '));
      if (l.detail) li.append(el('span', 'subl', l.detail));
      ul.append(li);
    }
  }

  function cards() {
    const box = $('cards');
    box.replaceChildren();
    for (const p of ['DRAM', 'NAND']) {
      for (const hz of ['near', 'far']) {
        const r = latest.products[p][hz];
        const st = r.state || 'No call';
        const c = el('div', 'card ' + (r.state ? st.toLowerCase() : 'nocall'));
        const head = el('div', 'label', p + ' · ' + hzName(p, hz));
        if (r.state && !r.validated) head.append(el('span', 'badge', 'Not validated'));
        c.append(head);
        // the box colour shows the state; its name stays readable for screen readers only
        const m = el('div', 'meaning');
        m.append(el('span', 'sr-only', st + ': '), document.createTextNode(r.state ? MEANING[st] : 'No call: ' + MEANING[st]));
        c.append(m);
        c.append(el('div', 'small', 'Signal agreement: ' + r.confidence.toLowerCase() + (r.agreement != null ? ' (' + r.agreement + '% of voting signals point the same way)' : '') + ' · composite ' + sgn(r.composite, 2)));
        const l = r.likely || {};
        c.append(el('div', 'small', l.n ? ('After past quarters with the same readings, by ' + qlab(l.quarter) + ': median ' + sgn(l.median) + '% from today, middle half ' + sgn(l.p25) + '% to ' + sgn(l.p75) + '%, ' + l.n + ' cases' + (l.n < 5 ? ', thin' : '')) : 'No past quarters with these readings.'));
        if (r.held) c.append(el('div', 'small', 'Held at amber: the leading signals read ' + r.held.from.toLowerCase() + ', but company revenue and margins (confirmation) point ' + r.held.confirmation + '.'));
        else if (hz === 'near' && (st === 'Red' || st === 'Green') && r.confirmation != null) {
          const agrees = r.confirmation !== 0 && (r.confirmation > 0) === (st === 'Red');
          c.append(el('div', 'small', r.confirmation === 0 ? 'Confirmation (company revenue and margins): neutral.' : agrees ? 'Confirmed by company revenue and margins.' : 'Not confirmed: company revenue and margins point the other way, as they often do near a turn.'));
        }
        if (!r.validated) c.append(el('div', 'small', r.validation));
        if (r.pending) c.append(el('div', 'small', 'Pending change to ' + r.pending + ': needs one more weekly run to confirm.'));
        box.append(c);
      }
    }
    const names = latest.method.group_names;
    const why = (p, hz) => {
      const r = latest.products[p][hz];
      const parts = r.groups_used.map((g) => { const v = latest.products[p].groups[g].vote; return names[g].toLowerCase() + ' ' + (v == null ? 'has no data' : v > 0 ? 'points up' : v < 0 ? 'points down' : 'is neutral'); });
      return p + ', ' + hzName(p, hz) + ': ' + parts.join(', ') + ', so the box is ' + (r.state ? r.state.toLowerCase() + ' (' + MEANING[r.state] + ')' : 'grey (no call)') + '.';
    };
    plain('cards-plain', [
      'Each box answers one question: over that period, are memory contract prices more likely to rise (red), fall or stay flat (green), or is the evidence mixed (amber)? The colour comes from the leading signals: spot price momentum, chips against modules, spot against contract and supplier inventory for the next 1–2 quarters, plus AI demand for quarters 3–4. Company revenue and margins are shown as a check under the next 1–2 quarters\' box: ' + (latest.method.gate ? 'when they point the other way, the box stays amber.' : 'in the replay, holding a call back when they disagreed made the calls worse, because they turn after prices do, so they do not change the colour.'),
      '"Not validated" means that when these rules were replayed on past years, they did not beat the simplest possible guess, "next quarter will look like the last one", or too few quarters could be compared. Treat those boxes as a scenario to plan for, not a forecast to act on.',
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
    const LEAD = { tightness: 'Tier 1 · 3–6 months ahead', inventory: 'Tier 1 · 3–6 months ahead', demand: 'Tier 1 · 6–12 months ahead', corroboration: 'Tier 2 · same quarter' };
    const COUNTS = { tightness: 'both horizons', inventory: 'both horizons', demand: 'quarters 3–4',
      corroboration: latest.method.gate ? 'confirms: can hold the next 1–2 quarters at amber' : 'a check shown beside the next 1–2 quarters; does not change the colour' };
    const wts = latest.method.weighting === 'document' ? latest.method.doc_weights : null;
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
        const line = HZ[hz] + ': ' + (wts ? 'weighted ' : '') + 'average of ' + r.groups_used.map((g) => names[g] + (wts ? ' (weight ' + wts[g][p] + ')' : '') + ' ' + (pr.groups[g].vote == null ? 'n/a' : sgn(pr.groups[g].vote, 0))).join(', ')
          + ' = ' + sgn(r.composite, 2) + ' → ' + (r.held ? r.held.from + ', held at Amber by confirmation (' + r.held.confirmation + ')' : r.state ? r.state + ' (' + MEANING[r.state] + ')' : 'no call') + (r.validated ? '' : ' · not validated');
        box.append(el('p', 'formula', line));
        const up = vs.filter((x) => x > 0).length, dn = vs.filter((x) => x < 0).length;
        sentences.push(p + ', ' + HZ[hz].toLowerCase() + ': ' + up + ' of the ' + r.groups_used.length + ' groups point up and ' + dn + ' point down, so the average is ' + sgn(r.composite, 2) + ' and the box is ' + (r.state ? r.state.toLowerCase() : 'grey') + '.');
      }
      const cap = latest.indicators.filter((x) => x.group === 'capacity' && x.products.includes(p)).map((x) => x.name);
      if (cap.length) box.append(el('p', 'subl', 'Tier 3, sizes and times a move but never votes: ' + cap.join(', ') + ', and the new-fab timelines.'));
      const ctx = latest.indicators.filter((x) => !(x.group in names) && x.group !== 'capacity' && x.products.includes(p)).map((x) => x.name);
      if (ctx.length) box.append(el('p', 'subl', 'Shown for context, not counted: ' + ctx.join(', ') + '.'));
    }
    plain('sc-plain', [
      'Think of it as a vote. Price signals vote on a fixed band: spot up more than 5% on the quarter before is an up vote, down more than 5% a down vote; chips costing more than the module they go into is an up vote. Slower signals compare their latest reading with their own last 8 quarters. Signals that move together sit in one group, and each group casts one vote, the side most of its signals took, so a single odd reading cannot swing the result.',
      'For each period we average the group votes: +1 means every group points up, −1 every group points down, 0 means they cancel out. Above +0.4 is red, below −0.1 green, and anything between amber. ' + (latest.method.weighting === 'document' ? 'The groups are weighted as in the design note (market tightness 0.20, supplier inventory 0.18, AI demand 0.27 for DRAM and 0.12 for NAND), because that did best when the rules were replayed on past years. ' : '') + (latest.method.gate ? 'For the next 1–2 quarters, company revenue and margins then act as a check: if they point the other way, the box stays amber.' : 'Company revenue and margins are shown as a check but do not change the colour.'),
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
        tr.append(el('td', null, qlab(r.quarter)), el('td', 'n', r.n));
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
      $('out-note-' + p).textContent = o.analogs.length + ' past quarter ends matched (' + o.match + '): ' + o.analogs.join(', ') + '. Dashed line: median after all past quarter ends.'
        + (fc ? ' ' + fc + ' of the quarter values used are TrendForce forecasts, because no realized figure was published for them.' : '');
      if (typeof Chart === 'undefined') continue;
      const labels = o.rows.map((r) => r.quarter);
      // The axis is held between -100% and +200% so the usual range stays readable; a value beyond it is drawn on the
      // edge with a triangle, its real value in the tooltip, and the number of paths beyond the edge is printed on top.
      const CAP = 200, FLOOR = -100;
      const at = (arr) => labels.map((_, k) => (arr[k] == null ? null : arr[k]));
      const clampSet = (arr) => at(arr).map((v) => (v == null ? null : Math.max(FLOOR, Math.min(CAP, v))));
      const over = (arr) => (ctx) => { const v = at(arr)[ctx.dataIndex]; return v != null && (v > CAP || v < FLOOR); };
      const ds = o.paths.map((x) => ({ label: 'after ' + x.from, data: clampSet(x.cum), real: at(x.cum), borderColor: 'rgba(128,128,128,0.35)', borderWidth: 1, tension: 0, spanGaps: false,
        pointRadius: (ctx) => (over(x.cum)(ctx) ? 4 : 0), pointStyle: 'triangle', pointBackgroundColor: 'rgba(110,110,110,0.75)', pointBorderColor: 'rgba(110,110,110,0.75)' }));
      ds.push({ label: 'Middle half of matched cases', data: clampSet(o.rows.map((r) => r.p75)), real: at(o.rows.map((r) => r.p75)), borderColor: 'transparent', backgroundColor: 'rgba(47,111,219,0.15)', pointRadius: 0, fill: '+1' });
      ds.push({ label: 'Middle half (bottom)', data: clampSet(o.rows.map((r) => r.p25)), real: at(o.rows.map((r) => r.p25)), borderColor: 'transparent', pointRadius: 0, fill: false });
      ds.push({ label: 'Median of matched cases', data: clampSet(o.rows.map((r) => r.median)), real: at(o.rows.map((r) => r.median)), borderColor: PAL.ddr5, backgroundColor: PAL.ddr5, borderWidth: 3, pointRadius: 3, tension: 0 });
      ds.push({ label: 'Median after all quarters', data: clampSet(o.rows.map((r) => r.all_quarters_median)), real: at(o.rows.map((r) => r.all_quarters_median)), borderColor: '#999', borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0 });
      const pf = pubs.filter((f) => f.product === p && f.low != null && labels.includes(f.quarter) && /^(Conventional|NAND)/.test(f.segment));
      for (const f of pf) ds.push({ label: 'Published forecast ' + qlab(f.quarter) + ': ' + range(f), data: labels.map((q) => (q === f.quarter ? (f.low + f.high) / 2 : null)), borderColor: '#c98a00', backgroundColor: '#c98a00', pointRadius: 7, pointStyle: 'rectRot', showLine: false });
      const beyond = labels.map((_, k) => o.paths.filter((x) => x.cum[k] != null && x.cum[k] > CAP).length);
      if (beyond.some((n) => n)) ds.push({ label: 'Path above +200% (count on top, value in tooltip)', data: labels.map(() => null), borderColor: 'rgba(110,110,110,0.75)', backgroundColor: 'rgba(110,110,110,0.75)', pointStyle: 'triangle', pointRadius: 5, showLine: false });
      const lo = Math.max(FLOOR, Math.floor((Math.min(0, ...o.rows.filter((r) => r.n).map((r) => r.p10)) - 10) / 10) * 10);
      const hi = Math.min(CAP, Math.ceil((Math.max(0, ...o.rows.filter((r) => r.n).map((r) => r.p90)) + 10) / 10) * 10);
      const edge = { id: 'edge', afterDatasetsDraw(c) {
        const { ctx, chartArea, scales } = c;
        if (!beyond.some((n) => n) || hi < CAP) return;
        ctx.save(); ctx.font = '600 11px sans-serif'; ctx.fillStyle = '#5d6670'; ctx.textAlign = 'center';
        beyond.forEach((n, k) => { if (n) ctx.fillText('▲' + n, scales.x.getPixelForValue(k), chartArea.top - 4); });
        ctx.restore();
      } };
      if (outCharts[p]) outCharts[p].destroy();
      outCharts[p] = new Chart($('c-out-' + p), {
        type: 'line', data: { labels, datasets: ds }, plugins: [edge],
        options: { maintainAspectRatio: false, interaction: { mode: 'nearest', intersect: false }, layout: { padding: { top: 14 } },
          plugins: { legend: { labels: { usePointStyle: true, filter: (it) => !/^after |Middle half \(bottom\)/.test(it.text) } },
            tooltip: { callbacks: { label: (ctx) => { const r = ctx.dataset.real; const v = r ? r[ctx.dataIndex] : ctx.parsed.y; return ctx.dataset.label + ': ' + sgn(v) + '%' + (r && (v > CAP || v < FLOOR) ? ' (beyond the axis)' : ''); } } } },
          scales: { x: { ticks: { callback: (v) => qlab(labels[v]) } }, y: { min: lo, max: hi, title: { display: true, text: '% change in contract price from now' } } } },
      });
      const nb = beyond.reduce((x, y) => Math.max(x, y), 0);
      if (nb) $('out-note-' + p).textContent += ' The axis stops at +200%: paths above it run along the top edge, ▲n above a quarter counts how many, and the tooltip gives the real value.';
    }
  }

  function accuracy() {
    const bt = latest.backtest;
    const tb = document.querySelector('#acc tbody');
    tb.replaceChildren();
    const sent = [];
    for (const p of Object.keys(bt)) {
      for (const hz of ['near', 'far']) {
        const b = bt[p][hz], a = b.actual;
        if ((p === 'PC DRAM' || p === 'Client SSD') && !a.windows) continue;
        const tr = el('tr');
        const st = el('td');
        st.append(el('span', 'chip ' + (b.validated ? 'down' : 'wait'), b.validated ? 'Validated' : 'Not validated'));
        const of = (rate, hits, n) => (rate == null ? '—' : rate + '% (' + hits + ' of ' + n + ')');
        tr.append(el('td', 'nm', p), el('td', null, HZ[hz]), st,
          el('td', 'n', of(a.hit_rate, a.hits, a.calls)),
          el('td', 'n', a.same_dates.calls ? a.same_dates.persistence_hits + ' of ' + a.same_dates.calls + ' (rules: ' + a.same_dates.hits + ')' : '—'),
          el('td', 'n', a.spot_only.calls ? of(a.spot_only.hit_rate, a.spot_only.hits, a.spot_only.calls) : 'too little history'),
          el('td', 'n', a.missed_increases), el('td', 'n', a.false_alarms),
          el('td', 'n', a.windows + ' (' + a.calls + ')'));
        tb.append(tr);
        const right = a.hit_rate == null ? 0 : Math.round(a.hit_rate * a.calls / 100);
        if (p === 'DRAM' || p === 'NAND') sent.push(p + ', ' + HZ[hz].toLowerCase() + ': on past quarters whose outcome is known, the rules made ' + a.calls + ' calls and were right ' + right + (right === 1 ? ' time' : ' times')
          + (a.hit_rate != null ? ' (' + a.hit_rate + '%)' : '') + '. On the ' + a.same_dates.calls + ' where the simple rule "the next quarters look like the last one" can be scored too, the rules were right ' + a.same_dates.hits + ' and the simple rule ' + a.same_dates.persistence_hits + '. The rules missed ' + a.missed_increases + ' price rise' + (a.missed_increases === 1 ? '' : 's') + ' of 3% or more and raised ' + a.false_alarms + ' false alarm' + (a.false_alarms === 1 ? '' : 's') + '. ' + (b.validated ? 'That beats the simple rule, so the horizon is validated.' : 'That does not beat the simple rule, so the horizon is not validated.'));
      }
    }
    const ap = (p, hz) => bt[p][hz].all_published;
    $('acc-note').textContent = 'Including quarters where TrendForce only ever published a forecast, the hit rates would be DRAM ' + ap('DRAM', 'near').hit_rate + '% and ' + ap('DRAM', 'far').hit_rate + '%, NAND ' + ap('NAND', 'near').hit_rate + '% and ' + ap('NAND', 'far').hit_rate
      + '% (next 1–2 quarters and quarters 3–4). Neighbouring windows share a quarter, so there are about half as many independent tests as windows. Spot prices come from archived copies of TrendForce\'s public price pages from 2015; module spot (for the chips-versus-module signal) starts in 2022 and contract prints are sparse before 2025. PC DRAM and client SSD rows are measured from TrendForce\'s own price prints, which reach back only to 2025, so they have few tests so far. The two-week colour confirmation is not part of the replay.';
    plain('acc-plain', [
      'We went back to the end of every quarter since 2016, ran the same rules using only the data that had been published by that day, and checked what contract prices actually did next. It is like grading a weather forecast against the weather that followed.',
      'A "call" is a red box (prices will rise 3% or more) or a green box (they will not). Amber makes no call. We compare the hit rate with a simple rule anyone could use: "the next quarters will look like the last one". A horizon is marked validated only if it was right more often than that rule on the very same quarters, with at least eight of them.',
      ...sent,
    ]);
    const mx = document.querySelector('#mx tbody');
    mx.replaceChildren();
    for (const p of Object.keys(bt)) {
      for (const hz of ['near', 'far']) {
        const m = bt[p][hz].actual.matrix;
        for (const st of ['Red', 'Amber', 'Green', 'No call']) {
          if (!m[st]) continue;
          const v = latest.replay.ledger.filter((r) => r.product === p && r.horizon === hz && (r.state || 'No call') === st && r.basis === 'actual').map((r) => r.realized);
          const tr = el('tr');
          tr.append(el('td', 'nm', p), el('td', null, HZ[hz]), el('td', null, st), el('td', 'n', m[st].up), el('td', 'n', m[st].flat), el('td', 'n', m[st].down),
            el('td', null, v.length && v.length < 5 ? 'too few cases for a median (' + v.length + ')' : v.length ? sgn(pctl(v, 0.5)) + '% (' + sgn(pctl(v, 0.25)) + '% to ' + sgn(pctl(v, 0.75)) + '%)' : '—'));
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
    const COL = { ddr4: PAL.ddr4, ddr5: PAL.ddr5, nand: PAL.nand };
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
    const since = new Date(Date.parse(latest.run_date) - 730 * 864e5).toISOString().slice(0, 10);  // last two years: contract prints are continuous from late 2024
    const sSets = pc.filter((it) => it.spread.length).map((it) => line(it.name, it.spread.filter((x) => x[0] >= since).map(([d, v, cd, cv]) => ({ x: d, y: v, cd, cv })), COL[it.id])).filter((d) => d.data.length);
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
      data: { labels: qs, datasets: [{ label: 'DRAM', data: val('DRAM'), backgroundColor: PAL.dram }, { label: 'NAND', data: val('NAND'), backgroundColor: PAL.nand }] },
      options: { maintainAspectRatio: false, scales: { x: { ticks: { maxTicksLimit: 12 } }, y: { title: { display: true, text: '% change on the quarter' } } } },
    });
  }


  function weightsTest() {
    const box = $('wt');
    if (!box || !latest.weights_test) return;
    const tb = box.querySelector('tbody');
    tb.replaceChildren();
    const NAME = { equal_gate: 'Equal group weights, with confirmation check', document_gate: "Document's weights, with confirmation check",
      equal_nogate: 'Equal group weights, no confirmation check', document_nogate: "Document's weights, no confirmation check" };
    for (const [k, w] of Object.entries(latest.weights_test)) {
      const tr = el('tr', w.in_use ? 'inuse' : null);
      tr.append(el('td', 'nm', (NAME[k] || k) + (w.in_use ? ' (in use)' : '')));
      for (const key of ['DRAM near', 'DRAM far', 'NAND near', 'NAND far']) {
        const r = w.rows[key];
        tr.append(el('td', 'n', r.hit_rate == null ? '—' : r.hit_rate + '% (' + r.hits + ' of ' + r.calls + ')'));
      }
      tr.append(el('td', 'n', w.hit_rate == null ? '—' : w.hit_rate + '% (' + w.hits + ' of ' + w.calls + ')'));
      tr.append(el('td', 'n', w.same_dates.persistence_hits + ' of ' + w.same_dates.calls + ' (rules: ' + w.same_dates.hits + ')'));
      tb.append(tr);
    }
  }

  const pcCharts = {};
  function pcLayer() {
    const P = latest.pc;
    if (!P) return;
    const tb = document.querySelector('#pcl tbody');
    tb.replaceChildren();
    for (const c of P.configs) {
      const tr = el('tr');
      const n = c.now;
      tr.append(el('td', 'nm', c.name), el('td', null, c.spec),
        el('td', 'n', n ? money(n.dram) : '—'), el('td', 'n', n ? money(n.ssd) : '—'), el('td', 'n', n ? money(n.total) : '—'),
        el('td', 'n', c.vs_3m == null ? '—' : sgn(c.vs_3m) + '%'), el('td', 'n', c.vs_12m == null ? '—' : sgn(c.vs_12m) + '%'));
      tb.append(tr);
    }
    const n0 = P.configs[0] && P.configs[0].now;
    $('pcl-asof').textContent = n0 ? 'PC DRAM at ' + money(n0.dram_per_gb) + ' per GB (' + n0.dram_item + ' contract, ' + n0.dram_as_of + ' print); SSDs at the ' + n0.ssd_as_of + ' contract print.' : '';
    const pt = document.querySelector('#pcp tbody');
    pt.replaceChildren();
    for (const c of P.configs) {
      for (const r of c.plan) {
        const tr = el('tr');
        const usd0 = (v) => '$' + Math.round(v).toLocaleString('en-US');
        tr.append(el('td', 'nm', c.name), el('td', null, r.quarter ? qlab(r.quarter) : ('+' + r.h + 'Q')), el('td', 'n', usd0(r.low)), el('td', 'n', usd0(r.mid)), el('td', 'n', usd0(r.high)),
          el('td', 'n', r.buffer_pct == null ? '—' : '+' + r.buffer_pct + '%'), el('td', 'n', r.n));
        pt.append(tr);
      }
    }
    $('pcl-note').textContent = P.note;
    // history, then the planning range (middle half of past paths) as a shaded band with its middle case dashed
    const CC = [PAL.ddr5, PAL.ssd512];
    const rgba = (hex, a) => 'rgba(' + [1, 3, 5].map((k) => parseInt(hex.slice(k, k + 2), 16)).join(',') + ',' + a + ')';
    const QE = { 1: '03-31', 2: '06-30', 3: '09-30', 4: '12-31' };
    const qEnd = (q) => q.slice(0, 4) + '-' + QE[q.slice(-1)];
    const ds = [];
    P.configs.forEach((c, i) => {
      const hist = c.history.map((h) => ({ x: h[0], y: h[1] }));
      ds.push({ label: c.name + ' (' + c.spec + ')', data: hist, borderColor: CC[i], backgroundColor: CC[i], pointRadius: 2, tension: 0.2 });
      // planning datasets are labelled briefly so the legend stays short
      const last = hist[hist.length - 1];
      const plan = (c.plan || []).filter((r) => r.quarter);
      if (!last || !plan.length) return;
      const pts = (key) => [last].concat(plan.map((r) => ({ x: qEnd(r.quarter), y: r[key], q: r.quarter, n: r.n })));
      ds.push({ label: c.name.split(' ')[0] + ': planning range', data: pts('high'), borderColor: 'transparent', backgroundColor: rgba(CC[i], 0.16), pointRadius: 0, fill: '+1', tension: 0.2 });
      ds.push({ label: c.name + ': range bottom', data: pts('low'), borderColor: 'transparent', pointRadius: 0, fill: false, tension: 0.2 });
      ds.push({ label: c.name.split(' ')[0] + ': middle case', data: pts('mid'), borderColor: CC[i], backgroundColor: CC[i], borderDash: [6, 4], pointRadius: 3, tension: 0.2 });
    });
    const labels = [...new Set(ds.flatMap((d) => d.data.map((q) => q.x)))].sort();
    const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const tick = (lbl) => MON[+lbl.slice(5, 7) - 1] + ' ' + lbl.slice(2, 4);
    if (pcCharts.cost) pcCharts.cost.destroy();
    if (labels.length) pcCharts.cost = new Chart($('c-pc-cost'), { type: 'line', data: { datasets: ds },
      options: { maintainAspectRatio: false, interaction: { mode: 'nearest', intersect: false },
        plugins: { legend: { labels: { filter: (it) => !/range bottom/.test(it.text) } },
          tooltip: { callbacks: { label: (ctx) => ctx.dataset.label + ': ' + money(ctx.parsed.y) + (ctx.raw.q ? ' (' + qlab(ctx.raw.q) + ', ' + ctx.raw.n + ' past cases)' : '') } } },
        scales: { x: { type: 'category', labels, ticks: { maxTicksLimit: 12, callback: (v) => tick(labels[v]) } },
          y: { title: { display: true, text: '$ per notebook (memory + storage)' }, beginAtZero: true } } } });
    const LC = { ddr5_8gb_sodimm: PAL.ddr5, ddr4_8gb_sodimm: PAL.ddr4, ssd_512_contract: PAL.ssd512, ssd_1tb_contract: PAL.ssd1tb };
    const ls = P.lines.filter((l) => l.points.length).map((l) => ({ label: l.name, data: l.points.map((q) => ({ x: q[0], y: q[1] })), borderColor: LC[l.id], backgroundColor: LC[l.id], pointRadius: 2, tension: 0.2 }));
    const ll = [...new Set(P.lines.flatMap((l) => l.points.map((q) => q[0])))].sort();
    if (pcCharts.lines) pcCharts.lines.destroy();
    if (ll.length) pcCharts.lines = new Chart($('c-pc-lines'), { type: 'line', data: { datasets: ls },
      options: { maintainAspectRatio: false, scales: { x: { type: 'category', labels: ll, ticks: { maxTicksLimit: 10 } }, y: { title: { display: true, text: '$ per module or drive' } } } } });
    const m = P.configs[0];
    plain('pcl-plain', [
      'What the memory and storage in a notebook cost at public prices today, and what to budget for the next four quarters.',
      m && m.now ? 'A mainstream notebook (16GB DDR5 + 512GB SSD) carries about ' + money(m.now.total) + ' of memory and storage at these prices' + (m.vs_12m != null ? ', ' + sgn(m.vs_12m) + '% on a year ago' : '') + '.' : '',
      'The planning range is not a forecast of your price. It takes what contract prices did after past quarters that looked like this one and applies the middle half of those outcomes to today\'s cost. The buffer column is how much to hold above the middle case to cover the high end of that range.',
    ].filter(Boolean));
  }

  function alerts() {
    const ul = $('alerts-list');
    if (!ul) return;
    ul.replaceChildren();
    const tr = latest.triggers || [];
    for (const t of tr) {
      const li = el('li', t.fired ? 'fired' : 'quiet');
      li.append(el('span', 'chip ' + (t.fired ? 'up' : 'flat'), t.fired ? 'Triggered' : 'Quiet'), document.createTextNode(' ' + t.title + '. '));
      if (t.lines && t.lines.length) li.append(el('span', 'subl', t.lines.join(' · ')));
      ul.append(li);
    }
    const a = latest.alerts || {};
    $('alerts-note').textContent = (tr.some((t) => t.fired) ? 'Each triggered alert is opened as an issue in the GitHub repository, which notifies whoever watches it. ' : '')
      + 'Checked every Monday from public data; no AI is involved in the triggers.' + (a.error ? ' Last attempt to open issues failed: ' + a.error : '');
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
      execSummary();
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
      weightsTest();
      pcLayer();
      alerts();
      $('foot').textContent = 'Generated ' + l.generated + '. Public data only; not investment advice and not the view of any company.';
    } catch (e) {
      $('meta').textContent = 'The data could not be loaded: ' + e;
    }
  }
  load();
})();
