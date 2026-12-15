// 39차 엑셀 원본 · 성장 로드맵 화면(4탭: 파일 검증 · 성장 로드맵 · 성장 결과 · 지급·소비).
// 화면은 표시만 한다. 검증·실행·집계·비교·묶음은 서버 로드맵 API(wbrun.aggregate 하나).
// 엑셀을 고치는 기능은 없다. 원본은 엑셀에서 고치고 다시 올린다.
'use strict';

const RM = { src: null, preset: 'quick', tab: 'validate', filter: {}, sources: null, presets: [], val: null, res: null,
  job: null, poll: null, cmpB: null, cmp: null, check: null, detail: null, bundle: null };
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
    RM.src = RM.bundle.source.id; RM.preset = RM.bundle.preset; RM.tab = 'result'; RM.filter = {};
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
  await rmLoadResult();
}

async function rmLoadResult() {
  RM.res = null; RM.resWhy = null;
  if (!RM.val.ok) { RM.resWhy = '검증 오류'; return; }
  try {
    RM.res = await api('GET', `/api/roadmap/result?${rmQ({ source: RM.src, preset: RM.preset, ...RM.filter })}`);
  } catch (e) {
    if (e.status !== 409) throw e;
    RM.resWhy = e.data || {};
  }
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
    RM.job = await api('POST', '/api/roadmap/run', { source: RM.src, preset: RM.preset, request_key: `rm-${RM.src}-${RM.preset}-${Date.now()}` });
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

// ------------------------------------------------------------ 성장 로드맵
function rmGoalRes(id) { return RM.res ? RM.res.result.goals.find((g) => g.id === id) : null; }
function rmRoadmap() {
  const v = RM.val;
  const stages = RM.res ? RM.res.result.stages : null;
  const goalsBy = {};
  v.goals.forEach((g) => { (goalsBy[g.stage] = goalsBy[g.stage] || []).push(g); });
  const gcell = (g) => {
    const r = rmGoalRes(g.id);
    return `<div class="rm-goal" data-goal="${esc(g.id)}"><b>${esc(g.id)}</b> ${esc(g.name)} <span class="small muted">${g.need === 'required' ? '필수' : '선택'} · ${g.deadline ?? '-'}${esc(RM_UNIT[g.deadline_unit] || '')}${g.target_rate != null ? ` · 목표 ${pct(g.target_rate, 0)}` : ''}</span>
      ${r ? ` → 실제 <b>${pct(r.rate, 0)}</b> P50 ${num(r.time.p50, 0)}분 ${rmVerdict(r.verdict)}` : ''}</div>`;
  };
  let rows = '';
  if (stages && stages.length) {
    rows = stages.map((s) => `<tr><td>${esc(s.key)}</td><td>${s.cycle ?? ''}</td><td>${s.act ?? ''}</td><td>${esc(s.region || '')}</td><td>${s.minutes ?? '<span class="muted">미관측</span>'}</td>
      <td>${esc(s.name || '')}<div class="small muted">${esc(s.intent || '')}</div></td><td>${(goalsBy[s.key] || []).map(gcell).join('')}</td>
      <td class="small">${Object.entries(s.new_contents || {}).map(([k, n]) => `${esc(v.kinds[k] || k)} ${n}`).join(', ')}</td></tr>`).join('');
  } else {
    rows = Object.entries(goalsBy).map(([st, gs]) => `<tr><td>${esc(st)}</td><td colspan="5" class="muted">단계 정보는 시뮬레이션 뒤에 함께 보여요</td><td>${gs.map(gcell).join('')}</td><td></td></tr>`).join('');
  }
  const ck = RM.check;
  return `<div class="rm-row"><h3>성장 로드맵 — 단계별 목표와 실제</h3>
    <button id="rm-check-btn">1회차 고정 경로 검산(73분)</button> <button id="rm-search-btn" class="small">+ 두 행동 탐색</button></div>
    ${ck ? rmCheckHtml(ck) : ''}
    ${tw(`<table class="rm-t" id="rm-stages"><thead><tr><th>단계</th><th>회차</th><th>ACT</th><th>지역</th><th>기준 분</th><th>단계 이름·의도</th><th>목표(기획 → 실제)</th><th>새 콘텐츠</th></tr></thead><tbody>${rows}</tbody></table>`)}`;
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
  return `<div class="rm-bar small">플레이 조건 ${sel('rm-f-cohort', r.cohorts, RM.filter.cohort, '전체')} 투자 순서 ${sel('rm-f-order', r.orders, RM.filter.order, '전체')} 빌드 그룹 ${sel('rm-f-group', r.groups, RM.filter.group, '전체')}</div>`;
}

function rmChart(ax) {
  if (!ax || !ax.points.length) return '';
  const W = 560, H = 200, L = 36, B = 24, T = 8, R = 90;
  const tmax = ax.points[ax.points.length - 1].t;
  const ymax = Math.max(1, ...ax.axes.map((a) => ax.limits[a]));
  const x = (t) => L + (t / tmax) * (W - L - R), y = (v) => T + (1 - v / ymax) * (H - T - B);
  const grid = [0, 0.5, 1].map((f) => `<line x1="${L}" x2="${W - R}" y1="${y(f * ymax)}" y2="${y(f * ymax)}" class="rm-grid"/><text x="${L - 4}" y="${y(f * ymax) + 4}" text-anchor="end" class="rm-axt">${num(f * ymax, 1)}</text>`).join('');
  const xt = [0, 0.25, 0.5, 0.75, 1].map((f) => `<text x="${x(f * tmax)}" y="${H - 6}" text-anchor="middle" class="rm-axt">${Math.round(f * tmax)}분</text>`).join('');
  const lines = ax.axes.map((a, i) => {
    const pts = ax.points.map((p) => `${x(p.t).toFixed(1)},${y(p[a]).toFixed(1)}`).join(' ');
    const last = ax.points[ax.points.length - 1];
    const dots = ax.points.filter((_, k) => k % 3 === 0).map((p) => `<circle cx="${x(p.t)}" cy="${y(p[a])}" r="6" class="rm-hit"><title>${esc(RM_AXIS[a] || a)} ${p.t}분: 평균 ${num(p[a], 2)} / ${ax.limits[a]}개</title></circle>`).join('');
    return `<polyline points="${pts}" fill="none" stroke="${RM_COLORS[i % RM_COLORS.length]}" stroke-width="2"/>${dots}<text x="${x(last.t) + 6}" y="${y(last[a]) + 4}" class="rm-axt">${esc(RM_AXIS[a] || a)}</text>`;
  }).join('');
  const legend = ax.axes.map((a, i) => `<span class="rm-lg"><i style="background:${RM_COLORS[i % RM_COLORS.length]}"></i>${esc(RM_AXIS[a] || a)} (${ax.limits[a]}개)</span>`).join('');
  return `<figure class="rm-fig"><figcaption class="small">1회차 필수 목표 축별 평균 달성 개수(표본 기록에서 계산 · 점에 마우스를 올리면 값)</figcaption>
    <svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="축별 필수 목표 달성 추이" id="rm-axis-chart">${grid}${xt}${lines}</svg><div class="small">${legend}</div></figure>`;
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
    <div>${rmChart(r.result.axis_series)}</div></div>
    <h3>성장 목표 대비 결과 <span class="small muted">${esc(r.preset_label)} · 표본 ${r.result.n.toLocaleString()}명 · 대상/진입/관측</span></h3>
    ${tw(`<table class="rm-t" id="rm-goals"><thead><tr><th>목표</th><th>이름</th><th>구분</th><th>기한</th><th>대상/진입/관측</th><th>목표율</th><th>달성률</th><th>P50/P90 분</th><th>판정</th><th>미달 원인</th></tr></thead><tbody>${rows}</tbody></table>`)}
    <div class="rm-grid2"><div class="rm-box"><h4>다른 원본과 비교</h4>
      <select id="rm-cmp-b">${others.map((s) => `<option value="${esc(s.id)}" ${s.id === RM.cmpB ? 'selected' : ''}>${esc(s.label || s.name)}</option>`).join('')}</select>
      <button id="rm-cmp-btn">비교(같은 실행 범위)</button><div id="rm-cmp">${RM.cmp ? rmCmpHtml(RM.cmp) : ''}</div></div>
    <div class="rm-box"><h4>검토 묶음(공유)</h4><p class="small muted">지금 원본 파일·실행 범위·결과 해시를 고정해요. 다시 열면 같은 결과가 나오는지 확인해요.</p>
      <input id="rm-note" placeholder="검토 메모" maxlength="200"> <button id="rm-bundle-btn">묶음 만들기</button>
      <div id="rm-bundle">${RM.bundle ? rmBundleHtml(RM.bundle) : ''}</div></div></div>`;
}

function rmNoResult() {
  const w = RM.resWhy || {};
  if (w === '검증 오류' || !RM.val.ok) return '<p class="errbox">검증 오류가 있어 실행할 수 없어요. 「파일 검증」 탭에서 오류 칸을 확인하세요.</p>';
  return `<p class="muted" id="rm-noresult">이 원본·실행 범위의 결과가 아직 없어요. 위의 「시뮬레이션 실행」을 누르세요.${w.done ? ` 이미 계산된 표본 ${w.done}/${w.total}명은 다시 계산하지 않아요.` : ''}</p>`;
}

function rmCmpHtml(c) {
  const lines = c.lines.map((l) => `<tr><td>${esc(l.label)}</td><td>${num(l.a, 3)} ${rmVerdict(l.verdict_a || '-')}</td><td>${num(l.b, 3)} ${rmVerdict(l.verdict_b)}</td></tr>`).join('');
  const goals = c.goals.filter((g) => g.d_rate || g.d_p50).map((g) => `<tr><td>${esc(g.id)}</td><td>${pct(g.rate_a, 1)} → <b>${pct(g.rate_b, 1)}</b></td><td>${num(g.p50_a, 0)} → <b>${num(g.p50_b, 0)}</b></td></tr>`).join('');
  const diff = c.diff.map((d) => `<tr><td>${esc(d.what)}</td><td>${esc(d.key)}</td><td>${d.a ?? ''} → ${d.b ?? ''}</td><td>${rmCell(d.cell)}</td></tr>`).join('');
  return `<p class="small">A ${esc(c.a.label || c.a.name)} → B ${esc(c.b.label || c.b.name)}</p>
    ${tw(`<table class="rm-t" id="rm-cmp-lines"><thead><tr><th>검토선</th><th>A</th><th>B</th></tr></thead><tbody>${lines}</tbody></table>`)}
    ${tw(`<table class="rm-t" id="rm-cmp-goals"><thead><tr><th>목표</th><th>달성률</th><th>P50</th></tr></thead><tbody>${goals || '<tr><td colspan="3" class="muted">달라진 목표 없음</td></tr>'}</tbody></table>`)}
    <h5>입력 차이(엑셀 칸)</h5>${tw(`<table class="rm-t" id="rm-cmp-diff"><thead><tr><th>종류</th><th>키</th><th>값</th><th>칸</th></tr></thead><tbody>${diff || '<tr><td colspan="4" class="muted">입력 차이 없음</td></tr>'}</tbody></table>`)}
    <p class="small muted">콘텐츠 시도 수가 달라진 곳 ${c.contents.length}개</p>`;
}

function rmBundleHtml(b) {
  return `<div class="small" id="rm-bundle-info" data-reopen="${esc(b.reopen.result)}">묶음 <a id="rm-bundle-link" href="#/roadmap/bundle/${esc(b.id)}"><code>${esc(b.id)}</code></a> · ${esc(b.source.name)} · ${esc(b.preset)}
    ${b.flags.length ? b.flags.map((f) => `<span class="badge">${esc(f)}</span>`).join(' ') : ''}<br>다시 열기 확인: 원본 <b>${esc(b.reopen.source)}</b> · 결과 <b>${esc(b.reopen.result)}</b></div>`;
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
    const x = d.data;
    return `<div class="rm-box" id="rm-item-detail"><h4>${esc(x.name)} <span class="small muted">${esc(x.id)} · ${x.holding ? '보유품(소비하지 않음)' : '재화·재료'}</span> ${rmCell(x.cell)}</h4>
      <h5>지급처 ${x.sources.length}</h5><ul class="small">${x.sources.map((s) => `<li>${esc(s.name)} · ${esc(s.when)} <b>${s.qty}</b> ${rmCell(s.cell)}</li>`).join('')}</ul>
      <h5>사용처(비용) ${x.uses.length}</h5><ul class="small">${x.uses.map((s) => `<li>${esc(s.name)} <b>${s.qty}</b> ${rmCell(s.cell)}</li>`).join('') || '<li class="muted">없음</li>'}</ul>
      ${x.requires_by.length ? `<h5>자격으로 요구하는 성장</h5><ul class="small">${x.requires_by.map((s) => `<li>${esc(s.name)} ${rmCell(s.cell)}</li>`).join('')}</ul>` : ''}</div>`;
  }
  const c = d.data;
  return `<div class="rm-box" id="rm-content-detail"><h4>${esc(c.name)} <span class="small muted">${esc(c.id)} · ${esc(c.kind)} · ${esc(c.region || '')} · ACT ${c.act ?? '-'}</span> ${rmCell(c.cell)}</h4>
    <div class="small">${esc(c.purpose || '')}${c.reward_role ? ` · 보상 역할: ${esc(c.reward_role)}` : ''}</div>
    <div class="small">성공 ${c.minutes.success}분 / 실패 ${c.minutes.fail}분 · 전투 프로필 ${esc(c.profile)} · 성공률 ${Object.entries(c.success_rates || {}).map(([k, v]) => `${esc(k)} ${pct(v, 0)}`).join(', ')}</div>
    <div class="small">해금: ${c.unlock.map(esc).join(' · ') || '처음부터'}</div>
    <h5>지급 ${c.rewards.length}행</h5><ul class="small">${c.rewards.map((w) => `<li>${esc(w.when)} ${esc(w.item_name)} <b>${w.qty}</b> · ${esc(w.classify)} ${rmCell(w.cell)}</li>`).join('')}</ul>
    ${c.stat ? `<div class="small">해금 ${c.stat.unlocked} · 플레이 ${c.stat.tried} · 성공 ${c.stat.succeeded}${c.stat.zero_reason ? ` · <b>${esc(c.stat.zero_reason)}</b>` : ''}</div>` : ''}</div>`;
}

// ------------------------------------------------------------ 이벤트
function rmBind() {
  const re = async () => { await rmLoadResult(); rmRender(); };
  ['cohort', 'order', 'group'].forEach((k) => { const s = $(`#rm-f-${k}`); if (s) s.onchange = (e) => { RM.filter[k] = e.target.value || null; re(); }; });
  const ck = $('#rm-check-btn');
  if (ck) ck.onclick = async () => { ck.disabled = true; try { RM.check = await api('POST', '/api/roadmap/check', { source: RM.src }); rmRender(); } catch (e) { toast(e.message); ck.disabled = false; } };
  const sb = $('#rm-search-btn');
  if (sb) sb.onclick = async () => { sb.disabled = true; sb.textContent = '탐색 중…'; try { RM.check = await api('POST', '/api/roadmap/check', { source: RM.src, search: true }); rmRender(); } catch (e) { toast(e.message); sb.disabled = false; } };
  const cb = $('#rm-cmp-btn');
  if (cb) cb.onclick = async () => {
    RM.cmpB = $('#rm-cmp-b').value;
    try { RM.cmp = await api('GET', `/api/roadmap/compare?${rmQ({ a: RM.src, b: RM.cmpB, preset: RM.preset })}`); rmRender(); }
    catch (e) { $('#rm-cmp').innerHTML = `<p class="errbox small">${esc(e.message)}${e.status === 409 ? ' — 비교할 원본도 같은 실행 범위로 먼저 실행하세요.' : ''}</p>`; }
  };
  const bb = $('#rm-bundle-btn');
  if (bb) bb.onclick = async () => {
    bb.disabled = true;
    try { RM.bundle = await api('POST', '/api/roadmap/bundle', { source: RM.src, preset: RM.preset, note: $('#rm-note').value, request_key: `rmb-${Date.now()}` }); rmRender(); }
    catch (e) { toast(e.message); bb.disabled = false; }
  };
  $$('#rm-items tr[data-item]').forEach((tr) => { tr.onclick = async () => {
    RM.detail = { kind: 'item', data: await api('GET', `/api/roadmap/item?${rmQ({ source: RM.src, id: tr.dataset.item, preset: RM.preset })}`) };
    $('#rm-detail').innerHTML = rmDetailHtml(RM.detail); $('#rm-detail').scrollIntoView({ block: 'nearest' }); }; });
  $$('#rm-contents tr[data-content]').forEach((tr) => { tr.onclick = async () => {
    RM.detail = { kind: 'content', data: await api('GET', `/api/roadmap/content?${rmQ({ source: RM.src, id: tr.dataset.content, preset: RM.preset })}`) };
    $('#rm-detail').innerHTML = rmDetailHtml(RM.detail); $('#rm-detail').scrollIntoView({ block: 'nearest' }); }; });
}
