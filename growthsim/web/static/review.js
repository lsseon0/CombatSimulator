// 성장·재화 검토(플레이 실험 메뉴): 저장된 실행 기록(표본별 거래·성장 기록)을 검토 기준으로 다시 판정한다.
// ① 성장 기준표 ② 재화 관리표 ③ 캐릭터 비교. 모든 계산은 서버(growthsim/review.py)가 한다. 이 파일은 표시와 입력만.
'use strict';

const RV_KEY = 'growthsim.review';
const RV = Object.assign({ sid: null, run: null, cand: null, comp: '', cohort: 'all', character: 'all', style: 'all', clock: 'play_minutes', cycle: 1, T: 150,
  tab: 'targets', crit: 'ex_first_gear', cur: null, ids: false, scroll: {} }, JSON.parse(sessionStorage.getItem(RV_KEY) || '{}'));
// pack: 게임의 기본 데이터, rpack: 지금 보는 실행·후보의 스냅숏(새 성장·변경 포함). 목록과 기준 편집은 rpack을 쓴다.
const RV_DATA = { runs: null, pack: null, rpack: null, rpackKey: null, crits: null, examples: null, poll: null, gen: 0 };
// 화면을 다시 그릴 때마다 세대가 바뀐다. 늦게 도착한 이전 계산 결과는 버린다(오래된 결과를 현재처럼 보이지 않게).
const rvGen = () => RV_DATA.gen;
const rvStale = (g) => g !== RV_DATA.gen;
const rvPk = () => RV_DATA.rpack || RV_DATA.pack;
const rvId = (k) => (RV.ids ? ` · ${k}` : '');
const RV_TABS = [['targets', '성장 기준표'], ['wallet', '재화 관리표'], ['actors', '캐릭터 비교']];
const RV_PURPOSE = {
  targets: '정한 시각까지 몇 %가 성장했는지 기준과 비교하고, 못 한 사람의 첫 원인을 찾아요.',
  wallet: '선택한 시각까지 무엇을 얼마나 얻고 썼는지, 잔고 0과 실제 부족을 나눠 봐요.',
  actors: '캐릭터별로 선택 기술을 배우고 장착한 뒤 실제 기회와 성공이 있었는지 봐요.',
};
const RV_VERDICT_CLASS = { in: 'ok', under: 'bad', over: 'warn', hold: 'hold', no_target: 'none', measure: 'none' };
const RV_KIND = { currency: '공용 재화', material: '지역 재료', progress: '누적 기록' };
const RV_CAUSE = { actor_not_joined: '캐릭터 미합류', not_entered: '회차 미진입', unobserved: '끝까지 관측 못함', prereq: '선행 미해금', cost_short: '비용 부족', withheld: '지출 보류',
  not_equipped: '미장착', stat_short: '능력치 부족', condition: '조건 미충족', entered_late: '기한 뒤 회차 진입' };
const RV_METRIC_KIND = { rate_by_deadline: '기한 안 달성률', median_delay: '두 성장 사이 시간(중앙값)', same_timestamp_rate: '같은 시각 완료 비율', value_at: '시각별 값', shortage_rate: '부족 인원 비율' };
const RV_CLOCK = { play_minutes: '누적 플레이 분', cycle_minutes: '회차 진입 후 분', session: '접속 횟수', since: '다른 성장 뒤 분' };
// 관측 상태(사람마다 하나). 0명 대상은 0%가 아니라 「대상 없음」.
const RV_STATE = { achieved: '달성', failed: '미달', not_entered: '미진입', excluded: '대상 제외', unresolved: '관측 미완료', outside_population: '대상 밖' };
const RV_FSTATE = { not_entered: '회차 미진입', locked: '미해금', not_learned: '미습득', not_equipped: '미장착', unobserved: '관측 부족', no_opportunity: '기회 없음',
  no_attempt: '기회만(시도 안 함)', attempt_failed: '시도·실패', success: '성공', needs_rerun: '다시 실행 필요' };
const RV_GKIND = { consume: '소비만(효과 없음)', stat: '능력치 상승', learn: '기술 습득', variant: '기술 변형(같은 묶음에서 하나만 장착)' };
const RV_GKIND_OFF = { unlock: '기능 해금 — 엔진이 아직 계산하지 않아요', repeat: '반복 구매 — 엔진이 아직 계산하지 않아요(한 번 구매만)' };
const RV_COND = { invested: '성장 완료', stat: '능력치(계통별)', earned: '누적 획득', balance: '보유량', cost_ready: '비용 확보', learned: '기술 습득',
  equipped_action: '기술 장착', mod_equipped: '변형 장착', build: '조합(빌드)', actor_unlocked: '캐릭터 합류', companion: '동료 배정', milestone: '진행 단계', cycle_entered: '회차 진입' };

function rvSave() { sessionStorage.setItem(RV_KEY, JSON.stringify(RV)); }
const rvName = (names, coll, id) => ((names || {})[coll] || {})[id] || id;
const rvBadge = (v, label) => `<span class="badge rv-${RV_VERDICT_CLASS[v] || 'none'}" data-verdict="${esc(v)}">${esc(label)}</span>`;
const rvUnit = (m) => (m.unit === 'ratio' || !m.unit ? '%' : m.unit === 'minutes' ? '분' : m.value_unit && m.value_unit[0] === 'stat' ? '' : m.unit === 'value' ? '개' : '');
const rvFmt = (m, v) => (v == null ? '-' : m.unit === 'ratio' || !m.unit ? pct(v) : `${num(v, 1)}${rvUnit(m)}`);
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
    const key = `${run.id}|${RV.cand}`;
    if (RV_DATA.rpackKey !== key && run.status === 'done') {
      try { RV_DATA.rpack = Object.assign((await api('GET', `/api/results/run:${run.id}/pack?cand=${encodeURIComponent(RV.cand)}`)).pack, { _sid: sid }); RV_DATA.rpackKey = key; }
      catch (e) { RV_DATA.rpack = null; RV_DATA.rpackKey = null; }
    }
  } else { RV_DATA.rpack = null; RV_DATA.rpackKey = null; }
  const pk = rvPk();
  if (RV.character !== 'all' && !(pk.actors || {})[RV.character]) RV.character = 'all';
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
  return Object.assign({ study: RV.sid, run: RV.run, cand: RV.cand, comp: RV.comp || null, cohort: RV.cohort, character: RV.character, style: RV.style,
    clock: RV.clock, cycle: RV.clock === 'cycle_minutes' ? Number(RV.cycle) : null, T: Number(RV.T), criteria_id: RV.crit, event: rvEvent() }, extra);
}

function rvRender() {
  const ss = STUDIES || [];
  const pk = rvPk();
  const runs = RV_DATA.runs || [];
  const run = rvCurRun();
  const labels = (run && run.labels) || {};
  const chars = Object.keys(pk.actors || {});                    // 데이터의 모든 캐릭터(배정 인원이 없으면 대상 없음으로 보인다)
  const STY = (RV_DATA.examples || {}).styles || {};
  const cycles = (pk.campaign && pk.campaign.max_cycles) || 1;
  const active = runs.filter((r) => r.status === 'queued' || r.status === 'running');
  const runLabel = (r) => `${r.example ? '[예시] ' : '[내 설정] '}${(r.title || r.id).replace(/^\[예시\] /, '')} · ${r.created || ''}${r.records ? '' : ' · 기록 부족'}`;
  const gen = ++RV_DATA.gen;
  app().innerHTML = `
  <div class="rv">
  <div class="row rv-head"><h1>성장·재화 검토</h1><span class="small muted">${esc(RV_PURPOSE[RV.tab])}</span></div>
  <div class="rv-sel card" id="rv-sel">
    <label class="f">게임<select id="rv-sid">${ss.map((s) => `<option value="${esc(s.id)}" ${s.id === RV.sid ? 'selected' : ''}>${esc(s.label.split('(')[0].trim())}</option>`).join('')}</select></label>
    <label class="f rv-wide">실행 기록<select id="rv-run">${runs.filter((r) => r.status === 'done').map((r) => `<option value="${esc(r.id)}" ${r.id === RV.run ? 'selected' : ''}>${esc(runLabel(r))}</option>`).join('') || '<option value="">(완료된 실행 없음)</option>'}</select></label>
    <label class="f">기준안<select id="rv-cand">${Object.entries(labels).map(([k, l]) => `<option value="${esc(k)}" ${k === RV.cand ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>
    <label class="f">비교안<select id="rv-comp"><option value="">(없음)</option>${Object.entries(labels).filter(([k]) => k !== RV.cand).map(([k, l]) => `<option value="${esc(k)}" ${k === RV.comp ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>
    <label class="f">플레이 그룹<select id="rv-cohort"><option value="all">전체</option>${((run && run.cohorts) || Object.keys(pk.cohorts || {})).map((c) => `<option value="${esc(c)}" ${c === RV.cohort ? 'selected' : ''}>${esc((pk.cohorts[c] || {}).label || c)}</option>`).join('')}</select></label>
    <label class="f">첫 캐릭터<select id="rv-char"><option value="all">전체</option>${chars.map((a) => `<option value="${esc(a)}" ${a === RV.character ? 'selected' : ''}>${esc((pk.actors[a] || {}).name || a)}${rvId(a)}</option>`).join('')}</select></label>
    <label class="f">플레이 성향<select id="rv-style"><option value="all">전체</option>${Object.entries(STY).map(([k, l]) => `<option value="${esc(k)}" ${k === RV.style ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>
    <label class="f" title="판정 대상 캐릭터는 기준(게임 목표)의 대상 캐릭터로 정해져요. 조작 중 캐릭터로 다시 나누는 기능은 아직 없어요.">조작 중 캐릭터<select disabled><option>기준의 대상 캐릭터</option></select></label>
    <label class="f">시간 기준<select id="rv-clock"><option value="play_minutes" ${RV.clock === 'play_minutes' ? 'selected' : ''}>누적 플레이 분</option><option value="cycle_minutes" ${RV.clock === 'cycle_minutes' ? 'selected' : ''}>회차 진입 후 분</option></select></label>
    ${RV.clock === 'cycle_minutes' ? `<label class="f">회차<select id="rv-cycle">${Array.from({ length: cycles }, (_, i) => i + 1).map((c) => `<option ${c === Number(RV.cycle) ? 'selected' : ''}>${c}</option>`).join('')}</select></label>` : ''}
    <label class="f"><span><input type="checkbox" id="rv-ids" ${RV.ids ? 'checked' : ''}> 내부 ID 보기</span></label>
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
  $('#rv-cand').onchange = (e) => { if (RV.comp === e.target.value) RV.comp = ''; set('cand', e.target.value, true); };
  $('#rv-style').onchange = (e) => set('style', e.target.value);
  $('#rv-ids').onchange = (e) => set('ids', e.target.checked);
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
  if (run) rvChanges(run);
  if (run && run.records) {
    const f = { targets: rvTargets, wallet: rvWallet, actors: rvActors }[RV.tab];
    f().then(() => { if (!rvStale(gen) && RV.scroll[RV.tab]) window.scrollTo(0, RV.scroll[RV.tab]); }).catch((e) => { if (!rvStale(gen)) rvError(e); });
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
    <button class="small" id="rv-draft-run">내 변경안과 비교 실행</button>
    <div id="rv-changes" class="rv-changes"></div></div>`;
}

// 지금 검토 중인 후보(실행 스냅숏)가 원본 게임 데이터에서 무엇을 바꿨는지. 원본이 실행 뒤 바뀌었으면 오래된 결과로 표시.
async function rvChanges(run) {
  const box = $('#rv-changes'); if (!box) return;
  try {
    const g0 = rvGen();
    const c = await api('POST', '/api/review/changes', { run: run.id, cand: RV.cand });
    if (rvStale(g0) || !document.body.contains(box)) return;
    const fmt = (v) => (v == null ? '없음' : typeof v === 'object' ? JSON.stringify(v).slice(0, 80) : String(v));
    box.innerHTML = `<b>검토 중: ${esc(c.label)}</b> · 원본 대비 변경 ${c.changes.length}개${c.base_changed ? ' · <span class="bad">이 실행 뒤 원본 게임 데이터가 바뀌었어요(결과는 실행 당시 데이터 기준)</span>' : ''}
      ${c.changes.length ? `<details><summary class="small">바뀐 값 보기</summary><table class="small" id="rv-change-table"><thead><tr><th>항목</th><th>원본</th><th>이 후보</th></tr></thead><tbody>
      ${c.changes.map((x) => `<tr><td>${esc(x.path)}</td><td>${esc(fmt(x.before))}</td><td>${esc(fmt(x.after))}</td></tr>`).join('')}</tbody></table></details>` : ' (원본 그대로)'}`;
  } catch (e) { box.textContent = ''; }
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
    <div class="small muted">지금 검토 중인 후보(기준안 선택)와 고른 변경안을 지금 보고 있는 실행과 같은 시드 ${esc((run.seeds || []).join('·'))} × ${esc(run.runs)}명, 같은 플레이 그룹으로 다시 실행해요. 보상·비용·정책을 바꿨다면 이렇게 다시 실행해야 결과가 바뀌어요.</div>
    ${drafts.length ? `<div class="rv-drafts">${drafts.map((d) => `<label class="f"><span><input type="checkbox" value="${esc(d.id)}"> ${esc(d.project || d.name)} <span class="small muted">변경 ${d.changes ?? '-'} · ${esc(d.updated)}</span></span></label>`).join('')}</div>`
      : '<div class="warn">저장한 변경안이 없어요. 게임 데이터 표에서 「새 프로젝트」로 만들어 저장하세요.</div>'}
    <div class="ferr" id="rv-dr-err"></div>
    <div class="row"><button class="primary" id="rv-dr-go" ${drafts.length ? '' : 'disabled'}>실행</button><button id="rv-dr-x">닫기</button></div>`, (box, close) => {
    $('#rv-dr-x').onclick = close;
    $('#rv-dr-go').onclick = async () => {
      const ids = $$('.rv-drafts input:checked', box).map((i) => i.value);
      if (!ids.length) { $('#rv-dr-err').textContent = '변경안을 하나 이상 고르세요'; return; }
      // 기준은 지금 검토 중인 후보(실행 스냅숏 그대로). 원본을 보고 있으면 원본.
      const ch = await api('POST', '/api/review/changes', { run: run.id, cand: RV.cand });
      const baseLabel = ch.changes.length ? `${ch.label} (검토 중인 후보)` : '원본(수정 전)';
      const cands = [{ key: 'BASE', label: baseLabel.slice(0, 80), patch: ch.patch }].concat(ids.map((id, i) => ({ key: `D${i + 1}`, label: (drafts.find((d) => d.id === id).project || '변경안').slice(0, 80), draft: id })));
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
  const goals = Object.entries(rvPk().goals || {});
  const run = rvCurRun();
  const head = `<div class="row rv-crit" id="rv-crit">
      <label class="f rv-wide">검토 기준<select id="rv-crit-sel">${crits.map((c) => `<option value="${esc(c.id)}" ${c.id === RV.crit ? 'selected' : ''}>${c.example ? '[예시] ' : ''}${esc(c.label)} · v${c.revision}</option>`).join('')}</select></label>
      <button id="rv-crit-new">새 기준</button><button id="rv-crit-edit">${crit && crit.example ? '고쳐서 사본 저장' : '편집'}</button><button id="rv-crit-copy">복사</button>
      ${crit && !crit.example ? '<button id="rv-crit-del">삭제</button>' : ''}
      <label class="f">게임 목표에서 가져오기<select id="rv-goal"><option value="">(고르기)</option>${goals.map(([g, d]) => `<option value="${esc(g)}">${esc(g)} ${esc(d.name || '')}</option>`).join('')}</select></label>
      <button id="rv-csv">CSV 내보내기</button></div>
    <div class="small muted">기준은 게임 진행 조건과 별개예요. 기준을 바꾸면 저장된 같은 기록으로 다시 계산하고(플레이·거래·회차 진입은 그대로), 보상·비용·정책을 바꾸면 다시 실행해야 해요.</div>`;
  if (!crit) { body.innerHTML = head + '<div class="card muted">기준이 없어요. 「새 기준」을 누르세요.</div>'; rvBindCrit(null); return; }
  const g0 = rvGen();
  const res = await api('POST', '/api/review/evaluate', rvBody());
  if (rvStale(g0)) return;
  const r = res.result, names = res.names, meta = res.meta;
  const mets = r.metrics;
  const cards = mets.map((m) => `<div class="card rv-card" data-metric="${esc(m.key)}">
      <div class="row rv-card-h"><b>${esc(m.label)}</b>${rvBadge(m.verdict, m.verdict_label)}</div>
      <div class="rv-big">${rvFmt(m, m.value)}${m.lo != null && m.hi != null && m.lo !== m.hi ? `<span class="small muted"> (${rvFmt(m, m.lo)}~${rvFmt(m, m.hi)})</span>` : ''}
        <span class="small muted">${m.achieved != null ? `${m.achieved}명` : m.same != null ? `${m.same}명` : m.short != null ? `부족 ${m.short}명` : ''} / ${m.n}명</span></div>
      <div class="small muted">목표: ${esc(rvTarget(m))}${m.required ? '' : ' · 참고'}</div>
      ${m.verdict === 'not_applicable' ? `<div class="small muted" data-na>${esc(m.reason || '이 후보에는 해당 없음')}</div>` : ''}
      ${m.needs_rerun ? `<div class="warn small">기록 부족: ${esc(m.reason || '')}${(m.missing || []).length ? ` (필요한 조건: ${esc(m.missing.join(', '))})` : ''} <button class="small" data-rerun-run>같은 조건으로 다시 실행</button></div>` : ''}
      ${m.source_check ? `<div class="small ${m.source_check.different ? 'bad' : 'ok'}" data-source-check>게임 목표 판정과 사람별 최초 시각: 같음 ${m.source_check.same}명${m.source_check.different ? ` · <b>다름 ${m.source_check.different}명</b>` : ''}${m.source_check.missing ? ` · 비교 불가 ${m.source_check.missing}명` : ''}</div>` : ''}
      ${m.status ? `<div class="small rv-status" data-status>${Object.entries(m.status).map(([k, n]) => `<span class="tag">${esc((res.status_labels || {})[k] || k)} ${n}명</span>`).join(' ')}</div>` : ''}
      ${m.states ? `<div class="small rv-states">${Object.entries(m.states).filter(([, n]) => n).map(([k, n]) => `<span class="tag">${esc(RV_STATE[k] || k)} ${n}명</span>`).join(' ')}</div>` : ''}
      ${m.kind === 'shortage_rate' && m.rate_all ? `<div class="small" data-short-rates>전체 대상 중 비용 부족 <b>${m.rate_all.num}/${m.rate_all.den}명 = ${pct(m.rate_all.lo)}</b>(판정 기준) · 해금자 중 ${m.rate_unlocked.num}/${m.rate_unlocked.den}명 = ${(m.rate_unlocked.den ? pct(m.rate_unlocked.lo) : "해당 없음")}${m.locked ? ` · 미해금 ${m.locked}명` : ''}${Object.keys(m.short_currencies || {}).length ? `<br>모자란 재화(사람 수, 한 사람이 여러 재화): ${Object.entries(m.short_currencies).map(([c, n]) => `${esc(rvName(names, 'currencies', c))} ${n}명`).join(' · ')}` : ''}<br><span class="muted">${esc(m.formula || '')}</span></div>` : ''}
      ${m.kind === 'value_at' && m.n ? `<div class="small">최소 ${rvFmt(m, m.min_value)} · P10 ${rvFmt(m, m.p10)} · 중앙 ${rvFmt(m, m.value)} · P90 ${rvFmt(m, m.p90)} · 최대 ${rvFmt(m, m.max_value)}</div>` : ''}
      ${m.times ? `<div class="small">완료 시각 P10/P50/P90: ${num(m.times.p10, 0)} / ${num(m.times.p50, 0)} / ${num(m.times.p90, 0)}분</div>` : ''}
      ${m.p10 != null && m.kind === 'median_delay' ? `<div class="small">사람별 간격 P10/P90: ${num(m.p10, 0)} / ${num(m.p90, 0)}분${m.incomplete ? ` · 끝까지 못 간 ${m.incomplete}명` : ''}</div>` : ''}
      ${m.unresolved ? `<div class="small muted">관측이 끝나 판단 못 한 ${m.unresolved}명은 실패로 세지 않아요(범위로 표시).</div>` : ''}
      ${m.target_diff != null ? '' : ''}</div>`).join('');
  const cands = Object.keys(res.by_candidate);
  const ctable = `<div class="card"><h2>후보별 판정</h2>${tw(`<table id="rv-cand-table"><thead><tr><th>후보</th>${mets.map((m) => `<th class="num">${esc(m.label)}</th>`).join('')}<th>판정</th><th>검토할 이유</th></tr></thead><tbody>
    ${cands.map((k) => { const x = res.by_candidate[k]; const bad = x.metrics.filter((m) => m.verdict !== 'in' && m.verdict !== 'measure');
      return `<tr class="click ${k === RV.cand ? 'sel' : ''}" data-cand="${esc(k)}"><td><b>${esc((meta.labels || {})[k] || k)}</b>${k === meta.baseline ? ' <span class="tag">기준</span>' : ''}</td>
      ${x.metrics.map((m) => `<td class="num">${rvFmt(m, m.value)}<div>${rvBadge(m.verdict, m.verdict_label)}</div></td>`).join('')}
      <td>${rvBadge(x.overall, x.overall_label)}</td><td class="small">${bad.map((m) => `${esc(m.label)} ${esc(m.verdict_label)}${m.verdict === 'not_applicable' ? `(${esc((m.not_applicable || []).map((i) => rvName(names, 'investments', i)).join(', '))} 없음)` : ''}`).join(' · ') || '모든 항목 충족'}</td></tr>`; }).join('')}
    ${Object.entries(res.candidate_errors || {}).map(([k, errs]) => `<tr data-cand-error="${esc(k)}"><td><b>${esc((meta.labels || {})[k] || k)}</b></td><td colspan="${mets.length + 1}">${rvBadge('hold', '계산 불가')}</td><td class="small bad">${errs.map((e) => `${esc(e.path)}: ${esc(e.message)}`).join(' · ')}</td></tr>`).join('')}</tbody></table>`)}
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
  const desc = Object.entries(r.describe || {}).map(([k, l]) => `<li><b>${esc((crit.doc.events[k] || {}).label || k)}</b>: ${l.map(esc).join(' · ')}</li>`).join('');
  const growth = run && run.growth_check ? '<div class="card" id="rv-growth-report"><p class="muted">새 성장 보고서 계산 중…</p></div>' : '';
  body.innerHTML = head + growth + (r.filters ? `<div class="warn small" id="rv-filter-note">${esc(r.filters)} → 대상 없음</div>` : '')
    + `<details class="small" id="rv-desc"><summary>이 기준이 실제로 보는 조건</summary><ul>${desc}</ul></details>`
    + `<div class="rv-cards">${cards}</div>${ctable}<div class="rv-two">${hist}${causes}</div>
    <div class="small muted rv-foot">기준 ${esc(r.label)} v${esc(r.revision ?? '-')} · 대상 ${r.population}명 · ${esc(meta.mode_label)}</div>`;
  $$('.rv-link[data-event]').forEach((a) => { a.addEventListener('click', () => { RV.event = a.dataset.event; RV.T = rate.deadline ?? RV.T; rvSave(); }); });
  bindRows('#rv-cand-table tr[data-cand]', (tr) => { RV.cand = tr.dataset.cand; if (RV.comp === RV.cand) RV.comp = ''; rvSave(); rvLoadStudy().then(rvRender); });
  $$('[data-rerun-run]').forEach((b) => { b.onclick = async () => { await api('POST', `/api/runs/${RV.run}/rerun`); toast('다시 실행을 시작했어요'); await rvLoadStudy(); rvRender(); }; });
  rvBindCrit(crit);
  if (run && run.growth_check) rvGrowthReport(run);
}

// 새 성장 실제 구매율 보고서(같은 시드·표본으로 원래 후보와 새 성장 후보를 함께 돌린 실행)
async function rvGrowthReport(run) {
  const box = $('#rv-growth-report'); if (!box) return;
  try {
    const g0 = rvGen();
    const g = await api('POST', '/api/review/growth_report', { run: run.id, cohort: RV.cohort, character: RV.character, style: RV.style, T: Number(RV.T), clock: RV.clock, cycle: RV.clock === 'cycle_minutes' ? Number(RV.cycle) : null });
    if (rvStale(g0) || !document.body.contains(box)) return;
    const o = g.own, nm = g.names, L = g.labels || {};
    const when = o.clock === 'cycle_minutes' ? `${o.cycle}회차 진입 후 ${o.T}분` : `누적 ${o.T}분`;
    const cost = Object.entries(o.cost).map(([c, n]) => `${esc(rvName(nm, 'currencies', c))} ${n}`).join(' + ');
    const d = (x, unit = '') => (x == null ? '해당 없음' : `${x > 0 ? '+' : ''}${num(x, 1)}${unit}`);
    const cx = g.context || {}, pcx = g.price_context || {};
    const chN = (a) => (a && a !== 'all' ? rvName(nm, 'actors', a) : '전체');
    const who = `플레이 그룹 ${esc(cx.cohort === 'all' || !cx.cohort ? '전체' : cx.cohort)} · 첫 캐릭터 ${esc(chN(cx.character))} · 성향 ${esc(cx.style === 'all' || !cx.style ? '전체' : ((RV_DATA.examples || {}).styles || {})[cx.style] || cx.style)}`;
    const mis = (g.context_mismatch || []).length ? `<div class="warn small" id="rv-gr-mismatch">가격 탐색 때 조건(첫 캐릭터 ${esc(chN(pcx.character))} · ${pcx.clock === 'cycle_minutes' ? `${pcx.cycle}회차 진입 후 ${pcx.T}분` : `누적 ${pcx.T}분`})과 지금 화면의 선택이 달라요: ${esc(g.context_mismatch.join(', '))}. 아래 수치는 <b>지금 화면의 선택</b>으로 계산했어요. <button class="small" id="rv-gr-restore">가격 탐색 조건으로 맞추기</button></div>` : '';
    const st = o.effect.stages || [];
    box.innerHTML = `<h2>새 성장 「${esc(o.name)}」 실제 결과 <span class="small muted">${esc(L[g.new] || g.new)} ↔ ${esc(L[g.base] || g.base)} · ${when}까지</span></h2>
      <div class="small" id="rv-gr-context" data-people="${cx.observed_T}">대상: ${who} · 평가 시각 <b>${when}</b>(포함) · 그 시각을 관측한 <b>${cx.observed_T}명</b>(새 성장 후보 기록 ${cx.people_new}명) · 시드 ${esc((cx.seeds || []).join('·'))} × ${esc(cx.runs_per_seed)}명. 해금·확보·구매·효과·소비·기존 성장 변화 모두 이 대상과 시각으로 셉니다.</div>${mis}
      <div class="rv-tiles">
        <div class="rv-tile"><span class="small">해금된 사람</span><b>${o.unlocked}명</b><span class="small muted">/ 관측 ${o.observed}명</span></div>
        <div class="rv-tile"><span class="small">비용 확보</span><b>${o.secured == null ? '비용 없음' : o.secured + '명'}</b></div>
        <div class="rv-tile"><span class="small">실제 구매</span><b>${o.bought}명</b><span class="small muted">해금자 중 ${o.rate_unlocked == null ? '대상 없음' : pct(o.rate_unlocked)} · 전체 ${o.rate_all == null ? '-' : pct(o.rate_all)}</span></div>
        <div class="rv-tile"><span class="small">구매 시각(${when}까지 산 사람)</span><b>${o.time.p50 == null ? '-' : num(o.time.p50, 0) + '분'}</b><span class="small muted">평균 ${num(o.time.mean, 0)} · P10 ${num(o.time.p10, 0)} · P90 ${num(o.time.p90, 0)}</span></div>
        <div class="rv-tile"><span class="small">효과 실제 적용</span><b>${o.effect.applied == null ? '해당 없음(소비만)' : o.effect.applied + '명'}</b><span class="small muted">구매 전후 상태 변화로 셈</span></div></div>
      <div class="small" id="rv-gr-stages">효과 단계: ${st.map((x) => `${esc(x.label)} <b>${x.n}명</b>`).join(' → ')}${(o.effect.notes || []).map((n) => `<div class="warn small">${esc(n)}</div>`).join('')}</div>
      <div class="small" id="rv-gr-spent">비용 ${cost || '없음'} · ${when}까지 소비 합계 ${Object.entries(o.spent_total || {}).map(([c, v]) => `${esc(rvName(nm, 'currencies', c))} ${num(v, 0)}`).join(', ') || '0'} · 1인 평균(÷ ${o.observed}명) ${Object.entries(o.spent_per_player).map(([c, v]) => `${esc(rvName(nm, 'currencies', c))} ${num(v, 2)}`).join(', ') || '0'}
        <span class="muted">(참고: 관측 끝까지 구매 ${o.whole_run.bought}/${o.whole_run.observed}명 · 1인 평균 ${Object.entries(o.whole_run.spent_per_player).map(([c, v]) => `${esc(rvName(nm, 'currencies', c))} ${num(v, 2)}`).join(', ') || '0'})</span>
        · 못 산 이유: 미해금 ${o.causes.locked}명 · 비용 부족 ${o.causes.cost_short}명 · 살 수 있었지만 안 삼 ${o.causes.investable_not_bought}명</div>
      <div class="rv-note">가늠값 ${g.estimate && g.estimate.rate != null ? pct(g.estimate.rate) : '없음'} → 실제 ${g.actual_rate == null ? '대상 없음' : pct(g.actual_rate)}${g.estimate_gap != null ? ` (${d(g.estimate_gap * 100, '%p')})` : ''}. ${g.why.map(esc).join(' ')}
        <div class="small muted">가늠값 = 새 성장이 없던 원래 실행에서, 해금된 사람이 그 시각 재고로 바로 살 수 있었던 비율. 실제값 = 새 성장을 넣고 다시 돌린 실행에서 그 시각까지 실제로 산 비율(우선순위·다른 성장과의 경합·이후 경로 변화 반영).</div></div>
      <details open><summary>기존 성장에 준 영향(${g.impact_total}개 변화)</summary>${tw(`<table id="rv-impact"><thead><tr><th>성장</th><th class="num">구매율 원래</th><th class="num">새 성장 후</th><th class="num">차이</th><th class="num">중앙 시각 차이</th><th>같은 재화</th></tr></thead><tbody>
        ${g.impact.map((x) => `<tr><td>${esc(x.name)}${rvId(x.investment)}</td><td class="num">${x.rate_base == null ? '해당 없음' : `${pct(x.rate_base)} <span class="small muted">${x.hit_base}/${x.n_base}</span>`}</td><td class="num">${x.rate_new == null ? '해당 없음' : `${pct(x.rate_new)} <span class="small muted">${x.hit_new}/${x.n_new}</span>`}</td><td class="num">${x.rate_diff == null ? '해당 없음' : d(x.rate_diff * 100, '%p')}</td><td class="num">${d(x.p50_diff, '분')}</td><td>${x.shares_cost ? '경합' : ''}</td></tr>`).join('') || '<tr><td colspan="6" class="muted">바뀐 성장이 없어요</td></tr>'}</tbody></table>`)}</details>
      <details><summary>재화·이월·경합</summary>${tw(`<table><thead><tr><th>재화</th><th class="num">잔고 원래 → 후</th><th class="num">잔고 0 원래 → 후</th><th class="num">소비 원래 → 후</th><th class="num">2회차 이월 원래 → 후</th></tr></thead><tbody>
        ${Object.values(g.currencies).map((c) => `<tr><td>${esc(c.name)}</td><td class="num">${num(c.balance_base, 2)} → ${num(c.balance_new, 2)}</td><td class="num">${c.zero_base ?? '-'} → ${c.zero_new ?? '-'}명</td><td class="num">${num(c.spent_base, 2)} → ${num(c.spent_new, 2)}</td><td class="num">${c.carry_base == null ? '해당 없음' : `${num(c.carry_base, 2)} → ${num(c.carry_new, 2)}`}</td></tr>`).join('')}</tbody></table>`)}
        <div class="small">${g.contention.length ? `새 성장 비용을 지키느라 보류된 성장: ${g.contention.map((x) => `${esc(x.name)} ${x.count}명`).join(', ')}` : '새 성장 때문에 보류된 다른 성장은 기록되지 않았어요.'}</div></details>`;
    const rb = $('#rv-gr-restore');
    if (rb) rb.onclick = () => { ['cohort', 'character', 'style', 'clock'].forEach((k) => { if (pcx[k] != null) RV[k] = pcx[k]; }); if (pcx.T != null) RV.T = pcx.T; if (pcx.cycle != null) RV.cycle = pcx.cycle; rvSave(); rvRender(); };
  } catch (e) { box.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; }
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
  $('#rv-goal').onchange = async (e) => { if (!e.target.value) return; const doc = await api('POST', '/api/review/from_goal', { run: RV.run, cand: RV.cand, goal: e.target.value }); rvCritEditor(null, doc); };
}

// 기준 편집 창: 자주 쓰는 칸은 양식, 묶음 조건(전부/하나 이상 중첩)은 고급(JSON)에서.
function rvCritEditor(crit, preset) {
  const pk = rvPk();
  const doc = clone(preset || (crit ? crit.doc : { format: 'review-criteria/1', label: '', population: { subject: 'first_character' },
    events: { done: { label: '', event: 'first_invested', investment: Object.keys(pk.investments)[0] } },
    metrics: [{ key: 'rate', label: '', kind: 'rate_by_deadline', event: 'done', clock: 'play_minutes', deadline_inclusive: 150, unit: 'ratio', min: 0.8, required: true }] }));
  const opt = (coll, sel, blank) => `${blank ? '<option value="">(없음)</option>' : ''}${Object.entries(pk[coll] || {}).map(([k, d]) => `<option value="${esc(k)}" ${k === sel ? 'selected' : ''}>${esc(d.name || d.label || k)}${rvId(k)}</option>`).join('')}`;
  let described = (preset && preset.describe) || null;
  delete doc.describe;
  const optList = (arr, sel) => arr.map(([k, l]) => `<option value="${esc(k)}" ${k === sel ? 'selected' : ''}>${esc(l)}</option>`).join('');
  const condRow = (c, ei, ci) => {
    const t = c.type;
    const f = [];
    // 양식에 없는 엔진 조건(습득 수·동료·회차·중첩 등)은 바꾸지 않고 그대로 보존한다(사라지지 않게 잠금)
    if (!RV_COND[t] && !['all', 'any'].includes(t)) {
      const txt = (described && (described[ei] || [])[ci]) || `${t} ${JSON.stringify(Object.fromEntries(Object.entries(c).filter(([k]) => k !== 'type')))}`;
      return `<div class="rv-cond rv-locked" data-ei="${ei}" data-ci="${ci}" data-locked="1"><span class="tag">게임 조건 그대로</span> <span class="small">${esc(txt)}</span><button class="link" data-cdel>빼기</button></div>`;
    }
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
      ${e.cycle || e.engine_view || e.source_goal ? `<div class="small muted">${e.source_goal ? `게임 목표 ${esc(e.source_goal)}에서 가져옴 · ` : ''}${e.cycle ? `${e.cycle}회차 안에서만 · ` : ''}${e.engine_view ? '목표 대상 캐릭터 상태로 판정(게임 판정과 같음)' : ''}</div>` : ''}
      ${e.event !== 'first_invested' ? `${(e.all || e.any || []).map((c, ci) => condRow(c, k, ci)).join('')}<button class="small" data-cadd="${esc(k)}">조건 더하기</button>` : ''}
      <div class="ferr" data-err="events.${esc(k)}"></div></div>`).join('');
  const evOpts = (sel) => Object.keys(doc.events).map((k) => `<option value="${esc(k)}" ${k === sel ? 'selected' : ''}>${esc(doc.events[k].label || k)}</option>`).join('');
  const pctv = (v) => (v == null ? '' : Math.round(v * 1000) / 10);
  const mUnit = (m) => (m.unit === 'minutes' ? '분' : m.unit === 'value' ? (m.currency ? '개' : '능력치') : '%');
  const mHtml = () => doc.metrics.map((m, i) => `<div class="rv-met card" data-mi="${i}"><div class="row">
      <label class="f rv-wide">이름<input data-m="label" value="${esc(m.label || '')}"></label>
      <label class="f">종류<select data-m="kind">${optList(Object.entries(RV_METRIC_KIND), m.kind)}</select></label>
      ${['median_delay', 'same_timestamp_rate'].includes(m.kind) ? `<label class="f">먼저<select data-m="start">${evOpts(m.start)}</select></label><label class="f">나중<select data-m="end">${evOpts(m.end)}</select></label>`
        : `<label class="f">사건<select data-m="event">${evOpts(m.event)}</select></label>`}
      <label class="f">시간 기준<select data-m="clock">${optList(Object.entries(RV_CLOCK), m.clock || 'play_minutes')}</select></label>
      ${m.clock === 'cycle_minutes' ? `<label class="f">회차<input data-m="cycle" type="number" min="1" value="${esc(m.cycle ?? 2)}"></label>` : ''}
      ${m.clock === 'since' ? `<label class="f">기준 사건<select data-m="since">${evOpts(m.since)}</select></label>` : ''}
      ${m.kind === 'rate_by_deadline' || m.kind === 'shortage_rate' || m.kind === 'value_at' ? `<label class="f">기한(포함)<input data-m="deadline_inclusive" type="number" value="${esc(m.deadline_inclusive ?? 150)}"></label>` : ''}
      ${m.kind === 'value_at' ? `<label class="f">무엇의 값<select data-m="target">${Object.entries(pk.currencies || {}).map(([c, d]) => `<option value="currency:${esc(c)}" ${m.currency === c ? 'selected' : ''}>보유량 · ${esc(d.name || c)}</option>`).join('')}${Object.entries(pk.stats || {}).map(([c, d]) => `<option value="stat:${esc(c)}" ${!m.currency && m.stat === c ? 'selected' : ''}>능력치 · ${esc(d.name || c)}</option>`).join('')}</select></label>` : ''}
      <label class="f">최소(${esc(mUnit(m))})<input data-m="min" type="number" value="${esc(m.unit === 'ratio' || !m.unit ? pctv(m.min) : m.min ?? '')}"></label>
      <label class="f">최대(${esc(mUnit(m))})<input data-m="max" type="number" value="${esc(m.unit === 'ratio' || !m.unit ? pctv(m.max) : m.max ?? '')}"></label>
      <label class="f"><span><input type="checkbox" data-m="required" ${m.required !== false ? 'checked' : ''}> 필수</span></label>
      <button class="link" data-mdel>항목 빼기</button></div><div class="ferr" data-err="metrics[${i}]"></div></div>`).join('');
  const popHtml = () => { const p = doc.population || {}; return `<div class="row">
      <label class="f">플레이 그룹<select data-p="cohorts"><option value="">전체</option>${Object.entries(pk.cohorts).map(([c, d]) => `<option value="${esc(c)}" ${(p.cohorts || [])[0] === c ? 'selected' : ''}>${esc(d.label || c)}</option>`).join('')}</select></label>
      <label class="f">첫 캐릭터<select data-p="characters"><option value="">전체</option>${Object.entries(pk.actors || {}).map(([a, d]) => `<option value="${esc(a)}" ${(p.characters || [])[0] === a ? 'selected' : ''}>${esc(d.name || a)}</option>`).join('')}</select></label>
      ${p.subject && p.subject !== 'first_character' ? `<span class="small muted">판정 캐릭터: ${esc(((pk.actors || {})[p.subject] || {}).name || p.subject)}${(p.groups || []).length ? ` · 사전 배정 그룹 ${esc(p.groups.join(', '))}` : ''}</span>` : ''}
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
      // 회차 범위·판정 캐릭터·출처 목표 같은 사건 설정은 그대로 둔다(양식에 칸이 없어도 버리지 않는다)
      const e = Object.assign({}, old, { label: $('[data-e=label]', el).value, event: $('[data-e=event]', el).value });
      delete e.all; delete e.any; delete e.investment; delete e.cond;
      if (e.event === 'first_invested') e.investment = ($('[data-e=investment]', el) || {}).value || old.investment || Object.keys(pk.investments)[0];
      else {
        const lst = (old.all || old.any || []).map((c) => clone(c));
        $$('.rv-cond', el).forEach((ce) => { const ci = Number(ce.dataset.ci); const c = lst[ci] || {}; if (ce.dataset.locked) return; const nt = $('[data-c=type]', ce).value;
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
        if (k === 'target') { const [kind, id] = v.split(':'); delete m.currency; delete m.stat; m[kind] = id; return; }
        if (['min', 'max'].includes(k)) { if (v === '') delete m[k]; else m[k] = m.unit === 'ratio' || !m.unit ? Number(v) / 100 : Number(v); }
        else if (['cycle', 'deadline_inclusive'].includes(k)) { if (v === '') delete m[k]; else m[k] = Number(v); }
        else m[k] = v; });
      const nu = m.kind === 'median_delay' ? 'minutes' : m.kind === 'value_at' ? 'value' : 'ratio';
      if (nu !== m.unit) { delete m.min; delete m.max; }      // 단위가 바뀌면 이전 경계값을 다른 단위로 읽지 않는다
      m.unit = nu;
      if (m.kind === 'value_at' && !m.currency && !m.stat) m.currency = Object.keys(pk.currencies)[0];
      if (m.kind !== 'value_at') { delete m.currency; delete m.stat; }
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
    <details open class="small"><summary>판정에 쓰는 조건(실행 데이터 기준 설명)</summary><ul id="rv-ed-desc"></ul></details>
    <div class="row"><button class="primary" id="rv-ed-save">저장하고 다시 계산</button><button id="rv-ed-check">검사만</button><button id="rv-ed-cancel">닫기</button></div>`, (box, close) => {
    draw(box);
    $('#rv-ed-cancel', box).onclick = close;
    const check = async (quiet) => { readForm(box); const r = await api('POST', '/api/review/check', { study: RV.sid, run: RV.run, cand: RV.cand, doc }); showErrs(box, r.errors);
      if (r.describe) { described = r.describe; $('#rv-ed-desc', box).innerHTML = Object.entries(r.describe).map(([k, l]) => `<li><b>${esc((doc.events[k] || {}).label || k)}</b>: ${l.map(esc).join(' · ')}</li>`).join(''); }
      if (r.ok && !quiet) toast('문제 없어요'); };
    $('#rv-ed-check', box).onclick = () => check(false);
    check(true);
    $('#rv-ed-save', box).onclick = async () => {
      readForm(box);
      try {
        const d = await api('POST', '/api/review/criteria', { study: RV.sid, run: RV.run, cand: RV.cand, doc, id: crit && !crit.example ? crit.id : null, from: crit && crit.example ? crit.id : null });
        RV.crit = d.id; rvSave(); close(); toast(`저장했어요(v${d.revision}). 같은 기록으로 다시 계산했어요.`);
        await rvLoadStudy(); rvRender();
      } catch (e) { showErrs(box, (e.data && e.data.errors) || [{ path: '', message: e.message }]); }
    };
  }, '검토 기준 편집');
}

// ------------------------------------------------------------ ② 재화 관리표
async function rvWallet() {
  const body = $('#rv-body');
  const g0 = rvGen();
  const res = await api('POST', '/api/review/wallet', rvBody());
  if (rvStale(g0)) return;
  const t = res.table, c2 = res.compare, names = res.names;
  const compRow = (cur) => (c2 ? c2.rows.find((r) => r.currency === cur) : null);
  const groups = {};
  t.rows.forEach((r) => { (groups[r.kind] = groups[r.kind] || []).push(r); });
  if (!RV.cur || !t.rows.some((r) => r.currency === RV.cur)) RV.cur = (t.rows.find((r) => r.kind === 'material' && r.spent) || t.rows[0]).currency;
  const cell = (r, k, d = 2) => { const v = r[k]; const o = compRow(r.currency); return `<td class="num nowrap">${v == null ? '—' : num(v, d)}${o && o[k] != null && Math.abs(o[k] - (v || 0)) > 1e-9 ? `<div class="small rv-comp">${num(o[k], d)}</div>` : ''}</td>`; };
  const cyc = RV.clock === 'cycle_minutes';
  const ncol = cyc ? 8 : 7;
  const tbl = `<table id="rv-wallet-table"><thead><tr><th>항목</th>${cyc ? '<th class="num" title="이전 회차에서 넘어온 재고(회차 진입 시점)">이월</th>' : ''}<th class="num">획득</th><th class="num">소비</th><th class="num">잔량</th><th class="num">잔고 0</th><th class="num" title="그 시각까지 이 재화의 거래가 한 번도 없는 사람(재고가 있어도 거래가 없을 수 있어요)">거래 없음</th><th class="num">부족</th></tr></thead><tbody>
    ${['currency', 'material', 'progress'].filter((k) => groups[k]).map((k) => `<tr class="rv-grp"><td colspan="${ncol}">${RV_KIND[k]}</td></tr>
      ${groups[k].map((r) => `<tr class="click ${r.currency === RV.cur ? 'sel' : ''}" data-cur="${esc(r.currency)}"><td><b>${esc(r.name)}</b>${r.origin ? `<span class="small muted"> · ${esc(rvName(names, 'regions', r.origin))}</span>` : ''}</td>
        ${cyc ? cell(r, 'opening') : ''}${cell(r, 'earned')}${r.kind === 'progress' ? '<td class="num">—</td>' : cell(r, 'spent')}${cell(r, 'balance')}<td class="num nowrap">${r.kind === 'progress' ? '—' : r.zero + '명'}</td><td class="num nowrap">${r.no_trade}명</td><td class="num nowrap">${r.kind === 'progress' ? '—' : r.short + '명'}</td></tr>`).join('')}`).join('')}
    ${res.items.length ? `<tr class="rv-grp"><td colspan="${ncol}">보유 조건 아이템(쓰지 않고 가지고만 있으면 되는 것) · 같은 시간 기준</td></tr>${res.items.map((it) => `<tr data-item="${esc(it.item)}"><td>${esc(it.name)}<div class="small muted">${it.used_by.length ? `${it.used_by.map((i) => esc(rvName(names, 'investments', i))).join(', ')}의 조건` : '성장 비용·조건에 쓰이지 않음(진행·해금 표시)'}</div></td><td class="num" colspan="${ncol - 3}">${!it.recorded ? '기록 부족' : !it.observed ? '대상 없음' : `${it.holders}명 보유`}</td><td class="num" colspan="2">${it.observed}명 중</td></tr>`).join('')}` : ''}
  </tbody></table>`;
  body.innerHTML = `${t.observed ? '' : `<div class="warn" id="rv-no-target">${RV.clock === 'cycle_minutes' ? `${RV.cycle}회차에 진입해 ` : ''}${esc(RV.T)}분까지 관측된 사람이 없어요 — 대상 없음(0명은 0%·잔고 0이 아니에요).</div>`}
    <div class="row rv-time"><h2>${RV.clock === 'cycle_minutes' ? `${RV.cycle}회차 진입 후 ` : '누적 '}${esc(RV.T)}분까지</h2>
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
  const g0 = rvGen();
  const d = await api('POST', '/api/review/wallet_detail', rvBody({ currency: RV.cur }));
  if (rvStale(g0) || !document.body.contains(box)) return;
  const names = d.names;
  const ruleLabel = (rid) => { const r = (d.rules.give || []).find((x) => x.rule === rid); const cn = r ? rvName(names, 'contents', r.content) : rid; return `${esc(cn)} · ${esc(r ? (WHEN_LABEL[r.when] || r.when) : '')}`; };
  const comp = d.compare;
  const diff = (k) => (comp && comp[k] != null ? `<div class="small rv-comp">비교안 ${num(comp[k], 2)}</div>` : '');
  const fs = d.first_short || {};
  const costs = (d.costs || []).map((h) => `<tr data-cost="${esc(h.investment)}"><td>${esc(h.name)}${rvId(h.investment)}</td><td class="num">${h.prereq}</td><td class="num">${h.secured == null ? '비용 없음' : h.secured}</td><td class="num">${h.investable}</td><td class="num">${h.invested}</td>
      <td class="num">${h.waited}${h.wait_p50 != null ? `<div class="small muted">중앙 ${num(h.wait_p50, 0)}분</div>` : ''}</td><td class="num">${h.short_at_T}</td>
      <td class="small">${Object.entries(h.balance_after || {}).map(([c, v]) => `${esc(rvName(names, 'currencies', c))} ${num(v.mean, 1)}(0개 ${v.zero}명)`).join(', ') || '-'}${h.free_cost ? ` · 무료 ${h.free_cost}명` : ''}${h.alt_acquired ? ` · 다른 방법 획득 ${h.alt_acquired}명` : ''}</td></tr>`).join('');
  box.innerHTML = `<div class="row"><h2>${esc(d.name)}</h2><span class="small muted">${esc(RV_KIND[d.kind] || d.kind)}${d.origin ? ' · 산지 ' + esc(rvName(names, 'regions', d.origin)) : ''}${d.role ? ' · ' + esc(d.role) : ''}${RV.ids ? ` · <code>${esc(d.currency)}</code>` : ''}</span></div>
    <div class="rv-tiles"><div class="rv-tile"><span class="small">누적 획득</span><b>${num(d.earned, 2)}</b>${diff('earned')}</div><div class="rv-tile"><span class="small">실제 소비</span><b>${d.kind === 'progress' ? '—' : num(d.spent, 2)}</b>${diff('spent')}</div>
      <div class="rv-tile"><span class="small">남은 양</span><b>${num(d.balance, 2)}</b>${diff('balance')}</div><div class="rv-tile" id="rv-per-hour"><span class="small">시간당 획득/소비</span><b>${d.earned_per_hour == null ? '—' : num(d.earned_per_hour, 2)} / ${d.spent_per_hour == null ? '—' : num(d.spent_per_hour, 2)}</b>${d.per_hour_note ? `<span class="small muted">${esc(d.per_hour_note)}</span>` : ''}</div></div>
    ${rvChart(d)}
    <div class="small">잔량 하위 10% ${num(d.p10, 1)} / 중앙값 ${num(d.p50, 1)} / 상위 10% ${num(d.p90, 1)} · 잔고 0: ${d.zero}명 / ${d.observed}명${d.overflow ? ` · 상한 초과로 못 받음 ${num(d.overflow, 2)}` : ''}</div>
    <div class="rv-note">${fs.missing_record ? '처음 부족해진 시각: 기록 부족(이 실행에는 회차별 부족 기록이 없어요. 다시 실행하면 볼 수 있어요). ' : fs.n ? `처음 부족해진 사람 ${fs.n}명(중앙 ${num(fs.p50, 0)}분${fs.basis ? ' · ' + esc(fs.basis) : ''}). ` : ''}${(d.delayed || []).length ? `이 재화가 모자라 늦어진 성장: ${d.delayed.map((x) => `<b>${esc(rvName(names, 'investments', x.investment))}</b> ${x.n}명`).join(', ')}` : '이 재화 때문에 기준 성장이 늦어진 사람은 없어요.'}</div>
    <div class="rv-two"><div><h3>얻은 곳(1인 평균)</h3><ul class="rv-list">${d.sources.map((s) => `<li><a href="#" data-src="${esc(s.id)}">${s.id === '@exchange' ? '교환' : ruleLabel(s.id)}</a><b>${num(s.per_player, 2)}</b></li>`).join('') || '<li class="muted">없음</li>'}</ul></div>
      <div><h3>쓴 곳(1인 평균)</h3><ul class="rv-list">${d.sinks.map((s) => `<li><a href="#" data-sink="${esc(s.id)}">${esc(rvName(names, 'investments', s.id))}</a><b>${num(s.per_player, 2)}</b></li>`).join('') || '<li class="muted">없음</li>'}</ul></div></div>
    ${costs ? `<h3>이 재화를 쓰는 성장의 비용 이력(${RV.clock === 'cycle_minutes' ? `${RV.cycle}회차 진입 후 ` : '누적 '}${esc(RV.T)}분까지, 사람 수)</h3>${tw(`<table id="rv-cost-history" class="small"><thead><tr><th>성장</th><th class="num">선행 충족</th><th class="num">비용 첫 확보</th><th class="num">투자 가능</th><th class="num">투자</th><th class="num">비용 기다림</th><th class="num">지금 부족</th><th>투자 직후 남은 재고</th></tr></thead><tbody>${costs}</tbody></table>`)}
      <div class="small muted">비용 확보는 같은 시각에 받고 바로 쓴 순간도 포함해요(장부 처리 순서 기준). 비용 부족은 「미장착」으로 세지 않아요.</div>` : ''}
    <div class="small muted">이름을 누르면 지금 검토 중인 후보와 연결된 변경안의 게임 데이터 표로 가서 수량을 고칠 수 있어요. 고친 뒤에는 다시 실행해야 결과가 바뀌어요.</div>`;
  $$('[data-src]', box).forEach((a) => { a.onclick = (e) => { e.preventDefault(); const r = (d.rules.give || []).find((x) => x.rule === a.dataset.src); rvGoDesign('rules', r ? r.content : a.dataset.src); }; });
  $$('[data-sink]', box).forEach((a) => { a.onclick = (e) => { e.preventDefault(); rvGoDesign('investments', a.dataset.sink); }; });
  const svg = $('#rv-chart', box);
  if (svg) svg.onclick = (e) => { const r = svg.getBoundingClientRect(); const x = (e.clientX - r.left) / r.width * Number(svg.dataset.w); const t = Math.round(Math.max(0, (x - 40) / (Number(svg.dataset.w) - 50)) * Number(svg.dataset.tmax) / 5) * 5; RV.T = t; rvSave(); RV.scroll.wallet = window.scrollY; rvRender(); };
}

// 지급처·소비처 → 게임 데이터 표의 그 행. 표는 변경안(프로젝트)에서만 고칠 수 있어 가장 최근 변경안을 열고, 없으면 새로 만든다.
async function rvGoDesign(tab, q) {
  // 가장 최근 변경안이 아니라, 지금 검토 중인 실행·후보와 연결된 변경안을 연다(없으면 그 후보 스냅숏을 복제해 만든다)
  const r = await api('POST', '/api/review/design_project', { run: RV.run, cand: RV.cand });
  if (r.how === 'created') toast(`「${r.name}」 변경안을 만들었어요(검토 중인 후보의 데이터 그대로, 원본은 그대로)`);
  D.tab = tab; D.q = q; D.filter = 'all'; D.cand = null;
  location.hash = `#/design/${RV.sid}/${r.draft}`;
}

function rvChart(d) {
  const pts = d.series.points; const cp = (d.compare_series || {}).points || [];
  if (!pts.length) return '<div class="muted small">그래프로 볼 기록이 없어요.</div>';
  const W = 560, H = 210, L = 40, B = 24, T0 = 8;
  const tmax = Math.max(pts[pts.length - 1][0], Number(RV.T));
  const vmax = Math.max(1e-9, ...pts.map((p) => Math.max(p[1], p[2], p[3])), ...cp.map((p) => Math.max(p[1], p[2], p[3])));
  const X = (t) => L + (t / tmax) * (W - L - 10), Y = (v) => H - B - (v / vmax) * (H - B - T0);
  const stepPts = (arr, i) => arr.flatMap((p, k) => (k ? [[p[0], arr[k - 1][i]], [p[0], p[i]]] : [[p[0], p[i]]]));
  const line = (arr, i, cls) => `<polyline class="${cls}" points="${stepPts(arr, i).map((p) => `${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(' ')}"/>`;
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
// 깔때기: 전체 → 대상 → 캐릭터 → 회차 → 선행 → 해금 → 지킬 비용 차감 → 모든 재화 동시 충족 → 구매 가능.
// 비율은 해금자 기준과 전체 기준을 함께 보인다. 해금자 0명이면 「대상 없음」. 입력이 바뀌면 이전 결과는 지운다.
function rvPrice(wallet) {
  const pk = rvPk();
  const crit = (RV_DATA.crits || []).find((c) => c.id === RV.crit);
  const evs = crit ? Object.entries(crit.doc.events) : [];
  const spend = Object.entries(pk.currencies).filter(([, c]) => c.kind !== 'progress' && c.spendable !== false);
  const P = rvPrice.state = Object.assign({ name: '선택 기술', id: '', actor: '', requires: [], cycle: '', ranges: [], protect: [], rate: [40, 60], event: '', kind: 'consume',
    effects: [], teaches: [], template: '', priority: 'after' }, rvPrice.state || {});
  if (!P.ranges.length) P.ranges = [{ cur: spend[0][0], min: 1, max: 3 }];
  P.ranges = P.ranges.filter((r) => pk.currencies[r.cur]);
  if (P.event && !evs.some(([k]) => k === P.event)) P.event = '';
  const invOpts = (sel) => Object.entries(pk.investments).map(([k, d]) => `<option value="${esc(k)}" ${(Array.isArray(sel) ? sel.includes(k) : sel === k) ? 'selected' : ''}>${esc(d.name || k)}${rvId(k)}</option>`).join('');
  const mc = (pk.campaign && pk.campaign.max_cycles) || 1;
  const html = () => `<h3>새 성장 비용 가늠하기</h3>
    <div class="small muted">검토 중인 후보 <b>${esc(((rvCurRun() || {}).labels || {})[RV.cand] || RV.cand)}</b>의 실행 기록으로, ${RV.clock === 'cycle_minutes' ? `${RV.cycle}회차 진입 후 ` : '누적 '}${esc(RV.T)}분 시점 재고를 봐요.
      이것은 <b>가늠값</b>이에요. 실제 구매율은 새 성장을 넣고 다시 실행한 결과에서만 알 수 있어요.</div>
    <div class="formgrid rv-pf">
      <label class="f">이름<input id="pr-name" value="${esc(P.name)}"></label><div class="ferr" data-err="name"></div>
      <label class="f">캐릭터(전용이면)<select id="pr-actor"><option value="">(공용)</option>${Object.entries(pk.actors || {}).map(([a, d]) => `<option value="${esc(a)}" ${a === P.actor ? 'selected' : ''}>${esc(d.name || a)}</option>`).join('')}</select></label><div class="ferr" data-err="actor"></div>
      <label class="f">선행 성장<select id="pr-req" multiple size="3">${invOpts(P.requires)}</select></label><div class="ferr" data-err="requires"></div>
      <label class="f">해금 회차<select id="pr-cycle"><option value="">(없음)</option>${Array.from({ length: mc }, (_, i) => i + 1).map((c) => `<option ${String(c) === String(P.cycle) ? 'selected' : ''}>${c}</option>`).join('')}</select></label><div class="ferr" data-err="cycle"></div>
      <label class="f">대상(이 사건을 이룬 사람)<select id="pr-ev"><option value="">(관측된 전원)</option>${evs.map(([k, e]) => `<option value="${esc(k)}" ${k === P.event ? 'selected' : ''}>${esc(e.label || k)}</option>`).join('')}</select></label><div class="ferr"></div>
      <label class="f">목표 구매 가능률(%)<span><input id="pr-rmin" type="number" min="0" max="100" value="${P.rate[0]}" style="width:5em">~<input id="pr-rmax" type="number" min="0" max="100" value="${P.rate[1]}" style="width:5em"></span></label><div class="ferr" data-err="rate_range"></div>
    </div>
    <h4>비용 재화와 범위(같은 값이면 고정, 여러 재화는 같은 사람이 모두 가져야 해요)</h4>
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
    const stale = () => { const o = $('#pr-out'); if (o && o.dataset.sig) { o.innerHTML = '<div class="warn small" id="pr-stale">입력이 바뀌었어요. 이전 결과는 지웠어요 — 「조합 찾기」로 다시 계산하세요.</div>'; o.dataset.sig = ''; } };
    const bind = () => {
      $('#pr-close').onclick = close;
      $$('input, select', $('.rv-pf', box).parentNode).forEach((el) => { if (!el.closest('#pr-out')) el.addEventListener('change', stale); });
      $('#pr-radd').onclick = () => { read(); const used = new Set(P.ranges.map((r) => r.cur)); const c = spend.find(([k]) => !used.has(k)); if (c) P.ranges.push({ cur: c[0], min: 1, max: 1 }); redraw(); };
      $$('[data-rdel]', box).forEach((b) => { b.onclick = () => { read(); P.ranges.splice(Number(b.closest('.rv-range').dataset.i), 1); redraw(); }; });
      $('#pr-run').onclick = async () => {
        read();
        const ranges = {}; const bad = [];
        P.ranges.forEach((r) => { if (ranges[r.cur]) bad.push({ path: `ranges.${r.cur}`, message: '같은 재화를 두 번 넣었어요' }); ranges[r.cur] = [r.min, r.max]; });
        if (!(P.rate[0] <= P.rate[1])) bad.push({ path: 'rate_range', message: '최소 ≤ 최대' });
        if (bad.length) return errs(bad);
        try {
          const res = await api('POST', '/api/review/price', rvBody({ ranges, rate_range: [P.rate[0] / 100, P.rate[1] / 100], protect: P.protect, eligible_event: P.event || null,
            growth: { actor: P.actor || null, requires: P.requires, cycle: P.cycle ? Number(P.cycle) : null } }));
          errs([]); rvPriceOut(res, P, close, pk);
        } catch (e) { errs((e.data && e.data.errors) || [{ path: '', message: e.message }]); }
      };
    };
    bind();
  }, '새 성장 비용 가늠하기');
}

function rvPriceOut(res, P, close, pk) {
  const names = res.names;
  const cost = (c) => Object.entries(c).filter(([, n]) => n).map(([k, n]) => `${esc(rvName(names, 'currencies', k))} ${n}`).join(' + ') || '무료';
  const rows = res.rows, f = res.funnel;
  const out = $('#pr-out');
  out.dataset.sig = JSON.stringify(res.inputs || {});
  const LK = { actor_not_joined: '그 캐릭터 미합류', not_controlled: '준비된 뒤 그 시각까지 그 캐릭터를 조작한 적 없음', character: '다른 첫 캐릭터(조작 이력 없는 이전 기록)', cycle: '해금 회차 전', prereq: '그 캐릭터의 선행 성장 미완료' };
  const EX = { not_entered: '회차 미진입', unobserved: '그 시각까지 관측 안 됨', population: '기준 대상 밖', event: '대상 사건 미달성' };
  const none = !f.unlocked;
  out.innerHTML = `<div class="rv-funnel-row small" id="pr-funnel">
      <span>전체 <b>${f.total}</b></span> → <span>대상 <b>${f.target}</b>${Object.keys(f.excluded_by).length ? ` <span class="muted">(${Object.entries(f.excluded_by).map(([k, n]) => `${EX[k] || k} ${n}`).join(', ')} 제외)</span>` : ''}</span>
      → <span>해금 <b>${f.unlocked}</b></span>${f.locked ? ` <span class="muted">(잠김 ${f.locked}: ${Object.entries(f.locked_by).map(([k, n]) => `${LK[k] || k} ${n}`).join(', ')})</span>` : ''}
      ${res.protected_people ? ` · 지킬 비용을 뺀 사람 ${res.protected_people}명` : ''}</div>
    ${none ? '<div class="warn" id="pr-none"><b>대상 없음</b>: 그 시각에 이 성장을 해금한 사람이 없어요. 비율을 0%로 보지 않아요. 시각·회차·선행 조건을 확인하세요.</div>' : ''}
    ${tw(`<table id="pr-table"><thead><tr><th></th><th>비용</th><th class="num">살 수 있음</th><th class="num">비용 부족</th><th class="num">해금자 중</th><th class="num">대상 전체 중</th><th>목표 범위</th><th>가장 모자란 재화</th><th class="num" title="해금·지킬 비용을 무시하고 재고만 본 참고값">잠재 구매력(참고)</th></tr></thead><tbody>
    ${rows.map((r, i) => `<tr class="${r.in_range ? 'rv-in' : ''}"><td><input type="radio" name="pr-pick" value="${i}" ${i === Math.max(0, rows.findIndex((x) => x.in_range)) ? 'checked' : ''}></td><td>${cost(r.cost)}</td>
      <td class="num">${none ? '-' : r.affordable + '명'}</td><td class="num">${none ? '-' : r.short + '명'}</td><td class="num"><b>${r.rate == null ? '대상 없음' : pct(r.rate)}</b></td><td class="num">${r.rate_all == null ? '-' : pct(r.rate_all)}</td>
      <td>${r.in_range == null ? '-' : r.in_range ? '<span class="badge rv-ok">범위 안</span>' : '<span class="badge rv-none">범위 밖</span>'}</td><td class="small">${r.most_short ? `${esc(rvName(names, 'currencies', r.most_short))} (${(r.short_by || {})[r.most_short]}명 부족)` : '-'}</td>
      <td class="num small muted">${r.potential_rate == null ? '-' : pct(r.potential_rate)}</td></tr>`).join('')}</tbody></table>`)}
    ${res.nearest ? `<div class="small">범위 안 후보가 없어 가장 가까운 후보: ${cost(res.nearest.cost)} ${pct(res.nearest.rate)}</div>` : ''}
    <details><summary class="small">같은 재화를 쓰는 다른 성장(경합)</summary>${Object.entries(res.contention).map(([c, l]) => `<div class="small"><b>${esc(rvName(names, 'currencies', c))}</b>: ${l.map((x) => `${esc(x.name)} ${x.cost}${x.actor ? ` (${esc(rvName(names, 'actors', x.actor))})` : ''}`).join(', ')}</div>`).join('')}</details>
    <div class="small muted">${esc(res.note)}</div>
    <h4>고른 비용으로 새 성장 넣기 (검토 중인 후보의 데이터·정책·변경을 그대로 복제)</h4>
    <div class="row"><label class="f">효과<select id="pr-kind">${Object.entries(RV_GKIND).map(([k, l]) => `<option value="${k}" ${k === P.kind ? 'selected' : ''}>${esc(l)}</option>`).join('')}${Object.entries(RV_GKIND_OFF).map(([k, l]) => `<option value="${k}" disabled>${esc(l)}</option>`).join('')}</select></label>
      <label class="f">구매 우선순위<select id="pr-prio"><option value="after" ${P.priority === 'after' ? 'selected' : ''}>선행 성장 바로 뒤</option><option value="first" ${P.priority === 'first' ? 'selected' : ''}>맨 앞</option><option value="last" ${P.priority === 'last' ? 'selected' : ''}>맨 뒤</option></select></label>
      <label class="f">성장 ID(고급)<input id="pr-id" value="${esc(P.id || '')}" placeholder="비우면 자동"></label></div>
    <div id="pr-kind-box"></div>
    <div class="row"><button class="primary" id="pr-apply" ${none ? 'title="대상 없음이어도 넣을 수는 있어요. 실제 실행으로 확인하세요."' : ''}>변경안에 새 성장 넣기</button></div><div class="ferr" id="pr-apply-err"></div><div id="pr-after"></div>`;
  const kindBox = () => {
    const k = $('#pr-kind').value; P.kind = k;
    const actor = P.actor;
    const acts = Object.entries(pk.actions || {}).filter(([, d]) => !actor || d.actor === actor);
    const tpls = Object.entries(pk.investments).filter(([, d]) => d.mod && d.mod.kind === 'variant' && (!actor || d.actor === actor));
    $('#pr-kind-box').innerHTML = k === 'stat' ? `<div class="row"><label class="f">능력치<select id="pr-stat">${Object.entries(pk.stats || {}).map(([c, d]) => `<option value="${esc(c)}">${esc(d.name || c)}</option>`).join('')}</select></label>
        <label class="f">계통<select id="pr-line"></select></label><label class="f">값<input id="pr-val" type="number" value="1"></label><div class="ferr" data-err="effects"></div></div>`
      : k === 'learn' ? `<label class="f">배울 기술<select id="pr-teach" multiple size="4">${acts.map(([a, d]) => `<option value="${esc(a)}">${esc(d.name || a)}</option>`).join('')}</select></label><div class="ferr" data-err="teaches"></div>`
        : k === 'variant' ? `<label class="f">본보기 변형(같은 묶음의 대안이 돼요)<select id="pr-tpl">${tpls.map(([i, d]) => `<option value="${esc(i)}">${esc(d.name || i)}</option>`).join('')}</select></label><div class="small muted">${tpls.length ? '' : '이 캐릭터에는 변형 기술이 없어요.'}</div><div class="ferr" data-err="template"></div>`
          : '<div class="small muted">재화만 쓰고 효과가 없는 성장이에요(경합·소비 확인용).</div>';
  };
  const lineOpts = () => { const st = $('#pr-stat'), ln = $('#pr-line'); if (!st || !ln) return;
    ln.innerHTML = Object.entries(((pk.stats || {})[st.value] || {}).lines || {}).map(([k, l]) => `<option value="${esc(k)}">${esc(l)}</option>`).join('') || '<option value="">(계통 없음)</option>'; };
  $('#pr-kind').onchange = () => { kindBox(); lineOpts(); if ($('#pr-stat')) $('#pr-stat').onchange = lineOpts; };
  kindBox(); lineOpts(); if ($('#pr-stat')) $('#pr-stat').onchange = lineOpts;
  $('#pr-apply').onclick = async () => {
    const pick = Number(($('input[name=pr-pick]:checked') || {}).value);
    if (!(pick >= 0)) { $('#pr-apply-err').textContent = '표에서 비용 후보를 고르세요'; return; }
    P.id = $('#pr-id').value.trim() || `new_${Date.now().toString(36)}`;
    P.priority = $('#pr-prio').value;
    const c = Object.fromEntries(Object.entries(rows[pick].cost).filter(([, n]) => n > 0));
    const g = { id: P.id, name: P.name, actor: P.actor || null, requires: P.requires, cycle: P.cycle ? Number(P.cycle) : null, cost: c, kind: P.kind, priority: P.priority };
    if (P.kind === 'stat') g.effects = [{ stat: $('#pr-stat').value, value: Number($('#pr-val').value), line: $('#pr-line').value || undefined }];
    if (P.kind === 'learn') g.teaches = $$('#pr-teach option:checked').map((o) => o.value);
    if (P.kind === 'variant') g.template = ($('#pr-tpl') || {}).value;
    try {
      const r = await api('POST', '/api/review/apply_growth', { study: RV.sid, run: RV.run, cand: RV.cand, growth: g });
      $('#pr-apply-err').textContent = '';
      const run = rvCurRun();
      const o = r.origin || {};
      $('#pr-after').innerHTML = `<div class="ok card small" id="pr-applied">변경안 「${esc(r.draft.name)}」에 <b>${esc(r.item.name)}</b>(${cost(r.item.cost)}, ${esc(RV_GKIND[r.kind] || r.kind)})를 넣었어요.
        <div>출처 후보: <b>${esc(o.label || '원본')}</b> — 그 후보가 원본에서 바꾼 ${r.kept_changes.length}개 항목을 그대로 유지했어요.</div>
        <details><summary>이번에 더한 변경(${r.changes.length}개)</summary><ul>${r.changes.map((x) => `<li>${esc(x.path)}</li>`).join('')}</ul></details>
        <details><summary>유지한 후보 변경(${r.kept_changes.length}개)</summary><ul>${r.kept_changes.map((x) => `<li>${esc(x.path)}: ${esc(JSON.stringify(x.before))} → ${esc(JSON.stringify(x.after))}</li>`).join('')}</ul></details>
        <div class="row"><button class="primary" id="pr-rerun">${esc(o.label || '원본')}와 비교해 실제 실행(같은 시드·표본)</button><a href="#/design/${esc(RV.sid)}/${esc(r.draft.id)}">게임 데이터 표에서 열기</a></div></div>`;
      $('#pr-rerun').onclick = async () => {
        const pr = rows[pick];
        // 원래 실행의 그 후보(패치·플레이 성향·설정)를 그대로 BASE로, 같은 설정 위에 새 성장을 넣은 변경안을 NEW로
        const src = { run: RV.run, cand: RV.cand || run.baseline };
        const ctx = { source_run: RV.run, source_cand: src.cand, source_comp: RV.comp || null, cohort: RV.cohort, character: RV.character, style: RV.style,
          T: Number(RV.T), clock: RV.clock, cycle: RV.clock === 'cycle_minutes' ? Number(RV.cycle) : null, criteria_id: RV.crit || null, target_event: P.event || null };
        const st = await api('POST', '/api/runs', { study: RV.sid, baseline: 'BASE', settings_from_run: RV.run,
          candidates: [{ key: 'BASE', label: `${o.label || '원본'}(새 성장 전)`.slice(0, 80), from_run: src }, { key: 'NEW', label: `${o.label || '원본'} + ${r.item.name}`.slice(0, 80), draft: r.draft.id, from_run: src }],
          cohorts: run.cohorts, modes: ['linked'], runs: run.runs, seeds: run.seeds, experiment_type: 'linked_unlock', records: true, title: `새 성장 ${r.item.name} 구매율 확인`,
          growth_check: { investment: r.investment, base: 'BASE', new: 'NEW', context: ctx, estimate: { T: ctx.T, clock: ctx.clock, cycle: ctx.cycle, rate: pr.rate, rate_all: pr.rate_all, unlocked: res.funnel.unlocked, affordable: pr.affordable, target: res.funnel.target } } });
        close(); RV.run = st.id; RV.cand = null; RV.comp = ''; rvSave(); toast('실행을 시작했어요. 끝나면 성장 기준표 위에 새 성장 보고서가 나와요(가격 탐색 때의 대상·시각 그대로).'); rvGoTargets();
      };
    } catch (e) { $('#pr-apply-err').textContent = ((e.data && e.data.errors) || []).map((x) => `${x.path}: ${x.message}`).join(' / ') || e.message; }
  };
}

// ------------------------------------------------------------ ③ 캐릭터 비교
// 기준 항목을 못 이룬 사람 중 첫 원인이 비용 부족인 인원을 공용 재화·지역 재료로 나눈다(분모 = 그 캐릭터 배정 인원)
function rvShort(a, names) {
  if (!a.criteria) return '-';
  const pk = rvPk(), out = { currency: {}, material: {} };
  a.criteria.metrics.forEach((m) => Object.entries(m.short_currencies || {}).forEach(([c, n]) => {
    const k = (pk.currencies[c] || {}).kind === 'material' ? 'material' : 'currency'; out[k][c] = Math.max(out[k][c] || 0, n); }));
  const f = (o) => Object.entries(o).map(([c, n]) => `${esc(rvName(names, 'currencies', c))} ${n}명(${pct(n / Math.max(1, a.assigned))})`).join(', ');
  return `재화: ${f(out.currency) || '없음'}<br>재료: ${f(out.material) || '없음'}`;
}
async function rvActors() {
  const body = $('#rv-body');
  const g0 = rvGen();
  const res = await api('POST', '/api/review/actions', rvBody());
  if (rvStale(g0)) return;
  const names = res.names;
  const FN = [['unlockable', '해금 가능'], ['cost_ready', '비용 확보'], ['learned', '습득'], ['equipped', '장착'], ['opportunity', '기회 발생'], ['attempted', '행동 시도'], ['succeeded', '행동 성공']];
  const metric = (row, key) => { if (row.criteria && row.criteria.overall === 'no_target' && !row.criteria.metrics.length) return rvBadge('no_target', '대상 없음');
    const m = row.criteria && row.criteria.metrics.find((x) => x.key === key); return m ? `${rvFmt(m, m.value)} ${rvBadge(m.verdict, m.verdict_label)}` : '-'; };
  const crit = (RV_DATA.crits || []).find((c) => c.id === RV.crit);
  const mkeys = crit ? crit.doc.metrics.map((m) => [m.key, m.label]) : [];
  if (!res.actors.length) { body.innerHTML = `<div class="card warn" id="rv-actor-none">고른 첫 캐릭터로 시작한 사람이 이 실행에 없어요 — 대상 없음.</div>`; return; }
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
        <h4>장착한 채 시작한 처음 세 활동 · 사람마다 멈춘 단계</h4>
        <div class="rv-tiles" data-states>${Object.entries(a.funnel.states || {}).filter(([, n]) => n).map(([k, n]) => `<div class="rv-tile" data-state="${esc(k)}"><span class="small">${esc(RV_FSTATE[k] || k)}</span><b>${n}명</b></div>`).join('')}</div>
        ${a.funnel.needs_rerun ? `<div class="warn small">${a.funnel.needs_rerun}명은 예전 기록이라 활동 시작 시 장착 상태를 복원할 수 없어요. 같은 조건으로 다시 실행하세요.</div>` : ''}
        ${a.criteria && a.criteria.reason ? `<div class="small muted">${esc(a.criteria.reason)}</div>` : ''}
        <div class="small muted">비용: ${a.mods.map((m) => `${esc(m.name)} ${Object.entries(m.cost).map(([c, q]) => `${esc(rvName(names, 'currencies', c))} ${q}`).join('+')}`).join(' · ')}${a.deadline != null ? ` · 기한 ${a.deadline}분` : ''}</div></div>`; }).join('')}</div>
    <div class="small muted">${esc(res.note)} 「미장착」(배웠지만 안 낌)·「미습득」(비용·선행 때문에 못 배움)·「기회 없음」(꼈지만 상황이 안 옴)을 나눠 셉니다. 활동이 끝난 뒤 장착했으면 그다음 활동부터 셉니다.</div>`;
}
