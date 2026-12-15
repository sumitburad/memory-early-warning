// Public dashboard: reads data/latest.json (deterministic results) and data/summary.json (the weekly note).
(function () {
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const fmt = (v, dp = 1) => (v == null || isNaN(v) ? '—' : (+v).toLocaleString('en-US', { maximumFractionDigits: dp, minimumFractionDigits: 0 }));
  const sgn = (v, dp = 1) => (v == null || isNaN(v) ? '—' : (v > 0 ? '+' : '') + fmt(v, dp));
  const money = (v) => (v == null || isNaN(v) ? '—' : '$' + (+v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
  const safeUrl = (u) => (/^https:\/\//.test(u || '') ? u : null);
  const HZ = { near: 'Next 1–2 quarters', far: 'Quarters 3–4' };
  const MEANING = { Red: 'strong upward cost pressure', Amber: 'rising but moderating, or mixed', Green: 'flat to down', 'No call': 'fewer than two signal groups have current data' };
  let latest = null;

  function cards() {
    const box = $('cards');
    box.replaceChildren();
    for (const p of ['DRAM', 'NAND']) {
      for (const hz of ['near', 'far']) {
        const r = latest.products[p][hz];
        const st = r.state || 'No call';
        const c = el('div', 'card ' + (r.state ? st.toLowerCase() : 'nocall'));
        c.append(el('div', 'label', p + ' · ' + HZ[hz]));
        // the box colour shows the state; its name stays readable for screen readers only
        const m = el('div', 'meaning');
        m.append(el('span', 'sr-only', st + ': '), document.createTextNode(r.state ? MEANING[st] : 'No call: ' + MEANING[st]));
        c.append(m);
        c.append(el('div', 'small', 'Composite ' + sgn(r.composite, 2) + ' · ' + r.confidence + ' confidence' + (r.agreement != null ? ' (' + r.agreement + '% of votes agree)' : '')));
        const l = r.likely || {};
        c.append(el('div', 'small', l.n ? ('After past quarters in this state: median ' + sgn(l.median) + '%, middle half ' + sgn(l.p25) + '% to ' + sgn(l.p75) + '% (' + l.n + ' quarters)') : 'No past quarters in this state yet.'));
        if (r.pending) c.append(el('div', 'small', 'Pending change to ' + r.pending + ': needs one more weekly run to confirm.'));
        box.append(c);
      }
    }
  }

  function note(s) {
    const t = (s && s.text) || {};
    $('note-by').textContent = s ? (s.source === 'gemini'
      ? 'Written by Google Gemini (' + s.model + ') from the aggregated numbers on this page; every number it used was checked against them' + (s.tokens ? ' · ' + s.tokens.toLocaleString() + ' tokens' : '') + '.'
      : 'Plain template note (no AI). ' + (s.note || '')) : '';
    $('note-headline').textContent = t.headline || '';
    $('note-states').textContent = t.states || '';
    $('note-summary').textContent = t.summary || '';
    $('note-dram').textContent = t.dram || '';
    $('note-nand').textContent = t.nand || '';
    $('note-likely').textContent = t.likely_scenario || '';
    for (const [id, items] of [['note-watch', t.watch], ['note-proc', t.procurement]]) {
      $(id).replaceChildren(...(items || []).map((x) => el('li', null, x)));
    }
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

  function backtest() {
    const tb = document.querySelector('#bt tbody');
    tb.replaceChildren();
    for (const p of ['DRAM', 'NAND']) {
      for (const hz of ['near', 'far']) {
        const b = latest.backtest[p][hz];
        const r = el('tr');
        r.append(el('td', null, p), el('td', null, HZ[hz]), el('td', 'n', b.calls), el('td', 'n', b.hit_rate == null ? '—' : b.hit_rate + '%'),
          el('td', 'n', b.persistence_hit_rate == null ? '—' : b.persistence_hit_rate + '%'),
          el('td', 'n', b.hit_rate_on_actuals == null ? '—' : b.hit_rate_on_actuals + '% (' + b.calls_on_actuals + ')'));
        for (const st of ['Red', 'Amber', 'Green']) {
          const x = b.by_state[st];
          r.append(el('td', null, x && x.n ? sgn(x.median) + '% (' + sgn(x.p25) + ' to ' + sgn(x.p75) + ', n=' + x.n + ')' : '—'));
        }
        tb.append(r);
      }
    }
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

  async function load() {
    try {
      const [l, s] = await Promise.all([
        fetch('data/latest.json', { cache: 'no-cache' }).then((r) => r.json()),
        fetch('data/summary.json', { cache: 'no-cache' }).then((r) => r.json()).catch(() => null),
      ]);
      latest = l;
      const scored = l.indicators.filter((i) => i.group in l.method.group_names).length;
      $('meta').textContent = 'Updated ' + l.run_date + ' · next update Monday · ' + scored + ' scored signals from public sources';
      cards();
      note(s);
      signals();
      backtest();
      fetchTable();
      charts();
      $('foot').textContent = 'Generated ' + l.generated + '. Public data only; not investment advice and not the view of any company.';
    } catch (e) {
      $('meta').textContent = 'The data could not be loaded: ' + e;
    }
  }
  load();
})();
