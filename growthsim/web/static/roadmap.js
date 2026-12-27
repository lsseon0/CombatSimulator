// 39·40차 엑셀 원본 · 성장 로드맵 화면(4탭: 파일 검증 → 성장 로드맵 → 성장 결과 → 지급·소비).
// 40차: 지급 행 정책 판정 · 목표 역산·배분 · 실제 성장 그래프(점 → 사건 → 장부 → 엑셀 칸) · 같은 필터·모드로 모든 상세 호출.
// 화면은 표시만 한다. 검증·실행·집계·비교·묶음은 서버 로드맵 API(wbrun.aggregate 하나).
// 엑셀을 고치는 기능은 없다. 원본은 엑셀에서 고치고 다시 올린다.
'use strict';

const RM = { src: null, preset: 'quick', tab: 'validate', filter: {}, sources: null, presets: [], val: null, res: null,
  job: null, poll: null, cmpB: null, cmp: null, check: null, detail: null, bundle: null,
  mode: 'prob', gx: 'stage', gmode: 'current', growth: null, gdrill: null, plan: null, pol: null, purpose: 'review', planForm: null };
// 서버 호출마다 같은 실행 범위·모드·필터를 붙인다(화면마다 모집단이 달라지지 않게)
const rmScope = () => ({ preset: RM.preset, mode: RM.mode, ...RM.filter });
const RM_TABS = [['validate', '파일 검증'], ['roadmap', '성장 로드맵'], ['result', '성장 결과'], ['flow', '지급·소비']];
const RM_COLORS = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17'];
const RM_AXIS = { equipment: '장비', action: '액션·연계', skill: '스킬', training: '훈련', camp: '야영지', ally: '동료', long: '장기 성장' };
const RM_CAUSE = { prereq_locked: '선행 미해금', material_only: '재료만 부족', wallet_only: '공용 재화만 부족', both_short: '재료·재화 부족',
  alt_short: '대체 선택 부족', bought_not_equipped: '구매 후 미장착', withheld: '투자 보류', target_unmet: '목표 조건 미충족',
  stat_short: '목표 수치 부족', material_short: '재료 부족', censored: '관측 중단', not_assigned: '대상 아님' };
const rmCause = (k) => RM_CAUSE[k] || k;
const RM_UNIT = { play_minutes: '누적 분', cycle_minutes: '회차 내 분', sessions: '세션' };
const rmQ = (o) => Object.entries(o).filter(([, v]) => v != null && v !== '').map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');
const rmCell = (c) => (c ? `<code class="cell" title="엑셀 원본에서 이 칸을 고치세요">${esc(c)}</code>` : '<span class="muted">-</span>');
const rmVerdict = (v) => `<span class="badge rm-v rm-v-${({ 충족: 'ok', 미달: 'bad', 미관측: 'none', '기준 미설정': 'none' })[v] || 'none'}" data-verdict="${esc(v)}">${esc(v)}</span>`;

async function viewRoadmap(a, b) {
  if (!RM.sources) {
    const d = await api('GET', '/api/roadmap/sources');
    RM.sources = d.sources; RM.presets = d.presets;
  }
  if (a === 'bundle' && b) {
    // 공유 묶음 다시 열기: 묶음이 고정한 원본·실행 범위로 열고, 서버가 같은 결과인지 다시 대조한다
    RM.bundle = await api('GET', `/api/roadmap/bundle/${encodeURIComponent(decodeURIComponent(b))}`);
    RM.src = RM.bundle.source.id; RM.preset = RM.bundle.preset; RM.tab = 'result';
    RM.mode = RM.bundle.mode || 'prob'; RM.filter = Object.fromEntries(Object.entries(RM.bundle.filter || {}).filter(([, v]) => v != null));
    history.replaceState(null, '', `#/roadmap/bundle/${encodeURIComponent(RM.bundle.id)}`);
    await rmLoadSource(); rmRender(); return;
  }
  if (a && RM_TABS.some(([k]) => k === a)) RM.tab = a;
  if (b) RM.src = decodeURIComponent(b);
  if (!RM.src || !RM.sources.some((s) => s.id === RM.src)) RM.src = (RM.sources[0] || {}).id;
  await rmLoadSource();
  rmRender();
}

async function rmLoadSource() {
  RM.val = await api('GET', `/api/roadmap/source?${rmQ({ id: RM.src })}`);
  RM.pol = RM.val.ok || (RM.val.policy || {}).available ? await api('GET', `/api/roadmap/policy?${rmQ({ source: RM.src })}`) : null;
  RM.plan = null; RM.planForm = null;
  await rmLoadResult();
}

async function rmLoadResult() {
  RM.res = null; RM.resWhy = null; RM.growth = null; RM.gdrill = null;
  if (!RM.val.ok) { RM.resWhy = '검증 오류'; return; }
  try {
    RM.res = await api('GET', `/api/roadmap/result?${rmQ({ source: RM.src, ...rmScope() })}`);
  } catch (e) {
    if (e.status !== 409) throw e;
    RM.resWhy = e.data || {};
    return;
  }
  await rmLoadGrowth();
}

async function rmLoadGrowth() {
  RM.growth = await api('GET', `/api/roadmap/growth?${rmQ({ source: RM.src, ...rmScope(), gmode: RM.gmode, x: RM.gx })}`);
  RM.gdrill = null;
}

function rmSummary() {
  const v = RM.val, s = v.source;
  const nerr = v.errors.length, nwarn = v.warnings.length;
  const req = v.goals.filter((g) => g.need === 'required');
  let growth = '<span class="muted">시뮬레이션 전</span>';
  let next = '';
  if (nerr) next = `<b>엑셀에서 오류 ${nerr}칸을 고친 뒤 다시 올리기</b> <span class="muted">(파일 검증 탭에 시트·칸 위치)</span>`;
  else if (!RM.res) {
    const w = RM.resWhy || {};
    next = `<b>「시뮬레이션 실행」</b>을 눌러 ${esc((RM.presets.find((p) => p.id === RM.preset) || {}).label || '')} 결과 만들기` +
      (w.done ? ` <span class="muted">(이미 계산된 표본 ${w.done}/${w.total}명 — 나머지만 계산)</span>` : '');
  } else {
    const gs = RM.res.result.goals.filter((g) => g.need === 'required' && g.verdict !== '기준 미설정');
    const ok = gs.filter((g) => g.verdict === '충족').length;
    growth = `필수 목표 <b data-k="req-ok">${ok}/${gs.length}</b> 충족 · 표본 ${RM.res.result.n.toLocaleString()}명`;
    const na = RM.res.next_actions[0];
    next = na ? esc(na.text) : '<b>미달 없음</b> — 검토 묶음으로 고정해 공유할 수 있어요';
  }
  return `<div class="rm-sum" id="rm-summary">
    <div><span class="muted small">원본 파일</span><br><b id="rm-src-name">${esc(s.label || s.name)}</b>
      <div class="small">${nerr ? `<span class="rm-err-n">오류 ${nerr}</span>` : '<span class="rm-ok-n">검증 통과</span>'}${nwarn ? ` · 경고 ${nwarn}` : ''} · ${esc((s.sha || '').slice(0, 10))}</div></div>
    <div><span class="muted small">목표 단계</span><br><b>로드맵 ${v.stages}단계 · 목표 ${v.goals.length}개</b><div class="small">필수 ${req.length} · 선택 ${v.goals.length - req.length}</div></div>
    <div><span class="muted small">실제 성장</span><br><span id="rm-growth">${growth}</span></div>
    <div class="rm-next"><span class="muted small">다음 행동</span><br><span id="rm-next">${next}</span></div>
  </div>`;
}

function rmToolbar() {
  const opts = RM.sources.map((s) => `<option value="${esc(s.id)}" ${s.id === RM.src ? 'selected' : ''}>${s.kind === 'upload' ? '올린 파일 · ' : '예시 · '}${esc(s.label || s.name)}</option>`).join('');
  const pre = RM.presets.map((p) => `<option value="${p.id}" ${p.id === RM.preset ? 'selected' : ''}>${esc(p.label)}</option>`).join('');
  const j = RM.job;
  const prog = j ? `<span id="rm-progress" data-state="${j.state}">${j.state === 'running' ? '계산 중' : j.state === 'done' ? '완료' : esc(j.state)} ${j.done}/${j.total}명${j.cached ? ` (저장된 표본 ${j.cached})` : ''}</span>` : '<span id="rm-progress"></span>';
  return `<div class="rm-bar">
    <label>원본 <select id="rm-src">${opts}</select></label>
    <label class="btn" for="rm-file">엑셀 올리기…</label><input type="file" id="rm-file" accept=".xlsx" hidden>
    <a class="btn" id="rm-dl" href="/api/roadmap/file/${encodeURIComponent(RM.src)}.xlsx">원본 내려받기</a>
    <label>실행 범위 <select id="rm-preset">${pre}</select></label>
    <button class="primary" id="rm-run" ${RM.val.ok ? '' : 'disabled title="검증 오류가 있으면 실행할 수 없어요"'}>시뮬레이션 실행</button>
    ${prog}
  </div>`;
}

function rmRender() {
  app().innerHTML = `<section class="rm">${rmToolbar()}${rmSummary()}
    ${tabsHtml('rm-tabs', RM_TABS, RM.tab)}<div id="rm-body"></div></section>`;
  bindTabs('rm-tabs', (t) => { RM.tab = t; history.replaceState(null, '', `#/roadmap/${t}/${encodeURIComponent(RM.src)}`); rmRender(); });
  $('#rm-src').onchange = async (e) => { RM.src = e.target.value; RM.filter = {}; RM.cmp = null; RM.check = null; RM.detail = null; RM.job = null;
    await rmLoadSource(); if (!RM.val.ok) RM.tab = 'validate';
    history.replaceState(null, '', `#/roadmap/${RM.tab}/${encodeURIComponent(RM.src)}`); rmRender(); };
  $('#rm-preset').onchange = async (e) => { RM.preset = e.target.value; RM.job = null; await rmLoadResult(); rmRender(); };
  $('#rm-file').onchange = (e) => rmUpload(e.target.files[0]);
  $('#rm-run').onclick = rmRun;
  const body = $('#rm-body');
  if (RM.tab === 'validate') body.innerHTML = rmValidate();
  else if (RM.tab === 'roadmap') body.innerHTML = rmRoadmap();
  else if (RM.tab === 'result') body.innerHTML = rmResult();
  else body.innerHTML = rmFlow();
  rmBind();
}

async function rmUpload(f) {
  if (!f) return;
  if (f.size > 2_500_000) { toast('파일이 너무 커요(최대 2.5MB)'); return; }
  const buf = new Uint8Array(await f.arrayBuffer());
  let bin = ''; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
  try {
    const d = await api('POST', '/api/roadmap/upload', { name: f.name, data: btoa(bin), parent: RM.src });
    RM.sources = null;
    const s = await api('GET', '/api/roadmap/sources'); RM.sources = s.sources;
    RM.src = d.source.id; RM.tab = 'validate'; RM.job = null; RM.cmp = null; RM.check = null; RM.detail = null;
    history.replaceState(null, '', `#/roadmap/validate/${encodeURIComponent(RM.src)}`);
    await rmLoadSource(); rmRender();
    toast(d.errors.length ? `올렸어요 · 오류 ${d.errors.length}칸` : '올렸어요 · 검증 통과');
  } catch (e) { toast(e.message); }
}

async function rmRun() {
  const btn = $('#rm-run'); btn.disabled = true;
  try {
    RM.job = await api('POST', '/api/roadmap/run', { source: RM.src, preset: RM.preset, mode: RM.mode, request_key: `rm-${RM.src}-${RM.preset}-${RM.mode}-${Date.now()}` });
    rmPoll();
  } catch (e) { toast(e.message); btn.disabled = false; }
}

function rmPoll() {
  clearTimeout(RM.poll);
  const tick = async () => {
    if (currentPage() !== 'roadmap' || !RM.job) return;
    try { RM.job = await api('GET', `/api/roadmap/job?${rmQ({ id: RM.job.id })}`); } catch (e) { toast(e.message); return; }
    const p = $('#rm-progress');
    if (p) { p.dataset.state = RM.job.state; p.textContent = `${RM.job.state === 'running' ? '계산 중' : RM.job.state === 'done' ? '완료' : RM.job.state} ${RM.job.done}/${RM.job.total}명${RM.job.cached ? ` (저장된 표본 ${RM.job.cached})` : ''}`; }
    if (RM.job.state === 'running') { RM.poll = setTimeout(tick, 700); return; }
    if (RM.job.state === 'failed') { toast(`실행 실패: ${RM.job.error}`); }
    await rmLoadResult(); if (RM.tab === 'validate') RM.tab = 'result'; rmRender();
  };
  RM.poll = setTimeout(tick, 300);
}

// ------------------------------------------------------------ 파일 검증
function rmValidate() {
  const v = RM.val, s = v.summary || {};
  const errs = v.errors.map((e, i) => `<tr data-err="${i}"><td>${esc(e.sheet || '-')}</td><td>${rmCell(e.cell)}</td><td>${esc(e.key || '')}</td><td>${esc(e.message)}</td><td class="small">${esc(e.fix || '')}</td><td class="small" data-goals="${esc((e.goals || []).join(','))}">${(e.goals || []).length ? esc(e.goals.slice(0, 6).join(', ')) + (e.goals.length > 6 ? ` 외 ${e.goals.length - 6}` : '') : '<span class="muted">없음</span>'}</td></tr>`).join('');
  const warns = v.warnings.map((e) => `<tr><td>${esc(e.sheet || '-')}</td><td>${rmCell(e.cell)}</td><td>${esc(e.message)}</td></tr>`).join('');
  const kinds = Object.entries(s.kinds || {}).map(([k, n]) => `${esc(v.kinds[k] || k)} ${n}`).join(' · ');
  const cls = Object.entries(v.classify || {}).map(([k, n]) => `${esc(k)} ${n}`).join(' · ');
  return `<div class="rm-grid2">
    <div><h3>검증 결과</h3>
      ${v.errors.length ? `<p class="errbox">오류 ${v.errors.length}칸 — 엑셀 원본에서 아래 시트·칸을 고친 뒤 다시 올리세요. 오류가 있으면 실행하지 않아요.</p>
      ${tw(`<table class="rm-t" id="rm-errors"><thead><tr><th>시트</th><th>칸</th><th>키</th><th>문제</th><th>고치는 법</th><th>영향 목표</th></tr></thead><tbody>${errs}</tbody></table>`)}`
    : '<p class="okbox" id="rm-valid-ok">오류 없음 — 이 원본으로 시뮬레이션할 수 있어요.</p>'}
      ${warns ? `<h4>경고 ${v.warnings.length}</h4>${tw(`<table class="rm-t" id="rm-warnings"><thead><tr><th>시트</th><th>칸</th><th>내용</th></tr></thead><tbody>${warns}</tbody></table>`)}` : ''}
      ${rmPolicyHtml()}${rmQualityHtml()}
    </div>
    <div><h3>원본 규모</h3>
      ${v.summary ? `<table class="rm-kv" id="rm-scale"><tbody>
        <tr><th>콘텐츠</th><td><b data-k="contents">${s.contents}</b>개 <span class="small muted">${kinds}</span></td></tr>
        <tr><th>품목</th><td><b data-k="items">${s.items}</b>종</td></tr>
        <tr><th>성장 요소</th><td><b data-k="growth">${s.growth}</b>개 · 비용 ${s.cost_rows}행</td></tr>
        <tr><th>지급</th><td>규칙 ${s.reward_rules} · 행 <b data-k="reward-rows">${s.reward_rows}</b></td></tr>
        <tr><th>로드맵·목표</th><td>${v.stages}단계 · 목표 ${s.goals}개</td></tr>
        <tr><th>캐릭터·빌드</th><td>${s.actors}명 · ${s.builds}개</td></tr>
        <tr><th>지급 분류</th><td class="small">${cls || '-'}</td></tr></tbody></table>` : '<p class="muted">오류 때문에 규모를 셀 수 없어요.</p>'}
      <h4>예시 엑셀</h4><ul class="small">${RM.sources.filter((x) => x.kind === 'example').map((x) => `<li><a href="/api/roadmap/file/${encodeURIComponent(x.id)}.xlsx">${esc(x.name)}</a> — ${esc(x.label)}</li>`).join('')}</ul>
      <p class="small muted">웹은 엑셀을 고치지 않아요. 엑셀에서 값·행을 고치고 「엑셀 올리기」로 다시 불러오면 같은 검증·실행을 다시 해요.</p>
    </div></div>`;
}

const RM_PCODE = { unknown_policy: '없는 정책', forbidden: '금지 지급', below: '권장 미만', above: '권장 초과', zero: '권장량 있는데 0',
  missing_required: '요구 품목 없음', when_mismatch: '지급 시점 다름', conflict: '정책 범위 충돌', unassigned: '정책 미지정',
  plan_missing: '연결 정책 없음', stage_conflict: '허용 단계 이전', exception_invalid: '예외 키 오류', exception_unapproved: '예외 미승인',
  exception_ok: '승인된 예외', intro_only: '소개 단계만 이름' };
function rmPolicyHtml() {
  const p = RM.pol;
  if (!p) return '';
  if (!p.available) return '<div class="rm-box" id="rm-policy" data-available="0"><h4>지급 정책 판정</h4><p class="small errbox">정책계획 표가 없어 지급 행을 판정할 수 없어요. 승인 묶음을 만들 수 없어요.</p></div>';
  const rows = p.findings.map((f) => `<tr data-pcode="${esc(f.code)}" data-plevel="${esc(f.level)}"><td>${esc(f.content_name || f.content || '')}</td><td>${esc(f.item_name || f.item || '')}</td>
    <td>${esc(RM_PCODE[f.code] || f.code)}</td><td>${f.level === 'run' ? '<b class="rm-err-n">실행 차단</b>' : f.level === 'confirm' ? '<b>확정 차단</b>' : '참고'}</td>
    <td class="small">${esc(f.message)}</td><td>${rmCell(f.cell)}${f.plan_cell ? ' ' + rmCell(f.plan_cell) : ''}</td></tr>`).join('');
  return `<div class="rm-box" id="rm-policy" data-available="1" data-run-block="${p.run_block}" data-confirm-block="${p.confirm_block}">
    <h4>지급 정책 판정 <span class="small muted">기준일 ${esc(p.today)}</span></h4>
    <p class="small">실행 ${p.run_allowed ? '가능' : '<b class="rm-err-n">차단</b>'} · 확정(승인) ${p.confirm_allowed ? '가능' : `<b>차단 ${p.confirm_block}건</b>`} · 실행 차단 ${p.run_block}건 · 승인된 예외 ${p.approved}건</p>
    ${rows ? tw(`<table class="rm-t" id="rm-policy-findings"><thead><tr><th>콘텐츠</th><th>품목</th><th>판정</th><th>차단</th><th>내용</th><th>원본 칸</th></tr></thead><tbody>${rows}</tbody></table>`) : '<p class="okbox small">정책 위반·미승인 예외 없음</p>'}
    <p class="small muted">정책 범위·예외는 엑셀 「정책계획」「예외변경」 표에서 고쳐요. 위반이 남아 있어도 실험 실행은 되지만 승인 묶음은 만들 수 없어요.</p></div>`;
}
function rmQualityHtml() {
  const q = RM.val.roadmap_quality;
  if (!q) return '';
  const bad = q.stages.filter((r) => r.issues.length);
  return `<details class="rm-box" id="rm-quality" data-total="${q.total}" data-linked="${q.linked}" data-empty="${q.empty}" data-regress="${q.regress}" data-name-conflict="${q.name_conflict}">
    <summary><b>로드맵 품질</b> — ${q.total}단계 · 목표 연결 ${q.linked} · 빈 단계 ${q.empty} · 시간 역행 ${q.regress} · 이름·시간 불일치 ${q.name_conflict}</summary>
    ${tw(`<table class="rm-t small"><thead><tr><th>단계</th><th>역할</th><th>계획 분</th><th>문제</th><th>칸</th></tr></thead><tbody>${bad.slice(0, 40).map((r) => `<tr><td>${esc(r.key)}</td><td>${esc(r.role)}</td><td>${r.planned_minutes ?? '-'}</td><td>${r.issues.map((i) => esc(i.text)).join('<br>')}</td><td>${rmCell(r.cell)}</td></tr>`).join('')}</tbody></table>`)}
    <p class="small muted">${esc(q.note)}</p></details>`;
}

// ------------------------------------------------------------ 성장 로드맵
function rmGoalRes(id) { return RM.res ? RM.res.result.goals.find((g) => g.id === id) : null; }
// 가장 이른 필수 미달: 로드맵 단계 순서(회차 → 단계 순서)로 처음 나오는 필수 목표 미달
function rmEarliestMiss() {
  if (!RM.res) return null;
  const order = (RM.res.result.stages || []).map((s) => s.key);
  const miss = RM.res.result.goals.filter((g) => g.need === 'required' && g.verdict === '미달');
  miss.sort((a, b) => (order.indexOf(a.stage) < 0 ? 1e9 : order.indexOf(a.stage)) - (order.indexOf(b.stage) < 0 ? 1e9 : order.indexOf(b.stage)));
  return miss[0] || null;
}
function rmRoadmap() {
  const v = RM.val;
  const stages = RM.res ? RM.res.result.stages : null;
  const goalsBy = {};
  v.goals.forEach((g) => { (goalsBy[g.stage] = goalsBy[g.stage] || []).push(g); });
  const gcell = (g) => {
    const r = rmGoalRes(g.id);
    const d = r && r.rate != null && g.target_rate != null ? (r.rate - g.target_rate) * 100 : null;
    return `<div class="rm-goal" data-goal="${esc(g.id)}" data-need="${esc(g.need)}"><b>${esc(g.id)}</b> ${esc(g.name)} <span class="small muted">${g.deadline ?? '-'}${esc(RM_UNIT[g.deadline_unit] || '')}${g.target_rate != null ? ` · 목표 ${pct(g.target_rate, 0)}` : ''}</span>
      ${r ? ` → 실제 <b data-rate="${r.rate}">${pct(r.rate, 1)}</b>${d != null ? ` <span class="small ${d < 0 ? 'rm-err-n' : ''}" data-diff="${d.toFixed(1)}">(${d >= 0 ? '+' : ''}${d.toFixed(1)}%p)</span>` : ''} ${rmVerdict(r.verdict)}` : ''}</div>`;
  };
  const byStage = {};
  (RM.res ? RM.res.result.contents : []).forEach((c) => { if (c.stage) (byStage[c.stage] = byStage[c.stage] || []).push(c); });
  const kindsCell = (s) => {
    const head = Object.entries(s.new_contents || {}).map(([k, n]) => `<span class="rm-kind" data-kind="${esc(k)}">${esc(v.kinds[k] || k)} <b>${n}</b></span>`).join(' ');
    const cs = byStage[s.key] || [];
    return cs.length ? `<details class="rm-stage-c"><summary>${head || '콘텐츠'}</summary><ul>${cs.map((c) => `<li data-content="${esc(c.id)}">${esc(c.name)} <span class="muted">해금 ${c.unlocked} · 플레이 ${c.tried} · 성공 ${c.succeeded}</span></li>`).join('')}</ul></details>` : head;
  };
  let rows = '';
  if (stages && stages.length) {
    rows = stages.map((s) => {
      const gs = goalsBy[s.key] || [];
      return `<tr data-stage="${esc(s.key)}"><td class="rm-sticky"><b>${esc(s.key)}</b><div class="small muted">${s.cycle ?? ''}회차 · ${s.minutes ?? '미관측'}${s.minutes != null ? '분' : ''}</div></td>
      <td>${esc(s.name || '')}<div class="small muted">${esc(s.region || '')}${s.intent ? ' · ' + esc(s.intent) : ''}</div></td>
      <td>${gs.filter((g) => g.need === 'required').map(gcell).join('')}</td><td>${gs.filter((g) => g.need !== 'required').map(gcell).join('')}</td>
      <td class="small">${kindsCell(s)}</td></tr>`;
    }).join('');
  } else {
    rows = Object.entries(goalsBy).map(([st, gs]) => `<tr data-stage="${esc(st)}"><td class="rm-sticky"><b>${esc(st)}</b></td><td class="muted small">단계 정보는 시뮬레이션 뒤에 함께 보여요</td>
      <td>${gs.filter((g) => g.need === 'required').map(gcell).join('')}</td><td>${gs.filter((g) => g.need !== 'required').map(gcell).join('')}</td><td></td></tr>`).join('');
  }
  const em = rmEarliestMiss();
  const emHtml = em ? `<div class="rm-box rm-warnbox" id="rm-earliest" data-goal="${esc(em.id)}" data-stage="${esc(em.stage || '')}">
      <b>가장 이른 필수 미달: ${esc(em.id)} ${esc(em.name)}</b> (${esc(em.stage || '-')}) — 실제 <b>${pct(em.rate, 1)}</b> / 목표 ${pct(em.target_rate, 0)}
      · 원인 ${Object.entries(em.causes).map(([k, n]) => `${esc(rmCause(k))} ${n}`).join(', ') || '-'}
      ${Object.keys(em.short_items).length ? ` · 부족 품목 ${Object.entries(em.short_items).map(([k, n]) => `${esc(k)} ${n}`).join(', ')}` : ''}
      <button id="rm-earliest-plan" class="small">이 목표 역산·배분</button></div>`
    : (RM.res ? '<p class="okbox small" id="rm-earliest" data-goal="">필수 목표 미달 없음</p>' : '');
  const ck = RM.check;
  return `<div class="rm-row"><h3>성장 로드맵 — 단계별 목표와 실제</h3>
    <button id="rm-check-btn">1회차 고정 경로 검산(73분)</button> <button id="rm-search-btn" class="small">+ 두 행동 탐색</button></div>
    ${emHtml}
    ${ck ? rmCheckHtml(ck) : ''}
    ${rmPlanForm()}
    ${tw(`<table class="rm-t rm-road" id="rm-stages"><thead><tr><th class="rm-sticky">단계 · 회차 · 기준 분</th><th>단계 이름·의도</th><th>필수 목표(기획 → 실제 · 차이)</th><th>선택 목표</th><th>새 콘텐츠(유형별)</th></tr></thead><tbody>${rows}</tbody></table>`)}`;
}

// 목표 묶음 → 재화별 부족 역산 → 배분(/api/roadmap/plan)
function rmPlanForm() {
  const f = RM.planForm || (() => { const em = rmEarliestMiss(); return { bundle: em ? em.id : 'G80+G80X', segment: em && em.stage ? em.stage : 'L23', basis: RM.res ? 'samples' : 'path' }; })();
  RM.planForm = f;
  const stages = (RM.res ? RM.res.result.stages.map((s) => s.key) : [...new Set(RM.val.goals.map((g) => g.stage).filter(Boolean))]);
  return `<div class="rm-box" id="rm-plan-box"><h4>목표 역산 · 배분 <span class="small muted">목표 묶음의 남은 투자 비용 − 그 단계 시작 재고 = 부족량 → 엑셀 「배분계획」대로 공급처에 나눔</span></h4>
    <div class="rm-bar small"><label>목표 묶음 <input id="rm-plan-bundle" value="${esc(f.bundle)}" size="12" title="목표 ID를 +로 묶어요. 예: G80+G80X"></label>
    <label>시작 단계 <select id="rm-plan-seg">${stages.map((k) => `<option ${k === f.segment ? 'selected' : ''}>${esc(k)}</option>`).join('')}</select></label>
    <label>재고 기준 <select id="rm-plan-basis"><option value="samples" ${f.basis === 'samples' ? 'selected' : ''}>실제 표본 재고</option><option value="path" ${f.basis === 'path' ? 'selected' : ''}>검산 고정 경로</option></select></label>
    <button id="rm-plan-btn">역산</button></div>
    <div id="rm-plan">${RM.plan ? rmPlanHtml(RM.plan) : ''}</div></div>`;
}

function rmPlanHtml(p) {
  if (p.error) return `<p class="errbox small" id="rm-plan-err">${esc(p.error)}</p>`;
  const errs = (p.errors || []).map((e) => `<li>${esc(e.message)} ${rmCell(e.cell)}</li>`).join('');
  if (!p.paths || !p.paths.length) return `<div id="rm-plan-res" data-paths="0"><p class="small errbox">경로를 만들 수 없어요.</p><ul class="small">${errs}</ul></div>`;
  const best = p.paths.slice().sort((a, b) => Object.values(a.shortage).reduce((x, y) => x + y, 0) - Object.values(b.shortage).reduce((x, y) => x + y, 0))[0];
  const items = Object.keys(best.need).map((it) => {
    const d = (p.distribution || {})[it];
    return `<tr data-plan-item="${esc(it)}" data-short="${best.shortage[it] ?? 0}"><td>${esc(it)}</td><td>${best.need[it]}</td><td>${best.have[it] ?? 0}</td><td>${(best.reserve || {})[it] ?? 0}</td>
      <td><b>${best.shortage[it] ?? 0}</b></td><td class="small">${d ? `부족 표본 ${d.short_n}/${d.n} · P50 ${d.p50 ?? '-'} · P90 ${d.p90 ?? '-'}` : '-'}</td></tr>`;
  }).join('');
  const al = best.alloc.map((a) => (a.suppliers || []).map((s) => `<tr data-alloc="${esc(a.item)}|${esc(s.supplier)}" data-assigned="${s.assigned}"><td>${esc(a.item)}</td><td>${esc(s.name || s.supplier)}</td><td>${esc(a.mode || '')}</td>
      <td><b>${s.assigned}</b></td><td>${s.successes ?? '불가'}</td><td>${s.min_minutes ?? '-'}</td><td class="small">${s.out_of_policy ? `<b class="rm-err-n">${esc(s.out_of_policy)}</b> ` : ''}${s.warnings.map(esc).join(' · ')}</td></tr>`).join('')
    + (a.unassigned ? `<tr><td>${esc(a.item)}</td><td colspan="2" class="rm-err-n">배정 못 함</td><td><b>${a.unassigned}</b></td><td colspan="3" class="small">${esc(a.note || '')}</td></tr>` : '')).join('');
  return `<div id="rm-plan-res" data-paths="${p.paths.length}" data-basis="${esc(p.basis)}">
    <p class="small">${esc(p.basis_label || '')}${p.at_minutes != null ? ` · ${num(p.at_minutes, 0)}분 시점` : ''}${p.samples != null ? ` · 표본 ${p.samples}명(단계 미진입 ${p.not_entered})` : ''}
      · 경로 ${best.path.map(esc).join(' → ')} · 최소 플레이 ${num(best.min_minutes, 0)}분${p.remaining_minutes != null ? ` / 남은 ${num(p.remaining_minutes, 0)}분` : ''}
      ${Object.keys(best.blocker_kinds || {}).length ? ` · 막힘 ${Object.entries(best.blocker_kinds).map(([k, n]) => `${esc(k)} ${n}`).join(', ')}` : ''}</p>
    ${tw(`<table class="rm-t small" id="rm-plan-items"><thead><tr><th>품목</th><th>필요</th><th>보유</th><th>예비</th><th>부족</th><th>표본 분포</th></tr></thead><tbody>${items}</tbody></table>`)}
    ${al ? tw(`<table class="rm-t small" id="rm-plan-alloc"><thead><tr><th>품목</th><th>공급처</th><th>방식</th><th>배정</th><th>필요 성공</th><th>최소 분</th><th>정책·경고</th></tr></thead><tbody>${al}</tbody></table>`) : '<p class="okbox small">부족 없음 — 배분할 것이 없어요</p>'}
    ${errs ? `<ul class="small errbox">${errs}</ul>` : ''}<p class="small muted">${esc(p.formula || '')}</p></div>`;
}

function rmCheckHtml(ck) {
  if (!ck.applicable) return `<p class="muted" id="rm-check">${esc(ck.reason)}</p>`;
  const d = ck.deficit.map((g) => g.paths.map((p) => `<li data-deficit="${esc(g.label)}"><b>${esc(g.label)}</b> — 남은 경로 ${p.path.map(esc).join(' → ')}: ${Object.keys(p.need).map((c) => `${esc(c)} 부족 <b>${p.shortage[c]}</b>(필요 ${p.need[c]} · 보유 ${p.have[c]})`).join(' · ')}${p.blockers.length ? ` · 막힘 ${p.blockers.length}` : ''}</li>`).join('')).join('');
  const sr = ck.searches.map((s) => `<li>${esc(s.order.join(' → '))}: 숙련 <b>${num(s.best.mastery, 0)}</b>분${s.best.counter ? ` · 반격 장착 ${num(s.best.counter, 0)}분` : ''} · 경로 ${esc(s.best.seq.join(', '))} · 동률 ${s.ties} / 후보 ${s.candidates}</li>`).join('');
  return `<div class="rm-box" id="rm-check"><b>고정 경로 ${num(ck.minutes, 0)}분 시점</b> 보유 ${Object.entries(ck.balance).map(([k, n]) => `${esc(k)} ${n}`).join(', ')} · 보유품 ${ck.items.map(esc).join(', ') || '없음'}
    <ul class="small">${d}</ul>${sr ? `<ul class="small" id="rm-search">${sr}</ul>` : ''}</div>`;
}

// ------------------------------------------------------------ 성장 결과
function rmFilters() {
  const r = RM.res;
  const sel = (id, list, cur, all) => `<select id="${id}"><option value="">${all}</option>${list.map((x) => `<option value="${esc(x.id)}" ${x.id === cur ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select>`;
  return `<div class="rm-bar small">실행 모드 <select id="rm-f-mode"><option value="prob" ${RM.mode === 'prob' ? 'selected' : ''}>확률(실제 성공률)</option><option value="fixed" ${RM.mode === 'fixed' ? 'selected' : ''}>성공 고정(검산용)</option></select>
    플레이 조건 ${sel('rm-f-cohort', r.cohorts, RM.filter.cohort, '전체')} 투자 순서 ${sel('rm-f-order', r.orders, RM.filter.order, '전체')} 빌드 그룹 ${sel('rm-f-group', r.groups, RM.filter.group, '전체')}</div>`;
}

// 실제 성장 그래프: 표본마다 소유자×투자 사건(투자·장착·해제)을 센 뒤 평균. 축 = 장비·액션·스킬 …
function rmChart(g) {
  if (!g || !g.series || !g.series.points.length) return '<p class="muted small">성장 기록이 없어요.</p>';
  const sr = g.series, P = sr.points.filter((p) => sr.axes.some((a) => p[a] != null));
  const W = 560, H = 210, L = 36, B = 26, T = 8, R = 96;
  const ymax = Math.max(1, ...P.flatMap((p) => sr.axes.map((a) => p[a] || 0)));
  const isT = sr.x === 'time';
  const xmax = isT ? Math.max(1, P[P.length - 1].x) : Math.max(1, P.length - 1);
  const xv = (p, k) => (isT ? p.x : k);
  const x = (v) => L + (v / xmax) * (W - L - R), y = (v) => T + (1 - v / ymax) * (H - T - B);
  const grid = [0, 0.5, 1].map((f) => `<line x1="${L}" x2="${W - R}" y1="${y(f * ymax)}" y2="${y(f * ymax)}" class="rm-grid"/><text x="${L - 4}" y="${y(f * ymax) + 4}" text-anchor="end" class="rm-axt">${num(f * ymax, 1)}</text>`).join('');
  const xt = isT ? [0, 0.25, 0.5, 0.75, 1].map((f) => `<text x="${x(f * xmax)}" y="${H - 8}" text-anchor="middle" class="rm-axt">${Math.round(f * xmax)}분</text>`).join('')
    : P.filter((_, k) => k % Math.max(1, Math.ceil(P.length / 6)) === 0).map((p) => `<text x="${x(P.indexOf(p))}" y="${H - 8}" text-anchor="middle" class="rm-axt">${esc(p.x)}</text>`).join('');
  const lines = sr.axes.map((a, i) => {
    const pts = P.map((p, k) => (p[a] == null ? null : `${x(xv(p, k)).toFixed(1)},${y(p[a]).toFixed(1)}`)).filter(Boolean).join(' ');
    const last = P[P.length - 1];
    return `<polyline points="${pts}" fill="none" stroke="${RM_COLORS[i % RM_COLORS.length]}" stroke-width="2"/><text x="${x(xv(last, P.length - 1)) + 6}" y="${y(last[a] || 0) + 4 + i * 2}" class="rm-axt">${esc(RM_AXIS[a] || a)}</text>`;
  }).join('');
  // 구간마다 투명한 넓은 칸(마우스 올림 = 값, 누름 = 그 구간 사건·장부·엑셀 칸)
  const hits = P.map((p, k) => {
    const x0 = k ? x(xv(P[k - 1], k - 1)) : x(0) - 4, x1 = x(xv(p, k));
    const tip = `${isT ? `${p.x}분` : `${p.x} ${p.label || ''}`} · 관측 ${p.n}명\n` + sr.axes.map((a) => `${RM_AXIS[a] || a} ${p[a] == null ? '-' : num(p[a], 2)}`).join(' · ');
    const t0 = isT ? (k ? P[k - 1].x : 0) : '', t1 = isT ? p.x : '';
    return `<rect x="${Math.min(x0, x1)}" y="${T}" width="${Math.max(6, Math.abs(x1 - x0))}" height="${H - T - B}" class="rm-hitcol" data-t0="${t0}" data-t1="${t1}" data-k="${k}"><title>${esc(tip)}</title></rect>`;
  }).join('');
  const legend = sr.axes.map((a, i) => `<span class="rm-lg"><i style="background:${RM_COLORS[i % RM_COLORS.length]}"></i>${esc(RM_AXIS[a] || a)}</span>`).join('');
  return `<figure class="rm-fig"><figcaption class="small">실제 성장(소유자×투자 · 표본 ${g.n}명 평균) — ${sr.mode === 'current' ? '현재 효과(해제 반영)' : '최초 획득'} · 가로 ${isT ? '누적 분' : '로드맵 단계'}
    <span class="rm-bar small"><select id="rm-gx"><option value="time" ${isT ? 'selected' : ''}>분</option><option value="stage" ${!isT ? 'selected' : ''}>단계</option></select>
    <select id="rm-gmode"><option value="current" ${sr.mode === 'current' ? 'selected' : ''}>현재 효과</option><option value="first" ${sr.mode === 'first' ? 'selected' : ''}>최초 획득</option></select></span></figcaption>
    <svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="실제 성장 축별 추이" id="rm-axis-chart" data-x="${esc(sr.x)}" data-mode="${esc(sr.mode)}" data-points="${P.length}">${grid}${xt}${lines}${hits}</svg>
    <div class="small">${legend} <span class="muted">${isT ? '구간을 누르면 그 사이 성장 사건 → 재화 장부 → 엑셀 칸' : '단계 축은 표본마다 회차 시작 + 단계 기준 분의 상태(누르기는 분 축에서)'}</span></div></figure>
    <div id="rm-gdrill">${RM.gdrill ? rmDrillHtml(RM.gdrill) : ''}</div>`;
}

function rmDrillHtml(d) {
  const ev = d.events.slice(0, 30).map((e) => `<tr data-ev="${esc(e.investment)}|${esc(e.owner)}" data-samples="${e.samples}"><td>${esc(e.name)}<div class="small muted">${esc(e.investment)}</div></td><td>${esc(e.owner_name)}</td>
    <td>${esc(RM_AXIS[e.axis] || e.axis)}</td><td>${e.delta > 0 ? '+1' : '−1'} ${esc({ invest: '투자', equip: '장착', unequip: '해제' }[e.kind] || e.kind)}</td><td><b>${e.samples}</b>명</td>
    <td>${rmCell(e.cell)}</td><td class="small">${e.cost.map((c) => `${esc(c.item_name)} ${c.qty} ${rmCell(c.cell)}`).join(' ')}</td></tr>`).join('');
  const led = d.ledger.map((l) => `<tr data-led="${esc(l.item)}" data-earned="${l.earned}" data-spent="${l.spent}"><td>${esc(l.item_name)}</td><td>${num(l.earned, 2)}</td><td>${num(l.spent, 2)}</td><td>${num(l.net, 2)}</td>
    <td class="small">${l.sources.map((x) => `${esc(x.name)} ${pct(x.share, 0)} ${rmCell(x.cell)}`).join('<br>')}</td></tr>`).join('');
  return `<div class="rm-box" id="rm-gdrill-box" data-t0="${d.t0}" data-t1="${d.t1}"><h4>${num(d.t0, 0)}~${num(d.t1, 0)}분 · 관측 ${d.samples}명</h4>
    <h5>성장 사건 ${d.events.length}</h5>${tw(`<table class="rm-t small" id="rm-gdrill-ev"><thead><tr><th>성장</th><th>소유자</th><th>축</th><th>변화</th><th>표본</th><th>성장 칸</th><th>비용 칸</th></tr></thead><tbody>${ev || '<tr><td colspan="7" class="muted">이 구간에 성장 변화 없음</td></tr>'}</tbody></table>`)}
    <h5>같은 구간 재화 장부(1인 평균)</h5>${tw(`<table class="rm-t small" id="rm-gdrill-led"><thead><tr><th>품목</th><th>획득</th><th>소비</th><th>순변화</th><th>주 지급처(지급 칸)</th></tr></thead><tbody>${led || '<tr><td colspan="5" class="muted">거래 없음</td></tr>'}</tbody></table>`)}
    <p class="small muted">${esc(d.basis)}</p></div>`;
}

function rmResult() {
  if (!RM.res) return rmNoResult();
  const r = RM.res, g = r.result.goals;
  const lines = r.review_lines.map((l) => `<tr data-line="${esc(l.key)}"><td>${esc(l.label)}</td><td><b>${l.value == null ? '-' : (l.key === 'required_rate' ? pct(l.value, 1) : num(l.value, 1))}</b></td><td>${esc(l.op)} ${l.key === 'required_rate' ? pct(l.limit, 0) : esc(l.limit)}</td><td>${l.n}</td><td>${rmVerdict(l.verdict)}</td></tr>`).join('');
  const rows = g.map((x) => `<tr data-goal="${esc(x.id)}"><td>${esc(x.id)}</td><td>${esc(x.name)}<div class="small muted">${esc(RM_AXIS[x.axis] || x.axis || '')} · ${x.stage ? esc(x.stage) : ''}</div></td><td>${x.need === 'required' ? '필수' : '선택'}</td>
    <td>${x.deadline ?? '-'}${esc(RM_UNIT[x.deadline_unit] || '')}</td><td>${x.targets}/${x.entered}/${x.observed}</td><td>${x.target_rate != null ? pct(x.target_rate, 0) : '-'}</td>
    <td><b>${pct(x.rate, 1)}</b></td><td>${num(x.time.p50, 0)} / ${num(x.time.p90, 0)}</td><td>${rmVerdict(x.verdict)}</td>
    <td class="small">${Object.entries(x.causes).map(([k, n]) => `${esc(rmCause(k))} ${n}`).join(', ')}${Object.keys(x.short_items).length ? `<br>부족: ${Object.entries(x.short_items).map(([k, n]) => `${esc(k)} ${n}`).join(', ')}` : ''}</td></tr>`).join('');
  const others = RM.sources.filter((s) => s.id !== RM.src);
  return `${rmFilters()}
    <div class="rm-grid2"><div><h3>검토선</h3>${tw(`<table class="rm-t" id="rm-lines"><thead><tr><th>검토선</th><th>값</th><th>기준</th><th>표본</th><th>판정</th></tr></thead><tbody>${lines}</tbody></table>`)}
      <ul class="small" id="rm-next-list">${r.next_actions.map((a) => `<li>${esc(a.text)}</li>`).join('')}</ul></div>
    <div>${rmChart(RM.growth)}</div></div>
    <h3>성장 목표 대비 결과 <span class="small muted">${esc(r.preset_label)} · 표본 ${r.result.n.toLocaleString()}명 · 대상/진입/관측</span></h3>
    ${tw(`<table class="rm-t" id="rm-goals"><thead><tr><th>목표</th><th>이름</th><th>구분</th><th>기한</th><th>대상/진입/관측</th><th>목표율</th><th>달성률</th><th>P50/P90 분</th><th>판정</th><th>미달 원인</th></tr></thead><tbody>${rows}</tbody></table>`)}
    <div class="rm-grid2"><div class="rm-box"><h4>다른 원본과 비교</h4>
      <select id="rm-cmp-b">${others.map((s) => `<option value="${esc(s.id)}" ${s.id === RM.cmpB ? 'selected' : ''}>${esc(s.label || s.name)}</option>`).join('')}</select>
      <button id="rm-cmp-btn">비교(같은 실행 범위)</button><div id="rm-cmp">${RM.cmp ? rmCmpHtml(RM.cmp) : ''}</div></div>
    <div class="rm-box"><h4>검토 묶음(공유)</h4><p class="small muted">지금 원본 파일·실행 범위·결과 해시를 고정해요. 다시 열면 같은 결과가 나오는지 확인해요.</p>
      <select id="rm-purpose"><option value="review" ${RM.purpose === 'review' ? 'selected' : ''}>검토 공유</option><option value="approve" ${RM.purpose === 'approve' ? 'selected' : ''}>승인(정책 위반 0건일 때만)</option></select>
      <input id="rm-note" placeholder="검토 메모" maxlength="200"> <button id="rm-bundle-btn">묶음 만들기</button>
      <div class="small" id="rm-bundle-pol">${RM.pol && RM.pol.available ? `미해결 정책 ${RM.pol.findings.filter((f) => f.level !== 'info').length}건 — ${RM.pol.confirm_allowed ? '승인 가능' : '승인 불가(검토 공유만)'}` : '정책 표 없음 — 승인 불가'}</div>
      <div id="rm-bundle">${RM.bundle ? rmBundleHtml(RM.bundle) : ''}</div></div></div>`;
}

function rmNoResult() {
  const w = RM.resWhy || {};
  if (w === '검증 오류' || !RM.val.ok) return '<p class="errbox">검증 오류가 있어 실행할 수 없어요. 「파일 검증」 탭에서 오류 칸을 확인하세요.</p>';
  return `<p class="muted" id="rm-noresult">이 원본·실행 범위(${RM.mode === 'fixed' ? '성공 고정' : '확률'})의 결과가 아직 없어요. 위의 「시뮬레이션 실행」을 누르세요.${w.done ? ` 이미 계산된 표본 ${w.done}/${w.total}명은 다시 계산하지 않아요.` : ''}
    ${RM.mode !== 'prob' ? '<button id="rm-mode-prob" class="small">확률 모드로 돌아가기</button>' : ''}</p>`;
}

function rmCmpHtml(c) {
  const lines = c.lines.map((l) => `<tr><td>${esc(l.label)}</td><td>${num(l.a, 3)} ${rmVerdict(l.verdict_a || '-')}</td><td>${num(l.b, 3)} ${rmVerdict(l.verdict_b)}</td></tr>`).join('');
  const goals = c.goals.filter((g) => g.d_rate || g.d_p50).map((g) => `<tr><td>${esc(g.id)}</td><td>${pct(g.rate_a, 1)} → <b>${pct(g.rate_b, 1)}</b></td><td>${num(g.p50_a, 0)} → <b>${num(g.p50_b, 0)}</b></td></tr>`).join('');
  const diff = c.diff.map((d) => `<tr><td>${esc(d.what)}</td><td>${esc(d.key)}</td><td>${d.a ?? ''} → ${d.b ?? ''}</td><td>${rmCell(d.cell)}</td></tr>`).join('');
  return `<p class="small">A ${esc(c.a.label || c.a.name)} → B ${esc(c.b.label || c.b.name)}</p>
    ${tw(`<table class="rm-t" id="rm-cmp-lines"><thead><tr><th>검토선</th><th>A</th><th>B</th></tr></thead><tbody>${lines}</tbody></table>`)}
    ${tw(`<table class="rm-t" id="rm-cmp-goals"><thead><tr><th>목표</th><th>달성률</th><th>P50</th></tr></thead><tbody>${goals || '<tr><td colspan="3" class="muted">달라진 목표 없음</td></tr>'}</tbody></table>`)}
    <h5>입력 차이(엑셀 칸) <span class="small muted" id="rm-cmp-diff-total" data-total="${c.diff_total ?? c.diff.length}">${c.diff_total ?? c.diff.length}건${c.diff_truncated ? ' · 앞부분만 표시' : ''}</span></h5>${tw(`<table class="rm-t" id="rm-cmp-diff"><thead><tr><th>종류</th><th>키</th><th>값</th><th>칸</th></tr></thead><tbody>${diff || '<tr><td colspan="4" class="muted">입력 차이 없음</td></tr>'}</tbody></table>`)}
    <p class="small muted">콘텐츠 시도 수가 달라진 곳 ${c.contents.length}개</p>`;
}

function rmBundleHtml(b) {
  if (b.error) return `<div class="small errbox" id="rm-bundle-err" data-unresolved="${(b.unresolved || []).length}">${esc(b.error)}
    ${(b.unresolved || []).length ? `<ul>${b.unresolved.slice(0, 8).map((f) => `<li>${esc(RM_PCODE[f.code] || f.code)} · ${esc(f.message)} ${rmCell(f.cell)}</li>`).join('')}</ul>` : ''}</div>`;
  const un = ((b.policy || {}).unresolved || []).length;
  const ec = b.engine_check || {};
  return `<div class="small" id="rm-bundle-info" data-reopen="${esc(b.reopen.result)}" data-purpose="${esc(b.purpose || 'review')}" data-unresolved="${un}" data-engine-same="${ec.same ? 1 : 0}">묶음 <a id="rm-bundle-link" href="#/roadmap/bundle/${esc(b.id)}"><code>${esc(b.id)}</code></a> · ${esc(b.source.name)} · ${esc(b.preset)} · ${b.mode === 'fixed' ? '성공 고정' : '확률'}
    · <b>${b.purpose === 'approve' ? '승인' : '검토 공유'}</b>${un ? ` · <span class="rm-err-n">미해결 정책 ${un}건</span>` : ''}
    ${b.flags.length ? b.flags.map((f) => `<span class="badge">${esc(f)}</span>`).join(' ') : ''}<br>다시 열기 확인: 원본 <b>${esc(b.reopen.source)}</b> · 결과 <b>${esc(b.reopen.result)}</b>
    ${ec.same === false ? `<br><b class="rm-err-n">이전 계산 판(${esc(ec.saved)}) 묶음 — 현재 ${esc(ec.now)}로 다시 실행해 새 묶음을 만드세요</b>` : ''}</div>`;
}

// ------------------------------------------------------------ 지급·소비
function rmFlow() {
  if (!RM.res) return rmNoResult();
  const r = RM.res.result;
  const items = r.items.map((i) => `<tr data-item="${esc(i.id)}" class="rm-click"><td>${esc(i.name)}<div class="small muted">${esc(i.id)}</div></td>
    <td>${i.holding ? `보유 표본 ${pct(i.end, 0)}` : num(i.earned, 1)}</td><td>${i.holding ? '<span class="muted">소비 안 함</span>' : num(i.spent, 1)}</td><td>${i.holding ? '' : num(i.end, 1)}</td>
    <td>${i.ledger_ok == null ? '' : i.ledger_ok ? '맞음' : '<b class="rm-err-n">불일치</b>'}</td>
    <td class="small">${i.sources.slice(0, 3).map((s) => esc(s.name)).join(', ')}</td><td class="small">${i.uses.slice(0, 3).map((s) => esc(s.name)).join(', ')}</td></tr>`).join('');
  const cs = r.contents.map((c) => `<tr data-content="${esc(c.id)}" class="rm-click ${c.tried ? '' : 'rm-zero'}"><td>${esc(c.name)}<div class="small muted">${esc(c.id)}</div></td><td>${esc(c.kind_name)}</td><td>${esc(c.region || '')}</td>
    <td>${c.unlocked}</td><td>${c.tried}</td><td>${num(c.attempts / r.n, 1)}</td><td class="small">${esc(c.zero_reason || '')}</td></tr>`).join('');
  return `${rmFilters()}<div class="rm-grid2"><div><h3>품목 · 1인 평균</h3>
    ${tw(`<table class="rm-t" id="rm-items"><thead><tr><th>품목</th><th>획득</th><th>소비</th><th>남음</th><th>장부</th><th>주 지급처</th><th>주 사용처</th></tr></thead><tbody>${items}</tbody></table>`)}</div>
    <div id="rm-detail">${RM.detail ? rmDetailHtml(RM.detail) : '<p class="muted small">품목이나 콘텐츠를 누르면 엑셀 칸 위치와 함께 지급·사용처를 보여요.</p>'}</div></div>
    <h3>콘텐츠 · 진입과 플레이 <span class="small muted">해금 표본 / 한 번 이상 한 표본 / 1인 평균 시도</span></h3>
    ${tw(`<table class="rm-t" id="rm-contents"><thead><tr><th>콘텐츠</th><th>유형</th><th>지역</th><th>해금</th><th>플레이</th><th>시도/인</th><th>안 한 이유</th></tr></thead><tbody>${cs}</tbody></table>`)}`;
}

function rmDetailHtml(d) {
  if (d.kind === 'item') {
    const x = d.data, st = x.stat || {}, tl = x.timeline;
    const tlRows = tl && tl.rows.length ? tl.rows.map((r) => `<tr data-t1="${r.t1}" data-earned="${r.earned}" data-spent="${r.spent}" data-stock="${r.stock}"><td>${num(r.t0, 0)}~${num(r.t1, 0)}</td><td>${r.samples}</td><td>${num(r.earned, 2)}</td><td>${num(r.spent, 2)}</td><td>${num(r.net, 2)}</td><td><b>${num(r.stock, 2)}</b></td><td>${r.next_need == null ? '-' : num(r.next_need, 1)}</td></tr>`).join('') : '';
    return `<div class="rm-box" id="rm-item-detail"><h4>${esc(x.name)} <span class="small muted">${esc(x.id)} · ${x.holding ? '보유품(소비하지 않음)' : '재화·재료'}</span> ${rmCell(x.cell)}</h4>
      ${x.stat && !x.holding ? `<div class="small">표본 ${x.n}명 · 획득 합 ${num(st.earned_total, 0)} · 소비 합 ${num(st.spent_total, 0)} · 받은 표본 ${st.receivers ?? '-'} · 받은 사람당 ${num(st.per_receiver, 1)} · 상한 손실 ${num(st.lost_cap, 1)} · 장부 ${st.ledger_ok ? '맞음' : '<b class="rm-err-n">불일치</b>'}</div>` : ''}
      ${tlRows ? `<h5>시각별 획득·소비·재고 <span class="small muted">(${tl.step}분 구간 · 1인 평균)</span></h5>${tw(`<table class="rm-t small" id="rm-item-timeline"><thead><tr><th>분</th><th>표본</th><th>획득</th><th>소비</th><th>순</th><th>재고</th><th>다음 투자 필요</th></tr></thead><tbody>${tlRows}</tbody></table>`)}<p class="small muted">${esc(tl.basis)}</p>` : ''}
      <h5>지급처 ${x.sources.length}</h5><ul class="small">${x.sources.map((s) => `<li>${esc(s.name)} · ${esc(s.when)} <b>${s.qty}</b> ${rmCell(s.cell)}</li>`).join('')}</ul>
      <h5>사용처(비용) ${x.uses.length}</h5><ul class="small">${x.uses.map((s) => `<li>${esc(s.name)} <b>${s.qty}</b> ${rmCell(s.cell)}</li>`).join('') || '<li class="muted">없음</li>'}</ul>
      ${x.requires_by.length ? `<h5>자격으로 요구하는 성장</h5><ul class="small">${x.requires_by.map((s) => `<li>${esc(s.name)} ${rmCell(s.cell)}</li>`).join('')}</ul>` : ''}</div>`;
  }
  // 콘텐츠: ① 보상 목적 → ② 지급 품목과 권장량 → ③ 현재 지급량·시점 → ④ 정책 위반·예외 → ⑤ 근거·원본 칸 → 실제 플레이
  const c = d.data, pol = c.policy || { plans: [], findings: [] };
  const vcls = { 위반: 'bad', '예외 승인': 'ok', 적합: 'ok', '기준 미설정': 'none' };
  const rows = c.rewards.map((w) => `<tr data-reward="${esc(w.rule)}|${esc(w.item)}" data-qty="${w.qty}" data-verdict="${esc(w.verdict)}"><td>${esc(w.item_name)}</td>
    <td data-rec="${w.recommended ? (w.recommended.forbid ? 'forbid' : `${w.recommended.min ?? ''}~${w.recommended.max ?? ''}`) : ''}">${w.recommended ? (w.recommended.forbid ? '<b>금지</b>' : `${w.recommended.min ?? '-'}~${w.recommended.max ?? '-'} <span class="small muted">${(w.recommended.plans || []).map(esc).join(',')}</span>`) : '<span class="muted">기준 없음</span>'}</td><td><b>${w.qty}</b> · ${esc(w.when)}</td>
    <td><span class="badge rm-v rm-v-${vcls[w.verdict] || 'none'}">${esc(w.verdict)}</span>${w.findings.map((f) => `<div class="small">${esc(RM_PCODE[f.code] || f.code)}: ${esc(f.message)}</div>`).join('')}</td>
    <td class="small">${esc(w.classify)}${w.basis ? ` · ${esc(w.basis)}` : ''}<br>${rmCell(w.cell)}${w.plans.map((p) => ` ${esc(p.key)} ${rmCell((p.cells || {}).min || (p.cells || {}).key)}`).join('')}</td></tr>`).join('');
  const nv = c.rewards.filter((w) => w.verdict === '위반').length;
  return `<div class="rm-box" id="rm-content-detail" data-violations="${nv}"><h4>${esc(c.name)} <span class="small muted">${esc(c.id)} · ${esc(c.kind)} · ${esc(c.region || '')} · ACT ${c.act ?? '-'}</span> ${rmCell(c.cell)}</h4>
    <div id="rm-content-purpose"><b>보상 목적</b> ${esc(c.purpose || '미기재')}${c.reward_role ? ` · 역할 ${esc(c.reward_role)}` : ''}
      ${pol.plans.length ? `<div class="small">적용 정책: ${pol.plans.map((p) => `${esc(p.key)}(${esc(p.kind || '')}${p.focus_name ? ' · ' + esc(p.focus_name) : ''})`).join(', ')}</div>` : '<div class="small muted">연결된 정책 계획 없음</div>'}</div>
    <h5>지급 ${c.rewards.length}행 — 권장량 · 현재 · 판정 · 근거</h5>
    ${tw(`<table class="rm-t small" id="rm-content-rewards"><thead><tr><th>품목</th><th>권장</th><th>현재 · 시점</th><th>정책 판정</th><th>근거 · 원본 칸</th></tr></thead><tbody>${rows}</tbody></table>`)}
    <div class="small" id="rm-content-policy" data-confirm-block="${pol.confirm_block || 0}" data-run-block="${pol.run_block || 0}">위반 ${nv}행 · 확정 차단 ${pol.confirm_block || 0} · 실행 차단 ${pol.run_block || 0}${pol.findings.filter((f) => !f.item).map((f) => ` · ${esc(f.message)} ${rmCell(f.cell)}`).join('')}</div>
    <div class="small">성공 ${c.minutes.success}분 / 실패 ${c.minutes.fail}분 · 전투 프로필 ${esc(c.profile)} · 성공률 ${Object.entries(c.success_rates || {}).map(([k, v]) => `${esc(k)} ${pct(v, 0)}`).join(', ')}</div>
    <div class="small">해금: ${c.unlock.map(esc).join(' · ') || '처음부터'}</div>
    ${c.stat ? `<div class="small" id="rm-content-stat" data-n="${c.n}" data-tried="${c.stat.tried}">표본 ${c.n}명 · 해금 ${c.stat.unlocked} · 플레이 ${c.stat.tried} · 성공 ${c.stat.succeeded}${c.stat.zero_reason ? ` · <b>${esc(c.stat.zero_reason)}</b>` : ''}</div>` : '<div class="small muted">실행 결과 없음(플레이 수는 실행 뒤)</div>'}</div>`;
}

// ------------------------------------------------------------ 이벤트
function rmBind() {
  const re = async () => { await rmLoadResult(); rmRender(); };
  ['cohort', 'order', 'group'].forEach((k) => { const s = $(`#rm-f-${k}`); if (s) s.onchange = (e) => { RM.filter[k] = e.target.value || null; RM.detail = null; RM.plan = null; re(); }; });
  const fm = $('#rm-f-mode');
  if (fm) fm.onchange = (e) => { RM.mode = e.target.value; RM.detail = null; RM.cmp = null; RM.plan = null; RM.job = null; re(); };
  const mp = $('#rm-mode-prob');
  if (mp) mp.onclick = () => { RM.mode = 'prob'; re(); };
  // 성장 그래프: 가로축·기준 바꾸기, 구간 누르기 → 사건·장부·엑셀 칸
  const gx = $('#rm-gx'), gm = $('#rm-gmode');
  if (gx) gx.onchange = async (e) => { RM.gx = e.target.value; await rmLoadGrowth(); rmRender(); };
  if (gm) gm.onchange = async (e) => { RM.gmode = e.target.value; await rmLoadGrowth(); rmRender(); };
  $$('#rm-axis-chart rect.rm-hitcol').forEach((r) => { r.onclick = async () => {
    if (r.dataset.t1 === '') { toast('단계 축에서는 구간을 누를 수 없어요. 가로축을 「분」으로 바꾸세요'); return; }
    try {
      const g = await api('GET', `/api/roadmap/growth?${rmQ({ source: RM.src, ...rmScope(), gmode: RM.gmode, x: RM.gx, t0: r.dataset.t0, t1: r.dataset.t1 })}`);
      RM.gdrill = g.drill; $('#rm-gdrill').innerHTML = rmDrillHtml(RM.gdrill); $('#rm-gdrill').scrollIntoView({ block: 'nearest' });
    } catch (e) { toast(e.message); }
  }; });
  // 로드맵: 가장 이른 필수 미달 → 역산, 역산 실행
  const ep = $('#rm-earliest-plan');
  if (ep) ep.onclick = () => { const b = $('#rm-earliest'); RM.planForm = { bundle: b.dataset.goal, segment: b.dataset.stage, basis: RM.res ? 'samples' : 'path' }; RM.plan = null; rmRender(); rmPlanRun(); };
  const pb = $('#rm-plan-btn');
  if (pb) pb.onclick = () => { RM.planForm = { bundle: $('#rm-plan-bundle').value.trim(), segment: $('#rm-plan-seg').value, basis: $('#rm-plan-basis').value }; rmPlanRun(); };
  const ck = $('#rm-check-btn');
  if (ck) ck.onclick = async () => { ck.disabled = true; try { RM.check = await api('POST', '/api/roadmap/check', { source: RM.src }); rmRender(); } catch (e) { toast(e.message); ck.disabled = false; } };
  const sb = $('#rm-search-btn');
  if (sb) sb.onclick = async () => { sb.disabled = true; sb.textContent = '탐색 중…'; try { RM.check = await api('POST', '/api/roadmap/check', { source: RM.src, search: true }); rmRender(); } catch (e) { toast(e.message); sb.disabled = false; } };
  const cb = $('#rm-cmp-btn');
  if (cb) cb.onclick = async () => {
    RM.cmpB = $('#rm-cmp-b').value;
    try { RM.cmp = await api('GET', `/api/roadmap/compare?${rmQ({ a: RM.src, b: RM.cmpB, ...rmScope() })}`); rmRender(); }
    catch (e) { $('#rm-cmp').innerHTML = `<p class="errbox small">${esc(e.message)}${e.status === 409 ? ' — 비교할 원본도 같은 실행 범위로 먼저 실행하세요.' : ''}</p>`; }
  };
  const bb = $('#rm-bundle-btn');
  if (bb) bb.onclick = async () => {
    bb.disabled = true; RM.purpose = $('#rm-purpose').value;
    try {
      RM.bundle = await api('POST', '/api/roadmap/bundle', { source: RM.src, preset: RM.preset, mode: RM.mode, filter: RM.filter, purpose: RM.purpose,
        note: $('#rm-note').value, request_key: `rmb-${Date.now()}` });
      rmRender();
    } catch (e) {
      if (e.status === 409) { $('#rm-bundle').innerHTML = rmBundleHtml({ error: e.message, unresolved: (e.data || {}).unresolved || [] }); }
      else toast(e.message);
      bb.disabled = false;
    }
  };
  $$('#rm-items tr[data-item]').forEach((tr) => { tr.onclick = async () => {
    RM.detail = { kind: 'item', data: await api('GET', `/api/roadmap/item?${rmQ({ source: RM.src, id: tr.dataset.item, ...rmScope() })}`) };
    $('#rm-detail').innerHTML = rmDetailHtml(RM.detail); $('#rm-detail').scrollIntoView({ block: 'nearest' }); }; });
  $$('#rm-contents tr[data-content]').forEach((tr) => { tr.onclick = async () => {
    RM.detail = { kind: 'content', data: await api('GET', `/api/roadmap/content?${rmQ({ source: RM.src, id: tr.dataset.content, ...rmScope() })}`) };
    $('#rm-detail').innerHTML = rmDetailHtml(RM.detail); $('#rm-detail').scrollIntoView({ block: 'nearest' }); }; });
}

async function rmPlanRun() {
  const f = RM.planForm, b = $('#rm-plan-btn'); if (b) b.disabled = true;
  try {
    RM.plan = await api('POST', '/api/roadmap/plan', { source: RM.src, bundle: f.bundle, segment: f.segment, basis: f.basis, preset: RM.preset, mode: RM.mode, filter: RM.filter });
  } catch (e) {
    RM.plan = { error: e.status === 409 ? `${e.message} — 실제 표본 재고는 실행 뒤에 쓸 수 있어요(「검산 고정 경로」는 바로 가능)` : e.message };
  }
  const box = $('#rm-plan'); if (box) { box.innerHTML = rmPlanHtml(RM.plan); box.scrollIntoView({ block: 'nearest' }); }
  if (b) b.disabled = false;
}
