// 보상·성장 지도(접힌 3열 보기): 얻는 곳 → 얻는 것 → 쓰는 곳 (+ 성장 목표).
// 서버 그래프(/api/graph)의 노드·연결을 그대로 쓰고, 묶음(node.atlas)은 보기 전용이다. 편집은 map.js의 edit()/setPath()를 거쳐
// 같은 실행 취소·초안 저장 흐름을 탄다. 묶음을 펼치거나 접어도 팩·결과는 바뀌지 않는다.
'use strict';

const ATLAS = { open: new Set(), more: new Set(), goals: false, conds: false, chart: false, find: false, q: '', sid: null };
const ATLAS_COLS = [
  ['src', '얻는 곳', '활동을 고르면 보상이 보여요.'],
  ['mid', '얻는 것', '재료를 고르면 출처와 사용처가 보여요.'],
  ['use', '쓰는 곳', '제작이나 기술 습득에 드는 비용을 봐요.'],
  ['goal', '성장 목표', '목표를 고르면 필요한 성장이 보여요.'],
];
const ATLAS_TYPE = { activity: '활동', claim: '받는 보상', currency: '재화', item: '보유 조건(설계도·교본)', investment: '성장 항목', goal: '성장 목표' };
const ATLAS_LIMIT = 6;
const atlasKey = () => `growthsim.atlas.${M.sid}`;

function atlasLoad() {
  if (ATLAS.sid === M.sid) return;
  let s = {};
  try { s = JSON.parse(sessionStorage.getItem(atlasKey()) || '{}'); } catch (e) { s = {}; }
  Object.assign(ATLAS, { sid: M.sid, open: new Set(s.open || []), more: new Set(), goals: !!s.goals, conds: !!s.conds, chart: !!s.chart, find: false, q: '' });
}
function atlasSave() {
  sessionStorage.setItem(atlasKey(), JSON.stringify({ open: [...ATLAS.open], goals: ATLAS.goals, conds: ATLAS.conds, chart: ATLAS.chart }));
}

// 선택한 항목과 직접 이어진 연결(수량선은 항상, 조건선은 「해금 조건 보기」일 때 강조)
function atlasRelations(sel) {
  const rel = new Map();
  if (!sel) return rel;
  for (const e of M.g.edges) {
    if (e.from !== sel.id && e.to !== sel.id) continue;
    const other = e.from === sel.id ? e.to : e.from;
    if (!M.nodes[other] || !M.nodes[other].atlas) continue;
    if (!e.solid && !ATLAS.conds && !(e.kind === 'requires' && (M.nodes[other].type === 'item' || sel.type === 'item'))) continue;
    if (!rel.has(other)) rel.set(other, []);
    rel.get(other).push(e);
  }
  return rel;
}
function atlasEdgeText(e) {
  if (e.kind === 'cost') return `비용 ${e.amount}`;
  if (e.ref && e.ref.conditional) return `성장 보유 중 +${e.amount}`;
  if (e.kind === 'requires' && (M.nodes[e.from]?.type === 'item')) return '가지고 있어야 함';
  if (e.kind === 'goal_req') return '목표에 필요';
  return e.label || KIND_LABEL[e.kind] || e.kind;
}

function atlasGroups(col) {
  const order = (M.g.atlas_order || {})[col] || [];
  const by = new Map();
  for (const n of M.g.nodes) {
    if (!n.atlas || n.atlas.col !== col) continue;
    const g = n.atlas.group;
    if (!by.has(g)) by.set(g, []);
    by.get(g).push(n);
  }
  const rank = (g) => { const i = order.indexOf(g); return i < 0 ? 999 : i; };
  return [...by.entries()].sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]));
}

function atlasItemHtml(n, rel, sel) {
  const es = rel.get(n.id);
  const me = sel && sel.id === n.id;
  const cls = ['a-item', `t-${n.type}`, me ? 'sel' : '', es ? 'lit' : sel && !me ? 'dim' : ''].join(' ');
  const amt = es ? [...new Set(es.map(atlasEdgeText))].join(' · ') : '';
  return `<button class="${cls}" data-a-pick="${esc(n.id)}" title="${esc(n.label)}"><span class="a-name">${esc(n.label)}</span>${amt ? `<span class="a-amt">${esc(amt)}</span>` : ''}</button>`;
}

// 묶음 하나: 접혀 있으면 머리만, 선택과 이어진 항목은 접혀 있어도 그 항목만 보인다(긴 목록은 「N건 더 보기」)
function atlasGroupHtml(key, title, members, rel, sel, sub) {
  const open = ATLAS.open.has(key);
  const related = members.filter((n) => rel.has(n.id) || (sel && sel.id === n.id));
  const shown = open ? members : related;
  const more = ATLAS.more.has(key);
  const list = more ? shown : shown.slice(0, ATLAS_LIMIT);
  const rest = shown.length - list.length;
  return `<div class="a-group ${sub ? 'sub' : ''} ${related.length ? 'has-lit' : sel ? 'dim' : ''}" data-a-group="${esc(key)}">
    <button class="a-ghead" data-a-toggle="${esc(key)}" aria-expanded="${open}"><span class="a-caret">${open ? '▾' : '▸'}</span><span class="a-gname">${esc(title)}</span>
      <span class="a-count">${members.length}</span>${related.length && !open ? `<span class="a-rel">관련 ${related.length}</span>` : ''}</button>
    ${list.length ? `<div class="a-items">${list.map((n) => atlasItemHtml(n, rel, sel)).join('')}${rest > 0 ? `<button class="link a-more" data-a-more="${esc(key)}">${rest}건 더 보기</button>` : ''}</div>` : ''}
  </div>`;
}

function atlasColumnHtml(col, rel, sel) {
  const parts = [];
  for (const [g, members] of atlasGroups(col)) {
    if (col === 'mid' && g === '공용 재화') {            // 공용 재화는 묶지 않고 하나씩
      parts.push(`<div class="a-group a-flat" data-a-group="${esc(g)}"><div class="a-flathead">${esc(g)}</div><div class="a-items">${members.map((n) => atlasItemHtml(n, rel, sel)).join('')}</div></div>`);
    } else if (col === 'mid' && members.some((n) => n.atlas.origin)) {   // 재료 → 산지 → 품목
      const byO = new Map();
      for (const n of members) { const o = n.atlas.origin_name || n.atlas.origin || '산지 미상'; if (!byO.has(o)) byO.set(o, []); byO.get(o).push(n); }
      const open = ATLAS.open.has(g);
      const related = members.filter((n) => rel.has(n.id) || (sel && sel.id === n.id));
      const inner = [...byO.entries()].map(([o, ms]) => {
        const k = `${g}/${o}`;
        const rr = ms.some((n) => rel.has(n.id) || (sel && sel.id === n.id));
        return open || rr ? atlasGroupHtml(k, o, ms, rel, sel, true) : '';
      }).join('');
      parts.push(`<div class="a-group ${related.length ? 'has-lit' : sel ? 'dim' : ''}" data-a-group="${esc(g)}">
        <button class="a-ghead" data-a-toggle="${esc(g)}" aria-expanded="${open}"><span class="a-caret">${open ? '▾' : '▸'}</span><span class="a-gname">${esc(g)}</span>
          <span class="a-count">${members.length}종 · 산지 ${byO.size}</span>${related.length && !open ? `<span class="a-rel">관련 ${related.length}</span>` : ''}</button>${inner}</div>`);
    } else parts.push(atlasGroupHtml(g, g, members, rel, sel, false));
  }
  return parts.join('') || '<p class="small muted">항목 없음</p>';
}

function atlasDetailHtml(sel, rel) {
  if (!sel) return '';
  const n = sel, p = M.pack, ro = M.ro ? 'disabled' : '';
  const E = M.g.edges;
  const grp = n.atlas ? [n.atlas.group, n.atlas.origin_name].filter(Boolean).join(' → ') : '';
  const pick = (id) => `<button class="link" data-a-pick="${esc(id)}">${esc(M.nodes[id]?.label || id)}</button>`;
  const amountInput = (e, label) => {
    const path = e.ref && e.ref.path;
    const editable = path && !M.ro && ((e.kind === 'grant' && (e.ref.rule && !e.ref.sequence || e.ref.claim) && !e.ref.conditional) || e.kind === 'cost');
    return editable ? `<input type="number" min="0" class="a-num" data-a-set="${esc(path)}" value="${e.amount}" aria-label="${esc(label)}">` : `<b>${esc(e.amount ?? '')}</b>`;
  };
  const listBlock = (key, title, rows, empty) => {
    if (!rows.length) return empty ? `<h4>${title}</h4><p class="small muted">${empty}</p>` : '';
    const more = ATLAS.more.has(`d:${key}`);
    const shown = more ? rows : rows.slice(0, 8);
    return `<h4>${title} <span class="muted small">${rows.length}건</span></h4><ul class="a-dl" data-a-list="${esc(key)}">${shown.join('')}</ul>${rows.length > shown.length ? `<button class="link a-more" data-a-more="d:${esc(key)}">${rows.length - shown.length}건 더 보기</button>` : ''}`;
  };
  const when = (e) => (e.label || '').replace(/\s*[+]?\d+(\.\d+)?$/, '').trim();
  const grantRow = (e, other) => `<li>${pick(other)} <span class="muted">${esc(when(e) || KIND_LABEL[e.kind])}</span> ${amountInput(e, `${M.nodes[other]?.label} 지급량`)}${e.ref.conditional ? ' <span class="muted small">(성장 보유 중 조건부)</span>' : ''}</li>`;
  const costRow = (e, other) => `<li>${pick(other)} <span class="muted">비용</span> ${amountInput(e, `${M.nodes[other]?.label} 비용`)}</li>`;
  const reqRow = (e, other) => `<li>${pick(other)} <span class="muted">${esc(atlasEdgeText(e))}</span></li>`;
  let body = '';
  if (n.type === 'currency' || n.type === 'item') {
    const ins = E.filter((e) => e.to === n.id && (e.kind === 'grant' || e.kind === 'item_grant' || e.kind === 'exchange'));
    const costs = E.filter((e) => e.from === n.id && e.kind === 'cost');
    const reqs = E.filter((e) => e.from === n.id && e.kind === 'requires');
    const cur = p.currencies[n.key];
    const kindNote = n.type === 'item' ? '가지고 있으면 조건을 채워요. 써서 없어지지 않아요.' :
      n.ckind === 'progress' ? '쌓이기만 하는 기록이에요. 비용으로 쓰지 않아요.' :
      n.ckind === 'material' ? `${esc(n.origin_name || '')}에서 얻는 재료예요. 다른 지역의 제작에도 쓸 수 있어요.` :
      n.ckind === 'currency' ? '모든 지역과 캐릭터가 함께 쓰는 재화예요.' : '';
    body = `${kindNote ? `<p class="small">${kindNote}</p>` : ''}
      ${listBlock('in', '얻는 곳', ins.map((e) => e.kind === 'item_grant' ? reqRow(e, e.from) : grantRow(e, e.from)), '등록된 지급처가 없어요.')}
      ${listBlock('cost', '실제로 쓰는 것', costs.map((e) => costRow(e, e.to)), n.type === 'item' ? '' : '이 재화를 비용으로 쓰는 곳이 없어요.')}
      ${listBlock('req', '가지고 있어야 하는 것', reqs.map((e) => reqRow(e, e.to)), '')}
      ${cur && cur.role ? `<p class="small muted">용도: ${esc(cur.role)}</p>` : ''}`;
  } else if (n.type === 'activity' || n.type === 'claim') {
    const outs = E.filter((e) => e.from === n.id && (e.kind === 'grant' || e.kind === 'item_grant'));
    const c = n.type === 'activity' ? p.contents[n.key] : p.claims[n.key];
    const opens = E.filter((e) => e.from === n.id && (e.kind === 'unlock' || e.kind === 'requires'));
    body = `${n.type === 'activity' && c.minutes ? `<p class="small">한 번에 성공 ${c.minutes.success}분 · 실패 ${c.minutes.fail}분${n.region_name ? ` · ${esc(n.region_name)}` : ''}</p>` : ''}
      ${n.type === 'activity' ? `<div class="pol-slot" data-pol-slot="${esc(n.key)}"></div>` : ''}
      ${listBlock('out', '주는 것', outs.map((e) => e.kind === 'item_grant' ? reqRow(e, e.to) : grantRow(e, e.to)), '주는 보상이 없어요.')}
      ${(n.conds || []).length ? `<h4>열리는 조건</h4><p class="small">${esc(n.conds.join(', '))}</p>` : ''}
      ${ATLAS.conds ? listBlock('opens', '이걸 끝내면 열리는 것', opens.map((e) => reqRow(e, e.to)), '') : ''}`;
  } else if (n.type === 'investment') {
    const costs = E.filter((e) => e.to === n.id && e.kind === 'cost');
    const reqs = E.filter((e) => e.to === n.id && e.kind === 'requires');
    const next = E.filter((e) => e.from === n.id && (e.kind === 'requires' || e.kind === 'goal_req' || e.kind === 'goal_cond'));
    const v = p.investments[n.key];
    body = `<p class="small">${esc(n.atlas.group)}${n.actor ? ` · ${esc(M.pack.actors?.[n.actor]?.name || n.actor)}` : ''}</p>
      ${listBlock('cost', '실제로 쓰는 것', costs.map((e) => costRow(e, e.from)), '비용이 없어요.')}
      ${listBlock('req', '가지고 있어야 하는 것', reqs.map((e) => reqRow(e, e.from)).concat((n.conds || []).map((c) => `<li class="muted">${esc(c)}</li>`)), '조건 없이 살 수 있어요.')}
      <p class="small muted">가지고 있어야 하는 것은 비용에 더하지 않아요.</p>
      ${ATLAS.conds || next.length < 6 ? listBlock('next', '이걸 사면 열리는 것', next.map((e) => reqRow(e, e.to)), '') : ''}
      ${(v.teaches || []).length ? `<p class="small">배우는 기술: ${esc(v.teaches.map((a) => p.actions?.[a]?.name || a).join(', '))}</p>` : ''}`;
  } else if (n.type === 'goal') {
    const need = E.filter((e) => e.to === n.id);
    body = `<p class="small">${esc(n.deadline_text)}</p><p class="small">${esc((n.conds || []).join(' · '))}</p>
      ${listBlock('need', '필요한 성장', need.map((e) => reqRow(e, e.from)), '')}
      <p class="small muted">목표 조건은 비교 중 고정이에요. 이름·설명은 계산에 쓰지 않아요.</p>`;
  }
  const curBtn = n.type === 'currency' ? `<button id="a-chart-cur">시간별 재고 보기</button><a class="btnlike" id="a-review-cur" href="#/review/wallet/${encodeURIComponent(n.key)}">재화 관리표에서 보기</a>` : '';
  return `<div class="a-dhead"><div class="small muted">${esc(ATLAS_TYPE[n.type] || n.type)}${grp ? ` · ${esc(grp)}` : ''}</div>
      <h3>${esc(n.label)}</h3><button class="link a-close" id="a-close" aria-label="상세 닫기">닫기</button></div>
    ${body}
    <div class="row a-dfoot">${curBtn}<button id="a-raw">원본 행 보기</button><button id="a-graph">그래프에서 보기</button></div>
    <details class="small a-key"><summary>내부 키 보기</summary><code>${esc(n.id)}</code></details>`;
}

function atlasFindHtml() {
  if (!ATLAS.find) return '';
  const q = ATLAS.q.trim().toLowerCase();
  const hits = q ? M.g.nodes.filter((n) => n.atlas && (String(n.label).toLowerCase().includes(q) || String(n.key).toLowerCase().includes(q))).slice(0, 30) : [];
  const colName = Object.fromEntries(ATLAS_COLS.map(([c, t]) => [c, t]));
  return `<div class="card a-find" id="a-find">
    <div class="row"><input type="search" id="a-q" placeholder="이름이나 키로 찾기 (예: 철광석, 광맥)" value="${esc(ATLAS.q)}" aria-label="표에서 찾기">
      <span class="small muted">지금 보고 있는 게임 데이터${M.did ? '(저장 안 한 수정 포함)' : ''}에서 찾아요.</span></div>
    <ul class="a-hits" id="a-hits">${hits.map((n) => `<li><button class="link" data-a-pick="${esc(n.id)}">${esc(n.label)}</button> <span class="small muted">${esc(colName[n.atlas.col])} · ${esc(n.atlas.group)}${n.atlas.origin_name ? ` · ${esc(n.atlas.origin_name)}` : ''}</span> <button class="small" data-a-pick="${esc(n.id)}">지도에서 보기</button></li>`).join('') || (q ? '<li class="muted small">찾는 항목이 없어요. 아래에서 새로 만들 수 있어요.</li>' : '')}</ul>
    ${M.ro ? '' : '<div class="row small"><span class="muted">없으면 새로 만들기:</span><button data-a-new="activity">+ 활동</button><button data-a-new="currency">+ 재화</button><button data-a-new="investment">+ 성장 항목</button></div>'}
  </div>`;
}

function atlasRender() {
  atlasLoad();
  if (M.openChart) { ATLAS.chart = true; M.openChart = false; }
  const sel = M.sel && M.sel.type === 'node' && M.nodes[M.sel.id] && M.nodes[M.sel.id].atlas ? M.nodes[M.sel.id] : null;
  if (sel && sel.atlas.col === 'goal') ATLAS.goals = true;
  const rel = atlasRelations(sel);
  const cols = ATLAS_COLS.filter(([c]) => c !== 'goal' || ATLAS.goals);
  const v = M.val || { ok: true, errors: [], warnings: [] };
  app().innerHTML = `
  <div class="maphead">
    <h1>보상·성장 지도</h1>
    ${M.ro ? '' : `<label class="f">게임<select id="m-study">${(M.studies || []).filter((x) => x.group === 'default').map((x) => `<option value="${esc(x.id)}" ${x.id === M.sid ? 'selected' : ''}>${esc(x.label)}</option>`).join('')}</select></label>`}
    <span class="small muted">${M.ro ? `<b class="ro">읽기 전용: ${esc(M.name)}</b> <a href="#/map/${esc(M.sid)}">현재 편집으로</a>` : M.did ? `변경안 「${esc(M.name)}」` : '원본을 보는 중 · 수량을 고치면 변경안이 따로 만들어져요'}</span>
    <span class="status" id="m-status"><span class="badge ${M.saved ? 'v-pass' : 'v-hold'}" data-save="${M.saved ? 'clean' : 'dirty'}">${M.saved ? '저장됨' : '저장 안 됨(브라우저에 임시 보관)'}</span>
      ${v.ok ? '' : `<span class="badge v-fail" data-val="err">확인할 항목 ${v.errors.length}</span>`}
      ${M.changes.length ? `<span class="badge v-none" id="m-changes">원본 대비 변경 ${M.changes.length}곳</span>` : ''}</span>
  </div>
  <p class="a-lead" id="a-lead">어디서 얻고 어디에 쓸까요? 궁금한 항목을 펼쳐 보세요.</p>
  ${M.recovered ? `<div class="card flash" id="m-recovered">저장하지 않은 수정을 복구했어요(${esc(M.recovered)}). <button id="m-discard">저장본으로 되돌리기</button></div>` : ''}
  <div class="toolbar row" id="a-tools">
    <button class="primary" id="a-find-btn" aria-expanded="${ATLAS.find}">표에서 찾기</button>
    <button id="a-collapse">전체 접기</button>
    <button id="a-goals" aria-pressed="${ATLAS.goals}">${ATLAS.goals ? '성장 목표 숨기기' : '성장 목표 보기'}</button>
    <button id="a-conds" aria-pressed="${ATLAS.conds}">${ATLAS.conds ? '해금 조건 숨기기' : '해금 조건 보기'}</button>
    <button id="a-chart" aria-pressed="${ATLAS.chart}">${ATLAS.chart ? '시간별 재고 닫기' : '시간별 재고 보기'}</button>
    <span class="sep"></span>
    <button id="m-undo" ${M.undo.length && !M.ro ? '' : 'disabled'}>실행 취소</button><button id="m-redo" ${M.redo.length && !M.ro ? '' : 'disabled'}>다시 실행</button>
    <button id="m-save" class="${M.saved ? '' : 'primary'}" ${M.ro || (M.saved && !M.did) ? 'disabled' : ''}>변경안 저장</button>
    <button id="a-to-graph" class="link">그래프로 편집 →</button>
  </div>
  ${mStale() ? `<div class="stale" id="a-stale">플레이 실험 결과는 수정 전 값이에요. <button id="a-rerun">변경 전후 비교 다시 실행</button> <span class="small muted">위의 지도와 수량은 바로 바뀌었어요. 확률과 행동 선택을 쓰는 결과만 다시 돌려야 해요.</span></div>` : ''}
  ${atlasFindHtml()}
  <div class="atlas ${sel ? 'with-detail' : ''} ${ATLAS.goals ? 'with-goals' : ''}" id="atlas">
    <div class="a-cols" style="--a-n:${cols.length}">
      ${cols.map(([c, t, hint], i) => `<section class="a-col" data-a-col="${c}"><header><h2>${t}${i < cols.length - 1 ? '<span class="a-arrow" aria-hidden="true">→</span>' : ''}</h2><p class="small muted">${hint}</p></header>${atlasColumnHtml(c, rel, sel)}</section>`).join('')}
    </div>
    ${sel ? `<aside class="a-detail" id="a-detail">${atlasDetailHtml(sel, rel)}</aside>` : ''}
  </div>
  ${v.ok ? '' : validationHtml()}
  ${ATLAS.chart ? `<section id="m-chart">${chartSectionHtml()}</section>` : ''}`;
  atlasBind(sel);
  if (ATLAS.chart) { bindChart(); saveChart(); }
  if (ATLAS.keepY != null) { window.scrollTo(0, ATLAS.keepY); ATLAS.keepY = null; }
}

function atlasBind(sel) {
  $$('.a-detail [data-pol-slot]').forEach((el) => polMount(el, polMapOpts(el.dataset.polSlot)));
  $$('[data-a-toggle]').forEach((b) => b.onclick = () => { const k = b.dataset.aToggle; ATLAS.open.has(k) ? ATLAS.open.delete(k) : ATLAS.open.add(k); atlasSave(); atlasRender(); });
  $$('[data-a-more]').forEach((b) => b.onclick = () => { ATLAS.more.add(b.dataset.aMore); atlasRender(); });
  $$('[data-a-pick]').forEach((b) => b.onclick = () => {
    const id = b.dataset.aPick;
    M.sel = M.sel && M.sel.id === id ? null : { type: 'node', id };
    const n = M.nodes[id];
    if (M.sel && n && n.type === 'currency') M.chart.cur = n.key;
    if (M.sel && n && n.atlas && n.atlas.col === 'goal') ATLAS.goals = true;
    ATLAS.more = new Set();
    atlasRender();
    const el = document.querySelector(`.a-detail`); if (el && window.innerWidth < 1100) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  $('#a-collapse').onclick = () => { ATLAS.open.clear(); ATLAS.more.clear(); M.sel = null; atlasSave(); atlasRender(); };
  $('#a-goals').onclick = () => { ATLAS.goals = !ATLAS.goals; atlasSave(); atlasRender(); };
  $('#a-conds').onclick = () => { ATLAS.conds = !ATLAS.conds; atlasSave(); atlasRender(); };
  $('#a-chart').onclick = () => { ATLAS.chart = !ATLAS.chart; atlasSave(); atlasRender(); if (ATLAS.chart) $('#m-chart').scrollIntoView({ behavior: 'smooth' }); };
  $('#a-find-btn').onclick = () => { ATLAS.find = !ATLAS.find; atlasRender(); const q = $('#a-q'); if (q) q.focus(); };
  const q = $('#a-q');
  if (q) q.oninput = () => { ATLAS.q = q.value; clearTimeout(ATLAS.qt); ATLAS.qt = setTimeout(() => { const pos = q.selectionStart; atlasRender(); const q2 = $('#a-q'); q2.focus(); q2.setSelectionRange(pos, pos); }, 150); };
  $$('[data-a-new]').forEach((b) => b.onclick = () => addNode(b.dataset.aNew));
  $('#a-to-graph').onclick = () => { M.view = 'graph'; sessionStorage.setItem('growthsim.mapview', 'graph'); renderMap(); };
  const rr = $('#a-rerun'); if (rr) rr.onclick = () => { ATLAS.chart = true; atlasSave(); atlasRender(); quickCompare(); };
  $('#m-undo').onclick = undo; $('#m-redo').onclick = redo;
  $('#m-save').onclick = () => mSaveDraft().catch((e) => toast(e.message));
  const ms = $('#m-study'); if (ms) ms.onchange = () => { location.hash = `#/map/${ms.value}`; };
  const disc = $('#m-discard'); if (disc) disc.onclick = async () => { localStorage.removeItem(mLsKey()); M.pack = null; M.sid = null; await viewMap(location.hash.split('/')[2], location.hash.split('/')[3]); };
  if (!sel) return;
  $('#a-close').onclick = () => { M.sel = null; atlasRender(); };
  $('#a-graph').onclick = () => { M.view = 'graph'; sessionStorage.setItem('growthsim.mapview', 'graph'); if (sel.type === 'investment' && sel.axis === 'actions') { M.expanded.add('cluster:actions'); if (sel.sub) M.expanded.add(`cluster:${sel.sub}`); } renderMap(); scrollToNode(sel.id); };
  $('#a-raw').onclick = () => atlasRaw(sel);
  const cc = $('#a-chart-cur'); if (cc) cc.onclick = () => { M.chart.cur = sel.key; ATLAS.chart = true; atlasSave(); atlasRender(); $('#m-chart').scrollIntoView({ behavior: 'smooth' }); };
  $$('#a-detail [data-a-set]').forEach((el) => el.onchange = async () => {
    const v = el.value === '' ? undefined : Number(el.value);
    if (v !== undefined && (!Number.isFinite(v) || v < 0)) { toast('0 이상의 숫자를 넣어 주세요'); return; }
    ATLAS.keepY = window.scrollY;
    await edit((p) => setPath(p, el.dataset.aSet, v), '수량 수정');
  });
}

// 원본 행: 지금 보고 있는 값(저장 안 한 수정 포함)의 데이터 행을 보여 주고, 변경안이 있으면 게임 데이터 표의 그 행으로 간다
function atlasRaw(n) {
  const coll = { activity: 'contents', claim: 'claims', currency: 'currencies', item: 'items', investment: 'investments', goal: 'goals' }[n.type];
  const row = (M.pack[coll] || {})[n.key];
  const rules = n.type === 'activity' ? Object.fromEntries(Object.entries(M.pack.reward_rules).filter(([, r]) => r.content === n.key)) : null;
  const tab = { activity: 'contents', claim: 'rules', currency: 'currencies', item: 'contents', investment: 'investments', goal: 'goals' }[n.type];
  const box = $('#entity');
  box.innerHTML = `<div class="dlg-in" role="dialog" aria-modal="true" aria-label="원본 행"><h3>원본 행 · ${esc(n.label)}</h3>
    <div class="small muted">${esc(coll)} · <code>${esc(n.key)}</code>${M.saved ? '' : ' · 저장 안 한 수정 포함'}</div>
    <pre class="a-raw">${esc(JSON.stringify(row, null, 1))}${rules ? '\n\n// 지급 규칙\n' + esc(JSON.stringify(rules, null, 1)) : ''}</pre>
    <div class="row">${M.did && !M.ro ? `<button class="primary" id="a-raw-go">게임 데이터 표에서 열기</button>` : '<span class="small muted">수량을 한 번 고치면 변경안이 만들어지고, 게임 데이터 표에서 이 행을 바로 열 수 있어요.</span>'}<button id="a-raw-close">닫기</button></div></div>`;
  box.classList.add('on');
  $('#a-raw-close').onclick = () => box.classList.remove('on');
  const go = $('#a-raw-go');
  if (go) go.onclick = () => { box.classList.remove('on'); D.tab = tab; D.q = n.key; D.cand = null; location.hash = `#/design/${M.sid}/${M.did}`; };
}
