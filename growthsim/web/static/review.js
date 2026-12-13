// 성장·재화 검토(플레이 실험 메뉴): 저장된 실행 기록(표본별 거래·성장 기록)을 검토 기준으로 다시 판정한다.
// ① 성장 기준표 ② 재화 관리표 ③ 캐릭터 비교. 모든 계산은 서버(growthsim/review.py)가 한다. 이 파일은 표시와 입력만.
'use strict';

const RV_KEY = 'growthsim.review';
const RV = Object.assign({ sid: null, run: null, cand: null, comp: '', cohort: 'all', character: 'all', clock: 'play_minutes', cycle: 1, T: 150,
  tab: 'targets', crit: 'ex_first_gear', cur: null, scroll: {} }, JSON.parse(sessionStorage.getItem(RV_KEY) || '{}'));
const RV_DATA = { runs: null, pack: null, crits: null, examples: null, poll: null };
const RV_TABS = [['targets', '성장 기준표'], ['wallet', '재화 관리표'], ['actors', '캐릭터 비교']];
const RV_PURPOSE = {
  targets: '정한 시각까지 몇 %가 성장했는지 기준과 비교하고, 못 한 사람의 첫 원인을 찾아요.',
  wallet: '선택한 시각까지 무엇을 얼마나 얻고 썼는지, 잔고 0과 실제 부족을 나눠 봐요.',
  actors: '캐릭터별로 선택 기술을 배우고 장착한 뒤 실제 기회와 성공이 있었는지 봐요.',
};
const RV_VERDICT_CLASS = { in: 'ok', under: 'bad', over: 'warn', hold: 'hold', no_target: 'none', measure: 'none' };
const RV_KIND = { currency: '공용 재화', material: '지역 재료', progress: '누적 기록' };
const RV_CAUSE = { not_entered: '회차 미진입', unobserved: '끝까지 관측 못함', prereq: '선행 미해금', cost_short: '비용 부족', withheld: '지출 보류',
  not_equipped: '미장착', stat_short: '능력치 부족', condition: '조건 미충족', entered_late: '기한 뒤 회차 진입' };
const RV_METRIC_KIND = { rate_by_deadline: '기한 안 달성률', median_delay: '두 성장 사이 시간(중앙값)', same_timestamp_rate: '같은 시각 완료 비율', value_at: '시각별 값', shortage_rate: '부족 인원 비율' };
const RV_CLOCK = { play_minutes: '누적 플레이 분', cycle_minutes: '회차 진입 후 분', session: '접속 횟수', since: '다른 성장 뒤 분' };
const RV_COND = { invested: '성장 완료', stat: '능력치(계통별)', earned: '누적 획득', balance: '보유량', cost_ready: '비용 확보', learned: '기술 습득',
  equipped_action: '기술 장착', mod_equipped: '변형 장착', build: '조합(빌드)', actor_unlocked: '캐릭터 합류', companion: '동료 배정', milestone: '진행 단계', cycle_entered: '회차 진입' };

function rvSave() { sessionStorage.setItem(RV_KEY, JSON.stringify(RV)); }
const rvName = (names, coll, id) => ((names || {})[coll] || {})[id] || id;
const rvBadge = (v, label) => `<span class="badge rv-${RV_VERDICT_CLASS[v] || 'none'}" data-verdict="${esc(v)}">${esc(label)}</span>`;
const rvFmt = (m, v) => (v == null ? '-' : m.unit === 'ratio' ? pct(v) : `${num(v, 1)}${m.unit === 'minutes' ? '분' : ''}`);
function rvTarget(m) {
  const f = (v) => (m.unit === 'ratio' ? `${Math.round(v * 1000) / 10}%` : `${v}${m.unit === 'minutes' ? '분' : ''}`);
  const rng = m.min != null && m.max != null ? `${f(m.min)}~${f(m.max)}` : m.min != null ? `${f(m.min)} 이상` : m.max != null ? `${f(m.max)} 이하` : '측정만';
  const when = m.deadline != null ? (m.clock === 'cycle_minutes' ? `${m.cycle}회차 진입 후 ${m.deadline}분 안에 ` : m.clock === 'session' ? `${m.deadline}번째 접속까지 ` : `${m.deadline}분 안에 `) : '';
  return `${when}${m.kind === 'median_delay' ? '중앙값 ' : ''}${rng}`;
}

// ------------------------------------------------------------ 진입
async function viewReview(tab, sub) {
  Object.assign(RV, JSON.parse(sessionStorage.getItem(RV_KEY) || '{}'));   // 다른 화면(결과·성향 비교)이 고른 실행
  if (tab && RV_TABS.some(([k]) => k === tab)) RV.tab = tab;
  if (sub && RV.tab === 'wallet') RV.cur = decodeURIComponent(sub);
  const ss = await studies();
  if (!RV.sid || !ss.some((s) => s.id === RV.sid)) RV.sid = (ss.find((s) => s.id === 'last_light') || ss[0]).id;
  await rvLoadStudy();
  rvSave();
  rvRender();
}

async function rvLoadStudy(force) {
  const sid = RV.sid;
  if (force || !RV_DATA.pack || RV_DATA.pack._sid !== sid) {
    const sp = await studyPack(sid);
    RV_DATA.pack = Object.assign(sp.pack, { _sid: sid });
    RV_DATA.examples = await api('GET', `/api/review/examples?study=${sid}`);
  }
  RV_DATA.crits = await api('GET', `/api/review/criteria?study=${sid}`);
  RV_DATA.runs = await api('GET', `/api/review/runs?study=${sid}`);
  const ok = RV_DATA.runs.filter((r) => r.status === 'done' && r.records);
  if (!ok.some((r) => r.id === RV.run)) RV.run = ok.length ? ok[0].id : (RV_DATA.runs.find((r) => r.status === 'done') || {}).id || null;
  const run = RV_DATA.runs.find((r) => r.id === RV.run);
  if (run) {
    const keys = Object.keys(run.labels || {});
    if (!keys.includes(RV.cand)) RV.cand = run.baseline || keys[0];
    if (RV.comp && !keys.includes(RV.comp)) RV.comp = '';
    if (!RV.comp && keys.length > 1) RV.comp = keys.find((k) => k !== RV.cand) || '';
    if (RV.cohort !== 'all' && !(run.cohorts || []).includes(RV.cohort)) RV.cohort = 'all';
  }
  if (!RV_DATA.crits.some((c) => c.id === RV.crit)) RV.crit = (RV_DATA.crits[0] || {}).id || null;
}

// 재화 관리표의 「부족」을 셀 기준 사건. 고르지 않았으면 기준의 마지막 기한 달성률 항목(보통 가장 늦은 성장)의 사건.
function rvEvent() {
  const c = (RV_DATA.crits || []).find((x) => x.id === RV.crit);
  if (!c) return null;
  if (RV.event && c.doc.events[RV.event]) return RV.event;
  const rates = c.doc.metrics.filter((m) => m.kind === 'rate_by_deadline' && m.event);
  return rates.length ? rates[rates.length - 1].event : Object.keys(c.doc.events)[0];
}
function rvCurRun() { return (RV_DATA.runs || []).find((r) => r.id === RV.run) || null; }
function rvBody(extra = {}) {
  return Object.assign({ study: RV.sid, run: RV.run, cand: RV.cand, comp: RV.comp || null, cohort: RV.cohort, character: RV.character,
    clock: RV.clock, cycle: RV.clock === 'cycle_minutes' ? Number(RV.cycle) : null, T: Number(RV.T), criteria_id: RV.crit, event: rvEvent() }, extra);
}

function rvRender() {
  const ss = STUDIES || [];
  const pk = RV_DATA.pack;
  const runs = RV_DATA.runs || [];
  const run = rvCurRun();
  const labels = (run && run.labels) || {};
  const actors = Object.entries(pk.actors || {});
  const evalActors = [...new Set(Object.values((pk.policies || {}).groups || {}).map((g) => g.evaluation_actor).filter(Boolean))];
  const chars = evalActors.length ? evalActors : actors.map(([a]) => a).slice(0, 4);
  const cycles = (pk.campaign && pk.campaign.max_cycles) || 1;
  const active = runs.filter((r) => r.status === 'queued' || r.status === 'running');
  const runLabel = (r) => `${r.example ? '[예시] ' : '[내 설정] '}${(r.title || r.id).replace(/^\[예시\] /, '')} · ${r.created || ''}${r.records ? '' : ' · 기록 부족'}`;
  app().innerHTML = `
  <div class="rv">
  <div class="row rv-head"><h1>성장·재화 검토</h1><span class="small muted">${esc(RV_PURPOSE[RV.tab])}</span></div>
  <div class="rv-sel card" id="rv-sel">
    <label class="f">게임<select id="rv-sid">${ss.map((s) => `<option value="${esc(s.id)}" ${s.id === RV.sid ? 'selected' : ''}>${esc(s.label.split('(')[0].trim())}</option>`).join('')}</select></label>
    <label class="f rv-wide">실행 기록<select id="rv-run">${runs.filter((r) => r.status === 'done').map((r) => `<option value="${esc(r.id)}" ${r.id === RV.run ? 'selected' : ''}>${esc(runLabel(r))}</option>`).join('') || '<option value="">(완료된 실행 없음)</option>'}</select></label>
    <label class="f">기준안<select id="rv-cand">${Object.entries(labels).map(([k, l]) => `<option value="${esc(k)}" ${k === RV.cand ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>
    <label class="f">비교안<select id="rv-comp"><option value="">(없음)</option>${Object.entries(labels).filter(([k]) => k !== RV.cand).map(([k, l]) => `<option value="${esc(k)}" ${k === RV.comp ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>
    <label class="f">플레이 그룹<select id="rv-cohort"><option value="all">전체</option>${((run && run.cohorts) || Object.keys(pk.cohorts || {})).map((c) => `<option value="${esc(c)}" ${c === RV.cohort ? 'selected' : ''}>${esc((pk.cohorts[c] || {}).label || c)}</option>`).join('')}</select></label>
    <label class="f">첫 캐릭터<select id="rv-char"><option value="all">전체</option>${chars.map((a) => `<option value="${esc(a)}" ${a === RV.character ? 'selected' : ''}>${esc((pk.actors[a] || {}).name || a)}</option>`).join('')}</select></label>
    <label class="f">시간 기준<select id="rv-clock"><option value="play_minutes" ${RV.clock === 'play_minutes' ? 'selected' : ''}>누적 플레이 분</option><option value="cycle_minutes" ${RV.clock === 'cycle_minutes' ? 'selected' : ''}>회차 진입 후 분</option></select></label>
    ${RV.clock === 'cycle_minutes' ? `<label class="f">회차<select id="rv-cycle">${Array.from({ length: cycles }, (_, i) => i + 1).map((c) => `<option ${c === Number(RV.cycle) ? 'selected' : ''}>${c}</option>`).join('')}</select></label>` : ''}
  </div>
  ${rvRunBadge(run)}
  ${active.length ? `<div class="card" id="rv-active">${active.map((r) => `<div class="rv-prog"><b>${esc(r.title || r.id)}</b> <span class="small muted">${r.status === 'queued' ? '대기 중' : '실행 중'}</span>
    <div class="bar"><div class="fill" style="width:${(r.progress && r.progress.pct) || 0}%"></div></div><span class="small">${(r.progress && r.progress.pct) || 0}%</span>
    <button class="small" data-cancel="${esc(r.id)}">취소</button></div>`).join('')}</div>` : ''}
  ${tabsHtml('rv-tabs', RV_TABS, RV.tab)}
  <div id="rv-body">${run && run.records ? '<p class="muted">계산 중…</p>' : rvEmpty(run)}</div>
  </div>`;
  const set = (k, v, reload) => { RV[k] = v; rvSave(); (reload ? rvLoadStudy().then(rvRender) : Promise.resolve(rvRender())); };
  $('#rv-sid').onchange = (e) => { RV.sid = e.target.value; RV.run = null; RV.character = 'all'; set('sid', e.target.value, true); };
  if ($('#rv-run')) $('#rv-run').onchange = (e) => { RV.run = e.target.value; RV.cand = null; RV.comp = ''; set('run', e.target.value, true); };
  $('#rv-cand').onchange = (e) => { if (RV.comp === e.target.value) RV.comp = ''; set('cand', e.target.value); };
  $('#rv-comp').onchange = (e) => set('comp', e.target.value);
  $('#rv-cohort').onchange = (e) => set('cohort', e.target.value);
  $('#rv-char').onchange = (e) => set('character', e.target.value);
  $('#rv-clock').onchange = (e) => set('clock', e.target.value);
  if ($('#rv-cycle')) $('#rv-cycle').onchange = (e) => set('cycle', Number(e.target.value));
  bindTabs('rv-tabs', (t) => { RV.scroll[RV.tab] = window.scrollY; location.hash = `#/review/${t}`; });
  $$('[data-cancel]').forEach((b) => { b.onclick = async () => { await api('POST', `/api/runs/${b.dataset.cancel}/cancel`); toast('취소를 요청했어요'); rvPoll(true); }; });
  $$('[data-example]').forEach((b) => { b.onclick = () => rvExample(b.dataset.example); });
  if ($('#rv-draft-run')) $('#rv-draft-run').onclick = () => rvDraftRun(run);
  if (active.length) rvPoll();
  if (run && run.records) {
    const f = { targets: rvTargets, wallet: rvWallet, actors: rvActors }[RV.tab];
    f().then(() => { if (RV.scroll[RV.tab]) window.scrollTo(0, RV.scroll[RV.tab]); }).catch((e) => rvError(e));
  }
}

function rvRunBadge(run) {
  if (!run) return '';
  const styles = [...new Set(Object.values(run.styles || {}))];
  const STY = (RV_DATA.examples || {}).styles || {};
  return `<div class="rv-mode small" id="rv-mode">
    <span class="badge rv-modebadge" data-mode="linked">자동 플레이 재실행</span>
    ${run.example ? '<span class="badge rv-ex" title="저장된 예시 후보(오버레이)로 실제 엔진을 돌린 결과예요. 내가 고친 게임 데이터의 결과가 아니에요.">예시 실행</span>' : '<span class="badge rv-mine">내 설정 실행</span>'}
    <span>시드 ${esc((run.seeds || []).join('·'))} × ${esc(run.runs)}명 · 성향 ${esc(styles.map((s) => STY[s] || s).join('·') || '기본')} ·
    게임 데이터 ${esc((run.base_pack || {}).id || '')} ${esc((run.base_pack || {}).version || '')} · ${esc(((run.engine || {}).commit || '').slice(0, 7))} · ${esc(run.created || '')}</span>
    <a href="#/runs/${esc(run.id)}">실행 기록</a> · <a href="#/results/run:${esc(run.id)}">결과</a>
    <button class="small" id="rv-draft-run">내 변경안과 비교 실행</button></div>`;
}

function rvEmpty(run) {
  const ex = (RV_DATA.examples || {}).presets || [];
  const why = run && !run.records ? `<div class="warn">이 실행은 표본별 거래·성장 기록을 남기기 전에 만들어졌어요. 기준을 판정하려면 같은 조건으로 다시 실행하세요.
    <button id="rv-rerun" data-rerun="${esc(run.id)}">같은 조건으로 다시 실행</button></div>` : '';
  setTimeout(() => { const b = $('#rv-rerun'); if (b) b.onclick = async () => { await api('POST', `/api/runs/${b.dataset.rerun}/rerun`); toast('다시 실행을 시작했어요'); await rvLoadStudy(); rvRender(); }; });
  return `<div class="card" id="rv-empty"><h2>아직 검토할 기록이 없어요</h2>${why}
    <p class="small">자동 플레이를 실제로 돌려 표본별 기록을 남겨야 기준과 재화를 볼 수 있어요.</p>
    ${ex.map((p) => `<div class="row"><button class="primary" data-example="${esc(p.id)}">예시 실행: ${esc(p.label)}</button></div>`).join('')}
    <div class="row"><a class="btnlike" href="#/new/${esc(RV.sid)}">내 설정으로 실행(새 실험)</a></div>
    <p class="small muted">${esc((RV_DATA.examples || {}).note || '')}</p></div>`;
}

// 게임 데이터 표·지도에서 저장한 변경안을 원본과 같은 시드·표본·그룹으로 자동 플레이 재실행해 비교한다.
async function rvDraftRun(run) {
  const drafts = await api('GET', `/api/drafts?study=${RV.sid}`);
  dlgOpen(`<h3>내 변경안과 비교 실행</h3>
    <div class="small muted">원본(기준)과 고른 변경안을 지금 보고 있는 실행과 같은 시드 ${esc((run.seeds || []).join('·'))} × ${esc(run.runs)}명, 같은 플레이 그룹으로 다시 실행해요. 보상·비용·정책을 바꿨다면 이렇게 다시 실행해야 결과가 바뀌어요.</div>
    ${drafts.length ? `<div class="rv-drafts">${drafts.map((d) => `<label class="f"><span><input type="checkbox" value="${esc(d.id)}"> ${esc(d.project || d.name)} <span class="small muted">변경 ${d.changes ?? '-'} · ${esc(d.updated)}</span></span></label>`).join('')}</div>`
      : '<div class="warn">저장한 변경안이 없어요. 게임 데이터 표에서 「새 프로젝트」로 만들어 저장하세요.</div>'}
    <div class="ferr" id="rv-dr-err"></div>
    <div class="row"><button class="primary" id="rv-dr-go" ${drafts.length ? '' : 'disabled'}>실행</button><button id="rv-dr-x">닫기</button></div>`, (box, close) => {
    $('#rv-dr-x').onclick = close;
    $('#rv-dr-go').onclick = async () => {
      const ids = $$('.rv-drafts input:checked', box).map((i) => i.value);
      if (!ids.length) { $('#rv-dr-err').textContent = '변경안을 하나 이상 고르세요'; return; }
      const cands = [{ key: 'BASE', label: '원본(수정 전)', patch: {} }].concat(ids.map((id, i) => ({ key: `D${i + 1}`, label: (drafts.find((d) => d.id === id).project || '변경안').slice(0, 80), draft: id })));
      try {
        const st = await api('POST', '/api/runs', { study: RV.sid, baseline: 'BASE', candidates: cands, cohorts: run.cohorts, modes: ['linked'], runs: run.runs, seeds: run.seeds,
          experiment_type: 'linked_unlock', records: true, title: `변경안 비교: ${cands.slice(1).map((c) => c.label).join(', ')}`.slice(0, 100) });
        close(); RV.run = st.id; RV.cand = null; RV.comp = ''; rvSave(); toast('실행을 시작했어요'); rvGoTargets();
      } catch (e) { $('#rv-dr-err').textContent = e.message + ((e.data && e.data.candidate_errors) ? ' — ' + JSON.stringify(e.data.candidate_errors).slice(0, 300) : ''); }
    };
  }, '내 변경안과 비교 실행');
}

// 새 실행을 시작하면 성장 기준표로(끝나면 후보별 판정이 바로 보인다)
async function rvGoTargets() {
  await rvLoadStudy();
  if (location.hash === '#/review/targets') rvRender(); else location.hash = '#/review/targets';
}

async function rvExample(preset) {
  try {
    const st = await api('POST', '/api/review/example_run', { study: RV.sid, preset });
    toast('예시 실행을 시작했어요');
    RV.run = st.id; rvSave();
    await rvLoadStudy(); rvRender();
  } catch (e) { toast(e.message); }
}

function rvPoll(now) {
  clearTimeout(RV_DATA.poll);
  RV_DATA.poll = setTimeout(async () => {
    if (currentPage() !== 'review') return;
    const before = (RV_DATA.runs || []).filter((r) => r.status === 'running' || r.status === 'queued').map((r) => r.id);
    RV_DATA.runs = await api('GET', `/api/review/runs?study=${RV.sid}`);
    const still = RV_DATA.runs.filter((r) => r.status === 'running' || r.status === 'queued');
    const done = before.filter((id) => !still.some((r) => r.id === id));
    if (done.length) {
      const fin = RV_DATA.runs.find((r) => r.id === done[0]);
      if (fin && fin.status === 'done' && fin.records) { RV.run = fin.id; RV.cand = null; RV.comp = ''; toast('실행이 끝났어요'); }
      await rvLoadStudy(); rvRender(); return;
    }
    still.forEach((r) => { const el = $(`[data-cancel="${r.id}"]`); if (el) { const box = el.closest('.rv-prog'); const p = (r.progress && r.progress.pct) || 0; box.querySelector('.fill').style.width = p + '%'; box.querySelector('.bar + .small').textContent = p + '%'; } });
    if (still.length) rvPoll();
  }, now ? 50 : 1500);
}

function rvError(e) {
  const b = $('#rv-body'); if (!b) return;
  const errs = (e.data && e.data.errors) || [];
  b.innerHTML = `<div class="errbox" id="rv-err"><b>${esc(e.message)}</b>${errs.length ? `<ul>${errs.map((x) => `<li><code>${esc(x.path)}</code> ${esc(x.message)}</li>`).join('')}</ul>` : ''}
    ${e.data && e.data.needs_rerun ? `<div><button id="rv-rerun2">같은 조건으로 다시 실행</button></div>` : ''}</div>`;
  const rr = $('#rv-rerun2'); if (rr) rr.onclick = async () => { await api('POST', `/api/runs/${RV.run}/rerun`); toast('다시 실행을 시작했어요'); await rvLoadStudy(); rvRender(); };
}

// 결과 화면의 「성장·재화 검토에서 보기」: 그 실행을 고른 채로 연다
document.addEventListener('click', (e) => {
  const a = e.target.closest && e.target.closest('#r-to-review');
  if (!a) return;
  Object.assign(RV, { run: a.dataset.run, cand: null, comp: '' }); rvSave();
});

// ------------------------------------------------------------ ① 성장 기준표
async function rvTargets() {
  const body = $('#rv-body');
  const crits = RV_DATA.crits || [];
  const crit = crits.find((c) => c.id === RV.crit);
  const goals = Object.entries(RV_DATA.pack.goals || {});
  const head = `<div class="row rv-crit" id="rv-crit">
      <label class="f rv-wide">검토 기준<select id="rv-crit-sel">${crits.map((c) => `<option value="${esc(c.id)}" ${c.id === RV.crit ? 'selected' : ''}>${c.example ? '[예시] ' : ''}${esc(c.label)} · v${c.revision}</option>`).join('')}</select></label>
      <button id="rv-crit-new">새 기준</button><button id="rv-crit-edit">${crit && crit.example ? '고쳐서 사본 저장' : '편집'}</button><button id="rv-crit-copy">복사</button>
      ${crit && !crit.example ? '<button id="rv-crit-del">삭제</button>' : ''}
      <label class="f">게임 목표에서 가져오기<select id="rv-goal"><option value="">(고르기)</option>${goals.map(([g, d]) => `<option value="${esc(g)}">${esc(g)} ${esc(d.name || '')}</option>`).join('')}</select></label>
      <button id="rv-csv">CSV 내보내기</button></div>
    <div class="small muted">기준은 게임 진행 조건과 별개예요. 기준을 바꾸면 저장된 같은 기록으로 다시 계산하고(플레이·거래·회차 진입은 그대로), 보상·비용·정책을 바꾸면 다시 실행해야 해요.</div>`;
  if (!crit) { body.innerHTML = head + '<div class="card muted">기준이 없어요. 「새 기준」을 누르세요.</div>'; rvBindCrit(null); return; }
  const res = await api('POST', '/api/review/evaluate', rvBody());
  const r = res.result, names = res.names, meta = res.meta;
  const mets = r.metrics;
  const cards = mets.map((m) => `<div class="card rv-card" data-metric="${esc(m.key)}">
      <div class="row rv-card-h"><b>${esc(m.label)}</b>${rvBadge(m.verdict, m.verdict_label)}</div>
      <div class="rv-big">${rvFmt(m, m.value)}${m.lo != null && m.hi != null && m.lo !== m.hi ? `<span class="small muted"> (${rvFmt(m, m.lo)}~${rvFmt(m, m.hi)})</span>` : ''}
        <span class="small muted">${m.achieved != null ? `${m.achieved}명` : m.same != null ? `${m.same}명` : ''} / ${m.n}명</span></div>
      <div class="small muted">목표: ${esc(rvTarget(m))}${m.required ? '' : ' · 참고'}</div>
      ${m.times ? `<div class="small">완료 시각 P10/P50/P90: ${num(m.times.p10, 0)} / ${num(m.times.p50, 0)} / ${num(m.times.p90, 0)}분</div>` : ''}
      ${m.p10 != null && m.kind === 'median_delay' ? `<div class="small">사람별 간격 P10/P90: ${num(m.p10, 0)} / ${num(m.p90, 0)}분${m.incomplete ? ` · 끝까지 못 간 ${m.incomplete}명` : ''}</div>` : ''}
      ${m.unresolved ? `<div class="small muted">관측이 끝나 판단 못 한 ${m.unresolved}명은 실패로 세지 않아요(범위로 표시).</div>` : ''}
      ${m.target_diff != null ? '' : ''}</div>`).join('');
  const cands = Object.keys(res.by_candidate);
  const ctable = `<div class="card"><h2>후보별 판정</h2>${tw(`<table id="rv-cand-table"><thead><tr><th>후보</th>${mets.map((m) => `<th class="num">${esc(m.label)}</th>`).join('')}<th>판정</th><th>검토할 이유</th></tr></thead><tbody>
    ${cands.map((k) => { const x = res.by_candidate[k]; const bad = x.metrics.filter((m) => m.verdict !== 'in' && m.verdict !== 'measure');
      return `<tr class="click ${k === RV.cand ? 'sel' : ''}" data-cand="${esc(k)}"><td><b>${esc((meta.labels || {})[k] || k)}</b>${k === meta.baseline ? ' <span class="tag">기준</span>' : ''}</td>
      ${x.metrics.map((m) => `<td class="num">${rvFmt(m, m.value)}<div>${rvBadge(m.verdict, m.verdict_label)}</div></td>`).join('')}
      <td>${rvBadge(x.overall, x.overall_label)}</td><td class="small">${bad.map((m) => `${esc(m.label)} ${esc(m.verdict_label)}`).join(' · ') || '모든 항목 충족'}</td></tr>`; }).join('')}</tbody></table>`)}
    <div class="small muted">행을 누르면 기준안이 바뀌어요. 같은 시드·같은 표본 번호로 비교한 결과예요.</div></div>`;
  const delay = mets.find((m) => m.kind === 'median_delay' && m.buckets);
  const bk = delay ? Object.entries(delay.buckets) : [];
  const bmax = Math.max(1, ...bk.map(([, v]) => v));
  const hist = delay ? `<div class="card rv-half" id="rv-hist"><h2>${esc(delay.label)}: 사람별 간격</h2>
    ${bk.map(([k, v]) => `<div class="rv-hrow"><span>${k === '0' ? '같은 시각' : k + '분'}</span><div class="bar"><div class="fill ${k === '0' ? 'warnfill' : ''}" style="width:${(v / bmax) * 100}%"></div></div><b>${v}명</b></div>`).join('')}
    <div class="small muted">중앙값은 사람마다 두 시각의 차이를 먼저 구한 뒤 계산해요(평균끼리 빼지 않아요).</div></div>` : '';
  const rate = mets.filter((m) => m.kind === 'rate_by_deadline' && m.failed).sort((a, b) => b.failed - a.failed)[0];
  const causes = rate ? `<div class="card rv-half" id="rv-causes"><div class="row"><h2>${esc(rate.label)}: 기한 안에 못 한 ${rate.failed}명</h2></div>
    <div class="rv-tiles">${Object.entries(rate.causes || {}).map(([c, n]) => `<div class="rv-tile"><span class="small">${esc(RV_CAUSE[c] || c)}</span><b>${n}명</b></div>`).join('')}</div>
    <ul class="small">${(rate.cause_detail || []).map((d) => `<li>${esc(RV_CAUSE[d.cause] || d.cause)} · ${esc(rvName(names, 'investments', d.investment))} ${d.n}명</li>`).join('')}</ul>
    ${Object.entries(rate.short_currencies || {}).map(([c, n]) => `<a href="#/review/wallet/${esc(c)}" class="rv-link" data-cur="${esc(c)}" data-event="${esc(rvEventOf(rate.key))}">${esc(rvName(names, 'currencies', c))} 부족 ${n}명 → 재화 관리표에서 보기</a>`).join(' ')}
    <div class="small muted">사람마다 가장 앞 단계의 원인 하나만 세요(미진입 → 관측 끝 → 선행 → 비용 → 보류 → 미장착 → 능력치).</div></div>` : '';
  body.innerHTML = head + `<div class="rv-cards">${cards}</div>${ctable}<div class="rv-two">${hist}${causes}</div>
    <div class="small muted rv-foot">기준 ${esc(r.label)} v${esc(r.revision ?? '-')} · 대상 ${r.population}명 · ${esc(meta.mode_label)}</div>`;
  $$('.rv-link[data-event]').forEach((a) => { a.addEventListener('click', () => { RV.event = a.dataset.event; RV.T = rate.deadline ?? RV.T; rvSave(); }); });
  bindRows('#rv-cand-table tr[data-cand]', (tr) => { RV.cand = tr.dataset.cand; if (RV.comp === RV.cand) RV.comp = ''; rvSave(); rvRender(); });
  rvBindCrit(crit);
}

function rvEventOf(metricKey) {
  const c = (RV_DATA.crits || []).find((x) => x.id === RV.crit);
  const m = c && c.doc.metrics.find((x) => x.key === metricKey);
  return (m && m.event) || '';
}

function rvBindCrit(crit) {
  $('#rv-crit-sel') && ($('#rv-crit-sel').onchange = (e) => { RV.crit = e.target.value; rvSave(); rvRender(); });
  $('#rv-crit-new').onclick = () => rvCritEditor(null);
  if (crit) {
    $('#rv-crit-edit').onclick = () => rvCritEditor(crit);
    $('#rv-crit-copy').onclick = async () => { const d = await api('POST', `/api/review/criteria/${crit.id}/copy`, { study: RV.sid }); RV.crit = d.id; toast('사본을 만들었어요'); await rvLoadStudy(); rvRender(); };
    const del = $('#rv-crit-del');
    if (del) del.onclick = async () => { if (!confirm(`「${crit.label}」 기준을 지울까요? 실행 기록과 게임 데이터는 바뀌지 않아요.`)) return; await api('DELETE', `/api/review/criteria/${crit.id}`); RV.crit = null; await rvLoadStudy(); rvRender(); };
    $('#rv-csv').onclick = () => downloadPost('/api/review/export.csv', rvBody(), `review_${RV.run}.csv`).catch((e) => toast(e.message));
  }
  $('#rv-goal').onchange = async (e) => { if (!e.target.value) return; const doc = await api('GET', `/api/review/from_goal?study=${RV.sid}&goal=${encodeURIComponent(e.target.value)}`); rvCritEditor(null, doc); };
}

// 기준 편집 창: 자주 쓰는 칸은 양식, 묶음 조건(전부/하나 이상 중첩)은 고급(JSON)에서.
function rvCritEditor(crit, preset) {
  const pk = RV_DATA.pack;
  const doc = clone(preset || (crit ? crit.doc : { format: 'review-criteria/1', label: '', population: { subject: 'first_character' },
    events: { done: { label: '', event: 'first_invested', investment: Object.keys(pk.investments)[0] } },
    metrics: [{ key: 'rate', label: '', kind: 'rate_by_deadline', event: 'done', clock: 'play_minutes', deadline_inclusive: 150, unit: 'ratio', min: 0.8, required: true }] }));
  const opt = (coll, sel, blank) => `${blank ? '<option value="">(없음)</option>' : ''}${Object.entries(pk[coll] || {}).map(([k, d]) => `<option value="${esc(k)}" ${k === sel ? 'selected' : ''}>${esc(d.name || d.label || k)} · ${esc(k)}</option>`).join('')}`;
  const optList = (arr, sel) => arr.map(([k, l]) => `<option value="${esc(k)}" ${k === sel ? 'selected' : ''}>${esc(l)}</option>`).join('');
  const condRow = (c, ei, ci) => {
    const t = c.type;
    const f = [];
    if (['invested', 'mod_equipped', 'cost_ready'].includes(t)) f.push(`<select data-c="investment">${opt('investments', c.investment)}</select>`);
    if (t === 'stat') f.push(`<select data-c="stat">${opt('stats', c.stat)}</select><input data-c="lines" placeholder="계통(쉼표)" value="${esc((c.lines || []).join(','))}"><input data-c="min" type="number" value="${esc(c.min ?? 1)}" title="최소">`);
    if (['earned', 'balance'].includes(t)) f.push(`<select data-c="currency">${opt('currencies', c.currency)}</select><input data-c="min" type="number" value="${esc(c.min ?? 1)}" title="최소"><input data-c="cycle" type="number" placeholder="회차(선택)" value="${esc(c.cycle ?? '')}">`);
    if (['learned', 'equipped_action'].includes(t)) f.push(`<select data-c="action">${opt('actions', c.action)}</select>`);
    if (t === 'build') f.push(`<select data-c="build">${opt('builds', c.build)}</select>`);
    if (t === 'actor_unlocked') f.push(`<select data-c="actor">${opt('actors', c.actor)}</select>`);
    if (t === 'milestone') f.push(`<select data-c="milestone">${(pk.milestones || []).map((m) => `<option value="${esc(m.id)}" ${m.id === c.milestone ? 'selected' : ''}>${esc(m.id)} ${esc(m.name)}</option>`).join('')}</select>`);
    if (t === 'cycle_entered') f.push(`<input data-c="cycle" type="number" min="1" value="${esc(c.cycle ?? 2)}">`);
    if (['all', 'any'].includes(t)) f.push('<span class="small muted">묶음 조건은 고급(JSON)에서 고쳐요</span>');
    return `<div class="rv-cond" data-ei="${ei}" data-ci="${ci}"><select data-c="type">${optList(Object.entries(RV_COND).concat([['all', '전부(묶음)'], ['any', '하나 이상(묶음)']]), t)}</select>${f.join('')}<button class="link" data-cdel>빼기</button></div>`;
  };
  const evHtml = () => Object.entries(doc.events).map(([k, e], ei) => `<div class="rv-ev card" data-ev="${esc(k)}">
      <div class="row"><label class="f">사건 키<input data-e="key" value="${esc(k)}"></label><label class="f rv-wide">이름<input data-e="label" value="${esc(e.label || '')}"></label>
      <label class="f">종류<select data-e="event">${optList([['first_invested', '이 성장을 처음 완료'], ['first_all_true', '조건을 모두 처음 만족'], ['first_any_true', '조건 중 하나를 처음 만족']], e.event)}</select></label>
      ${e.event === 'first_invested' ? `<label class="f">성장<select data-e="investment">${opt('investments', e.investment)}</select></label>` : ''}<button class="link" data-edel>사건 빼기</button></div>
      ${e.event !== 'first_invested' ? `${(e.all || e.any || []).map((c, ci) => condRow(c, k, ci)).join('')}<button class="small" data-cadd="${esc(k)}">조건 더하기</button>` : ''}
      <div class="ferr" data-err="events.${esc(k)}"></div></div>`).join('');
  const evOpts = (sel) => Object.keys(doc.events).map((k) => `<option value="${esc(k)}" ${k === sel ? 'selected' : ''}>${esc(doc.events[k].label || k)}</option>`).join('');
  const pctv = (v) => (v == null ? '' : Math.round(v * 1000) / 10);
  const mHtml = () => doc.metrics.map((m, i) => `<div class="rv-met card" data-mi="${i}"><div class="row">
      <label class="f rv-wide">이름<input data-m="label" value="${esc(m.label || '')}"></label>
      <label class="f">종류<select data-m="kind">${optList(Object.entries(RV_METRIC_KIND), m.kind)}</select></label>
      ${['median_delay', 'same_timestamp_rate'].includes(m.kind) ? `<label class="f">먼저<select data-m="start">${evOpts(m.start)}</select></label><label class="f">나중<select data-m="end">${evOpts(m.end)}</select></label>`
        : `<label class="f">사건<select data-m="event">${evOpts(m.event)}</select></label>`}
      <label class="f">시간 기준<select data-m="clock">${optList(Object.entries(RV_CLOCK), m.clock || 'play_minutes')}</select></label>
      ${m.clock === 'cycle_minutes' ? `<label class="f">회차<input data-m="cycle" type="number" min="1" value="${esc(m.cycle ?? 2)}"></label>` : ''}
      ${m.clock === 'since' ? `<label class="f">기준 사건<select data-m="since">${evOpts(m.since)}</select></label>` : ''}
      ${m.kind === 'rate_by_deadline' || m.kind === 'shortage_rate' || m.kind === 'value_at' ? `<label class="f">기한(포함)<input data-m="deadline_inclusive" type="number" value="${esc(m.deadline_inclusive ?? 150)}"></label>` : ''}
      <label class="f">최소${m.unit === 'ratio' || !m.unit ? '(%)' : '(분)'}<input data-m="min" type="number" value="${esc(m.unit === 'minutes' ? m.min ?? '' : pctv(m.min))}"></label>
      <label class="f">최대${m.unit === 'ratio' || !m.unit ? '(%)' : '(분)'}<input data-m="max" type="number" value="${esc(m.unit === 'minutes' ? m.max ?? '' : pctv(m.max))}"></label>
      <label class="f"><span><input type="checkbox" data-m="required" ${m.required !== false ? 'checked' : ''}> 필수</span></label>
      <button class="link" data-mdel>항목 빼기</button></div><div class="ferr" data-err="metrics[${i}]"></div></div>`).join('');
  const popHtml = () => { const p = doc.population || {}; return `<div class="row">
      <label class="f">플레이 그룹<select data-p="cohorts"><option value="">전체</option>${Object.entries(pk.cohorts).map(([c, d]) => `<option value="${esc(c)}" ${(p.cohorts || [])[0] === c ? 'selected' : ''}>${esc(d.label || c)}</option>`).join('')}</select></label>
      <label class="f">첫 캐릭터<select data-p="characters"><option value="">전체</option>${Object.entries(pk.actors || {}).map(([a, d]) => `<option value="${esc(a)}" ${(p.characters || [])[0] === a ? 'selected' : ''}>${esc(d.name || a)}</option>`).join('')}</select></label>
      <label class="f">플레이 성향<select data-p="style"><option value="">전체</option>${Object.entries((RV_DATA.examples || {}).styles || {}).map(([s, l]) => `<option value="${esc(s)}" ${p.style === s ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>
      <label class="f">회차 진입자만<input data-p="cycle_entrants" type="number" min="1" placeholder="회차" value="${esc(p.cycle_entrants ?? '')}"></label>
      <label class="f">이 성장 완료자만<select data-p="completed"><option value="">(없음)</option>${opt('investments', (p.completed || [])[0])}</select></label></div>`; };
  const draw = (box) => {
    $('.rv-ed', box).innerHTML = `<label class="f rv-wide">기준 이름<input id="rv-ed-label" value="${esc(doc.label || '')}"></label><div class="ferr" data-err="label"></div>
      <h3>대상</h3>${popHtml()}<h3>사건(언제 이뤘다고 볼지)</h3>${evHtml()}<button id="rv-ev-add">사건 더하기</button>
      <h3>측정 항목</h3>${mHtml()}<button id="rv-m-add">측정 항목 더하기</button>
      <details><summary class="small">고급 · JSON으로 보기/고치기</summary><textarea id="rv-ed-json" rows="10">${esc(JSON.stringify(doc, null, 1))}</textarea><button id="rv-ed-json-apply" class="small">JSON 적용</button></details>`;
    bindEd(box);
  };
  const readForm = (box) => {
    doc.label = $('#rv-ed-label', box).value;
    const p = doc.population = Object.assign({}, doc.population || {});
    $$('[data-p]', box).forEach((el) => { const k = el.dataset.p, v = el.value; delete p[k];
      if (!v) return; if (k === 'cohorts' || k === 'characters' || k === 'completed') p[k] = [v]; else if (k === 'cycle_entrants') p[k] = Number(v); else p[k] = v; });
    const evs = {};
    $$('.rv-ev', box).forEach((el) => {
      const old = doc.events[el.dataset.ev] || {};
      const key = $('[data-e=key]', el).value.trim() || el.dataset.ev;
      const e = { label: $('[data-e=label]', el).value, event: $('[data-e=event]', el).value };
      if (e.event === 'first_invested') e.investment = ($('[data-e=investment]', el) || {}).value || old.investment || Object.keys(pk.investments)[0];
      else {
        const lst = (old.all || old.any || []).map((c) => clone(c));
        $$('.rv-cond', el).forEach((ce) => { const ci = Number(ce.dataset.ci); const c = lst[ci] || {}; const nt = $('[data-c=type]', ce).value;
          if (nt !== c.type) { lst[ci] = { type: nt }; return; }
          $$('[data-c]', ce).forEach((i) => { const k = i.dataset.c; if (k === 'type') return; const v = i.value;
            if (k === 'lines') c.lines = v ? v.split(',').map((s) => s.trim()).filter(Boolean) : [];
            else if (k === 'min' || k === 'cycle') { if (v === '') delete c[k]; else c[k] = Number(v); } else c[k] = v; });
          lst[ci] = c; });
        e[e.event === 'first_all_true' ? 'all' : 'any'] = lst;
      }
      evs[key] = e;
      if (key !== el.dataset.ev) doc.metrics.forEach((m) => ['event', 'start', 'end', 'since'].forEach((r) => { if (m[r] === el.dataset.ev) m[r] = key; }));
    });
    doc.events = evs;
    $$('.rv-met', box).forEach((el) => {
      const m = doc.metrics[Number(el.dataset.mi)];
      $$('[data-m]', el).forEach((i) => { const k = i.dataset.m;
        if (k === 'required') { m.required = i.checked; return; }
        const v = i.value;
        if (['min', 'max'].includes(k)) { if (v === '') delete m[k]; else m[k] = m.unit === 'minutes' ? Number(v) : Number(v) / 100; }
        else if (['cycle', 'deadline_inclusive'].includes(k)) { if (v === '') delete m[k]; else m[k] = Number(v); }
        else m[k] = v; });
      m.unit = m.kind === 'median_delay' ? 'minutes' : m.kind === 'value_at' ? 'value' : 'ratio';
      if (['median_delay', 'same_timestamp_rate'].includes(m.kind)) { delete m.event; delete m.deadline_inclusive; m.start = m.start || Object.keys(doc.events)[0]; m.end = m.end || Object.keys(doc.events).slice(-1)[0]; m.window = m.window || 'entire_run'; }
      else { delete m.start; delete m.end; m.event = m.event || Object.keys(doc.events)[0]; }
      if (m.clock !== 'cycle_minutes') delete m.cycle;
      if (m.clock !== 'since') delete m.since;
      if (!m.key) m.key = 'm' + Math.random().toString(36).slice(2, 7);
    });
  };
  const bindEd = (box) => {
    const re = () => { readForm(box); draw(box); };
    $$('select, input[type=checkbox]', $('.rv-ed', box)).forEach((s) => { if (s.dataset.c === 'type' || s.dataset.e === 'event' || s.dataset.m === 'kind' || s.dataset.m === 'clock') s.onchange = re; });
    $('#rv-ev-add', box).onclick = () => { readForm(box); let k = 1; while (doc.events[`ev${k}`]) k++; doc.events[`ev${k}`] = { label: '', event: 'first_all_true', all: [{ type: 'invested', investment: Object.keys(pk.investments)[0] }] }; draw(box); };
    $('#rv-m-add', box).onclick = () => { readForm(box); doc.metrics.push({ key: `m${doc.metrics.length + 1}`, label: '', kind: 'rate_by_deadline', event: Object.keys(doc.events)[0], clock: 'play_minutes', deadline_inclusive: 150, unit: 'ratio', required: true }); draw(box); };
    $$('[data-cadd]', box).forEach((b) => { b.onclick = () => { readForm(box); const e = doc.events[b.dataset.cadd]; (e.all || e.any).push({ type: 'invested', investment: Object.keys(pk.investments)[0] }); draw(box); }; });
    $$('[data-cdel]', box).forEach((b) => { b.onclick = () => { readForm(box); const ce = b.closest('.rv-cond'); const e = doc.events[ce.dataset.ei] || doc.events[Object.keys(doc.events)[0]]; (e.all || e.any).splice(Number(ce.dataset.ci), 1); draw(box); }; });
    $$('[data-edel]', box).forEach((b) => { b.onclick = () => { readForm(box); delete doc.events[b.closest('.rv-ev').dataset.ev]; draw(box); }; });
    $$('[data-mdel]', box).forEach((b) => { b.onclick = () => { readForm(box); doc.metrics.splice(Number(b.closest('.rv-met').dataset.mi), 1); draw(box); }; });
    $('#rv-ed-json-apply', box).onclick = () => { try { Object.assign(doc, JSON.parse($('#rv-ed-json', box).value)); draw(box); } catch (e) { toast('JSON을 읽을 수 없어요: ' + e.message); } };
  };
  const showErrs = (box, errs) => {
    $$('.ferr', box).forEach((e) => { e.textContent = ''; });
    const left = [];
    errs.forEach((x) => { const path = x.path || '';
      const el = $$('[data-err]', box).filter((e) => path === e.dataset.err || path.startsWith(e.dataset.err + '.') || path.startsWith(e.dataset.err + '[')).pop();
      if (el) el.textContent += (el.textContent ? ' · ' : '') + `${x.message}`; else left.push(`${path}: ${x.message}`); });
    $('#rv-ed-err', box).textContent = left.join(' / ');
  };
  dlgOpen(`<h3>${crit ? (crit.example ? '예시 기준 고치기(사본으로 저장)' : `기준 편집 · v${crit.revision}`) : '새 검토 기준'}</h3>
    <div class="small muted">저장된 기록으로 다시 판정만 해요. 자동 플레이·거래·회차 진입은 바뀌지 않아요. 관측이 끝나 모르는 사람은 실패로 세지 않아요.</div>
    <div class="rv-ed"></div><div class="ferr" id="rv-ed-err"></div>
    <div class="row"><button class="primary" id="rv-ed-save">저장하고 다시 계산</button><button id="rv-ed-check">검사만</button><button id="rv-ed-cancel">닫기</button></div>`, (box, close) => {
    draw(box);
    $('#rv-ed-cancel', box).onclick = close;
    $('#rv-ed-check', box).onclick = async () => { readForm(box); const r = await api('POST', '/api/review/check', { study: RV.sid, doc }); showErrs(box, r.errors); if (r.ok) toast('문제 없어요'); };
    $('#rv-ed-save', box).onclick = async () => {
      readForm(box);
      try {
        const d = await api('POST', '/api/review/criteria', { study: RV.sid, doc, id: crit && !crit.example ? crit.id : null, from: crit && crit.example ? crit.id : null });
        RV.crit = d.id; rvSave(); close(); toast(`저장했어요(v${d.revision}). 같은 기록으로 다시 계산했어요.`);
        await rvLoadStudy(); rvRender();
      } catch (e) { showErrs(box, (e.data && e.data.errors) || [{ path: '', message: e.message }]); }
    };
  }, '검토 기준 편집');
}

// ------------------------------------------------------------ ② 재화 관리표
async function rvWallet() {
  const body = $('#rv-body');
  const res = await api('POST', '/api/review/wallet', rvBody());
  const t = res.table, c2 = res.compare, names = res.names, pk = RV_DATA.pack;
  const compRow = (cur) => (c2 ? c2.rows.find((r) => r.currency === cur) : null);
  const groups = {};
  t.rows.forEach((r) => { (groups[r.kind] = groups[r.kind] || []).push(r); });
  if (!RV.cur || !t.rows.some((r) => r.currency === RV.cur)) RV.cur = (t.rows.find((r) => r.kind === 'material' && r.spent) || t.rows[0]).currency;
  const cell = (r, k, d = 2) => { const v = r[k]; const o = compRow(r.currency); return `<td class="num nowrap">${v == null ? '—' : num(v, d)}${o && o[k] != null && Math.abs(o[k] - (v || 0)) > 1e-9 ? `<div class="small rv-comp">${num(o[k], d)}</div>` : ''}</td>`; };
  const tbl = `<table id="rv-wallet-table"><thead><tr><th>항목</th><th class="num">획득</th><th class="num">소비</th><th class="num">잔량</th><th class="num">잔고 0</th><th class="num">부족</th></tr></thead><tbody>
    ${['currency', 'material', 'progress'].filter((k) => groups[k]).map((k) => `<tr class="rv-grp"><td colspan="6">${RV_KIND[k]}</td></tr>
      ${groups[k].map((r) => `<tr class="click ${r.currency === RV.cur ? 'sel' : ''}" data-cur="${esc(r.currency)}"><td><b>${esc(r.name)}</b>${r.origin ? `<span class="small muted"> · ${esc(rvName(names, 'regions', r.origin))}</span>` : ''}</td>
        ${cell(r, 'earned')}${r.kind === 'progress' ? '<td class="num">—</td>' : cell(r, 'spent')}${cell(r, 'balance')}<td class="num nowrap">${r.kind === 'progress' ? '—' : r.zero + '명'}</td><td class="num nowrap">${r.kind === 'progress' ? '—' : r.short + '명'}</td></tr>`).join('')}`).join('')}
    ${res.items.length ? `<tr class="rv-grp"><td colspan="6">보유 조건 아이템(쓰지 않고 가지고만 있으면 되는 것)</td></tr>${res.items.map((it) => `<tr data-item="${esc(it.item)}"><td>${esc(it.name)}<div class="small muted">${it.used_by.length ? `${it.used_by.map((i) => esc(rvName(names, 'investments', i))).join(', ')}의 조건` : '성장 비용·조건에 쓰이지 않음(진행·해금 표시)'}</div></td><td class="num" colspan="3">${it.recorded ? `${it.holders}명 보유` : '기록 없음'}</td><td class="num" colspan="2">${it.observed}명 중</td></tr>`).join('')}` : ''}
  </tbody></table>`;
  body.innerHTML = `<div class="row rv-time"><h2>${RV.clock === 'cycle_minutes' ? `${RV.cycle}회차 진입 후 ` : '누적 '}${esc(RV.T)}분까지</h2>
      <label class="f">시각(분)<input id="rv-T" type="number" min="0" step="5" value="${esc(RV.T)}"></label>
      <div class="chips">${[75, 150, 175, 300, 600].map((x) => `<button class="chip ${Number(RV.T) === x ? 'on' : ''}" data-t="${x}">${x}분</button>`).join('')}</div>
      ${rvEventSelect()}
      <button class="primary" id="rv-price-open">새 성장 비용 가늠하기</button></div>
    <div class="small muted">${t.observed}명 관측(그 시각까지 플레이한 사람만, 거래가 없는 사람 포함) · 1인 평균은 사람마다 먼저 계산한 뒤 평균해요. ${c2 ? `작은 회색 숫자 = 비교안 ${esc((rvCurRun().labels || {})[RV.comp] || RV.comp)}.` : ''}
      잔고 0은 그 자체로 부족이 아니에요. 「부족」은 선택한 기준의 성장을 그 시각까지 못 했고 원인이 이 재화의 비용 부족인 사람이에요.</div>
    <div class="rv-two rv-wallet"><div class="card">${tw(tbl)}
      <div class="small muted" id="rv-ledger">장부 검산: ${res.ledger.people}명 × 재화 ${res.ledger.rows / Math.max(1, res.ledger.people)}종 — 시작 + 획득 + 교환 입 − 소비 − 교환 출 = 끝 ${res.ledger.mismatch ? `<b class="bad">불일치 ${res.ledger.mismatch}건</b>` : '모두 일치'}. 상한 초과로 못 받은 양은 따로 셉니다.</div></div>
      <div class="card" id="rv-detail"><p class="muted">불러오는 중…</p></div></div>`;
  bindRows('#rv-wallet-table tr[data-cur]', (tr) => { RV.cur = tr.dataset.cur; rvSave(); $$('#rv-wallet-table tr.sel').forEach((x) => x.classList.remove('sel')); tr.classList.add('sel'); rvWalletDetail(); });
  const setT = (v) => { if (!(v >= 0)) { $('#rv-T').classList.add('bad'); return; } RV.T = v; rvSave(); RV.scroll.wallet = window.scrollY; rvRender(); };
  $('#rv-T').onchange = (e) => setT(Number(e.target.value));
  $$('[data-t]').forEach((b) => { b.onclick = () => setT(Number(b.dataset.t)); });
  $('#rv-price-open').onclick = () => rvPrice(res);
  if ($('#rv-event')) $('#rv-event').onchange = (e) => { RV.event = e.target.value; rvSave(); RV.scroll.wallet = window.scrollY; rvRender(); };
  await rvWalletDetail();
}

async function rvWalletDetail() {
  const box = $('#rv-detail'); if (!box) return;
  const d = await api('POST', '/api/review/wallet_detail', rvBody({ currency: RV.cur }));
  const names = d.names;
  const ruleLabel = (rid) => { const r = (d.rules.give || []).find((x) => x.rule === rid); const cn = r ? rvName(names, 'contents', r.content) : rid; return `${esc(cn)} · ${esc(r ? (WHEN_LABEL[r.when] || r.when) : '')}`; };
  const comp = d.compare;
  const diff = (k) => (comp && comp[k] != null ? `<div class="small rv-comp">비교안 ${num(comp[k], 2)}</div>` : '');
  box.innerHTML = `<div class="row"><h2>${esc(d.name)}</h2><span class="small muted">${esc(RV_KIND[d.kind] || d.kind)}${d.origin ? ' · 산지 ' + esc(rvName(names, 'regions', d.origin)) : ''}${d.role ? ' · ' + esc(d.role) : ''} · <code>${esc(d.currency)}</code></span></div>
    <div class="rv-tiles"><div class="rv-tile"><span class="small">누적 획득</span><b>${num(d.earned, 2)}</b>${diff('earned')}</div><div class="rv-tile"><span class="small">실제 소비</span><b>${d.kind === 'progress' ? '—' : num(d.spent, 2)}</b>${diff('spent')}</div>
      <div class="rv-tile"><span class="small">남은 양</span><b>${num(d.balance, 2)}</b>${diff('balance')}</div><div class="rv-tile"><span class="small">시간당 획득/소비</span><b>${num(d.earned_per_hour, 2)} / ${num(d.spent_per_hour, 2)}</b></div></div>
    ${rvChart(d)}
    <div class="small">잔량 하위 10% ${num(d.p10, 1)} / 중앙값 ${num(d.p50, 1)} / 상위 10% ${num(d.p90, 1)} · 잔고 0: ${d.zero}명 / ${d.observed}명${d.overflow ? ` · 상한 초과로 못 받음 ${num(d.overflow, 2)}` : ''}</div>
    <div class="rv-note">${d.first_short && d.first_short.n ? `처음 부족해진 사람 ${d.first_short.n}명(중앙 ${num(d.first_short.p50, 0)}분). ` : ''}${(d.delayed || []).length ? `이 재화가 모자라 늦어진 성장: ${d.delayed.map((x) => `<b>${esc(rvName(names, 'investments', x.investment))}</b> ${x.n}명`).join(', ')}` : '이 재화 때문에 기준 성장이 늦어진 사람은 없어요.'}</div>
    <div class="rv-two"><div><h3>얻은 곳(1인 평균)</h3><ul class="rv-list">${d.sources.map((s) => `<li><a href="#" data-src="${esc(s.id)}">${s.id === '@exchange' ? '교환' : ruleLabel(s.id)}</a><b>${num(s.per_player, 2)}</b></li>`).join('') || '<li class="muted">없음</li>'}</ul></div>
      <div><h3>쓴 곳(1인 평균)</h3><ul class="rv-list">${d.sinks.map((s) => `<li><a href="#" data-sink="${esc(s.id)}">${esc(rvName(names, 'investments', s.id))}</a><b>${num(s.per_player, 2)}</b></li>`).join('') || '<li class="muted">없음</li>'}</ul></div></div>
    <div class="small muted">이름을 누르면 게임 데이터 표의 그 행으로 가서 수량을 고칠 수 있어요. 고친 뒤에는 다시 실행해야 결과가 바뀌어요.</div>`;
  $$('[data-src]', box).forEach((a) => { a.onclick = (e) => { e.preventDefault(); const r = (d.rules.give || []).find((x) => x.rule === a.dataset.src); rvGoDesign('rules', r ? r.content : a.dataset.src); }; });
  $$('[data-sink]', box).forEach((a) => { a.onclick = (e) => { e.preventDefault(); rvGoDesign('investments', a.dataset.sink); }; });
  const svg = $('#rv-chart', box);
  if (svg) svg.onclick = (e) => { const r = svg.getBoundingClientRect(); const x = (e.clientX - r.left) / r.width * Number(svg.dataset.w); const t = Math.round(Math.max(0, (x - 40) / (Number(svg.dataset.w) - 50)) * Number(svg.dataset.tmax) / 5) * 5; RV.T = t; rvSave(); RV.scroll.wallet = window.scrollY; rvRender(); };
}

// 지급처·소비처 → 게임 데이터 표의 그 행. 표는 변경안(프로젝트)에서만 고칠 수 있어 가장 최근 변경안을 열고, 없으면 새로 만든다.
async function rvGoDesign(tab, q) {
  let drafts = await api('GET', `/api/drafts?study=${RV.sid}`);
  let id = drafts.length ? drafts.slice().sort((a, b) => String(b.updated).localeCompare(String(a.updated)))[0].id : null;
  if (!id) { id = (await api('POST', '/api/projects', { study: RV.sid, name: '검토에서 고친 변경안' })).id; toast('원본을 복제한 변경안을 만들었어요(원본은 그대로)'); }
  D.tab = tab; D.q = q; D.filter = 'all'; D.cand = null;
  location.hash = `#/design/${RV.sid}/${id}`;
}

function rvChart(d) {
  const pts = d.series.points; const cp = (d.compare_series || {}).points || [];
  if (!pts.length) return '<div class="muted small">그래프로 볼 기록이 없어요.</div>';
  const W = 560, H = 210, L = 40, B = 24, T0 = 8;
  const tmax = Math.max(pts[pts.length - 1][0], Number(RV.T));
  const vmax = Math.max(1e-9, ...pts.map((p) => Math.max(p[1], p[2], p[3])), ...cp.map((p) => Math.max(p[1], p[2], p[3])));
  const X = (t) => L + (t / tmax) * (W - L - 10), Y = (v) => H - B - (v / vmax) * (H - B - T0);
  const line = (arr, i, cls) => `<polyline class="${cls}" points="${arr.map((p) => `${X(p[0]).toFixed(1)},${Y(p[i]).toFixed(1)}`).join(' ')}"/>`;
  const ticks = 4; const yt = Array.from({ length: ticks + 1 }, (_, i) => (vmax * i) / ticks);
  const xt = Array.from({ length: 7 }, (_, i) => Math.round((tmax * i) / 6));
  return `<div class="rv-legend small"><span class="lg in">획득(누적)</span><span class="lg out">소비(누적)</span><span class="lg bal">잔고</span>${cp.length ? '<span class="lg cmp">비교안(점선)</span>' : ''}<span class="muted">${RV_CLOCK[RV.clock]} · 그래프를 누르면 그 시각으로</span></div>
  <svg id="rv-chart" viewBox="0 0 ${W} ${H}" data-w="${W}" data-tmax="${tmax}" role="img" aria-label="${esc(d.name)} 누적 획득·소비·잔고">
    ${yt.map((v) => `<line class="grid" x1="${L}" x2="${W - 10}" y1="${Y(v)}" y2="${Y(v)}"/><text class="ax" x="${L - 4}" y="${Y(v) + 4}" text-anchor="end">${num(v, vmax < 5 ? 1 : 0)}</text>`).join('')}
    ${xt.map((t) => `<text class="ax" x="${X(t)}" y="${H - 6}" text-anchor="middle">${t}</text>`).join('')}
    ${cp.length ? line(cp, 1, 'in cmp') + (d.kind === 'progress' ? '' : line(cp, 2, 'out cmp')) + line(cp, 3, 'bal cmp') : ''}
    ${line(pts, 1, 'in')}${d.kind === 'progress' ? '' : line(pts, 2, 'out')}${line(pts, 3, 'bal')}
    <line class="now" x1="${X(Number(RV.T))}" x2="${X(Number(RV.T))}" y1="${T0}" y2="${H - B}"/><text class="ax" x="${X(Number(RV.T))}" y="${T0 + 8}" text-anchor="middle">${esc(RV.T)}분</text>
  </svg>`;
}

function rvEventSelect() {
  const c = (RV_DATA.crits || []).find((x) => x.id === RV.crit);
  if (!c) return '';
  const cur = rvEvent();
  return `<label class="f">「부족」을 셀 성장<select id="rv-event">${Object.entries(c.doc.events).map(([k, e]) => `<option value="${esc(k)}" ${k === cur ? 'selected' : ''}>${esc(e.label || k)}</option>`).join('')}</select></label>`;
}

// ------------------------------------------------------------ P2 새 성장 비용 가늠하기
function rvPrice(wallet) {
  const pk = RV_DATA.pack, names = wallet.names;
  const crit = (RV_DATA.crits || []).find((c) => c.id === RV.crit);
  const evs = crit ? Object.entries(crit.doc.events) : [];
  const spend = Object.entries(pk.currencies).filter(([, c]) => c.kind !== 'progress' && c.spendable !== false);
  const P = rvPrice.state = Object.assign({ name: '선택 기술', id: '', actor: '', requires: [], cycle: '', ranges: [], protect: [], rate: [40, 60], event: '', after: '' }, rvPrice.state || {});
  if (!P.ranges.length) P.ranges = [{ cur: 'hanner' in pk.currencies ? 'hanner' : spend[0][0], min: 3, max: 3 }, { cur: 'ap' in pk.currencies ? 'ap' : spend[1][0], min: 1, max: 3 }];
  if (!P.event && evs.length) P.event = evs[0][0];
  const invOpts = (sel) => Object.entries(pk.investments).map(([k, d]) => `<option value="${esc(k)}" ${(Array.isArray(sel) ? sel.includes(k) : sel === k) ? 'selected' : ''}>${esc(d.name || k)} · ${esc(k)}</option>`).join('');
  const html = () => `<h3>새 성장 비용 가늠하기</h3>
    <div class="small muted">선택한 실행의 ${RV.clock === 'cycle_minutes' ? `${RV.cycle}회차 진입 후 ` : '누적 '}${esc(RV.T)}분 시점 재고로 계산해요. 지켜야 할 미완료 성장 비용은 빼고, 여러 재화는 같은 사람이 모두 가져야 해요.
      「지금 살 수 있는 비율」이에요. 실제 구매율은 새 성장을 넣고 다시 실행해야 알 수 있어요.</div>
    <div class="formgrid rv-pf">
      <label class="f">이름<input id="pr-name" value="${esc(P.name)}"></label><div class="ferr" data-err="name"></div>
      <label class="f">캐릭터(전용이면)<select id="pr-actor"><option value="">(공용)</option>${Object.entries(pk.actors || {}).map(([a, d]) => `<option value="${esc(a)}" ${a === P.actor ? 'selected' : ''}>${esc(d.name || a)}</option>`).join('')}</select></label><div class="ferr" data-err="actor"></div>
      <label class="f">선행 성장<select id="pr-req" multiple size="3">${invOpts(P.requires)}</select></label><div class="ferr" data-err="requires"></div>
      <label class="f">해금 회차<input id="pr-cycle" type="number" min="1" value="${esc(P.cycle)}" placeholder="(없음)"></label><div class="ferr" data-err="cycle"></div>
      <label class="f">대상(이 사건을 이룬 사람)<select id="pr-ev"><option value="">(관측된 전원)</option>${evs.map(([k, e]) => `<option value="${esc(k)}" ${k === P.event ? 'selected' : ''}>${esc(e.label || k)}</option>`).join('')}</select></label><div class="ferr"></div>
      <label class="f">목표 구매 가능률(%)<span><input id="pr-rmin" type="number" min="0" max="100" value="${P.rate[0]}" style="width:5em">~<input id="pr-rmax" type="number" min="0" max="100" value="${P.rate[1]}" style="width:5em"></span></label><div class="ferr" data-err="rate_range"></div>
    </div>
    <h4>비용 재화와 범위(같은 값이면 고정)</h4>
    <div id="pr-ranges">${P.ranges.map((r, i) => `<div class="row rv-range" data-i="${i}"><select data-r="cur">${spend.map(([c, d]) => `<option value="${esc(c)}" ${c === r.cur ? 'selected' : ''}>${esc(d.name || c)}</option>`).join('')}</select>
      <input data-r="min" type="number" min="0" value="${r.min}" style="width:5em">~<input data-r="max" type="number" min="0" value="${r.max}" style="width:5em"><button class="link" data-rdel>빼기</button><span class="ferr" data-err="ranges.${esc(r.cur)}"></span></div>`).join('')}
      <button class="small" id="pr-radd">재화 더하기</button></div>
    <label class="f">지켜 둘 미완료 성장 비용<select id="pr-prot" multiple size="3">${invOpts(P.protect)}</select></label>
    <div class="row"><button class="primary" id="pr-run">조합 찾기</button><button id="pr-close">닫기</button></div>
    <div id="pr-out"></div>`;
  dlgOpen(html(), (box, close) => {
    const read = () => {
      P.name = $('#pr-name').value; P.actor = $('#pr-actor').value; P.requires = $$('#pr-req option:checked').map((o) => o.value);
      P.cycle = $('#pr-cycle').value; P.event = $('#pr-ev').value; P.rate = [Number($('#pr-rmin').value), Number($('#pr-rmax').value)];
      P.ranges = $$('.rv-range', box).map((el) => ({ cur: $('[data-r=cur]', el).value, min: Number($('[data-r=min]', el).value), max: Number($('[data-r=max]', el).value) }));
      P.protect = $$('#pr-prot option:checked').map((o) => o.value);
    };
    const redraw = () => { box.querySelector('.dlg-in').innerHTML = html(); bind(); };
    const errs = (list) => { $$('.ferr', box).forEach((e) => { e.textContent = ''; }); (list || []).forEach((x) => { const el = $(`[data-err="${x.path}"]`, box) || $(`[data-err^="${(x.path || '').split('.')[0]}"]`, box); if (el) el.textContent = x.message; else toast(x.message); }); };
    const bind = () => {
      $('#pr-close').onclick = close;
      $('#pr-radd').onclick = () => { read(); const used = new Set(P.ranges.map((r) => r.cur)); const c = spend.find(([k]) => !used.has(k)); if (c) P.ranges.push({ cur: c[0], min: 1, max: 1 }); redraw(); };
      $$('[data-rdel]', box).forEach((b) => { b.onclick = () => { read(); P.ranges.splice(Number(b.closest('.rv-range').dataset.i), 1); redraw(); }; });
      $('#pr-run').onclick = async () => {
        read();
        const ranges = {}; let bad = [];
        P.ranges.forEach((r) => { if (ranges[r.cur]) bad.push({ path: `ranges.${r.cur}`, message: '같은 재화를 두 번 넣었어요' }); ranges[r.cur] = [r.min, r.max]; });
        if (!(P.rate[0] <= P.rate[1])) bad.push({ path: 'rate_range', message: '최소 ≤ 최대' });
        if (bad.length) return errs(bad);
        try {
          const res = await api('POST', '/api/review/price', rvBody({ ranges, rate_range: [P.rate[0] / 100, P.rate[1] / 100], protect: P.protect, eligible_event: P.event || null }));
          errs([]); rvPriceOut(res, P, close);
        } catch (e) { errs((e.data && e.data.errors) || [{ path: '', message: e.message }]); }
      };
    };
    bind();
  }, '새 성장 비용 가늠하기');
}

function rvPriceOut(res, P, close) {
  const names = res.names;
  const cost = (c) => Object.entries(c).filter(([, n]) => n).map(([k, n]) => `${esc(rvName(names, 'currencies', k))} ${n}`).join(' + ') || '무료';
  const rows = res.rows;
  const out = $('#pr-out');
  out.innerHTML = `<div class="small">대상 ${res.eligible}명${res.out_of_target ? ` (기준 사건 미달성 ${res.out_of_target}명 제외)` : ''}${res.protected_people ? ` · 지킬 비용 때문에 줄어든 사람 ${res.protected_people}명` : ''}</div>
    ${tw(`<table id="pr-table"><thead><tr><th></th><th>비용</th><th class="num">살 수 있는 사람</th><th class="num">비율</th><th>목표 범위</th><th>가장 모자란 재화</th></tr></thead><tbody>
    ${rows.map((r, i) => `<tr class="${r.in_range ? 'rv-in' : ''}"><td><input type="radio" name="pr-pick" value="${i}" ${i === rows.findIndex((x) => x.in_range) ? 'checked' : ''}></td><td>${cost(r.cost)}</td><td class="num">${r.affordable}명</td><td class="num"><b>${pct(r.rate)}</b></td>
      <td>${r.in_range ? '<span class="badge rv-ok">범위 안</span>' : '<span class="badge rv-none">범위 밖</span>'}</td><td class="small">${r.most_short ? `${esc(rvName(names, 'currencies', r.most_short))} (${(r.short_by || {})[r.most_short]}명 부족)` : '-'}</td></tr>`).join('')}</tbody></table>`)}
    ${res.nearest ? `<div class="small">범위 안 후보가 없어 가장 가까운 후보: ${cost(res.nearest.cost)} ${pct(res.nearest.rate)}</div>` : ''}
    <details><summary class="small">같은 재화를 쓰는 다른 성장(경합)</summary>${Object.entries(res.contention).map(([c, l]) => `<div class="small"><b>${esc(rvName(names, 'currencies', c))}</b>: ${l.map((x) => `${esc(x.name)} ${x.cost}${x.actor ? ` (${esc(rvName(names, 'actors', x.actor))})` : ''}`).join(', ')}</div>`).join('')}</details>
    <div class="small muted">${esc(res.note)}</div>
    <div class="row"><label class="f">성장 ID(고급)<input id="pr-id" value="${esc(P.id || '')}" placeholder="예: guard_choice"></label>
      <button class="primary" id="pr-apply">고른 비용으로 변경안에 새 성장 넣기</button></div><div class="ferr" id="pr-apply-err"></div><div id="pr-after"></div>`;
  $('#pr-apply').onclick = async () => {
    const pick = Number(($('input[name=pr-pick]:checked') || {}).value);
    if (!(pick >= 0)) { $('#pr-apply-err').textContent = '표에서 비용 후보를 고르세요'; return; }
    P.id = $('#pr-id').value.trim() || `new_${Date.now().toString(36)}`;
    const c = Object.fromEntries(Object.entries(rows[pick].cost).filter(([, n]) => n > 0));
    try {
      const r = await api('POST', '/api/review/apply_growth', { study: RV.sid, growth: { id: P.id, name: P.name, actor: P.actor || null, requires: P.requires, cycle: P.cycle ? Number(P.cycle) : null, cost: c } });
      $('#pr-apply-err').textContent = '';
      const run = rvCurRun();
      $('#pr-after').innerHTML = `<div class="ok card small">변경안 「${esc(r.draft.name)}」에 <b>${esc(r.item.name)}</b>(${cost(r.item.cost)})를 넣었어요. ${r.item.effects.length ? '' : '효과가 없는 「소비만 하는 성장」이에요. '}${esc(r.note)}
        <div class="row"><button class="primary" id="pr-rerun">이 변경안으로 실제 실행(같은 시드·표본)</button><a href="#/design/${esc(RV.sid)}/${esc(r.draft.id)}">게임 데이터 표에서 열기</a></div></div>`;
      $('#pr-rerun').onclick = async () => {
        const st = await api('POST', '/api/runs', { study: RV.sid, baseline: 'C', candidates: [{ key: 'C', label: '기준(원본)', patch: {} }, { key: 'NEW', label: `새 성장 ${r.item.name}`, draft: r.draft.id }],
          cohorts: run.cohorts, modes: ['linked'], runs: run.runs, seeds: run.seeds, experiment_type: 'linked_unlock', records: true, title: `새 성장 ${r.item.name} 구매율 확인` });
        close(); RV.run = st.id; rvSave(); toast('실행을 시작했어요. 끝나면 이 화면에서 바로 볼 수 있어요.'); rvGoTargets();
      };
    } catch (e) { $('#pr-apply-err').textContent = ((e.data && e.data.errors) || []).map((x) => `${x.path}: ${x.message}`).join(' / ') || e.message; }
  };
}

// ------------------------------------------------------------ ③ 캐릭터 비교
// 기준 항목을 못 이룬 사람 중 첫 원인이 비용 부족인 인원을 공용 재화·지역 재료로 나눈다(분모 = 그 캐릭터 배정 인원)
function rvShort(a, names) {
  if (!a.criteria) return '-';
  const pk = RV_DATA.pack, out = { currency: {}, material: {} };
  a.criteria.metrics.forEach((m) => Object.entries(m.short_currencies || {}).forEach(([c, n]) => {
    const k = (pk.currencies[c] || {}).kind === 'material' ? 'material' : 'currency'; out[k][c] = Math.max(out[k][c] || 0, n); }));
  const f = (o) => Object.entries(o).map(([c, n]) => `${esc(rvName(names, 'currencies', c))} ${n}명(${pct(n / Math.max(1, a.assigned))})`).join(', ');
  return `재화: ${f(out.currency) || '없음'}<br>재료: ${f(out.material) || '없음'}`;
}
async function rvActors() {
  const body = $('#rv-body');
  const res = await api('POST', '/api/review/actions', rvBody({ character: 'all' }));
  const names = res.names;
  const FN = [['unlockable', '해금 가능'], ['cost_ready', '비용 확보'], ['learned', '습득'], ['equipped', '장착'], ['opportunity', '기회 발생'], ['attempted', '행동 시도'], ['succeeded', '행동 성공']];
  const PO = [['success', '한 번 이상 성공'], ['failed', '기회는 있었으나 실패'], ['no_opportunity', '기회 없음'], ['not_equipped', '미장착'], ['unobserved', '관측 부족'], ['not_entered', '회차 미진입']];
  const metric = (row, key) => { const m = row.criteria && row.criteria.metrics.find((x) => x.key === key); return m ? `${rvFmt(m, m.value)} ${rvBadge(m.verdict, m.verdict_label)}` : '-'; };
  const crit = (RV_DATA.crits || []).find((c) => c.id === RV.crit);
  const mkeys = crit ? crit.doc.metrics.map((m) => [m.key, m.label]) : [];
  body.innerHTML = `<div class="card"><h2>캐릭터별 기준·선택 기술</h2>${tw(`<table id="rv-actor-table"><thead><tr><th>첫 캐릭터</th><th class="num">배정</th>${mkeys.map(([, l]) => `<th>${esc(l)}</th>`).join('')}
      <th class="num">장착</th><th class="num">장착 후 기회</th><th class="num">후속 성공</th><th>부족(기준 원인)</th><th>단계별 시각 P50<div class="small muted">해금·확보·습득·장착</div></th><th class="num">경합(보류)</th></tr></thead><tbody>
      ${res.actors.map((a) => `<tr><td><b>${esc(a.name)}</b><div class="small muted">${a.mods.map((m) => esc(m.name)).join(' / ')}</div></td><td class="num">${a.assigned}명</td>
        ${mkeys.map(([k]) => `<td>${metric(a, k)}</td>`).join('')}
        <td class="num">${pct(a.funnel.stages.equipped / Math.max(1, a.assigned))}</td><td class="num">${a.funnel.with_opportunity}명</td>
        <td class="num">${pct(a.funnel.success_rate_assigned)}<div class="small muted">기회 있던 사람 중 ${pct(a.funnel.success_rate_opportunity)}</div></td>
        <td class="small">${rvShort(a, names)}</td><td class="small nowrap">${['unlockable', 'cost_ready', 'learned', 'equipped'].map((k) => num(a.funnel.time_p50[k], 0)).join(' · ')}분</td>
        <td class="num">${a.contention}명${a.contention_for.length ? `<div class="small muted">${a.contention_for.map((x) => esc(x.name)).join(', ')}를 지키느라</div>` : ''}</td></tr>`).join('')}</tbody></table>`)}</div>
    <div class="rv-two">${res.actors.map((a) => { const s = a.funnel.stages; const n = Math.max(1, a.assigned);
      return `<div class="card rv-funnel" data-actor="${esc(a.actor)}"><h3>${esc(a.name)} · 선택 기술 단계</h3>
        ${FN.map(([k, l]) => `<div class="rv-hrow"><span>${l}</span><div class="bar"><div class="fill" style="width:${(s[k] / n) * 100}%"></div></div><b>${s[k]}명</b></div>`).join('')}
        <h4>장착 뒤 처음 참가한 세 활동</h4>
        <div class="rv-tiles">${PO.filter(([k]) => a.funnel.post[k]).map(([k, l]) => `<div class="rv-tile"><span class="small">${l}</span><b>${a.funnel.post[k]}명</b></div>`).join('')}</div>
        <div class="small muted">비용: ${a.mods.map((m) => `${esc(m.name)} ${Object.entries(m.cost).map(([c, q]) => `${esc(rvName(names, 'currencies', c))} ${q}`).join('+')}`).join(' · ')}${a.deadline != null ? ` · 기한 ${a.deadline}분` : ''}</div></div>`; }).join('')}</div>
    <div class="small muted">${esc(res.note)} 「미장착」(배웠지만 안 낌)과 「기회 없음」(꼈지만 상황이 안 옴)을 나눠 셉니다.</div>`;
}
