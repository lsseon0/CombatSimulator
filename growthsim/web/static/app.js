// 성장·보상 밸런싱 작업대. 화면 표시와 입력 편집만 한다. 검증·실행·판정·지급표·장부는 모두 서버(Python 엔진) API.
'use strict';

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pct = (v, d = 1) => (v == null ? '-' : (v * 100).toFixed(d) + '%');
const pp = (v, d = 1) => (v == null ? '-' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(d)}%p`);
const num = (v, d = 1) => (v == null ? '-' : Number.isInteger(v) ? String(v) : Number(v).toFixed(d));
const clone = (o) => JSON.parse(JSON.stringify(o));
const app = () => $('#app');
const tw = (html) => `<div class="tw">${html}</div>`;           // 넓은 표만 안에서 가로 스크롤
const NA = '<span class="na" title="미도입 참조에는 이 항목이 없습니다">해당 없음</span>';

const MODE_LABEL = { fixed_activity: '같은 활동으로 비교', linked: '플레이어가 활동을 선택' };
const MODE_SUB = {
  fixed_activity: '고정 활동: 기준안의 활동 기록(콘텐츠·성공·시간)을 그대로 두고 후보의 비용·지급만 적용. 공급·비용만 바꾼 비교용',
  linked: '연결: 후보 규칙으로 해금·콘텐츠 선택·투자를 다시 실행(플레이어가 경로를 바꿀 수 있음). 콘텐츠·해금 변경의 기본 판정',
};
const STATUS_LABEL = { achieved: '달성', prereq_locked: '선행 미해금', material_short: '재료 부족', withheld: '투자 보류', stat_short: '목표 수치 부족', censored: '관측 중단', cycle_not_entered: '그 회차 미진입', entered_late: '기한 뒤 회차 진입' };
const VERDICT = { pass: ['통과', '✓'], fail: ['불통과', '✕'], hold: ['보류', '?'] };
const RUN_STATUS = { queued: '대기', running: '실행 중', done: '완료', failed: '실패', cancelled: '취소됨' };
const WHEN_LABEL = { success: '반복(성공마다)', first_success: '최초 성공', success_count_after: '조건부 1회', cycle_first_success: '회차마다 첫 성공' };
const METRIC_LABEL = {
  achievement_rate: '목표 달성률(전체 시작자)', achievement_rate_entrants: '목표 달성률(그 회차 진입자)',
  achievement_delta_vs_baseline: '달성률 변화(도입 기준안 대비)', achievement_delta_vs_reference: '달성률 변화(미도입 참조 대비)',
  time_share: '콘텐츠 시간 비중', top_time_share: '최다 콘텐츠 시간 비중', end_balance_p50: '기말 잔고 P50', end_balance_p90: '기말 잔고 P90',
  shortage_rate: '목표 기한 부족률', inflow_mean: '유입 평균', mismatch_slots: '불일치 슬롯(1인)', goal_gap_p50: '목표 간 간격 P50',
};
const PCT_METRICS = ['achievement_rate', 'achievement_rate_entrants', 'time_share', 'top_time_share', 'shortage_rate'];

// ---------- 공용 대화상자(지도·표·검토 화면이 같이 씀) ----------
function dlgOpen(html, bind, label = '대화상자') {
  const box = $('#entity');
  box.innerHTML = `<div class="dlg-in" role="dialog" aria-modal="true" aria-label="${esc(label)}">${html}</div>`;
  box.classList.add('on');
  const close = () => box.classList.remove('on');
  if (bind) bind(box, close);
  const first = box.querySelector('input,select,button'); if (first) first.focus();
  return close;
}
const KIND_TEXT = { currency: '공용 재화', material: '지역 재료', progress: '누적 기록' };
// 새 재화·재료: 분류(공용 재화 / 지역 재료 / 누적 기록)와 지역 재료의 산지를 받는다. 잘못된 값은 입력란 옆에 알린다.
function newCurrencyDialog(pack, onOk, preset = {}) {
  const regions = Object.entries(pack.regions || {});
  const classified = Object.values(pack.currencies || {}).some((c) => c && c.kind);
  dlgOpen(`<h3>새 재화·재료</h3><div class="small muted">재료는 산지 한 곳을 정해야 합니다. 누적 기록은 비용으로 쓸 수 없습니다.</div>
    <div class="formgrid">
      <label class="f">이름<input id="nc-name" type="text" value="${esc(preset.name || '')}" placeholder="예: 연마석"></label><div class="ferr" id="nc-name-err"></div>
      <label class="f">분류<select id="nc-kind">${Object.entries(KIND_TEXT).map(([k, l]) => `<option value="${k}" ${preset.kind === k ? 'selected' : ''}>${l}</option>`).join('')}</select></label><div class="ferr"></div>
      <label class="f">산지<select id="nc-origin"><option value="">(고르세요)</option>${regions.map(([r, d]) => `<option value="${esc(r)}" ${preset.origin === r ? 'selected' : ''}>${esc(d.name || r)}</option>`).join('')}</select></label><div class="ferr" id="nc-origin-err"></div>
      <label class="f">쓰는 곳 메모<input id="nc-role" type="text" value="${esc(preset.role || '')}" placeholder="예: 장비 연마"></label><div class="ferr"></div>
      <details><summary class="small">고급 · 내부 ID</summary><label class="f">ID(영문)<input id="nc-id" type="text" value="${esc(preset.id || '')}" placeholder="비우면 자동"></label><div class="ferr" id="nc-id-err"></div></details>
    </div>
    <div class="row"><button class="primary" id="nc-ok">만들기</button><button id="nc-cancel">취소</button></div>`, (box, close) => {
    const sync = () => { const m = $('#nc-kind').value === 'material'; $('#nc-origin').disabled = !m; if (!m) $('#nc-origin').value = ''; };
    $('#nc-kind').onchange = sync; sync();
    $('#nc-cancel').onclick = close;
    $('#nc-ok').onclick = () => {
      box.querySelectorAll('.ferr').forEach((e) => { e.textContent = ''; });
      const name = $('#nc-name').value.trim(), kind = $('#nc-kind').value, origin = $('#nc-origin').value;
      let id = $('#nc-id').value.trim();
      let bad = false;
      if (!name) { $('#nc-name-err').textContent = '이름을 적으세요'; bad = true; }
      if (kind === 'material' && !origin) { $('#nc-origin-err').textContent = '지역 재료는 산지가 필요합니다'; bad = true; }
      if (id && !/^[A-Za-z][A-Za-z0-9_]{0,39}$/.test(id)) { $('#nc-id-err').textContent = '영문으로 시작하는 영문·숫자·밑줄'; bad = true; }
      if (id && pack.currencies[id]) { $('#nc-id-err').textContent = '이미 있는 ID'; bad = true; }
      if (bad) return;
      if (!id) { let k = 1; while (pack.currencies[`cur_new_${k}`]) k++; id = `cur_new_${k}`; }
      const row = { name };
      if ($('#nc-role').value.trim()) row.role = $('#nc-role').value.trim();
      if (classified || kind !== 'currency') row.kind = kind;
      if (kind === 'material') row.origin = origin;
      if (kind === 'progress') row.spendable = false;
      close();
      onOk(id, row);
    };
  }, '새 재화·재료');
}

function toast(msg) {
  const t = $('#toast'); t.textContent = msg; t.classList.add('on');
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove('on'), 2800);
}

async function api(method, url, body) {
  const r = await fetch(url, { method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined });
  const ct = r.headers.get('Content-Type') || '';
  const data = ct.includes('json') ? await r.json() : await r.text();
  if (!r.ok) {
    let msg = (data && data.error) || r.statusText;
    // 화면(정적 파일)은 새 버전인데 서버가 업데이트 전 코드로 떠 있으면 새 API를 몰라 404가 난다
    if (r.status === 404 && msg === '없는 주소' && url.startsWith('/api/')) msg += ' — 서버가 업데이트 전 코드로 실행 중일 수 있습니다. 서버 창을 닫고 Start-CombatSimulator.cmd를 다시 실행하세요.';
    const e = new Error(msg); e.data = data; e.status = r.status; throw e;
  }
  return data;
}

async function downloadPost(url, body, filename) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok) { const d = await r.json().catch(() => ({})); throw new Error(d.error || r.statusText); }
  const blob = await r.blob();
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = filename;
  document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

function verdictBadge(v) {
  if (!v) return '<span class="badge v-none">판정 없음</span>';
  const [l, i] = VERDICT[v] || [v, ''];
  return `<span class="badge v-${v}" data-verdict="${v}">${i} ${l}</span>`;
}
const statusBadge = (s) => `<span class="badge s-${s}" data-status="${s}">${RUN_STATUS[s] || s}</span>`;
const purposeBadge = (p) => (p ? `<span class="badge p-${p.kind}" title="${esc(p.reasons.join(', '))}">${esc(p.label)}${p.reasons.length ? ' · ' + esc(p.reasons.join(', ')) : ''}</span>` : '');
const engineText = (c) => (c ? `엔진 ${esc(c.package_version || '?')} · 소스 ${esc((c.source_sha256 || '').slice(0, 10))} · 커밋 ${esc((c.commit || '').slice(0, 8) || '?')}${c.dirty ? ' (작업 트리 변경 있음)' : ''}` : '엔진 정보 없음');
const deadlineText = (dl, cycle) => (!dl ? '-' : dl.unit === 'play_minutes' ? `누적 ${dl.value}분까지` : dl.unit === 'cycle_minutes' ? `${cycle ?? '?'}회차 시작 후 ${dl.value}분까지` : `${dl.value}세션까지`);

// 탭 목록: 방향키로 이동·선택(role=tablist)
function tabsHtml(id, items, cur) {
  return `<div class="tabs" role="tablist" id="${id}">${items.map(([k, l]) => `<button role="tab" data-tab="${k}" aria-selected="${k === cur}" tabindex="${k === cur ? 0 : -1}" class="${k === cur ? 'on' : ''}">${l}</button>`).join('')}</div>`;
}
function bindTabs(id, onPick) {
  const bar = $(`#${id}`); if (!bar) return;
  const btns = $$('[role=tab]', bar);
  btns.forEach((b, i) => {
    b.onclick = () => onPick(b.dataset.tab);
    b.onkeydown = (e) => {
      const d = { ArrowRight: 1, ArrowLeft: -1, Home: -i, End: btns.length - 1 - i }[e.key];
      if (d == null) return;
      e.preventDefault(); const n = btns[(i + d + btns.length) % btns.length]; n.focus(); onPick(n.dataset.tab, true);
    };
  });
}
// 목록 행: 위·아래 방향키로 이동, Enter·Space로 선택
function bindRows(sel, onPick, root = document) {
  const rows = $$(sel, root);
  rows.forEach((tr, i) => {
    tr.tabIndex = 0;
    tr.onclick = () => onPick(tr);
    tr.onkeydown = (e) => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); const n = rows[i + (e.key === 'ArrowDown' ? 1 : -1)]; if (n) n.focus(); }
      else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onPick(tr); }
    };
  });
}

let STUDIES = null;
async function studies() { if (!STUDIES) STUDIES = await api('GET', '/api/studies'); return STUDIES; }
const studyPacks = {};
async function studyPack(sid) { if (!studyPacks[sid]) studyPacks[sid] = await api('GET', `/api/studies/${sid}`); return studyPacks[sid]; }

// ============================================================ 결과 비교
const R = { rid: null, doc: null, full: null, cohort: null, goal: null, view: 'both', sel: null, tab: 'verdict', cur: null, polCand: null, cyc: '1', ms: null, actor: null, cell: null, cellKey: null, sizes: {} };
const docCache = {}, fullCache = {};

async function loadFull(rid) {
  if (fullCache[rid]) return fullCache[rid];
  const t0 = performance.now();
  const r = await fetch(`/api/results/${rid}`);
  const txt = await r.text();
  R.sizes.full = { bytes: txt.length, ms: Math.round(performance.now() - t0) };
  fullCache[rid] = JSON.parse(txt);
  return fullCache[rid];
}
const FULL_TABS = ['milestones', 'cycles', 'actors', 'actions', 'horizontal'];

async function viewResults(rid) {
  const list = await api('GET', '/api/results');
  rid = rid || R.rid || (list.find((x) => x.id === 'example:campaign') ? 'example:campaign' : list[0].id);
  if (!docCache[rid]) {
    const t0 = performance.now();
    const r = await fetch(`/api/results/${rid}?part=summary`);
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
    const txt = await r.text();
    R.sizes.summary = { bytes: txt.length, ms: Math.round(performance.now() - t0) };
    docCache[rid] = JSON.parse(txt);
  }
  const doc = docCache[rid];
  if (R.rid !== rid) {
    Object.assign(R, { rid, doc, full: fullCache[rid] || null, cell: null, cellKey: null, sel: doc.keys.find((k) => k !== doc.baseline && k !== '@reference') || doc.baseline, polCand: null });
    R.cohort = doc.cohorts.includes(R.cohort) ? R.cohort : doc.cohorts[0];
    const ng = newGoals(doc);
    R.goal = doc.goals.includes(R.goal) ? R.goal : (ng[0] || doc.goals[doc.goals.length - 1]);
    R.cur = (doc.spec.focus_currencies || [])[0] || Object.keys(doc.currency_names)[0];
    if (ng.length) { const gd = doc.web.goal_defs[ng[0]]; const cs = Object.keys((doc.web.entities.currencies)).filter((c) => !(doc.web.entities.currencies[c].in || []).includes('@reference')); if (cs.length) R.cur = cs[0]; if (gd && gd.cycle) R.cyc = String(gd.cycle); }
    R.tab = doc.acceptance ? 'verdict' : 'rate';
    const c0 = campOf(doc);
    if (c0) {
      R.cyc = Object.keys(c0.cycles).includes(R.cyc) ? R.cyc : '1';
      R.ms = (doc.web.pack.milestones || []).some((m) => m.id === R.ms) ? R.ms : (doc.web.pack.milestones || [{}])[0].id;
      R.actor = (doc.web.pack.actors || {})[R.actor] ? R.actor : doc.web.goal_defs[R.goal]?.actor || (doc.web.pack.actors ? Object.keys(doc.web.pack.actors)[0] : null);
    } else if (FULL_TABS.includes(R.tab)) R.tab = 'rate';
  }
  R.doc = doc;
  const acc = doc.acceptance, w = doc.web;
  const opts = list.map((x) => `<option value="${esc(x.id)}" ${x.id === rid ? 'selected' : ''}>${esc(x.kind === 'example' ? x.title : `실행 ${x.id.slice(4)} · ${x.title} (${x.created})`)}</option>`).join('');
  const fixedUsed = acc && (acc.modes || []).includes('fixed_activity');
  app().innerHTML = `
    <div class="row"><h1>결과 비교·판정</h1>
      <label class="f grow">결과<select id="r-src">${opts}</select></label></div>
    <div class="card" id="r-meta">
      <div><b>${esc(doc.spec.label || doc.spec.id)}</b> ${purposeBadge(w.purpose)} <span class="tag">${w.source === 'example' ? '저장된 예시' : '웹 실행'}</span></div>
      <div class="small muted" data-k="meta">생성 ${esc(w.created || '-')} · 팩 ${esc(w.pack.id)} ${esc(w.pack.version)} (기준 해시 ${esc((doc.metadata.packs[doc.baseline] || {}).sha256?.slice(0, 10) || '-')}) · ${engineText(w.code || doc.metadata.code)}</div>
      <div class="small muted">후보·플레이어별 ${w.samples_per_cell.toLocaleString()}명(${doc.runs_per_seed}명 × 시드 ${doc.seeds.length}개: ${doc.seeds.join(', ')}) · 모드 ${doc.modes.map((m) => MODE_LABEL[m]).join(', ')} · 실험한 플레이어 ${doc.cohorts.map((c) => doc.cohort_labels[c]).join(', ')} · 실험 종류 ${doc.experiment_type === 'linked_unlock' ? '연결 실험(콘텐츠·해금 변경)' : '외생 공급(지급·비용만)'} · 관측 ${doc.horizon}분</div>
      ${w.purpose.kind === 'quick' ? '<div class="warn">빠른 기능 확인용 표본입니다. 채택 판단에는 대표 표본(1,000명 × 시드 3개, 모든 플레이어)을 쓰세요.</div>' : ''}
      ${doc.keys.includes('@reference') ? `<div class="small">참조 <b>${esc(doc.labels['@reference'])}</b>: 공통 목표 비교에만 씁니다. 참조에 없는 신규 목표·재화·콘텐츠 지표는 「해당 없음」입니다.</div>` : ''}
      <div class="small" data-k="verdict-mode">판정에 쓰는 모드: <b>${acc ? (acc.modes || []).map((m) => MODE_LABEL[m]).join(', ') : '-'}</b>${doc.modes.includes('fixed_activity') && !fixedUsed ? ' · 동일 활동 유지 결과는 불일치 확인용이며 판정에 쓰지 않습니다' : ''}</div>
      <div class="row small"><a href="/api/results/${esc(rid)}/compare.csv" download id="dl-compare">핵심 비교 수치 CSV</a><a href="/api/results/${esc(rid)}/bundle.json" download id="dl-bundle">재현 묶음(JSON)</a>${w.source === 'run' ? `<a href="#/review/targets" id="r-to-review" data-run="${esc(rid.slice(4))}">성장·재화 검토에서 보기</a>` : ''}${w.source === 'run' ? `<a href="/api/runs/${esc(rid.slice(4))}/report.txt" download>텍스트 보고서</a>` : ''}
        <span class="muted" id="r-sizes"></span></div>
    </div>
    ${packCard(w.pack)}
    <div class="row">
      <label class="f">결과를 볼 플레이어<select id="r-co">${doc.cohorts.map((c) => `<option value="${c}" ${c === R.cohort ? 'selected' : ''}>${esc(doc.cohort_labels[c])}</option>`).join('')}</select></label>
      <label class="f grow">성장 목표<select id="r-goal">${goalOptions(doc)}</select></label>
      <label class="f">활동 모드<select id="r-view">
        ${doc.modes.length > 1 ? `<option value="both" ${R.view === 'both' ? 'selected' : ''}>나란히</option>` : ''}
        ${doc.modes.map((m) => `<option value="${m}" ${R.view === m ? 'selected' : ''}>${MODE_LABEL[m]}</option>`).join('')}</select></label>
    </div>
    ${tabsHtml('r-tabs', resultTabs(doc), R.tab)}
    <div id="r-body"></div>`;
  $('#r-src').onchange = (e) => { location.hash = `#/results/${e.target.value}`; };
  $('#r-co').onchange = (e) => { R.cohort = e.target.value; renderResultBody(); };
  $('#r-goal').onchange = (e) => { R.goal = e.target.value; renderResultBody(); };
  $('#r-view').onchange = (e) => { R.view = e.target.value; renderResultBody(); };
  bindTabs('r-tabs', (t) => { R.tab = t; $$('#r-tabs [role=tab]').forEach((x) => { const on = x.dataset.tab === t; x.classList.toggle('on', on); x.setAttribute('aria-selected', on); x.tabIndex = on ? 0 : -1; }); renderResultBody(); });
  if (!doc.modes.includes(R.view) && R.view !== 'both') R.view = doc.modes.length > 1 ? 'both' : doc.modes[0];
  if (R.view === 'both' && doc.modes.length < 2) R.view = doc.modes[0];
  showSizes();
  renderResultBody();
  if (!R.full) loadFull(rid).then((f) => { if (R.rid === rid) { R.full = f; showSizes(); if (FULL_TABS.includes(R.tab) || R.tab === 'rate') renderResultBody(); } }).catch(() => {});
}
function showSizes() {
  const s = R.sizes, el = $('#r-sizes'); if (!el) return;
  const kb = (x) => (x ? `${(x.bytes / 1024).toFixed(0)}KB·${x.ms}ms` : '-');
  el.textContent = `요약 먼저 표시(요약 ${kb(s.summary)} → 전체 ${R.full ? kb(s.full) : '불러오는 중'})`;
}
function newGoals(doc) { const rg = doc.web.reference_goals; return rg ? doc.goals.filter((g) => !rg.includes(g)) : []; }
function goalOptions(doc) {
  const ng = newGoals(doc);
  return doc.goals.map((g) => `<option value="${g}" ${g === R.goal ? 'selected' : ''}>${g} ${esc(doc.goal_labels[g])}${ng.includes(g) ? ' [신규]' : ''}</option>`).join('');
}
function shownModes() { const d = R.doc; return R.view === 'both' ? ['fixed_activity', 'linked'].filter((m) => d.modes.includes(m)) : [R.view]; }
function candLabel(k) {
  const d = R.doc;
  return `${esc(k)} <span class="muted">${esc(d.labels[k])}</span>${k === d.baseline ? `<span class="tag">${newGoals(d).length ? '도입 기준안' : '기준안'}</span>` : ''}${k === '@reference' ? '<span class="tag">미도입 참조</span>' : ''}`;
}
function srcDoc() { return R.full || R.doc; }

function renderResultBody() {
  const el = $('#r-body');
  if (FULL_TABS.includes(R.tab) && !R.full) { el.innerHTML = '<div class="muted">상세 결과를 불러오는 중… (요약은 위에 먼저 표시)</div>'; return; }
  if (R.tab === 'verdict') el.innerHTML = verdictTab();
  else if (R.tab === 'rate') el.innerHTML = rateTab();
  else if (R.tab === 'ledger') { ledgerTab(el); return; }
  else if (CAMP_TABS[R.tab]) { const d0 = R.doc; R.doc = R.full; el.innerHTML = campFilters(CAMP_TABS[R.tab].filters) + CAMP_TABS[R.tab].render(); R.doc = d0; }
  else { policyTab(el); return; }
  bindResultBody(el);
}
function bindResultBody(el) {
  [['#r-cyc', 'cyc'], ['#r-ms', 'ms'], ['#r-actor', 'actor']].forEach(([id, k]) => { const x = $(id, el); if (x) x.onchange = (e) => { R[k] = e.target.value; renderResultBody(); }; });
  bindRows('tr[data-cand]', (tr) => { R.sel = tr.dataset.cand; if (tr.dataset.goto) R.tab = tr.dataset.goto; renderResultBody(); setTimeout(() => { const t = $(`#r-body tr[data-cand="${CSS.escape(R.sel)}"]`); if (t) t.focus(); const dd = $('#drill'); if (dd && tr.dataset.goto) dd.scrollIntoView({ block: 'start' }); }, 0); }, el);
  $$('[data-ent]', el).forEach((a) => (a.onclick = (e) => { e.preventDefault(); showEntity(a.dataset.cand || R.sel || R.doc.baseline, a.dataset.kind, a.dataset.ent); }));
  $$('[data-drill]', el).forEach((a) => (a.onclick = (e) => { e.preventDefault(); const [k, co, tab] = a.dataset.drill.split('|'); R.sel = k; R.cohort = co; $('#r-co').value = co; R.tab = tab || 'ledger'; viewResults(R.rid); }));
  const cs = $('#r-cur', el); if (cs) cs.onchange = (e) => { R.cur = e.target.value; renderResultBody(); };
}

// ---- 판정(허용 기준) ----
function ruleText(r, d) {
  const goals = r.goals ? r.goals.join('·') : r.goal;
  const thr = [r.min != null ? `≥ ${fmtMetric(r.metric, r.min)}` : '', r.max != null ? `≤ ${fmtMetric(r.metric, r.max)}` : ''].filter(Boolean).join(' · ');
  const gd = r.goal && d.web.goal_defs[r.goal];
  const dl = gd ? ` · 기한 ${deadlineText(gd.deadline, gd.cycle)}` : '';
  const co = r.cohorts === 'all' || !r.cohorts ? '모든 플레이어' : r.cohorts.map((c) => d.cohort_labels[c] || c).join(', ');
  return `${esc(r.label || METRIC_LABEL[r.metric] || r.metric)} <span class="muted small">(${esc(METRIC_LABEL[r.metric] || r.metric)}${goals ? ` · 목표 ${esc(goals)}` : ''}${r.currency ? ` · 재화 ${esc(r.currency)}` : ''}${r.content ? ` · 콘텐츠 ${esc(r.content)}` : ''} · ${esc(co)}${esc(dl)})</span> <b>${esc(thr)}</b>`;
}
function fmtMetric(m, v) {
  if (v == null) return '-';
  if (m.startsWith('achievement_delta')) return pp(v);
  return PCT_METRICS.includes(m) ? pct(v) : num(v, 2);
}
function gridAxes(d) {
  const ks = d.keys.filter((k) => /^c\d+_s\d+$/.test(k));
  if (ks.length < 2) return null;
  const cs = [...new Set(ks.map((k) => +k.match(/^c(\d+)/)[1]))].sort((a, b) => a - b);
  const gs = [...new Set(ks.map((k) => +k.match(/_s(\d+)$/)[1]))].sort((a, b) => a - b);
  return { cs, gs };
}
function verdictTab() {
  const d = R.doc, acc = d.acceptance;
  if (!acc) return '<div class="muted">이 결과에는 허용 기준이 없습니다. 「새 실험」에서 기준을 입력해 실행하세요.</div>';
  const cands = d.keys.filter((k) => k !== '@reference');
  const ax = gridAxes(d);
  const cellV = (k) => (acc.candidates[k] ? acc.candidates[k].verdict : null);
  const gridHtml = ax ? `<h3>격자 판정(실행한 칸만)</h3>${tw(`<table class="grid" id="verdict-grid"><thead><tr><th>비용 \\ 성공당 지급</th>${ax.gs.map((g) => `<th>${g}</th>`).join('')}</tr></thead><tbody>${ax.cs.map((c) => `<tr><th>${c}</th>${ax.gs.map((g) => { const k = `c${c}_s${g}`; const v = cellV(k); return v ? `<td class="gv v-${v}"><a href="#" data-drill="${k}|${R.cohort}|rate">${verdictBadge(v)}</a>${k === d.baseline ? '<div class="small muted">도입 기준안</div>' : ''}</td>` : '<td class="muted small">실행 안 함</td>'; }).join('')}</tr>`).join('')}</tbody></table>`)}` : '';
  const passed = acc.passed || [];
  const summary = passed.length
    ? `<div class="okbox" id="pass-list">통과 조합(실행한 ${cands.length}개 안에서만): ${passed.map((k) => `<b>${esc(k)}</b> ${esc(d.labels[k])}`).join(' · ')}</div>`
    : `<div class="errbox" id="no-pass"><b>실행한 ${cands.length}개 조합 중 통과 없음.</b> 아래 「놓친 기준과 차이」에서 기준별로 얼마나 모자랐는지 봅니다. 실행하지 않은 값은 추정하지 않습니다.</div>`;
  // 기준별 최선 후보와 차이
  const ruleRows = (acc.rules || []).map((r) => {
    const per = cands.map((k) => {
      const chks = acc.candidates[k].checks.filter((c) => c.rule === r.id);
      const worst = chks.reduce((w, c) => (gapOf(c, r) > gapOf(w, r) ? c : w), chks[0]);
      return { k, chks, worst, gap: worst ? gapOf(worst, r) : null, ok: chks.length && chks.every((c) => c.state === 'ok') };
    });
    const nOk = per.filter((p) => p.ok).length;
    const best = per.filter((p) => p.gap != null).sort((a, b) => a.gap - b.gap)[0];
    return `<tr><td>${esc(r.id)}</td><td>${ruleText(r, d)}${r.why ? `<div class="small muted">${esc(r.why)}</div>` : ''}</td><td class="num">${nOk}/${cands.length}</td>
      <td class="small">${best ? `${esc(best.k)}: 가장 낮은 플레이어 묶음 ${esc(d.cohort_labels[best.worst.cohort] || best.worst.cohort)} ${fmtRange(best.worst)}${best.gap > 0 ? ` <b class="bad">(${fmtGap(r, best.gap)} 부족)</b>` : ''}` : '-'}</td></tr>`;
  }).join('');
  const candRows = cands.map((k) => {
    const v = acc.candidates[k];
    const bad = v.checks.filter((c) => c.state !== 'ok');
    const why = bad.slice(0, 4).map((c) => { const r = (acc.rules || []).find((x) => x.id === c.rule) || {}; return `${esc(c.rule)}·${esc(d.cohort_labels[c.cohort] || c.cohort)} ${fmtRange(c)}${c.state === 'fail' ? ` (${fmtGap(r, gapOf(c, r))} 부족)` : c.state === 'straddle' ? ' (관측 중단 범위가 기준을 가로지름)' : c.state === 'mismatch' ? ` (${esc(c.why)})` : ' (측정 불가)'}`; }).join('<br>');
    return `<tr class="click ${k === R.sel ? 'sel' : ''}" data-cand="${esc(k)}" data-goto="rate"><td>${candLabel(k)}</td><td>${verdictBadge(v.verdict)}<div class="small muted">검사 ${v.evaluated}/${v.required}</div></td><td class="small">${why || (v.missing.length ? '못 한 검사: ' + [...new Set(v.missing.map((m) => m.why))].map(esc).join(', ') : '모든 기준 안')}${v.missing.length && why ? `<div class="small">못 한 검사 ${v.missing.length}건</div>` : ''}</td></tr>`;
  }).join('');
  return `<div class="card"><h3>허용 기준 ${esc(acc.id || '')} <span class="small muted">(기획자 입력. 판정 = 엔진 growth_compare.evaluate_acceptance)</span></h3>
      <div class="small muted">통과 = 요구한 모드×플레이어×기준을 모두 평가했고 값의 가능한 범위 전체가 기준 안. 불통과 = 범위 전체가 기준 밖인 검사가 하나라도 있음. 보류 = 관측 중단으로 범위가 기준을 가로지르거나 측정 불가·검사 누락. 관측 중단 범위는 신뢰구간이 아닙니다.</div>
      ${tw(`<table id="rule-table"><thead><tr><th>ID</th><th>기준(기한·임계값)</th><th class="num">기준 안 후보</th><th>가장 가까운 후보와 차이</th></tr></thead><tbody>${ruleRows}</tbody></table>`)}</div>
    ${summary}${gridHtml}
    <h3>후보별 판정과 이유</h3><div class="small muted">행을 누르거나 Enter: 그 후보의 달성률·원인 상세로 이동(후보·플레이어·회차 유지)</div>
    ${tw(`<table id="verdict-table"><thead><tr><th>후보</th><th>판정</th><th>이유(기준·플레이어·값)</th></tr></thead><tbody>${candRows}</tbody></table>`)}`;
}
function gapOf(c, r) {
  if (!c || !c.range) return Infinity;
  const [lo, hi] = c.range;
  let g = 0;
  if (r.min != null) g = Math.max(g, r.min - hi);
  if (r.max != null) g = Math.max(g, lo - r.max);
  return g;
}
const fmtGap = (r, g) => (r.metric && (r.metric.startsWith('achievement') || PCT_METRICS.includes(r.metric)) ? `${(g * 100).toFixed(1)}%p` : num(g, 2));
function fmtRange(c) {
  if (!c.range) return '측정 불가';
  const [lo, hi] = c.range;
  return Math.abs(hi - lo) < 1e-12 ? fmtMetric(c.metric, lo) : `${fmtMetric(c.metric, lo)}~${fmtMetric(c.metric, hi)}<span class="small muted">(관측 중단 범위)</span>`;
}

// ---- 성장 달성률 ----
function goalBox(g) {
  const d = R.doc, gd = d.web.goal_defs[g];
  if (!gd) return '';
  const isNew = newGoals(d).includes(g);
  return `<div class="card" id="goal-def"><b>목표 ${esc(g)} ${esc(gd.name)}</b> ${isNew ? '<span class="tag">신규(미도입 참조에는 없음)</span>' : ''}
    <div class="kv small"><div>평가 액터</div><div>${esc(gd.actor_name || gd.actor || '주 평가 액터')}${gd.scope === 'account' ? ' (계정 범위)' : ''}</div>
    <div>필수 투자</div><div>${gd.required_investments.length ? gd.required_investments.map((i, n) => `<a href="#" data-ent="${esc(i)}" data-kind="investment">${esc(i)}</a> ${esc(gd.required_names[n] || '')}`).join(' AND ') : '없음'}</div>
    <div>목표 조건</div><div>${gd.target_text ? gd.target_text.map(esc).join(' AND ') : esc(targetText(gd.target))}</div>
    <div>기한</div><div>${esc(deadlineText(gd.deadline, gd.cycle))}(경계 포함)</div>
    <div>분모</div><div>기본 = 배정된 전체 시작자. ${gd.cycle ? `${gd.cycle}회차 실제 진입자 기준 달성률을 함께 표시합니다.` : ''}</div>
    ${gd.purpose ? `<div>목적</div><div>${esc(gd.purpose)}</div>` : ''}</div></div>`;
}
function rateTab() {
  const d = R.doc, modes = shownModes(), co = R.cohort, g = R.goal;
  const acc = d.acceptance;
  const rows = d.keys.map((k) => {
    const cells = modes.map((m) => {
      const a = d.results[m][`${k}|${co}`];
      const ga = a && a.goals[g];
      if (!ga) return `<td class="barcell">${k === '@reference' ? NA : '<span class="muted small">이 후보에 없는 목표</span>'}</td>`;
      const lo = ga.achievement_rate, cz = ga.status.censored || 0, hi = lo + cz / ga.population;
      const dv = (d.deltas[`${m}|${k}|${co}`] || {})[g];
      const delta = dv && dv.vs_baseline != null && k !== d.baseline ? ` <span class="muted small">(기준 ${pp(dv.vs_baseline)})</span>` : '';
      const dref = d.keys.includes('@reference') && k !== '@reference' ? ` <span class="small">미도입 대비 ${dv && dv.vs_reference != null ? pp(dv.vs_reference) : NA}</span>` : '';
      const ent = ga.entrants != null ? `<div class="small" data-k="entrants">${ga.cycle}회차 진입자 기준 <b>${pct(ga.achievement_rate_entrants)}</b> <span class="muted">(${ga.achieved.toLocaleString()}/${ga.entrants.toLocaleString()}명)</span></div>` : '';
      return `<td class="barcell" data-mode="${m}" data-rate="${lo}"><div class="barlabel"><span><b>${pct(lo)}</b>${delta}${dref}</span><span class="muted small">${ga.achieved.toLocaleString()}/${ga.population.toLocaleString()}명(전체 시작)</span></div>
        <div class="bar" role="img" aria-label="${pct(lo)}"><div class="fill" style="width:${lo * 100}%"></div>${cz ? `<div class="range" style="left:${lo * 100}%;width:${(hi - lo) * 100}%"></div>` : ''}</div>${cz ? `<div class="small muted">관측 중단 ${cz}명(달성 여부 불명, 최대 ${pct(hi)})</div>` : ''}${ent}</td>`;
    }).join('');
    const v = acc && acc.candidates[k] ? acc.candidates[k] : null;
    return `<tr class="click ${k === R.sel ? 'sel' : ''}" data-cand="${esc(k)}"><td>${candLabel(k)}</td><td>${k === '@reference' ? '<span class="muted small">참조</span>' : verdictBadge(v && v.verdict)}</td>${cells}</tr>`;
  }).join('');
  return `${goalBox(g)}
    <div class="legend"><span><span class="sw" style="background:var(--bar)"></span>기한 내 달성률(달성 / 배정 전체)</span><span><span class="sw hatch"></span>관측 중단 범위(신뢰구간 아님)</span></div>
    ${tw(`<table id="rate-table"><thead><tr><th>후보</th><th>판정</th>${modes.map((m) => `<th title="${esc(MODE_SUB[m])}">${MODE_LABEL[m]}<div class="axis"><span>0%</span><span>50%</span><span>100%</span></div></th>`).join('')}</tr></thead><tbody>${rows}</tbody></table>`)}
    <div class="small muted">행을 누르거나 Enter: 아래에 원인 상세(해금 → 투자 가능 → 투자 → 달성, 미달 사유, 재화 부족). ${modes.map((m) => `${MODE_LABEL[m]} — ${MODE_SUB[m]}`).join(' / ')}</div>
    <div id="drill">${detailPanel()}</div>`;
}

function funnel(ga) {
  if (!ga.times) return '<div class="small muted">단계 시각은 상세 결과를 불러온 뒤 표시합니다.</div>';
  const n = ga.population;
  const st = ['unlock', 'investable', 'invested', 'achieved'];
  return `<div class="funnel" data-k="funnel">${st.map((k) => { const t = ga.times[k]; return `<div><div class="small muted">${STAGE_LABEL[k]}</div><b>${pct(t.rate)}</b><div class="small muted">${Math.round(t.rate * n).toLocaleString()}명 · P50 ${num(t.p50, 0)}분</div></div>`; }).join('<div class="arrow">→</div>')}</div>`;
}
function detailPanel() {
  const d = srcDoc(), k = R.sel, co = R.cohort, g = R.goal;
  if (!k) return '';
  const cards = shownModes().map((m) => {
    const a = d.results[m][`${k}|${co}`];
    const ga = a && a.goals[g];
    if (!ga) return `<div class="card"><h3>${MODE_LABEL[m]}</h3>${k === '@reference' ? NA : '<div class="muted">이 후보에 없는 목표</div>'}</div>`;
    const st = ga.status;
    const fails = Object.entries(st).filter(([s, n]) => n && s !== 'achieved' && s !== 'censored');
    const boss = Object.values(a.auxiliary_first_clear || {}).filter((x) => x.kind === 'boss');
    const short = Object.entries(a.currency_stats).filter(([, cs]) => cs.short_by_goal[g] && cs.short_by_goal[g].count).map(([c, cs]) => `${esc(d.currency_names[c] || c)} ${pct(cs.short_by_goal[g].rate)}`);
    return `<div class="card" data-detail-mode="${m}"><h3>${MODE_LABEL[m]} <span class="small muted">${esc(d.cohort_labels[co])} · ${g} ${esc(ga.name)}</span></h3>
      ${funnel(ga)}
      <div class="kv">
        <div>달성률(전체 시작자)</div><div><b>${pct(ga.achievement_rate)}</b> (달성 <b data-k="achieved">${ga.achieved.toLocaleString()}</b> / 배정 <b data-k="population">${ga.population.toLocaleString()}</b>)</div>
        ${ga.entrants != null ? `<div>달성률(${ga.cycle}회차 진입자)</div><div data-k="entrants-detail"><b>${pct(ga.achievement_rate_entrants)}</b> (${ga.achieved.toLocaleString()} / 진입 ${ga.entrants.toLocaleString()}명 · 진입률 ${pct(ga.entrant_rate)})</div>` : ''}
        ${ga.build_ready != null ? buildRows(ga) : ''}
        ${mismatchRows(a, m)}
        <div>투자 가능률</div><div data-k="investable_rate">${pct(ga.investable_rate)} (${ga.investable.toLocaleString()}명)</div>
        <div>미달 사유</div><div>${fails.length ? fails.map(([s, n]) => `${STATUS_LABEL[s] || esc(s)} ${n.toLocaleString()}명`).join(' · ') : '없음'}
          ${Object.keys(ga.first_incomplete || {}).length ? `<div class="small muted">첫 미완료 투자: ${Object.entries(ga.first_incomplete).map(([i, n]) => `${esc(i)} ${n}명`).join(', ')}</div>` : ''}
          ${Object.keys(ga.prereq_blocked_by || {}).length ? `<div class="small" data-k="blocked">해금을 막은 조건: ${Object.entries(ga.prereq_blocked_by).map(([i, n]) => `<b>${esc(i)}</b> ${n}명`).join(', ')}</div>` : ''}</div>
        <div>기한 시점 재료 부족</div><div class="small" data-k="short">${short.join(' · ') || '없음'} ${short.length ? `<a href="#" data-drill="${esc(k)}|${co}|ledger">재화 장부로 →</a>` : ''}</div>
        <div>관측 중단</div><div>${(st.censored || 0).toLocaleString()}명${Object.keys(ga.censored_by_reason || {}).length ? ' (' + Object.entries(ga.censored_by_reason).map(([r, n]) => `${STATUS_LABEL[r] || esc(r)} ${n}`).join(', ') + ')' : ''} <span class="small muted">미달과 따로 셉니다</span></div>
        <div class="small">보조 지표</div><div class="small muted">보스 첫 성공(판정에 쓰지 않음): ${boss.map((b) => `${esc(b.name)} ${pct(b['by_' + g])}`).join(' · ') || '-'}${ga.used_rate != null ? ` · 필수 액션 실제 사용 ${pct(ga.used_rate)}` : ''}</div>
        ${a.records ? recordsRows(a.records) : ''}
      </div></div>`;
  }).join('');
  return `<h2>원인 상세: ${candLabel(k)}</h2><div class="grid2">${cards}</div>`;
}

// ---- 재화 장부 ----
async function ledgerTab(el) {
  const d = R.doc, co = R.cohort, k = R.sel || d.baseline, m = shownModes().includes('linked') ? 'linked' : shownModes()[0];
  const ents = d.web.entities.currencies;
  const curOptsR = Object.entries(d.currency_names).concat(Object.entries(ents).filter(([c]) => !d.currency_names[c]).map(([c, x]) => [c, x.name]))
    .map(([c, n]) => `<option value="${c}" ${c === R.cur ? 'selected' : ''}>${esc(c)} ${esc(n)}${ents[c] && !ents[c].in.includes('@reference') && d.keys.includes('@reference') ? ' [신규]' : ''}</option>`).join('');
  const q = (x) => (x ? `${num(x.p10, 0)} / ${num(x.p50, 0)} / ${num(x.p90, 0)}` : '-');
  const cmp = tw(`<table class="ledger" id="ledger-cmp"><thead><tr><th>후보</th><th class="num">유입 평균</th><th class="num">지출 평균</th><th class="num">기말 P10/P50/P90</th><th class="num">${esc(R.goal)} 기한 부족률</th><th class="num">최다 시간 콘텐츠</th><th>판정</th></tr></thead><tbody>${d.keys.map((kk) => {
    const a = d.results[m][`${kk}|${co}`]; const cs = a && a.currency_stats[R.cur];
    if (!cs) return `<tr data-cand="${esc(kk)}" class="click"><td>${candLabel(kk)}</td><td colspan="6">${kk === '@reference' ? NA : '<span class="muted">이 후보에 없는 재화</span>'}</td></tr>`;
    const sg = cs.short_by_goal[R.goal];
    const v = d.acceptance && d.acceptance.candidates[kk];
    return `<tr data-cand="${esc(kk)}" class="click ${kk === k ? 'sel' : ''}"><td>${candLabel(kk)}</td><td class="num">${num(cs.inflow.mean, 2)}</td><td class="num">${num(cs.spend.mean, 2)}</td><td class="num">${q(cs.end)}</td><td class="num">${a.goals[R.goal] ? pct(sg ? sg.rate : 0) : NA}</td><td class="num">${esc(d.content_names[a.concentration.top] || a.concentration.top)} ${pct(a.concentration.top_share)}</td><td>${kk === '@reference' ? '' : verdictBadge(v && v.verdict)}</td></tr>`;
  }).join('')}</tbody></table>`);
  el.innerHTML = `<div class="row"><label class="f">재화<select id="r-cur">${curOptsR}</select></label><span class="small muted">${esc(d.cohort_labels[co])} · ${MODE_LABEL[m]} · 1인 평균. 서로 다른 재화·기한은 합산하지 않습니다. 행을 누르면 그 후보의 장부 상세.</span></div>
    <h2>후보 비교: ${esc(R.cur)} ${esc((ents[R.cur] || {}).name || '')}</h2>${cmp}<div id="ledger-cell" class="muted">장부 상세 불러오는 중…</div>`;
  bindResultBody(el);
  // 늦게 도착한 이전 요청의 응답이 새로 그린 화면(다른 실행·후보·재화)을 덮지 않도록 그리기 세대를 확인한다
  const gen = R.ledgerGen = (R.ledgerGen || 0) + 1, rid = R.rid;
  const key = `${rid}|${m}|${k}|${co}`;
  let cell = R.cellKey === key ? R.cell : null;
  try {
    if (!cell) cell = await api('GET', `/api/results/${rid}/cell?mode=${m}&key=${encodeURIComponent(`${k}|${co}`)}`);
  } catch (e) { if (gen === R.ledgerGen && $('#ledger-cell')) $('#ledger-cell').innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
  if (gen !== R.ledgerGen || R.rid !== rid || !$('#ledger-cell')) return;
  R.cell = cell; R.cellKey = key;
  $('#ledger-cell').classList.remove('muted');
  $('#ledger-cell').innerHTML = ledgerCell(R.cell, k);
  bindResultBody($('#ledger-cell'));
}
function ledgerCell(c, k) {
  const d = R.doc, L = c.ledger, x = L.currencies[R.cur];
  if (!x) return `<div class="card">${k === '@reference' ? NA : '이 후보에 없는 재화'}</div>`;
  const q = (v) => `${num(v.mean, 2)} <span class="small muted">(${num(v.p10, 0)}/${num(v.p50, 0)}/${num(v.p90, 0)})</span>`;
  const rec = Math.abs(x.reconcile_mean) < 1e-6;
  const goalsShort = Object.entries(x.short_by_goal).filter(([, s]) => s.count || s.censored_unconfirmed);
  const ov = Object.entries(L.overflow || {}).filter(([kk]) => kk.endsWith('|' + R.cur));
  const ex = Object.entries(L.exchanged || {}).filter(([kk]) => kk.split('|').slice(1).includes(R.cur));
  const cyc = L.by_cycle || {};
  const share = L.concentration;
  return `<h2>장부 상세: ${candLabel(k)} · ${esc(d.cohort_labels[c.cohort])}</h2>
   <div class="grid2"><div class="card"><h3>잔고 정합</h3><div class="kv small">
      <div>기초</div><div>${q(x.opening)}</div><div>+ 유입</div><div>${q(x.inflow)}</div><div>− 지출</div><div>${q(x.spend)}</div><div>= 기말</div><div>${q(x.end)}</div>
      <div>정합(평균)</div><div data-k="reconcile" class="${rec ? '' : 'bad'}">${rec ? '기초 + 유입 − 지출 = 기말 (차이 0)' : `차이 ${num(x.reconcile_mean, 3)}`}</div></div></div>
    <div class="card"><h3>목표 기한 시점 부족</h3>${goalsShort.length ? `<div class="kv small">${goalsShort.map(([g, s]) => `<div>${esc(g)} <span class="muted">${esc(deadlineText(s.deadline, (d.web.goal_defs[g] || {}).cycle))}</span></div><div>${pct(s.rate)} (${s.count}${s.population != null ? '/' + s.population : ''}명${s.population != null ? ' · 대상 기준' : ''}, 부족량 P50 ${num(s.amount.p50, 0)})${s.censored_unconfirmed ? ` · 미확정 ${s.censored_unconfirmed}` : ''}</div>`).join('')}</div>` : '<div class="small muted">부족 없음</div>'}</div></div>
   <h3>지급처별 유입: 성공당 지급 · 분당 기대 유입 · 실제 실행 유입</h3>
   ${tw(`<table id="ledger-src"><thead><tr><th>지급 규칙</th><th>콘텐츠</th><th class="num">성공당 지급</th><th class="num">성공률(플레이어)</th><th class="num">성공/실패 시간(분)</th><th class="num">분당 기대 유입</th><th class="num">실제 시도/성공(1인)</th><th class="num">실제 유입(1인)</th><th class="num">실제 분당 유입</th></tr></thead><tbody>${x.sources.map((s) => `<tr><td class="small">${esc(s.id)}<div class="muted">${esc(WHEN_LABEL[s.when] || s.when)}</div></td><td><a href="#" data-ent="${esc(s.content)}" data-kind="content" data-cand="${esc(k)}">${esc(s.content_name)}</a></td><td class="num">${s.per_success}</td><td class="num">${pct(s.p_success)}</td><td class="num">${s.minutes.success}/${s.minutes.fail}</td><td class="num">${s.expected_per_minute == null ? '-' : num(s.expected_per_minute, 3)}</td><td class="num">${num(s.attempts_mean, 1)}/${num(s.success_mean, 1)}</td><td class="num"><b>${num(s.actual_mean, 2)}</b></td><td class="num">${s.actual_per_minute == null ? '-' : num(s.actual_per_minute, 3)}</td></tr>`).join('') || '<tr><td colspan="9" class="muted">지급 규칙 없음</td></tr>'}
   ${Object.entries(x.other_sources).map(([s, v]) => `<tr><td class="small">${esc(s)}</td><td colspan="6" class="small muted">${s === '@exchange' ? '환전 유입(신규 생산 아님)' : '수령·이월 등'}</td><td class="num">${num(v, 2)}</td><td></td></tr>`).join('')}</tbody></table>`)}
   <div class="small muted">분당 기대 유입 = 성공률 × 성공당 지급 ÷ (성공률 × 성공 시간 + (1−성공률) × 실패 시간). 실제 분당 유입 = 실제 유입 ÷ 그 콘텐츠에 쓴 시간. 기대는 팩 정의, 실제는 엔진 실행 결과.</div>
   <h3>투자별 지출</h3>${tw(`<table id="ledger-sink"><thead><tr><th>사용처</th><th class="num">비용</th><th class="num">지출(1인 평균)</th></tr></thead><tbody>${x.sinks.map((s) => `<tr><td>${s.id === '@exchange' ? '환전 유출' : `<a href="#" data-ent="${esc(s.id)}" data-kind="investment" data-cand="${esc(k)}">${esc(s.id)}</a> ${esc(s.name)}`}</td><td class="num">${s.cost ?? '-'}</td><td class="num">${num(s.spend_mean, 2)}</td></tr>`).join('') || '<tr><td colspan="3" class="muted">지출 없음</td></tr>'}</tbody></table>`)}
   <div class="grid2"><div class="card"><h3>환전·상한 초과</h3><div class="small">${ex.map(([kk, v]) => { const [cy, fr, to] = kk.split('|'); return `<div>${esc(cy)}회차 전환 ${esc(fr)}→${esc(to)} ${num(v, 2)}</div>`; }).join('') || '환전 없음'}${ov.map(([kk, v]) => `<div class="bad">${esc(kk.split('|')[0])}회차 상한 초과(버림) ${num(v, 2)}</div>`).join('') || '<div class="muted">상한 초과 없음</div>'}</div></div>
   <div class="card"><h3>시간 집중</h3><div class="small">최다 ${esc(d.content_names[share.top] || share.top)} <b>${pct(share.top_share)}</b>${Object.keys(share.focus || {}).length ? ' · ' + Object.entries(share.focus).map(([cc, v]) => `${esc(d.content_names[cc] || cc)} ${pct(v)}`).join(' · ') : ''}</div></div></div>
   ${Object.keys(cyc).length ? `<h3>회차별 장부(${R.cyc}회차 강조): 기초 + 유입 − 지출 ± 환전 = 회차 말 (이월)</h3>${tw(`<table id="ledger-cyc"><thead><tr><th>회차</th><th class="num">진입</th><th class="num">기초(이월)</th><th class="num">유입</th><th class="num">지출</th><th class="num">환전 +/−</th><th class="num">회차 말</th><th class="num">정합</th></tr></thead><tbody>${Object.entries(cyc).map(([cy, r]) => { const v = r.entrants ? r.currencies[R.cur] : null; return `<tr class="${cy === R.cyc ? 'sel' : ''}"><td>${cy}</td><td class="num">${r.entrants}</td>${v ? `<td class="num">${num(v.opening, 2)}</td><td class="num">${num(v.inflow, 2)}</td><td class="num">${num(v.spend, 2)}</td><td class="num">${num(v.exchange_in, 2)}/${num(v.exchange_out, 2)}</td><td class="num">${num(v.end, 2)}</td><td class="num">${r.balanced_rate == null ? '-' : r.balanced_rate === 1 ? '일치' : `<span class="bad">불일치 ${pct(1 - r.balanced_rate)}</span>`}</td>` : '<td colspan="6" class="muted">진입자 없음</td>'}</tr>`; }).join('')}</tbody></table>`)}` : ''}`;
}

async function policyTab(el) {
  const d = R.doc;
  const cand = R.polCand || R.sel && R.sel !== '@reference' && R.sel || d.baseline;
  R.polCand = cand;
  el.innerHTML = `<div class="row"><label class="f">후보<select id="pol-cand">${d.keys.filter((k) => k !== '@reference').map((k) => `<option value="${esc(k)}" ${k === cand ? 'selected' : ''}>${esc(k)} ${esc(d.labels[k])}</option>`).join('')}</select></label>
    <a id="pol-dl" class="small" href="/api/results/${R.rid}/policy?cand=${encodeURIComponent(cand)}&format=csv" download>지급 내역 CSV</a>
    <label class="small"><input type="checkbox" id="pol-only"> 변경된 행만</label><input type="search" id="pol-q" placeholder="재화·지급처 검색">
    <span class="small muted">기준(${esc(d.baseline)}) 대비. 귀속·리셋·상한은 팩 정의(캠페인 재고 상한은 비교 옵션)에서 읽습니다.</span></div><div id="pol-body" class="muted">불러오는 중…</div>`;
  $('#pol-cand').onchange = (e) => { R.polCand = e.target.value; policyTab(el); };
  const res = await api('GET', `/api/results/${R.rid}/policy?cand=${encodeURIComponent(cand)}`);
  const draw = () => { $('#pol-body').innerHTML = policyTable(res.columns, res.rows, $('#pol-only').checked, $('#pol-q').value); };
  $('#pol-only').onchange = draw; $('#pol-q').oninput = draw; draw();
}

function policyTable(columns, rows, onlyChanged, q) {
  let rs = onlyChanged ? rows.filter((r) => r.change) : rows;
  if (q) { const ql = q.toLowerCase(); rs = rs.filter((r) => columns.some(([k]) => String(r[k] ?? '').toLowerCase().includes(ql))); }
  return tw(`<table class="policy" id="policy-table"><thead><tr>${columns.map(([, l]) => `<th>${esc(l)}</th>`).join('')}</tr></thead><tbody>${rs.map((r) => `<tr>${columns.map(([k]) => `<td class="${k === 'change' && r.change ? 'chg' : ''}">${esc(r[k])}</td>`).join('')}</tr>`).join('')}</tbody></table>`) + (rs.length ? '' : '<div class="muted">해당하는 행이 없습니다</div>');
}

async function showEntity(cand, kind, id) {
  let e;
  try { e = await api('GET', `/api/results/${R.rid}/entity?cand=${encodeURIComponent(cand)}&kind=${kind}&id=${encodeURIComponent(id)}`); }
  catch (err) { toast(err.message); return; }
  const dlg = $('#entity');
  dlg.innerHTML = `<div class="dlg-in" role="dialog" aria-modal="true" aria-label="정의"><div class="row"><h2>${esc(kind)} ${esc(id)}</h2><button id="ent-close">닫기</button></div>
    <div class="small muted">후보 ${esc(cand)}의 실행 스냅숏 정의. 있는 후보: ${e.present_in.map(esc).join(', ')}${R.doc.keys.includes('@reference') && !e.present_in.includes('@reference') ? ' · 미도입 참조에는 없음' : ''}</div>
    ${e.conditions && e.conditions.length ? `<div class="small"><b>조건</b>: ${e.conditions.map(esc).join(' AND ')}</div>` : ''}
    ${e.links ? `<details open><summary>연결</summary><pre>${esc(JSON.stringify(e.links, null, 1))}</pre></details>` : ''}
    <details open><summary>정의</summary><pre>${esc(JSON.stringify(e.definition, null, 1))}</pre></details></div>`;
  dlg.classList.add('on');
  const close = () => { dlg.classList.remove('on'); dlg.innerHTML = ''; };
  $('#ent-close').onclick = close; $('#ent-close').focus();
  dlg.onclick = (ev) => { if (ev.target === dlg) close(); };
  dlg.onkeydown = (ev) => { if (ev.key === 'Escape') close(); };
}

// ============================================================ 게임 데이터 표(프로젝트)
// 경로는 배열(["investments","guard_sword.drill.learn","cost","train_seal"])로 다룬다. ID에 점이 있어도 안전하다.
// 서버 검증 오류 경로(점·[n] 표기)와 맞출 때만 점으로 이은 문자열(data-path)을 쓴다.
const D = { sid: null, draftId: null, base: null, cand: null, saved: null, name: '', project: '', baseRev: null, baseChanged: false, val: null, timer: null, tab: 'flow', q: '', filter: 'all', recovered: null, saving: false };
const DTABS = [['flow', '연결 흐름'], ['contents', '콘텐츠'], ['milestones', '이정표'], ['currencies', '재화'], ['rules', '지급 규칙'], ['investments', '투자'], ['actions', '액션·빌드'], ['goals', '목표'], ['changes', '변경 목록'], ['issues', '검증·연결'], ['policy', '지급 내역']];
const TAB_OF = { contents: 'contents', profiles: 'contents', milestones: 'milestones', currencies: 'currencies', reward_rules: 'rules', claims: 'rules', investments: 'investments', policies: 'investments', actions: 'actions', builds: 'actions', goals: 'goals' };

const getP = (o, p) => p.reduce((x, k) => (x == null ? undefined : x[k]), o);
function setP(o, p, v) {
  let x = o;
  for (let i = 0; i < p.length - 1; i++) { if (x[p[i]] == null) x[p[i]] = typeof p[i + 1] === 'number' ? [] : {}; x = x[p[i]]; }
  const last = p[p.length - 1];
  if (v === undefined) { if (Array.isArray(x)) x.splice(last, 1); else delete x[last]; } else x[last] = v;
}
const dotted = (p) => p.join('.');
const normPath = (s) => s.replace(/\[(\d+)\]/g, '.$1');
const lsKey = () => `growthsim.unsaved.${D.sid}.${D.draftId || 'new'}`;
const isDirty = () => D.saved !== JSON.stringify(D.cand);

function markDirty() {
  try { localStorage.setItem(lsKey(), JSON.stringify({ cand: D.cand, name: D.name, at: new Date().toISOString() })); } catch (e) { /* 저장 공간 부족: 표시만 */ }
  statusBar(); validateSoon();
}
window.addEventListener('beforeunload', (e) => { if (location.hash.startsWith('#/design') && D.cand && isDirty()) { e.preventDefault(); e.returnValue = ''; } });

async function viewDesign(sid, draftId) {
  const ss = await studies();
  sid = sid || D.sid || ss[0].id;
  const sp = await studyPack(sid);
  if (D.sid !== sid || D.draftId !== (draftId || null) || !D.cand) {
    Object.assign(D, { sid, draftId: draftId || null, base: sp.pack, val: null, recovered: null, baseRev: null, baseChanged: false });
    if (draftId) {
      const dr = await api('GET', `/api/drafts/${draftId}`);
      Object.assign(D, { cand: dr.pack, saved: JSON.stringify(dr.pack), name: dr.name, project: dr.project || dr.name, baseRev: dr.base, baseChanged: dr.base_changed, base: dr.base_pack });
    } else Object.assign(D, { cand: clone(sp.pack), saved: JSON.stringify(sp.pack), name: '', project: '' });
    const loc = localStorage.getItem(lsKey());
    if (loc) {
      try { const l = JSON.parse(loc); if (JSON.stringify(l.cand) !== D.saved) { D.cand = l.cand; D.name = l.name || D.name; D.recovered = l.at; } else localStorage.removeItem(lsKey()); } catch (e) { localStorage.removeItem(lsKey()); }
    }
  }
  const drafts = await api('GET', `/api/drafts?study=${sid}`);
  const st = ss.find((s) => s.id === sid);
  app().innerHTML = `
    <div class="row"><h1>게임 데이터 표</h1>
      <label class="f">비교 기준(기준 팩)<select id="d-study">${ss.map((s) => `<option value="${s.id}" ${s.id === sid ? 'selected' : ''}>${esc(s.label)}</option>`).join('')}</select></label>
      <label class="f grow">프로젝트<select id="d-draft"><option value="">— 프로젝트 선택 또는 새로 만들기 —</option>${drafts.map((x) => `<option value="${x.id}" ${x.id === D.draftId ? 'selected' : ''}>${esc(x.project)} · 변경 ${x.changes} · ${esc(x.updated)}${x.base ? ` · 기준 ${esc(x.base.pack_id)} ${esc(x.base.version)}` : ' · (기준 리비전 기록 없음)'}</option>`).join('')}</select></label>
      <button id="d-newproj">새 프로젝트(기준 팩 복제)</button></div>
    <div class="card" id="d-head">
      ${D.draftId ? `<div class="row"><label class="f grow">프로젝트 이름<input type="text" id="d-name" value="${esc(D.name)}" maxlength="60"></label>
        <button class="primary" id="d-save">저장</button><button id="d-discard" ${isDirty() ? '' : 'disabled'}>저장본으로 되돌리기</button><button id="d-del">삭제</button>
        <a href="#/new/${sid}/${D.draftId}" id="d-to-exp">이 프로젝트로 실험 →</a></div>
        <div class="small muted" data-k="base-rev">기준 리비전: ${D.baseRev ? `${esc(D.baseRev.pack_id)} ${esc(D.baseRev.version)} · 해시 ${esc(D.baseRev.sha256.slice(0, 12))} · 복제 ${esc(D.baseRev.cloned)}` : '기록 없음(이전 초안: 현재 기준 팩 위에서 엽니다)'}${D.baseChanged ? ' <b class="bad">· 복제 뒤 기준 팩이 바뀌었습니다(변경분은 현재 기준 팩 위에 다시 적용됨)</b>' : ''}</div>`
      : `<div class="muted">프로젝트를 고르거나 「새 프로젝트」로 기준 팩(${esc(st.label)})을 복제하세요. 기준 팩 파일은 바뀌지 않고 변경분만 프로젝트에 저장됩니다.</div>`}
      <div id="d-status" class="status" aria-live="polite"></div>
      ${D.recovered ? `<div class="warn" id="d-recovered">저장하지 않은 변경을 복구했습니다(${esc(D.recovered)} 브라우저 임시 저장). 저장하거나 「저장본으로 되돌리기」를 누르세요.</div>` : ''}
    </div>
    ${D.draftId ? `${tabsHtml('d-tabs', DTABS, D.tab)}
    <div class="row filters"><input type="search" id="d-q" placeholder="ID·이름 검색" value="${esc(D.q)}" aria-label="검색">
      <label class="f">보기<select id="d-filter"><option value="all" ${D.filter === 'all' ? 'selected' : ''}>전체</option><option value="changed" ${D.filter === 'changed' ? 'selected' : ''}>바뀐 것만</option><option value="new" ${D.filter === 'new' ? 'selected' : ''}>신규만</option><option value="issues" ${D.filter === 'issues' ? 'selected' : ''}>문제 있는 것만</option></select></label></div>
    <div id="d-body"></div>` : ''}`;
  $('#d-study').onchange = (e) => { D.cand = null; location.hash = `#/design/${e.target.value}`; };
  $('#d-draft').onchange = (e) => { if (D.cand && isDirty() && D.draftId) toast('이전 프로젝트의 저장하지 않은 변경은 브라우저에 남겨 두었습니다'); D.cand = null; location.hash = `#/design/${sid}${e.target.value ? '/' + e.target.value : ''}`; };
  $('#d-newproj').onclick = newProject;
  if (!D.draftId) return;
  $('#d-name').oninput = (e) => { D.name = e.target.value; markDirty(); };
  $('#d-save').onclick = saveDraft;
  $('#d-discard').onclick = () => { D.cand = JSON.parse(D.saved); localStorage.removeItem(lsKey()); D.recovered = null; viewDesign(D.sid, D.draftId); validateNow(); };
  $('#d-del').onclick = async () => { if (!confirm('프로젝트를 삭제할까요? 이미 제출한 실행에는 영향이 없습니다.')) return; await api('DELETE', `/api/drafts/${D.draftId}`); localStorage.removeItem(lsKey()); D.cand = null; toast('프로젝트를 삭제했습니다'); location.hash = `#/design/${sid}`; };
  bindTabs('d-tabs', (t) => { D.tab = t; $$('#d-tabs [role=tab]').forEach((x) => { const on = x.dataset.tab === t; x.classList.toggle('on', on); x.setAttribute('aria-selected', on); x.tabIndex = on ? 0 : -1; }); renderDesignBody(); });
  $('#d-q').oninput = (e) => { D.q = e.target.value; clearTimeout(D.qt); D.qt = setTimeout(renderDesignBody, 150); };
  $('#d-filter').onchange = (e) => { D.filter = e.target.value; renderDesignBody(); };
  renderDesignBody();
  statusBar();
  validateNow();
}

async function newProject() {
  const name = prompt('새 프로젝트 이름(1~60자)', '동료 훈련 도입');
  if (!name || !name.trim()) return;
  const d = await api('POST', '/api/projects', { study: D.sid, name: name.trim() });
  D.cand = null; D.tab = 'flow'; toast('기준 팩을 복제해 프로젝트를 만들었습니다');
  location.hash = `#/design/${D.sid}/${d.id}`;
}

async function saveDraft() {
  if (!D.name.trim()) { toast('프로젝트 이름을 입력하세요'); $('#d-name').focus(); return; }
  D.saving = true; statusBar();
  try {
    const snap = JSON.stringify(D.cand);
    const r = await api('POST', '/api/drafts', { study: D.sid, name: D.name.trim(), pack: D.cand, id: D.draftId || undefined });
    D.saved = snap; D.val = r.validation; D.recovered = null;
    if (JSON.stringify(D.cand) === snap) localStorage.removeItem(lsKey());
    const rb = $('#d-recovered'); if (rb) rb.remove();
    toast(r.validation.ok ? '저장했습니다' : '저장했습니다(검증 오류가 있어 실행에는 쓸 수 없습니다)');
  } catch (e) { toast(`저장 실패: ${e.message}`); }
  D.saving = false; statusBar(); showValidation();
}

function statusBar() {
  const el = $('#d-status'); if (!el || !D.cand) return;
  const dirty = isDirty(), v = D.val;
  const nchg = diffRows(D.base, D.cand).length;
  const save = D.saving ? '<span class="badge s-running">저장 중…</span>' : dirty ? '<span class="badge v-hold" data-save="dirty">저장 안 된 변경 있음</span> <span class="small muted">브라우저에 임시 저장됨(새로고침해도 복구)</span>' : '<span class="badge v-pass" data-save="clean">저장됨</span>';
  const val = !v ? '<span class="badge v-none">검증 중…</span>' : v.ok ? `<span class="badge v-pass" data-val="ok">검증 통과</span>${v.warnings.length ? ` <span class="badge v-hold">경고 ${v.warnings.length}</span>` : ''}` : `<span class="badge v-fail" data-val="err">검증 오류 ${v.errors.length}</span>`;
  el.innerHTML = `<span>저장 상태 ${save}</span><span>검증 상태 ${val} <a href="#" id="go-issues" class="small">목록</a></span><span class="small muted">기준 대비 변경 ${nchg}곳</span>`;
  $('#go-issues').onclick = (e) => { e.preventDefault(); D.tab = 'issues'; viewDesign(D.sid, D.draftId); };
  const dis = $('#d-discard'); if (dis) dis.disabled = !dirty;
}

// ---- 입력 부품 ----
function isChanged(p) { return JSON.stringify(getP(D.base, p)) !== JSON.stringify(getP(D.cand, p)); }
function fld(p, type = 'number', opts = {}) {
  const v = getP(D.cand, p);
  const cls = isChanged(p) ? 'chg' : '';
  const a = `data-p='${esc(JSON.stringify(p))}' data-path="${esc(dotted(p))}" data-type="${type}" class="${cls}" aria-label="${esc(opts.label || dotted(p))}"`;
  if (type === 'bool') return `<input type="checkbox" ${a} ${v ? 'checked' : ''}>`;
  if (type === 'select') return `<select ${a}>${opts.empty ? `<option value="">${esc(opts.empty)}</option>` : ''}${opts.options.map(([k, l]) => `<option value="${esc(k)}" ${String(k) === String(v ?? '') ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
  if (type === 'list') return `<input type="text" ${a} value="${esc((v || []).join(', '))}" size="${opts.size || 30}">`;
  if (type === 'prob') return `<input type="number" ${a} value="${esc(v ?? '')}" min="0" max="1" step="0.01">`;
  return `<input type="${type === 'number' ? 'number' : 'text'}" ${a} value="${esc(v ?? '')}" ${type === 'number' ? 'min="0" step="1"' : ''} size="${opts.size || 18}">`;
}
const optsOf = (coll, withId = true) => Object.entries(D.cand[coll] || {}).map(([k, x]) => [k, withId ? `${k} ${x.name || ''}` : x.name || k]);
const msOpts = () => (D.cand.milestones || []).map((m) => [m.id, `${m.id} ${m.name}`]);
const COND_TYPES = {
  cycle: ['캠페인 회차 ≥', { min: 'number' }], cleared: ['콘텐츠 클리어', { content: 'contents' }], milestone: ['이정표 도달', { milestone: 'milestones' }],
  level: ['여정 레벨 ≥', { min: 'number' }], invested: ['투자 완료', { investment: 'investments' }], learned: ['액션 습득', { action: 'actions' }],
  equipped_action: ['액션 장착', { action: 'actions' }], learned_count: ['습득 수 ≥', { kind: 'kind', min: 'number' }],
  earned: ['재화 누적 ≥', { currency: 'currencies', min: 'number' }], balance: ['재화 보유 ≥', { currency: 'currencies', min: 'number' }],
  actor_unlocked: ['액터 해금', { actor: 'actors' }], companion_assigned: ['동료 배정', {}],
};
function condEditor(p, conds) {
  conds = conds || [];
  const rows = conds.map((c, i) => {
    const cp = [...p, i];
    const def = COND_TYPES[c.type];
    if (!def) return `<div class="cond"><code>${esc(JSON.stringify(c))}</code> <span class="small muted">(이 종류는 여기서 편집하지 않음)</span> <button class="link" data-act="del-cond" data-p='${esc(JSON.stringify(cp))}'>빼기</button></div>`;
    const fields = Object.entries(def[1]).map(([k, kind]) => {
      if (kind === 'number') return fld([...cp, k], 'number', { label: k });
      if (kind === 'kind') return fld([...cp, k], 'select', { options: [['active', '액티브'], ['variant', '변형']] });
      if (kind === 'milestones') return fld([...cp, k], 'select', { options: msOpts(), empty: '선택' });
      return fld([...cp, k], 'select', { options: optsOf(kind), empty: '선택' });
    }).join(' ');
    return `<div class="cond"><select data-ctype='${esc(JSON.stringify(cp))}' aria-label="조건 종류">${Object.entries(COND_TYPES).map(([t, [l]]) => `<option value="${t}" ${t === c.type ? 'selected' : ''}>${l}</option>`).join('')}</select> ${fields} <button class="link" data-act="del-cond" data-p='${esc(JSON.stringify(cp))}' title="조건 빼기">×</button></div>`;
  }).join('');
  return `<div class="conds" data-path="${esc(dotted(p))}">${rows || '<span class="small muted">조건 없음</span>'} <button class="link" data-act="add-cond" data-p='${esc(JSON.stringify(p))}'>+ 조건</button></div>`;
}
const COND_DEFAULT = { cycle: { min: 2 }, cleared: { content: '' }, milestone: { milestone: '' }, level: { min: 1 }, invested: { investment: '' }, learned: { action: '' }, equipped_action: { action: '' }, learned_count: { kind: 'active', min: 1 }, earned: { currency: '', min: 1 }, balance: { currency: '', min: 1 }, actor_unlocked: { actor: '' }, companion_assigned: {} };

// ---- 필터·문제 ----
function issuePaths() {
  const v = D.val; if (!v) return [];
  return [...v.errors, ...v.warnings].flatMap((e) => (e.paths || []).map(normPath));
}
function keep(coll, id, name) {
  if (D.q) { const q = D.q.toLowerCase(); if (!String(id).toLowerCase().includes(q) && !String(name || '').toLowerCase().includes(q)) return false; }
  const inBase = D.base[coll] && (Array.isArray(D.base[coll]) ? D.base[coll].some((m) => m.id === id) : id in D.base[coll]);
  if (D.filter === 'new') return !inBase;
  if (D.filter === 'changed') {
    if (Array.isArray(D.cand[coll])) { const a = D.cand[coll].find((m) => m.id === id), b = (D.base[coll] || []).find((m) => m.id === id); return JSON.stringify(a) !== JSON.stringify(b); }
    return isChanged([coll, id]);
  }
  if (D.filter === 'issues') { const pre = `${coll}.${id}`; return issuePaths().some((p) => p === pre || p.startsWith(pre + '.')); }
  return true;
}
const newTag = (coll, id) => (!(D.base[coll] || {})[id] ? '<span class="tag new">신규</span>' : '');
const relLinks = (lst) => lst.map((x) => `<a href="#" data-goto="${esc(x[0])}" data-gid="${esc(x[1])}">${esc(x[2] || x[1])}</a>`).join(', ');

function renderDesignBody() {
  const el = $('#d-body'); if (!el) return;
  const R2 = { flow: flowTab, contents: contentsTab, milestones: milestonesTab, currencies: currenciesTab, rules: rulesTab, investments: investmentsTab, actions: actionsTab, goals: goalsTab, changes: changesTab, issues: issuesTab };
  if (D.tab === 'policy') { designPolicy(el); return; }
  el.innerHTML = R2[D.tab]();
  bindDesign(el);
  showValidation();
}
const L = () => (D.val && D.val.links) || null;

function currenciesTab() {
  const c = D.cand, ln = L();
  const rows = Object.entries(c.currencies).filter(([id, x]) => keep('currencies', id, x.name)).map(([id, x]) => {
    const l = ln && ln.currencies[id];
    return `<tr data-row="currencies.${esc(id)}"><td>${esc(id)}${newTag('currencies', id)}</td><td>${fld(['currencies', id, 'name'], 'text')}</td><td>${x.kind ? `${esc(KIND_TEXT[x.kind] || x.kind)}${x.kind === 'material' ? ` · ${fld(['currencies', id, 'origin'], 'select', { options: Object.entries(c.regions || {}).map(([r, v]) => [r, v.name]) })}` : ''}` : '<span class="small muted">분류 없음</span>'}</td><td>${fld(['currencies', id, 'role'], 'text', { size: 26 })}</td><td>${fld(['currencies', id, 'spendable'], 'select', { options: [['', '예'], ['false', '아니오(조건·기록용)']] })}</td>
      <td class="small">${l ? (l.suppliers.length ? relLinks(l.suppliers.map((s) => [s.kind === 'claim' ? 'rules' : s.kind === 'exchange' ? 'currencies' : 'rules', s.id, `${s.id}(${s.amount})`])) : '<b class="bad">지급처 없음</b>') : ''}</td>
      <td class="small">${l ? (l.consumers.length ? relLinks(l.consumers.map((s) => [s.kind === 'exchange' ? 'currencies' : 'investments', s.id, `${s.id}(${s.amount})`])) : '<b class="bad">사용처 없음</b>') : ''}</td>
      <td>${!(id in D.base.currencies) ? `<button class="link" data-act="del" data-p='${esc(JSON.stringify(['currencies', id]))}'>삭제</button>` : ''}</td></tr>`;
  }).join('');
  return `<h2>재화</h2>${tw(`<table id="cur-table"><thead><tr><th>ID</th><th>이름</th><th>분류·산지</th><th>용도</th><th>지출 가능</th><th>공급처(지급 규칙·수령·환전)</th><th>사용처(투자)</th><th></th></tr></thead><tbody>${rows}</tbody></table>`)}
    <div class="card row addform"><b>새 항목</b><span class="small muted">분류(공용 재화·지역 재료·누적 기록)와 재료의 산지를 정해서 만듭니다.</span><button data-act="add-cur">재화·재료 추가</button></div>`;
}
function addForm(kind, fields, btn, extra = '') {
  return `<div class="card row addform"><b>새 항목</b>${fields.map(([k, l, ph]) => `<label class="f">${esc(l)}<input type="text" id="add-${kind}-${k}" placeholder="${esc(ph || '')}"></label>`).join('')}${extra}<button data-act="add-${kind}">${esc(btn)}</button></div>`;
}

function contentsTab() {
  const c = D.cand, ln = L(), profs = Object.keys(c.profiles);
  const rows = Object.entries(c.contents).filter(([id, x]) => keep('contents', id, x.name)).map(([id, x]) => {
    const l = ln && ln.contents[id];
    return `<tr data-row="contents.${esc(id)}"><td>${esc(id)}${newTag('contents', id)}<div>${fld(['contents', id, 'name'], 'text', { size: 20 })}</div></td>
      <td>${fld(['contents', id, 'kind'], 'select', { options: [...new Set(Object.values(c.contents).map((v) => v.kind))].map((k) => [k, k]) })}<div class="small">${fld(['contents', id, 'region'], 'select', { options: Object.entries(c.regions || {}).map(([r, v]) => [r, v.name]) })}</div></td>
      <td class="small">선택 ${fld(['contents', id, 'optional'], 'bool')} · 회차 초기화 ${fld(['contents', id, 'cycle_reset'], 'bool')}</td>
      <td class="small">성공 ${fld(['contents', id, 'minutes', 'success'])}분<br>실패 ${fld(['contents', id, 'minutes', 'fail'])}분</td>
      <td class="small">${profs.map((pf) => `${esc(c.profiles[pf].name || pf)} ${fld(['profiles', pf, 'success', id], 'prob')}`).join('<br>')}</td>
      <td>${condEditor(['contents', id, 'unlock'], x.unlock)}</td>
      <td class="small"><button class="link" data-pol-row="${esc(id)}">보상 정책</button><br>${l ? `지급: ${relLinks(l.rules.map((r) => ['rules', r])) || '<b class="bad">없음</b>'}${l.unlocks.length ? `<br>여는 콘텐츠: ${relLinks(l.unlocks.map((u) => ['contents', u]))}` : ''}` : ''}</td>
      <td>${!(id in D.base.contents) ? `<button class="link" data-act="del-content" data-id="${esc(id)}">삭제</button>` : ''}</td></tr>`;
  }).join('');
  return `<h2>콘텐츠(활동)</h2><div class="small muted">성공률은 플레이어 묶음별. 해금 조건은 모두 충족(AND). 순환 해금은 엔진 검증이 거절합니다.</div>
    ${tw(`<table id="content-table"><thead><tr><th>ID·이름</th><th>종류·구역</th><th>구분</th><th>시간</th><th>성공률</th><th>해금 조건</th><th>연결</th><th></th></tr></thead><tbody>${rows}</tbody></table>`)}
    ${addForm('content', [['id', 'ID(영문)', 'f_training'], ['name', '이름', '선택 훈련: 동료 대련']], '콘텐츠 추가', '<span class="small muted">기본: 선택 활동 · 2회차 이후 해금 · 성공 8분/실패 5분 · 성공률 70%</span>')}`;
}

function milestonesTab() {
  const c = D.cand;
  const rows = (c.milestones || []).map((m, i) => [m, i]).filter(([m]) => keep('milestones', m.id, m.name)).map(([m, i]) => `<tr data-row="milestones.${i}"><td>${esc(m.id)}</td><td>${fld(['milestones', i, 'name'], 'text')}</td><td>${fld(['milestones', i, 'region'], 'select', { options: Object.entries(c.regions || {}).map(([r, v]) => [r, v.name]) })}</td><td>${condEditor(['milestones', i, 'when'], m.when)}</td></tr>`).join('');
  return `<h2>진행 이정표</h2><div class="small muted">이정표는 순서대로 판정합니다. 주 진행(스토리)과 연결하지 않을 신규 성장은 이정표 조건에 넣지 마세요.</div>${tw(`<table id="ms-edit"><thead><tr><th>ID</th><th>이름</th><th>구역</th><th>도달 조건</th></tr></thead><tbody>${rows}</tbody></table>`)}`;
}

function rulesTab() {
  const c = D.cand, plans = Object.keys(c.reward_plans || {});
  const rows = Object.entries(c.reward_rules).filter(([id, r]) => keep('reward_rules', id, `${r.content} ${(c.contents[r.content] || {}).name}`)).map(([id, r]) => {
    const seq = 'sequence' in r;
    const curs = seq ? [] : Object.keys(r.grant || {});
    return `<tr data-row="reward_rules.${esc(id)}"><td class="small">${esc(id)}${newTag('reward_rules', id)}<div><button class="link" data-pol-row="${esc(r.content)}">보상 정책</button></div></td><td>${fld(['reward_rules', id, 'content'], 'select', { options: optsOf('contents', false) })}</td>
      <td>${fld(['reward_rules', id, 'when'], 'select', { options: Object.entries(WHEN_LABEL) })}</td>
      <td><div class="costs">${seq ? `<span class="small muted">순서별 지급(읽기 전용)</span>` : curs.map((cu) => `<span class="cur">${esc(cu)}</span>${fld(['reward_rules', id, 'grant', cu])}<button class="link" data-act="del" data-p='${esc(JSON.stringify(['reward_rules', id, 'grant', cu]))}'>×</button>`).join('')}
        ${seq ? '' : `<select data-addkey='${esc(JSON.stringify(['reward_rules', id, 'grant']))}'><option value="">+ 지급 재화</option>${optsOf('currencies').filter(([k]) => !curs.includes(k)).map(([k, l]) => `<option value="${esc(k)}">${esc(l)}</option>`).join('')}</select>`}</div></td>
      <td class="small">${plans.length ? (r.plans ? r.plans.join(',') : '전체') : '-'}</td>
      <td><button class="link" data-act="del" data-p='${esc(JSON.stringify(['reward_rules', id]))}'>삭제</button></td></tr>`;
  }).join('');
  return `<h2>지급 규칙</h2>${tw(`<table id="rule-edit"><thead><tr><th>규칙 ID</th><th>지급처(콘텐츠)</th><th>발동</th><th>성공당 지급</th><th>보상안</th><th></th></tr></thead><tbody>${rows}</tbody></table>`)}
    <div class="card row addform"><b>새 지급 규칙</b><label class="f">콘텐츠<select id="add-rule-content">${optsOf('contents').map(([k, l]) => `<option value="${esc(k)}">${esc(l)}</option>`).join('')}</select></label>
      <label class="f">재화<select id="add-rule-cur">${optsOf('currencies').map(([k, l]) => `<option value="${esc(k)}">${esc(l)}</option>`).join('')}</select></label><label class="f">성공당<input type="number" id="add-rule-amt" value="1" min="0"></label>
      <label class="f">발동<select id="add-rule-when">${Object.entries(WHEN_LABEL).filter(([k]) => k !== 'success_count_after').map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}</select></label><button data-act="add-rule">지급 규칙 추가</button></div>`;
}

function prioIndex(id) { const l = Object.values(D.cand.policies.investment_priority || {})[0] || []; return l.indexOf(id); }
function investmentsTab() {
  const c = D.cand, ln = L();
  const pl = Object.keys(c.policies.investment_priority || {});
  const rows = Object.entries(c.investments).filter(([id, x]) => keep('investments', id, x.name)).map(([id, x]) => {
    const l = ln && ln.investments[id];
    const curs = Object.keys(x.cost || {});
    return `<tr data-row="investments.${esc(id)}"><td class="small">${esc(id)}${newTag('investments', id)}<div>${fld(['investments', id, 'name'], 'text', { size: 18 })}</div></td>
      <td class="small">${c.actors ? `${fld(['investments', id, 'actor'], 'select', { options: optsOf('actors', false), empty: '계정·현재 액터' })}<div>동료도 투자 ${fld(['investments', id, 'party'], 'bool')}</div>` : esc(x.scope)}</td>
      <td><div class="costs">${curs.map((cu) => `<span class="cur">${esc(cu)}</span>${fld(['investments', id, 'cost', cu])}<button class="link" data-act="del" data-p='${esc(JSON.stringify(['investments', id, 'cost', cu]))}'>×</button>`).join('')}
        <select data-addkey='${esc(JSON.stringify(['investments', id, 'cost']))}'><option value="">+ 비용 재화</option>${optsOf('currencies').filter(([k]) => !curs.includes(k)).map(([k, l]) => `<option value="${esc(k)}">${esc(l)}</option>`).join('')}</select></div></td>
      <td>${condEditor(['investments', id, 'requires'], x.requires)}</td>
      <td class="small">${c.actions ? fld(['investments', id, 'teaches'], 'list', { size: 22 }) : '-'}${(x.effects || []).length ? `<div class="muted">효과 ${x.effects.length}개</div>` : ''}</td>
      <td class="small">${prioIndex(id) + 1}번째 <select data-prio="${esc(id)}" aria-label="우선순위 이동"><option value="">이동: 다음 뒤로…</option>${(Object.values(c.policies.investment_priority)[0] || []).filter((k) => k !== id).map((k) => `<option value="${esc(k)}">${esc(k)}</option>`).join('')}</select></td>
      <td class="small">${l ? `${l.goals.length ? `목표 ${relLinks(l.goals.map((g) => ['goals', g]))}` : ''}${l.unlocks.length ? `<br>여는 투자 ${l.unlocks.length}개` : ''}` : ''}${curs[0] ? `<div><a href="#/review/wallet/${encodeURIComponent(curs[0])}" data-review-inv="${esc(id)}">재화 관리표</a></div>` : ''}</td>
      <td>${!(id in D.base.investments) ? `<button class="link" data-act="del-inv" data-id="${esc(id)}">삭제</button>` : ''}</td></tr>`;
  }).join('');
  return `<h2>투자(비용·선행·습득)</h2><div class="small muted">우선순위는 모든 우선순위 목록(${pl.map(esc).join(', ')})에 같이 적용됩니다. 「동료도 투자」를 켜면 그 액터가 동료로 배정된 동안에도 습득 투자를 할 수 있습니다(액션 습득 전용).</div>
    ${tw(`<table id="inv-edit"><thead><tr><th>ID·이름</th><th>대상</th><th>비용</th><th>선행 조건</th><th>습득 액션</th><th>우선순위</th><th>연결</th><th></th></tr></thead><tbody>${rows}</tbody></table>`)}
    ${addForm('inv', [['id', 'ID', 'guard_sword.drill.learn'], ['name', '이름', '훈련 타격 습득']], '투자 추가', '<span class="small muted">모든 우선순위 목록 끝에 붙습니다</span>')}`;
}

function actionsTab() {
  const c = D.cand; if (!c.actions) return '<div class="muted">이 팩에는 액션·빌드가 없습니다</div>';
  const actor = D.actor || Object.keys(c.actors)[0];
  const acts = Object.entries(c.actions).filter(([id, x]) => x.actor === actor && keep('actions', id, x.name));
  const ln = L();
  const builds = Object.entries(c.builds).filter(([, b]) => b.actor === actor);
  return `<div class="row"><h2>액션·빌드</h2><label class="f">액터<select id="d-actor">${optsOf('actors', false).map(([k, l]) => `<option value="${esc(k)}" ${k === actor ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label></div>
    ${tw(`<table id="act-edit"><thead><tr><th>ID</th><th>이름</th><th>종류</th><th>발동 기회</th><th>분류·효과</th><th>습득 투자·빌드·목표</th><th></th></tr></thead><tbody>${acts.map(([id, x]) => { const l = ln && ln.actions[id];
      return `<tr data-row="actions.${esc(id)}"><td class="small">${esc(id)}${newTag('actions', id)}</td><td>${fld(['actions', id, 'name'], 'text', { size: 14 })}</td><td>${fld(['actions', id, 'kind'], 'select', { options: [['signature', '대표'], ['active', '액티브'], ['variant', '변형']] })}</td>
        <td>${fld(['actions', id, 'trigger'], 'select', { options: Object.keys(c.opportunity_types || {}).map((k) => [k, k]) })}</td><td class="small">${esc(x.category || '')}·${esc(x.effect || '')}</td>
        <td class="small">${l ? `${relLinks(l.taught_by.map((i) => ['investments', i])) || (x.initial ? '처음부터 습득' : '<b class="bad">습득 투자 없음</b>')}${l.builds.length ? `<br>빌드 ${l.builds.map(esc).join(', ')}` : ''}${l.goals.length ? `<br>목표 ${relLinks(l.goals.map((g) => ['goals', g]))}` : ''}` : ''}</td>
        <td>${!(id in D.base.actions) ? `<button class="link" data-act="del" data-p='${esc(JSON.stringify(['actions', id]))}'>삭제</button>` : ''}</td></tr>`; }).join('')}</tbody></table>`)}
    ${addForm('action', [['id', 'ID', `${actor}.drill`], ['name', '이름', '훈련 타격']], '액션 추가', '<span class="small muted">액티브 · 발동 opening · 가상</span>')}
    <h3>빌드(자동 장착 순서)</h3><div class="small muted">액티브 목록 앞쪽부터 습득한 것을 ${c.party ? c.party.active_slots : 2}칸까지 자동 장착합니다. 쉼표로 순서를 바꿉니다.</div>
    ${tw(`<table id="build-edit"><thead><tr><th>빌드</th><th>액티브 순서</th><th>변형 순서</th><th>장착 요구</th></tr></thead><tbody>${builds.map(([b, x]) => `<tr data-row="builds.${esc(b)}"><td>${esc(b)}<div class="small muted">${esc(x.name)}</div></td><td>${fld(['builds', b, 'actives'], 'list', { size: 40 })}</td><td>${fld(['builds', b, 'variants'], 'list', { size: 28 })}</td><td class="small">${esc(JSON.stringify(x.equip || {}))}</td></tr>`).join('')}</tbody></table>`)}`;
}

function goalsTab() {
  const c = D.cand, ln = L();
  const rows = Object.entries(c.goals).filter(([id, g]) => keep('goals', id, g.name)).map(([id, g]) => {
    const l = ln && ln.goals[id];
    const tt = g.target.type === 'conditions' ? condEditor(['goals', id, 'target', 'all'], g.target.all) : `<span class="small">${esc(targetText(g.target))}</span>`;
    return `<tr data-row="goals.${esc(id)}"><td>${esc(id)}${newTag('goals', id)}<div>${fld(['goals', id, 'name'], 'text', { size: 22 })}</div><div class="small muted">${fld(['goals', id, 'purpose'], 'text', { size: 22, label: '목적' })}</div></td>
      <td class="small">${'cycle' in g || c.campaign ? `회차 ${fld(['goals', id, 'cycle'])}` : ''}<br>${c.actors ? `액터 ${fld(['goals', id, 'actor'], 'select', { options: optsOf('actors', false), empty: '주 평가 액터' })}` : ''}</td>
      <td>${fld(['goals', id, 'required_investments'], 'list', { size: 24 })}</td><td>${tt}</td>
      <td class="small">${fld(['goals', id, 'deadline', 'value'])} ${fld(['goals', id, 'deadline', 'unit'], 'select', { options: [['cycle_minutes', '회차 시작 후 분'], ['play_minutes', '누적 분'], ['sessions', '세션']] })}</td>
      <td class="small">${l ? Object.entries(l.cost).map(([cu, n]) => `${esc(cu)} ${n} ← ${l.suppliers[cu] && l.suppliers[cu].length ? l.suppliers[cu].map(esc).join(', ') : '<b class="bad">공급 없음</b>'}`).join('<br>') : ''}</td>
      <td>${!(id in D.base.goals) ? `<button class="link" data-act="del" data-p='${esc(JSON.stringify(['goals', id]))}'>삭제</button>` : ''}</td></tr>`;
  }).join('');
  return `<h2>성장 목표</h2><div class="small muted">달성 = 기한 안에 필수 투자 완료 + 목표 조건 충족. 같은 실험의 후보끼리는 목표 정의가 같아야 합니다(엔진 검사). 미도입 참조와는 공통 목표만 비교합니다.</div>
    ${tw(`<table id="goal-edit"><thead><tr><th>목표</th><th>회차·평가 액터</th><th>필수 투자</th><th>목표 조건</th><th>기한</th><th>필수 비용 ← 공급처</th><th></th></tr></thead><tbody>${rows}</tbody></table>`)}
    ${addForm('goal', [['id', 'ID', 'N1'], ['name', '이름', '2회차 동료 훈련 액션 장착']], '목표 추가')}`;
}

// ---- 연결 흐름: 선택 활동 → 재화 지급 → 액션 습득 투자 → 장착 목표 ----
function flowTab() {
  const c = D.cand;
  const actors = c.actors ? optsOf('actors', false) : [];
  const f = D.flow || (D.flow = { cur: 'train_seal', curName: '훈련 인장', content: 'f_training', contentName: '선택 훈련: 동료 대련', cycle: 2, ms: 8, mf: 5, pn: 0.75, pe: 0.92, grant: 2, actor: 'guard_sword', action: 'guard_sword.drill', actionName: '훈련 타격', inv: 'guard_sword.drill.learn', cost: 9, party: true, after: 'marksman.pin_shot.learn', goal: 'N1', goalName: '2회차 동료 훈련: 엄호검 훈련 타격 습득·장착', goalCycle: 2, deadline: 300 });
  const step = (n, t, body) => `<div class="card flowstep"><div class="stepno">${n}</div><div><b>${t}</b><div class="row">${body}</div></div></div>`;
  const ti = (k, l, w = 14) => `<label class="f">${l}<input type="text" data-flow="${k}" value="${esc(f[k])}" size="${w}"></label>`;
  const ni = (k, l, step = 1) => `<label class="f">${l}<input type="number" data-flow="${k}" value="${esc(f[k])}" step="${step}" min="0"></label>`;
  const have = (coll, id) => !!(c[coll] || {})[id];
  const done = [have('currencies', f.cur), have('contents', f.content), have('reward_rules', `R/${f.content}/${f.cur}`), have('actions', f.action), have('investments', f.inv), have('goals', f.goal)];
  return `<h2>신규 성장 연결 흐름</h2><div class="small muted">한 번에 만든 뒤 각 탭에서 고칩니다. 이미 있는 ID는 덮어쓰지 않습니다. 이 흐름은 이정표(주 진행)에 연결하지 않습니다.</div>
    ${step(1, `선택 활동(콘텐츠) ${done[1] ? '✓' : ''}`, `${ti('content', 'ID')}${ti('contentName', '이름', 22)}${ni('cycle', '해금 회차 ≥')}${ni('ms', '성공 분')}${ni('mf', '실패 분')}${ni('pn', '초보 성공률', 0.01)}${ni('pe', '숙련 성공률', 0.01)}`)}
    ${step(2, `재화와 지급 ${done[0] && done[2] ? '✓' : ''}`, `${ti('cur', '재화 ID')}${ti('curName', '재화 이름')}${ni('grant', '성공당 지급')}`)}
    ${step(3, `액션 습득 투자 ${done[3] && done[4] ? '✓' : ''}`, `<label class="f">액터<select data-flow="actor">${actors.map(([k, l]) => `<option value="${esc(k)}" ${k === f.actor ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>${ti('action', '액션 ID', 18)}${ti('actionName', '액션 이름')}${ti('inv', '투자 ID', 22)}${ni('cost', '비용')}<label class="small"><input type="checkbox" data-flow="party" ${f.party ? 'checked' : ''}> 동료로 배정돼도 투자</label>
      <label class="f">우선순위(다음 뒤)<select data-flow="after">${(Object.values(c.policies.investment_priority || {})[0] || []).map((k) => `<option value="${esc(k)}" ${k === f.after ? 'selected' : ''}>${esc(k)}</option>`).join('')}</select></label>`)}
    ${step(4, `장착 목표 ${done[5] ? '✓' : ''}`, `${ti('goal', '목표 ID', 6)}${ti('goalName', '목표 이름', 30)}${ni('goalCycle', '회차')}${ni('deadline', '기한(회차 시작 후 분)')}<span class="small muted">습득 + 장착(빌드 액티브 순서 맨 앞에 넣어 자동 장착)</span>`)}
    <div class="row"><button class="primary" data-act="flow-make">연결 흐름 만들기</button><span class="small muted">만든 뒤 검증 결과와 「검증·연결」 탭의 공급·사용처를 확인하세요.</span></div>`;
}
function flowMake() {
  const c = D.cand, f = D.flow, made = [];
  const idOk = (v) => /^[A-Za-z][A-Za-z0-9_./-]{0,47}$/.test(v);
  for (const k of ['cur', 'content', 'action', 'inv', 'goal']) if (!idOk(String(f[k]))) return toast(`ID 형식 오류: ${f[k]}`);
  if (!c.currencies[f.cur]) { c.currencies[f.cur] = { name: f.curName, role: `${f.actionName} 습득(신규 성장, 가상)` }; made.push('재화'); }
  if (!c.contents[f.content]) {
    const reg = Object.keys(c.regions || {})[0];
    c.contents[f.content] = { name: f.contentName, kind: 'optional', region: reg, minutes: { success: +f.ms, fail: +f.mf }, unlock: c.campaign ? [{ type: 'cycle', min: +f.cycle }] : [], opportunities: { incoming: 3, opening: 2, combo: 1, ally_incoming: 1, ally_opening: 1 }, interrupt: 0.05, optional: true };
    Object.entries(c.profiles).forEach(([pf, x]) => { x.success = x.success || {}; x.success[f.content] = pf === 'expert' ? +f.pe : +f.pn; });
    made.push('콘텐츠');
  }
  const rid = `R/${f.content}/${f.cur}`;
  if (!c.reward_rules[rid]) { c.reward_rules[rid] = { content: f.content, when: 'success', grant: { [f.cur]: +f.grant } }; made.push('지급 규칙'); }
  if (c.actions && !c.actions[f.action]) { c.actions[f.action] = { name: f.actionName, actor: f.actor, kind: 'active', trigger: 'opening', category: 'combo', effect: 'damage', cooldown: 1, cost: {}, basis: 'virtual' }; made.push('액션'); }
  if (!c.investments[f.inv]) {
    // 해금 회차 전에는 준비하지 않는다(엔진: 미래 회차 조건 투자는 이번 회차 목표 묶음에서 제외)
    c.investments[f.inv] = { name: `${f.actionName} 습득`, scope: 'character', requires: c.campaign ? [{ type: 'cycle', min: +f.cycle }] : [], cost: { [f.cur]: +f.cost }, effects: [] };
    if (c.actions) { c.investments[f.inv].actor = f.actor; c.investments[f.inv].teaches = [f.action]; if (f.party) c.investments[f.inv].party = true; }
    Object.values(c.policies.investment_priority).forEach((lst) => { const i = lst.indexOf(f.after); lst.splice(i >= 0 ? i + 1 : lst.length, 0, f.inv); });
    made.push('투자');
  }
  if (c.builds) {
    const b = Object.entries(c.builds).find(([, x]) => x.actor === f.actor && x.default) || Object.entries(c.builds).find(([, x]) => x.actor === f.actor);
    if (b && !b[1].actives.includes(f.action)) { b[1].actives.unshift(f.action); made.push(`빌드 ${b[0]} 순서`); }
  }
  if (!c.goals[f.goal]) {
    const stage = (Object.values(c.goals).find((g) => g.cycle === +f.goalCycle) || {}).stage || 'N';
    c.goals[f.goal] = { stage, name: f.goalName, population: 'all', scope: 'character', ...(c.campaign ? { cycle: +f.goalCycle } : {}), ...(c.actors ? { actor: f.actor } : {}), required_investments: [f.inv],
      target: c.actions ? { type: 'conditions', all: [{ type: 'learned', action: f.action }, { type: 'equipped_action', action: f.action }], min: 1 } : { type: 'conditions', all: [{ type: 'invested', investment: f.inv }], min: 1 },
      deadline: { unit: c.campaign ? 'cycle_minutes' : 'play_minutes', value: +f.deadline }, basis: 'virtual', purpose: `${f.goalCycle}회차: 선택 훈련 신규 성장(주 진행과 분리)` };
    made.push('목표');
  }
  toast(made.length ? `만듦: ${made.join(', ')}` : '이미 모두 있습니다');
  markDirty(); renderDesignBody();
}

// ---- 변경 목록(기준 대비, 필드별 되돌리기) ----
function diffRows(a, b, p = [], out = []) {
  const isObj = (x) => x && typeof x === 'object' && !Array.isArray(x);
  if (isObj(a) && isObj(b)) {
    for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) diffRows(a[k], b[k], [...p, k], out);
  } else if (Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((x) => isObj(x) && 'id' in x)) {
    a.forEach((x, i) => diffRows(x, b[i], [...p, i], out));
  } else if (JSON.stringify(a) !== JSON.stringify(b)) out.push({ p, a, b });
  return out;
}
function changesTab() {
  const rows = diffRows(D.base, D.cand).filter((r) => !D.q || dotted(r.p).toLowerCase().includes(D.q.toLowerCase()));
  const show = (v) => (v === undefined ? '<span class="muted">(없음)</span>' : `<code>${esc(JSON.stringify(v).slice(0, 160))}</code>`);
  return `<h2>기준 대비 변경 ${rows.length}곳</h2><div class="small muted">프로젝트에는 이 변경분만 저장됩니다. 「되돌리기」는 그 필드만 기준 값으로 돌립니다(신규 항목은 삭제).</div>
    ${tw(`<table id="chg-table"><thead><tr><th>위치</th><th>기준</th><th>현재</th><th></th></tr></thead><tbody>${rows.map((r) => `<tr><td class="small"><a href="#" data-goto="${esc(TAB_OF[r.p[0]] || '')}" data-path-goto="${esc(dotted(r.p))}">${esc(dotted(r.p))}</a></td><td class="small">${show(r.a)}</td><td class="small">${show(r.b)}</td><td><button class="link" data-act="revert" data-p='${esc(JSON.stringify(r.p))}'>되돌리기</button></td></tr>`).join('') || '<tr><td colspan="4" class="muted">변경 없음</td></tr>'}</tbody></table>`)}`;
}

// ---- 검증·연결 ----
function issuesTab() {
  const v = D.val;
  if (!v) return '<div class="muted">검증 중…</div>';
  const ln = v.links;
  const item = (e, lvl) => `<li class="${lvl}"><a href="#" data-issue="${esc((e.paths || [])[0] || '')}">${esc(e.message)}</a></li>`;
  const curRows = ln ? Object.entries(ln.currencies).filter(([id]) => keep('currencies', id, (D.cand.currencies[id] || {}).name)).map(([id, l]) => `<tr><td>${esc(id)} ${esc((D.cand.currencies[id] || {}).name || '')}</td><td class="small">${l.suppliers.map((s) => `${esc(s.id)} (${s.kind === 'reward_rule' ? `${esc(s.content)} ${esc(WHEN_LABEL[s.when] || s.when)}` : esc(s.kind)}, ${s.amount})`).join('<br>') || '<b class="bad">없음</b>'}</td><td class="small">${l.consumers.map((s) => `${esc(s.id)} (${s.amount})`).join('<br>') || '<b class="bad">없음</b>'}</td><td class="small">${l.conditions.map((s) => esc(s.id)).join(', ')}</td></tr>`).join('') : '';
  return `<h2>검증 결과</h2>
    ${v.ok ? '<div class="okbox" id="val-ok">엔진 검증 통과(팩 구조·참조·순환 해금·공급 도달성)</div>' : `<div class="errbox" id="val-err"><b>오류 ${v.errors.length}건</b> — 누르면 해당 입력으로 이동합니다<ul>${v.errors.map((e) => item(e, 'err')).join('')}</ul></div>`}
    ${v.warnings.length ? `<div class="warn" id="val-warn"><b>경고 ${v.warnings.length}건</b>(실행 가능)<ul>${v.warnings.map((e) => item(e, 'w')).join('')}</ul></div>` : ''}
    <h2>재화 공급처·사용처</h2>${tw(`<table id="links-table"><thead><tr><th>재화</th><th>공급처</th><th>사용처</th><th>조건에서 참조</th></tr></thead><tbody>${curRows}</tbody></table>`)}`;
}

function goToPath(path) {
  const p = normPath(path), head = p.split('.')[0];
  D.tab = TAB_OF[head] || D.tab; D.filter = 'all'; D.q = '';
  if (head === 'actions' || head === 'builds') { const id = p.split('.').slice(1).join('.'); const a = Object.keys(D.cand.actors || {}).find((x) => id.startsWith(x + '.')); if (a) D.actor = a; }
  viewDesign(D.sid, D.draftId).then(() => {
    let t = $$('[data-path]', $('#d-body')).filter((i) => i.dataset.path === p || p.startsWith(i.dataset.path + '.') || i.dataset.path.startsWith(p + '.'))
      .sort((a, b) => Math.abs(a.dataset.path.length - p.length) - Math.abs(b.dataset.path.length - p.length))[0];
    if (!t) { const row = $$('tr[data-row]', $('#d-body')).find((r) => p.startsWith(normPath(r.dataset.row))); t = row; }
    if (t) { t.scrollIntoView({ block: 'center' }); (t.matches('input,select') ? t : $('input,select', t) || t).focus(); t.classList.add('flash'); setTimeout(() => t.classList.remove('flash'), 1800); }
    else toast(`입력 위치를 찾지 못했습니다: ${path}`);
  });
}

function bindDesign(el) {
  $$('[data-pol-row]', el).forEach((b) => b.onclick = (e) => { e.stopPropagation(); const cid = b.dataset.polRow; polGuideDialog({ study: D.sid, content: cid, pack: D.cand, title: (D.cand.contents[cid] || {}).name }); });
  const c = D.cand;
  $$('[data-p][data-type]', el).forEach((i) => (i.onchange = () => {
    const p = JSON.parse(i.dataset.p), t = i.dataset.type;
    let v;
    if (t === 'number' || t === 'prob') v = i.value === '' ? undefined : Number(i.value);
    else if (t === 'bool') v = i.checked ? true : undefined;
    else if (t === 'list') v = i.value.split(/[,\s]+/).filter(Boolean);
    else if (t === 'select' && p[p.length - 1] === 'spendable') v = i.value === 'false' ? false : undefined;
    else v = i.value === '' && t === 'select' ? undefined : i.value;
    setP(c, p, v);
    i.classList.toggle('chg', isChanged(p));
    markDirty();
  }));
  $$('select[data-ctype]', el).forEach((s) => (s.onchange = () => { const p = JSON.parse(s.dataset.ctype); setP(c, p, { type: s.value, ...clone(COND_DEFAULT[s.value] || {}) }); markDirty(); rerender(); }));
  $$('select[data-addkey]', el).forEach((s) => (s.onchange = () => { if (!s.value) return; const p = JSON.parse(s.dataset.addkey); setP(c, [...p, s.value], 1); markDirty(); rerender(); }));
  $$('select[data-prio]', el).forEach((s) => (s.onchange = () => {
    if (!s.value) return; const id = s.dataset.prio;
    Object.values(c.policies.investment_priority).forEach((lst) => { const i = lst.indexOf(id); if (i >= 0) lst.splice(i, 1); const j = lst.indexOf(s.value); lst.splice(j >= 0 ? j + 1 : lst.length, 0, id); });
    markDirty(); rerender();
  }));
  $$('input[data-flow], select[data-flow]', el).forEach((i) => (i.onchange = () => { D.flow[i.dataset.flow] = i.type === 'checkbox' ? i.checked : i.type === 'number' ? Number(i.value) : i.value; }));
  $$('[data-act]', el).forEach((b) => (b.onclick = () => designAction(b.dataset.act, b.dataset)));
  $$('[data-goto]', el).forEach((a) => (a.onclick = (e) => { e.preventDefault(); if (a.dataset.pathGoto) return goToPath(a.dataset.pathGoto); const t = a.dataset.goto; if (!t) return; D.tab = t; D.q = a.dataset.gid || ''; D.filter = 'all'; viewDesign(D.sid, D.draftId); }));
  $$('[data-issue]', el).forEach((a) => (a.onclick = (e) => { e.preventDefault(); if (a.dataset.issue) goToPath(a.dataset.issue); }));
  const da = $('#d-actor', el); if (da) da.onchange = (e) => { D.actor = e.target.value; renderDesignBody(); };
}
function rerender() { const y = window.scrollY; renderDesignBody(); window.scrollTo(0, y); }

function designAction(act, ds) {
  const c = D.cand, b = D.base;
  const val = (id) => ($(id) ? $(id).value.trim() : '');
  const idOk = (v) => /^[A-Za-z][A-Za-z0-9_./-]{0,47}$/.test(v);
  const need = (id) => { if (!idOk(id)) { toast('ID: 영문으로 시작, 영문·숫자·밑줄·점'); return false; } return true; };
  if (act === 'flow-make') return flowMake();
  if (act === 'del') setP(c, JSON.parse(ds.p), undefined);
  else if (act === 'revert') { const p = JSON.parse(ds.p); setP(c, p, clone(getP(b, p))); if (p[0] === 'investments' && !(p[1] in b.investments) && p.length === 2) Object.values(c.policies.investment_priority).forEach((l) => { const i = l.indexOf(p[1]); if (i >= 0) l.splice(i, 1); }); }
  else if (act === 'add-cond') { const p = JSON.parse(ds.p); const l = getP(c, p) || []; l.push({ type: 'cycle', min: 2 }); setP(c, p, l); }
  else if (act === 'del-cond') setP(c, JSON.parse(ds.p), undefined);
  else if (act === 'add-cur') { newCurrencyDialog(c, (id, row) => { c.currencies[id] = row; markDirty(); rerender(); }); return; }
  else if (act === 'add-content') {
    const id = val('#add-content-id'); if (!need(id)) return; if (c.contents[id]) return toast('이미 있는 ID');
    c.contents[id] = { name: val('#add-content-name') || id, kind: 'optional', region: Object.keys(c.regions || {})[0], minutes: { success: 8, fail: 5 }, unlock: c.campaign ? [{ type: 'cycle', min: 2 }] : [], opportunities: { incoming: 2, opening: 1 }, optional: true };
    Object.values(c.profiles).forEach((x) => { x.success[id] = 0.7; });
  } else if (act === 'del-content') { delete c.contents[ds.id]; Object.values(c.profiles).forEach((x) => { delete x.success[ds.id]; }); Object.keys(c.reward_rules).forEach((r) => { if (c.reward_rules[r].content === ds.id) delete c.reward_rules[r]; }); }
  else if (act === 'add-rule') { const ct = val('#add-rule-content'), cu = val('#add-rule-cur'); const id = `R/${ct}/${cu}`; if (c.reward_rules[id]) return toast('이미 있는 지급 규칙'); c.reward_rules[id] = { content: ct, when: val('#add-rule-when'), grant: { [cu]: Number(val('#add-rule-amt') || 0) } }; }
  else if (act === 'add-inv') { const id = val('#add-inv-id'); if (!need(id)) return; if (c.investments[id]) return toast('이미 있는 ID'); c.investments[id] = { name: val('#add-inv-name') || id, scope: 'character', requires: [], cost: {}, effects: [] }; Object.values(c.policies.investment_priority).forEach((l) => l.push(id)); }
  else if (act === 'del-inv') { delete c.investments[ds.id]; Object.values(c.policies.investment_priority).forEach((l) => { const i = l.indexOf(ds.id); if (i >= 0) l.splice(i, 1); }); }
  else if (act === 'add-action') { const id = val('#add-action-id'); if (!need(id)) return; if (c.actions[id]) return toast('이미 있는 ID'); c.actions[id] = { name: val('#add-action-name') || id, actor: D.actor || Object.keys(c.actors)[0], kind: 'active', trigger: 'opening', category: 'combo', effect: 'damage', cooldown: 1, cost: {}, basis: 'virtual' }; }
  else if (act === 'add-goal') { const id = val('#add-goal-id'); if (!need(id)) return; if (c.goals[id]) return toast('이미 있는 ID'); c.goals[id] = { stage: 'N', name: val('#add-goal-name') || id, population: 'all', scope: 'character', ...(c.campaign ? { cycle: 2 } : {}), required_investments: [], target: { type: 'conditions', all: [], min: 1 }, deadline: { unit: c.campaign ? 'cycle_minutes' : 'play_minutes', value: 300 }, basis: 'virtual' }; }
  markDirty(); rerender();
}

function validateSoon() { clearTimeout(D.timer); D.timer = setTimeout(validateNow, 400); }
async function validateNow() {
  if (!D.cand) return;
  try { D.val = await api('POST', '/api/validate', { study: D.sid, pack: D.cand }); } catch (e) { D.val = { ok: false, errors: [{ message: e.message, paths: [] }], warnings: [] }; }
  statusBar(); showValidation();
  if (D.tab === 'issues' && $('#d-body')) { const el = $('#d-body'); el.innerHTML = issuesTab(); bindDesign(el); }
}
function showValidation() {
  const body = $('#d-body'); if (!body) return;
  $$('.fielderr', body).forEach((x) => x.remove()); $$('.err', body).forEach((x) => x.classList.remove('err'));
  const v = D.val; if (!v) return;
  for (const e of v.errors) {
    for (const raw of e.paths) {
      const p = normPath(raw);
      const all = $$('[data-path]', body);
      let t = all.filter((i) => i.dataset.path === p);
      if (!t.length) t = all.filter((i) => p.startsWith(i.dataset.path + '.')).sort((a, b) => b.dataset.path.length - a.dataset.path.length).slice(0, 1);
      t.forEach((x) => { x.classList.add('err'); const m = document.createElement('span'); m.className = 'fielderr'; m.textContent = e.message; x.insertAdjacentElement('afterend', m); });
    }
  }
}

async function designPolicy(el) {
  el.innerHTML = `<div class="row"><button id="dp-csv" class="primary">지급 내역 CSV</button><button id="dp-csv-ext">확장 CSV(목적·발동 조건·범위·관련 목표)</button>
    <label class="small"><input type="checkbox" id="dp-only"> 변경된 행만</label><label class="small"><input type="checkbox" id="dp-ext" ${D.polExt ? 'checked' : ''}> 확장 열 보기</label>
    <a class="small" href="#/policy">보상 정책(콘텐츠별 목적·권장량) →</a></div>
    <p class="small muted">기준 대비 이 프로젝트의 지급 내역. 「사용처」는 재화를 쓰는 투자(재화 쪽), 「관련 목표」는 그 투자가 속한 성장 목표(콘텐츠 목표 쪽)예요. 적용되지 않는 칸은 「해당 없음」으로 적어요. 기존 CSV 열은 그대로이고, 확장 열은 새 형식으로 따로 내려받아요.</p><div id="dp-body" class="muted">불러오는 중…</div>`;
  let res;
  try { res = await api('POST', '/api/policy', { study: D.sid, pack: D.cand }); } catch (e) { $('#dp-body').innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
  const draw = () => { $('#dp-body').innerHTML = policyTable(D.polExt ? res.ext_columns : res.columns, res.rows, $('#dp-only').checked, D.q); };
  $('#dp-only').onchange = draw; $('#dp-ext').onchange = (e) => { D.polExt = e.target.checked; draw(); }; draw();
  $('#dp-csv').onclick = () => downloadPost('/api/policy', { study: D.sid, pack: D.cand, format: 'csv' }, `policy_${D.sid}_${D.draftId || 'draft'}.csv`).then(() => toast('CSV를 내려받았습니다')).catch((e) => toast(e.message));
  $('#dp-csv-ext').onclick = () => downloadPost('/api/policy', { study: D.sid, pack: D.cand, format: 'csv_ext' }, `policy_${D.sid}_${D.draftId || 'draft'}_ext.csv`).then(() => toast('확장 CSV를 내려받았습니다')).catch((e) => toast(e.message));
}

// ============================================================ 새 실험(후보·허용 기준·제출 전 확인)
const N = { sid: null, draft: null, dpack: null, cands: null, baseline: null, cohorts: null, modes: null, runs: 1000, seeds: null, etype: null, title: '', err: null, errList: null, errors: null, acc: null, preview: null, g: null };

async function viewNew(sid, draft) {
  const ss = await studies();
  sid = sid || N.sid || ss[0].id;
  const st = ss.find((s) => s.id === sid);
  const sp = await studyPack(sid);
  draft = draft || null;
  if (N.sid !== sid || N.draft !== draft || !N.cands) {
    let dpack = sp.pack, dname = null;
    if (draft) { const d = await api('GET', `/api/drafts/${draft}`); dpack = d.pack; dname = d.name; }
    const isNewFeature = draft && Object.keys(dpack.goals).some((g) => !(g in sp.pack.goals));
    Object.assign(N, { sid, draft, dpack, dname, handoff: false, cands: [draft ? { key: 'intro', label: `${dname} (도입 기준안)`, draft, src: '프로젝트(제출 시점 고정)' } : { key: st.baseline, label: st.baseline_label || st.baseline, patch: {}, src: '기준 팩' }],
      baseline: draft ? 'intro' : st.baseline, cohorts: [...st.cohorts], modes: isNewFeature ? ['linked'] : [...st.modes], runs: st.runs, seeds: [...st.seeds],
      etype: isNewFeature || (draft && Object.keys(dpack.contents).some((c) => !(c in sp.pack.contents))) ? 'linked_unlock' : st.experiment_type, title: draft ? dname : '', err: null, errors: null, errList: null, preview: null,
      acc: defaultAcceptance(st, sp.pack, dpack), g: null });
    // 재화·성장 맵의 「정식 실험으로 넘기기」: 기준 팩(기준안) 대 편집한 초안(후보), 변경 전후 비교의 실험할 플레이어·모드를 이어받는다
    const ho = JSON.parse(sessionStorage.getItem('growthsim.handoff') || 'null');
    if (ho && ho.sid === sid && ho.draft === draft && !isNewFeature) {
      sessionStorage.removeItem('growthsim.handoff');
      Object.assign(N, { cands: [{ key: st.baseline, label: st.baseline_label || st.baseline, patch: {}, src: '기준 팩', base0: true }, { key: 'cand', label: `${dname} (그래프 편집기 후보)`, draft, src: '프로젝트(제출 시점 고정)' }],
        baseline: st.baseline, cohorts: ho.cohorts && ho.cohorts.length ? ho.cohorts.filter((c) => st.cohorts.includes(c)) : N.cohorts,
        modes: ho.modes || N.modes, etype: ho.etype || N.etype, handoff: true, acc: defaultAcceptance(st, sp.pack, sp.pack) });
    }
  }
  const p = N.dpack;
  const drafts = await api('GET', `/api/drafts?study=${sid}`);
  const newGoalsN = Object.keys(p.goals).filter((g) => !(g in sp.pack.goals));
  const newInv = Object.keys(p.investments).filter((i) => !(i in sp.pack.investments));
  const newRules = Object.keys(p.reward_rules).filter((i) => !(i in sp.pack.reward_rules));
  const g = N.g || (N.g = { inv: newInv[0] || Object.keys(p.investments)[0], rule: newRules[0] || Object.keys(p.reward_rules)[0], cv: '6,9,12', gv: '1,2,3' });
  const inv = p.investments[g.inv] || {}, rule = p.reward_rules[g.rule] || {};
  g.cc = g.cc && (inv.cost || {})[g.cc] != null ? g.cc : Object.keys(inv.cost || {})[0];
  g.gc = g.gc && (rule.grant || {})[g.gc] != null ? g.gc : Object.keys(rule.grant || {})[0];
  const optList = (coll, sel, isNew) => Object.entries(p[coll]).filter(([, x]) => coll !== 'reward_rules' || !('sequence' in x)).map(([i, x]) => `<option value="${esc(i)}" ${i === sel ? 'selected' : ''}>${isNew.includes(i) ? '[신규] ' : ''}${esc(i)} ${esc(x.name || '')}</option>`).join('');
  app().innerHTML = `
  <div class="row"><h1>새 실험</h1>
    <label class="f">비교 기준<select id="n-study">${ss.map((s) => `<option value="${s.id}" ${s.id === sid ? 'selected' : ''}>${esc(s.label)}</option>`).join('')}</select></label>
    <label class="f grow">설계 프로젝트(도입 기준안)<select id="n-draft"><option value="">없음: 기준 팩을 기준안으로</option>${drafts.map((d) => `<option value="${d.id}" ${d.id === draft ? 'selected' : ''}>${esc(d.project)} · 변경 ${d.changes} · ${esc(d.updated)}</option>`).join('')}</select></label>
    <label class="f grow">실험 이름<input type="text" id="n-title" value="${esc(N.title)}" maxlength="100"></label></div>
  ${newGoalsN.length ? `<div class="card small" id="n-feature">신규 기능 실험: 신규 목표 ${newGoalsN.map(esc).join(', ')}. 후보는 같은 신규 목표를 가진 <b>도입 기준안(${esc(N.baseline)})</b>과 비교하고, 기준 팩은 <b>미도입 참조</b>로 공통 목표 비교에만 씁니다(신규 지표는 「해당 없음」).</div>` : ''}
  ${N.handoff ? `<div class="card small" id="n-handoff">재화·성장 맵의 변경 전후 비교에서 넘어왔습니다: 기준안 = 기준 팩, 후보 = 초안 「${esc(N.dname || N.title)}」, 실험할 플레이어·모드는 변경 전후 비교 설정을 이어받았습니다. 정식 실험은 시드당 ${N.runs}명 × 시드 ${N.seeds.length}개로 돌립니다.</div>` : ''}
  ${N.err ? `<div class="errbox" id="n-err"><b>${esc(N.err)}</b>${N.errList ? `<ul>${N.errList.map((e) => `<li>${esc(e.message)}</li>`).join('')}</ul>` : ''}</div>` : ''}
  <h2>1. 후보</h2>
  <div class="grid2">
    <div class="card"><b>비용 × 지급 격자</b> <span class="small muted">(${draft ? '프로젝트' : '기준 팩'} 위에서 생성. 신규 투자·지급 규칙도 대상)</span>
      <div class="row"><label class="f">투자<select id="g-inv">${optList('investments', g.inv, newInv)}</select></label><label class="f">비용 재화<select id="g-cc">${Object.keys(inv.cost || {}).map((c) => `<option value="${esc(c)}" ${c === g.cc ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select></label><label class="f">비용 값(쉼표)<input type="text" id="g-cv" value="${esc(g.cv)}" size="8"></label></div>
      <div class="row"><label class="f">지급 규칙<select id="g-rule">${optList('reward_rules', g.rule, newRules)}</select></label><label class="f">지급 재화<select id="g-gc">${Object.keys(rule.grant || {}).map((c) => `<option value="${esc(c)}" ${c === g.gc ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select></label><label class="f">성공당 지급(쉼표)<input type="text" id="g-gv" value="${esc(g.gv)}" size="8"></label>
      <button id="g-make">격자 후보 생성</button></div>
      <div class="small muted">현재 값: 비용 ${esc((inv.cost || {})[g.cc] ?? '-')} · 성공당 ${esc((rule.grant || {})[g.gc] ?? '-')} (같은 칸 = 도입 기준안)</div></div>
    <div class="card"><b>다른 프로젝트를 후보로 추가</b>
      <div class="row"><select id="dr-sel">${drafts.filter((d) => d.id !== draft).map((d) => `<option value="${d.id}">${esc(d.project)} (${esc(d.updated)})</option>`).join('') || '<option value="">없음</option>'}</select><button id="dr-add">추가</button><a href="#/design/${sid}${draft ? '/' + draft : ''}" class="small">게임 데이터 표로</a></div>
      <div class="small muted">프로젝트 후보는 제출 순간의 내용으로 고정됩니다(이후 편집은 대기 중 실행에 영향 없음).</div></div>
  </div>
  ${tw(`<table id="n-cands"><thead><tr><th>키</th><th>이름</th><th>기준 대비 변경</th><th>출처</th><th></th></tr></thead><tbody>
  ${N.cands.map((c, i) => `<tr data-i="${i}" class="click ${c.key === N.baseline ? 'sel' : ''}" aria-label="후보 ${esc(c.key)}"><td><input type="text" data-ck="${i}" value="${esc(c.key)}" size="10" aria-label="후보 키"> ${c.key === N.baseline ? '<span class="tag">기준</span>' : ''}</td><td><input type="text" data-cl="${i}" value="${esc(c.label)}" size="34" aria-label="후보 이름"></td>
    <td class="small">${c.draft ? '(프로젝트 전체 변경)' : esc(gridText(c)) || '<span class="muted">변경 없음</span>'}${N.errors && N.errors[c.key] ? `<div class="fielderr">${N.errors[c.key].map((e) => esc(e.message)).join('<br>')}</div>` : ''}</td>
    <td class="small">${esc(c.src)}</td><td>${c.key !== N.baseline ? `<button class="link" data-base="${i}">기준으로</button> <button class="link" data-rm="${i}">빼기</button>` : ''}</td></tr>`).join('')}</tbody></table>`)}
  <div class="small muted">행에서 위·아래 방향키로 이동, Enter로 그 후보를 기준으로 지정합니다.</div>
  <h2>2. 허용 기준(통과·불통과·보류)</h2>${accEditor(p, sp.pack, st)}
  <h2>3. 실행 조건</h2>
  <div class="card">
    <div class="row"><b>실험할 플레이어</b>${st.cohorts.map((c) => `<label><input type="checkbox" data-co value="${c}" ${N.cohorts.includes(c) ? 'checked' : ''}> ${esc(st.cohort_labels[c])}</label>`).join('')}</div>
    <div class="row"><b>모드</b>${['linked', 'fixed_activity'].map((m) => `<label title="${esc(MODE_SUB[m])}"><input type="checkbox" data-mode value="${m}" ${N.modes.includes(m) ? 'checked' : ''}> ${MODE_LABEL[m]}</label>`).join('')}</div>
    <div class="row"><label class="f">표본(시드당 인원)<input type="number" id="n-runs" min="10" max="2000" value="${N.runs}"></label>
      <label class="f">시드(쉼표, 최대 5)<input type="text" id="n-seeds" value="${N.seeds.join(',')}" size="26"></label>
      <label class="f">실험 종류<select id="n-etype"><option value="exogenous_supply" ${N.etype === 'exogenous_supply' ? 'selected' : ''}>외생 공급(지급·비용만)</option><option value="linked_unlock" ${N.etype === 'linked_unlock' ? 'selected' : ''}>연결 실험(콘텐츠·해금 변경)</option></select></label>
      <button id="n-rep">대표 표본(1,000 × 시드 3)</button><button id="n-quick">빠른 확인(50 × 시드 1)</button></div>
    <div class="small muted">콘텐츠·해금을 바꾼 실험은 연결 모드가 기본 판정입니다. 동일 활동 유지를 함께 돌리면 불일치 슬롯 수와 사유를 표시하고, 판정 사용 여부를 결과에 표시합니다.</div>
  </div>
  <div class="row" style="margin-top:10px"><button class="primary" id="n-preview">제출 전 확인</button></div>
  <div id="n-pv">${N.preview ? previewHtml(N.preview) : ''}</div>`;
  bindNew(st, p);
}
function gridText(c) {
  const out = [];
  const walk = (o, pre) => { if (o && typeof o === 'object' && !Array.isArray(o)) Object.entries(o).forEach(([k, v]) => walk(v, pre.concat(k))); else out.push(`${pre.join('.')} = ${JSON.stringify(o)}`); };
  if (c.patch) walk(c.over || c.patch, []);
  return out.length > 4 ? `${out.slice(0, 3).join('; ')} 외 ${out.length - 3}곳` : out.join('; ');
}

function defaultAcceptance(st, basePack, dpack) {
  const ng = Object.keys(dpack.goals).filter((g) => !(g in basePack.goals));
  if (ng.length) {
    const g = ng[0], gd = dpack.goals[g];
    const common = Object.keys(basePack.goals).filter((x) => (basePack.goals[x].cycle || 1) <= 3);
    return { modes: ['linked'], rules: [
      { id: `${g}_entrants`, label: `${g} ${gd.cycle || ''}회차 진입자 기한 내 달성률 ≥ 60%`, metric: gd.cycle ? 'achievement_rate_entrants' : 'achievement_rate', goal: g, cohorts: 'all', min: 0.6, why: '신규 성장은 그 회차에 들어온 사람 대부분이 기한 안에 마쳐야 한다' },
      { id: 'common_drop', label: '기존 공통 목표 달성률 하락 ≤ 5%p(미도입 대비, 전체 시작자)', metric: 'achievement_delta_vs_reference', goals: common, cohorts: 'all', min: -0.05, why: '신규 성장이 기존 성장을 밀어내지 않아야 한다. 25분 플레이어에서 거의 관측되지 않는 4·5회차 목표는 기본에서 뺌' },
      { id: `${g}_all`, label: `${g} 전체 시작자 달성률(보고용, ≥ 0%)`, metric: 'achievement_rate', goal: g, cohorts: 'all', min: 0, why: '진입자 기준과 함께 전체 시작자 기준도 본다(판정에는 영향 없음)' },
    ] };
  }
  return st.acceptance ? clone({ modes: st.acceptance.modes, rules: st.acceptance.rules }) : { modes: ['linked'], rules: [] };
}
function accEditor(p, basePack, st) {
  const a = N.acc;
  const goalOpts = (sel) => Object.entries(p.goals).map(([g, x]) => `<option value="${g}" ${g === sel ? 'selected' : ''}>${g} ${esc(x.name)}${g in basePack.goals ? '' : ' [신규]'}</option>`).join('');
  const rows = a.rules.map((r, i) => {
    const gd = r.goal && p.goals[r.goal];
    const isP = r.metric.startsWith('achievement') || PCT_METRICS.includes(r.metric);
    const v = (x) => (x == null ? '' : isP ? +(x * 100).toFixed(2) : x);
    return `<tr data-ri="${i}"><td><input type="text" data-r="label" value="${esc(r.label || '')}" size="30" aria-label="기준 이름"><div class="small muted">${esc(r.id)}</div></td>
      <td><select data-r="metric">${Object.entries(METRIC_LABEL).map(([m, l]) => `<option value="${m}" ${m === r.metric ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></td>
      <td>${r.metric === 'achievement_delta_vs_reference' || r.metric === 'achievement_delta_vs_baseline' ? `<input type="text" data-r="goals" value="${esc((r.goals || [r.goal]).filter(Boolean).join(','))}" size="16" aria-label="목표들">` : ['achievement_rate', 'achievement_rate_entrants', 'shortage_rate'].includes(r.metric) ? `<select data-r="goal"><option value="">-</option>${goalOpts(r.goal)}</select>` : ''}
        ${['shortage_rate', 'end_balance_p50', 'end_balance_p90', 'inflow_mean'].includes(r.metric) ? `<select data-r="currency">${Object.entries(p.currencies).map(([c, x]) => `<option value="${c}" ${c === r.currency ? 'selected' : ''}>${esc(c)} ${esc(x.name)}</option>`).join('')}</select>` : ''}
        ${r.metric === 'time_share' ? `<select data-r="content">${Object.entries(p.contents).map(([c, x]) => `<option value="${c}" ${c === r.content ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select>` : ''}
        <div class="small muted">${gd ? `기한 ${esc(deadlineText(gd.deadline, gd.cycle))}` : ''}</div></td>
      <td><select data-r="cohorts"><option value="all" ${r.cohorts === 'all' || !r.cohorts ? 'selected' : ''}>모든 플레이어</option>${st.cohorts.map((c) => `<option value="${c}" ${Array.isArray(r.cohorts) && r.cohorts.length === 1 && r.cohorts[0] === c ? 'selected' : ''}>${esc(st.cohort_labels[c])}</option>`).join('')}</select></td>
      <td class="small">최소 <input type="number" data-r="min" value="${v(r.min)}" step="any" aria-label="최소">${isP ? (r.metric.includes('delta') ? '%p' : '%') : ''}<br>최대 <input type="number" data-r="max" value="${v(r.max)}" step="any" aria-label="최대">${isP ? (r.metric.includes('delta') ? '%p' : '%') : ''}</td>
      <td><button class="link" data-rdel="${i}">빼기</button></td></tr>`;
  }).join('');
  return `<div class="card">${tw(`<table id="acc-edit"><thead><tr><th>기준</th><th>지표</th><th>대상·기한</th><th>결과를 볼 플레이어</th><th>임계값</th><th></th></tr></thead><tbody>${rows || '<tr><td colspan="6" class="muted">기준 없음(판정 없음)</td></tr>'}</tbody></table>`)}
    <div class="row"><button id="acc-add">+ 기준</button><label class="small">판정 모드 <select id="acc-mode"><option value="linked" ${(a.modes || []).join() === 'linked' ? 'selected' : ''}>연결만</option><option value="linked,fixed_activity" ${(a.modes || []).length === 2 ? 'selected' : ''}>연결 + 동일 활동</option></select></label>
      <span class="small muted">기준은 이 실험 제출 시점에 고정됩니다. 통과 = 모든 플레이어·기준에서 값의 범위 전체가 기준 안.</span></div></div>`;
}

function previewHtml(s) {
  return `<div class="card" id="preview"><h2>제출 전 확인 ${purposeBadge(s.purpose)}</h2>
    <div class="kv"><div>후보</div><div>${s.candidates.map((c) => `${esc(c.key)}${c.baseline ? '<span class="tag">기준</span>' : ''}`).join(', ')} (${s.candidates.length}개)${s.reference ? ` + 참조 「${esc(s.reference)}」` : ''}</div>
      <div>실험할 플레이어</div><div>${s.cohorts.map(esc).join(', ')}</div><div>시드</div><div>${s.seeds.join(', ')}</div>
      <div>모드</div><div>${s.modes.map((m) => MODE_LABEL[m]).join(', ')} · 판정 모드 ${[].concat(s.verdict_mode).map((m) => MODE_LABEL[m] || m).join(', ')}</div>
      <div>표본</div><div>칸마다 ${s.samples_per_cell.toLocaleString()}명(${s.runs_per_seed} × 시드 ${s.seeds.length})</div>
      <div>총 실행량</div><div><b data-k="total">${s.total_runs.toLocaleString()}</b>회 모의(칸 ${s.cells}개)</div>
      <div>신규 목표</div><div>${s.new_goals.map(esc).join(', ') || '없음'}</div>
      <div>허용 기준</div><div class="small">${s.acceptance ? s.acceptance.rules.map((r) => `${esc(r.id)}: ${esc(r.label || r.metric)}`).join('<br>') : '없음'}</div></div>
    ${s.warnings.length ? `<div class="warn"><b>경고</b><ul>${s.warnings.map((w) => `<li>${esc(w)}</li>`).join('')}</ul></div>` : ''}
    <div class="row"><button class="primary" id="n-run">이 내용으로 제출</button><span class="small muted">제출하면 팩·후보 입력·기준을 스냅숏으로 저장해 대기열에 넣습니다.</span></div></div>`;
}

function newBody() {
  const ints = (s) => s.split(/[,\s]+/).filter(Boolean).map(Number);
  const acc = N.acc.rules.length ? { modes: N.acc.modes, rules: N.acc.rules.map((r) => { const o = { ...r }; ['min', 'max'].forEach((k) => { if (o[k] == null || o[k] === '' || Number.isNaN(o[k])) delete o[k]; }); if (!o.goal) delete o.goal; return o; }) } : null;
  return { study: N.sid, title: N.title || undefined, baseline: N.baseline, cohorts: N.cohorts, modes: N.modes, runs: N.runs, seeds: N.seeds, experiment_type: N.etype,
    candidates: N.cands.map((c) => (c.draft ? { key: c.key, label: c.label, draft: c.draft } : { key: c.key, label: c.label, patch: c.patch, from_draft: c.base0 ? undefined : N.draft || undefined })),
    ...(acc ? { acceptance: acc } : {}) };
}

function bindNew(st, p) {
  const re = () => viewNew(N.sid, N.draft);
  const invalid = () => { N.preview = null; };
  $('#n-study').onchange = (e) => { N.cands = null; location.hash = `#/new/${e.target.value}`; };
  $('#n-draft').onchange = (e) => { N.cands = null; location.hash = `#/new/${N.sid}${e.target.value ? '/' + e.target.value : ''}`; };
  $('#n-title').oninput = (e) => { N.title = e.target.value; };
  $$('input[data-ck]').forEach((i) => (i.onchange = () => { const c = N.cands[+i.dataset.ck]; if (c.key === N.baseline) N.baseline = i.value.trim(); c.key = i.value.trim(); invalid(); re(); }));
  $$('input[data-cl]').forEach((i) => (i.oninput = () => { N.cands[+i.dataset.cl].label = i.value; invalid(); }));
  $$('[data-rm]').forEach((b) => (b.onclick = (e) => { e.stopPropagation(); N.cands.splice(+b.dataset.rm, 1); invalid(); re(); }));
  $$('[data-base]').forEach((b) => (b.onclick = (e) => { e.stopPropagation(); N.baseline = N.cands[+b.dataset.base].key; invalid(); re(); }));
  bindRows('#n-cands tbody tr', (tr) => { N.baseline = N.cands[+tr.dataset.i].key; invalid(); re(); });
  $$('#n-cands input').forEach((i) => i.addEventListener('keydown', (e) => e.stopPropagation()));
  const gsync = () => { Object.assign(N.g, { inv: $('#g-inv').value, cc: $('#g-cc').value, cv: $('#g-cv').value, rule: $('#g-rule').value, gc: $('#g-gc').value, gv: $('#g-gv').value }); };
  ['#g-inv', '#g-rule'].forEach((s) => ($(s).onchange = () => { gsync(); re(); }));
  ['#g-cc', '#g-gc', '#g-cv', '#g-gv'].forEach((s) => ($(s).onchange = gsync));
  $('#g-make').onclick = async () => {
    gsync();
    const ints = (s) => s.split(/[,\s]+/).filter(Boolean).map(Number);
    try {
      const r = await api('POST', '/api/grid', { study: N.sid, draft: N.draft || undefined, investment: N.g.inv, cost_currency: N.g.cc, cost_values: ints(N.g.cv), rule: N.g.rule, grant_currency: N.g.gc, grant_values: ints(N.g.gv) });
      const keep = N.cands.filter((c) => !c.grid);
      const base = r.candidates.find((c) => c.same_as_baseline);
      const cells = r.candidates.map((c) => ({ key: c.key, label: c.label + (c.same_as_baseline ? ' (도입 기준안)' : ''), patch: c.patch, over: { cost: c.cost, grant: c.grant }, src: c.same_as_baseline ? '격자: 현재 값' : '격자', grid: true }));
      // 격자에 현재 값 칸이 있으면 그 칸이 기준. 프로젝트 행(intro)은 같은 내용이라 뺀다.
      N.cands = (base ? keep.filter((c) => !(c.draft && c.draft === N.draft)) : keep).concat(cells);
      if (base) N.baseline = base.key;
      invalid();
      toast(`격자 ${r.candidates.length}칸을 후보로 만들었습니다${base ? ` · 기준 = ${base.key}(현재 값)` : ''}`); re();
    } catch (e) { toast(e.message); }
  };
  $('#dr-add').onclick = async () => {
    const id = $('#dr-sel').value; if (!id) return;
    const d = await api('GET', `/api/drafts/${id}`);
    let key = ('p_' + id.slice(0, 8));
    if (N.cands.some((c) => c.key === key)) return toast('이미 추가했습니다');
    N.cands.push({ key, label: d.name, draft: id, src: '프로젝트(제출 시점 고정)' }); invalid(); re();
  };
  // 허용 기준 편집
  $$('#acc-edit [data-r]').forEach((i) => (i.onchange = () => {
    const r = N.acc.rules[+i.closest('tr').dataset.ri], k = i.dataset.r;
    const isP = r.metric.startsWith('achievement') || PCT_METRICS.includes(r.metric);
    if (k === 'min' || k === 'max') r[k] = i.value === '' ? undefined : (isP ? Number(i.value) / 100 : Number(i.value));
    else if (k === 'goals') r.goals = i.value.split(/[,\s]+/).filter(Boolean);
    else if (k === 'cohorts') r.cohorts = i.value === 'all' ? 'all' : [i.value];
    else r[k] = i.value;
    if (k === 'metric') { if (i.value.includes('delta')) { r.goals = r.goals || (r.goal ? [r.goal] : []); delete r.goal; } else { delete r.goals; } }
    invalid(); if (k !== 'label') re();
  }));
  $$('[data-rdel]').forEach((b) => (b.onclick = () => { N.acc.rules.splice(+b.dataset.rdel, 1); invalid(); re(); }));
  $('#acc-add').onclick = () => { N.acc.rules.push({ id: `R${N.acc.rules.length + 1}`, label: '', metric: 'achievement_rate', goal: Object.keys(p.goals)[0], cohorts: 'all', min: 0.5 }); invalid(); re(); };
  $('#acc-mode').onchange = (e) => { N.acc.modes = e.target.value.split(','); invalid(); };
  $$('input[data-co]').forEach((i) => (i.onchange = () => { N.cohorts = $$('input[data-co]').filter((x) => x.checked).map((x) => x.value); invalid(); re(); }));
  $$('input[data-mode]').forEach((i) => (i.onchange = () => { N.modes = $$('input[data-mode]').filter((x) => x.checked).map((x) => x.value); invalid(); re(); }));
  $('#n-runs').onchange = (e) => { N.runs = Number(e.target.value); invalid(); re(); };
  $('#n-seeds').onchange = (e) => { N.seeds = e.target.value.split(/[,\s]+/).filter(Boolean).map(Number); invalid(); re(); };
  $('#n-etype').onchange = (e) => { N.etype = e.target.value; invalid(); };
  $('#n-rep').onclick = () => { Object.assign(N, { runs: 1000, seeds: [20261209, 20261210, 20261211], cohorts: [...st.cohorts] }); invalid(); re(); };
  $('#n-quick').onclick = () => { Object.assign(N, { runs: 50, seeds: [N.seeds[0] || 20261209] }); invalid(); re(); };
  $('#n-preview').onclick = async () => {
    N.err = null; N.errors = null; N.errList = null;
    try { N.preview = await api('POST', '/api/runs/preview', newBody()); re(); setTimeout(() => { const pv = $('#preview'); if (pv) pv.scrollIntoView({ block: 'start' }); }, 0); }
    catch (e) { N.err = e.message; N.errors = e.data && e.data.candidate_errors; N.errList = e.data && e.data.errors; N.preview = null; re(); }
  };
  const run = $('#n-run');
  if (run) run.onclick = async () => {
    run.disabled = true;
    try { const r = await api('POST', '/api/runs', newBody()); toast('제출했습니다(스냅숏 저장 · 대기열)'); N.cands = null; location.hash = `#/runs/${r.id}`; }
    catch (e) { N.err = e.message; N.errors = e.data && e.data.candidate_errors; N.errList = e.data && e.data.errors; N.preview = null; re(); }
  };
}

// ============================================================ 실행 기록·대기열
let pollTimer = null;
async function viewRuns(id) {
  const { runs, queue } = await api('GET', '/api/runs?with=queue');
  let detail = null;
  if (id) detail = await api('GET', `/api/runs/${id}`);
  const fmtS = (s) => (s == null ? '-' : s < 90 ? `${s}초` : `${(s / 60).toFixed(1)}분`);
  const qpos = (r) => (r.status === 'queued' ? ` <span class="small muted">대기 ${queue.queued.indexOf(r.id) + 1}번째</span>` : '');
  app().innerHTML = `
  <div class="row"><h1>실행 기록·대기열</h1><a href="#/new">+ 새 실험</a><span class="small muted">실행 중 ${queue.running.length} · 대기 ${queue.queued.length}. 서버에 저장되어 새로고침 뒤에도 유지됩니다.</span></div>
  ${tw(`<table id="runs-table"><thead><tr><th>생성</th><th>실험</th><th class="num">후보</th><th>표본</th><th>용도</th><th>상태</th><th class="num">소요</th><th>판정</th></tr></thead><tbody>
  ${runs.map((r) => `<tr class="click ${r.id === id ? 'sel' : ''}" data-run="${r.id}"><td class="small">${esc(r.created)}</td><td>${esc(r.title)}<div class="small muted">${r.id}${r.rerun_of ? ` · ${esc(r.rerun_of)} 재실행` : ''}${r.snapshot ? ' · 스냅숏' : ''}</div></td><td class="num">${r.n_candidates}</td>
    <td class="small">${r.runs}명 × 시드 ${r.seeds.length} · 실험할 플레이어 ${r.cohorts.length}묶음 · ${r.modes.map((m) => MODE_LABEL[m]).join('/')}</td><td>${purposeBadge(r.purpose)}</td><td>${statusBadge(r.status)}${qpos(r)}</td><td class="num">${fmtS(r.seconds)}</td>
    <td class="small">${r.status === 'done' ? verdictSummary(r) : r.status === 'failed' ? `<span class="bad">${esc((r.error || '').slice(0, 60))}</span>` : ''}</td></tr>`).join('') || '<tr><td colspan="8" class="muted">아직 실행 기록이 없습니다</td></tr>'}
  </tbody></table>`)}
  ${detail ? runDetail(detail) : ''}`;
  bindRows('tr[data-run]', (tr) => { location.hash = `#/runs/${tr.dataset.run}`; });
  const rr = $('#rerun'); if (rr) rr.onclick = async () => { rr.disabled = true; try { const r = await api('POST', `/api/runs/${id}/rerun`, {}); toast('같은 스냅숏으로 다시 제출했습니다'); location.hash = `#/runs/${r.id}`; } catch (e) { toast(e.message); rr.disabled = false; } };
  clearTimeout(pollTimer);
  if (typeof RM !== 'undefined') clearTimeout(RM.poll);
  if (runs.some((r) => r.status === 'queued' || r.status === 'running')) pollTimer = setTimeout(() => { if (location.hash.startsWith('#/runs')) viewRuns(id); }, 2000);
}
function verdictSummary(r) {
  const v = r.verdicts || {}; const ks = Object.keys(v);
  if (!ks.length) return '허용 기준 없음';
  const by = (x) => ks.filter((k) => v[k] === x);
  return `통과 ${by('pass').map(esc).join(', ') || '없음'}${by('hold').length ? ` · 보류 ${by('hold').length}` : ''} · 불통과 ${by('fail').length}${r.complete === false ? ' <span class="badge v-hold">검사 누락</span>' : ''}`;
}
function runDetail(d) {
  const s = d.summary;
  return `<div class="card" id="run-detail"><h2>${esc(d.title)} ${statusBadge(d.status)} ${purposeBadge(d.purpose)}</h2>
    <div class="kv"><div>실행 ID</div><div>${d.id}${d.rerun_of ? ` (원 실행 <a href="#/runs/${esc(d.rerun_of)}">${esc(d.rerun_of)}</a>의 스냅숏 재실행)` : ''}</div>
    <div>생성·시작·종료</div><div>${esc(d.created)} · ${esc(d.started || '-')} · ${esc(d.finished || '-')}</div>
    <div>팩·엔진</div><div class="small">${d.base_pack ? `기준 팩 ${esc(d.base_pack.id)} ${esc(d.base_pack.version)} (${esc(d.base_pack.sha256.slice(0, 12))})` : '기준 팩 정보 없음(이전 실행)'} · ${engineText(d.engine)}</div>
    <div>입력 고정</div><div class="small">${d.snapshot ? '제출 시점 팩·후보 패치·허용 기준을 실행 폴더에 저장(이후 프로젝트 편집과 무관)' : '이전 형식(팩 파일 경로 참조)'}</div>
    <div>표본</div><div>시드당 ${d.runs}명 × 시드 ${d.seeds.join(', ')} · 실험할 플레이어 ${d.cohorts.join(', ')} · 모드 ${d.modes.map((m) => MODE_LABEL[m]).join(', ')} · ${esc(d.experiment_type)}${s ? ` · 총 ${s.total_runs.toLocaleString()}회` : ''}</div>
    ${d.reference ? `<div>참조</div><div>${esc(d.reference)}</div>` : ''}
    ${d.acceptance ? `<div>허용 기준</div><div class="small">${d.acceptance.rules.map((r) => `${esc(r.id)}: ${esc(r.label || r.metric)}`).join('<br>')}</div>` : ''}
    ${s && s.warnings.length ? `<div>경고</div><div class="small">${s.warnings.map(esc).join('<br>')}</div>` : ''}</div>
    ${d.status === 'failed' ? `<div class="errbox" id="run-error"><b>실패</b><pre>${esc(d.error)}</pre>${(d.errors || []).length ? `<ul>${d.errors.map((e) => `<li>${esc(e.message)}</li>`).join('')}</ul>` : ''}</div>` : ''}
    <div class="row" style="margin:8px 0">${d.status === 'done' ? `<a href="#/results/run:${d.id}"><button class="primary">결과·판정 보기</button></a><a href="/api/runs/${d.id}/report.txt" download>텍스트 보고서</a><a href="/api/results/run:${d.id}/bundle.json" download>재현 묶음</a>` : ''}
      ${d.status === 'done' || d.status === 'failed' ? '<button id="rerun">같은 스냅숏으로 다시 실행</button>' : ''}</div>
    ${d.status === 'queued' || d.status === 'running' ? `<div class="muted">${d.status === 'queued' ? `대기 중(${(d.queue.queued.indexOf(d.id) + 1) || '?'}번째)` : '실행 중'}… 자동 갱신합니다.</div>` : ''}
    <h3>후보</h3>${tw(`<table><thead><tr><th>키</th><th>이름</th><th>기준 대비 변경(고정된 입력)</th><th>판정</th></tr></thead><tbody>
    ${Object.entries(d.labels).map(([k, l]) => `<tr><td>${esc(k)}${k === d.baseline ? '<span class="tag">기준</span>' : ''}</td><td>${esc(l)}</td><td class="small">${esc(gridText({ patch: (d.changes || {})[k] })) || '<span class="muted">변경 없음</span>'}</td><td>${d.verdicts ? verdictBadge(d.verdicts[k]) : ''}</td></tr>`).join('')}</tbody></table>`)}</div>`;
}
// ============================================================ 팩 출처·기록·스타일 비교
const STAGE_LABEL = { unlock: '첫 해금', investable: '첫 투자 가능', invested: '실제 투자', achieved: '달성' };
const OPTION_LABEL = { limits: '일일·주간 제한', chance: '확률 강화', pity: '실패 보정', core_boost: '코어 부스트', weekly_choice: '주간 선택 수령' };
const BASIS_LABEL = { official_rule: '공식 확인 구조', requested_spec: '요청 사양(가상 수치)', virtual: '가상' };
function targetText(t) {
  if (!t) return '-';
  if (t.type === 'gear_tier') return `${t.slot} 장착 장비 단계 ≥ ${t.min}`;
  if (t.type === 'build') return `빌드 ${t.build}: 빌드 준비(투자·습득) + 장비·필수 액션·허용 변형 실제 장착`;
  if (t.type === 'milestone') return `이정표 ${t.milestone} 도달`;
  if (t.type === 'conditions') return `조건 ${(t.all || []).length}개 모두 충족`;
  return `${t.stat}(${(t.lines || []).join(', ')}) ≥ ${t.min}`;
}
function packCard(pk) {
  if (!pk || !pk.provenance) return '';
  const pv = pk.provenance;
  const opts = Object.entries(pk.options || {});
  return `<details class="card" id="pack-card"><summary><b>팩 ${esc(pk.id)} ${esc(pk.version)}</b> <span class="small muted">${esc(pk.title || '')}</span> — 공식 확인 규칙과 가상 수치</summary>
    <div class="warn small">${esc(pk.data_notice || '')}</div>
    <div class="grid2"><div><b>공식 자료로 확인한 구조 규칙(수치 아님)</b><ul class="small">${(pv.official_rules || []).map((r) => `<li>${esc(r.rule)} <span class="muted">— ${esc(r.source)}</span></li>`).join('')}</ul></div>
    <div><b>요청 사양 구조·가상 수치</b><ul class="small">${(pv.requested_structure || []).map((x) => `<li>${esc(x)}</li>`).join('') || '<li>비용·보상·시간·성공률·레벨 곡선·기한: 가상</li>'}</ul>
    <b>미지원</b><ul class="small">${(pv.unsupported || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div></div>
    ${opts.length ? `<div class="small">기본 옵션: ${opts.map(([k, v]) => `${esc(OPTION_LABEL[k] || k)} ${v ? '켬' : '끔'}`).join(' · ')}</div>` : ''}
    ${Object.keys(pk.characters || {}).length ? `<div class="small">캐릭터: ${Object.values(pk.characters).map(esc).join(', ')} (첫 캐릭터 기준으로 목표 판정)</div>` : ''}
    ${Object.keys(pk.actors || {}).length ? `<div class="small" data-k="actors">가상 액터 ${Object.keys(pk.actors).length}명: ${Object.values(pk.actors).map((x) => `${esc(x.name)}(${esc(x.representative)})`).join(', ')}</div>
      <div class="small">진행 이정표: ${(pk.milestones || []).map((m) => `${esc(m.id)} ${esc(m.name)}`).join(' → ')}</div>
      ${pk.campaign ? `<div class="small">캠페인 회차(최대 ${pk.campaign.max_cycles}): 유지 — ${esc(pk.campaign.carry)} / 초기화 — ${esc(pk.campaign.reset)}</div>` : ''}` : ''}</details>`;
}
function recordsRows(rec) {
  const eq = Object.entries(rec.equips || {}).filter(([, x]) => x.n).map(([g, x]) => `${esc(g)} ${num(x.p50, 0)}분(${pct(x.rate_ever, 0)})`).join(', ');
  const enh = Object.entries(rec.enhance || {}).map(([i, e]) => `${esc(i)} 평균 ${num(e.attempts_mean, 2)}회·실패 ${pct(e.fail_rate, 0)}`).join(', ');
  const cap = Object.entries(rec.capped_mean || {}).map(([r, v]) => `${esc(r)} ${num(v, 2)}`).join(', ');
  const lv = Object.entries(rec.levels || {}).map(([l, x]) => `${l}: ${num(x.p50, 0)}분`).join(' · ');
  return `<div class="small">장착·강화 기록</div><div class="small muted" data-k="records">첫 장착 P50: ${eq || '-'}<br>확률 강화: ${enh || '-'}<br>주기 상한으로 못 받은 성공(평균): ${cap || '-'}<br>레벨 도달 P50: ${lv || '-'}</div>`;
}
async function viewStyles() {
  let res;
  try { res = await api('GET', '/api/styles'); } catch (e) { app().innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
  const modeSel = R.smode || 'linked';
  const rows = res.rows.filter((r) => r.mode === modeSel);
  const t = (r) => ['unlock', 'investable', 'invested', 'achieved'].map((k) => num(r.times_p50[k], 0)).join(' / ');
  const bar = (v) => `<div class="bar"><div class="fill" style="width:${v * 100}%"></div></div>`;
  app().innerHTML = `<div class="row"><h1>두 스타일 비교</h1>
    <label class="f">활동 모드<select id="s-mode">${res.modes.map((m) => `<option value="${m}" ${m === modeSel ? 'selected' : ''}>${MODE_LABEL[m]}</option>`).join('')}</select></label></div>
    <div class="card"><b>A</b> ${esc(res.a.title)} <span class="muted small">(${esc(res.a.label)})</span><br><b>B</b> ${esc(res.b.title)} <span class="muted small">(${esc(res.b.label)})</span>
      <div class="small muted">${esc(res.notice)} 셀마다 ${res.runs_per_seed}명 × 시드 ${res.seeds.length}개. 정의(목표 수치·기한·범위·모집단)가 같은 목표만 직접 비교합니다. 필수 투자는 스타일마다 다릅니다.</div></div>
    <div class="tw"><table id="styles-table"><thead><tr><th>공통 목표</th><th>결과를 볼 플레이어</th><th>A 달성률</th><th>B 달성률</th><th class="num">B−A</th><th>A P50: 해금/투자 가능/투자/달성</th><th>B P50</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td>${esc(r.compare_key)}<div class="small muted">A ${esc(r.a.goal)} ${esc(r.a.name)} · B ${esc(r.b.goal)}</div></td><td>${esc(res.cohort_labels[r.cohort])}</td>
      <td class="barcell"><div class="barlabel"><b>${pct(r.a.achievement_rate)}</b><span class="small muted">${r.a.achieved}/${r.a.population}</span></div>${bar(r.a.achievement_rate)}<div class="small muted">필수: ${r.a.required_investments.map(esc).join(' AND ')}</div></td>
      <td class="barcell"><div class="barlabel"><b>${pct(r.b.achievement_rate)}</b><span class="small muted">${r.b.achieved}/${r.b.population}</span></div>${bar(r.b.achievement_rate)}<div class="small muted">필수: ${r.b.required_investments.map(esc).join(' AND ')}</div></td>
      <td class="num">${r.diff_b_minus_a > 0 ? '+' : ''}${(r.diff_b_minus_a * 100).toFixed(1)}%p</td><td class="small">${t(r.a)}</td><td class="small">${t(r.b)}</td></tr>`).join('')}</tbody></table></div>
    <h2>직접 비교하지 않는 목표</h2><ul class="small">${res.excluded.map((e) => `<li>${e.style === 'a' ? 'A' : 'B'} ${esc(e.goal)}: ${esc(e.reason)}</li>`).join('')}</ul>
    <div class="small muted">재화 장부는 스타일마다 재화가 달라 각 스타일 결과(결과 비교 → 재화 장부)에서 따로 봅니다.</div>`;
  $('#s-mode').onchange = (e) => { R.smode = e.target.value; viewStyles(); };
}

// ============================================================ 라우팅
const NAV_GROUP = { econ: 'econ', roadmap: 'roadmap', flow: 'flow', map: 'map', policy: 'policy', new: 'play', runs: 'play', results: 'play', players: 'play', review: 'play', design: 'tools', payout: 'tools', styles: 'tools' };
// 메뉴마다 「여기서 무엇을 할 수 있는지」 한 줄
const GUIDE = {
  econ: '불러온 엑셀 원본의 경제 구조를 보고, 바꿀 것을 정해 실험을 돌린 뒤 결과를 비교해요.',
  roadmap: '엑셀 원본을 올려 검증하고, 같은 파일로 시뮬레이션해 단계별 성장 목표와 실제 결과·지급·소비를 봐요. 수정은 엑셀에서 해요.',
  flow: '얼마나 자주 주고 얼마나 쓸지 정하면, 시간에 따라 남는 수량이 보여요.',
  map: '재료를 고르면 어디서 얻고 어디에 쓰는지 보여요.',
  policy: '콘텐츠를 고르면 왜 주는지·얼마를 권장하는지부터 보고, 계획 수량을 정해 검토·공유해요.',
  new: '비교할 설정을 골라요. 보상이나 비용을 바꾸고 어떤 플레이어가 성장 목표에 늦어지는지 비교해요.',
  runs: '전에 돌린 실험을 다시 열어요.',
  results: '어떤 설정에서 목표를 더 많이 달성했는지 봐요.',
  review: '실행 기록으로 성장 기준·재화·캐릭터별 기술 사용을 검토해요.',
  players: '같은 게임을 플레이 성향만 바꿔 돌렸을 때 무엇을 먼저 사고, 어디서 막히는지 비교해요.',
  design: '활동·보상·제작 비용을 표에서 찾고 수정해요.',
  payout: '같은 보상을 어디서, 언제 주는 편이 좋은지 비교해요.',
  styles: '예전에 돌린 두 게임 방식의 성장 결과를 나란히 봐요.',
};
// 현재 화면 이름(주소 #/<화면>/…). 주소가 비어 있으면 첫 화면(흐름 편집). 키보드·창 이벤트는 이것으로 자기 화면만 처리한다.
function currentPage() { return (location.hash || '#/econ').split('/')[1] || 'econ'; }

async function route() {
  const [, , a, b, c] = (location.hash || '#/econ').split('/');
  const page = currentPage();
  // 메뉴(흐름 편집 / 보상·성장 지도 / 플레이 실험 / 게임 설정과 분석): 현재 화면의 항목과 그 묶음을 표시하고 열린 묶음은 닫는다
  const group = NAV_GROUP[page] || 'econ';
  if (page !== 'econ') $$('nav.stepnav a').forEach((x) => x.classList.remove('on'));
  const gl = $('#guide'); if (gl) gl.textContent = GUIDE[page] || '';
  $$('nav a').forEach((x) => x.classList.toggle('on', x.dataset.nav === page));
  $$('nav [data-group]').forEach((x) => { x.classList.toggle('on', x.dataset.group === group); if (x.tagName === 'DETAILS') x.open = false; });
  clearTimeout(pollTimer);
  try {
    if (page === 'econ') await viewEcon(a, b);
    else if (page === 'flow') await viewFlow(a);
    else if (page === 'map') await viewMap(a, b, c);
    else if (page === 'payout') await viewPayout(a, b, c);
    else if (page === 'results') await viewResults(a ? decodeURIComponent(a) : null);
    else if (page === 'design') await viewDesign(a, b);
    else if (page === 'new') await viewNew(a, b);
    else if (page === 'runs') await viewRuns(a);
    else if (page === 'styles') await viewStyles();
    else if (page === 'players') await viewPlayers(a);
    else if (page === 'review') await viewReview(a, b);
    else if (page === 'policy') await viewPolicy(a, b);
    else if (page === 'roadmap') await viewRoadmap(a, b);
    else location.hash = '#/econ';
  } catch (e) {
    app().innerHTML = `<div class="errbox" id="route-err"><b>${esc(e.message)}</b></div>`;
  }
}
window.addEventListener('hashchange', route);
// 묶음 메뉴: 메뉴 밖을 누르면 닫는다
document.addEventListener('click', (e) => { $$('nav details.navgrp[open]').forEach((d) => { if (!d.contains(e.target)) d.open = false; }); });
window.addEventListener('DOMContentLoaded', route);   // map.js 등 뒤에 오는 스크립트를 읽은 뒤 첫 화면을 그린다

// ============================================================ 캠페인(growth-pack/3) 결과 탭
// 엔진(campaign_report.aggregate_campaign)이 낸 집계를 표로만 보여 준다. 계산하지 않는다.
const CAMP_TABS = {
  milestones: { label: '이정표', filters: ['ms', 'cyc'], render: () => campMilestones() },
  cycles: { label: '회차', filters: [], render: () => campCycles() },
  actors: { label: '액터·빌드', filters: ['actor', 'cyc'], render: () => campActors() },
  actions: { label: '액션 사용', filters: ['actor', 'cyc'], render: () => campActions() },
  horizontal: { label: '수평 경로', filters: ['cyc'], render: () => campHorizontal() },
};
const ACTION_STATUS = [['used', '실제 사용'], ['unused', '기회 있었지만 미사용'], ['not_equipped', '미장착'], ['not_learned', '미습득'], ['no_opportunity', '기회 없음(미배치 포함)'], ['not_evaluated', '평가 안 함(기회 기록 없음)']];
function buildRows(ga) {
  const ent = ga.entrants != null ? ga.entrants : ga.population;
  const eu = Object.entries(ga.equip_unmet || {});
  return `<div>빌드 준비 / 실용 빌드</div><div data-k="build">
    <div>빌드 준비(투자·습득 조건) <b data-k="build-ready">${pct(ga.build_ready_rate_entrants)}</b> <span class="muted small">(${ga.build_ready.toLocaleString()}/${ent.toLocaleString()}명 · P50 ${num(ga.build_ready_minutes.p50, 0)}분)</span></div>
    <div>실용 빌드(준비 + 장비·필수 액션·허용 변형 실제 장착, 기한 내) <b data-k="build-practical">${pct(ent ? ga.achieved / ent : null)}</b> <span class="muted small">(${ga.achieved.toLocaleString()}/${ent.toLocaleString()}명)</span></div>
    <div class="small">준비했지만 장착 요건 미충족 <b data-k="ready-not-equipped">${ga.ready_not_equipped.toLocaleString()}</b>명${eu.length ? ` <span class="muted">(${eu.slice(0, 4).map(([e, n]) => `${esc(e)} ${n}`).join(', ')})</span>` : ''} · 최초 달성 뒤 장착 해제 ${ga.unequipped_after.toLocaleString()}명${ga.unequipped_after_rate != null ? ` (${pct(ga.unequipped_after_rate)})` : ''}</div>
    <div class="small">필수 액션 실제 사용(달성자 중 기회가 기록된 ${ga.used_evaluated.toLocaleString()}명) <b data-k="build-used">${ga.used_rate == null ? '판정 안 함' : pct(ga.used_rate)}</b> <span class="muted">— 달성 판정에는 쓰지 않는 별도 지표</span></div></div>`;
}
function mismatchRows(a, m) {
  const mm = a.mismatch;
  if (!mm || !mm.slots) return m === 'fixed_activity' ? '<div>불일치 슬롯</div><div class="small muted" data-k="mismatch">없음(기준 활동이 이 후보에서 모두 재생됨)</div>' : '';
  const byc = (a.campaign && a.campaign.mismatch_by_cycle) || {};
  return `<div>불일치 슬롯</div><div data-k="mismatch"><b>${num(mm.slots_per_run, 1)}</b>슬롯/인 · 겪은 표본 ${mm.runs_affected.toLocaleString()}명 · 사유 ${Object.entries(mm.reasons).slice(0, 6).map(([r, n]) => `${esc(r)} ${n.toLocaleString()}`).join(', ')}
    ${Object.keys(byc).length ? `<div class="small">회차별(1인 평균): ${Object.entries(byc).map(([k, v]) => `${esc(k.replace('|', '회차 '))} ${num(v, 1)}`).join(', ')}</div>` : ''}
    <div class="small muted">후보에 없는 콘텐츠·잠긴 슬롯은 시각과 사유만 남기고 보상·성공·액션 기회를 건너뜁니다.</div></div>`;
}
function campOf(doc) { const m = doc.modes[0]; const a = doc.results[m][`${doc.baseline}|${doc.cohorts[0]}`]; return a && a.campaign; }
function resultTabs(doc) {
  const base = (doc.acceptance ? [['verdict', '판정']] : []).concat([['rate', '성장 달성률·원인'], ['ledger', '재화 장부']]);
  if (campOf(doc)) Object.entries(CAMP_TABS).forEach(([k, t]) => base.push([k, t.label]));
  return base.concat([['policy', '지급 내역']]);
}
function actorName(a) { const x = ((R.doc && R.doc.web.pack.actors) || {})[a]; return x ? x.name : a; }
function msName(m) { const x = (R.doc.web.pack.milestones || []).find((y) => y.id === m); return x ? `${m} ${x.name}` : m; }
function campCell(m, k) { const a = R.doc.results[m][`${k}|${R.cohort}`]; return a && a.campaign; }
function campFilters(fs) {
  const d = R.doc, c0 = campOf(d), pk = d.web.pack;
  const sel = { cyc: `<label class="f">회차<select id="r-cyc">${Object.keys(c0.cycles).map((c) => `<option value="${c}" ${c === R.cyc ? 'selected' : ''}>${c}회차</option>`).join('')}</select></label>`,
    ms: `<label class="f">이정표<select id="r-ms">${(pk.milestones || []).map((m) => `<option value="${m.id}" ${m.id === R.ms ? 'selected' : ''}>${esc(m.id)} ${esc(m.name)} (${esc((pk.regions || {})[m.region] || m.region)})</option>`).join('')}</select></label>`,
    actor: `<label class="f">액터<select id="r-actor">${Object.entries(pk.actors || {}).map(([a, x]) => `<option value="${a}" ${a === R.actor ? 'selected' : ''}>${esc(x.name)} · ${esc(x.representative)}</option>`).join('')}</select></label>` };
  return `<div class="row">${fs.map((f) => sel[f]).join('')}<span class="small muted">${esc(d.cohort_labels[R.cohort])} · 가상 액터·수치·회차 규칙(원작 사양 아님) · 전체 시작자와 그 회차 실제 진입자를 나눠 셉니다</span></div>`;
}
function modeBlocks(fn) { return shownModes().map((m) => `<h3>${MODE_LABEL[m]}</h3>${fn(m)}`).join(''); }
const rateBar = (v) => `<div class="bar" role="img" aria-label="${pct(v)}"><div class="fill" style="width:${(v || 0) * 100}%"></div></div>`;

function campMilestones() {
  const d = R.doc, cycs = Object.keys(campOf(d).cycles);
  const t1 = modeBlocks((m) => `<div class="tw"><table class="camp" data-mode="${m}" id="ms-table"><thead><tr><th>후보</th>${cycs.map((c) => `<th>${c}회차: 전체 / 진입자 · P50</th>`).join('')}</tr></thead><tbody>${d.keys.map((k) => {
    const c = campCell(m, k); if (!c) return '';
    return `<tr><td>${candLabel(k)}</td>${cycs.map((x) => { const v = (c.milestones[x] || {})[R.ms]; if (!v) return '<td class="na">-</td>'; return `<td class="barcell"><div class="barlabel"><span><b>${pct(v.rate_all)}</b> / ${pct(v.rate_entrants)}</span><span class="small muted">${num(v.minutes.p50, 0)}분</span></div>${rateBar(v.rate_all)}</td>`; }).join('')}</tr>`;
  }).join('')}</tbody></table></div>`);
  const k = R.sel || d.baseline;
  const t2 = modeBlocks((m) => { const c = campCell(m, k); if (!c) return ''; const row = c.milestones[R.cyc];
    return `<table class="camp"><thead><tr><th>이정표</th><th>구역(화면 분류)</th><th class="num">도달(전체 시작자)</th><th class="num">도달(${R.cyc}회차 진입자)</th><th class="num">회차 시작 후 P50 / P90</th></tr></thead><tbody>${(d.web.pack.milestones || []).map((ms) => { const v = row[ms.id];
      return `<tr><td>${esc(ms.id)} ${esc(ms.name)}</td><td class="small muted">${esc((d.web.pack.regions || {})[ms.region] || ms.region)}</td><td class="num">${pct(v.rate_all)}</td><td class="num">${pct(v.rate_entrants)}</td><td class="num">${num(v.minutes.p50, 0)} / ${num(v.minutes.p90, 0)}분</td></tr>`; }).join('')}</tbody></table>`; });
  return `<h2>${esc(msName(R.ms))}: 회차별 도달률</h2><div class="small muted">도달 시각은 그 회차 시작 기준 상대 분. 실제 해금·판정은 이정표 P00~P11, 네 구역은 지역·화면 분류입니다.</div>${t1}
    <h2>${R.cyc}회차 전체 이정표: ${candLabel(k)}</h2><div class="small muted">후보는 「성장 달성률」 표에서 행을 눌러 고릅니다.</div>${t2}`;
}
function campCycles() {
  const d = R.doc, cycs = Object.keys(campOf(d).cycles);
  return `<div class="small muted">진입률 = 전체 시작자 중 그 회차에 실제로 들어간 비율. 완료 자격률 = 그 회차 진입자 중 완료 조건(이정표)을 채운 비율. 다음 회차 진입 = 실제로 다음 회차를 시작한 인원(완료 자격과 다름: 관측 종료·체류 정책).</div>` +
    modeBlocks((m) => `<table class="camp" data-mode="${m}" id="cyc-table"><thead><tr><th>후보</th>${cycs.map((c) => `<th>${c}회차</th>`).join('')}</tr></thead><tbody>${d.keys.map((k) => { const c = campCell(m, k); if (!c) return '';
      return `<tr><td>${candLabel(k)}</td>${cycs.map((x) => { const v = c.cycles[x];
        return `<td class="small"><div>진입 <b>${v.entrants.toLocaleString()}</b>명 (${pct(v.entrant_rate)})</div>${rateBar(v.entrant_rate)}<div>완료 자격 ${pct(v.ready_rate_entrants)} <span class="muted">(진입자 기준)</span></div><div>다음 회차 실제 진입 ${v.next_entrants.toLocaleString()}명 (${pct(v.next_rate_all)})</div><div class="muted">시작 P50 ${num(v.start.p50, 0)}분 · 완료까지 P50 ${num(v.to_ready.p50, 0)}분</div></td>`; }).join('')}</tr>`; }).join('')}</tbody></table>`);
}
function campActors() {
  const d = R.doc, k = R.sel || d.baseline;
  const t1 = modeBlocks((m) => { const c = campCell(m, k); if (!c) return '';
    return `<table class="camp" id="actor-table"><thead><tr><th>액터</th><th>그룹</th><th class="num">해금률 · P50</th><th class="num">조작 사용</th><th class="num">동료 사용</th><th class="num">액티브 습득</th><th class="num">변형 습득</th><th class="num">무기 티어</th></tr></thead><tbody>${Object.entries(c.actors).map(([a, r]) => `<tr class="${a === R.actor ? 'sel' : ''}"><td>${esc(r.name)} <span class="small muted">${esc(r.representative)}</span></td><td class="small">${esc(r.group)}</td><td class="num">${pct(r.unlock_rate)} · ${num(r.unlock_minutes.p50, 0)}분</td><td class="num">${pct(r.control_rate)}</td><td class="num">${pct(r.companion_rate)}</td><td class="num">${num(r.actives_learned_mean, 2)}</td><td class="num">${num(r.variants_learned_mean, 2)}</td><td class="num">${num(r.weapon_tier_mean, 2)}</td></tr>`).join('')}</tbody></table>`; });
  const t2 = modeBlocks((m) => `<table class="camp" id="build-table"><thead><tr><th>후보</th><th>${R.cyc}회차 조작 액터</th><th>조작 빌드</th><th>동료</th></tr></thead><tbody>${d.keys.map((kk) => { const c = campCell(m, kk); if (!c) return ''; const h = c.horizontal_by_cycle[R.cyc];
    const dist = (o) => Object.entries(o).map(([x, n]) => `${esc(x.split('+').map(actorName).join('+'))} ${n}`).join(', ') || '-';
    return `<tr><td>${candLabel(kk)}</td><td class="small">${dist(h.control)}</td><td class="small">${Object.entries(h.control_build).map(([b, n]) => `${esc(b)} ${n}`).join(', ') || '-'}</td><td class="small">${dist(h.companions)}</td></tr>`; }).join('')}</tbody></table>`);
  return `<h2>액터별 상태: ${candLabel(k)}</h2><div class="small muted">계정 해금 권한과 액터별 기술·노드·장비·로드아웃은 따로 저장됩니다. 조작·동료 사용률 = 한 번이라도 그 역할로 배치된 표본 비율. 스킬 습득은 조작 숙련·기본 성공률을 올리지 않습니다.</div>${t1}<h2>${R.cyc}회차 액터·빌드 배치(진입자 수)</h2>${t2}`;
}
function campActions() {
  const d = R.doc, cyc = R.cyc, actor = R.actor;
  return `<div class="small muted">같은 회차·같은 역할의 1인 평균. 상태는 표본별로 하나: ${ACTION_STATUS.map(([, l]) => l).join(' > ')} 순으로 판정(그 회차 기록 기준). 동일 활동 유지 모드에서는 모든 후보가 같은 발동 기회·같은 장비를 받으므로 액션 구성 차이만 드러납니다.</div>` +
    modeBlocks((m) => { const rows = [];
      d.keys.forEach((k) => { const c = campCell(m, k); if (!c) return;
        Object.values(c.actions).filter((r) => String(r.cycle) === cyc && r.actor === actor).sort((a, b) => (a.role > b.role ? -1 : a.role < b.role ? 1 : 0) || a.kind.localeCompare(b.kind) || a.action.localeCompare(b.action)).forEach((r) => rows.push([k, r])); });
      if (!rows.length) return `<div class="muted small">이 회차에 ${esc(actorName(actor))}의 액션 기록이 없습니다(배치되지 않음).</div>`;
      return `<div class="tw"><table class="camp" data-mode="${m}" id="action-table"><thead><tr><th>후보</th><th>역할</th><th>액션</th><th class="num">기회</th><th class="num">사용</th><th class="num">성공</th>${ACTION_STATUS.map(([, l]) => `<th class="num">${l}</th>`).join('')}</tr></thead><tbody>${rows.map(([k, r]) => {
        const mn = r.mean || {}; const tot = Object.values(r.status).reduce((a, b) => a + b, 0) || 1;
        return `<tr><td class="small">${esc(k)}</td><td class="small">${r.role === 'player' ? '조작' : '동료'}</td><td>${esc(r.name)} <span class="tag">${{ signature: '대표', variant: '변형', active: '액티브' }[r.kind]}</span></td><td class="num">${num(mn.opp || 0)}</td><td class="num">${num(mn.used || 0)}</td><td class="num">${num(mn.success || 0)}</td>${ACTION_STATUS.map(([s]) => `<td class="num ${s === 'used' && r.status[s] ? 'hl' : ''}">${r.status[s] ? `${r.status[s].toLocaleString()} <span class="small muted">(${pct(r.status[s] / tot, 0)})</span>` : '<span class="muted">0</span>'}</td>`).join('')}</tr>`; }).join('')}</tbody></table></div>`; });
}
function campHorizontal() {
  const d = R.doc, cyc = R.cyc;
  return `<div class="small muted">수평 성장(액터·동료·빌드·탐색·보급·도전 경로) 선택. 주 진행(스토리·이정표·회차 완료)은 수평 성장 완성이나 특정 액터 육성을 요구하지 않습니다.</div>` +
    modeBlocks((m) => { const c0 = campCell(m, d.baseline); if (!c0) return '';
      const opt = Object.keys(c0.optional_names);
      return `<div class="tw"><table class="camp" id="horiz-table"><thead><tr><th>후보</th>${opt.map((o) => `<th class="num">${esc(c0.optional_names[o])}</th>`).join('')}<th>아이템 획득(전체)</th></tr></thead><tbody>${d.keys.map((k) => { const c = campCell(m, k); if (!c) return '';
        return `<tr><td>${candLabel(k)}</td>${opt.map((o) => { const v = ((c.optional_clears || {})[cyc] || {})[o]; return v ? `<td class="num">${pct(v.rate_entrants)}</td>` : `<td class="num na" title="이 후보(미도입 참조 등)에는 없는 콘텐츠">${NA}</td>`; }).join('')}<td class="small">${Object.entries(c.items).map(([i, v]) => `${esc(i)} ${pct(v.rate, 0)}`).join(', ')}</td></tr>`; }).join('')}</tbody></table></div>
        <div class="small muted">${cyc}회차 진입자 기준 클리어율.</div>`; });
}
