'use strict';
// Front end of the flagbench dashboard. Shows the live status from flagbench-dashboard.py, or a saved snapshot of it.
const $ = s => document.querySelector(s);
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const link = (url, text) => /^https?:/.test(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener">${text}</a>` : '';
const STATUS = {passed: '✓ Passed', partial: '! Partial', failed: '✗ Failed', error: '✗ Error', buildfailed: '✗ Build failed', running: '… Running', noresult: '? No result', notrun: 'Not run'};
const two = n => String(n).padStart(2, '0');
// Times arrive as seconds since 1970 and are shown in the viewer's own time zone.
const when = s => { const d = new Date(s * 1000); return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`; };
const plain = s => STATUS[s].replace(/^\W /, '');
let D, tests, hwName, benchmark = '', shown = '';  // benchmark: the selected one, '' = all; shown: what D was made from
const platforms = hw => D.platforms?.[hw] || (hw === 'bigsky' ? ['bigsky'] : ['sysqemu', 'fpga']);  // older snapshots have no list

const label = a => STATUS[a.state] + (a.total && !['passed', 'buildfailed'].includes(a.state) ? ` ${a.passed}/${a.total}` : '');
const tag = a => `<span class="tag ${a.state}">${label(a)}</span>`;
const testName = t => [hwName[t.hw], t.bench, t.option, t.cc, t.plat].join(' / ');
const count = list => list.reduce((n, t) => (n[t.state] = (n[t.state] || 0) + 1, n), {});
const failing = t => t.state !== 'passed' && t.state !== 'notrun';

async function getJSON(url) {
  const res = await fetch(url, {cache: 'no-store'});
  if (!res.ok) throw new Error(`cannot read ${url} (HTTP ${res.status})`);
  return res.json();
}
const MAX_AGE = 3600;  // seconds; older data is fetched again
const ACTIVE_AGE = 55;  // the same while a run is going, to follow its status
const CACHE = 'flagbench:' + location.pathname;
let current = null, fetched = 0, offline = false;  // current: last copy of the live status; fetched: when this page last asked
try { current = JSON.parse(localStorage.getItem(CACHE)); } catch { /* no usable copy */ }
const snapshotTimes = {};
async function snapshots() {
  const files = await getJSON('api/snapshots'), old = $('#snapshot').value;
  files.forEach(f => { snapshotTimes[f.name] = f.at; });
  $('#snapshot').innerHTML = '<option value="">Current</option>' + files.map(f => `<option value="${esc(f.name)}">${when(f.at)}</option>`).join('');
  $('#snapshot').value = old in snapshotTimes ? old : '';
}
async function fetchCurrent() {
  fetched = Date.now();
  current = await getJSON('api/current');
  try { localStorage.setItem(CACHE, JSON.stringify(current)); } catch { /* storage full or blocked */ }
  await snapshots().catch(() => {});
}
async function load(force) {
  const name = $('#snapshot').value;
  let data;
  if (name) data = await getJSON('data/' + encodeURIComponent(name));
  else {
    const active = !current?.static && current?.runs?.some(r => r.state === 'running');
    const old = !current?.synced_at || Date.now() / 1000 - current.synced_at > (active ? ACTIVE_AGE : MAX_AGE);
    // A copy saved by an older version has no tree: fetch rather than wait for it to age.
    if (force || !current || !current.tree || current.syncing || (old && Date.now() - fetched > (active ? ACTIVE_AGE * 1000 : 5 * 60e3))) {
      $('#refresh').classList.add('busy');
      try { await fetchCurrent(); offline = false; } catch (e) { if (!current) throw e; offline = true; }
    }
    data = current;
  }
  if (name !== $('#snapshot').value) return false;  // another one was picked meanwhile
  $('#synced').textContent = name ? `Snapshot of ${when(snapshotTimes[name])}` : data.synced_at ? `Synced ${when(data.synced_at)}` : 'First sync running…';
  $('#refresh').hidden = !!name;
  $('#refresh').classList.toggle('busy', !name && !!data.syncing && !offline);
  if (!name && data.syncing && !offline) setTimeout(show, 3000);  // the server is syncing: look again shortly
  $('#stale').textContent = !name && offline ? 'Cannot reach the server: showing the last copy this browser saved.'
    : !name && data.static && Date.now() / 1000 - data.synced_at > 1.5 * MAX_AGE ? 'The published data is old: the publisher may have stopped.' : '';
  const key = name + JSON.stringify({...data, generated: '', generated_at: 0, synced_at: 0, syncing: false});
  if (key === shown) return false;  // nothing changed: leave the page alone
  shown = key;
  D = data;
  hwName = Object.fromEntries(D.hardware);
  const fill = (id, all, items) => { const old = $(id).value; $(id).innerHTML = `<option value="">${all}</option>` + items.map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join(''); $(id).value = items.some(([v]) => v === old) ? old : ''; };
  fill('#hw', 'All hardware', D.hardware);
  if (!D.benchmarks.includes(benchmark)) benchmark = '';
  fill('#status', 'Any status', Object.keys(STATUS).map(s => [s, plain(s)]));
  // One entry per test, showing its newest attempt that has a final result.
  tests = [];
  for (const [hw] of D.hardware) for (const bench of D.benchmarks) for (const option of D.options) for (const cc of D.compilers)
    for (const plat of platforms(hw)) {
      const key = [hw, bench, option, cc, plat].join('|'), tries = D.attempts[key] || [];
      const best = tries.find(a => a.state !== 'noresult') || tries[0];  // a running attempt counts as current
      tests.push({key, hw, bench, option, cc, plat, tries, best, newer: best !== tries[0], state: best ? best.state : 'notrun'});
    }
  return true;
}

function pie(n) {
  const states = Object.keys(STATUS).filter(s => s !== 'notrun'), total = states.reduce((t, s) => t + (n[s] || 0), 0);
  const xy = a => `${100 + 97 * Math.sin(a)} ${100 - 97 * Math.cos(a)}`;
  let at = 0;
  const slices = states.filter(s => n[s]).map(s => {
    const from = at, to = at += Math.min(n[s] / total, .99999) * 2 * Math.PI;
    return `<path data-status="${s}" class="${s}" fill="var(--s)" d="M100 100L${xy(from)}A97 97 0 ${to - from > Math.PI ? 1 : 0} 1 ${xy(to)}Z"><title>${plain(s)}: ${n[s]} of ${total}</title></path>`;
  }).join('');
  const shine = '<defs><linearGradient id="shine" x2="0" y2="1"><stop stop-color="#fff" stop-opacity=".55"/><stop offset="1" stop-color="#fff" stop-opacity=".05"/></linearGradient></defs><ellipse cx="100" cy="56" rx="76" ry="48" fill="url(#shine)" pointer-events="none"/>';
  return `<svg viewBox="0 0 200 200" role="img" aria-label="Results of attempted tests">${slices}${total ? shine : ''}</svg>
    <div class="legend">${[...states, 'notrun'].map(s => `<button data-status="${s}" class="${s}${$('#status').value === s ? ' on' : ''}"><i></i>${plain(s)}<b>${n[s] || 0}</b></button>`).join('')}</div>`;
}
function hardware() {
  return D.hardware.map(([hw, title]) => {
    const all = tests.filter(t => t.hw === hw), n = count(all), tried = all.length - (n.notrun || 0);
    return `<div class="meter"><button class="link" data-hw="${esc(hw)}">${esc(title)}</button><div class="bar">${Object.keys(STATUS).filter(s => s !== 'notrun' && n[s]).map(s => `<span class="${s}" style="flex:${n[s]}" title="${plain(s)}: ${n[s]}"></span>`).join('')}</div><span class="sub">${n.passed || 0} passed, ${tried} of ${all.length} tried</span></div>`;
  }).join('');
}
function failingTable(list) {
  list = list.filter(failing).sort((a, b) => b.best.sort - a.best.sort);
  if (!list.length) return '<p class="sub">Nothing here.</p>';
  return `<table class="list"><thead><tr><th>Status</th><th>Test</th><th>Date</th><th></th></tr></thead><tbody>${list.map(t => `<tr data-k="${esc(t.key)}"><td>${tag(t.best)}</td><td><button class="link">${esc(testName(t))}</button></td><td>${when(t.best.sort)}</td><td>${link(t.best.top, 'Jenkins')}</td></tr>`).join('')}</tbody></table>`;
}
function board(list) {
  const want = $('#status').value;
  const cell = t => {
    const dim = want && want !== t.state ? ' dim' : '';
    return t.best ? `<button class="cell ${t.state}${dim}" data-k="${esc(t.key)}" title="${esc(testName(t))}">${label(t.best)}${t.newer ? ' •' : ''}</button>` : `<span class="cell notrun${dim}">Not run</span>`;
  };
  return D.hardware.map(([hw, title]) => {
    const mine = list.filter(t => t.hw === hw), untouched = [];
    if (!mine.length) return '';
    const grids = D.benchmarks.map(bench => {
      const some = mine.filter(t => t.bench === bench);
      if (!some.length) return '';
      if (!benchmark && !some.some(t => t.best)) { untouched.push(bench); return ''; }
      const cols = [...new Set(some.map(t => t.cc + ' ' + t.plat))], at = Object.fromEntries(some.map(t => [t.option + ' ' + t.cc + ' ' + t.plat, t]));
      return `<h3>${esc(bench)}</h3><table class="board"><tr><th></th>${cols.map(c => `<th>${esc(c)}</th>`).join('')}</tr>${D.options.map(o => `<tr><th>${esc(o)}</th>${cols.map(c => `<td>${cell(at[o + ' ' + c])}</td>`).join('')}</tr>`).join('')}</table>`;
    }).join('');
    return `<h2>${esc(title)}</h2>${grids}${untouched.length ? `<p class="sub">Not run: ${untouched.map(b => `<button class="link" data-bench="${esc(b)}">${esc(b)}</button>`).join(', ')}</p>` : ''}`;
  }).join('') + '<p class="sub">• a newer attempt has no result yet</p>';
}
// The head of the overview: what changed since the previous snapshot, and the toolchain version.
function versions() {
  // Snapshots saved before versions were recorded only know it from their results.
  const all = [...new Set(D.versions ? Object.values(D.versions).map(v => v.toolchain) : tests.filter(t => t.best).map(t => t.best.toolchain))].sort();
  return (D.changes?.length ? `<p>Changed since the previous snapshot: ${esc(D.changes.join('; '))}</p>` : '') +
    (all.length ? `<p class="sub">Toolchain SiFive ${esc(all.join(', '))}</p>` : '');
}
function details(key) {
  const t = tests.find(x => x.key === key);
  $('#details').innerHTML = `<form method="dialog"><h2>${esc(testName(t))}</h2><button class="button">Close</button></form>` + t.tries.map(a =>
    `<div class="att">${tag(a)} &nbsp;${when(a.sort)} &nbsp;${esc(a.run)} &nbsp;${link(a.top, 'Jenkins')} &nbsp;${link(a.nfs, 'NFS')}<p class="sub">Toolchain ${esc(a.toolchain)}, dataset ${esc(a.dataset || 'unknown')}${a.modified ? ', <b>modified</b> (CPU or HWDB differs from the core file)' : ''}${a.scores ? ', ' + link(a.scores, 'scores') : ''}</p>` +
    (a.jobs.length > 1 ? `<details><summary>${a.jobs.length} jobs</summary><table class="list">${a.jobs.map(j => `<tr><td>${tag(j)}</td><td>${esc(j.name)}${j.note ? `<br><span class="sub">${esc(j.note)}</span>` : ''}</td><td>${link(j.nfs, 'files')}</td></tr>`).join('')}</table></details>` : '') + '</div>').join('');
  $('#details').showModal();
}
function runsTable() {
  if (!D.runs) return '<p class="sub">This snapshot has no run list.</p>';
  const hw = $('#hw').value, status = $('#status').value;
  const rows = D.runs.filter(r => (!hw || r.core.split(', ').includes(hw)) && (!benchmark || r.bench.split(', ').includes(benchmark)) && (!status || r.state === status));
  if (!rows.length) return '<p class="sub">No runs to show.</p>';
  return `<table class="list"><thead><tr><th>Status</th><th>Run</th><th>Date</th><th>Core</th><th>Benchmark</th><th>By</th><th>Option set</th><th></th></tr></thead><tbody>${rows.map(r => `<tr title="${esc(r.imported ? 'from ' + r.imported : r.comment)}"><td>${tag({state: r.state})}</td><td>${esc(r.id)}</td><td>${when(r.sort)}</td><td>${esc(r.core)}</td><td>${esc(r.bench)}</td><td>${esc(r.user)}</td><td>${esc(r.options || '')}</td><td>${link(r.top, 'Jenkins')} ${link(r.nfs, 'NFS')}</td></tr>`).join('')}</tbody></table>`;
}
const DRY_RUN = 'Dry run mode: the pipeline runs with DRY_RUN_PIPELINE=true and nothing is built.';
const benchName = b => ({'spec2026/intrate': 'spec2026int', 'spec2026/fprate': 'spec2026fp'})[b] || b;
const coreName = c => c.replace('-', ' ');
let toolchain = '';  // picked at the top of the tree; it applies to every core
const picked = () => { const all = D.tree[0].choices.BQEK_TARGET_TOOLCHAIN; return all.includes(toolchain) ? toolchain : all[0]; };
const short = t => t.split('-')[0];
// The newest run of this core, benchmark and toolchain.
function nodeStatus(core, bench) {
  const has = (list, v) => String(list || '').split(', ').includes(v);
  const r = (D.runs || []).find(x => (x.state === 'running' || x.sort > (D.since || 0)) && has(x.core, core) && has(x.bench, bench) && has(x.toolchain, short(picked())));
  if (!r) return `<span class="sub">${STATUS.notrun}</span>`;
  const text = r.id === 'queued' ? '… Queued' : STATUS[r.state];
  return `<span class="tag ${r.state}">${text}</span> <span class="sub">${r.comment.startsWith('dry run') ? 'dry run, ' : ''}${when(r.sort)}</span> ${link(r.top, 'Jenkins')}`;
}
function treeView() {
  if (!D.tree?.length) return '<p class="sub">No presets to show. Press refresh on the live page.</p>';
  const pick = `<div class="side" role="group" aria-label="Toolchain">Toolchain ${D.tree[0].choices.BQEK_TARGET_TOOLCHAIN.map(t => `<button class="button${t === picked() ? ' on' : ''}" aria-pressed="${t === picked()}" data-toolchain="${esc(t)}">${esc(short(t))}</button>`).join('')}</div>`;
  return pick + D.tree.map(n => `<div class="tree"><span class="node root">${esc(coreName(n.core))}</span>${n.defaults.HWDB ? ` <span class="sub">(${esc(n.defaults.HWDB.split('/').pop())})</span>` : ''}
    <ul>${n.benchmarks.map(b => `<li><button class="node button" data-core="${esc(n.core)}" data-run="${esc(b)}">${esc(benchName(b))}</button> ${nodeStatus(n.core, b)}</li>`).join('')}</ul></div>`).join('');
}
function runForm(core, bench) {
  const n = D.tree.find(x => x.core === core), live = !$('#snapshot').value;
  // Each field starts at the preset's value; only what is changed is sent.
  const initial = {...n.defaults, BQEK_TARGET_TOOLCHAIN: picked(), DATASET: n.defaults.DATASET || '', COMMENT: ''};
  const value = k => String(initial[k] ?? '');
  const select = (k, label, options = ['true', 'false']) => `<label>${label}<select name="${k}">${options.map(o => `<option${o === value(k) ? ' selected' : ''}>${esc(o)}</option>`).join('')}</select></label>`;
  const text = (k, label) => `<label>${label}<input name="${k}" value="${esc(value(k))}" autocomplete="off"></label>`;
  const why = !live ? 'This is a snapshot: switch "Showing" to Current to run.' : D.static ? 'This published page is read only. Run from the local dashboard.'
    : !D.launch ? 'Launching is off: the dashboard was started without Jenkins.' : '';
  $('#run').innerHTML = `<form id="run-form" class="params"><h2>${esc(coreName(core))} / ${esc(benchName(bench))} / ${esc(short(picked()))}</h2>
    ${select('BQEK_TARGET_OPTION_PRESET', 'Option preset', n.choices.BQEK_TARGET_OPTION_PRESET)}
    ${text('BQEK_CUSTOM_TARGET_OPTION', 'Custom option')}${text('STRESS_TEST_PROFILE_ID', 'Profiles (all, or 1,4,9)')}
    ${bench.startsWith('spec') ? select('DATASET', 'Dataset', n.choices.DATASET) : ''}
    ${select('QEMU', 'sysqemu')}${n.platforms.includes('bigsky') ? select('BIGSKY', 'BigSky') : ''}${n.platforms.includes('fpga') ? select('FPGA', 'FPGA') + select('FPGA_PARALLEL_TESTS', 'FPGA tests in parallel') : ''}
    ${text('EXEC_TIMEOUT', 'Timeout (s)')}${text('BQEK_BRANCH', 'BQEK branch')}${text('BQEK_EXTRA_OPTION', 'Extra compiler options')}${text('HWDB', 'HWDB')}${text('COMMENT', 'Comment')}
    <p id="run-result" role="status">${why || (D.dry_run ? DRY_RUN : '')}</p>
    <div class="actions"><button class="button" id="confirm"${why ? ' disabled' : ''}>Confirm</button></div></form>`;
  // The comment describes the run and follows the platform fields, until it is typed over.
  const els = $('#run-form').elements;
  let typed = false;
  const describe = () => {
    if (typed) return;
    const on = [['QEMU', 'sysqemu'], ['FPGA', 'FPGA'], ['BIGSKY', 'BigSky']].filter(([k]) => els[k]?.value === 'true').map(([, name]) => name);
    els.COMMENT.value = `${coreName(core)} / ${benchName(bench)} / ${short(picked())}: ${on.join(' -> ') || 'build only'}`;
  };
  describe();
  $('#run-form').addEventListener('input', e => { if (e.target.name === 'COMMENT') typed = true; else describe(); });
  $('#run-form').addEventListener('submit', async e => {
    e.preventDefault();
    if (why) return;
    const form = new FormData(e.target), button = $('#confirm');
    const fields = Object.fromEntries([...form].filter(([k, v]) => v !== value(k)));
    if (picked() !== n.defaults.BQEK_TARGET_TOOLCHAIN) fields.BQEK_TARGET_TOOLCHAIN = picked();
    button.disabled = true;
    try {
      await post('api/launch', {preset: core, benchmarks: [bench], fields});
      if (e.target.isConnected) $('#run').close();  // not a menu opened meanwhile
      showQueue();
    } catch (err) {
      $('#run-result').textContent = `Not launched: ${err.message}`;
      button.disabled = false;
    }
  });
  $('#run').showModal();
}
function draw() {
  if (!D) return;
  const on = (id, v) => !$(id).value || $(id).value === v, tab = ['#failing', '#history', '#tree'].includes(location.hash) ? location.hash : '#overview';
  const list = tests.filter(t => on('#hw', t.hw) && (!benchmark || t.bench === benchmark));
  $('#pie').innerHTML = pie(count(list));
  $('#hardware').innerHTML = hardware();
  $('#bench').innerHTML = ['', ...D.benchmarks].map(b => `<button data-bench="${esc(b)}" class="${b === benchmark ? 'on' : ''}" aria-pressed="${b === benchmark}">${esc(b || 'All')}</button>`).join('');
  $('#clear').hidden = tab === '#tree' || !(benchmark || $('#hw').value || $('#status').value);
  $('#bench').hidden = $('#hw').hidden = $('#status').hidden = tab === '#tree';  // the tree is not filtered
  $('#failing-count').textContent = `(${list.filter(failing).length})`;
  $('#title').textContent = {'#failing': 'Not passing', '#history': 'History', '#tree': 'Tree', '#overview': 'Overview'}[tab];
  const live = !$('#snapshot').value;
  $('#save').hidden = !live || !!D.static;
  $('#launch-open').hidden = !(live && D.launch);
  $('#problems').textContent = live ? (D.problems || []).join(' · ') : '';
  document.querySelectorAll('nav a').forEach(a => a.classList.toggle('on', a.hash === tab));
  $('#view').innerHTML = tab === '#failing' ? failingTable(list.filter(t => on('#status', t.state))) : tab === '#history' ? runsTable() : tab === '#tree' ? treeView() : versions() + board(list);
}

['#hw', '#status'].forEach(id => $(id).addEventListener('change', draw));
$('#clear').addEventListener('click', () => { benchmark = $('#hw').value = $('#status').value = ''; draw(); });
window.addEventListener('hashchange', draw);
document.addEventListener('click', e => {
  const el = e.target.closest('a,[data-k],[data-status],[data-hw],[data-bench],[data-core],[data-toolchain]');
  if (e.target === $('#run')) {  // the menu itself or its backdrop
    const box = e.target.getBoundingClientRect();
    if (e.clientX < box.left || e.clientX > box.right || e.clientY < box.top || e.clientY > box.bottom) e.target.close();
  }
  if (!el && e.target === $('#details') && e.clientX < e.target.getBoundingClientRect().left) e.target.close();  // click beside the panel
  if (!el || el.matches('a')) return;
  const {k, status, hw, bench, core, run} = el.dataset;
  if (run) return runForm(core, run);
  if (el.dataset.toolchain) toolchain = el.dataset.toolchain;
  if (k) return details(k);
  const toggle = (id, v) => { $(id).value = $(id).value === v ? '' : v; };  // a second click clears it
  if (status) { toggle('#status', status); if (status === 'passed' || status === 'notrun') location.hash = 'overview'; }
  if (hw) toggle('#hw', hw);
  if (bench !== undefined) benchmark = bench;
  draw();
  if (bench !== undefined && $('.bar-top').getBoundingClientRect().top < 48) $('.bar-top').scrollIntoView();
});
const failed = e => { $('#pie').textContent = $('#hardware').textContent = ''; $('#view').innerHTML = `<b>Cannot load the data:</b> ${esc(e.message)}`; shown = ''; };
const show = force => load(force === true).then(changed => changed && draw()).catch(e => { $('#refresh').classList.remove('busy'); failed(e); });
async function refresh() {
  $('#refresh').classList.add('busy');
  // The local server can gather anew; a published copy can only be read again.
  if (current && !current.static) await post('api/sync', {}).catch(() => {});
  await show(true);
}
async function post(url, body) {
  const res = await fetch(url, {method: 'POST', headers: {'X-Flagbench': '1'}, body: JSON.stringify(body)});
  const out = await res.json();
  if (!res.ok) throw new Error(out.error);
  return out;
}
function launchForm() {
  const select = (name, label) => `<label>${label} <select name="${name}"><option value="">From the preset</option><option>true</option><option>false</option></select></label>`;
  const text = (name, label) => `<label>${label} <input name="${name}" autocomplete="off"></label>`;
  $('#details').innerHTML = `<form method="dialog"><h2>Launch a run</h2><button class="button">Close</button></form>
    <form id="launch" class="fields"><label>Core <select name="preset">${D.cores.map(c => `<option>${esc(c)}</option>`).join('')}</select></label>
    <fieldset><legend>Benchmarks (one run each)</legend>${D.benchmarks.map(b => `<label><input type="checkbox" name="bench" value="${esc(b)}"> ${esc(b)}</label>`).join('')}</fieldset>
    ${select('QEMU', 'sysqemu')}${select('FPGA', 'FPGA')}${select('BIGSKY', 'BigSky')}
    ${text('STRESS_TEST_PROFILE_ID', 'Profiles (all, or 1,4,9)')}${text('DATASET', 'Dataset')}${text('EXEC_TIMEOUT', 'Timeout (s)')}${text('COMMENT', 'Comment')}
    <button class="button">Launch</button><p id="launched" role="status">${D.dry_run ? DRY_RUN : ''}</p></form>`;
  $('#launch').addEventListener('submit', async e => {
    e.preventDefault();
    const form = new FormData(e.target), button = e.target.querySelector('.button'), fields = Object.fromEntries(form);
    delete fields.preset; delete fields.bench;
    button.disabled = true;
    try {
      const out = await post('api/launch', {preset: form.get('preset'), benchmarks: form.getAll('bench'), fields});
      $('#launched').textContent = `Added to the queue${D.dry_run ? ' as a dry run' : ''}: ${out.launched.join(', ')}`;
      showQueue();
    } catch (err) {
      $('#launched').textContent = `Not launched: ${err.message}`;
      button.disabled = false;
    }
  });
  $('#details').showModal();
}
// The run queue is shared by everyone, so ask the server for it often. A published copy has none.
let queued = [], queueShape = '';
async function showQueue() {
  if (!current || current.static) return;
  let items;
  try { items = await getJSON('api/queue'); } catch { return; }
  const started = queued.some(q => q.state !== 'failed' && !items.some(i => i.id === q.id));
  queued = items;
  $('#queue').hidden = false;
  const shape = JSON.stringify(items.map(i => [i.id, i.state]));
  if (shape !== queueShape) {  // rebuild only on a change, so a click on x is not lost
    queueShape = shape;
    $('#queue-list').innerHTML = items.map(i => `<li data-id="${i.id}"><span>${esc(i.title)}<small></small></span><button type="button" title="Cancel" aria-label="Cancel ${esc(i.title)}">✕</button></li>`).join('') || '<li class="sub">Empty</li>';
  }
  for (const i of items) $(`#queue-list [data-id="${i.id}"] small`).textContent = i.state === 'failed' ? `Not started: ${i.error}` : i.state === 'starting' || !i.wait ? 'Starting…' : `Starts in ${i.wait} s`;
  if (started) show(true);  // a run left the queue: fetch its status
}
$('#queue-list').addEventListener('click', async e => {
  const button = e.target.closest('button');
  if (!button) return;
  const id = button.parentElement.dataset.id;
  queued = queued.filter(q => q.id !== id);  // cancelled, not started
  await post('api/queue/cancel', {id}).catch(err => { $('#problems').textContent = err.message; });
  showQueue();
});
setInterval(() => { if (!document.hidden) showQueue(); }, 1000);
$('#snapshot').addEventListener('change', () => show());
$('#refresh').addEventListener('click', refresh);
$('#launch-open').addEventListener('click', launchForm);
$('#save').addEventListener('click', () => post('api/snapshot', {}).then(() => show(true)).catch(e => { $('#problems').textContent = e.message; }));
snapshots().catch(() => {}).then(() => show());
window.addEventListener('online', () => { fetched = 0; show(); });
document.addEventListener('visibilitychange', () => { if (!document.hidden) show(); });
setInterval(() => { if (!document.hidden && !$('#details').open) show(); }, 60000);  // fetches only when the data is old
let scrollEnd;
window.addEventListener('scroll', () => {
  document.documentElement.classList.add('scrolling');
  clearTimeout(scrollEnd);
  scrollEnd = setTimeout(() => document.documentElement.classList.remove('scrolling'), 800);
});
