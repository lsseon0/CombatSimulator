// 성장·보상 분석 UI. 화면 표시와 입력 편집만 한다. 검증·실행·판정·지급표는 모두 서버(Python 엔진) API.
'use strict';

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pct = (v, d = 1) => (v == null ? '-' : (v * 100).toFixed(d) + '%');
const num = (v, d = 1) => (v == null ? '-' : Number.isInteger(v) ? String(v) : Number(v).toFixed(d));
const clone = (o) => JSON.parse(JSON.stringify(o));
const app = () => $('#app');

const MODE_LABEL = { fixed_activity: '동일 활동 유지', linked: '경로 선택 허용' };
const MODE_SUB = {
  fixed_activity: '고정 활동: 기준안의 활동 기록(콘텐츠·성공·시간)을 그대로 두고 후보의 비용·지급만 적용',
  linked: '연결: 후보 규칙으로 해금·콘텐츠 선택·투자를 다시 실행(플레이어가 경로를 바꿀 수 있음)',
};
const STATUS_LABEL = { achieved: '달성', prereq_locked: '선행 미해금', material_short: '재료 부족', withheld: '투자 보류', stat_short: '목표 수치 부족', censored: '관측 중단', cycle_not_entered: '그 회차 미진입' };
const VERDICT = { pass: ['합격', '✓'], fail: ['탈락', '✕'], hold: ['판정 유보', '?'] };
const RUN_STATUS = { queued: '대기', running: '실행 중', done: '완료', failed: '실패' };
const WHEN_LABEL = { success: '반복(성공마다)', first_success: '최초 성공', success_count_after: '조건부 1회' };

function toast(msg) {
  const t = $('#toast'); t.textContent = msg; t.classList.add('on');
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove('on'), 2500);
}

async function api(method, url, body) {
  const r = await fetch(url, { method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined });
  const ct = r.headers.get('Content-Type') || '';
  const data = ct.includes('json') ? await r.json() : await r.text();
  if (!r.ok) { const e = new Error((data && data.error) || r.statusText); e.data = data; e.status = r.status; throw e; }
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

let STUDIES = null;
async function studies() { if (!STUDIES) STUDIES = await api('GET', '/api/studies'); return STUDIES; }
const studyPacks = {};
async function studyPack(sid) { if (!studyPacks[sid]) studyPacks[sid] = await api('GET', `/api/studies/${sid}`); return studyPacks[sid]; }

// ============================================================ 결과 비교
const R = { rid: null, doc: null, cohort: null, goal: null, view: 'both', sel: null, tab: 'rate', cur: null, polCand: null, polRows: null, cyc: '1', ms: null, actor: null };
const docCache = {};

async function viewResults(rid) {
  const list = await api('GET', '/api/results');
  rid = rid || R.rid || (list.find((x) => x.id === 'example:campaign') ? 'example:campaign' : 'example:t3');
  if (!docCache[rid]) docCache[rid] = await api('GET', `/api/results/${rid}`);
  const doc = docCache[rid];
  if (R.rid !== rid) {
    Object.assign(R, { rid, doc, sel: doc.keys.find((k) => k !== doc.baseline && k !== '@reference') || doc.baseline, polRows: null, polCand: null });
    R.cohort = doc.cohorts.includes(R.cohort) ? R.cohort : doc.cohorts[0];
    R.goal = doc.goals.includes(R.goal) ? R.goal : doc.goals[doc.goals.length - 1];
    R.cur = (doc.spec.focus_currencies || [])[0] || Object.keys(doc.currency_names)[0];
    const c0 = campOf(doc);
    if (c0) {
      R.cyc = Object.keys(c0.cycles).includes(R.cyc) ? R.cyc : '1';
      R.ms = (doc.web.pack.milestones || []).some((m) => m.id === R.ms) ? R.ms : (doc.web.pack.milestones || [{}])[0].id;
      R.actor = (doc.web.pack.actors || {})[R.actor] ? R.actor : c0.eval_actor;
    } else if (['milestones', 'cycles', 'actors', 'actions', 'horizontal'].includes(R.tab)) R.tab = 'rate';
  }
  R.doc = doc;
  const acc = doc.acceptance;
  const w = doc.web;
  const opts = list.map((x) => `<option value="${esc(x.id)}" ${x.id === rid ? 'selected' : ''}>${esc(x.kind === 'example' ? x.title : `실행 ${x.id.slice(4)} · ${x.title} (${x.created})`)}</option>`).join('');
  app().innerHTML = `
    <div class="row"><h1>결과 비교</h1>
      <label class="f">결과<select id="r-src">${opts}</select></label>
      <button id="r-camp">캠페인(기본)</button><button id="r-t3" title="이전 결과 재현용">T3 예시</button><button id="r-t1" title="이전 결과 재현용">T1 예시</button></div>
    <div class="card">
      <div><b>${esc(doc.spec.label || doc.spec.id)}</b> ${purposeBadge(w.purpose)}</div>
      <div class="small muted">후보·코호트별 ${w.samples_per_cell.toLocaleString()}명(${doc.runs_per_seed}명 × 시드 ${doc.seeds.length}개: ${doc.seeds.join(', ')}) · 실행 모드 ${doc.modes.map((m) => MODE_LABEL[m]).join(', ')} · 실행 코호트 ${doc.cohorts.map((c) => doc.cohort_labels[c]).join(', ')} · 실험 종류 ${esc(doc.experiment_type)} · 관측 누적 ${doc.horizon}분</div>
      ${w.purpose.kind === 'quick' ? '<div class="warn">빠른 확인용 표본입니다. 수치는 참고용이며 대표 판정은 대표 표본(1,000명 × 시드 3개, 전체 코호트·모드)으로 다시 실행하세요.</div>' : ''}
      ${acc ? `<div style="margin-top:6px"><b>엔진 판정(허용 기준 ${esc(acc.id)})</b>: 합격 ${acc.passed.length ? acc.passed.map(esc).join(', ') : '없음'} · 판정 유보 ${acc.held && acc.held.length ? acc.held.map(esc).join(', ') : '없음'}
        ${acc.complete === false ? '<div class="warn" id="r-incomplete"><b>요구한 검사를 모두 실행하지 않았습니다.</b> 누락된 모드·코호트가 있어 합격을 표시하지 않습니다. 후보를 눌러 「못 한 검사」를 확인하세요.</div>' : ''}
        <div class="small muted">판정 배지는 엔진이 허용 기준의 모든 요구 모드·코호트로 낸 결과를 그대로 보여 줍니다. 아래 코호트·목표·모드 필터로 다시 판정하지 않습니다.</div></div>` : '<div class="muted">허용 기준 없음</div>'}
    </div>
    ${packCard(w.pack)}
    <div class="row">
      <label class="f">코호트<select id="r-co">${doc.cohorts.map((c) => `<option value="${c}" ${c === R.cohort ? 'selected' : ''}>${esc(doc.cohort_labels[c])}</option>`).join('')}</select></label>
      <label class="f">성장 목표<select id="r-goal">${doc.goals.map((g) => `<option value="${g}" ${g === R.goal ? 'selected' : ''}>${g} ${esc(doc.goal_labels[g])}${(w.goal_defs || {})[g] && w.goal_defs[g].compare_key ? ' ⇄' : ''}</option>`).join('')}</select></label>
      <label class="f">활동 모드<select id="r-view">
        ${doc.modes.length > 1 ? `<option value="both" ${R.view === 'both' ? 'selected' : ''}>나란히: 동일 활동 유지 | 경로 선택 허용</option>` : ''}
        ${doc.modes.map((m) => `<option value="${m}" ${R.view === m ? 'selected' : ''}>${MODE_LABEL[m]}</option>`).join('')}</select></label>
    </div>
    <div class="tabs">${resultTabs(doc).map(([k, l]) => `<button data-tab="${k}" class="${R.tab === k ? 'on' : ''}">${l}</button>`).join('')}</div>
    <div id="r-body"></div>`;
  $('#r-src').onchange = (e) => { location.hash = `#/results/${e.target.value}`; };
  $('#r-t3').onclick = () => { location.hash = '#/results/example:t3'; };
  $('#r-camp').onclick = () => { location.hash = '#/results/example:campaign'; };
  $('#r-t1').onclick = () => { location.hash = '#/results/example:t1'; };
  $('#r-co').onchange = (e) => { R.cohort = e.target.value; renderResultBody(); };
  $('#r-goal').onchange = (e) => { R.goal = e.target.value; renderResultBody(); };
  $('#r-view').onchange = (e) => { R.view = e.target.value; renderResultBody(); };
  $$('.tabs button').forEach((b) => (b.onclick = () => { R.tab = b.dataset.tab; $$('.tabs button').forEach((x) => x.classList.toggle('on', x === b)); renderResultBody(); }));
  if (!doc.modes.includes(R.view) && R.view !== 'both') R.view = doc.modes.length > 1 ? 'both' : doc.modes[0];
  if (R.view === 'both' && doc.modes.length < 2) R.view = doc.modes[0];
  renderResultBody();
}

function shownModes() { const d = R.doc; return R.view === 'both' ? ['fixed_activity', 'linked'].filter((m) => d.modes.includes(m)) : [R.view]; }
function candLabel(k) {
  const d = R.doc;
  return `${esc(k)} <span class="muted">${esc(d.labels[k])}</span>${k === d.baseline ? '<span class="tag">기준안</span>' : ''}${k === '@reference' ? '<span class="tag">참조(신규 성장 미도입)</span>' : ''}`;
}

function renderResultBody() {
  const el = $('#r-body');
  if (R.tab === 'rate') el.innerHTML = rateTab();
  else if (R.tab === 'ledger') el.innerHTML = (campOf(R.doc) ? campLedger() : '') + ledgerTab();
  else if (CAMP_TABS[R.tab]) el.innerHTML = campFilters(CAMP_TABS[R.tab].filters) + CAMP_TABS[R.tab].render();
  else { policyTab(el); return; }
  [['#r-cyc', 'cyc'], ['#r-ms', 'ms'], ['#r-actor', 'actor']].forEach(([id, k]) => { const x = $(id, el); if (x) x.onchange = (e) => { R[k] = e.target.value; renderResultBody(); }; });
  $$('tr[data-cand]', el).forEach((tr) => (tr.onclick = () => { R.sel = tr.dataset.cand; renderResultBody(); }));
  const cs = $('#r-cur'); if (cs) cs.onchange = (e) => { R.cur = e.target.value; renderResultBody(); };
}

function rateTab() {
  const d = R.doc, modes = shownModes(), co = R.cohort, g = R.goal;
  const acc = d.acceptance;
  const rows = d.keys.map((k) => {
    const cells = modes.map((m) => {
      const a = d.results[m][`${k}|${co}`];
      const ga = a && a.goals[g];
      if (!ga) return '<td class="barcell muted small">이 후보에 없는 목표</td>';
      const lo = ga.achievement_rate, cz = ga.status.censored || 0, hi = lo + cz / ga.population;
      const dv = (d.deltas[`${m}|${k}|${co}`] || {})[g];
      const delta = dv && dv.vs_baseline != null && k !== d.baseline ? ` <span class="muted small">(${dv.vs_baseline >= 0 ? '+' : ''}${(dv.vs_baseline * 100).toFixed(1)}%p)</span>` : '';
      const ent = ga.entrants != null ? `<div class="small" data-k="entrants">${ga.cycle}회차 실제 진입자 기준 <b>${pct(ga.achievement_rate_entrants)}</b> <span class="muted">(${ga.achieved.toLocaleString()}/${ga.entrants.toLocaleString()}명 · 진입률 ${pct(ga.entrant_rate)})</span></div>` : '';
      return `<td class="barcell" data-mode="${m}" data-rate="${lo}"><div class="barlabel"><span><b>${pct(lo)}</b>${cz ? `~${pct(hi)}` : ''}${delta}</span><span class="muted small">${ga.achieved.toLocaleString()}/${ga.population.toLocaleString()}명(전체 시작)</span></div>
        <div class="bar" role="img" aria-label="${pct(lo)}"><div class="fill" style="width:${lo * 100}%"></div>${cz ? `<div class="range" style="left:${lo * 100}%;width:${(hi - lo) * 100}%"></div>` : ''}</div>${ent}</td>`;
    }).join('');
    const v = acc && acc.candidates[k] ? acc.candidates[k] : null;
    return `<tr class="click ${k === R.sel ? 'sel' : ''}" data-cand="${esc(k)}"><td>${candLabel(k)}</td><td>${k === '@reference' ? '<span class="muted small">-</span>' : verdictBadge(v && v.verdict)}${v ? `<div class="small muted">검사 ${v.evaluated}/${v.required}건</div>` : ''}</td>${cells}</tr>`;
  }).join('');
  return `
    <div class="legend"><span><span class="sw" style="background:var(--bar)"></span>기한 내 성장 달성률(달성 인원 / 배정 전체)</span>
      <span><span class="sw" style="background:var(--bar-range)"></span>관측 중단 표본(달성 여부 불명)</span>
      <span>목표 ${esc(g)} ${esc(d.goal_labels[g])} · ${esc(d.cohort_labels[co])}</span></div>
    <table id="rate-table"><thead><tr><th>후보</th><th>엔진 판정(전체)</th>${modes.map((m) => `<th title="${esc(MODE_SUB[m])}">${MODE_LABEL[m]}<div class="axis"><span>0%</span><span>50%</span><span>100%</span></div></th>`).join('')}</tr></thead><tbody>${rows}</tbody></table>
    <div class="small muted">${modes.map((m) => `${MODE_LABEL[m]} — ${MODE_SUB[m]}`).join('<br>')}</div>
    ${detailPanel()}`;
}

function detailPanel() {
  const d = R.doc, k = R.sel, co = R.cohort, g = R.goal;
  if (!k) return '';
  const cards = shownModes().map((m) => {
    const a = d.results[m][`${k}|${co}`];
    const ga = a && a.goals[g];
    if (!ga) return `<div class="card"><h3>${MODE_LABEL[m]}</h3><div class="muted">이 후보에 없는 목표</div></div>`;
    const st = ga.status;
    const fails = Object.entries(st).filter(([s, n]) => n && s !== 'achieved' && s !== 'censored');
    const t = ga.times.achieved;
    const boss = Object.values(a.auxiliary_first_clear || {}).filter((x) => x.kind === 'boss');
    return `<div class="card" data-detail-mode="${m}"><h3>${MODE_LABEL[m]} <span class="small muted">${esc(d.cohort_labels[co])} · ${g} ${esc(ga.name)}</span></h3>
      <div class="kv">
        <div>기한 내 성장 달성률</div><div><b>${pct(ga.achievement_rate)}</b> (달성 <b data-k="achieved">${ga.achieved.toLocaleString()}</b>명 / 분모 <b data-k="population">${ga.population.toLocaleString()}</b>명)</div>
        <div>기한</div><div>${ga.deadline.unit === 'play_minutes' ? `누적 ${ga.deadline.value}분` : ga.deadline.unit === 'cycle_minutes' ? `${ga.cycle}회차 시작 후 ${ga.deadline.value}분` : `${ga.deadline.value}세션`}까지(경계 포함)</div>
        ${ga.entrants != null ? `<div>회차 진입</div><div data-k="entrants-detail">전체 시작 ${ga.population.toLocaleString()}명 중 ${ga.cycle}회차 실제 진입 <b>${ga.entrants.toLocaleString()}</b>명(${pct(ga.entrant_rate)}) · 진입자 기준 달성률 <b>${pct(ga.achievement_rate_entrants)}</b>${ga.actor ? ` · 평가 액터 ${esc(actorName(ga.actor))}` : ''}</div>` : ''}
        ${ga.build_ready != null ? buildRows(ga) : ''}
        ${mismatchRows(a, m)}
        <div>투자 가능률</div><div data-k="investable_rate">${pct(ga.investable_rate)} (${ga.investable.toLocaleString()}명)</div>
        <div>목표 정의</div><div class="small">${esc(targetText(ga.target))} · 필수 투자 ${ga.required_investments.map(esc).join(' AND ')}</div>
        <div>단계 기록(기한 안 P50)</div><div data-k="stages" class="small">${['unlock', 'investable', 'invested', 'achieved'].map((k) => `${STAGE_LABEL[k]} ${num(ga.times[k].p50, 0)}분 <span class="muted">(${pct(ga.times[k].rate, 0)})</span>`).join(' → ')}</div>
        <div>달성자 달성 시각</div><div data-k="p50p90">P50 ${num(t.p50, 0)}분 / P90 ${num(t.p90, 0)}분 (n=${t.n})</div>
        <div>미달 사유</div><div>${fails.length ? fails.map(([s, n]) => `${STATUS_LABEL[s]} ${n.toLocaleString()}명`).join(' · ') : '없음'}
          ${Object.keys(ga.first_incomplete || {}).length ? `<div class="small muted">첫 미완료 투자: ${Object.entries(ga.first_incomplete).map(([i, n]) => `${esc(i)} ${n}명`).join(', ')}</div>` : ''}
          ${Object.keys(ga.prereq_blocked_by || {}).length ? `<div class="small" data-k="blocked">해금이 막힌 이유(기한 시점 미충족 조건): ${Object.entries(ga.prereq_blocked_by).map(([i, n]) => `<b>${esc(i)}</b> ${n}명`).join(', ')}</div>` : ''}</div>
        <div>관측 중단</div><div>${(st.censored || 0).toLocaleString()}명${Object.keys(ga.censored_by_reason || {}).length ? ' (' + Object.entries(ga.censored_by_reason).map(([r, n]) => `${STATUS_LABEL[r] || esc(r)} ${n}`).join(', ') + ')' : ''} <span class="small muted">미달과 따로 셉니다</span></div>
        <div class="small">보조 정보</div><div class="small muted">보스 첫 성공 비율(이 목표 기한까지, 판정에 쓰지 않음): ${boss.map((b) => `${esc(b.name)} ${pct(b['by_' + g])}`).join(' · ') || '-'}</div>
        ${a.records ? recordsRows(a.records) : ''}
      </div></div>`;
  }).join('');
  const acc = d.acceptance && d.acceptance.candidates[k];
  let accHtml = '';
  if (acc) {
    const fmt = (c) => {
      if (!c.range) return '측정 불가';
      const [lo, hi] = c.range; const isPct = ['achievement_rate', 'time_share', 'top_time_share', 'shortage_rate'].includes(c.metric) || c.metric.startsWith('achievement_delta');
      const f = (v) => (isPct ? (v * 100).toFixed(1) + (c.metric.startsWith('achievement_delta') ? '%p' : '%') : num(v));
      return Math.abs(hi - lo) < 1e-12 ? f(lo) : `${f(lo)} ~ ${f(hi)}`;
    };
    const stateLabel = { ok: '기준 안', fail: '기준 밖', straddle: '범위가 기준을 가로지름', unmeasurable: '측정 불가' };
    const rules = Object.fromEntries((d.acceptance.rules || []).map((r) => [r.id, r]));
    const bad = acc.checks.filter((c) => c.state !== 'ok');
    const miss = {};
    acc.missing.forEach((m) => { (miss[m.why] = miss[m.why] || new Set()).add(m.rule); });
    accHtml = `<div class="card" id="acc-detail"><h3>엔진 판정: ${esc(k)} ${verdictBadge(acc.verdict)} <span class="small muted">검사 ${acc.evaluated}/${acc.required}건, 기준 안 ${acc.checks.filter((c) => c.state === 'ok').length}건</span></h3>
      ${bad.length ? `<table><thead><tr><th>규칙</th><th>모드</th><th>코호트</th><th class="num">값</th><th>상태</th><th>기준</th></tr></thead><tbody>${bad.map((c) => `<tr><td>${esc(c.rule)}</td><td>${MODE_LABEL[c.mode] || c.mode}</td><td>${esc(d.cohort_labels[c.cohort] || c.cohort)}</td><td class="num">${fmt(c)}</td><td>${stateLabel[c.state]}</td><td class="small muted">${esc((rules[c.rule] || {}).label || '')}</td></tr>`).join('')}</tbody></table>` : '<div class="small muted">기준 밖·유보인 검사 없음</div>'}
      ${Object.keys(miss).length ? `<div class="warn" data-missing><b>못 한 검사</b><ul>${Object.entries(miss).map(([w, rs]) => `<li>${esc(w)} → ${[...rs].map(esc).join(', ')}</li>`).join('')}</ul></div>` : ''}</div>`;
  }
  return `<h2>후보 상세: ${candLabel(k)}</h2><div class="grid2">${cards}</div>${accHtml}`;
}

function ledgerTab() {
  const d = R.doc, co = R.cohort, cur = R.cur;
  const q = (x) => `${num(x.mean, 2)} <span class="muted small">(${num(x.p10, 0)}/${num(x.p50, 0)}/${num(x.p90, 0)})</span>`;
  const tables = shownModes().map((m) => {
    const rows = d.keys.map((k) => {
      const cs = (d.results[m][`${k}|${co}`] || {}).currency_stats?.[cur];
      if (!cs) return `<tr><td>${candLabel(k)}</td><td colspan="${5 + d.goals.length}" class="muted small">이 후보에 없는 재화</td></tr>`;
      const sg = d.goals.map((g) => {
        const b = cs.short_by_goal[g];
        if (!b) return '<td class="num muted">-</td>';
        return `<td class="num" data-goal="${g}">${b.count ? `<b>${b.count.toLocaleString()}</b>명 <span class="small muted">(평균 ${num(b.amount.mean, 2)}개)</span>` : '0'}${b.censored_unconfirmed ? `<div class="small muted">미확정 ${b.censored_unconfirmed}</div>` : ''}</td>`;
      }).join('');
      return `<tr><td>${candLabel(k)}</td><td class="num">${num(cs.opening.mean, 1)}</td><td class="num">${q(cs.inflow)}</td><td class="num">${q(cs.spend)}</td><td class="num">${q(cs.end)}</td>${sg}<td class="num">${cs.short_unique_count.toLocaleString()}</td></tr>`;
    }).join('');
    const dl = (g) => { const x = d.results[m][`${d.baseline}|${co}`].goals[g]; return x ? (x.deadline.unit === 'play_minutes' ? `≤${x.deadline.value}분` : `≤${x.deadline.value}회차`) : ''; };
    return `<h3>${MODE_LABEL[m]}</h3><table class="ledger" data-mode="${m}"><thead><tr><th>후보</th><th class="num">기초(이월)</th><th class="num">유입 평균 (P10/P50/P90)</th><th class="num">지출</th><th class="num">기말</th>${d.goals.map((g) => `<th class="num">${g} 기한 ${dl(g)} 확정 부족</th>`).join('')}<th class="num">고유 부족 인원</th></tr></thead><tbody>${rows}</tbody></table>`;
  }).join('');
  return `<div class="row"><label class="f">재화(하나씩 봅니다)<select id="r-cur">${Object.entries(d.currency_names).map(([c, n]) => `<option value="${c}" ${c === cur ? 'selected' : ''}>${esc(c)} ${esc(n)}</option>`).join('')}</select></label>
    <span class="small muted">${esc(d.cohort_labels[co])} · 1인 기준 · 기말 = 관측 끝(${d.horizon}분). 부족 = 각 목표 기한 시점 잔액이 첫 미완료 투자 비용에 모자란 확정 인원(관측 중단은 미확정). 서로 다른 재화·기한은 합산하지 않습니다.</span></div>${tables}`;
}

async function policyTab(el) {
  const d = R.doc;
  const cand = R.polCand || d.keys.find((k) => k !== d.baseline && k !== '@reference') || d.baseline;
  R.polCand = cand;
  el.innerHTML = `<div class="row"><label class="f">후보<select id="pol-cand">${d.keys.filter((k) => k !== '@reference').map((k) => `<option value="${esc(k)}" ${k === cand ? 'selected' : ''}>${esc(k)} ${esc(d.labels[k])}</option>`).join('')}</select></label>
    <a id="pol-dl" class="small" href="/api/results/${R.rid}/policy?cand=${encodeURIComponent(cand)}&format=csv" download>CSV 내려받기</a>
    <label class="small"><input type="checkbox" id="pol-only"> 변경된 행만</label>
    <span class="small muted">기준안(${esc(d.baseline)}) 대비. 귀속·상한·리셋은 엔진 미지원.</span></div><div id="pol-body" class="muted">불러오는 중…</div>`;
  $('#pol-cand').onchange = (e) => { R.polCand = e.target.value; policyTab(el); };
  const res = await api('GET', `/api/results/${R.rid}/policy?cand=${encodeURIComponent(cand)}`);
  const draw = () => { $('#pol-body').innerHTML = policyTable(res.columns, res.rows, $('#pol-only').checked); };
  $('#pol-only').onchange = draw; draw();
}

function policyTable(columns, rows, onlyChanged) {
  const rs = onlyChanged ? rows.filter((r) => r.change) : rows;
  return `<table class="policy"><thead><tr>${columns.map(([, l]) => `<th>${esc(l)}</th>`).join('')}</tr></thead><tbody>${rs.map((r) => `<tr>${columns.map(([k]) => `<td class="${k === 'change' && r.change ? 'chg' : ''}">${esc(r[k])}</td>`).join('')}</tr>`).join('')}</tbody></table>${rs.length ? '' : '<div class="muted">변경된 행이 없습니다</div>'}`;
}

// ============================================================ 성장 설계·지급 정책
const D = { sid: null, draftId: null, base: null, cand: null, name: '', val: null, timer: null, pol: null };

function getPath(o, path) { return path.split('.').reduce((x, k) => (x == null ? undefined : x[k]), o); }
function setPath(o, path, v) {
  const ks = path.split('.'); let x = o;
  for (const k of ks.slice(0, -1)) { if (x[k] == null) x[k] = /^\d+$/.test(k) ? [] : {}; x = x[k]; }
  const last = ks[ks.length - 1];
  if (v === undefined) delete x[last]; else x[last] = v;
}

async function viewDesign(sid, draftId) {
  const ss = await studies();
  sid = sid || D.sid || ss[0].id;
  const sp = await studyPack(sid);
  if (D.sid !== sid || D.draftId !== (draftId || null) || !D.cand) {
    D.sid = sid; D.draftId = draftId || null; D.base = sp.pack; D.val = null; D.pol = null;
    if (draftId) { const dr = await api('GET', `/api/drafts/${draftId}`); D.cand = dr.pack; D.name = dr.name; }
    else { D.cand = clone(sp.pack); D.name = ''; }
  }
  const drafts = await api('GET', `/api/drafts?study=${sid}`);
  app().innerHTML = `
    <div class="row"><h1>성장 설계·재화·지급 정책</h1>
      <label class="f">비교 기준<select id="d-study">${ss.map((s) => `<option value="${s.id}" ${s.id === sid ? 'selected' : ''}>${esc(s.label)}</option>`).join('')}</select></label>
      <label class="f">후보 초안<select id="d-draft"><option value="">기준안 복제(새 초안)</option>${drafts.map((x) => `<option value="${x.id}" ${x.id === D.draftId ? 'selected' : ''}>${esc(x.name)} (${x.updated})</option>`).join('')}</select></label>
      <label class="f">초안 이름<input type="text" id="d-name" value="${esc(D.name)}" placeholder="예: 휘장 4"></label>
      <button class="primary" id="d-save">후보 초안 저장</button>
      ${D.draftId ? '<button id="d-del">초안 삭제</button>' : ''}
      <button id="d-reset">기준안으로 되돌리기</button></div>
    <div class="small muted">왼쪽은 기준안(${esc(sp.baseline)} ${esc(sp.baseline_label || '')}, 수정 불가), 오른쪽은 후보안입니다. 기준 팩 파일은 바뀌지 않고, 후보는 기준안 대비 변경분(초안)으로 저장됩니다. 입력할 때마다 엔진이 검증합니다.</div>
    ${packCard(sp.pack_info)}
    <div id="d-val"></div>
    <div class="tabs">${[['design', '성장 설계'], ['policy', '지급 정책표']].map(([k, l]) => `<button data-dtab="${k}" class="${(D.tab || 'design') === k ? 'on' : ''}">${l}</button>`).join('')}</div>
    <div id="d-body"></div>`;
  $('#d-study').onchange = (e) => { D.cand = null; location.hash = `#/design/${e.target.value}`; };
  $('#d-draft').onchange = (e) => { D.cand = null; location.hash = `#/design/${sid}${e.target.value ? '/' + e.target.value : ''}`; };
  $('#d-name').oninput = (e) => { D.name = e.target.value; };
  $('#d-reset').onclick = () => { D.cand = clone(D.base); renderDesignBody(); validateSoon(); };
  $('#d-save').onclick = saveDraft;
  if ($('#d-del')) $('#d-del').onclick = async () => { await api('DELETE', `/api/drafts/${D.draftId}`); D.cand = null; toast('초안을 삭제했습니다'); location.hash = `#/design/${sid}`; };
  $$('[data-dtab]').forEach((b) => (b.onclick = () => { D.tab = b.dataset.dtab; $$('[data-dtab]').forEach((x) => x.classList.toggle('on', x === b)); renderDesignBody(); }));
  renderDesignBody();
  validateNow();
}

async function saveDraft() {
  if (!D.name.trim()) { toast('초안 이름을 입력하세요'); $('#d-name').focus(); return; }
  const r = await api('POST', '/api/drafts', { study: D.sid, name: D.name.trim(), pack: D.cand, id: D.draftId || undefined });
  D.val = r.validation; showValidation();
  toast(r.validation.ok ? '초안을 저장했습니다' : '초안을 저장했습니다(검증 오류가 있어 실행에는 쓸 수 없습니다)');
  if (D.draftId !== r.id) { D.draftId = r.id; location.hash = `#/design/${D.sid}/${r.id}`; }
}

function curOpts(pack, sel, exclude = []) {
  return Object.entries(pack.currencies).filter(([c]) => !exclude.includes(c)).map(([c, x]) => `<option value="${c}" ${c === sel ? 'selected' : ''}>${esc(c)} ${esc(x.name)}</option>`).join('');
}
function inp(path, v, type = 'number', extra = '') {
  const bv = getPath(D.base, path);
  const changed = JSON.stringify(bv) !== JSON.stringify(v);
  return `<input type="${type}" data-path="${esc(path)}" value="${esc(v ?? '')}" class="${changed ? 'chg' : ''}" ${type === 'number' ? 'min="0" step="1"' : ''} ${extra}>`;
}
const costText = (cost) => Object.entries(cost || {}).map(([c, n]) => `${esc(c)} ${n}`).join(', ') || '-';
const effText = (p, effs) => (effs || []).map((e) => `${esc(p.stats[e.stat]?.name || e.stat)}(${esc(p.stats[e.stat]?.lines?.[e.line] || e.line)}) +${e.value}${e.gear ? ` @${esc(p.gear?.[e.gear]?.name || e.gear)}` : ''}`).join(', ') || '-';
const grantText = (r, cur) => ('sequence' in r ? `${r.sequence.map((g) => g[cur] || 0).join('·')}, 이후 ${(r.then || {})[cur] || 0}` : (r.grant || {})[cur]);
function condOne(p, c) {
  switch (c.type) {
    case 'cleared': return `${p.contents[c.content]?.name || c.content} 클리어`;
    case 'invested': return `${p.investments[c.investment]?.name || c.investment} 완료`;
    case 'item': return `${p.items?.[c.item]?.name || c.item}`;
    case 'level': return `${p.levels?.name || '레벨'} ${c.min}`;
    case 'any': return `(${c.of.map((x) => condOne(p, x)).join(' 또는 ')})`;
    case 'gear': return `장비 ${p.gear?.[c.gear]?.name || c.gear} 보유`;
    case 'item_level': return `${p.slots?.[c.slot]?.name || c.slot} 아이템 레벨 ${c.min}`;
    default: return `${p.currencies[c.currency]?.name || c.currency} ${c.type === 'earned' ? '누적' : '보유'} ${c.min}`;
  }
}
function condText(p, cs) { return (cs || []).map((c) => condOne(p, c)).join(' AND '); }

function renderDesignBody() {
  const el = $('#d-body');
  if ((D.tab || 'design') === 'policy') { designPolicy(el); return; }
  const b = D.base, c = D.cand;
  const curIds = [...new Set([...Object.keys(b.currencies), ...Object.keys(c.currencies)])];
  const invIds = [...new Set([...Object.keys(b.investments), ...Object.keys(c.investments)])];
  const ruleIds = [...new Set([...Object.keys(b.reward_rules), ...Object.keys(c.reward_rules)])];
  const claimIds = [...new Set([...Object.keys(b.claims || {}), ...Object.keys(c.claims || {})])];
  const plans = Object.keys(b.reward_plans);
  const stats = Object.entries(c.stats).flatMap(([s, x]) => Object.entries(x.lines).map(([l, ln]) => [`${s}|${l}`, `${x.name}·${ln}`]));
  el.innerHTML = `
  <h2>재화</h2>
  <table><thead><tr><th>재화 ID</th><th>기준안</th><th>후보안 이름</th><th>지출 가능</th><th></th></tr></thead><tbody>
  ${curIds.map((id) => { const bx = b.currencies[id], cx = c.currencies[id]; return `<tr class="${!bx ? 'newrow' : ''} ${!cx ? 'deleted' : ''}"><td>${esc(id)}</td><td>${bx ? esc(bx.name) + (bx.spendable === false ? ' <span class="tag">지출 불가</span>' : '') : '<span class="muted">-</span>'}</td>
    <td>${cx ? inp(`currencies.${id}.name`, cx.name, 'text') : '<span class="muted">삭제됨</span>'}</td><td>${cx ? (cx.spendable === false ? '아니오' : '예') : ''}</td>
    <td>${!bx && cx ? `<button class="link" data-act="del-cur" data-id="${esc(id)}">삭제</button>` : ''}</td></tr>`; }).join('')}
  </tbody></table>
  <div class="card row"><b>신규 재화 등록</b>
    <label class="f">재화 ID<input type="text" id="nc-id" placeholder="예: gem" pattern="[a-z][a-z0-9_]*"></label>
    <label class="f">이름<input type="text" id="nc-name" placeholder="예: 보석"></label>
    <label class="f">담당·용도(선택)<input type="text" id="nc-role" placeholder="예: G3 · 신규 재화"></label>
    <label class="small"><input type="checkbox" id="nc-spend" checked> 지출 가능</label>
    <button data-act="add-cur">재화 추가</button></div>

  <h2>투자(비용·효과)</h2>
  <table id="inv-table"><thead><tr><th>투자</th><th>선행</th><th>기준안 비용</th><th>후보안 비용</th><th>기준안 효과</th><th>후보안 효과</th></tr></thead><tbody>
  ${invIds.map((id) => { const bx = b.investments[id], cx = c.investments[id]; if (!cx) return `<tr class="deleted"><td>${esc(id)}</td><td colspan="5">삭제됨</td></tr>`;
    return `<tr class="${!bx ? 'newrow' : ''}" data-inv="${esc(id)}"><td>${esc(id)}<div class="small muted">${esc(cx.name)} · ${cx.scope === 'account' ? '계정' : '캐릭터'}${cx.makes_gear ? ` · 장비 ${esc(cx.makes_gear)} 생성` : ''}${cx.consumes_gear ? ` · ${esc(cx.consumes_gear)} 소모` : ''}${cx.chance ? ` · 확률 ${pct(cx.chance.rate, 0)}(옵션)` : ''}</div></td>
    <td class="small">${condText(c, cx.requires) || '-'}</td>
    <td class="small">${bx ? costText(bx.cost) : '-'}</td>
    <td><div class="costs">${Object.entries(cx.cost || {}).map(([cu, n]) => `<span class="cur">${esc(cu)}</span>${inp(`investments.${id}.cost.${cu}`, n)}<button class="link" title="이 비용 빼기" data-act="del-cost" data-id="${esc(id)}" data-cur="${esc(cu)}">×</button>`).join('')}
      <select data-addcost="${esc(id)}"><option value="">+ 비용 재화</option>${curOpts(c, '', Object.keys(cx.cost || {}))}</select></div></td>
    <td class="small">${bx ? effText(b, bx.effects) : '-'}</td>
    <td><div class="costs">${(cx.effects || []).map((e, i) => `<span class="cur">${esc(c.stats[e.stat]?.name || e.stat)}·${esc(c.stats[e.stat]?.lines?.[e.line] || e.line)} +</span>${inp(`investments.${id}.effects.${i}.value`, e.value)}`).join('') || '-'}</div></td></tr>`; }).join('')}
  </tbody></table>
  <div class="card row"><b>신규 투자 등록</b>
    <label class="f">투자 ID<input type="text" id="ni-id" placeholder="예: t3_mastery"></label>
    <label class="f">이름<input type="text" id="ni-name" placeholder="예: T3 숙련"></label>
    <label class="f">범위<select id="ni-scope"><option value="character">캐릭터</option><option value="account">계정</option></select></label>
    <label class="f">선행 투자<select id="ni-req"><option value="">없음</option>${Object.entries(c.investments).map(([i, x]) => `<option value="${i}">${esc(i)} ${esc(x.name)}</option>`).join('')}</select></label>
    <label class="f">비용 재화<select id="ni-cur">${curOpts(c, '')}</select></label>
    <label class="f">비용<input type="number" id="ni-cost" value="1" min="0"></label>
    <label class="f">효과<select id="ni-stat">${stats.map(([v, l]) => `<option value="${v}">${esc(l)}</option>`).join('')}</select></label>
    <label class="f">효과 값<input type="number" id="ni-val" value="1" min="0"></label>
    <button data-act="add-inv">투자 추가</button>
    <span class="small muted">새 투자는 모든 투자 우선순위 목록 끝에 붙습니다. 성장 목표(필수 투자·목표 수치·기한)는 비교 동안 고정이라 여기서 바꾸지 않습니다.</span></div>

  <h2>지급 규칙(지급량·조건)</h2>
  <table id="rule-table"><thead><tr><th>지급 규칙 ID</th><th>지급처·구분</th><th>조건</th><th>보상안</th><th>기준안 지급</th><th>후보안 지급</th><th></th></tr></thead><tbody>
  ${ruleIds.map((id) => { const bx = b.reward_rules[id], cx = c.reward_rules[id];
    if (!cx) return `<tr class="deleted" data-rule="${esc(id)}"><td>${esc(id)}</td><td>${esc(b.contents[bx.content].name)} · ${WHEN_LABEL[bx.when]}</td><td colspan="4">삭제됨(후보안에서 이 지급이 없어짐)</td><td><button class="link" data-act="restore-rule" data-id="${esc(id)}">되살리기</button></td></tr>`;
    const seq = 'sequence' in cx;
    const curs = seq ? [...new Set([...cx.sequence.flatMap(Object.keys), ...Object.keys(cx.then || {})])] : Object.keys(cx.grant || {});
    return `<tr class="${!bx ? 'newrow' : ''}" data-rule="${esc(id)}"><td>${esc(id)}</td><td>${esc(c.contents[cx.content].name)} 성공<div class="small muted">${WHEN_LABEL[cx.when]}</div></td>
    <td class="small">${cx.when === 'success_count_after' ? `${condText(c, cx.after)} 이후 ${inp(`reward_rules.${id}.at_count`, cx.at_count, 'number', 'min="1"')}번째 성공` : '-'}${(cx.items || []).length ? `<div>아이템: ${cx.items.map((i) => esc(c.items[i]?.name || i)).join(', ')}</div>` : ''}</td>
    <td class="small">${plans.map((pl) => `<label><input type="checkbox" data-plan="${esc(id)}" value="${pl}" ${!cx.plans || cx.plans.includes(pl) ? 'checked' : ''}>${pl}</label>`).join(' ')}</td>
    <td class="small">${bx ? curs.concat(Object.keys(bx.grant || {})).filter((v, i, a) => a.indexOf(v) === i).map((cu) => `${esc(cu)} ${grantText(bx, cu) ?? '-'}`).join(', ') || '-' : '-'}</td>
    <td><div class="costs">${seq ? curs.map((cu) => `${esc(cu)} ${grantText(cx, cu)} <span class="small muted">(순서별, 읽기 전용)</span>`).join(', ') : curs.map((cu) => `<span class="cur">${esc(cu)}</span>${inp(`reward_rules.${id}.grant.${cu}`, cx.grant[cu])}`).join('')}
      ${seq ? '' : `<select data-addgrant="${esc(id)}"><option value="">+ 지급 재화</option>${curOpts(c, '', curs)}</select>`}</div></td>
    <td><button class="link" data-act="del-rule" data-id="${esc(id)}">삭제</button></td></tr>`; }).join('')}
  </tbody></table>
  <div class="card row"><b>신규 지급 규칙 등록</b>
    <label class="f">지급처(콘텐츠)<select id="nr-content">${Object.entries(c.contents).map(([i, x]) => `<option value="${i}">${esc(x.name)}</option>`).join('')}</select></label>
    <label class="f">구분<select id="nr-when"><option value="success">반복(성공마다)</option><option value="first_success">최초 성공</option></select></label>
    <label class="f">재화<select id="nr-cur">${curOpts(c, '')}</select></label>
    <label class="f">회당 수량<input type="number" id="nr-amt" value="1" min="0"></label>
    <label class="f">규칙 이름(영문)<input type="text" id="nr-suffix" placeholder="예: shard"></label>
    <button data-act="add-rule">지급 추가</button></div>

  <h2>일회 수령</h2>
  <table><thead><tr><th>수령 ID</th><th>조건</th><th>기준안</th><th>후보안</th><th></th></tr></thead><tbody>
  ${claimIds.map((id) => { const bx = (b.claims || {})[id], cx = (c.claims || {})[id];
    if (!cx) return `<tr class="deleted"><td>${esc(id)}</td><td>${condText(b, bx.requires)}</td><td colspan="2">삭제됨</td><td><button class="link" data-act="restore-claim" data-id="${esc(id)}">되살리기</button></td></tr>`;
    return `<tr><td>${esc(id)}<div class="small muted">${esc(cx.name || '')} · ${esc(cx.limit || 'account_once')}${cx.option ? ` · 옵션 ${esc(cx.option)}` : ''}</div></td><td class="small">${condText(c, cx.requires)}</td><td class="small">${bx ? costText(bx.grant) : '-'}</td>
    <td><div class="costs">${Object.entries(cx.grant || {}).map(([cu, n]) => `<span class="cur">${esc(cu)}</span>${inp(`claims.${id}.grant.${cu}`, n)}`).join('')}${(cx.gear || []).length ? `<span class="small">장비: ${cx.gear.map((g) => esc(c.gear?.[g]?.name || g)).join(', ')}</span>` : ''}${(cx.choose || []).length ? `<span class="small">택1: ${cx.choose.map((g) => costText(g)).join(' / ')}</span>` : ''}</div></td><td><button class="link" data-act="del-claim" data-id="${esc(id)}">삭제</button></td></tr>`; }).join('') || '<tr><td colspan="5" class="muted">없음</td></tr>'}
  </tbody></table>

  ${c.policies.defaults.options ? `<h2>옵션(팩 기본값)</h2><div class="card row">${Object.entries(c.policies.defaults.options).map(([k, v]) => `<label><input type="checkbox" data-opt="${esc(k)}" ${v ? 'checked' : ''}> ${esc(OPTION_LABEL[k] || k)}</label>`).join(' ')}<span class="small muted">켜고 끈 상태가 후보 초안에 저장됩니다(엔진이 같은 활동 재생·경로 선택 허용 모두에 적용).</span></div>` : ''}
  <h2>성장 목표(비교 동안 고정)</h2>
  <table><thead><tr><th>목표</th><th>필수 투자</th><th>목표 수치</th><th>기한</th></tr></thead><tbody>
  ${Object.entries(c.goals).map(([g, x]) => `<tr><td>${g} ${esc(x.name)}</td><td>${x.required_investments.map(esc).join(', ')}</td><td>${esc(targetText(x.target))}${x.compare_key ? ` <span class="tag">스타일 공통 ${esc(x.compare_key)}</span>` : ''}</td><td>${x.deadline.unit === 'play_minutes' ? `누적 ${x.deadline.value}분` : `${x.deadline.value}회차`}</td></tr>`).join('')}
  </tbody></table>`;
  bindDesign(el);
  showValidation();
}

function bindDesign(el) {
  const c = D.cand;
  $$('input[data-path]', el).forEach((i) => (i.onchange = () => {
    const v = i.type === 'number' ? (i.value === '' ? 0 : Number(i.value)) : i.value;
    setPath(c, i.dataset.path, v);
    i.classList.toggle('chg', JSON.stringify(getPath(D.base, i.dataset.path)) !== JSON.stringify(v));
    validateSoon();
  }));
  $$('input[data-opt]', el).forEach((i) => (i.onchange = () => { c.policies.defaults.options[i.dataset.opt] = i.checked; validateSoon(); }));
  $$('input[data-plan]', el).forEach((i) => (i.onchange = () => {
    const id = i.dataset.plan; const all = Object.keys(D.base.reward_plans);
    const sel = $$(`input[data-plan="${CSS.escape(id)}"]`, el).filter((x) => x.checked).map((x) => x.value);
    if (sel.length === all.length) delete c.reward_rules[id].plans; else c.reward_rules[id].plans = sel;
    validateSoon();
  }));
  $$('select[data-addcost]', el).forEach((s) => (s.onchange = () => { if (!s.value) return; const inv = c.investments[s.dataset.addcost]; inv.cost = inv.cost || {}; inv.cost[s.value] = 1; rerender(); }));
  $$('select[data-addgrant]', el).forEach((s) => (s.onchange = () => { if (!s.value) return; const r = c.reward_rules[s.dataset.addgrant]; r.grant = r.grant || {}; r.grant[s.value] = 1; rerender(); }));
  $$('[data-act]', el).forEach((btn) => (btn.onclick = () => designAction(btn.dataset.act, btn.dataset)));
}
function rerender() { const y = window.scrollY; renderDesignBody(); window.scrollTo(0, y); validateSoon(); }

function designAction(act, ds) {
  const c = D.cand, b = D.base;
  const idOk = (v) => /^[a-z][a-z0-9_]{0,31}$/.test(v);
  if (act === 'add-cur') {
    const id = $('#nc-id').value.trim(), name = $('#nc-name').value.trim();
    if (!idOk(id)) return toast('재화 ID: 영문 소문자로 시작, 영문·숫자·밑줄');
    if (c.currencies[id]) return toast('이미 있는 재화 ID입니다');
    c.currencies[id] = { name: name || id };
    if (!$('#nc-spend').checked) c.currencies[id].spendable = false;
    if ($('#nc-role').value.trim()) c.currencies[id].role = $('#nc-role').value.trim();
  } else if (act === 'del-cur') { delete c.currencies[ds.id]; }
  else if (act === 'del-cost') { delete c.investments[ds.id].cost[ds.cur]; }
  else if (act === 'add-inv') {
    const id = $('#ni-id').value.trim();
    if (!idOk(id)) return toast('투자 ID: 영문 소문자로 시작, 영문·숫자·밑줄');
    if (c.investments[id]) return toast('이미 있는 투자 ID입니다');
    const [stat, line] = $('#ni-stat').value.split('|');
    const inv = { name: $('#ni-name').value.trim() || id, scope: $('#ni-scope').value, requires: [], cost: { [$('#ni-cur').value]: Number($('#ni-cost').value || 0) }, effects: [{ stat, line, value: Number($('#ni-val').value || 0) }] };
    if ($('#ni-req').value) inv.requires.push({ type: 'invested', investment: $('#ni-req').value });
    c.investments[id] = inv;
    Object.values(c.policies.investment_priority).forEach((lst) => { if (!lst.includes(id)) lst.push(id); });
  } else if (act === 'del-rule') { delete c.reward_rules[ds.id]; }
  else if (act === 'restore-rule') { c.reward_rules[ds.id] = clone(b.reward_rules[ds.id]); }
  else if (act === 'add-rule') {
    const content = $('#nr-content').value, suffix = $('#nr-suffix').value.trim();
    if (!/^[a-z0-9_]{1,24}$/.test(suffix)) return toast('규칙 이름: 영문 소문자·숫자·밑줄');
    const id = `R/${content}/${suffix}`;
    if (c.reward_rules[id]) return toast('이미 있는 지급 규칙입니다');
    c.reward_rules[id] = { content, when: $('#nr-when').value, grant: { [$('#nr-cur').value]: Number($('#nr-amt').value || 0) } };
  } else if (act === 'del-claim') { delete c.claims[ds.id]; }
  else if (act === 'restore-claim') { c.claims = c.claims || {}; c.claims[ds.id] = clone(b.claims[ds.id]); }
  rerender();
}

function validateSoon() { clearTimeout(D.timer); D.timer = setTimeout(validateNow, 350); }
async function validateNow() {
  try { D.val = await api('POST', '/api/validate', { study: D.sid, pack: D.cand }); } catch (e) { D.val = { ok: false, errors: [{ message: e.message, paths: [] }], warnings: [] }; }
  showValidation();
}

function showValidation() {
  const box = $('#d-val'); if (!box) return;
  $$('.fielderr').forEach((x) => x.remove()); $$('input.err').forEach((x) => x.classList.remove('err'));
  const v = D.val;
  if (!v) { box.innerHTML = ''; return; }
  const nchg = v.patch ? JSON.stringify(v.patch) === '{}' ? 0 : countLeaves(v.patch) : 0;
  const unplaced = [];
  for (const e of v.errors) {
    let placed = false;
    for (const p of e.paths) {
      let targets = $$('input[data-path]').filter((i) => i.dataset.path === p || i.dataset.path.startsWith(p + '.'));
      if (!targets.length) {
        const pre = $$('input[data-path]').filter((i) => p.startsWith(i.dataset.path + '.'));
        if (pre.length) targets = [pre.sort((a, b2) => b2.dataset.path.length - a.dataset.path.length)[0]];
      }
      targets.forEach((t) => {
        t.classList.add('err');
        const m = document.createElement('span'); m.className = 'fielderr'; m.dataset.errFor = t.dataset.path; m.textContent = e.message;
        t.insertAdjacentElement('afterend', m); placed = true;
      });
    }
    if (!placed) unplaced.push(e);
  }
  box.innerHTML = v.ok
    ? `<div class="okbox" id="val-ok">엔진 검증 통과 · 기준안 대비 변경 ${nchg}곳${v.warnings.length ? ` · 허용된 경고 ${v.warnings.length}건` : ''}</div>`
    : `<div class="errbox" id="val-err"><b>엔진 검증 오류 ${v.errors.length}건</b> — 해당 입력 위치에 빨간 표시가 붙습니다. 오류가 있는 초안은 저장할 수 있지만 실행할 수 없습니다.<ul>${v.errors.map((e) => `<li>${esc(e.message)}</li>`).join('')}</ul></div>`;
  if (v.patch && nchg) box.innerHTML += `<details><summary>기준안 대비 변경분(초안으로 저장되는 내용)</summary><pre>${esc(JSON.stringify(v.patch, null, 1))}</pre></details>`;
}
function countLeaves(o) { return o && typeof o === 'object' && !Array.isArray(o) ? Object.values(o).reduce((s, x) => s + countLeaves(x), 0) : 1; }

async function designPolicy(el) {
  el.innerHTML = `<div class="row"><button id="dp-csv" class="primary">CSV 내려받기</button><label class="small"><input type="checkbox" id="dp-only"> 변경된 행만</label>
    <span class="small muted">기준안 대비 후보안의 지급 정책표(엔진 growth_table). 지급처·구분·성공 횟수·조건·수량·보상안의 이전→이후와 추가·삭제를 표시합니다.</span></div><div id="dp-body" class="muted">불러오는 중…</div>`;
  let res;
  try { res = await api('POST', '/api/policy', { study: D.sid, pack: D.cand }); } catch (e) { $('#dp-body').innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
  const draw = () => { $('#dp-body').innerHTML = policyTable(res.columns, res.rows, $('#dp-only').checked); };
  $('#dp-only').onchange = draw; draw();
  $('#dp-csv').onclick = () => downloadPost('/api/policy', { study: D.sid, pack: D.cand, format: 'csv' }, `policy_${D.sid}_${D.draftId || 'draft'}.csv`).then(() => toast('CSV를 내려받았습니다')).catch((e) => toast(e.message));
}

// ============================================================ 새 비교
const N = { sid: null, cands: null, baseline: null, cohorts: null, modes: null, runs: 1000, seeds: null, etype: null, title: '', errors: null, err: null };

async function viewNew(sid) {
  const ss = await studies();
  sid = sid || N.sid || (await studies())[0].id;
  const st = ss.find((s) => s.id === sid);
  const sp = await studyPack(sid);
  if (N.sid !== sid || !N.cands) {
    Object.assign(N, { sid, cands: [{ key: st.baseline, label: `${st.baseline_label || st.baseline}`, patch: {}, src: '기준안' }], baseline: st.baseline, cohorts: [...st.cohorts], modes: [...st.modes], runs: st.runs, seeds: [...st.seeds], etype: st.experiment_type, title: '', errors: null, err: null });
  }
  const p = sp.pack;
  const drafts = await api('GET', `/api/drafts?study=${sid}`);
  const DEFS = {
    t3: { inv: 't3_mastery', cc: 'rift_shard', rule: 'R/snow_chase/rift_shard', gc: 'rift_shard', cv: '3,4,5', gv: '1,2' },
    t1: { inv: 't1_mastery', cc: 'emblem', rule: 'R/outpost_captain/emblem_A', gc: 'emblem', cv: '3,4', gv: '1' },
    vdf: { inv: 't1_mastery', cc: 'emblem', rule: 'R/region_boss/repeat', gc: 'emblem', cv: '3,4', gv: '1,2' },
    mmo: { inv: 'promote_sword', cc: 'mat_rare', rule: 'R/raid_1/repeat', gc: 'mat_rare', cv: '4,6', gv: '1,2' },
  };
  const def = DEFS[sid] || DEFS.t1;
  const invOpts = (sel) => Object.entries(p.investments).map(([i, x]) => `<option value="${i}" ${i === sel ? 'selected' : ''}>${esc(i)} ${esc(x.name)}</option>`).join('');
  const ruleOpts = (sel) => Object.entries(p.reward_rules).filter(([, r]) => !('sequence' in r)).map(([i]) => `<option value="${esc(i)}" ${i === sel ? 'selected' : ''}>${esc(i)}</option>`).join('');
  const acc = st.acceptance;
  const accModes = acc ? acc.modes || [acc.mode || 'linked'] : [];
  const purpose = quickReasons(st);
  const nsim = (N.cands.length + (st.reference_label ? 1 : 0)) * N.cohorts.length * N.runs * N.seeds.length * N.modes.length;
  app().innerHTML = `
  <div class="row"><h1>새 비교</h1>
    <label class="f">비교 기준<select id="n-study">${ss.map((s) => `<option value="${s.id}" ${s.id === sid ? 'selected' : ''}>${esc(s.label)}</option>`).join('')}</select></label>
    <label class="f">비교 이름<input type="text" id="n-title" value="${esc(N.title)}" placeholder="${esc(st.label)}"></label></div>
  <div class="small muted">기준안: ${esc(st.baseline)} ${esc(st.baseline_label || '')} · 정책 ${esc(st.settings.plan)}·${esc(st.settings.priority)}·${esc(st.settings.timing)} · 목표·기한·코호트 정의는 기준안과 고정 · 참조: ${esc(st.reference_label || '없음')}</div>
  ${N.err ? `<div class="errbox" id="n-err"><b>${esc(N.err)}</b>${N.errList ? `<ul>${N.errList.map((e) => `<li>${esc(e.message)}</li>`).join('')}</ul>` : ''}</div>` : ''}
  <h2>1. 후보</h2>
  <table id="n-cands"><thead><tr><th>키</th><th>이름</th><th>기준안 대비 변경</th><th>출처</th><th></th></tr></thead><tbody>
  ${N.cands.map((c, i) => `<tr data-i="${i}"><td><input type="text" data-ck="${i}" value="${esc(c.key)}" size="10"> ${c.key === N.baseline ? '<span class="tag">기준</span>' : ''}</td><td><input type="text" data-cl="${i}" value="${esc(c.label)}" size="34"></td>
    <td class="small">${esc(patchText(c.patch)) || (c.draft ? '(저장된 초안)' : '<span class="muted">변경 없음</span>')}${N.errors && N.errors[c.key] ? `<div class="fielderr">${N.errors[c.key].map((e) => esc(e.message)).join('<br>')}</div>` : ''}</td>
    <td class="small">${esc(c.src)}</td><td>${c.key !== N.baseline ? `<button class="link" data-rm="${i}">빼기</button>` : ''}</td></tr>`).join('')}
  </tbody></table>
  <div class="grid2">
    <div class="card"><b>기준안 복제 + 비용 수정</b> <span class="small muted">(예: T1 휘장 3→4)</span>
      <div class="row"><label class="f">투자<select id="cc-inv">${invOpts(def.inv)}</select></label>
      <label class="f">비용 재화<select id="cc-cur"></select></label>
      <label class="f">새 비용<input type="number" id="cc-val" min="0" value="4"></label>
      <button id="cc-add">후보 추가</button></div><div class="small muted" id="cc-cur-now"></div></div>
    <div class="card"><b>비용 × 지급량 후보 일괄 생성</b> <span class="small muted">(예: T3 파편 비용 3·4·5 × 성공당 1·2 = 6개)</span>
      <div class="row"><label class="f">투자<select id="g-inv">${invOpts(def.inv)}</select></label><label class="f">비용 재화<select id="g-cc">${curOpts(p, def.cc)}</select></label><label class="f">비용 값(쉼표)<input type="text" id="g-cv" value="${def.cv}" size="8"></label></div>
      <div class="row"><label class="f">지급 규칙<select id="g-rule">${ruleOpts(def.rule)}</select></label><label class="f">지급 재화<select id="g-gc">${curOpts(p, def.gc)}</select></label><label class="f">성공당 지급(쉼표)<input type="text" id="g-gv" value="${def.gv}" size="8"></label>
      <button id="g-make">후보 생성</button></div></div>
    <div class="card"><b>저장된 후보 초안 추가</b>
      <div class="row"><select id="dr-sel">${drafts.length ? drafts.map((d) => `<option value="${d.id}">${esc(d.name)} (${d.updated})</option>`).join('') : '<option value="">저장된 초안 없음</option>'}</select><button id="dr-add" ${drafts.length ? '' : 'disabled'}>후보 추가</button>
      <a href="#/design/${sid}" class="small">성장 설계 화면에서 초안 만들기</a></div></div>
  </div>
  <h2>2. 실행 조건 검토</h2>
  <div class="card">
    <div class="row"><b>코호트</b>${st.cohorts.map((c) => `<label><input type="checkbox" data-co value="${c}" ${N.cohorts.includes(c) ? 'checked' : ''}> ${esc(st.cohort_labels[c])}</label>`).join('')}</div>
    <div class="row"><b>활동 모드</b>${['fixed_activity', 'linked'].map((m) => `<label title="${esc(MODE_SUB[m])}"><input type="checkbox" data-mode value="${m}" ${N.modes.includes(m) ? 'checked' : ''}> ${MODE_LABEL[m]}</label>`).join('')}</div>
    <div class="row"><label class="f">표본(시드당 인원, 10~2000)<input type="number" id="n-runs" min="10" max="2000" value="${N.runs}"></label>
      <label class="f">시드(쉼표, 최대 5개)<input type="text" id="n-seeds" value="${N.seeds.join(',')}" size="30"></label>
      <label class="f">실험 종류<select id="n-etype"><option value="exogenous_supply" ${N.etype === 'exogenous_supply' ? 'selected' : ''}>외생 공급(지급·비용만 변경)</option><option value="linked_unlock" ${N.etype === 'linked_unlock' ? 'selected' : ''}>해금 연동(해금·콘텐츠도 변경)</option></select></label>
      <button id="n-rep">대표 표본(1,000명 × 시드 3, 전체)</button><button id="n-quick">빠른 확인(100명 × 시드 1)</button></div>
    <div style="margin-top:8px">용도: <span id="n-purpose">${purpose.length ? `<span class="badge p-quick">빠른 확인용 · ${esc(purpose.join(', '))}</span> <span class="small muted">판정은 참고용입니다.</span>` : '<span class="badge p-representative">대표 표본</span>'}</span>
      <span class="small muted"> · 후보 ${N.cands.length}개${st.reference_label ? ' + 참조 1개' : ''} × 코호트 ${N.cohorts.length} × ${N.runs}명 × 시드 ${N.seeds.length} × 모드 ${N.modes.length} ≈ 모의 ${nsim.toLocaleString()}회</span></div>
    ${acc ? `<div class="small muted">허용 기준 ${esc(acc.id)}: 모드 ${accModes.map((m) => MODE_LABEL[m]).join(', ')} 와 규칙별 코호트를 요구합니다. 일부만 실행하면 엔진이 「판정 유보(못 한 검사)」로 표시합니다.</div>` : ''}
    <div style="margin-top:10px"><button class="primary" id="n-run">실행</button> <span class="small muted">실행은 서버 백그라운드에서 진행되고 「실행 기록」에서 상태·결과를 봅니다(새로고침해도 유지).</span></div>
  </div>`;
  bindNew(st, p);
}

function quickReasons(st) {
  const r = [];
  if (N.runs < 1000) r.push(`표본 ${N.runs}명 < 1000명`);
  if (N.seeds.length < 3) r.push(`시드 ${N.seeds.length}개 < 3개`);
  if (N.cohorts.length !== st.cohorts.length) r.push('코호트 일부만');
  if (N.modes.length !== 2) r.push('모드 일부만');
  return r;
}

function patchText(patch, prefix = '') {
  if (!patch || typeof patch !== 'object' || Array.isArray(patch)) return `${prefix} = ${patch === null ? '삭제' : JSON.stringify(patch)}`;
  return Object.entries(patch).map(([k, v]) => patchText(v, prefix ? `${prefix}.${k}` : k)).filter(Boolean).join('; ');
}

function bindNew(st, p) {
  const re = () => viewNew(N.sid);
  $('#n-study').onchange = (e) => { N.cands = null; location.hash = `#/new/${e.target.value}`; };
  $('#n-title').oninput = (e) => { N.title = e.target.value; };
  $$('input[data-ck]').forEach((i) => (i.onchange = () => { const c = N.cands[+i.dataset.ck]; if (c.key === N.baseline) N.baseline = i.value.trim(); c.key = i.value.trim(); re(); }));
  $$('input[data-cl]').forEach((i) => (i.oninput = () => { N.cands[+i.dataset.cl].label = i.value; }));
  $$('[data-rm]').forEach((b) => (b.onclick = () => { N.cands.splice(+b.dataset.rm, 1); re(); }));
  const ccInv = $('#cc-inv'), ccCur = $('#cc-cur');
  const fillCur = () => { const inv = p.investments[ccInv.value]; ccCur.innerHTML = curOpts(p, Object.keys(inv.cost || {})[0]); showNow(); };
  const showNow = () => { const v = (p.investments[ccInv.value].cost || {})[ccCur.value]; $('#cc-cur-now').textContent = `기준안 비용: ${v ?? '없음'}`; };
  ccInv.onchange = fillCur; ccCur.onchange = showNow; fillCur();
  $('#cc-add').onclick = () => {
    const inv = ccInv.value, cur = ccCur.value, v = Number($('#cc-val').value);
    if (!Number.isInteger(v) || v < 0) return toast('비용은 0 이상의 정수');
    const old = (p.investments[inv].cost || {})[cur];
    let key = `${inv.slice(0, 12)}_${cur.slice(0, 6)}${v}`.replace(/[^A-Za-z0-9_]/g, '_').slice(0, 24);
    while (N.cands.some((c) => c.key === key)) key = (key.slice(0, 21) + '_' + Math.floor(Math.random() * 99)).slice(0, 24);
    N.cands.push({ key, label: `${p.investments[inv].name} ${p.currencies[cur].name} ${old ?? '없음'}→${v}`, patch: { investments: { [inv]: { cost: { [cur]: v } } } }, src: '기준안 복제·비용 수정' });
    re();
  };
  $('#g-make').onclick = async () => {
    const ints = (s) => s.split(/[,\s]+/).filter(Boolean).map(Number);
    try {
      const r = await api('POST', '/api/grid', { study: N.sid, investment: $('#g-inv').value, cost_currency: $('#g-cc').value, cost_values: ints($('#g-cv').value), rule: $('#g-rule').value, grant_currency: $('#g-gc').value, grant_values: ints($('#g-gv').value) });
      let added = 0;
      for (const c of r.candidates) {
        if (c.same_as_baseline) { const b = N.cands.find((x) => x.key === N.baseline); b.label = c.label + ' (기준안)'; continue; }
        if (N.cands.some((x) => x.key === c.key)) continue;
        N.cands.push({ key: c.key, label: c.label, patch: c.patch, src: '비용×지급 격자' }); added++;
      }
      toast(`조합 ${r.candidates.length}개: 새 후보 ${added}개 추가, 기준안과 같은 조합 ${r.candidates.filter((c) => c.same_as_baseline).length}개는 기준안 행으로 표시`); re();
    } catch (e) { toast(e.message); }
  };
  $('#dr-add').onclick = async () => {
    const id = $('#dr-sel').value; if (!id) return;
    const d = await api('GET', `/api/drafts/${id}`);
    let key = ('d_' + d.name.replace(/[^A-Za-z0-9_]/g, '')).slice(0, 20) || 'draft';
    if (key === 'd_') key = 'd_' + id.slice(0, 6);
    while (N.cands.some((c) => c.key === key)) key = key.slice(0, 20) + Math.floor(Math.random() * 99);
    N.cands.push({ key, label: d.name, draft: id, patch: d.patch, src: '저장된 초안' }); re();
  };
  $$('input[data-co]').forEach((i) => (i.onchange = () => { N.cohorts = $$('input[data-co]').filter((x) => x.checked).map((x) => x.value); re(); }));
  $$('input[data-mode]').forEach((i) => (i.onchange = () => { N.modes = $$('input[data-mode]').filter((x) => x.checked).map((x) => x.value); re(); }));
  $('#n-runs').onchange = (e) => { N.runs = Number(e.target.value); re(); };
  $('#n-seeds').onchange = (e) => { N.seeds = e.target.value.split(/[,\s]+/).filter(Boolean).map(Number); re(); };
  $('#n-etype').onchange = (e) => { N.etype = e.target.value; };
  $('#n-rep').onclick = () => { Object.assign(N, { runs: 1000, seeds: [20261208, 20261209, 20261210], cohorts: [...st.cohorts], modes: ['fixed_activity', 'linked'] }); re(); };
  $('#n-quick').onclick = () => { Object.assign(N, { runs: 100, seeds: [N.seeds[0] || 20261208] }); re(); };
  $('#n-run').onclick = async () => {
    N.err = null; N.errors = null; N.errList = null;
    try {
      const body = { study: N.sid, title: N.title || undefined, baseline: N.baseline, cohorts: N.cohorts, modes: N.modes, runs: N.runs, seeds: N.seeds, experiment_type: N.etype,
        candidates: N.cands.map((c) => (c.draft ? { key: c.key, label: c.label, draft: c.draft } : { key: c.key, label: c.label, patch: c.patch })) };
      const r = await api('POST', '/api/runs', body);
      toast('실행을 대기열에 넣었습니다'); N.cands = null; location.hash = `#/runs/${r.id}`;
    } catch (e) {
      N.err = e.message; N.errors = e.data && e.data.candidate_errors; N.errList = e.data && e.data.errors; re();
    }
  };
}

// ============================================================ 실행 기록
let pollTimer = null;
async function viewRuns(id) {
  const runs = await api('GET', '/api/runs');
  let detail = null;
  if (id) detail = await api('GET', `/api/runs/${id}`);
  const fmtS = (s) => (s == null ? '-' : s < 90 ? `${s}초` : `${(s / 60).toFixed(1)}분`);
  app().innerHTML = `
  <div class="row"><h1>실행 기록</h1><a href="#/new">+ 새 비교</a><span class="small muted">상태는 서버에 저장되어 새로고침·재접속 뒤에도 유지됩니다. 대기·실행 중이면 2초마다 갱신합니다.</span></div>
  <table id="runs-table"><thead><tr><th>생성</th><th>비교</th><th class="num">후보</th><th>표본</th><th>용도</th><th>상태</th><th class="num">소요</th><th>엔진 판정</th></tr></thead><tbody>
  ${runs.map((r) => `<tr class="click ${r.id === id ? 'sel' : ''}" data-run="${r.id}"><td class="small">${esc(r.created)}</td><td>${esc(r.title)}<div class="small muted">${r.id}</div></td><td class="num">${r.n_candidates}</td>
    <td class="small">${r.runs}명 × 시드 ${r.seeds.length} · 코호트 ${r.cohorts.length} · ${r.modes.map((m) => MODE_LABEL[m]).join('/')}</td><td>${purposeBadge(r.purpose)}</td><td>${statusBadge(r.status)}</td><td class="num">${fmtS(r.seconds)}</td>
    <td class="small">${r.status === 'done' ? verdictSummary(r) : r.status === 'failed' ? '<span class="muted">-</span>' : ''}</td></tr>`).join('') || '<tr><td colspan="8" class="muted">아직 실행 기록이 없습니다</td></tr>'}
  </tbody></table>
  ${detail ? runDetail(detail) : ''}`;
  $$('tr[data-run]').forEach((tr) => (tr.onclick = () => { location.hash = `#/runs/${tr.dataset.run}`; }));
  clearTimeout(pollTimer);
  if (runs.some((r) => r.status === 'queued' || r.status === 'running')) pollTimer = setTimeout(() => { if (location.hash.startsWith('#/runs')) viewRuns(id); }, 2000);
}
function verdictSummary(r) {
  const v = r.verdicts || {}; const ks = Object.keys(v);
  if (!ks.length) return '허용 기준 없음';
  const by = (x) => ks.filter((k) => v[k] === x);
  return `합격 ${by('pass').map(esc).join(', ') || '없음'}${by('hold').length ? ` · 유보 ${by('hold').length}` : ''}${r.complete === false ? ' <span class="badge v-hold">검사 누락</span>' : ''}`;
}
function runDetail(d) {
  return `<div class="card" id="run-detail"><h2>${esc(d.title)} ${statusBadge(d.status)} ${purposeBadge(d.purpose)}</h2>
    <div class="kv"><div>실행 ID</div><div>${d.id}</div><div>생성·시작·종료</div><div>${esc(d.created)} · ${esc(d.started || '-')} · ${esc(d.finished || '-')}</div>
    <div>표본</div><div>시드당 ${d.runs}명 × 시드 ${d.seeds.join(', ')} · 코호트 ${d.cohorts.join(', ')} · 모드 ${d.modes.map((m) => MODE_LABEL[m]).join(', ')} · ${esc(d.experiment_type)}</div>
    ${d.note ? `<div>메모</div><div>${esc(d.note)}</div>` : ''}</div>
    ${d.status === 'failed' ? `<div class="errbox"><b>실패</b><pre>${esc(d.error)}</pre></div>` : ''}
    ${d.status === 'done' ? `<div class="row" style="margin:8px 0"><a class="primary" href="#/results/run:${d.id}"><button class="primary">결과 보기</button></a><a href="/api/runs/${d.id}/report.txt" download>텍스트 보고서 내려받기</a></div>` : ''}
    ${d.status === 'queued' || d.status === 'running' ? '<div class="muted">진행 중… 이 화면은 자동으로 갱신됩니다.</div>' : ''}
    <h3>후보</h3><table><thead><tr><th>키</th><th>이름</th><th>기준안 대비 변경</th><th>엔진 판정</th></tr></thead><tbody>
    ${Object.entries(d.labels).map(([k, l]) => `<tr><td>${esc(k)}${k === d.baseline ? '<span class="tag">기준</span>' : ''}</td><td>${esc(l)}</td><td class="small">${esc(patchText((d.changes || {})[k] || {})) || '<span class="muted">변경 없음</span>'}</td><td>${d.verdicts ? verdictBadge(d.verdicts[k]) : ''}</td></tr>`).join('')}</tbody></table></div>`;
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
    <table id="styles-table"><thead><tr><th>공통 목표</th><th>코호트</th><th>A 달성률</th><th>B 달성률</th><th class="num">B−A</th><th>A P50: 해금/투자 가능/투자/달성</th><th>B P50</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td>${esc(r.compare_key)}<div class="small muted">A ${esc(r.a.goal)} ${esc(r.a.name)} · B ${esc(r.b.goal)}</div></td><td>${esc(res.cohort_labels[r.cohort])}</td>
      <td class="barcell"><div class="barlabel"><b>${pct(r.a.achievement_rate)}</b><span class="small muted">${r.a.achieved}/${r.a.population}</span></div>${bar(r.a.achievement_rate)}<div class="small muted">필수: ${r.a.required_investments.map(esc).join(' AND ')}</div></td>
      <td class="barcell"><div class="barlabel"><b>${pct(r.b.achievement_rate)}</b><span class="small muted">${r.b.achieved}/${r.b.population}</span></div>${bar(r.b.achievement_rate)}<div class="small muted">필수: ${r.b.required_investments.map(esc).join(' AND ')}</div></td>
      <td class="num">${r.diff_b_minus_a > 0 ? '+' : ''}${(r.diff_b_minus_a * 100).toFixed(1)}%p</td><td class="small">${t(r.a)}</td><td class="small">${t(r.b)}</td></tr>`).join('')}</tbody></table>
    <h2>직접 비교하지 않는 목표</h2><ul class="small">${res.excluded.map((e) => `<li>${e.style === 'a' ? 'A' : 'B'} ${esc(e.goal)}: ${esc(e.reason)}</li>`).join('')}</ul>
    <div class="small muted">재화 장부는 스타일마다 재화가 달라 각 스타일 결과(결과 비교 → 재화 장부)에서 따로 봅니다.</div>`;
  $('#s-mode').onchange = (e) => { R.smode = e.target.value; viewStyles(); };
}

// ============================================================ 라우팅
async function route() {
  const [, page = 'results', a, b] = (location.hash || '#/results').split('/');
  $$('nav a').forEach((x) => x.classList.toggle('on', x.dataset.nav === page));
  clearTimeout(pollTimer);
  try {
    if (page === 'results') await viewResults(a ? decodeURIComponent(a) : null);
    else if (page === 'design') await viewDesign(a, b);
    else if (page === 'new') await viewNew(a);
    else if (page === 'runs') await viewRuns(a);
    else if (page === 'styles') await viewStyles();
    else location.hash = '#/results';
  } catch (e) {
    app().innerHTML = `<div class="errbox"><b>${esc(e.message)}</b></div>`;
  }
}
window.addEventListener('hashchange', route);
route();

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
  const base = [['rate', '성장 달성률']];
  if (campOf(doc)) Object.entries(CAMP_TABS).forEach(([k, t]) => base.push([k, t.label]));
  return base.concat([['ledger', '재화 장부'], ['policy', '지급 정책표']]);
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
  const t1 = modeBlocks((m) => `<table class="camp" data-mode="${m}" id="ms-table"><thead><tr><th>후보</th>${cycs.map((c) => `<th>${c}회차: 전체 / 진입자 · P50</th>`).join('')}</tr></thead><tbody>${d.keys.map((k) => {
    const c = campCell(m, k); if (!c) return '';
    return `<tr><td>${candLabel(k)}</td>${cycs.map((x) => { const v = c.milestones[x][R.ms]; return `<td class="barcell"><div class="barlabel"><span><b>${pct(v.rate_all)}</b> / ${pct(v.rate_entrants)}</span><span class="small muted">${num(v.minutes.p50, 0)}분</span></div>${rateBar(v.rate_all)}</td>`; }).join('')}</tr>`;
  }).join('')}</tbody></table>`);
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
      return `<table class="camp" data-mode="${m}" id="action-table"><thead><tr><th>후보</th><th>역할</th><th>액션</th><th class="num">기회</th><th class="num">사용</th><th class="num">성공</th>${ACTION_STATUS.map(([, l]) => `<th class="num">${l}</th>`).join('')}</tr></thead><tbody>${rows.map(([k, r]) => {
        const mn = r.mean || {}; const tot = Object.values(r.status).reduce((a, b) => a + b, 0) || 1;
        return `<tr><td class="small">${esc(k)}</td><td class="small">${r.role === 'player' ? '조작' : '동료'}</td><td>${esc(r.name)} <span class="tag">${{ signature: '대표', variant: '변형', active: '액티브' }[r.kind]}</span></td><td class="num">${num(mn.opp || 0)}</td><td class="num">${num(mn.used || 0)}</td><td class="num">${num(mn.success || 0)}</td>${ACTION_STATUS.map(([s]) => `<td class="num ${s === 'used' && r.status[s] ? 'hl' : ''}">${r.status[s] ? `${r.status[s].toLocaleString()} <span class="small muted">(${pct(r.status[s] / tot, 0)})</span>` : '<span class="muted">0</span>'}</td>`).join('')}</tr>`; }).join('')}</tbody></table>`; });
}
function campHorizontal() {
  const d = R.doc, cyc = R.cyc;
  return `<div class="small muted">수평 성장(액터·동료·빌드·탐색·보급·도전 경로) 선택. 주 진행(스토리·이정표·회차 완료)은 수평 성장 완성이나 특정 액터 육성을 요구하지 않습니다.</div>` +
    modeBlocks((m) => { const c0 = campCell(m, d.baseline); if (!c0) return '';
      const opt = Object.keys(c0.optional_names);
      return `<table class="camp" id="horiz-table"><thead><tr><th>후보</th>${opt.map((o) => `<th class="num">${esc(c0.optional_names[o])}</th>`).join('')}<th>아이템 획득(전체)</th></tr></thead><tbody>${d.keys.map((k) => { const c = campCell(m, k); if (!c) return '';
        return `<tr><td>${candLabel(k)}</td>${opt.map((o) => `<td class="num">${pct(c.optional_clears[cyc][o].rate_entrants)}</td>`).join('')}<td class="small">${Object.entries(c.items).map(([i, v]) => `${esc(i)} ${pct(v.rate, 0)}`).join(', ')}</td></tr>`; }).join('')}</tbody></table>
        <div class="small muted">${cyc}회차 진입자 기준 클리어율.</div>`; });
}
function campLedger() {
  const d = R.doc, cur = R.cur, cycs = Object.keys(campOf(d).cycles);
  return `<h2>회차별 재화 장부: ${esc(cur)} ${esc(d.currency_names[cur] || '')}</h2><div class="small muted">그 회차 진입자 1인 평균 기초 + 유입 − 지출 (± 환전) = 회차 말. 장부는 발생 시각이 아니라 발생 회차로 나눕니다: 회차 종료 보상은 그 회차 유입, 이미 가진 재고는 다음 회차 기초, 회차 전환 환전은 신규 생산과 따로. 재고 상한 초과는 따로 표시합니다.</div>` +
    modeBlocks((m) => `<table class="camp ledger" id="cyc-ledger" data-mode="${m}"><thead><tr><th>후보</th>${cycs.map((c) => `<th class="num">${c}회차 기초 +유입 / −지출 =말</th>`).join('')}<th class="num">상한 초과(버림)</th><th class="num">환전</th></tr></thead><tbody>${d.keys.map((k) => { const c = campCell(m, k); if (!c) return '';
      const ov = Object.entries(c.overflow_mean).filter(([kk]) => kk.endsWith('|' + cur)).reduce((a, [, v]) => a + v, 0);
      const ex = Object.entries(c.exchanged_mean).filter(([kk]) => kk.includes('|' + cur + '|') || kk.endsWith('|' + cur)).map(([kk, v]) => { const [cy, fr, to] = kk.split('|'); return `${esc(cy)}회차 전환 ${esc(d.currency_names[fr] || fr)}→${esc(d.currency_names[to] || to)} ${num(v, 1)}`; }).join(', ');
      return `<tr><td>${candLabel(k)}</td>${cycs.map((x) => { const r = c.currency_by_cycle[x]; const v = r.entrants ? r.currencies[cur] : null;
        const exc = v && (v.exchange_in || v.exchange_out) ? `<div class="small" data-k="exchange">환전 +${num(v.exchange_in || 0, 1)} / −${num(v.exchange_out || 0, 1)}</div>` : '';
        const bal = r.balanced_rate != null && r.balanced_rate < 1 ? `<div class="small bad">장부 불일치 ${pct(1 - r.balanced_rate)}</div>` : '';
        return `<td class="num">${v ? `${v.opening != null ? `<span class="muted" data-k="opening">${num(v.opening, 1)}</span> ` : ''}+${num(v.inflow, 1)} / −${num(v.spend, 1)} = <b>${num(v.end, 1)}</b>${exc}${bal}<div class="small muted">${r.entrants.toLocaleString()}명</div>` : '-'}</td>`; }).join('')}<td class="num">${ov ? num(ov, 1) : '-'}</td><td class="small">${ex || '-'}</td></tr>`; }).join('')}</tbody></table>`) + '<h2>목표 기한 기준 재화 장부</h2>';
}
