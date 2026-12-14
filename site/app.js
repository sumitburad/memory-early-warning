// Public dashboard: reads data/latest.json (deterministic results) and data/summary.json (the weekly note).
(function () {
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const fmt = (v, dp = 1) => (v == null || isNaN(v) ? '—' : (+v).toLocaleString('en-US', { maximumFractionDigits: dp, minimumFractionDigits: 0 }));
  const sgn = (v, dp = 1) => (v == null || isNaN(v) ? '—' : (v > 0 ? '+' : '') + fmt(v, dp));
  const safeUrl = (u) => (/^https:\/\//.test(u || '') ? u : null);
  const HZ = { near: 'Next 1–2 quarters', far: 'Quarters 3–4' };
  const MEANING = { Red: 'strong upward cost pressure', Amber: 'rising but moderating, or mixed', Green: 'flat to down', 'No call': 'fewer than two signal groups have current data' };
  let latest = null;
  let product = 'DRAM';

  function cards() {
    const box = $('cards');
    box.replaceChildren();
    for (const p of ['DRAM', 'NAND']) {
      for (const hz of ['near', 'far']) {
        const r = latest.products[p][hz];
        const st = r.state || 'No call';
        const c = el('div', 'card ' + (r.state ? st.toLowerCase() : 'nocall'));
        c.append(el('div', 'label', p + ' · ' + HZ[hz]));
        c.append(el('div', 'state', st));
        c.append(el('div', null, MEANING[st] || 'not enough data'));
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

  function signals() {
    const tb = document.querySelector('#sig tbody');
    tb.replaceChildren();
    const groups = latest.products[product].groups;
    for (const g of Object.keys(latest.method.group_names)) {
      const gv = groups[g];
      const tr = el('tr', 'grp');
      const td = el('td', null, latest.method.group_names[g] + ' · group vote ' + (gv.vote == null ? 'none' : sgn(gv.vote, 0)));
      td.colSpan = 7;
      tr.append(td);
      tb.append(tr);
      for (const i of latest.indicators.filter((x) => x.group === g && x.products.includes(product))) {
        const r = el('tr');
        r.append(el('td', null, ''));
        r.append(el('td', null, i.name + (gv.driver === i.id ? ' (strongest)' : '') + (i.direction < 0 ? ' · rise points down' : '')));
        r.append(el('td', 'n', i.latest == null ? '—' : fmt(i.latest, 2) + ' ' + i.unit));
        r.append(el('td', null, (i.as_of || '—') + (i.stale ? ' (stale)' : '')));
        r.append(el('td', 'n', i.z == null ? '—' : sgn(i.z, 2)));
        const v = el('td', i.vote > 0 ? 'up' : i.vote < 0 ? 'down' : 'flat', i.vote == null ? 'too little history' : i.vote > 0 ? '▲ up' : i.vote < 0 ? '▼ down' : '• neutral');
        r.append(v);
        const s = el('td');
        const u = safeUrl(i.source_url);
        if (u) { const a = el('a', null, i.source); a.href = u; a.rel = 'noopener'; a.target = '_blank'; s.append(a); } else s.textContent = i.source;
        r.append(s);
        tb.append(r);
      }
    }
    document.querySelectorAll('.tab').forEach((b) => b.setAttribute('aria-selected', b.dataset.p === product ? 'true' : 'false'));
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
    const series = [['spot_ddr4', '#2f6fdb'], ['spot_ddr5', '#7a4fd6'], ['spot_wafer', '#1a9e77']].filter(([id]) => byId[id] && byId[id].history.length);
    new Chart($('c-spot'), {
      type: 'line',
      data: { datasets: series.map(([id, c]) => ({ label: byId[id].name, data: byId[id].history.map(([d, v]) => ({ x: d, y: v })), borderColor: c, backgroundColor: c, pointRadius: 0, borderWidth: 2, tension: 0 })) },
      options: { maintainAspectRatio: false, parsing: true, interaction: { mode: 'nearest', intersect: false },
        scales: { x: { type: 'category', labels: [...new Set(series.flatMap(([id]) => byId[id].history.map(([d]) => d)))].sort(), ticks: { maxTicksLimit: 8 } }, y: { title: { display: true, text: '$' } } } },
    });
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
      $('meta').textContent = 'Updated ' + l.run_date + ' · next update Monday · ' + l.indicators.length + ' indicators from public sources';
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
  document.querySelectorAll('.tab').forEach((b) => b.addEventListener('click', () => { product = b.dataset.p; signals(); }));
  load();
})();
