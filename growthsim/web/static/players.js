// 플레이 성향 비교: 같은 게임·캐릭터·숙련·접속 시간·시드에서 플레이 성향만 바꾼 결과(results/last_light_styles.json)와
// 플레이 정책 수정 전후의 A~H 비교(results/last_light_policy_fix.json)를 보여 준다. 숫자는 저장된 엔진 결과 그대로다.
'use strict';

const PL = { src: 'styles', cohort: null, sel: null, cur: 'ore', data: null };
const PL_CAUSE = { prereq_locked: '선행 조건이 안 열림', material_only: '재료만 부족', wallet_only: '공용 재화만 부족', both_short: '재료·재화 모두 부족',
  bought_not_equipped: '사고도 장착 안 함', censored: '관측 종료', cycle_not_entered: '회차 미진입', entered_late: '기한 뒤 회차 진입', alt_short: '대안마다 다른 재화 부족', withheld: '살 수 있었지만 안 삼', target_unmet: '성장은 했지만 목표 조건 미충족' };
const PL_REASON = { 'story:progress': '스토리 진행', 'unlock_path:earn': '잠긴 길을 열려고', 'need:best': '부족한 재화를 가장 빨리', 'need:tie_pack_order': '부족분 동률(팩 순서)',
  'idle:xp_per_minute': '할 일이 없어 경험치', 'explore:first_uncleared': '처음 가 보는 곳', 'style:first_items': '처음 얻는 보상(수집)', 'style:expected_time': '시간당 효율',
  'style:expected_time:tie': '시간당 효율(동률)' };
const PL_HOLD = { reserve: '다른 구매용으로 아껴 둠', not_equippable: '지금 장착할 수 없는 기술', protect_next_gear: '다음 장비 비용을 지키려고',
  wait_milestone: '진행 단계를 기다림', prereq_unavailable: '선행 항목을 아직 열 수 없음', prereq_blocked: '선행 항목이 막힘', future_cycle: '다음 회차부터 열림',
  no_source: '얻을 곳이 아직 없음', wait: '조건을 기다림', circular: '조건이 서로 물려 있음' };
const PL_COLORS = ['#2a6fdb', '#e07b16', '#2f9e6e', '#b2459b', '#6b6f76', '#c7372f', '#7a5cd6', '#8a6d12', '#1b8fa6'];

async function viewPlayers() {
  if (!PL.data) PL.data = await api('GET', '/api/players');
  const D0 = PL.data[PL.src] || PL.data.styles || PL.data.policy_fix;
  if (!D0) { app().innerHTML = '<h1>플레이 성향 비교</h1><div class="card muted">아직 저장된 결과가 없어요. 터미널에서 <code>python -m growthsim growth players --pack packs/last_light.json --json results/last_light_styles.json</code>으로 만들 수 있어요.</div>'; return; }
  const res = D0;
  const cohorts = Object.keys(res.cells[res.keys[0]] || {});
  if (!cohorts.includes(PL.cohort)) PL.cohort = cohorts[0];
  const co = PL.cohort;
  const cell = (k) => res.cells[k][co];
  const C = res.conditions || {};
  const goal = C.focus_goal || 'G0';
  const g0 = (k) => (cell(k).goals || {})[goal] || {};
  const base = res.keys[0];
  const pctS = (a, b) => (b ? `${Math.round((a / b) * 1000) / 10}%` : '-');
  const cn = (c) => (res.currency_names || {})[c] || c;
  const inv = (i) => (res.investment_names || {})[i] || i;
  const causeTxt = (cs) => Object.entries(cs || {}).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${PL_CAUSE[k] || k} ${v}`).join(' · ') || '없음';
  const peTxt = (k) => {
    const x = Object.entries(cell(k).post_equip || {});
    if (!x.length) return '-';
    return x.map(([a, y]) => `${esc((res.action_names || {})[a.split('|')[1]] || a.split('|')[1] || a)}: <b>${pctS(y.success, y.equipped)}</b> <span class="muted">(${y.success}/${y.equipped}명 · 기회 ${y.opportunity})</span>`).join('<br>');
  };
  const sk = (k) => { const s = cell(k).skills || {}; return s.learned_runs ? `${pctS(s.used_runs, s.learned_runs)} (${s.used_runs}/${s.learned_runs})` : '-'; };
  const fs = (k) => (cell(k).focus_steps?.steps || []).map((s) => `${esc(s.label)} ${s.count}`).join('<br>');
  const firstShort = (k) => Object.entries(cell(k).first_short || {}).filter(([c]) => (res.currency_kinds || {})[c] !== 'progress').sort((a, b) => a[1].t_p50 - b[1].t_p50).slice(0, 3)
    .map(([c, v]) => `${esc(cn(c))} ${v.t_p50}분 <span class="muted">(${v.runs}명)</span>`).join('<br>') || '-';
  const unused = (k) => `재화 ${cell(k).unused_currencies.length ? esc(cell(k).unused_currencies.map(cn).join(', ')) : '없음'}<br>콘텐츠 ${cell(k).unused_contents.length}곳`;
  const srcOpts = [['styles', '플레이 성향 5종'], ['policy_fix', '정책 수정 전후(A~H)']].filter(([k]) => PL.data[k]);
  const sel = res.keys.includes(PL.sel) ? PL.sel : base;
  app().innerHTML = `
  <div class="row"><h1>플레이 성향 비교</h1>
    <label class="f">결과<select id="pl-src">${srcOpts.map(([k, l]) => `<option value="${k}" ${k === PL.src ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
    <label class="f">결과를 볼 플레이어<select id="pl-co">${cohorts.map((c) => `<option value="${esc(c)}" ${c === co ? 'selected' : ''}>${esc((C.cohort_labels || {})[c] || plCohort(c))}</option>`).join('')}</select></label></div>
  <div class="card small" id="pl-head"><b>${esc(res.label || '')}</b> · ${esc(res.pack?.id || '')} ${esc(res.pack?.version || '')} · 시드 ${esc((C.seeds || []).join(', '))} × ${esc(C.runs_per_seed || '')}명 · 부족분 규칙 ${C.needs_rule === 'reachable' ? '지금 열 수 있는 항목부터(수정 규칙)' : esc(C.needs_rule || '')} ·
    핵심 목표 <b>${esc(g0(base).name || goal)}</b> (누적 ${esc(g0(base).deadline?.value ?? '')}분 안)
    <div class="muted">캐릭터·숙련·접속 시간·시드는 같고 ${PL.src === 'styles' ? '플레이 성향만' : '비교안과 부족분 규칙만'} 다릅니다. 보스 클리어율로 대신하지 않습니다.</div></div>
  <div class="tw"><table id="pl-table"><thead><tr><th>조건</th><th>목표 달성</th><th>달성 시각 P25/P50/P75</th><th>늦게 달성</th><th>기한 안에 못 한 이유</th><th>단계별(기한 안)</th><th>먼저 부족해진 재화(P50)</th><th>장착 후 3회 안 연계 성공</th><th>배운 기술을 실제로 씀</th><th>안 쓴 재화·콘텐츠</th></tr></thead><tbody>
  ${res.keys.map((k) => { const g = g0(k); return `<tr class="click ${k === sel ? 'sel' : ''}" data-pl="${esc(k)}"><td><b>${esc(res.labels[k] || k)}</b>${res.help && res.help[k] ? `<div class="small muted">${esc(res.help[k])}</div>` : ''}</td>
    <td class="nowrap"><b>${g.achieved ?? '-'}</b>/${g.population ?? '-'}<div class="small muted">${pctS(g.achieved, g.population)}</div></td>
    <td class="small">${g.t_p25 ?? '-'} / ${g.t_p50 ?? '-'} / ${g.t_p75 ?? '-'}분</td><td>${g.late ?? '-'}</td><td class="small">${causeTxt(g.causes)}</td>
    <td class="small">${fs(k)}</td><td class="small">${firstShort(k)}</td><td class="small">${peTxt(k)}</td><td class="small">${sk(k)}</td><td class="small">${unused(k)}</td></tr>`; }).join('')}
  </tbody></table></div>
  <p class="small muted">행을 누르면 아래에 그 조건의 구매·보류 이유가 보여요. 「늦게 달성」은 기한 뒤에 달성한 플레이어 수예요.</p>
  ${plRerunHtml(res)}
  ${plGroupsHtml(res, co)}
  ${plDetailHtml(res, co, sel)}
  ${plSeriesHtml(res, co)}
  ${plCyclesHtml(res, co)}`;
  $('#pl-src').onchange = (e) => { PL.src = e.target.value; PL.sel = null; viewPlayers(); };
  plBindRerun(res);
  $('#pl-co').onchange = (e) => { PL.cohort = e.target.value; viewPlayers(); };
  $$('[data-pl]').forEach((tr) => tr.onclick = () => { PL.sel = tr.dataset.pl; viewPlayers(); });
  const pc = $('#pl-cur'); if (pc) pc.onchange = () => { PL.cur = pc.value; viewPlayers(); };
}
// 내가 고친 게임 데이터(변경안)로 플레이 성향 5종을 같은 시드·표본으로 실제로 다시 돌린다. 위 표는 저장된 예시 결과(원본 데이터)다.
function plRerunHtml(res) {
  const C = res.conditions || {};
  return `<div class="card" id="pl-rerun"><b>내 변경안으로 성향 비교 다시 실행</b>
    <div class="small muted">위 표는 원본 게임 데이터로 미리 저장한 <b>예시 결과</b>예요. 변경안을 고르면 같은 시드·같은 표본 수로 성향마다 자동 플레이를 다시 돌리고, 결과는 「성장·재화 검토」와 「결과」에서 봐요.</div>
    <div class="row"><label class="f">게임 데이터<select id="pl-draft"><option value="">원본</option></select></label>
      <label class="f">플레이 그룹<select id="pl-rco">${Object.keys(res.cells[res.keys[0]] || {}).map((c) => `<option value="${esc(c)}">${esc((C.cohort_labels || {})[c] || plCohort(c))}</option>`).join('')}</select></label>
      <label class="f">시드당 인원<input id="pl-runs" type="number" min="10" max="2000" value="${esc(C.runs_per_seed || 100)}" style="width:6em"></label>
      <button class="primary" id="pl-go">성향 5종 실행</button><span class="small" id="pl-msg"></span></div></div>`;
}
async function plBindRerun(res) {
  const sid = (res.pack && res.pack.id) || 'last_light';
  const sel = $('#pl-draft'); if (!sel) return;
  try { (await api('GET', `/api/drafts?study=${sid}`)).forEach((d) => sel.insertAdjacentHTML('beforeend', `<option value="${esc(d.id)}">${esc(d.project || d.name)} (${esc(d.updated)})</option>`)); } catch (e) { /* 게임이 다르면 원본만 */ }
  $('#pl-go').onclick = async () => {
    const C = res.conditions || {};
    const ex = await api('GET', `/api/review/examples?study=${sid}`);
    const draft = sel.value;
    const cands = Object.entries(ex.styles || {}).map(([k, l]) => Object.assign({ key: k.replace(/[^A-Za-z0-9_]/g, '_').slice(0, 24), label: `${l}${draft ? ' · 변경안' : ''}`.slice(0, 80), style: k }, draft ? { draft } : { patch: {} }));
    try {
      const st = await api('POST', '/api/runs', { study: sid, baseline: cands[0].key, candidates: cands, cohorts: [$('#pl-rco').value], modes: ['linked'],
        runs: Number($('#pl-runs').value), seeds: C.seeds || [3101], experiment_type: 'linked_unlock', records: true, title: `플레이 성향 ${cands.length}종 · ${draft ? sel.selectedOptions[0].textContent : '원본'}` });
      sessionStorage.setItem('growthsim.review', JSON.stringify(Object.assign(JSON.parse(sessionStorage.getItem('growthsim.review') || '{}'), { sid, run: st.id, cand: null, comp: '', tab: 'targets' })));
      $('#pl-msg').innerHTML = `실행을 시작했어요. <a href="#/review/targets">성장·재화 검토에서 진행 보기</a>`;
    } catch (e) { $('#pl-msg').textContent = e.message; }
  };
}
function plCohort(c) {
  const [lvl, m] = String(c).split('_');
  return `${lvl === 'novice' ? '초보' : lvl === 'expert' ? '숙련' : lvl} · ${m}분 접속`;
}
function plGroupsHtml(res, co) {
  const groups = [...new Set(res.keys.flatMap((k) => Object.keys(res.cells[k][co].purchase_by_group || {})))];
  if (!groups.length) return '';
  const n = res.cells[res.keys[0]][co].n;
  return `<h2>무엇을 먼저 샀나 <span class="small muted">기한 안 플레이어 1명당 구매 수(묶음별)</span></h2>
  <div class="tw"><table id="pl-groups"><thead><tr><th>조건</th>${groups.map((g) => `<th class="num">${esc(g)}</th>`).join('')}</tr></thead><tbody>
  ${res.keys.map((k) => `<tr><td>${esc(res.labels[k] || k)}</td>${groups.map((g) => `<td class="num">${((res.cells[k][co].purchase_by_group[g] || 0) / n).toFixed(2)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}
function plDetailHtml(res, co, k) {
  const c = res.cells[k][co];
  const inv = (i) => (res.investment_names || {})[i] || i;
  const reasons = Object.entries(c.choice_reasons || {}).sort((a, b) => b[1] - a[1]);
  const holds = (c.holds || []).slice(0, 10);
  const delayed = Object.entries(c.delayed || {}).filter(([, v]) => v.runs).sort((a, b) => (b[1].delay_p50 ?? 0) - (a[1].delay_p50 ?? 0)).slice(0, 8);
  const buys = Object.entries(c.purchase || {}).sort((a, b) => b[1].within - a[1].within).slice(0, 10);
  return `<h2>${esc(res.labels[k] || k)} · 왜 그렇게 골랐나</h2>
  <div class="grid2" id="pl-detail">
    <div class="card"><h3>활동을 고른 이유</h3><ul class="small">${reasons.map(([r, v]) => `<li>${esc(PL_REASON[r] || r)} <b>${(v * 100).toFixed(1)}%</b></li>`).join('')}</ul></div>
    <div class="card"><h3>살 수 있는데 미룬 이유(상위)</h3><ul class="small">${holds.map((h) => `<li>${esc(h.name || inv(h.investment))} · ${esc(PL_HOLD[h.reason.split(':')[0]] || h.reason)}${h.reason.includes(':') ? ` <span class="muted">${esc(h.reason.split(':').slice(1).join(':'))}</span>` : ''} · ${h.runs}명</li>`).join('') || '<li class="muted">없음</li>'}</ul></div>
    <div class="card"><h3>기한 안 구매율(상위)</h3><ul class="small">${buys.map(([i, v]) => `<li>${esc(inv(i))} <b>${v.within}</b>/${c.n} <span class="muted">(끝까지 ${v.ever})</span></li>`).join('')}</ul></div>
    <div class="card"><h3>부족해서 늦어진 항목(살 수 있게 된 뒤 산 시각까지, P50)</h3><ul class="small">${delayed.map(([i, v]) => `<li>${esc(inv(i))} ${v.delay_p50 ?? '-'}분 · ${v.runs}명${v.never_affordable ? ` · 끝까지 못 모음 ${v.never_affordable}` : ''}</li>`).join('')}</ul></div>
  </div>`;
}
function plSeriesHtml(res, co) {
  const curs = Object.keys(res.cells[res.keys[0]][co].series?.cur || {});
  if (!curs.length) return '';
  if (!curs.includes(PL.cur)) PL.cur = curs[0];
  const cur = PL.cur, step = res.cells[res.keys[0]][co].series.step;
  const lines = res.keys.map((k, i) => ({ k, color: PL_COLORS[i % PL_COLORS.length], d: (res.cells[k][co].series.cur[cur] || {}).mean || [] }));
  const len = Math.max(...lines.map((l) => l.d.length)), mx = Math.max(1, ...lines.flatMap((l) => l.d));
  const W = 760, H = 220, L = 44, B = 26, T = 10, R = 10;
  const x = (i) => L + (i / Math.max(1, len - 1)) * (W - L - R), y = (v) => T + (1 - v / mx) * (H - T - B);
  const ticks = [0, mx / 2, mx].map((v) => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="grid"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end" class="ax">${Math.round(v * 10) / 10}</text>`).join('');
  const xt = [0, Math.floor(len / 2), len - 1].map((i) => `<text x="${x(i)}" y="${H - 8}" text-anchor="middle" class="ax">${(i + 1) * step}분</text>`).join('');
  const path = (l) => l.d.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('');
  const cn = (c) => (res.currency_names || {})[c] || c;
  return `<h2>시간별 평균 재고 <span class="small muted">20분 구간 평균 · 처음부터 플레이한 시간(분)</span></h2>
  <label class="f">재화<select id="pl-cur">${curs.map((c) => `<option value="${esc(c)}" ${c === cur ? 'selected' : ''}>${esc(cn(c))}</option>`).join('')}</select></label>
  <div class="legend small" id="pl-legend">${lines.map((l) => `<span><i style="background:${l.color}"></i>${esc(res.labels[l.k] || l.k)}</span>`).join(' ')}</div>
  <svg class="pl-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(cn(cur))} 평균 재고">${ticks}${xt}${lines.map((l) => `<path d="${path(l)}" fill="none" stroke="${l.color}" stroke-width="2"><title>${esc(res.labels[l.k] || l.k)}</title></path>`).join('')}</svg>
  <details class="small"><summary>표로 보기</summary><div class="tw"><table><thead><tr><th>분</th>${lines.map((l) => `<th class="num">${esc(res.labels[l.k] || l.k)}</th>`).join('')}</tr></thead><tbody>
  ${Array.from({ length: len }, (_, i) => `<tr><td>${(i + 1) * step}</td>${lines.map((l) => `<td class="num">${l.d[i] ?? ''}</td>`).join('')}</tr>`).join('')}</tbody></table></div></details>`;
}
function plCyclesHtml(res, co) {
  const cyc = res.cells[res.keys[0]][co].cycles || {};
  const ids = Object.keys(cyc);
  if (!ids.length) return '';
  const cn = (c) => (res.currency_names || {})[c] || c;
  // 게임별 품목 키를 고정하지 않는다. 이 결과에서 회차 끝에 남은 품목을 원본 순서로 다섯 개까지
  const kept = new Set(res.keys.flatMap((k) => Object.values(res.cells[k][co].cycles || {}).flatMap((v) => Object.keys(v.end_mean || {}))));
  const have = Object.keys(res.currency_names || {}).filter((c) => kept.has(c));
  const show = (have.length ? have : [...kept]).slice(0, 5);
  return `<h2>회차별 끝 재고 <span class="small muted">회차가 끝날 때 평균 보유량 · 넘친 양</span></h2>
  <div class="tw"><table id="pl-cycles"><thead><tr><th>조건</th><th>회차</th><th class="num">진입</th>${show.map((c) => `<th class="num">${esc(cn(c))}</th>`).join('')}<th>넘친 양</th></tr></thead><tbody>
  ${res.keys.map((k) => Object.entries(res.cells[k][co].cycles || {}).map(([i, v], j) => `<tr><td>${j ? '' : esc(res.labels[k] || k)}</td><td>${i}회차</td><td class="num">${v.entrants}</td>${show.map((c) => `<td class="num">${v.end_mean?.[c] ?? '-'}</td>`).join('')}<td class="small">${Object.entries(v.overflow_mean || {}).map(([c, n]) => `${esc(cn(c))} ${n}`).join(', ') || '없음'}</td></tr>`).join('')).join('')}</tbody></table></div>`;
}
