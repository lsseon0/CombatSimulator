// 재화·성장 그래프 편집기(보상·성장 지도의 「그래프로 편집」). 기본 보기는 atlas.js의 접힌 3열 지도다. 생산 활동 → 재화 재고 → 소비 성장 콘텐츠 → 성장 목표.
// 맵은 서버가 팩 정의에서 만든 노드·연결(/api/graph)을 그리고, 편집은 팩(JSON)을 바꾼 뒤 서버가 다시 검증한다.
// 시간 그래프는 엔진 실제 거래 기록의 집계(/api/results/<id>/series)만 그린다. 노드 위치는 초안에만 저장(팩 밖).
'use strict';

const M = { sid: null, did: null, name: null, ro: null, base: null, pack: null, layout: {}, undo: [], redo: [], g: null, val: null,
  exp: null, sha: null, changes: [], sel: null, connect: null, expanded: new Set(), saved: true, zoom: 1, allow: [],
  chart: { cur: 'ore', cohort: null, mode: null, cycle: '', lo: 0, hi: null }, q: null, S: null, runs: [], busy: false, hover: null,
  view: sessionStorage.getItem('growthsim.mapview') || 'atlas' };
// 결과를 볼 플레이어·회차·시간 범위·후보는 화면을 옮겨도 유지한다(세션 동안)
try { Object.assign(M.chart, JSON.parse(sessionStorage.getItem('growthsim.chart') || '{}')); } catch (e) { /* 무시 */ }
const saveChart = () => sessionStorage.setItem('growthsim.chart', JSON.stringify(M.chart));
const ckeys = (S) => {                                  // [기준 키, 비교할 변경안 키]
  const b = S.baseline;
  const cands = S.keys.filter((k) => k !== b && k !== '@reference' && S.series[k] !== undefined);
  const c = cands.includes(M.chart.cand) ? M.chart.cand : cands[0] || b;
  return [b, c, cands];
};
const COLX = { activity: 30, claim: 30, cluster_claim: 30, currency: 330, item: 330, investment: 620, cluster_inv: 620, goal: 910 };
const NW = 210, NH = 40, GAP = 12;
const BASE_C = '#257de0', CAND_C = '#f47230';
const KIND_LABEL = { grant: '지급', item_grant: '아이템 지급', cost: '비용', exchange: '환전', requires: '선행 요건', unlock: '해금 요건', goal_req: '필수 투자', goal_cond: '습득·장착 요건' };
const TYPE_LABEL = { activity: '생산 활동', claim: '수령 보상', currency: '재화', item: '아이템', investment: '성장 투자', goal: '성장 목표', cluster: '묶음' };
const M_COND_TYPES = { cleared: '콘텐츠 클리어', cycle: '회차 이상', level: '레벨 이상', item: '아이템 보유', invested: '선행 투자', earned: '재화 누적', balance: '재화 보유' };
const mLsKey = () => `growthsim.map.${M.sid}.${M.did || 'new'}`;

// ------------------------------------------------------------------ 진입
async function viewMap(a, b, c) {
  if (!M.studies) M.studies = await studies();
  if (a === 'run') return openRunSnapshot(b, c);
  const sid = a || M.sid || 'last_light';
  const did = b || null;
  if (M.sid !== sid || M.did !== did || !M.pack || M.ro) {
    const sp = await studyPack(sid);
    Object.assign(M, { sid, did, ro: null, base: sp.pack, pack: clone(sp.pack), layout: {}, undo: [], redo: [], sel: M.sid === sid ? M.sel : null,
      saved: true, name: null, allow: [], q: null, S: null });
    if (did) {
      const d = await api('GET', `/api/drafts/${did}`);
      Object.assign(M, { pack: d.pack, layout: d.layout || {}, name: d.name, allow: ((d.editor || {}).allow_unsupplied) || [] });
    }
    const rec = JSON.parse(localStorage.getItem(mLsKey()) || 'null');
    M.recovered = null;
    if (rec && rec.pack && JSON.stringify(rec.pack) !== JSON.stringify(M.pack)) {
      Object.assign(M, { pack: rec.pack, layout: rec.layout || M.layout, allow: rec.allow || M.allow, saved: false });
      M.recovered = rec.t;
    }
    await refreshGraph();
    await loadQuickRuns();
  }
  renderMap();
}

async function openRunSnapshot(rid, cand) {
  const r = await api('GET', `/api/results/${rid}/pack?cand=${encodeURIComponent(cand || 'cand')}`);
  const sid = r.study || 'last_light';
  const sp = await studyPack(sid);
  Object.assign(M, { sid, did: null, ro: { rid, cand: r.cand, sha: r.sha256 }, base: sp.pack, pack: r.pack, layout: {}, undo: [], redo: [], saved: true,
    name: `실행 ${rid} 당시 설정`, allow: [], recovered: null });
  await refreshGraph();
  if (r.cand !== r.baseline) M.chart.cand = r.cand;
  if (M.nodes[`currency:${M.chart.cur}`]) M.sel = { type: 'node', id: `currency:${M.chart.cur}` };   // 병목 상세: 재화 흐름 강조
  M.q = { rid, status: 'done', sha: M.sha };
  M.openChart = true;                                 // 접힌 지도에서도 시간 그래프를 펼쳐 보인다
  await loadSeries();
  renderMap();
}

async function refreshGraph() {
  const r = await api('POST', '/api/graph', { study: M.sid, pack: M.pack, allow_unsupplied: M.allow });
  Object.assign(M, { g: r.graph, val: r.validation, exp: r.experiment, sha: r.pack_sha, changes: r.changes });
  M.nodes = Object.fromEntries(r.graph.nodes.map((n) => [n.id, n]));
  if (M.sel && M.sel.type === 'node' && !M.nodes[M.sel.id] && !M.sel.id.startsWith('cluster:')) M.sel = null;
  if (M.sel && M.sel.type === 'edge' && !r.graph.edges.find((e) => e.id === M.sel.id)) M.sel = null;
}

// ------------------------------------------------------------------ 편집 공통(실행 취소·초안)
async function edit(fn, label) {
  if (M.ro) { toast('과거 실행 설정은 읽기 전용입니다'); return; }
  const before = JSON.stringify({ pack: M.pack, allow: M.allow });
  const next = clone(M.pack);
  fn(next);                                         // 실패(예외)하면 팩은 그대로
  if (JSON.stringify({ pack: next, allow: M.allow }) === before) return;   // 값이 그대로면(같은 값 재입력·포커스 이동) 기록하지 않는다
  M.undo.push(before); if (M.undo.length > 100) M.undo.shift();
  M.redo = [];
  M.pack = next;
  M.saved = false;
  M.lastEdit = label || '편집';
  await afterEdit();
}
async function afterEdit() {
  if (!M.did) {                                     // 처음 편집할 때 기준안에서 후보 초안을 만든다
    const now = new Date();
    const name = `변경안 ${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')} ${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;
    const d = await api('POST', '/api/drafts', { study: M.sid, name, pack: M.pack, layout: M.layout, editor: { allow_unsupplied: M.allow } });
    M.did = d.id; M.name = d.name; M.saved = true;
    history.replaceState(null, '', `#/map/${M.sid}/${d.id}`);
    toast(`원본은 그대로 두고 변경안 「${name}」을 만들었어요`);
  }
  localStorage.setItem(mLsKey(), JSON.stringify({ pack: M.pack, layout: M.layout, allow: M.allow, t: new Date().toISOString() }));
  try { await refreshGraph(); } catch (e) { toast(e.message); }
  renderMap();
}
async function undo() {
  if (!M.undo.length || M.ro) return;
  M.redo.push(JSON.stringify({ pack: M.pack, allow: M.allow }));
  const s = JSON.parse(M.undo.pop()); M.pack = s.pack; M.allow = s.allow || [];
  M.saved = false; await afterEdit(); toast('실행 취소');
}
async function redo() {
  if (!M.redo.length || M.ro) return;
  M.undo.push(JSON.stringify({ pack: M.pack, allow: M.allow }));
  const s = JSON.parse(M.redo.pop()); M.pack = s.pack; M.allow = s.allow || [];
  M.saved = false; await afterEdit(); toast('다시 실행');
}
async function mSaveDraft() {
  if (M.ro) return;
  const d = await api('POST', '/api/drafts', { study: M.sid, name: M.name || '후보 초안', id: M.did || undefined, pack: M.pack, layout: M.layout, editor: { allow_unsupplied: M.allow } });
  M.did = d.id; M.saved = true;
  localStorage.removeItem(mLsKey());
  history.replaceState(null, '', `#/map/${M.sid}/${d.id}`);
  toast('초안을 저장했습니다'); renderMap();
}
window.addEventListener('beforeunload', (e) => { if (M.pack && !M.saved && !M.ro && location.hash.startsWith('#/map')) { e.preventDefault(); e.returnValue = ''; } });

// ------------------------------------------------------------------ 맵 배치(묶음·펼침·위치)
function clusterOf(n) {
  if (n.type === 'claim' && n.group === 'level') return 'cluster:claims_level';
  if (n.type === 'investment' && n.axis === 'actions') {
    if (!M.expanded.has('cluster:actions')) return 'cluster:actions';
    if (!M.expanded.has(`cluster:${n.sub}`)) return `cluster:${n.sub}`;
  }
  return null;
}
function visibleModel() {
  const g = M.g, hidden = {}, clusters = {};
  for (const n of g.nodes) {
    const c = clusterOf(n);
    if (c) {
      hidden[n.id] = c;
      const cl = clusters[c] || (clusters[c] = { id: c, type: 'cluster', ctype: n.type === 'claim' ? 'cluster_claim' : 'cluster_inv', members: [],
        label: c === 'cluster:claims_level' ? '레벨 보상(수령)' : c === 'cluster:actions' ? '액터 액션 습득' : `${n.sub_label} 습득`, conds: [] });
      cl.members.push(n.id);
    }
  }
  const nodes = g.nodes.filter((n) => !hidden[n.id]).concat(Object.values(clusters));
  const map = (id) => hidden[id] || id;
  const agg = {};
  for (const e of g.edges) {
    const a = map(e.from), b = map(e.to);
    if (a === e.from && b === e.to) { agg[e.id] = { ...e, members: [e.id] }; continue; }
    const k = `${e.kind}|${a}|${b}`;
    const x = agg[k] || (agg[k] = { ...e, id: k, from: a, to: b, members: [], amount: 0, agg: true });
    x.members.push(e.id); x.amount += e.amount || 0;
    x.label = `${KIND_LABEL[e.kind]} ×${x.members.length}`;
  }
  return { nodes, edges: Object.values(agg), hidden };
}
function autoLayout(nodes) {
  const pos = {};
  const col = (t) => COLX[t] ?? 330;
  const order = { activity: [], currency: [], investment: [], goal: [] };
  const regionIdx = Object.fromEntries((M.g.regions || []).map((r, i) => [r.id, i]));
  const acts = nodes.filter((n) => n.type === 'activity').sort((a, b) => (regionIdx[a.region] ?? 9) - (regionIdx[b.region] ?? 9) || a.order - b.order);
  const claims = nodes.filter((n) => n.type === 'claim' || n.ctype === 'cluster_claim');
  let y = 40, lastR = null;
  M.bands = [];
  for (const n of acts) {
    if (n.region !== lastR) { if (lastR !== null) y += 18; M.bands.push({ id: n.region, name: n.region_name || '지역 미지정', y: y - 4 }); lastR = n.region; y += 18; }
    pos[n.id] = [col('activity'), y]; y += NH + GAP;
  }
  y += 24; M.claimY = y - 20;
  for (const n of claims) { pos[n.id] = [col('activity'), y]; y += NH + GAP; }
  y = 40;
  M.curBands = [];
  if (M.g.classified) {                               // 공용 지갑 → 지역 재료(산지 순) → 진행 지표
    const groups = [['currency', '공용 지갑(지역·액터 공유 잔고)', null]]
      .concat((M.g.regions || []).map((r) => ['material', `지역 재료 · 산지 ${r.name}`, r.id]))
      .concat([['progress', '진행 지표(성장 비용 불가)', null]]);
    for (const [k, name, reg] of groups) {
      const ns = nodes.filter((n) => n.type === 'currency' && (n.ckind || 'currency') === k && (reg == null || n.origin === reg));
      if (!ns.length) continue;
      M.curBands.push({ name, y: y - 4, kind: k }); y += 18;
      for (const n of ns) { pos[n.id] = [col('currency'), y]; y += NH + GAP; }
      y += 10;
    }
    for (const n of nodes.filter((n) => n.type === 'currency' && !pos[n.id])) { pos[n.id] = [col('currency'), y]; y += NH + GAP; }
  } else {
    for (const n of nodes.filter((n) => n.type === 'currency')) { pos[n.id] = [col('currency'), y]; y += NH + GAP; }
  }
  y += 24;
  for (const n of nodes.filter((n) => n.type === 'item')) { pos[n.id] = [col('item'), y]; y += NH + GAP; }
  y = 40;
  const axisOrder = ['weapon', 'gear', 'nodes', 'actions', 'other'];
  const invs = nodes.filter((n) => n.type === 'investment' || n.ctype === 'cluster_inv')
    .sort((a, b) => axisOrder.indexOf(a.axis || 'actions') - axisOrder.indexOf(b.axis || 'actions') || (a.order ?? 999) - (b.order ?? 999));
  let lastA = null;
  M.axisBands = [];
  for (const n of invs) {
    const ax = n.axis || 'actions';
    if (ax !== lastA) { if (lastA !== null) y += 14; M.axisBands.push({ id: ax, name: M.g.axes[ax] || ax, y: y - 4 }); lastA = ax; y += 18; }
    pos[n.id] = [col('investment'), y]; y += NH + GAP;
  }
  y = 40;
  for (const n of nodes.filter((n) => n.type === 'goal').sort((a, b) => (a.cycle || 0) - (b.cycle || 0))) { pos[n.id] = [col('goal'), y]; y += NH + 26; }
  return pos;
}

// ------------------------------------------------------------------ 선택 경로
function pathOf(sel, model) {
  const on = new Set(), soft = new Set(), nodesOn = new Set();
  if (!sel) return { on, soft, nodesOn };
  const E = M.g.edges;
  if (sel.type === 'edge') { const e = model.edges.find((x) => x.id === sel.id) || E.find((x) => x.id === sel.id); if (e) { on.add(e.id); nodesOn.add(e.from); nodesOn.add(e.to); } return { on, soft, nodesOn }; }
  const id = sel.id;
  const ids = id.startsWith('cluster:') ? new Set(model.nodes.find((n) => n.id === id)?.members || []) : new Set([id]);
  const n = M.nodes[id];
  if (n && n.type === 'goal') {                     // 목표 역추적: 필수 투자 → 선행 투자 → 비용 재화 → 공급처·아이템
    const todo = [id], seen = new Set();
    while (todo.length) {
      const x = todo.pop(); if (seen.has(x)) continue; seen.add(x); nodesOn.add(x);
      for (const e of E.filter((e) => e.to === x)) {
        on.add(e.id); nodesOn.add(e.from);
        const t = M.nodes[e.from]?.type;
        if (t === 'investment' || t === 'item' || (t === 'currency' && ['cost', 'exchange'].includes(e.kind))) todo.push(e.from);
        if (t === 'currency' && e.kind === 'cost') todo.push(e.from);
      }
    }
    return { on, soft, nodesOn };
  }
  for (const e of E) {
    if (ids.has(e.from) || ids.has(e.to)) { on.add(e.id); nodesOn.add(e.from); nodesOn.add(e.to); }
  }
  // 두 번째 단계(흐름만): 활동 → 재화 → 소비처, 투자 → 목표
  for (const e of E) {
    if (on.has(e.id)) continue;
    const viaCur = n && n.type === 'activity' && nodesOn.has(e.from) && M.nodes[e.from]?.type === 'currency' && e.kind === 'cost';
    const toGoal = nodesOn.has(e.from) && M.nodes[e.to]?.type === 'goal' && M.nodes[e.from]?.type === 'investment';
    if (viaCur || toGoal) { soft.add(e.id); nodesOn.add(e.to); }
  }
  ids.forEach((x) => nodesOn.add(x));
  return { on, soft, nodesOn };
}

// ------------------------------------------------------------------ 그리기
function renderMap() {
  if (M.view !== 'graph') return atlasRender();
  const model = visibleModel();
  const auto = autoLayout(model.nodes);
  const P = (id) => M.layout[id] || auto[id] || [330, 40];
  M.P = P;
  const path = pathOf(M.sel, model);
  // 묶음 안 노드가 경로에 있으면 묶음도 강조
  const mapId = (id) => model.hidden[id] || id;
  const lit = new Set([...path.nodesOn].map(mapId));
  const litE = new Set();
  for (const e of model.edges) if (e.members.some((m) => path.on.has(m))) litE.add(e.id);
  const softE = new Set();
  for (const e of model.edges) if (!litE.has(e.id) && e.members.some((m) => path.soft.has(m))) softE.add(e.id);
  const H = Math.max(...model.nodes.map((n) => P(n.id)[1])) + 80;
  const W = 1150;
  const any = !!M.sel;
  const edgeSvg = model.edges.map((e) => {
    const [x1, y1] = P(e.from), [x2, y2] = P(e.to);
    if (x1 == null || x2 == null) return '';
    const sx = x1 + NW, sy = y1 + NH / 2, tx = x2, ty = y2 + NH / 2;
    const back = tx <= sx;
    const dx = back ? 60 : Math.max(40, (tx - sx) / 2);
    const d = back ? `M${sx},${sy} C${sx + dx},${sy} ${tx - dx},${ty} ${tx},${ty}` : `M${sx},${sy} C${sx + dx},${sy} ${tx - dx},${ty} ${tx},${ty}`;
    const cls = ['edge', `k-${e.kind}`, e.solid ? 'solid' : 'dash', litE.has(e.id) ? 'lit' : softE.has(e.id) ? 'soft' : any ? 'dim' : '', e.status ? `st-${e.status}` : '', e.note ? 'off' : '', M.sel && M.sel.type === 'edge' && M.sel.id === e.id ? 'sel' : ''].join(' ');
    const mx = (sx + tx) / 2, my = (sy + ty) / 2;
    const showLabel = litE.has(e.id) || (!any && e.solid && (e.kind !== 'cost' || !e.agg));
    return `<g class="${cls}" data-edge="${esc(e.id)}"><path d="${d}" class="hit"/><path d="${d}" class="ln" marker-end="url(#arr)"/>${showLabel && e.label ? `<text x="${mx}" y="${my - 3}" class="elabel">${esc(e.label)}${e.status === 'changed' ? ' *' : ''}</text>` : ''}</g>`;
  }).join('');
  const nodeSvg = model.nodes.map((n) => {
    const [x, y] = P(n.id);
    const t = n.type === 'cluster' ? n.ctype : n.type;
    const cls = ['node', `t-${n.type}`, n.ckind ? `ck-${n.ckind}` : '', n.type === 'cluster' ? 'cluster' : '', lit.has(n.id) ? 'lit' : any ? 'dim' : '', M.sel && M.sel.id === n.id ? 'sel' : '', n.status === 'new' ? 'new' : '', M.connect === n.id ? 'src' : '', M.allow.includes(n.key) && n.type === 'currency' ? 'short' : ''].join(' ');
    const sub = n.type === 'cluster' ? `${n.members.length}개 · 눌러서 ${n.id === 'cluster:actions' || n.id.startsWith('cluster:actor') ? '펼치기' : '보기'}` :
      n.type === 'activity' ? `${n.kind || ''}${n.minutes ? ` · ${n.minutes.success}/${n.minutes.fail}분` : ''}${n.conds.length ? ' · ' + n.conds.join(', ') : ''}` :
      n.type === 'goal' ? `${n.deadline_text}` : n.type === 'currency' ? (n.ckind === 'material' ? `재료 · 산지 ${n.origin_name || n.origin}` : n.ckind === 'currency' ? '공용 지갑' : n.ckind === 'progress' ? '진행 지표 · 비용 불가' : n.cap ? `상한 ${n.cap}` : (n.role || '')) :
      n.type === 'investment' ? `${n.actor ? (M.base.actors?.[n.actor]?.name || n.actor) + ' · ' : ''}${n.opens_name ? n.opens_name + ' · ' : ''}${n.conds.join(', ')}` : n.type === 'claim' && n.site_name ? `현지 수령 ${n.site_name}` : (n.conds || []).join(', ');
    return `<g class="${cls}" data-node="${esc(n.id)}" transform="translate(${x},${y})" tabindex="0" role="button" aria-label="${esc(TYPE_LABEL[n.type] || '')} ${esc(n.label)}">
      <rect width="${NW}" height="${NH}" rx="${n.type === 'currency' ? 18 : 6}"/>
      <text x="10" y="16" class="nl">${esc(trunc(n.label, 22))}${n.status === 'new' ? ' ·신규' : ''}</text>
      <text x="10" y="31" class="ns">${esc(trunc(sub, 30))}</text></g>`;
  }).join('');
  const bands = (M.bands || []).map((b) => `<text x="${COLX.activity}" y="${b.y + 8}" class="band">${esc(b.name)}</text>`).join('') +
    `<text x="${COLX.activity}" y="${M.claimY + 8}" class="band">수령 보상</text>` +
    (M.axisBands || []).map((b) => `<text x="${COLX.investment}" y="${b.y + 8}" class="band">${esc(b.name)}</text>`).join('') +
    (M.curBands || []).map((b) => `<text x="${COLX.currency}" y="${b.y + 8}" class="band cb-${esc(b.kind)}">${esc(b.name)}</text>`).join('');
  const heads = [['생산 활동', COLX.activity], ['재화 재고 · 아이템', COLX.currency], ['소비 성장 콘텐츠(투자)', COLX.investment], ['성장 목표', COLX.goal]]
    .map(([t, x]) => `<text x="${x}" y="18" class="colhead">${t}</text>`).join('');
  const v = M.val || { ok: true, errors: [], warnings: [] };
  app().innerHTML = `
  <div class="maphead">
    <h1>보상·성장 지도 · 그래프로 편집</h1><button class="link" id="m-to-atlas">← 접힌 지도로</button>
    ${M.ro ? '' : `<label class="f">게임<select id="m-study">${(M.studies || []).filter((x) => x.group === 'default').map((x) => `<option value="${esc(x.id)}" ${x.id === M.sid ? 'selected' : ''}>${esc(x.label)}</option>`).join('')}</select></label>`}
    <span class="small muted">${M.ro ? `<b class="ro">읽기 전용: ${esc(M.name)}</b> <a href="#/map/${esc(M.sid)}">현재 편집으로</a>` : M.did ? `초안 「${esc(M.name)}」` : '기준안 탐색 중 · 처음 편집하면 후보 초안이 만들어집니다'}</span>
    <span class="status" id="m-status"><span class="badge ${M.saved ? 'v-pass' : 'v-hold'}" data-save="${M.saved ? 'clean' : 'dirty'}">${M.saved ? '저장됨' : '저장 안 됨(브라우저에 임시 보관)'}</span>
      <span class="badge ${v.ok ? (v.warnings.length ? 'v-hold' : 'v-pass') : 'v-fail'}" data-val="${v.ok ? 'ok' : 'err'}">${v.ok ? `검증 통과${v.warnings.length ? ` · 경고 ${v.warnings.length}` : ''}` : `검증 오류 ${v.errors.length}`}</span>
      <span class="badge v-none" id="m-changes">기준 대비 변경 ${M.changes.length}곳</span></span>
  </div>
  ${M.recovered ? `<div class="card flash" id="m-recovered">저장하지 않은 편집을 복구했습니다(${esc(M.recovered)} 브라우저 임시 보관). <button id="m-discard">저장본으로 되돌리기</button></div>` : ''}
  ${overviewHtml()}
  <div class="toolbar row" id="m-tools">
    <button id="m-add-act" ${M.ro ? 'disabled' : ''}>+ 활동</button><button id="m-add-cur" ${M.ro ? 'disabled' : ''}>+ 재화</button><button id="m-add-inv" ${M.ro ? 'disabled' : ''}>+ 성장 투자</button>
    <button id="m-connect" class="${M.connect != null ? 'primary' : ''}" ${M.ro ? 'disabled' : ''} title="시작 노드 → 끝 노드를 차례로 누르면 지급선·비용선·선행 조건선을 만듭니다">${M.connect != null ? (M.connect ? '끝 노드를 누르세요(Esc 취소)' : '시작 노드를 누르세요(Esc 취소)') : '연결 추가'}</button>
    <button id="m-undo" ${M.undo.length && !M.ro ? '' : 'disabled'}>실행 취소</button><button id="m-redo" ${M.redo.length && !M.ro ? '' : 'disabled'}>다시 실행</button>
    <button id="m-save" class="${M.saved ? '' : 'primary'}" ${M.ro ? 'disabled' : ''}>초안 저장</button>
    <span class="sep"></span>
    <button id="m-zoom-out" aria-label="축소">−</button><button id="m-zoom-in" aria-label="확대">＋</button>
    <button id="m-expand">${M.expanded.has('cluster:actions') ? '액션 습득 접기' : '액션 습득 펼치기'}</button>
    <span class="small muted">실선 = 수량이 오가는 지급·비용·환전 · 점선 = 해금·선행 투자·습득·장착 요건 · 빈 곳 더블클릭 = 노드 추가 · 노드 끌기 = 위치(결과에 영향 없음)</span>
  </div>
  <div class="mapwrap">
    <div class="mapbox" id="m-box"><svg id="m-svg" width="${W * M.zoom}" height="${H * M.zoom}" viewBox="0 0 ${W} ${H}" role="img" aria-label="재화·성장 그래프">
      <defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>
      <rect class="bg" x="0" y="0" width="${W}" height="${H}"/>${heads}${bands}<g id="m-edges">${edgeSvg}</g><g id="m-nodes">${nodeSvg}</g></svg></div>
    <aside class="inspector" id="m-insp">${inspectorHtml(model)}</aside>
  </div>
  ${validationHtml()}
  <section id="m-chart">${chartSectionHtml()}</section>`;
  bindMap(model);
  bindInspector();
  bindChart();
  saveChart();
}
const trunc = (s, n) => { s = String(s ?? ''); return s.length > n ? s.slice(0, n - 1) + '…' : s; };

function overviewHtml() {
  const g = M.g;
  const regs = (g.regions || []).map((r) => {
    const acts = g.nodes.filter((n) => n.type === 'activity' && n.region === r.id);
    const outs = {};
    for (const e of g.edges) if (e.kind === 'grant' && acts.some((a) => a.id === e.from)) outs[e.to] = (outs[e.to] || 0) + 1;
    const top = Object.entries(outs).filter(([c]) => c !== 'currency:xp').sort((a, b) => b[1] - a[1]).slice(0, 4).map(([c]) => M.nodes[c]?.label).join('·');
    return `<button class="ov" data-ov-region="${esc(r.id)}"><b>${esc(r.name)}</b><span class="small muted">활동 ${acts.length} · 주 지급 ${esc(top || '-')}</span></button>`;
  }).join('');
  const axes = Object.entries(g.axes).map(([ax, name]) => {
    const inv = g.nodes.filter((n) => n.type === 'investment' && n.axis === ax);
    if (!inv.length) return '';
    const cs = {};
    for (const e of g.edges) if (e.kind === 'cost' && inv.some((i) => i.id === e.to)) cs[e.from] = 1;
    return `<button class="ov" data-ov-axis="${esc(ax)}"><b>${esc(name)}</b><span class="small muted">투자 ${inv.length} · 비용 ${esc(Object.keys(cs).map((c) => M.nodes[c]?.label).join('·') || '-')}</span></button>`;
  }).join('');
  const ex = M.sid === 'campaign_seal' ? '' : '<div class="small" id="m-example">예제: <a href="#/map/campaign_seal">2회차 훈련 인장을 어디서 지급할까?(보상 주는 방법 비교)</a> — 맵에서 훈련 인장을 누르고 「보상 주는 방법 비교」.</div>';
  return `${ex}<div class="overview" id="m-overview"><div><span class="small muted">전체 보기 · 지역(활동)</span><div class="ovrow">${regs}</div></div><div><span class="small muted">주요 성장 축(투자)</span><div class="ovrow">${axes}</div></div></div>`;
}

function validationHtml() {
  const v = M.val; if (!v) return '';
  const items = v.errors.map((e) => ({ ...e, lvl: 'err' })).concat(v.warnings.filter((w) => !String(w.message).includes('trial_mark')).map((w) => ({ ...w, lvl: 'warn' })));
  if (!items.length) return '';
  return `<details class="card small" id="m-val" ${v.ok ? '' : 'open'}><summary>${v.ok ? '경고' : '<b class="err">검증 오류: 변경 전후 비교 전에 고치거나, 의도한 공급 부족이면 재화에서 「공급 부족 실험」을 켜세요</b>'} (${items.length})</summary><ul>${items.slice(0, 20).map((x) => `<li class="${x.lvl}">${esc(x.message)}</li>`).join('')}</ul></details>`;
}

// ------------------------------------------------------------------ 맵 상호작용
function bindMap(model) {
  const svg = $('#m-svg');
  const pt = (ev) => { const r = svg.getBoundingClientRect(); return [(ev.clientX - r.left) / M.zoom, (ev.clientY - r.top) / M.zoom]; };
  let drag = null;
  $$('#m-nodes .node').forEach((el) => {
    el.addEventListener('pointerdown', (ev) => { const id = el.dataset.node; const [x0, y0] = M.P(id); const [px, py] = pt(ev); drag = { id, el, dx: px - x0, dy: py - y0, moved: false }; el.setPointerCapture(ev.pointerId); });
    el.addEventListener('pointermove', (ev) => { if (!drag || drag.el !== el) return; const [px, py] = pt(ev); const nx = Math.round(px - drag.dx), ny = Math.round(py - drag.dy); const [ox, oy] = M.P(drag.id); if (!drag.moved && Math.abs(nx - ox) + Math.abs(ny - oy) < 4) return; drag.moved = true; M.layout[drag.id] = [nx, ny]; el.setAttribute('transform', `translate(${nx},${ny})`); });
    el.addEventListener('pointerup', async () => {
      const d = drag; drag = null; if (!d) return;
      if (d.moved) {                                   // 위치만 바뀜: 팩·결과와 무관. 초안에 위치만 저장
        if (M.did && !M.ro) { localStorage.setItem(mLsKey(), JSON.stringify({ pack: M.pack, layout: M.layout, allow: M.allow, t: new Date().toISOString() })); M.layoutDirty = true; }
        renderMap(); return;
      }
      await nodeClick(d.id, model);
    });
    el.addEventListener('keydown', async (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); await nodeClick(el.dataset.node, model); } });
  });
  $$('#m-edges .edge').forEach((el) => el.addEventListener('click', () => {
    const e = model.edges.find((x) => x.id === el.dataset.edge);
    M.sel = e && e.agg ? { type: 'node', id: e.to.startsWith('cluster:') ? e.to : e.from } : { type: 'edge', id: el.dataset.edge };
    renderMap();
  }));
  svg.querySelector('.bg').addEventListener('click', () => { if (M.connect != null) return; M.sel = null; renderMap(); });
  svg.querySelector('.bg').addEventListener('dblclick', (ev) => { if (M.ro) return; const [x, y] = pt(ev); addMenu(x, y, ev); });
  $('#m-to-atlas').onclick = () => { M.view = 'atlas'; sessionStorage.setItem('growthsim.mapview', 'atlas'); renderMap(); };
  $('#m-add-act').onclick = () => addNode('activity');
  $('#m-add-cur').onclick = () => addNode('currency');
  $('#m-add-inv').onclick = () => addNode('investment');
  $('#m-connect').onclick = () => { M.connect = M.connect != null ? null : ''; renderMap(); };
  $('#m-undo').onclick = undo; $('#m-redo').onclick = redo;
  $('#m-save').onclick = () => mSaveDraft().catch((e) => toast(e.message));
  $('#m-zoom-in').onclick = () => { M.zoom = Math.min(1.6, M.zoom + 0.15); renderMap(); };
  $('#m-zoom-out').onclick = () => { M.zoom = Math.max(0.5, M.zoom - 0.15); renderMap(); };
  $('#m-expand').onclick = () => { if (M.expanded.has('cluster:actions')) M.expanded.clear(); else M.expanded.add('cluster:actions'); renderMap(); };
  const ms = $('#m-study'); if (ms) ms.onchange = () => { location.hash = `#/map/${ms.value}`; };
  const disc = $('#m-discard'); if (disc) disc.onclick = async () => { localStorage.removeItem(mLsKey()); M.pack = null; M.sid = null; await viewMap(location.hash.split('/')[2], location.hash.split('/')[3]); };
  $$('[data-ov-region]').forEach((b) => b.onclick = () => { const first = M.g.nodes.find((n) => n.type === 'activity' && n.region === b.dataset.ovRegion); if (first) { M.sel = { type: 'node', id: first.id }; renderMap(); scrollToNode(first.id); } });
  $$('[data-ov-axis]').forEach((b) => b.onclick = () => { const ax = b.dataset.ovAxis; if (ax === 'actions') M.expanded.add('cluster:actions'); const first = M.g.nodes.find((n) => n.type === 'investment' && n.axis === ax); M.sel = { type: 'node', id: ax === 'actions' ? 'cluster:actions' : first.id }; renderMap(); scrollToNode(M.sel.id); });
  document.onkeydown = (ev) => {
    if (currentPage() !== 'map') return;                // 첫 화면(빈 주소)은 이제 흐름 편집이다
    if (ev.target.matches('input, textarea, select')) return;
    if (ev.key === 'Escape' && M.connect != null) { M.connect = null; renderMap(); }
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'z') { ev.preventDefault(); ev.shiftKey ? redo() : undo(); }
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'y') { ev.preventDefault(); redo(); }
  };
}
function scrollToNode(id) { const [x, y] = M.P(id) || [0, 0]; const box = $('#m-box'); if (box) box.scrollTo({ top: Math.max(0, y * M.zoom - 120), left: Math.max(0, x * M.zoom - 200), behavior: 'smooth' }); }

async function nodeClick(id, model) {
  if (M.connect != null && !M.ro) {
    if (!M.connect) { M.connect = id; renderMap(); return; }
    const a = M.connect; M.connect = null;
    await connect(a, id);
    return;
  }
  if (id.startsWith('cluster:')) {
    if (M.sel && M.sel.id === id) { M.expanded.add(id); if (id.startsWith('cluster:actor')) M.expanded.add('cluster:actions'); }
  }
  M.sel = { type: 'node', id };
  if (M.nodes[id]?.type === 'currency') M.chart.cur = M.nodes[id].key;
  renderMap();
}

function addMenu(x, y, ev) {
  const m = document.createElement('div');
  m.className = 'ctxmenu'; m.style.left = ev.pageX + 'px'; m.style.top = ev.pageY + 'px';
  m.innerHTML = '<button data-k="activity">+ 생산 활동</button><button data-k="currency">+ 재화</button><button data-k="investment">+ 성장 투자</button>';
  document.body.appendChild(m);
  const close = () => m.remove();
  m.querySelectorAll('button').forEach((b) => b.onclick = () => { close(); addNode(b.dataset.k, [Math.round(x), Math.round(y)]); });
  setTimeout(() => document.addEventListener('click', close, { once: true }), 0);
}

// ------------------------------------------------------------------ 노드 추가·복제
function newId(coll, prefix) { let i = 1; while (`${prefix}${i}` in M.pack[coll]) i++; return `${prefix}${i}`; }
function priorityInsert(p, iid, after) {
  for (const lst of Object.values(p.policies.investment_priority)) {
    const k = after && lst.includes(after) ? lst.indexOf(after) + 1 : lst.length;
    lst.splice(k, 0, iid);
  }
}
async function addNode(kind, at) {
  let nid;
  if (kind === 'currency' && !at?.row) {
    // 분류·산지를 먼저 받는다(지역 재료는 산지 필수, 누적 기록은 비용 연결 불가)
    return newCurrencyDialog(M.pack, (id, row) => addNode('currency', { pos: at || null, row: [id, row] }));
  }
  await edit((p) => {
    if (kind === 'activity') {
      const id = newId('contents', 'f_new_'); nid = `activity:${id}`;
      const tmpl = p.contents.f_ore || Object.values(p.contents).find((c) => c.kind === 'field');
      p.contents[id] = { name: `새 활동 ${id.slice(6)}`, kind: 'field', region: tmpl?.region || Object.keys(p.regions || {})[0], minutes: { success: 8, fail: 5 },
        unlock: clone(tmpl?.unlock || []), ...(tmpl?.opportunities ? { opportunities: clone(tmpl.opportunities) } : {}), ...(tmpl && 'interrupt' in tmpl ? { interrupt: tmpl.interrupt } : {}) };
      for (const pr of Object.values(p.profiles)) pr.success = { ...(pr.success || {}), [id]: pr.success?.f_ore ?? 0.8 };
    } else if (kind === 'currency') {
      const [id, row] = at.row; nid = `currency:${id}`;
      p.currencies[id] = row;
    } else {
      const id = newId('investments', 'inv_new_'); nid = `investment:${id}`;
      p.investments[id] = { name: `새 성장 ${id.slice(8)}`, scope: 'character', requires: [], cost: {}, effects: [] };
      priorityInsert(p, id, null);
    }
  }, `${TYPE_LABEL[kind]} 추가`);
  if (at && at.row) at = at.pos;
  if (at && nid) M.layout[nid] = at;
  M.sel = { type: 'node', id: nid };
  renderMap();
}
async function duplicate(n) {
  let nid;
  await edit((p) => {
    if (n.type === 'activity') {
      const id = newId('contents', `${n.key}_copy`); nid = `activity:${id}`;
      p.contents[id] = { ...clone(p.contents[n.key]), name: `${p.contents[n.key].name} (복제)` };
      for (const [rid, r] of Object.entries(clone(p.reward_rules))) if (r.content === n.key) p.reward_rules[rid.replace(n.key, id) === rid ? `${rid}_${id}` : rid.replace(n.key, id)] = { ...r, content: id };
      for (const pr of Object.values(p.profiles)) if (pr.success && n.key in pr.success) pr.success[id] = pr.success[n.key];
    } else if (n.type === 'investment') {
      const id = newId('investments', `${n.key}_copy`); nid = `investment:${id}`;
      p.investments[id] = { ...clone(p.investments[n.key]), name: `${p.investments[n.key].name} (복제)` };
      priorityInsert(p, id, n.key);
    } else if (n.type === 'currency') {
      const id = newId('currencies', `${n.key}_copy`); nid = `currency:${id}`;
      p.currencies[id] = { ...clone(p.currencies[n.key]), name: `${p.currencies[n.key].name} (복제)` };
    }
  }, '복제');
  if (nid) { const [x, y] = M.P(n.id); M.layout[nid] = [x + 24, y + 24]; M.sel = { type: 'node', id: nid }; renderMap(); }
}
async function deleteNode(n) {
  const r = await api('POST', '/api/graph/delete', { study: M.sid, pack: M.pack, kind: n.type, key: n.key });
  const list = r.impact.map((i) => `<li class="${i.blocking ? 'err' : ''}">${esc(i.what)}: <code>${esc(i.id)}</code>${i.detail ? ` (${esc(i.detail)})` : ''}</li>`).join('');
  const dlg = $('#entity');
  dlg.innerHTML = `<div class="dlg-in" role="dialog" aria-modal="true" aria-label="삭제 확인"><h3>${esc(TYPE_LABEL[n.type])} 「${esc(n.label)}」 삭제</h3>
    <p class="small">삭제하면 아래 참조가 함께 끊어집니다.${r.blocking.length ? ' <b class="err">빨간 항목은 성장 목표 정의를 바꿉니다. 목표는 비교 중 고정이라 변경 전후 비교가 거절됩니다.</b>' : ''}</p>
    <ul class="small" id="del-impact">${list || '<li>끊어지는 참조 없음</li>'}</ul>
    <div class="row"><button class="primary" id="del-ok">삭제</button><button id="del-cancel">취소</button></div></div>`;
  dlg.classList.add('on');
  $('#del-cancel').onclick = () => dlg.classList.remove('on');
  $('#del-ok').onclick = async () => { dlg.classList.remove('on'); await edit((p) => { Object.keys(p).forEach((k) => delete p[k]); Object.assign(p, r.pack); }, '삭제'); M.sel = null; renderMap(); };
}

// ------------------------------------------------------------------ 재료 원산지 검사(저장 전, 서버 판정)
async function originCheck(kind, cur, where) {
  if (!M.g || !M.g.classified) return true;
  const r = await api('POST', '/api/origin-check', { study: M.sid, pack: M.pack, kind, currency: cur, ...where });
  if (!r.ok) { rejectDialog(r.reason); return false; }
  M.originNote = r.reason || null;                   // 허용 사유(재료 비용선 등)는 편집 완료 알림에 붙인다
  return true;
}
function rejectDialog(reason) {
  const dlg = $('#entity');
  dlg.innerHTML = `<div class="dlg-in" role="alertdialog" aria-modal="true" aria-label="연결 거절"><h3>연결할 수 없습니다</h3>
    <p class="err" id="origin-reject">${esc(reason)}</p><p class="small muted">팩은 바뀌지 않았습니다. 재료를 다른 지역 성장의 <b>비용</b>으로 연결하는 것은 허용됩니다.</p>
    <div class="row"><button class="primary" id="rej-ok">확인</button></div></div>`;
  dlg.classList.add('on');
  M.lastReject = reason;
  $('#rej-ok').onclick = () => dlg.classList.remove('on');
}

// ------------------------------------------------------------------ 연결 추가·해제·교체
function rulesOf(p, cid, when) { return Object.entries(p.reward_rules).filter(([, r]) => r.content === cid && r.when === when && !r.sequence); }
async function connect(a, b) {
  const A = M.nodes[a], B = M.nodes[b];
  if (!A || !B) { toast('묶음은 펼친 뒤 연결하세요'); renderMap(); return; }
  const pair = `${A.type}>${B.type}`;
  const ask = (msg, def) => { const v = prompt(msg, def); if (v == null) return null; const n = Number(v); return Number.isFinite(n) && n >= 0 ? n : null; };
  let fn = null, label = '';
  if (pair === 'activity>currency' && !(await originCheck('grant', B.key, { content: A.key }))) { renderMap(); return; }
  if (pair === 'claim>currency' && !(await originCheck('grant', B.key, { claim: A.key }))) { renderMap(); return; }
  if (pair === 'currency>investment') {
    const cd = M.pack.currencies[A.key] || {};
    if (cd.kind === 'progress' || cd.spendable === false) { toast(`${A.label}은(는) 누적 기록이라 성장 비용으로 연결할 수 없어요`); renderMap(); return; }
  }
  if (pair === 'currency>investment' && !(await originCheck('cost', A.key, { investment: B.key }))) { renderMap(); return; }
  if (pair === 'activity>currency') {
    const n = ask(`${A.label} 성공마다 ${B.label} 몇 개?`, '1'); if (n == null) return renderMap();
    fn = (p) => { const r = rulesOf(p, A.key, 'success')[0]; if (r) { if (B.key in (r[1].grant || {})) throw new Error('이미 연결된 재화입니다'); r[1].grant = { ...(r[1].grant || {}), [B.key]: n }; } else p.reward_rules[`R/${A.key}/repeat`] = { content: A.key, when: 'success', grant: { [B.key]: n } }; };
    label = '지급선 추가';
  } else if (pair === 'claim>currency') {
    const n = ask(`${A.label} 수령 시 ${B.label} 몇 개?`, '1'); if (n == null) return renderMap();
    fn = (p) => { p.claims[A.key].grant = { ...(p.claims[A.key].grant || {}), [B.key]: n }; }; label = '수령 지급 추가';
  } else if (pair === 'currency>investment') {
    const n = ask(`${B.label}에 ${A.label} 비용 몇 개?`, '1'); if (n == null) return renderMap();
    fn = (p) => { if (A.key in (p.investments[B.key].cost || {})) throw new Error('이미 이 재화를 비용으로 씁니다'); p.investments[B.key].cost = { ...(p.investments[B.key].cost || {}), [A.key]: n }; }; label = '비용선 추가';
  } else if (pair === 'currency>currency') {
    const n = ask(`${A.label} 몇 개 → ${B.label} 1개 환전?`, '10'); if (n == null || n < 1) return renderMap();
    fn = (p) => { p.campaign.exchange = [...(p.campaign.exchange || []), { from: A.key, to: B.key, rate: n, keep: 0 }]; }; label = '환전선 추가';
  } else if (pair === 'investment>investment') {
    fn = (p) => { p.investments[B.key].requires = [...(p.investments[B.key].requires || []), { type: 'invested', investment: A.key }]; }; label = '선행 투자 조건 추가';
  } else if (pair === 'item>investment') {
    fn = (p) => { p.investments[B.key].requires = [...(p.investments[B.key].requires || []), { type: 'item', item: A.key }]; }; label = '아이템 요건 추가';
  } else if (pair === 'activity>investment') {
    fn = (p) => { p.investments[B.key].requires = [...(p.investments[B.key].requires || []), { type: 'cleared', content: A.key }]; }; label = '클리어 요건 추가';
  } else if (pair === 'activity>activity') {
    fn = (p) => { p.contents[B.key].unlock = [...(p.contents[B.key].unlock || []), { type: 'cleared', content: A.key }]; }; label = '해금 조건 추가';
  } else if (pair === 'item>activity') {
    fn = (p) => { p.contents[B.key].unlock = [...(p.contents[B.key].unlock || []), { type: 'item', item: A.key }]; }; label = '해금 조건 추가';
  } else if (pair === 'currency>activity') {
    const n = ask(`${A.label} 누적 몇 개부터 ${B.label} 해금?`, '10'); if (n == null) return renderMap();
    fn = (p) => { p.contents[B.key].unlock = [...(p.contents[B.key].unlock || []), { type: 'earned', currency: A.key, min: n }]; }; label = '해금 조건 추가';
  } else if (pair === 'activity>item') {
    fn = (p) => { const r = rulesOf(p, A.key, 'first_success')[0]; if (r) r[1].items = [...(r[1].items || []), B.key]; else p.reward_rules[`R/${A.key}/first`] = { content: A.key, when: 'first_success', grant: {}, items: [B.key] }; }; label = '아이템 지급 추가';
  } else {
    toast(`${TYPE_LABEL[A.type]} → ${TYPE_LABEL[B.type]} 연결은 지원하지 않습니다${B.type === 'goal' ? '(성장 목표는 비교 중 고정)' : ''}`); renderMap(); return;
  }
  try { await edit(fn, label); toast(M.originNote ? `${label} — ${M.originNote}` : label); } catch (e) { toast(e.message); renderMap(); }
  M.originNote = null;
}
function removeEdge(p, e) {
  const [, A, B] = [null, M.nodes[e.from], M.nodes[e.to]];
  if (e.kind === 'grant' && e.ref.conditional) throw new Error('공용 성장의 조건부 지급은 그 성장 노드에서 바꿉니다');
  if (e.kind === 'grant' && e.ref.rule) { const r = p.reward_rules[e.ref.rule]; delete r.grant[B.key]; if (!Object.keys(r.grant).length && !(r.items || []).length && !r.sequence) delete p.reward_rules[e.ref.rule]; }
  else if (e.kind === 'grant' && e.ref.claim) delete p.claims[e.ref.claim].grant[B.key];
  else if (e.kind === 'item_grant') { const r = p.reward_rules[e.ref.rule]; r.items = (r.items || []).filter((x) => x !== B.key); if (!Object.keys(r.grant || {}).length && !r.items.length) delete p.reward_rules[e.ref.rule]; }
  else if (e.kind === 'cost') delete p.investments[B.key].cost[A.key];
  else if (e.kind === 'exchange') { const i = Number(e.ref.path.match(/\[(\d+)\]/)[1]); p.campaign.exchange.splice(i, 1); }
  else if (e.kind === 'requires' || e.kind === 'unlock') {
    const coll = B.type === 'investment' ? p.investments[B.key] : p.contents[B.key];
    const field = B.type === 'investment' ? 'requires' : 'unlock';
    const match = (c) => (A.type === 'investment' && c.type === 'invested' && c.investment === A.key) || (A.type === 'item' && c.type === 'item' && c.item === A.key) ||
      (A.type === 'activity' && c.type === 'cleared' && c.content === A.key) || (A.type === 'currency' && ['earned', 'balance'].includes(c.type) && c.currency === A.key);
    const strip = (cs) => (cs || []).flatMap((c) => (c.type === 'any' ? (() => { const of = strip(c.of); return of.length ? [of.length > 1 ? { ...c, of } : of[0]] : []; })() : match(c) ? [] : [c]));
    coll[field] = strip(coll[field]);
  } else throw new Error('성장 목표 연결은 비교 중 고정이라 여기서 바꾸지 않습니다');
}
async function deleteEdge(e) { await edit((p) => removeEdge(p, e), '연결 해제'); M.sel = null; renderMap(); toast('연결을 해제했습니다'); }
async function retargetEdge(e, newEnd) {
  // 같은 수량으로 끝점(재화·투자)을 바꾼다: 지급선 → 다른 재화, 비용선 → 다른 재화·다른 투자, 선행선 → 다른 투자
  const N0 = M.nodes[newEnd], A0 = M.nodes[e.from];
  if (e.kind === 'grant' && N0?.type === 'currency' && !(await originCheck('grant', N0.key, A0.type === 'claim' ? { claim: A0.key } : { content: A0.key }))) { renderMap(); return; }
  if (e.kind === 'cost' && N0?.type === 'currency' && !(await originCheck('cost', N0.key, { investment: M.nodes[e.to].key }))) { renderMap(); return; }
  if (e.kind === 'cost' && N0?.type === 'investment' && !(await originCheck('cost', A0.key, { investment: N0.key }))) { renderMap(); return; }
  await edit((p) => {
    const A = M.nodes[e.from], B = M.nodes[e.to], N = M.nodes[newEnd];
    if (e.kind === 'grant' && e.ref.rule) { const r = p.reward_rules[e.ref.rule]; const n = r.grant[B.key]; delete r.grant[B.key]; r.grant[N.key] = (r.grant[N.key] || 0) + n; }
    else if (e.kind === 'grant' && e.ref.claim) { const g = p.claims[e.ref.claim].grant; const n = g[B.key]; delete g[B.key]; g[N.key] = (g[N.key] || 0) + n; }
    else if (e.kind === 'cost' && N.type === 'currency') { const c = p.investments[B.key].cost; const n = c[A.key]; delete c[A.key]; c[N.key] = (c[N.key] || 0) + n; }
    else if (e.kind === 'cost' && N.type === 'investment') { const n = p.investments[B.key].cost[A.key]; delete p.investments[B.key].cost[A.key]; p.investments[N.key].cost = { ...(p.investments[N.key].cost || {}), [A.key]: (p.investments[N.key].cost?.[A.key] || 0) + n }; }
    else if (e.kind === 'requires' && N.type === 'investment' && A.type === 'investment') { removeEdge(p, e); p.investments[B.key].requires.push({ type: 'invested', investment: N.key }); }
    else throw new Error('이 연결은 끝점을 바꿀 수 없습니다');
  }, '연결 교체');
  const ne = M.g.edges.find((x) => x.kind === e.kind && ((x.from === (e.kind === 'cost' && M.nodes[newEnd].type === 'currency' ? newEnd : e.from)) && (x.to === (e.kind === 'cost' && M.nodes[newEnd].type === 'currency' ? e.to : newEnd)) || (x.from === e.from && x.to === newEnd)));
  M.sel = ne ? { type: 'edge', id: ne.id } : null;
  renderMap(); toast(M.originNote ? `연결을 옮겼습니다 — ${M.originNote}` : '연결을 옮겼습니다'); M.originNote = null;
}

// ------------------------------------------------------------------ 속성 편집(인스펙터)
function inspectorHtml(model) {
  const s = M.sel;
  if (!s) return `<h3>노드를 고르세요</h3><p class="small muted">생산 활동·재화·성장 투자·목표를 누르면 관련 경로가 강조되고 여기서 수치를 고칩니다. 목표를 누르면 필요한 투자·재화·공급처를 역추적합니다.</p>
    <p class="small">예: <button class="link" data-pick="currency:ore">광석</button> · <button class="link" data-pick="activity:f_ore">광맥 정찰</button> · <button class="link" data-pick="investment:t1_craft">T1 무기 제작</button> · <button class="link" data-pick="goal:C2">C2 목표</button></p>`;
  if (s.type === 'edge') return edgeInspector(model.edges.find((e) => e.id === s.id) || M.g.edges.find((e) => e.id === s.id));
  if (s.id.startsWith('cluster:')) {
    const c = model.nodes.find((n) => n.id === s.id);
    if (!c) return '';
    return `<h3>${esc(c.label)}</h3><p class="small">${c.members.length}개 노드 묶음. 한 번 더 누르면 펼칩니다.</p><ul class="small">${c.members.slice(0, 30).map((m) => `<li><button class="link" data-pick="${esc(m)}">${esc(M.nodes[m].label)}</button></li>`).join('')}</ul>
      <button id="i-expand">펼치기</button>`;
  }
  const n = M.nodes[s.id]; if (!n) return '';
  const p = M.pack;
  const ro = M.ro ? 'disabled' : '';
  const head = `<div class="small muted">${esc(TYPE_LABEL[n.type])} · <code>${esc(n.key)}</code>${n.status === 'new' ? ' · <b>신규</b>' : ''}</div>`;
  const nameRow = (coll) => `<label class="f">이름<input type="text" data-set="${coll}.${esc(n.key)}.name" value="${esc(p[coll][n.key].name)}" ${ro}></label>`;
  const flows = (dir) => M.g.edges.filter((e) => (dir === 'in' ? e.to : e.from) === n.id).map((e) => `<li><button class="link" data-pick-edge="${esc(e.id)}">${dir === 'in' ? esc(M.nodes[e.from]?.label) + ' →' : '→ ' + esc(M.nodes[e.to]?.label)}</button> <span class="muted">${esc(e.label || KIND_LABEL[e.kind])}</span></li>`).join('');
  const actions = M.ro ? '' : `<div class="row">${['activity', 'investment', 'currency'].includes(n.type) ? '<button id="i-dup">복제</button>' : ''}${['activity', 'investment', 'currency', 'item'].includes(n.type) ? '<button id="i-del">삭제…</button>' : ''}</div>`;
  if (n.type === 'activity') {
    const c = p.contents[n.key];
    const rules = Object.entries(p.reward_rules).filter(([, r]) => r.content === n.key);
    return `${head}<h3>${esc(n.label)}</h3><div class="pol-slot" data-pol-slot="${esc(n.key)}"></div>${nameRow('contents')}
      <div class="row"><label class="f">성공 분<input type="number" min="1" data-set="contents.${esc(n.key)}.minutes.success" value="${c.minutes?.success ?? ''}" ${ro}></label><label class="f">실패 분<input type="number" min="1" data-set="contents.${esc(n.key)}.minutes.fail" value="${c.minutes?.fail ?? ''}" ${ro}></label>
      <label class="f">지역<select data-set="contents.${esc(n.key)}.region" ${ro}>${Object.entries(p.regions || {}).map(([r, d]) => `<option value="${esc(r)}" ${r === c.region ? 'selected' : ''}>${esc(d.name)}</option>`).join('')}</select></label></div>
      <div class="row">${Object.entries(p.profiles).map(([pr, d]) => `<label class="f">성공률 ${esc(d.name || pr)}<input type="number" step="0.01" min="0" max="1" data-set="profiles.${esc(pr)}.success.${esc(n.key)}" value="${d.success?.[n.key] ?? ''}" ${ro}></label>`).join('')}</div>
      <h4>지급(재화·수량·조건)</h4>${rules.length ? rules.map(([rid, r]) => ruleEditor(rid, r, ro)).join('') : '<p class="small muted">지급 규칙 없음. 「연결 추가」로 이 활동 → 재화를 이으면 성공마다 지급 규칙이 생깁니다.</p>'}
      <h4>선택 가능 조건(해금)</h4>${condEditorM(`contents.${n.key}.unlock`, c.unlock || [], ro)}
      <p class="small muted">조건을 모두 채우면 선택 가능합니다. AI는 부족한 재화를 주는 활동을 고릅니다(목표 지향).</p>${actions}`;
  }
  if (n.type === 'claim') {
    const c = p.claims[n.key];
    return `${head}<h3>${esc(n.label)}</h3><div class="small">조건: ${esc(n.conds.join(', ') || '없음')} · 한도 ${esc(c.limit || '')}</div>
      <h4>지급</h4>${grantTable(`claims.${n.key}.grant`, c.grant || {}, ro)}`;
  }
  if (n.type === 'currency') {
    const caps = p.campaign?.inventory_caps || {};
    return `${head}<h3>${esc(n.label)}</h3>${resourceHtml(n)}${nameRow('currencies')}
      <label class="f">재고 상한(재고 상한 옵션일 때)<input type="number" min="0" data-set="campaign.inventory_caps.${esc(n.key)}" value="${caps[n.key] ?? ''}" ${ro}></label>
      <div><label class="small"><input type="checkbox" id="i-short" ${M.allow.includes(n.key) ? 'checked' : ''} ${ro}> 공급 부족 실험: 공급처가 없어도 실행(유일 공급처를 일부러 뺄 때)</label></div>
      <h4>공급처</h4><ul class="small">${flows('in') || '<li>없음</li>'}</ul><h4>사용처·조건</h4><ul class="small">${flows('out') || '<li>없음</li>'}</ul>
      <h4>관련 해금·요건</h4><ul class="small" id="i-reqs">${curReqs(n)}</ul>
      <div class="row"><button class="primary" id="i-payout" title="지금 설정을 기준안으로 고정하고 지급처·지급 시점을 바꾼 후보를 비교합니다">보상 주는 방법 비교</button><a class="small" href="#/payout/list/${esc(M.sid)}/${esc(n.key)}">이 재화의 비교 기록</a></div>${actions}
      <p class="small muted">아래 그래프의 재화가 이 재화로 바뀝니다.</p>`;
  }
  if (n.type === 'item') return `${head}<h3>${esc(n.label)}</h3><h4>얻는 곳</h4><ul class="small">${flows('in') || '<li>없음</li>'}</ul><h4>요구하는 곳</h4><ul class="small">${flows('out') || '<li>없음</li>'}</ul>${actions}`;
  if (n.type === 'investment') {
    const v = p.investments[n.key];
    const actors = Object.entries(p.actors || {});
    const prio = p.policies.investment_priority;
    return `${head}<h3>${esc(n.label)}</h3>${nameRow('investments')}
      <h4>재화별 비용</h4>${grantTable(`investments.${n.key}.cost`, v.cost || {}, ro)}
      <h4>선행 요건</h4>${condEditorM(`investments.${n.key}.requires`, v.requires || [], ro)}
      <h4>누가 지출하나</h4><div class="row"><label class="f">범위<select data-set="investments.${esc(n.key)}.scope" ${ro}><option value="character" ${v.scope === 'character' ? 'selected' : ''}>캐릭터(조작 액터)</option><option value="account" ${v.scope === 'account' ? 'selected' : ''}>계정(모든 액터)</option></select></label>
        <label class="f">대상 액터<select data-set="investments.${esc(n.key)}.actor" ${ro}><option value="">조작 중인 액터</option>${actors.map(([a, d]) => `<option value="${esc(a)}" ${a === v.actor ? 'selected' : ''}>${esc(d.name)}</option>`).join('')}</select></label></div>
      <div class="small">우선순위(정책별 순번, 작을수록 먼저 지출): ${Object.entries(prio).map(([k, lst]) => `<label class="f">${esc(k)}<input type="number" min="1" max="${lst.length}" data-prio="${esc(k)}" value="${lst.indexOf(n.key) + 1}" ${ro}> / ${lst.length}</label>`).join(' ')}</div>
      <p class="small muted">실행 정책 기본값: ${esc(p.policies.defaults.priority)} 우선순위 · ${esc(p.policies.defaults.timing)} 투자. 목록에 있는 투자는 선행 요건을 채우고 비용이 모이면 그 순서로 삽니다.</p>
      <h4>효과</h4><div class="small">${(v.effects || []).length ? esc(JSON.stringify(v.effects)) : '효과 없음(재화 소비처로만 동작)'}${v.teaches?.length ? ` · 습득: ${esc(v.teaches.join(', '))}` : ''}</div>
      <h4>연결</h4><ul class="small">${flows('in')}${flows('out')}</ul>${actions}`;
  }
  if (n.type === 'goal') {
    const gd = p.goals[n.key];
    const chain = pathOf({ type: 'node', id: n.id }, model).nodesOn;
    const invs = [...chain].filter((x) => M.nodes[x]?.type === 'investment'), curs = [...chain].filter((x) => M.nodes[x]?.type === 'currency');
    return `${head}<h3>${esc(n.label)}</h3><div class="small">${gd.cycle ? `${gd.cycle}회차 · ` : ''}기한 ${esc(n.deadline_text)} · 평가 액터 ${esc(p.actors?.[gd.actor]?.name || gd.actor || '주 액터')}</div>
      <div class="small">조건: ${esc(n.conds.join(' AND ') || '필수 투자 완료')}</div>
      <h4>역추적</h4><div class="small"><b>필요 투자</b> ${invs.map((x) => `<button class="link" data-pick="${esc(x)}">${esc(M.nodes[x].label)}</button>`).join(' · ') || '-'}</div>
      <div class="small"><b>재화</b> ${curs.map((x) => `<button class="link" data-pick="${esc(x)}">${esc(M.nodes[x].label)}</button>`).join(' · ') || '-'}</div>
      <div class="small"><b>공급처</b> ${[...chain].filter((x) => ['activity', 'claim'].includes(M.nodes[x]?.type)).map((x) => esc(M.nodes[x].label)).join(' · ') || '-'}</div>
      <p class="small muted">성장 목표(필수 투자·조건·기한)는 비교 중 고정이라 이 화면에서 바꾸지 않습니다.</p>`;
  }
  return head;
}
function regionOfNode(x) {
  if (!x) return null;
  if (x.type === 'activity') return x.region;
  if (x.type === 'claim') return x.site_region || null;
  return null;
}
function resourceHtml(n) {
  // 원정 팩: 공용 지갑과 지역 재료를 나눠 보인다. 재료 = 산지·지급 활동·소비 성장, 재화 = 지역별 지급처·공통 잔고.
  if (!n.ckind) return '';
  const E = M.g.edges, rn = Object.fromEntries((M.g.regions || []).map((r) => [r.id, r.name]));
  const ins = E.filter((e) => e.to === n.id && e.kind === 'grant'), outs = E.filter((e) => e.from === n.id && e.kind === 'cost');
  const li = (e, dir) => { const x = M.nodes[dir === 'in' ? e.from : e.to]; return `<li><button class="link" data-pick="${esc(x.id)}">${esc(x.label)}</button> <span class="muted">${esc(e.label || '')}</span></li>`; };
  if (n.ckind === 'progress') return `<div class="rescard ck-progress" id="i-res"><b>진행 지표</b> — 누적 진행 판정(해금·보급 단계)에만 씁니다. 성장 비용으로 연결할 수 없습니다.</div>`;
  if (n.ckind === 'material') {
    const byInv = outs.map((e) => { const x = M.nodes[e.to]; const other = x.opens_region && x.opens_region !== n.origin; return `<li><button class="link" data-pick="${esc(x.id)}">${esc(x.label)}</button> <span class="muted">${esc(e.label)}${x.opens_name ? ` · ${esc(x.opens_name)}에서 열림` : ''}</span>${other ? ' <span class="badge v-none">다른 지역 성장</span>' : ''}</li>`; }).join('');
    return `<div class="rescard ck-material" id="i-res"><b>지역 재료</b> · 산지 <b>${esc(n.origin_name || n.origin)}</b>
      <div class="small">산지 활동·현지 수령에서만 얻습니다. 어느 지역 성장의 비용으로도 쓸 수 있고, 부족하면 산지를 다시 찾아갑니다.</div>
      <h4>지급 활동(산지 ${esc(n.origin_name || '')})</h4><ul class="small" id="i-res-in">${ins.map((e) => li(e, 'in')).join('') || '<li>없음</li>'}</ul>
      <h4>소비 성장</h4><ul class="small" id="i-res-out">${byInv || '<li>없음</li>'}</ul>
      <div class="small muted">아래 「원정 진단」에서 산지(${esc(n.origin_name || '')}) 재방문 횟수와 실제 플레이 분을 봅니다.</div></div>`;
  }
  const by = {};
  for (const e of ins) { const r = regionOfNode(M.nodes[e.from]); (by[r || '-'] = by[r || '-'] || []).push(e); }
  const regs = Object.entries(by).sort((a, b) => String(a[0]).localeCompare(String(b[0])))
    .map(([r, es]) => `<li><b>${esc(r === '-' ? '지역 무관(레벨·보급 수령)' : rn[r] || r)}</b><ul>${es.map((e) => li(e, 'in')).join('')}</ul></li>`).join('');
  return `<div class="rescard ck-currency" id="i-res"><b>공용 지갑</b> — 한 계정 잔고를 모든 지역·액터가 함께 씁니다.
    <h4>지역별 지급처(${Object.keys(by).length}곳)</h4><ul class="small" id="i-res-in">${regs || '<li>없음</li>'}</ul>
    <h4>사용처</h4><ul class="small" id="i-res-out">${outs.map((e) => li(e, 'out')).join('') || '<li>없음</li>'}</ul>
    <div class="small muted">아래 시간 그래프의 잔고가 모든 지역·액터 공통 잔고입니다.</div></div>`;
}
function curReqs(n) {
  // 이 재화의 공급처가 열리는 조건, 사용처가 함께 요구하는 다른 재화·아이템·선행 투자
  const E = M.g.edges, out = [];
  for (const e of E.filter((x) => x.to === n.id && x.kind === 'grant')) {
    const a = M.nodes[e.from]; if (a && (a.conds || []).length) out.push(`<li>공급 ${esc(a.label)}: ${esc(a.conds.join(', '))}</li>`);
  }
  for (const e of E.filter((x) => x.from === n.id && x.kind === 'cost')) {
    const inv = M.nodes[e.to];
    const other = E.filter((x) => x.to === e.to && x.from !== n.id).map((x) => `${M.nodes[x.from]?.label} ${x.label || ''}`.trim());
    if (other.length) out.push(`<li>사용 ${esc(inv.label)}: ${esc(other.join(', '))}</li>`);
  }
  return out.join('') || '<li>없음</li>';
}
function ruleEditor(rid, r, ro) {
  return `<div class="rule"><div class="small"><code>${esc(rid)}</code> <select data-set="reward_rules.${esc(rid)}.when" ${ro || r.sequence ? 'disabled' : ''}>${['success', 'first_success', 'cycle_first_success'].map((w) => `<option value="${w}" ${w === r.when ? 'selected' : ''}>${esc(WHEN_LABEL[w] || w)}</option>`).join('')}${['success', 'first_success', 'cycle_first_success'].includes(r.when) ? '' : `<option selected>${esc(r.when)}</option>`}</select></div>
    ${r.sequence ? '<div class="small muted">순서별 지급(읽기 전용)</div>' : grantTable(`reward_rules.${rid}.grant`, r.grant || {}, ro)}${(r.items || []).length ? `<div class="small">아이템: ${esc(r.items.join(', '))}</div>` : ''}${(r.requires || []).length ? `<div class="small">조건: ${esc(JSON.stringify(r.requires))}</div>` : ''}</div>`;
}
function grantTable(path, g, ro) {
  const curs = M.pack.currencies;
  return `<table class="mini" data-gt="${esc(path)}"><tbody>${Object.entries(g).map(([c, n]) => `<tr><td>${esc(curs[c]?.name || c)} <code class="small">${esc(c)}</code></td><td><input type="number" min="0" data-set="${esc(path)}.${esc(c)}" value="${n}" ${ro} aria-label="${esc(curs[c]?.name || c)} 수량"></td><td>${ro ? '' : `<button class="link" data-del-key="${esc(path)}" data-key="${esc(c)}" aria-label="${esc(c)} 빼기">×</button>`}</td></tr>`).join('')}
    ${ro ? '' : `<tr><td><select data-add-cur="${esc(path)}"><option value="">+ 재화 추가</option>${Object.entries(curs).filter(([c]) => !(c in g)).map(([c, d]) => `<option value="${esc(c)}">${esc(d.name)}</option>`).join('')}</select></td><td colspan="2"></td></tr>`}</tbody></table>`;
}
function condEditorM(path, conds, ro) {
  const p = M.pack;
  const opt = (coll, sel) => Object.entries(p[coll] || {}).map(([k, d]) => `<option value="${esc(k)}" ${k === sel ? 'selected' : ''}>${esc(d.name || k)}</option>`).join('');
  return `<ul class="conds" data-cond="${esc(path)}">${conds.map((c, i) => `<li>${esc(descCond(c))} ${ro ? '' : `<button class="link" data-del-cond="${esc(path)}" data-i="${i}" aria-label="조건 빼기">×</button>`}</li>`).join('') || '<li class="muted">조건 없음(항상)</li>'}</ul>
    ${ro ? '' : `<div class="row small"><select data-newcond-type="${esc(path)}">${Object.entries(M_COND_TYPES).map(([t, l]) => `<option value="${t}">${l}</option>`).join('')}</select>
      <select data-newcond-ref="${esc(path)}"><optgroup label="콘텐츠">${opt('contents')}</optgroup><optgroup label="투자">${opt('investments')}</optgroup><optgroup label="아이템">${opt('items')}</optgroup><optgroup label="재화">${opt('currencies')}</optgroup></select>
      <input type="number" min="0" value="2" data-newcond-min="${esc(path)}" aria-label="최소값"><button data-addcond="${esc(path)}">+ 조건</button></div>`}`;
}
function descCond(c) {
  const p = M.pack; const nm = (coll, k) => p[coll]?.[k]?.name || k;
  if (c.type === 'cleared') return `${nm('contents', c.content)} 클리어`;
  if (c.type === 'invested') return `선행 투자: ${nm('investments', c.investment)}`;
  if (c.type === 'item') return `아이템: ${nm('items', c.item)}`;
  if (c.type === 'cycle') return `${c.min}회차 이상`;
  if (c.type === 'level') return `레벨 ${c.min} 이상`;
  if (c.type === 'earned' || c.type === 'balance') return `${nm('currencies', c.currency)} ${c.type === 'earned' ? '누적' : '보유'} ${c.min}`;
  if (c.type === 'any') return `(${c.of.map(descCond).join(' 또는 ')})`;
  if (c.type === 'milestone') return `이정표 ${c.milestone}`;
  return JSON.stringify(c);
}
function edgeInspector(e) {
  if (!e) return '';
  const A = M.nodes[e.from], B = M.nodes[e.to];
  const ro = M.ro ? 'disabled' : '';
  let amount = '', retarget = '';
  if (e.kind === 'grant' && e.ref.rule && !e.ref.sequence) amount = `<label class="f">성공당 수량<input type="number" min="0" data-set="reward_rules.${esc(e.ref.rule)}.grant.${esc(B.key)}" value="${e.amount}" ${ro}></label>`;
  if (e.kind === 'grant' && e.ref.claim) amount = `<label class="f">수령 수량<input type="number" min="0" data-set="claims.${esc(e.ref.claim)}.grant.${esc(B.key)}" value="${e.amount}" ${ro}></label>`;
  if (e.kind === 'cost') amount = `<label class="f">비용<input type="number" min="0" data-set="investments.${esc(B.key)}.cost.${esc(A.key)}" value="${e.amount}" ${ro}></label>`;
  const curOpts = (except) => Object.entries(M.pack.currencies).filter(([c]) => c !== except).map(([c, d]) => `<option value="currency:${esc(c)}">${esc(d.name)}</option>`).join('');
  const invOpts = (except) => Object.entries(M.pack.investments).filter(([i]) => i !== except).map(([i, d]) => `<option value="investment:${esc(i)}">${esc(d.name)}</option>`).join('');
  if (!M.ro && e.kind === 'grant') retarget = `<label class="f">다른 재화로 옮기기<select id="i-retarget"><option value="">-</option>${curOpts(B.key)}</select></label>`;
  if (!M.ro && e.kind === 'cost') retarget = `<label class="f">비용 재화 바꾸기<select id="i-retarget"><option value="">-</option>${curOpts(A.key)}</select></label><label class="f">다른 투자로 옮기기<select id="i-retarget2"><option value="">-</option>${invOpts(B.key)}</select></label>`;
  if (!M.ro && e.kind === 'requires' && A.type === 'investment') retarget = `<label class="f">선행 투자 바꾸기<select id="i-retarget2"><option value="">-</option>${invOpts(B.key)}</select></label>`;
  return `<div class="small muted">연결 · ${esc(KIND_LABEL[e.kind])} · ${e.solid ? '실선(수량)' : '점선(조건)'}</div>
    <h3><button class="link" data-pick="${esc(A.id)}">${esc(A.label)}</button> → <button class="link" data-pick="${esc(B.id)}">${esc(B.label)}</button></h3>
    <div class="small">${esc(e.label || '')}${e.ref.rule ? ` · 지급 규칙 <code>${esc(e.ref.rule)}</code>` : ''}${e.note ? ` · ${esc(e.note)}` : ''}</div>
    <div class="small muted">팩 위치: <code>${esc(e.ref.path || '')}</code></div>
    ${e.ref.conditional ? `<p class="small">공용 성장 「${esc(M.nodes['investment:' + e.ref.investment]?.label || e.ref.investment)}」을 보유한 동안의 조건부 지급입니다(읽기 전용).</p>` : ''}
    ${amount}${retarget}
    ${M.ro || ['goal_req', 'goal_cond'].includes(e.kind) ? (['goal_req', 'goal_cond'].includes(e.kind) ? '<p class="small muted">목표 요건은 비교 중 고정입니다.</p>' : '') : '<div class="row"><button id="i-del-edge">연결 해제</button></div>'}`;
}

function setPath(p, path, value) {
  const ks = path.split('.');
  // reward_rules 키에는 점이 없고 '/'만 있다. 재화·투자 ID에는 점이 있을 수 있어 알려진 컬렉션 깊이로 나눈다
  const fixed = joinKeys(ks);
  let o = p;
  for (let i = 0; i < fixed.length - 1; i++) { if (o[fixed[i]] == null) o[fixed[i]] = {}; o = o[fixed[i]]; }
  const last = fixed[fixed.length - 1];
  if (value === undefined) delete o[last]; else o[last] = value;
}
function joinKeys(ks) {
  // 컬렉션.ID.필드... 형식. ID(투자·액션 ID)에 점이 들어 있으면 팩에 있는 가장 긴 ID로 합친다
  const p = M.pack; const out = [ks[0]];
  let i = 1;
  const coll = p[ks[0]];
  if (coll && typeof coll === 'object' && !Array.isArray(coll) && ks.length > 1) {
    let best = 1;
    for (let j = ks.length; j > 1; j--) { if (ks.slice(1, j).join('.') in coll) { best = j; break; } }
    out.push(ks.slice(1, best).join('.')); i = best;
    if (ks[0] === 'profiles' && ks[i] === 'success') { out.push('success', ks.slice(i + 1).join('.')); return out; }
    if (['investments', 'reward_rules', 'claims'].includes(ks[0]) && ['cost', 'grant'].includes(ks[i])) { out.push(ks[i], ks.slice(i + 1).join('.')); return out; }
    if (ks[0] === 'campaign' && ks[1] === 'inventory_caps') return ['campaign', 'inventory_caps', ks.slice(2).join('.')];
  }
  return out.concat(ks.slice(i));
}
function bindInspector() {
  $$('#m-insp [data-pol-slot]').forEach((el) => polMount(el, polMapOpts(el.dataset.polSlot)));
  $$('[data-pick]').forEach((b) => b.onclick = () => { M.sel = { type: 'node', id: b.dataset.pick }; const n = M.nodes[b.dataset.pick]; if (n && n.type === 'currency') M.chart.cur = n.key; if (n?.type === 'investment' && n.axis === 'actions') { M.expanded.add('cluster:actions'); M.expanded.add(`cluster:${n.sub}`); } renderMap(); scrollToNode(b.dataset.pick); });
  $$('[data-pick-edge]').forEach((b) => b.onclick = () => { M.sel = { type: 'edge', id: b.dataset.pickEdge }; renderMap(); });
  const ex = $('#i-expand'); if (ex) ex.onclick = () => { M.expanded.add(M.sel.id); if (M.sel.id.startsWith('cluster:actor')) M.expanded.add('cluster:actions'); renderMap(); };
  if (M.ro) return;
  $$('#m-insp [data-set]').forEach((el) => el.onchange = async () => {
    const path = el.dataset.set;
    let v = el.type === 'number' ? (el.value === '' ? undefined : Number(el.value)) : el.value;
    if (path.endsWith('.actor') && v === '') v = undefined;
    if (el.type === 'number' && v !== undefined && (!Number.isFinite(v) || v < 0)) { toast('0 이상의 숫자를 넣으세요'); return; }
    await edit((p) => setPath(p, path, v), '수치 수정');
  });
  $$('#m-insp [data-del-key]').forEach((b) => b.onclick = async () => { await edit((p) => setPath(p, `${b.dataset.delKey}.${b.dataset.key}`, undefined), '항목 빼기'); });
  $$('#m-insp [data-add-cur]').forEach((s) => s.onchange = async () => {
    if (!s.value) return;
    const path = s.dataset.addCur, cur = s.value;
    const m = path.match(/^reward_rules\.(.+)\.grant$/), mc = path.match(/^claims\.(.+)\.grant$/), mi = path.match(/^investments\.(.+)\.cost$/);
    const where = m ? ['grant', { content: M.pack.reward_rules[m[1]]?.content }] : mc ? ['grant', { claim: mc[1] }] : mi ? ['cost', { investment: mi[1] }] : null;
    if (where && !(await originCheck(where[0], cur, where[1]))) { s.value = ''; return; }
    await edit((p) => setPath(p, `${path}.${cur}`, 1), '재화 추가');
    if (M.originNote) { toast(M.originNote); M.originNote = null; }
  });
  $$('#m-insp [data-prio]').forEach((el) => el.onchange = async () => {
    const lst = M.pack.policies.investment_priority[el.dataset.prio]; const k = Math.max(1, Math.min(lst.length, Number(el.value) || 1));
    await edit((p) => { const l = p.policies.investment_priority[el.dataset.prio]; const id = M.nodes[M.sel.id].key; l.splice(l.indexOf(id), 1); l.splice(k - 1, 0, id); }, '우선순위 변경');
  });
  $$('#m-insp [data-del-cond]').forEach((b) => b.onclick = async () => { await edit((p) => { const arr = getPath(p, b.dataset.delCond); arr.splice(Number(b.dataset.i), 1); }, '조건 빼기'); });
  $$('#m-insp [data-addcond]').forEach((b) => b.onclick = async () => {
    const path = b.dataset.addcond; const t = $(`[data-newcond-type="${path}"]`).value; const ref = $(`[data-newcond-ref="${path}"]`).value; const mn = Number($(`[data-newcond-min="${path}"]`).value);
    const c = t === 'cleared' ? { type: t, content: ref } : t === 'invested' ? { type: t, investment: ref } : t === 'item' ? { type: t, item: ref } : ['earned', 'balance'].includes(t) ? { type: t, currency: ref, min: mn } : { type: t, min: mn };
    const okRef = { cleared: 'contents', invested: 'investments', item: 'items', earned: 'currencies', balance: 'currencies' }[t];
    if (okRef && !(ref in (M.pack[okRef] || {}))) { toast(`${M_COND_TYPES[t]}: 목록에서 ${okRef === 'contents' ? '콘텐츠' : okRef === 'investments' ? '투자' : okRef === 'items' ? '아이템' : '재화'}를 고르세요`); return; }
    await edit((p) => { const arr = getPath(p, path) || []; arr.push(c); setPath(p, path, arr); }, '조건 추가');
  });
  const sh = $('#i-short'); if (sh) sh.onchange = async () => { const k = M.nodes[M.sel.id].key; await edit(() => { M.allow = sh.checked ? [...new Set([...M.allow, k])] : M.allow.filter((x) => x !== k); }, '공급 부족 실험'); };
  const pb = $('#i-payout'); if (pb) pb.onclick = () => startPayout(M.nodes[M.sel.id].key).catch((e) => toast(e.message));
  const dup = $('#i-dup'); if (dup) dup.onclick = () => duplicate(M.nodes[M.sel.id]);
  const del = $('#i-del'); if (del) del.onclick = () => deleteNode(M.nodes[M.sel.id]).catch((e) => toast(e.message));
  const de = $('#i-del-edge'); if (de) de.onclick = () => deleteEdge(M.g.edges.find((e) => e.id === M.sel.id)).catch((e) => toast(e.message));
  const rt = $('#i-retarget'); if (rt) rt.onchange = () => rt.value && retargetEdge(M.g.edges.find((e) => e.id === M.sel.id), rt.value).catch((e) => toast(e.message));
  const rt2 = $('#i-retarget2'); if (rt2) rt2.onchange = () => rt2.value && retargetEdge(M.g.edges.find((e) => e.id === M.sel.id), rt2.value).catch((e) => toast(e.message));
}
function getPath(p, path) { return joinKeys(path.split('.')).reduce((o, k) => (o == null ? o : o[k]), p); }

// ------------------------------------------------------------------ 변경 전후 비교·시계열
async function loadQuickRuns() {
  const all = await api('GET', '/api/runs');
  M.runs = all.filter((r) => r.quick && r.study === M.sid && (!M.did || r.quick.draft === M.did)).sort((a, b) => (a.created < b.created ? 1 : -1));
  const last = M.runs.find((r) => r.status === 'done') || M.runs[0];
  if (last && (!M.q || M.q.rid !== `run:${last.id}`)) { M.q = { rid: `run:${last.id}`, status: last.status, sha: last.quick.pack_sha, created: last.created }; if (last.status === 'done') await loadSeries(); else pollQuick(last.id); }
  else if (!last && !M.ro && (!M.q || M.q.example)) {        // 변경 전후 비교 전: 저장된 대표 결과(있으면)를 먼저 보여 준다
    const st = (M.studies || []).find((x) => x.id === M.sid);
    if (st && st.example) { M.q = { rid: `example:${M.sid}`, status: 'done', example: true }; try { await loadSeries(); } catch (e) { M.q = null; M.S = null; } }
    else { M.q = null; M.S = null; }
  }
}
async function quickCompare() {
  if (M.busy) return;
  if (M.val && !M.val.ok) { toast('검증 오류를 먼저 고치세요(의도한 공급 부족이면 재화에서 「공급 부족 실험」)'); return; }
  M.busy = true; renderChartOnly();
  try {
    if (!M.did || !M.saved) await mSaveDraft();
    const qc = qCohort();
    const cohorts = qc !== 'all' ? [qc] : null;
    if (qc !== 'all') M.chart.cohort = qc;            // 그래프도 같은 결과를 볼 플레이어로
    const st = await api('POST', '/api/quick', { study: M.sid, pack: M.pack, draft: M.did, runs: M.chart.qRuns || 60, seeds: [Number(M.chart.qSeed || 1)], cohorts, allow_unsupplied: M.allow });
    M.q = { ...(M.q || {}), next: st.id, status: 'queued' };
    pollQuick(st.id);
  } catch (e) { M.busy = false; toast(e.message); renderChartOnly(); }
}
function pollQuick(id) {
  clearTimeout(M.qTimer);
  M.qTimer = setTimeout(async () => {
    if (!location.hash.startsWith('#/map') && location.hash) return;
    const st = await api('GET', `/api/runs/${id}`);
    if (st.status === 'done') { M.q = { rid: `run:${id}`, status: 'done', sha: st.quick?.pack_sha, created: st.created }; await loadSeries(); await loadQuickRuns(); M.busy = false; renderChartOnly(); toast('변경 전후 비교 완료: 선택한 노드·시간 범위 그대로 갱신했습니다'); }
    else if (st.status === 'failed') { M.busy = false; M.qErr = st.error; renderChartOnly(); toast('변경 전후 비교 실패'); }
    else { M.qStatus = `${RUN_STATUS[st.status]}${st.queue ? '' : ''}`; renderChartOnly(); pollQuick(id); }
  }, 1000);
}
async function loadSeries() {
  // 고른 모드·결과를 볼 플레이어를 우선하고, 그 실행에 없으면 서버가 정한다(활동이 그대로면 동일 활동 재생, 바뀌었으면 연결)
  if (!M.q || M.q.status !== 'done') return;
  const S = await api('GET', `/api/results/${M.q.rid}/series?mode=${encodeURIComponent(M.chart.modeUser || 'auto')}&cohort=${encodeURIComponent(M.chart.cohort || '')}`);
  S.rid = M.q.rid; M.S = S; M.chart.mode = S.mode; M.chart.cohort = S.cohort;
}
function qCohort() {
  // 변경 전후 비교 결과를 볼 플레이어: 고른 값 → (원정 팩) 그래프 결과를 볼 플레이어 또는 첫 플레이어 묶음 → 전체
  if (M.chart.qCohort) return M.chart.qCohort;
  const st = (M.studies || []).find((x) => x.id === M.sid);
  return M.g && M.g.classified && st ? (st.cohorts.includes(M.chart.cohort) ? M.chart.cohort : st.cohorts[0]) : 'all';
}
function renderChartOnly() { const el = $('#m-chart'); if (el) { el.innerHTML = chartSectionHtml(); bindChart(); saveChart(); } }

function selectedContribution(cur) {
  // 선택 노드가 이 재화에 주는(또는 쓰는) 출처 ID 목록
  const s = M.sel; if (!s || s.type !== 'node') return { src: [], snk: [] };
  const n = M.nodes[s.id]; if (!n) return { src: [], snk: [] };
  if (n.type === 'activity') return { src: Object.entries(M.pack.reward_rules).filter(([, r]) => r.content === n.key).map(([k]) => k), snk: [] };
  if (n.type === 'claim') return { src: [n.key], snk: [] };
  if (n.type === 'investment') return { src: [], snk: [n.key] };
  return { src: [], snk: [] };
}

// 플레이 실험 결과가 지금 편집보다 오래됐는가(변경 전후 비교는 그 시점 팩 해시, 저장된 대표 결과는 원본 기준)
function mStale() { return !!(M.q && !M.ro && ((M.q.sha && M.sha && M.q.sha !== M.sha) || (M.q.example && M.changes.length))); }
function chartSectionHtml() {
  const S = M.S, c = M.chart;
  const stale = mStale();
  const curName = (M.pack.currencies[c.cur] || M.base.currencies[c.cur] || {}).name || c.cur;
  const runInfo = M.q ? (M.q.example ? '<b id="q-example">저장된 대표 결과</b>(변경 전후 비교 전) — 아래 「비교할 변경안」에서 비교안을 골라요' : `${M.q.status === 'done' ? '최근 변경 전후 비교' : RUN_STATUS[M.q.status] || ''} <code>${esc((M.q.rid || '').replace('run:', ''))}</code>${M.q.created ? ` · ${esc(M.q.created)}` : ''}`) : '변경 전후 비교 결과 없음';
  const curOpts = Object.entries({ ...M.base.currencies, ...M.pack.currencies }).map(([k, d]) => `<option value="${esc(k)}" ${k === c.cur ? 'selected' : ''}>${esc(d.name)}</option>`).join('');
  const cohortOpts = S ? S.cohorts.map((co) => `<option value="${esc(co)}" ${co === c.cohort ? 'selected' : ''}>${esc(S.cohort_labels[co] || co)}</option>`).join('') : '';
  const [bk, ck, cands] = S ? ckeys(S) : [];
  const cyc = S && (S.series[ck] || S.series[bk]) ? Object.keys((S.series[ck] || S.series[bk]).cyc || {}) : [];
  const head = `<div class="row chartbar">
    <h2>시간에 따른 재화 흐름: ${esc(curName)}</h2>
    <label class="f">재화<select id="c-cur">${curOpts}</select></label>
    ${S ? `<label class="f">결과를 볼 플레이어<select id="c-cohort">${cohortOpts}</select></label>
    ${cands.length > 1 ? `<label class="f">비교할 변경안<select id="c-cand">${cands.map((k) => `<option value="${esc(k)}" ${k === ck ? 'selected' : ''}>${esc(S.labels[k] || k)}</option>`).join('')}</select></label>` : ''}
    <label class="f">모드<select id="c-mode">${S.modes.map((m) => `<option value="${m}" ${m === S.mode ? 'selected' : ''}>${MODE_LABEL[m]}${(S.experiment_type === 'linked_unlock' ? m === 'linked' : m === 'fixed_activity') ? ' · 주 판정' : ''}</option>`).join('')}</select></label>
    <label class="f">시간 기준<select id="c-cycle"><option value="">처음부터 플레이한 시간(분)</option>${cyc.map((x) => `<option value="${x}" ${x === c.cycle ? 'selected' : ''}>${x}회차 진입 후 경과 분</option>`).join('')}</select></label>
    <label class="f">구간(분)<span><input type="number" id="c-lo" min="0" value="${c.lo}" style="width:70px"> ~ <input type="number" id="c-hi" min="0" value="${c.hi ?? ''}" placeholder="끝" style="width:70px"></span></label>` : ''}
  </div>
  <div class="row qbar">
    <button class="primary" id="q-run" ${M.busy || M.ro ? 'disabled' : ''}>${M.busy ? `실행 중… ${esc(M.qStatus || '')}` : '변경 전후 비교'}</button>
    <label class="f">시드당 인원<input type="number" id="q-runs" min="10" max="2000" value="${c.qRuns || 60}"></label><label class="f">시드<input type="number" id="q-seed" min="0" value="${c.qSeed || 1}"></label>
    <label class="f">실험할 플레이어<select id="q-cohorts">${(() => { const st = (M.studies || []).find((x) => x.id === M.sid) || { cohorts: [], cohort_labels: {} }; const cur = qCohort();
      return `<option value="all" ${cur === 'all' ? 'selected' : ''}>모든 플레이어</option>` + st.cohorts.map((co) => `<option value="${esc(co)}" ${co === cur ? 'selected' : ''}>${esc(st.cohort_labels[co] || co)}</option>`).join(''); })()}</select></label>
    <span class="small muted">기준안과 후보안을 같은 시드·플레이어·관측 범위로 실행. ${M.exp ? esc(M.exp.note) : ''}</span>
    <span class="small">${runInfo}</span>
    ${M.q && M.q.status === 'done' && !M.ro && !M.q.example ? `<a class="small" href="#/map/run/${esc(M.q.rid)}/cand" id="q-snap">이 실행 당시 설정 열기</a>` : ''}
    ${!M.ro && M.did ? '<button id="q-formal" class="link">정식 실험으로 넘기기 →</button>' : ''}
  </div>
  ${M.qErr ? `<div class="errbox small">${esc(M.qErr)}</div>` : ''}
  ${M.exp && M.exp.activity_changes && M.exp.activity_changes.length ? `<div class="small muted">활동·해금이 바뀐 항목: ${esc(M.exp.activity_changes.slice(0, 6).join(', '))}</div>` : ''}`;
  if (!S) return head + '<div class="card muted" id="c-empty">아직 변경 전후 비교 결과가 없습니다. 「변경 전후 비교」를 누르면 기준안(파랑)과 후보안(주황)의 잔고·생산·소비 그래프가 여기에 그려집니다.</div>';
  if (S.needs_rerun) return head + '<div class="card" id="c-rerun"><b>재실행 필요</b>: 이 결과는 시계열을 저장하기 전 엔진으로 만들어졌습니다. 「변경 전후 비교」로 다시 실행하세요.</div>';
  return head + (stale ? '<div class="stale" id="c-stale">수정 전 결과: 아래 후보 곡선은 지금 편집 이전의 팩으로 실행한 값입니다. 「변경 전후 비교」를 다시 누르면 갱신됩니다.</div>' : '') +
    chartsHtml(S, stale) + goalTableHtml(S) + expeditionHtml(S);
}

function axisData(tsr, cur, cyc) {
  if (!tsr) return { missing: true };
  const ax = cyc ? tsr.cyc[cyc] : tsr;
  if (!ax) return { notEntered: true };
  const step = cyc ? tsr.cyc_step : tsr.step;
  const d = (cyc ? ax.cur : ax.abs)[cur];
  const known = (tsr.currencies || []).includes(cur);
  return { d, step, known, n: cyc ? ax.entrants : tsr.n };
}
function chartsHtml(S, stale) {
  const c = M.chart, cur = c.cur, cyc = c.cycle || null;
  const [bk, ck] = ckeys(S);
  const B = axisData(S.series[bk], cur, cyc), C = axisData(S.series[ck], cur, cyc);
  const step = (C.step || B.step || 20);
  const len = Math.max(B.d ? B.d.p50.length : 0, C.d ? C.d.p50.length : 0);
  const maxX = Math.max(step * Math.max(len, 1), step);
  const lo = Math.max(0, Number(c.lo) || 0), hi = Math.min(maxX, c.hi ? Number(c.hi) : maxX);
  // 고른 시각(hi) 뒤 거래는 넣지 않는다: hi 이전에 끝나는 구간까지만 그린다(구간이 hi 뒤에 끝나면 그 구간은 빼고 실제 집계 끝을 적는다)
  const k0 = Math.floor(lo / step), k1 = Math.max(k0 + 1, Math.floor((hi + 1e-9) / step));
  const cutAt = k1 * step;
  const W = 1100, H1 = 230, H2 = 170, L = 56, R = 16, T = 14, Bm = 24;
  const xs = (m) => L + (m - lo) / Math.max(1, hi - lo) * (W - L - R);
  const series = [['base', B, BASE_C, '기준안'], ['cand', C, CAND_C, stale ? '후보안(수정 전 결과)' : '후보안']];
  let ymax = 1;
  for (const [, X] of series) if (X.d) for (let k = k0; k < Math.min(k1, X.d.p90.length); k++) ymax = Math.max(ymax, X.d.p90[k] ?? 0);
  const ys = (v) => T + (1 - v / ymax) * (H1 - T - Bm);
  const xt = []; const tickStep = niceStep(hi - lo);
  for (let m = Math.ceil(lo / tickStep) * tickStep; m <= hi; m += tickStep) xt.push(m);
  const yt = []; const ystep = niceStep(ymax, 4); for (let v = 0; v <= ymax + 1e-9; v += ystep) yt.push(v);
  const grid = xt.map((m) => `<line x1="${xs(m)}" x2="${xs(m)}" y1="${T}" y2="${H1 - Bm}" class="grid"/><text x="${xs(m)}" y="${H1 - 8}" class="tick" text-anchor="middle">${m}</text>`).join('') +
    yt.map((v) => `<line x1="${L}" x2="${W - R}" y1="${ys(v)}" y2="${ys(v)}" class="grid"/><text x="${L - 6}" y="${ys(v) + 4}" class="tick" text-anchor="end">${num(v, 0)}</text>`).join('');
  const ends = [];
  const lines = series.map(([key, X, col, lab]) => {
    if (!X.d) return '';
    const pts = []; const band = []; const lowB = [];
    for (let k = k0; k < Math.min(k1, X.d.p50.length); k++) { const x = xs(Math.min(hi, (k + 1) * step)); pts.push(`${x},${ys(X.d.p50[k])}`); band.push(`${x},${ys(X.d.p90[k])}`); lowB.unshift(`${x},${ys(X.d.p10[k])}`); }
    if (!pts.length) return '';
    const last = pts[pts.length - 1].split(',');
    ends.push({ key, y: Number(last[1]), x: Number(last[0]), lab });
    return `<polygon points="${band.concat(lowB).join(' ')}" fill="${col}" opacity="0.13" class="band-${key}"/><polyline points="${pts.join(' ')}" fill="none" stroke="${col}" stroke-width="2" ${key === 'cand' && stale ? 'stroke-dasharray="6 4"' : ''} class="line-${key}"/>
`;
  }).join('') + (() => {                            // 끝 지점 직접 라벨: 겹치지 않게 위아래로 벌린다
    ends.sort((a, b) => a.y - b.y);
    for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 14) ends[i].y = ends[i - 1].y + 14;
    return ends.map((e) => `<text x="${Math.min(W - R - 4, e.x - 4)}" y="${e.y - 6}" class="dlabel" text-anchor="end">${esc(e.lab)}</text>`).join('');
  })();
  // 관측 종료(그 뒤 관측 인원 0) 영역
  const endK = Math.max(B.d ? B.d.p50.length : 0, C.d ? C.d.p50.length : 0);
  const endX = endK * step < hi ? `<rect x="${xs(endK * step)}" y="${T}" width="${Math.max(0, xs(hi) - xs(endK * step))}" height="${H1 - T - Bm}" class="obsend"/><text x="${xs(endK * step) + 6}" y="${T + 14}" class="tick">관측 종료(이후 관측 인원 0)</text>` : '';
  // 목표 기한(이 재화가 비용 사슬에 들어가는 목표 + 선택 목표)
  const rel = new Set(M.g.nodes.filter((n) => n.type === 'goal' && pathOf({ type: 'node', id: n.id }, visibleModel()).nodesOn.has(`currency:${cur}`)).map((n) => n.key));
  if (M.sel && M.nodes[M.sel.id]?.type === 'goal') rel.add(M.nodes[M.sel.id].key);
  const dls = Object.entries(S.goal_defs).filter(([g, d]) => rel.has(g) && d.deadline && ((cyc && d.deadline.unit === 'cycle_minutes' && String(d.cycle) === cyc) || (!cyc && d.deadline.unit === 'play_minutes'))).map(([g, d]) => {
    const x = xs(d.deadline.value); if (d.deadline.value < lo || d.deadline.value > hi) return '';
    return `<line x1="${x}" x2="${x}" y1="${T}" y2="${H1 - Bm}" class="deadline"/><text x="${x + 3}" y="${T + 26}" class="tick">${esc(g)} 기한 ${d.deadline.value}분</text>`;
  }).join('');
  const na = (X, lab) => (X.missing ? `${lab}: 결과 없음` : X.notEntered ? `${lab}: 이 회차 진입 표본 없음` : !X.d ? (X.known ? `${lab}: 거래 없음(잔고 0 유지)` : `${lab}: 해당 없음(이 팩에 없는 재화)`) : '');
  const notes = [na(B, '기준안'), na(C, '후보안')].filter(Boolean);
  if (cutAt < hi - 1e-9) notes.push(`고른 시각 ${num(hi, 0)}분 → 실제 집계 끝 ${num(cutAt, 0)}분(${step}분 구간). ${num(cutAt, 0)}분 뒤 거래는 넣지 않았어요. 정확한 ${num(hi, 0)}분 값은 성장·재화 검토의 재화 관리표에서 보세요.`);
  if ([S.series[bk], S.series[ck]].some((x) => x && (x.schema || 1) >= 2 && (x.schema || 1) < 3)) notes.push('이전 결과: 구간 안에서 관측이 끝난 사람도 그 구간에 셉니다. 다시 실행하면 재화 관리표와 같은 분모(그 시각까지 플레이한 사람)로 셉니다.');
  if ([S.series[bk], S.series[ck]].some((x) => x && (x.schema || 1) < 2)) notes.push(`옛 기록(${step}분 구간): 구간 끝이 아닌 시각은 다음 구간 끝 값입니다. 정확한 시각은 「변경 전후 비교」를 다시 실행하거나 성장·재화 검토에서 보세요.`);
  const chart1 = `<svg id="c-bal" viewBox="0 0 ${W} ${H1}" width="100%" role="img" aria-label="${esc(cur)} 잔고 중앙값과 P10~P90">${grid}${endX}${dls}${lines}<line id="c-x1" class="cross" y1="${T}" y2="${H1 - Bm}" x1="-10" x2="-10"/><rect x="${L}" y="${T}" width="${W - L - R}" height="${H1 - T - Bm}" fill="transparent" class="hover" data-chart="1"/></svg>`;
  // 막대: 구간별 생산(위) · 소비(아래), 선택 노드 기여분 진하게
  const sel = selectedContribution(cur);
  let fmax = 0.0001;
  for (const [, X] of series) if (X.d) for (let k = k0; k < Math.min(k1, X.d.in.length); k++) fmax = Math.max(fmax, X.d.in[k] || 0, X.d.out[k] || 0);
  const mid = T + (H2 - T - Bm) / 2;
  const fy = (v) => (v / fmax) * ((H2 - T - Bm) / 2);
  const bw = Math.max(2, (xs(step) - xs(0)) / 2 - 1);
  const part = (dict, k) => (sel.src.concat(sel.snk)).reduce((s, w) => s + ((dict || {})[w]?.[String(k)] || 0), 0);
  let bars = '';
  series.forEach(([key, X, col], si) => {
    if (!X.d) return;
    for (let k = k0; k < Math.min(k1, X.d.in.length); k++) {
      const x = xs(k * step) + si * (bw + 1) + 1;
      const vi = X.d.in[k] || 0, vo = X.d.out[k] || 0;
      if (X.d.nobs[k] && !X.d.txn[k]) { bars += `<circle cx="${x + bw / 2}" cy="${mid}" r="1.6" class="notxn"/>`; continue; }
      if (vi) bars += `<rect x="${x}" y="${mid - fy(vi)}" width="${bw}" height="${fy(vi)}" fill="${col}" opacity="0.45" rx="1"/>`;
      if (vo) bars += `<rect x="${x}" y="${mid}" width="${bw}" height="${fy(vo)}" fill="${col}" opacity="0.45" rx="1"/>`;
      const si2 = part(X.d.src, k), so2 = part(X.d.snk, k);
      if (si2) bars += `<rect x="${x}" y="${mid - fy(si2)}" width="${bw}" height="${fy(si2)}" fill="${col}" class="selpart" rx="1"/>`;
      if (so2) bars += `<rect x="${x}" y="${mid}" width="${bw}" height="${fy(so2)}" fill="${col}" class="selpart" rx="1"/>`;
    }
  });
  const g2 = xt.map((m) => `<line x1="${xs(m)}" x2="${xs(m)}" y1="${T}" y2="${H2 - Bm}" class="grid"/><text x="${xs(m)}" y="${H2 - 8}" class="tick" text-anchor="middle">${m}</text>`).join('') +
    `<line x1="${L}" x2="${W - R}" y1="${mid}" y2="${mid}" class="axis0"/><text x="${L - 6}" y="${T + 10}" class="tick" text-anchor="end">생산 ${num(fmax, 1)}</text><text x="${L - 6}" y="${H2 - Bm}" class="tick" text-anchor="end">소비 ${num(fmax, 1)}</text>`;
  const endX2 = endK * step < hi ? `<rect x="${xs(endK * step)}" y="${T}" width="${Math.max(0, xs(hi) - xs(endK * step))}" height="${H2 - T - Bm}" class="obsend"/>` : '';
  const chart2 = `<svg id="c-flow" viewBox="0 0 ${W} ${H2}" width="100%" role="img" aria-label="구간별 생산량·소비량">${g2}${endX2}${bars}<line id="c-x2" class="cross" y1="${T}" y2="${H2 - Bm}" x1="-10" x2="-10"/><rect x="${L}" y="${T}" width="${W - L - R}" height="${H2 - T - Bm}" fill="transparent" class="hover" data-chart="2"/></svg>`;
  // 선택 노드 기여(관측 전체, 1인 평균)
  const contrib = (X) => {
    if (!X.d) return null;
    const tin = X.d.in.reduce((s, v, k) => s + (v || 0) * (X.d.nobs[k] || 0), 0) / Math.max(1, X.d.nobs[0] || 1);
    const tout = X.d.out.reduce((s, v, k) => s + (v || 0) * (X.d.nobs[k] || 0), 0) / Math.max(1, X.d.nobs[0] || 1);
    const si = sel.src.reduce((s, w) => s + (X.d.src_total[w] || 0), 0), so = sel.snk.reduce((s, w) => s + (X.d.snk_total[w] || 0), 0);
    return { tin, tout, si, so };
  };
  const inBase = (k) => k in (M.base.reward_rules || {}) || k in (M.base.investments || {}) || k in (M.base.claims || {});
  const cb = sel.src.concat(sel.snk).some(inBase) ? contrib(B) : null, cc = contrib(C);
  const selN = M.sel && M.nodes[M.sel.id];
  const cline = selN && (sel.src.length || sel.snk.length) ? `<div class="small" id="c-contrib"><b>${esc(selN.label)}</b>의 ${esc(M.pack.currencies[cur]?.name || cur)} ${sel.src.length ? '유입' : '지출'} 기여(관측 전체, 시작자 1인 평균):
      기준안 ${cb ? num(sel.src.length ? cb.si : cb.so, 2) : '해당 없음(기준안에 없는 노드)'}${cb ? ' / ' + num(sel.src.length ? cb.tin : cb.tout, 2) : ''} ${cb && (sel.src.length ? cb.tin : cb.tout) ? ` (${pct((sel.src.length ? cb.si : cb.so) / (sel.src.length ? cb.tin : cb.tout))})` : ''} ·
      후보안 ${cc ? num(sel.src.length ? cc.si : cc.so, 2) : '-'} / ${cc ? num(sel.src.length ? cc.tin : cc.tout, 2) : '-'} (${cc && (sel.src.length ? cc.tin : cc.tout) ? pct((sel.src.length ? cc.si : cc.so) / (sel.src.length ? cc.tin : cc.tout)) : '-'}) — 막대의 진한 부분</div>` :
    '<div class="small muted" id="c-contrib">생산 활동이나 성장 투자를 고르면 그 노드의 기여분이 막대에 진하게 표시됩니다.</div>';
  const legend = `<div class="legend small"><span><i style="background:${BASE_C}"></i>기준안</span><span><i style="background:${CAND_C}"></i>${stale ? '후보안(수정 전 결과, 점선)' : '후보안'}</span><span>선: 잔고 중앙값 · 띠: P10~P90 · 세로 점선: 목표 기한 · 회색 영역: 관측 종료 · 작은 점: 관측 중이지만 거래 없음(0)</span>
    <span>관측 인원: 기준안 ${B.n ?? '-'} · 후보안 ${C.n ?? '-'}${cyc ? `(그 회차 진입자)` : '(시작자)'} · 표본 ${S.runs_per_seed}명 × 시드 ${S.seeds.join(',')}</span></div>`;
  // 누적 생산·누적 소비(관측 중인 1인 평균의 누계): 같은 가로축
  const H3 = 170;
  const cum = (arr) => { const o = []; let t = 0; for (let k = 0; k < arr.length; k++) { t += arr[k] || 0; o.push(t); } return o; };
  const cs = series.filter(([, X]) => X.d).map(([key, X, col, lab]) => ({ key, col, lab, ci: X.d.cum_in || cum(X.d.in), co: X.d.cum_out || cum(X.d.out) }));
  let cmax = 1;
  for (const x of cs) for (let k = k0; k < Math.min(k1, x.ci.length); k++) cmax = Math.max(cmax, x.ci[k], x.co[k]);
  const y3 = (v) => T + (1 - v / cmax) * (H3 - T - Bm);
  const pl = (arr, col, dash, cls) => { const pts = []; for (let k = k0; k < Math.min(k1, arr.length); k++) pts.push(`${xs(Math.min(hi, (k + 1) * step))},${y3(arr[k])}`); return pts.length ? `<polyline points="${pts.join(' ')}" fill="none" stroke="${col}" stroke-width="2" ${dash ? 'stroke-dasharray="5 4"' : ''} class="${cls}"/>` : ''; };
  const yt3 = []; const ys3 = niceStep(cmax, 4); for (let v = 0; v <= cmax + 1e-9; v += ys3) yt3.push(v);
  const g3 = xt.map((m) => `<line x1="${xs(m)}" x2="${xs(m)}" y1="${T}" y2="${H3 - Bm}" class="grid"/><text x="${xs(m)}" y="${H3 - 8}" class="tick" text-anchor="middle">${m}</text>`).join('') +
    yt3.map((v) => `<line x1="${L}" x2="${W - R}" y1="${y3(v)}" y2="${y3(v)}" class="grid"/><text x="${L - 6}" y="${y3(v) + 4}" class="tick" text-anchor="end">${num(v, 0)}</text>`).join('');
  const cends = cs.flatMap((x) => { const k = Math.min(k1, x.ci.length) - 1; if (k < k0) return []; const xx = xs(Math.min(hi, (k + 1) * step)); return [{ y: y3(x.ci[k]), x: xx, lab: `${x.lab} 생산 ${num(x.ci[k], 1)}` }, { y: y3(x.co[k]), x: xx, lab: `${x.lab} 소비 ${num(x.co[k], 1)}` }]; }).sort((a, b) => a.y - b.y);
  for (let i = 1; i < cends.length; i++) if (cends[i].y - cends[i - 1].y < 13) cends[i].y = cends[i - 1].y + 13;
  const chart3 = `<svg id="c-cum" viewBox="0 0 ${W} ${H3}" width="100%" role="img" aria-label="누적 생산·누적 소비">${g3}${cs.map((x) => pl(x.ci, x.col, false, `cum-in-${x.key}`) + pl(x.co, x.col, true, `cum-out-${x.key}`)).join('')}${cends.map((e) => `<text x="${Math.min(W - R - 4, e.x - 4)}" y="${e.y - 4}" class="dlabel" text-anchor="end">${esc(e.lab)}</text>`).join('')}</svg>`;
  M.chartGeom = { lo, hi, step, L, R, W, xs, B, C, k0, k1 };
  return `${legend}${notes.length ? `<div class="small na" id="c-na">${notes.map(esc).join(' · ')}</div>` : ''}
    <div class="chartbox"><div class="ctitle small">잔고(구간 끝 시점)</div>${chart1}<div class="ctitle small">누적 생산(실선)·누적 소비(점선) — 각 시점에 관측 중인 사람 각자의 누적을 평균</div>${chart3}<div class="ctitle small">구간별 생산량(위)·소비량(아래), ${step}분 구간 · 관측 중인 1인 평균</div>${chart2}<div id="c-tip" class="tip" hidden></div></div>${cline}`;
}
function niceStep(range, n = 8) { const raw = Math.max(1e-9, range / n); const p = Math.pow(10, Math.floor(Math.log10(raw))); const m = raw / p; return (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * p; }

function goalTableHtml(S) {
  const sel = M.sel && M.nodes[M.sel.id];
  const [bk, ck] = ckeys(S);
  const rows = Object.entries(S.goal_defs).map(([g, d]) => {
    const b = S.goals[bk]?.[g], c = S.goals[ck]?.[g];
    const shortC = Object.entries(S.shortage[ck] || {}).filter(([, x]) => x[g]).map(([cur, x]) => `${(S.currencies[ck] || {})[cur] || cur} ${pct(x[g].rate)}`).join(', ');
    const dl = d.deadline ? (d.deadline.unit === 'cycle_minutes' ? `${d.cycle}회차 시작 후 ${d.deadline.value}분` : `누적 ${d.deadline.value}분`) : '';
    const ent = (x) => (x && x.entrants != null ? `${pct(x.achievement_rate_entrants)} <span class="muted">(${x.achieved}/${x.entrants})</span>` : '-');
    const diff = b && c ? c.achievement_rate - b.achievement_rate : null;
    return `<tr class="${sel && sel.type === 'goal' && sel.key === g ? 'sel' : ''}" data-goal="${esc(g)}"><td><button class="link" data-pick="goal:${esc(g)}">${esc(g)}</button> ${esc(d.name)}</td><td class="small">${esc(dl)}</td>
      <td class="num">${b ? pct(b.achievement_rate) : '<span class="na">해당 없음</span>'}</td><td class="num">${c ? pct(c.achievement_rate) : '<span class="na">해당 없음</span>'}</td><td class="num ${diff < -0.0049 ? 'neg' : ''}">${diff == null ? '-' : pp(diff)}</td>
      <td class="num">${ent(b)}</td><td class="num">${ent(c)}</td><td class="small">${esc(shortC || '-')}</td></tr>`;
  }).join('');
  return `<h3>기한 내 성장 목표 달성률: ${esc(S.labels[bk] || '기준안')} 대 ${esc(S.labels[ck] || '후보안')} (${esc(S.cohort_labels[S.cohort] || S.cohort)} · ${MODE_LABEL[S.mode]})</h3>
    ${tw(`<table id="c-goals"><thead><tr><th>목표</th><th>기한</th><th class="num">기준안(전체 시작자)</th><th class="num">후보안(전체 시작자)</th><th class="num">차이</th><th class="num">기준안(그 회차 진입자)</th><th class="num">후보안(그 회차 진입자)</th><th>후보안 기한 시점 부족 재화(부족률)</th></tr></thead><tbody>${rows}</tbody></table>`)}
    <p class="small muted">변경 전후 비교는 기능 확인용 표본입니다. 채택 판단은 「정식 실험으로 넘기기」로 1,000명 × 시드 3개 실험을 돌리세요.${S.mismatch?.[ck]?.slots ? ` 동일 활동 재생 불일치 슬롯 ${num(S.mismatch[ck].slots_per_run, 1)}/인: 활동이 바뀐 후보라 주 판정은 연결 모드입니다.` : ''}</p>`;
}

function bindChart() {
  const c = M.chart;
  const on = (id, fn) => { const el = $(id); if (el) el.onchange = async (e) => { await fn(e); saveChart(); }; };
  on('#c-cand', (e) => { c.cand = e.target.value; renderChartOnly(); });
  on('#c-cur', async (e) => { c.cur = e.target.value; renderChartOnly(); });
  on('#c-cohort', async (e) => { c.cohort = e.target.value; await loadSeries(); renderChartOnly(); });
  on('#c-mode', async (e) => { c.modeUser = e.target.value; await loadSeries(); renderChartOnly(); });
  on('#c-cycle', (e) => { c.cycle = e.target.value; c.lo = 0; c.hi = null; renderChartOnly(); });
  on('#c-lo', (e) => { c.lo = Math.max(0, Number(e.target.value) || 0); renderChartOnly(); });
  on('#c-hi', (e) => { c.hi = e.target.value === '' ? null : Number(e.target.value); renderChartOnly(); });
  on('#q-runs', (e) => { c.qRuns = Math.max(10, Math.min(2000, Number(e.target.value) || 60)); });
  on('#q-seed', (e) => { c.qSeed = Math.max(0, Number(e.target.value) || 0); });
  on('#q-cohorts', (e) => { c.qCohort = e.target.value; });
  $$('#x-diag [data-xscope]').forEach((b) => b.onclick = () => { c.xscope = b.dataset.xscope; renderChartOnly(); });
  const q = $('#q-run'); if (q) q.onclick = quickCompare;
  const f = $('#q-formal'); if (f) f.onclick = async () => {
    if (!M.saved) await mSaveDraft();
    sessionStorage.setItem('growthsim.handoff', JSON.stringify({ sid: M.sid, draft: M.did, cohorts: M.S ? M.S.cohorts : null, modes: M.exp && M.exp.type === 'linked_unlock' ? ['linked'] : ['fixed_activity', 'linked'], etype: M.exp ? M.exp.type : null, goal: M.sel && M.nodes[M.sel.id]?.type === 'goal' ? M.nodes[M.sel.id].key : null }));
    location.hash = `#/new/${M.sid}/${M.did}`;
  };
  $$('#c-goals [data-pick]').forEach((b) => b.onclick = () => { M.sel = { type: 'node', id: b.dataset.pick }; renderMap(); });
  // 마우스 위치의 구간 값(두 그래프 공통 십자선)
  $$('#m-chart rect.hover').forEach((r) => {
    r.addEventListener('mousemove', (ev) => {
      const G = M.chartGeom; if (!G) return;
      const svg = r.ownerSVGElement; const bb = svg.getBoundingClientRect(); const sx = (ev.clientX - bb.left) * (G.W / bb.width);
      const m = G.lo + (sx - G.L) / (G.W - G.L - G.R) * (G.hi - G.lo); const k = Math.max(0, Math.floor(m / G.step));
      const x = G.xs(Math.min(G.hi, (k + 1) * G.step));
      ['#c-x1', '#c-x2'].forEach((id) => { const l = $(id); if (l) { l.setAttribute('x1', x); l.setAttribute('x2', x); } });
      const row = (lab, X) => { if (!X.d) return `<div>${lab}: <span class="na">${X.known ? '거래 없음' : '해당 없음'}</span></div>`; if (k >= X.d.p50.length) return `<div>${lab}: 관측 종료</div>`; const sel = selectedContribution(M.chart.cur); const s1 = sel.src.concat(sel.snk).reduce((s, w) => s + ((X.d.src[w] || X.d.snk[w] || {})[String(k)] || 0), 0);
        return `<div><b>${lab}</b> 잔고 중앙값 ${X.d.p50[k]} (P10~P90 ${X.d.p10[k]}~${X.d.p90[k]}) · 관측 ${X.d.nobs[k]}명 · 생산 ${num(X.d.in[k], 2)} · 소비 ${num(X.d.out[k], 2)}${X.d.txn[k] ? '' : ' · 거래 없음'}${s1 ? ` · 선택 노드 ${num(s1, 2)}` : ''}</div>`; };
      const tip = $('#c-tip'); tip.hidden = false;
      tip.innerHTML = `<div class="small"><b>${k * G.step}~${(k + 1) * G.step}분</b>${M.chart.cycle ? `(${M.chart.cycle}회차 진입 후)` : ''}</div>${row('기준안', G.B)}${row('후보안', G.C)}`;
      const box = $('#m-chart .chartbox').getBoundingClientRect(); tip.style.left = Math.min(box.width - 360, ev.clientX - box.left + 12) + 'px'; tip.style.top = (ev.clientY - box.top + 12) + 'px';
    });
    r.addEventListener('mouseleave', () => { const t = $('#c-tip'); if (t) t.hidden = true; });
  });
}

// ------------------------------------------------------------------ 원정 진단: 목표 미달 원인 · 산지 재방문 · X3 장착 대 T1 제작
const CAUSE_COLS = [['prereq_locked', '선행 미해금'], ['wallet_only', '재화만 부족'], ['material_only', '재료만 부족'], ['both_short', '둘 다 부족'], ['bought_not_equipped', '구매 후 미장착']];
const CAUSE_OTHER = { entered_late: '기한 뒤 회차 진입', alt_short: '대안마다 다른 재화 부족', cycle_not_entered: '회차 미진입', censored: '관측 종료(기한 전)', withheld: '구매 가능했으나 미구매', target_unmet: '성장 완료·목표 조건 미충족' };
function goalNeedsEquip(S, g) {
  const t = (S.goal_defs[g] || {}).target || {};
  const flat = (cs) => (cs || []).flatMap((c) => (c.type === 'any' ? flat(c.of) : [c]));
  return t.type === 'conditions' && flat(t.all).some((c) => ['equipped_action', 'mod_equipped'].includes(c.type));
}
function expeditionHtml(S) {
  if (!S.expedition) return '';
  const [bk, ck] = ckeys(S);
  const keys = bk === ck ? [bk] : [bk, ck];
  const lab = (k) => (k === bk && S.labels[k] && S.labels[k] !== '기준안' ? `기준안(${S.labels[k]})` : k === bk ? '기준안' : S.labels[k] || k);
  const cn = (k, cur) => (S.currencies[k] || {})[cur] || cur;
  // 1) 목표 미달 원인(배정 시작자 기준)
  const goals = Object.keys(S.goal_defs).filter((g) => keys.some((k) => S.goals[k]?.[g]?.cause))
    .sort((a, b) => (S.goals[bk]?.[a]?.group ? 0 : 1) - (S.goals[bk]?.[b]?.group ? 0 : 1) || a.localeCompare(b));
  const rows = goals.flatMap((g) => keys.map((k, i) => {
    const d = S.goals[k]?.[g];
    if (!d) return `<tr><td>${i ? '' : `<b>${esc(g)}</b> ${esc(S.goal_defs[g].name)}`}</td><td>${esc(lab(k))}</td><td colspan="${CAUSE_COLS.length + 5}" class="na">해당 없음(이 안에 없는 목표)</td></tr>`;
    const n = d.population || 0, c = { ...(d.cause || {}) };
    if (c.bought_not_equipped && !goalNeedsEquip(S, g)) { c.target_unmet = (c.target_unmet || 0) + c.bought_not_equipped; delete c.bought_not_equipped; }   // 장착 조건 없는 목표(예전 결과)
    const other = Object.entries(c).filter(([x]) => x in CAUSE_OTHER && c[x]).map(([x, v]) => `${CAUSE_OTHER[x]} ${pct(v / Math.max(1, n), 0)}`).join(', ');
    const short = Object.entries(d.cause_short || {}).sort((a, b) => (b[1].n || 0) - (a[1].n || 0)).slice(0, 3).map(([cur, v]) => `${cn(k, cur)} ${v.n}명(부족 P50 ${num(v.p50, 0)})`).join(', ');
    const tgt = d.design_target ? `${pct(d.design_target.min, 0)} <span class="muted">(${d.design_target.basis === 'entrants' ? '진입자' : '시작자'})</span>` : '-';
    return `<tr data-xgoal="${esc(g)}" data-xkey="${esc(k)}"><td>${i ? '' : `<button class="link" data-pick="goal:${esc(g)}">${esc(g)}</button> ${esc(S.goal_defs[g].name)}${d.group ? ` <span class="badge v-none">${esc(d.group)} 배정</span>` : ''}`}</td><td>${esc(lab(k))}</td>
      <td class="num">${pct(d.achievement_rate)} <span class="muted">(${d.achieved}/${n}${d.started ? `, 시작 ${d.started}` : ''})</span></td>
      <td class="num">${d.entrants != null ? `${pct(d.achievement_rate_entrants)} <span class="muted">(${d.achieved}/${d.entrants})</span>` : '-'}</td><td class="num small">${tgt}</td>
      ${CAUSE_COLS.map(([x]) => `<td class="num" data-cause="${x}">${c[x] ? `${pct(c[x] / Math.max(1, n), 0)} <span class="muted">${c[x]}</span>` : '<span class="muted">0</span>'}</td>`).join('')}
      <td class="small">${esc(other || '-')}</td><td class="small">${esc(short || '-')}</td></tr>`;
  })).join('');
  const t1 = `${tw(`<table id="x-causes"><thead><tr><th>목표</th><th>안</th><th class="num">달성(배정 시작자)</th><th class="num">달성(그 회차 진입자)</th><th class="num">기획 목표(측정 아님)</th>${CAUSE_COLS.map(([, l]) => `<th class="num">${l}</th>`).join('')}<th>기타 미달</th><th>부족 자원(미달자)</th></tr></thead><tbody>${rows}</tbody></table>`)}
    <p class="small muted">원인은 기한 시점의 첫 미완료 필수 성장 기준: 선행 미해금 = 선행 조건 미충족 · 재화만 = 공용 지갑만 부족 · 재료만 = 지역 재료만 부족 · 둘 다 = 지갑과 재료 모두 부족 · 구매 후 미장착 = 샀지만 목표 장착 상태가 아님. 비율의 분모는 배정 시작자. 기획 목표는 설계서의 계획값이며 측정 결과가 아닙니다.</p>`;
  // 2) X3 장착 시점 대 기존 T1 제작 시점(같은 배정 그룹, 처음부터 플레이한 시간(분))
  const tm = (x) => (x && x.n ? `${num(x.p50, 0)}분 <span class="muted">(P90 ${num(x.p90, 0)} · ${pct(x.rate_ever ?? (x.n ? 1 : 0), 0)})</span>` : '<span class="na">없음</span>');
  const xrows = keys.flatMap((k) => Object.entries(S.expedition[k]?.groups || {}).flatMap(([gid, G]) => Object.entries(G.goal_times || {}).map(([g, x]) => {
    const t = G.t1_craft; const d = x && x.n && t && t.n ? x.p50 - t.p50 : null;
    return `<tr data-xt="${esc(k)}|${esc(g)}"><td>${esc(lab(k))}</td><td>${esc(G.name || gid)} <span class="muted">${G.n}명</span></td><td>${esc(g)}</td><td class="num">${tm(x)}</td><td class="num">${tm(t)}</td><td class="num ${d != null && d > 0 ? 'neg' : ''}">${d == null ? '-' : `${d > 0 ? '+' : ''}${num(d, 0)}분 ${d < 0 ? '(X 먼저)' : d > 0 ? '(T1 먼저)' : ''}`}</td></tr>`;
  }))).join('');
  const t2 = `<h4>개조 장착 시점 대 기존 T1 무기 제작 시점(배정 그룹별, 처음부터 플레이한 시간(분) P50)</h4>${tw(`<table id="x-times"><thead><tr><th>안</th><th>배정 그룹</th><th>목표</th><th class="num">목표 달성(장착) 시점</th><th class="num">T1 무기 제작 시점</th><th class="num">차이(목표 − T1)</th></tr></thead><tbody>${xrows}</tbody></table>`)}`;
  // 3) 산지 재방문·실제 플레이 분
  const scope = M.chart.xscope || '1';
  const sel = M.sel && M.nodes[M.sel.id];
  const hiR = sel && sel.ckind === 'material' ? sel.origin : null;
  const regs = (M.g.regions || []);
  const rrows = keys.flatMap((k) => Object.entries(S.expedition[k]?.groups || {}).map(([gid, G]) => `<tr><td>${esc(lab(k))}</td><td>${esc(G.name || gid)}</td>${regs.map((r) => {
    const x = (G.regions?.[r.id] || {})[scope];
    return `<td class="num ${r.id === hiR ? 'hl' : ''}" data-region="${esc(r.id)}">${x ? `${num(x.revisits_mean, 1)}회 <span class="muted">/ 진입 ${num(x.visits_mean, 1)}</span><br>${num(x.minutes_mean, 0)}분` : '-'}</td>`;
  }).join('')}</tr>`)).join('');
  const t3 = `<h4>지역(산지) 재방문 횟수 · 그 지역에서 실제로 쓴 플레이 분(1인 평균)${hiR ? ` — 선택한 재료의 산지 <b>${esc(regs.find((r) => r.id === hiR)?.name || hiR)}</b> 강조` : ''}</h4>
    <div class="row small"><button class="${scope === '1' ? 'primary' : ''}" data-xscope="1">1회차</button><button class="${scope === 'all' ? 'primary' : ''}" data-xscope="all">관측 전체</button></div>
    ${tw(`<table id="x-regions"><thead><tr><th>안</th><th>배정 그룹</th>${regs.map((r) => `<th class="num">${esc(r.name)}</th>`).join('')}</tr></thead><tbody>${rrows}</tbody></table>`)}
    <p class="small muted">재방문 = 다른 지역 활동 뒤 그 지역 활동으로 다시 들어온 횟수(첫 진입 제외). 플레이 분은 실패 시도를 포함한 실제 소요 분입니다.</p>`;
  return `<section class="card" id="x-diag"><h3>원정 진단: 목표 미달 원인 · 산지 재방문 · 장착 시점 (${esc(S.cohort_labels[S.cohort] || S.cohort)} · ${MODE_LABEL[S.mode]})</h3>${t1}${t2}${t3}</section>`;
}

// ------------------------------------------------------------------ 보상 주는 방법 비교 시작(재화 노드)
async function startPayout(cur) {
  // 지금 맵의 설정(초안 포함)을 기준안으로 고정한다. 저장하지 않은 편집이 있으면 초안부터 저장한다.
  if (!M.ro && !M.saved && M.did) await mSaveDraft();
  const e = await api('POST', '/api/payout', { study: M.sid, currency: cur, name: `${M.pack.currencies[cur]?.name || cur} 보상 주는 방법 비교`,
    base: { key: 'A', label: M.did ? `기준안(${M.name})` : '기준안(현재 설정)', pack: M.pack, draft: M.did || undefined }, cands: [] });
  location.hash = `#/payout/${e.id}`;
}
