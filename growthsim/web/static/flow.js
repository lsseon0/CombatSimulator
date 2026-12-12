// 재화 흐름 편집기(flow/1): 콘텐츠 → 아이템(지급) → 콘텐츠(소모)를 클릭으로 잇고, 선택한 아이템의 재고를 바로 본다.
// 계산(주기 미리보기)은 서버 growthsim/flow.py가 한다. 이 파일은 편집·표시만 한다.
// 다른 화면(map.js의 undo/redo/bindChart/niceStep, payout.js 등)과 함수 이름이 겹쳐도 덮어쓰지 않도록
// 전체를 즉시 실행 함수로 감싸고 viewFlow만 전역으로 내보낸다. 키·창 이벤트는 흐름 편집 화면에서만 동작한다.
(() => {
'use strict';

const F = {
  doc: null, id: null, savedJson: null, undo: [], redo: [], sel: null, item: null, res: null, err: null, seq: 0,
  meta: null, showAll: false, point: null, edit: null, catalog: {}, W: null, flows: [],
};
const FOCUS_LIMIT = 15;                                  // 콘텐츠가 이보다 많으면 선택 아이템의 생산처·사용처부터 보여 준다
const MINUS = '−';

const fmtQty = (l) => `${l.dir === 'grant' ? '+' : MINUS}${l.qty}개/회`;
const fSch = (s) => (!s ? '주기 설정 필요' : s.mode === 'every' ? `${s.every}분마다` : `${s.at}분에 한 번`);
const byId = (arr, id) => arr.find((x) => x.id === id);
const fItems = () => F.doc.items; const fContents = () => F.doc.contents; const fLinks = () => F.doc.links;
const typeLabel = (t) => (F.meta.types[t] || {}).label || t;
const needsInput = (t) => !!(F.meta.types[t] || {}).needs_input;
const regionName = (r) => (F.doc.regions || {})[r] || r;
const dirty = () => JSON.stringify(F.doc) !== F.savedJson;

function nextId(prefix, arr) {
  let n = arr.length + 1;
  while (arr.some((x) => x.id === `${prefix}${n}`)) n += 1;
  return `${prefix}${n}`;
}

function kindBadge(it) {
  if (it.kind === 'material') return `<span class="badge fk-mat" title="지역 재료: 원산지에서 나오고 어느 지역에서나 소비할 수 있습니다">지역 재료 · 원산지 ${esc(regionName(it.origin) || '미정')}</span>`;
  if (it.kind === 'progress') return '<span class="badge fk-prog">진행 지표</span>';
  return '<span class="badge fk-cur" title="공용 재화: 모든 지역이 같은 잔고를 씁니다">공용 재화</span>';
}

// ------------------------------------------------------------ 진입
async function viewFlow(a) {
  if (!F.meta) F.meta = await api('GET', '/api/flow/meta');
  if (a && a !== F.id) await openFlowDoc(a);
  else if (!a && !F.doc) newFlow(false);
  try { F.flows = await api('GET', '/api/flows'); } catch (e) { F.flows = []; }
  renderFlow();
  await refresh();
}

function setDoc(doc, id) {
  F.doc = doc; F.id = id || null; F.savedJson = id ? JSON.stringify(doc) : null; F.undo = []; F.redo = [];
  F.sel = null; F.point = null; F.edit = null; F.showAll = false; F.open = {};
  F.item = pickFocusItem(doc);
}

// 처음 볼 아이템: 생산처와 사용처가 모두 있는 것 중 연결이 가장 많은 것(큰 팩은 여기서부터 보여 준다)
function pickFocusItem(doc) {
  let best = null; let score = -1;
  for (const it of doc.items) {
    const g = doc.links.filter((l) => l.item === it.id && l.dir === 'grant').length;
    const s = doc.links.filter((l) => l.item === it.id && l.dir === 'spend').length;
    const v = Math.min(g, s) * 10000 + g + s;
    if (v > score) { score = v; best = it.id; }
  }
  return best;
}

function newFlow(render = true) {
  setDoc(clone(F.meta.empty), null);
  F.savedJson = JSON.stringify(F.doc);
  if (render) { if (location.hash !== '#/flow') location.hash = '#/flow'; else { renderFlow(); refresh(); } }
}

async function openFlowDoc(id) {
  const r = await api('GET', `/api/flows/${encodeURIComponent(id)}`);
  setDoc(r.doc, r.id);
}

// ------------------------------------------------------------ 편집 공통(실행 취소)
function mutate(fn, msg) {
  const before = JSON.stringify(F.doc);
  fn(F.doc);
  if (JSON.stringify(F.doc) === before) return;
  F.undo.push(before); if (F.undo.length > 300) F.undo.shift();
  F.redo = [];
  if (msg) toast(msg);
  renderFlow(); refresh();
}
function flowUndo() {
  if (!F.undo.length) return;
  F.redo.push(JSON.stringify(F.doc)); F.doc = JSON.parse(F.undo.pop()); fixSel(); renderFlow(); refresh(); toast('실행 취소');
}
function flowRedo() {
  if (!F.redo.length) return;
  F.undo.push(JSON.stringify(F.doc)); F.doc = JSON.parse(F.redo.pop()); fixSel(); renderFlow(); refresh(); toast('다시 실행');
}
function fixSel() {
  if (F.sel && !byId(F.sel.type === 'link' ? fLinks() : F.sel.type === 'item' ? fItems() : fContents(), F.sel.id)) F.sel = null;
  if (F.item && !byId(fItems(), F.item)) F.item = (fItems()[0] || {}).id || null;
  F.edit = null; F.point = null;
}

async function refresh() {
  const seq = ++F.seq;
  try {
    const r = await api('POST', '/api/flow/preview', { doc: F.doc });
    if (seq !== F.seq) return;
    F.res = r; F.err = null;
  } catch (e) {
    if (seq !== F.seq) return;
    F.res = null; F.err = e.data && e.data.errors ? e.data.errors.map((x) => x.message) : [e.message];
  }
  renderStatus(); renderChart(); renderDetails();
}

// ------------------------------------------------------------ 화면
function renderFlow() {
  const d = F.doc;
  const big = fContents().length > FOCUS_LIMIT;
  const study = d.study;
  app().innerHTML = `
  <div class="fl-top">
    <div class="row">
      <h1 style="margin:0">재화 흐름 편집</h1>
      <input type="text" id="f-name" value="${esc(d.name)}" aria-label="흐름 이름" maxlength="60">
      <span class="badge ${dirty() ? 'v-hold' : 'v-none'}" id="f-dirty">${F.id ? (dirty() ? '저장 안 됨' : '저장됨') : '새 흐름(저장 전)'}</span>
      <span class="small muted">조회 기간 <input type="number" id="f-horizon" min="1" value="${d.horizon}">분</span>
      <details class="fl-file" id="f-file"><summary>파일 ▾</summary><div class="fl-filemenu">
        <button id="f-new">새 흐름</button>
        <label class="f">저장한 흐름 열기<select id="f-open" aria-label="저장한 흐름 열기"><option value="">선택…</option>${F.flows.map((x) => `<option value="${esc(x.id)}" ${x.id === F.id ? 'selected' : ''}>${esc(x.name)} · ${x.contents}콘텐츠 ${x.links}연결</option>`).join('')}</select></label>
        <label class="f">기존 게임 팩 가져오기<select id="f-import" aria-label="기존 게임 팩 가져오기"><option value="">선택…</option>${F.meta.studies.map((s) => `<option value="${esc(s.id)}">${esc(s.label)}</option>`).join('')}</select></label>
      </div></details>
      <span style="flex:1"></span>
      <span class="small muted fl-other">다른 화면:
        <a href="#/map${study ? '/' + esc(study) : ''}" id="f-open-map" title="고급 도구 › 게임 팩 지도를 엽니다(이 흐름 편집과 별개 화면)">원본 게임 팩 지도 ↗</a>
        <a href="#/new${study ? '/' + esc(study) : ''}" id="f-open-sim" title="플레이 실험 › 새 실험을 엽니다(행동 선택·성공 보상 규칙 시뮬레이션)">플레이 실험 ↗</a></span>
    </div>
    <div class="row fl-bar">
      <button class="primary" id="f-add-content">+ 콘텐츠 추가</button>
      <button id="f-add-item">+ 아이템 추가</button>
      <button id="f-search">검색해서 연결</button>
      <span class="sep"></span>
      <button id="f-undo" ${F.undo.length ? '' : 'disabled'} title="실행 취소(Ctrl+Z)">↶ 실행 취소</button>
      <button id="f-redo" ${F.redo.length ? '' : 'disabled'} title="다시 실행(Ctrl+Y)">↷ 다시 실행</button>
      <span class="sep"></span>
      <button id="f-save">저장</button>
    </div>
  </div>
  ${big ? `<div class="fl-focus small" id="f-focus">큰 흐름(콘텐츠 ${fContents().length}개): ${F.showAll ? '현재 흐름의 연결도를 모두 펼쳤습니다.' : `선택한 아이템 <b>${esc((byId(fItems(), F.item) || {}).name || '-')}</b>의 생산처·사용처만 보여 줍니다.`}
    <select id="f-focus-item" aria-label="볼 아이템">${fItems().map((it) => `<option value="${esc(it.id)}" ${it.id === F.item ? 'selected' : ''}>${esc(it.name)}</option>`).join('')}</select>
    <button id="f-showall">${F.showAll ? '선택 아이템만 보기' : '현재 흐름 전체 보기'}</button></div>` : ''}
  <div class="fl-dia" id="f-dia">${diagramHtml(big && !F.showAll)}</div>
  <div class="card fl-chart" id="f-chart"></div>
  <div id="f-details"></div>
  <div id="flow-dlg" class="dlg"></div>`;
  bindTop();
  bindDiagram();
  requestAnimationFrame(drawEdges);
  renderChart(); renderDetails();
}

function columns(focus) {
  const links = fLinks();
  let contents = fContents(); let items = fItems();
  if (focus) {
    const ids = new Set(links.filter((l) => l.item === F.item).map((l) => l.content));
    contents = contents.filter((c) => ids.has(c.id));
    items = items.filter((it) => it.id === F.item);
  }
  const spends = new Set(links.filter((l) => l.dir === 'spend').map((l) => l.content));
  const right = contents.filter((c) => spends.has(c.id) || needsInput(c.type));
  const left = contents.filter((c) => !right.includes(c));
  return { left, items, right };
}

function diagramHtml(focus) {
  if (!fContents().length && !fItems().length) {
    return `<div class="fl-empty" id="f-empty"><p>빈 흐름입니다.</p><p class="muted small">‘+ 콘텐츠 추가’로 생산 콘텐츠를 만들고, 지급 아이템과 수량을 연결한 뒤, 아이템 카드의 ‘+ 사용처’로 소모 콘텐츠를 붙이세요.</p>
      <button class="primary" id="f-empty-add">+ 콘텐츠 추가</button></div>`;
  }
  const { left, items, right } = columns(focus);
  return `<div class="fl-cols">
    <div class="fl-col"><div class="fl-colh">생산 콘텐츠</div>${left.map(contentCard).join('') || '<div class="muted small">없음</div>'}</div>
    <div class="fl-col fl-mid"><div class="fl-colh">아이템(재고)</div>${items.map(itemCard).join('') || '<div class="muted small">없음</div>'}</div>
    <div class="fl-col"><div class="fl-colh">소모 콘텐츠(제작·구매·강화)</div>${right.map(contentCard).join('') || '<div class="muted small">없음 — 아이템 카드의 ‘+ 사용처’로 붙입니다</div>'}</div>
  </div><svg class="fl-svg" id="f-svg"></svg><div class="fl-labels" id="f-labels"></div>`;
}

function contentCard(c) {
  const s = c.schedule; const mode = s ? s.mode : 'none';
  const sel = F.sel && F.sel.type === 'content' && F.sel.id === c.id;
  return `<div class="fl-card fl-c ${sel ? 'sel' : ''}" data-c="${esc(c.id)}" id="fc-${esc(c.id)}">
    <div class="fl-hd"><input type="text" class="fl-nm" data-cname value="${esc(c.name)}" aria-label="콘텐츠 이름" maxlength="60">
      <span class="badge v-none">${esc(typeLabel(c.type))}</span><span class="fl-ord" data-ord></span><span class="fl-st" data-st></span></div>
    <div class="fl-sch small">
      <select data-schmode aria-label="반복 여부"><option value="every" ${mode === 'every' ? 'selected' : ''}>N분마다 반복</option><option value="once" ${mode === 'once' ? 'selected' : ''}>지정 시각에 한 번</option><option value="none" ${mode === 'none' ? 'selected' : ''}>주기 설정 필요</option></select>
      ${mode === 'none' ? '' : `<input type="number" min="1" data-schval value="${mode === 'every' ? s.every : s.at}" aria-label="분"> 분${mode === 'every' ? '마다' : '에'}`}
      ${c.region ? `<span class="muted">· 지역 ${esc(regionName(c.region))}</span>` : ''}
    </div>
    ${c.note ? `<div class="small muted">${esc(c.note)}</div>` : ''}
    <div class="fl-acts"><button class="fl-main" data-addgrant>+ 지급 아이템</button><button class="link" data-addspend>+ 소모 아이템</button><button class="link danger" data-delc>삭제</button></div>
  </div>`;
}

function itemCard(it) {
  const sel = F.item === it.id;
  const s = F.res && F.res.items[it.id];
  return `<div class="fl-card fl-i ${sel ? 'sel' : ''}" data-i="${esc(it.id)}" id="fi-${esc(it.id)}">
    <div class="fl-hd"><input type="text" class="fl-nm" data-iname value="${esc(it.name)}" aria-label="아이템 이름" maxlength="60">${kindBadge(it)}</div>
    <div class="small">시작 재고 <input type="number" min="0" data-start value="${it.start}" aria-label="시작 재고"> <span class="muted" data-end>${s ? `→ 종료 ${s.end}` : ''}</span></div>
    <div class="fl-acts"><button class="fl-main" data-adduse>+ 사용처</button><button class="link" data-addprod>+ 생산처</button><button class="link" data-showi>그래프 보기</button><button class="link danger" data-deli>삭제</button></div>
  </div>`;
}

function drawEdges() {
  const dia = $('#f-dia'); const svg = $('#f-svg'); const lab = $('#f-labels');
  if (!dia || !svg) return;
  const box = dia.getBoundingClientRect();
  svg.setAttribute('width', box.width); svg.setAttribute('height', dia.scrollHeight);
  const paths = []; const labels = [];
  const pair = {};
  const res = F.res;
  for (const l of fLinks()) {
    const ce = $(`#fc-${CSS.escape(l.content)}`); const ie = $(`#fi-${CSS.escape(l.item)}`);
    if (!ce || !ie) continue;
    const cr = ce.getBoundingClientRect(); const ir = ie.getBoundingClientRect();
    const cLeft = cr.left < ir.left;
    const x1 = (cLeft ? cr.right : cr.left) - box.left; const y1 = cr.top + cr.height / 2 - box.top;
    const x2 = (cLeft ? ir.left : ir.right) - box.left;
    const k = `${l.content}|${l.item}`; pair[k] = (pair[k] || 0) + 1;
    const y2 = ir.top + ir.height / 2 - box.top + (pair[k] - 1) * 14;
    const mx = (x1 + x2) / 2;
    const sel = F.sel && F.sel.type === 'link' && F.sel.id === l.id;
    const short = res && res.skips.some((s) => s.content === l.content && l.dir === 'spend' && s.needs.some((n) => n.item === l.item && n.short > 0));
    paths.push(`<path d="M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}" class="fl-e ${l.dir} ${sel ? 'sel' : ''} ${short ? 'short' : ''}" data-l="${esc(l.id)}"/>`);
    paths.push(`<path d="M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}" class="fl-hit" data-l="${esc(l.id)}"/>`);
    const c = byId(fContents(), l.content); const it = byId(fItems(), l.item);
    const far = l.dir === 'spend' && it && it.kind === 'material' && c && c.region && it.origin && c.region !== it.origin;
    const editing = F.edit === l.id;
    labels.push(`<div class="fl-lab ${l.dir} ${sel ? 'sel' : ''} ${short ? 'short' : ''}" style="left:${mx}px;top:${(y1 + y2) / 2}px" data-lwrap="${esc(l.id)}">
      ${editing ? `<input type="number" min="1" value="${l.qty}" data-qtyin="${esc(l.id)}" aria-label="회당 수량"><button class="link danger" data-unlink="${esc(l.id)}">연결 해제</button>`
        : `<button class="fl-qty" data-qty="${esc(l.id)}" title="${l.dir === 'grant' ? '회당 지급' : '회당 소모'} — 눌러서 수량 수정">${fmtQty(l)}</button>${short ? '<span class="fl-warn" title="재고 부족으로 건너뛴 회차가 있습니다">⚠ 부족</span>' : ''}${far ? '<span class="small muted">타 지역 소비</span>' : ''}`}
    </div>`);
  }
  for (const u of F.doc.unlocks || []) {
    const ce = $(`#fc-${CSS.escape(u.content)}`); const ie = $(`#fi-${CSS.escape(u.item)}`);
    if (!ce || !ie) continue;
    const cr = ce.getBoundingClientRect(); const ir = ie.getBoundingClientRect();
    const cLeft = cr.left < ir.left;
    const x1 = (cLeft ? cr.right : cr.left) - box.left; const y1 = cr.top + 12 - box.top;
    const x2 = (cLeft ? ir.left : ir.right) - box.left; const y2 = ir.top + 12 - box.top;
    paths.push(`<path d="M${x2},${y2} L${x1},${y1}" class="fl-e unlock"><title>${esc(u.label)} — 해금 조건(계산 제외, 반복 비용 아님)</title></path>`);
  }
  svg.innerHTML = paths.join('');
  lab.innerHTML = labels.join('');
  $$('[data-l]', svg).forEach((p) => { p.onclick = () => selectLink(p.dataset.l); });
  $$('[data-qty]', lab).forEach((b) => { b.onclick = (e) => { e.stopPropagation(); F.sel = { type: 'link', id: b.dataset.qty }; F.edit = b.dataset.qty; drawEdges(); const i = $(`[data-qtyin="${CSS.escape(b.dataset.qty)}"]`); if (i) { i.focus(); i.select(); } }; });
  $$('[data-qtyin]', lab).forEach((i) => {
    const id = i.dataset.qtyin;
    const commit = () => {
      const v = Number(i.value); F.edit = null;
      if (!Number.isInteger(v) || v < 1) { toast('회당 수량은 1 이상의 정수'); drawEdges(); return; }
      const l = byId(fLinks(), id);
      if (l && l.qty !== v) mutate((d) => { byId(d.links, id).qty = v; }); else drawEdges();
    };
    i.onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); i.onblur = null; commit(); } else if (e.key === 'Escape') { i.onblur = null; F.edit = null; drawEdges(); } };
    i.onblur = () => setTimeout(() => { if (F.edit === id && document.activeElement && !document.activeElement.closest(`[data-lwrap="${CSS.escape(id)}"]`)) commit(); }, 120);
  });
  $$('[data-unlink]', lab).forEach((b) => { b.onmousedown = (e) => e.preventDefault(); b.onclick = () => unlink(b.dataset.unlink); });
}

function selectLink(id) { F.sel = { type: 'link', id }; F.edit = id; drawEdges(); const i = $(`[data-qtyin="${CSS.escape(id)}"]`); if (i) i.focus(); }

function unlink(id) {
  F.edit = null; F.sel = null;
  const l = byId(fLinks(), id); if (!l) return;
  const c = byId(fContents(), l.content); const it = byId(fItems(), l.item);
  mutate((d) => { d.links = d.links.filter((x) => x.id !== id); }, `연결 해제: ${c ? c.name : ''} ${l.dir === 'grant' ? '→' : '←'} ${it ? it.name : ''} (아이템·다른 연결은 그대로, 실행 취소 가능)`);
}

function renderStatus() {
  const res = F.res;
  for (const c of fContents()) {
    const el = $(`#fc-${CSS.escape(c.id)}`); if (!el) continue;
    const st = res ? res.status[c.id] : null;
    const so = res ? res.settle.consumers.indexOf(c.id) : -1;
    $('[data-st]', el).innerHTML = st && st !== 'ok' ? `<span class="badge ${st === 'incomplete' ? 'v-fail' : 'v-hold'}" data-status="${st}">${esc(F.meta.status[st])}</span>` : '';
    $('[data-ord]', el).innerHTML = so >= 0 ? `<span class="badge v-none" title="같은 시각 정산 순서(소모)">정산 ${so + 1}번</span>` : '';
  }
  for (const it of fItems()) {
    const el = $(`#fi-${CSS.escape(it.id)}`); if (!el) continue;
    const s = res && res.items[it.id];
    $('[data-end]', el).textContent = s ? `→ 종료 ${s.end}` : '';
  }
  const b = $('#f-dirty'); if (b) { b.textContent = F.id ? (dirty() ? '저장 안 됨' : '저장됨') : '새 흐름(저장 전)'; b.className = `badge ${dirty() ? 'v-hold' : 'v-none'}`; }
  drawEdges();
}

// ------------------------------------------------------------ 그래프(주기 미리보기)
function renderChart() {
  const el = $('#f-chart'); if (!el) return;
  const head = `<div class="row"><b>주기 미리보기</b><span class="badge p-quick" title="${esc(F.meta.note)}">실제 플레이 시뮬레이션 아님</span>
    <label class="small muted">아이템 <select id="f-item" aria-label="그래프 아이템">${fItems().map((it) => `<option value="${esc(it.id)}" ${it.id === F.item ? 'selected' : ''}>${esc(it.name)}</option>`).join('')}</select></label></div>`;
  if (F.err) { el.innerHTML = `${head}<div class="errbox" id="f-err"><b>계산할 수 없습니다</b><ul>${F.err.map((m) => `<li>${esc(m)}</li>`).join('')}</ul></div>`; bindFlowChart(); return; }
  if (!F.res || !F.item || !F.res.items[F.item]) { el.innerHTML = `${head}<div class="muted small">아이템을 만들면 시간별 잔고가 여기에 그려집니다.</div>`; bindFlowChart(); return; }
  const s = F.res.items[F.item]; const H = F.res.horizon;
  const W = Math.max(480, (el.clientWidth || 900) - 30); const Ht = 220; const pl = 44; const pr = 16; const pt = 14; const pb = 28;
  const maxY = Math.max(1, ...s.steps.map((p) => p[1]), ...s.timeline.flatMap((t) => t.skips.map((k) => k.need)));
  const x = (t) => pl + (t / H) * (W - pl - pr); const y = (v) => pt + (1 - v / maxY) * (Ht - pt - pb);
  let d = `M${x(0)},${y(s.steps[0][1])}`;
  for (let i = 1; i < s.steps.length; i++) d += ` H${x(s.steps[i][0])} V${y(s.steps[i][1])}`;
  d += ` H${x(H)}`;
  const tickN = flowNiceStep(H); const ticks = []; for (let t = 0; t <= H; t += tickN) ticks.push(t);
  const yStep = flowNiceStep(maxY); const yt = []; for (let v = 0; v <= maxY; v += yStep) yt.push(v);
  const pts = s.timeline.map((t) => {
    const sk = t.skips.length > 0;
    return `<g class="fl-pt ${sk ? 'skip' : ''} ${F.point === t.t ? 'on' : ''}" data-t="${t.t}" tabindex="0" role="button" aria-label="${t.t}분 상세">
      <rect x="${x(t.t) - 9}" y="${pt}" width="18" height="${Ht - pt - pb}" class="fl-ptHit"/>
      ${sk ? `<g transform="translate(${x(t.t)},${y(t.after)})"><circle r="7" class="fl-skip"/><path d="M-3,-3 L3,3 M3,-3 L-3,3" class="fl-skipx"/></g>`
        : `<circle cx="${x(t.t)}" cy="${y(t.after)}" r="4" class="fl-dot"/>`}
      <title>${t.t}분: 직전 ${t.before} · 지급 +${t.grant} · 소모 ${MINUS}${t.spend} · 잔고 ${t.after}${sk ? ` · 부족으로 건너뜀 ${t.skips.map((k) => `${esc(cName(k.content))} ${k.short}개 부족`).join(', ')}` : ''}</title></g>`;
  }).join('');
  el.innerHTML = `${head}
    <div class="fl-sum" id="f-sum"><span>총생산 <b data-k="produced">${s.produced}</b></span><span>실제 총소모 <b data-k="consumed">${s.consumed}</b></span><span>종료 잔고 <b data-k="end">${s.end}</b></span><span>시작 재고 ${s.start}</span>
      ${s.skips ? `<span class="bad" data-k="skips">⚠ 부족으로 건너뜀 ${s.skips}회 (부족 합계 ${s.short_total}개)</span>` : '<span class="muted">건너뜀 없음</span>'}</div>
    <svg class="fl-plot" id="f-plot" width="${W}" height="${Ht}" role="img" aria-label="${esc(byId(fItems(), F.item).name)} 시간별 잔고(계단형)">
      ${yt.map((v) => `<line x1="${pl}" x2="${W - pr}" y1="${y(v)}" y2="${y(v)}" class="fl-grid"/><text x="${pl - 6}" y="${y(v) + 4}" class="fl-ax" text-anchor="end">${v}</text>`).join('')}
      ${ticks.map((t) => `<text x="${x(t)}" y="${Ht - 8}" class="fl-ax" text-anchor="middle">${t}분</text>`).join('')}
      <path d="${d}" class="fl-line"/>${pts}
    </svg>
    <div id="f-point">${pointHtml(s)}</div>`;
  bindFlowChart();
}

function flowNiceStep(max) {
  const raw = max / 6; const p = 10 ** Math.floor(Math.log10(Math.max(raw, 1)));
  const m = raw / p; return Math.max(1, (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p);
}
const cName = (id) => (byId(fContents(), id) || {}).name || id;
const iName = (id) => (byId(fItems(), id) || {}).name || id;

function pointHtml(s) {
  if (F.point == null) return '<div class="small muted">그래프의 점을 누르면 그 시점의 거래(직전 잔고 · 지급 · 소모 · 잔고)와 건너뛴 원인을 봅니다.</div>';
  const t = s.timeline.find((x) => x.t === F.point);
  if (!t) return '';
  const rows = F.res.ledger.filter((r) => r.t === t.t && r.item === F.item);
  const nxt = (cid) => { const c = byId(fContents(), cid); const sch = c && c.schedule; if (!sch || sch.mode !== 'every') return '다음 예정 없음'; const n = t.t + sch.every; return n <= F.res.horizon ? `다음 예정 ${n}분에 다시 시도` : '조회 기간 안에 다음 예정 없음'; };
  return `<div class="fl-detail" id="f-detail" data-t="${t.t}"><b>${t.t}분 · ${esc(iName(F.item))}</b>
    <div class="fl-calc">직전 <b data-k="before">${t.before}</b> · 지급 <b data-k="grant">+${t.grant}</b> · 소모 <b data-k="spend">${MINUS}${t.spend}</b> · 잔고 <b data-k="after">${t.after}</b></div>
    ${rows.length ? `<table class="small"><thead><tr><th>정산</th><th>콘텐츠</th><th>거래</th><th class="num">직전</th><th class="num">변화</th><th class="num">잔고</th></tr></thead><tbody>${rows.map((r) => `<tr><td>${r.seq}</td><td>${esc(cName(r.content))}</td><td>${r.kind === 'grant' ? '지급' : '소모'}</td><td class="num">${r.before}</td><td class="num">${r.delta > 0 ? '+' : MINUS}${Math.abs(r.delta)}</td><td class="num">${r.after}</td></tr>`).join('')}</tbody></table>` : ''}
    ${t.skips.map((k) => `<div class="fl-skipmsg" data-skip="${esc(k.content)}">⚠ <b>${esc(cName(k.content))}</b> 건너뜀: ${k.needs.map((n) => `${esc(iName(n.item))} ${n.need}개 요구 · 보유 ${n.have}개${n.short ? ` → <b>${n.short}개 부족</b>` : ''}`).join(' / ')}. 회차 전체를 건너뛰어 다른 재료도 차감하지 않고 결과물도 지급하지 않았습니다. ${nxt(k.content)}.</div>`).join('')}
  </div>`;
}

function bindFlowChart() {
  const sel = $('#f-item'); if (sel) sel.onchange = (e) => { F.item = e.target.value; F.point = null; if (fContents().length > FOCUS_LIMIT && !F.showAll) renderFlow(); else { $$('.fl-i').forEach((c) => c.classList.toggle('sel', c.dataset.i === F.item)); renderChart(); } };
  $$('.fl-pt').forEach((g) => {
    const go = () => { F.point = Number(g.dataset.t); renderChart(); };
    g.onclick = go; g.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } };
  });
}

// ------------------------------------------------------------ 접어 둔 상세(정산 순서·거래 기록·검증)
function renderDetails() {
  const el = $('#f-details'); if (!el) return;
  const r = F.res;
  const open = (k) => ((F.open || {})[k] ? 'open' : '');
  const cons = r ? r.settle.consumers : [];
  el.innerHTML = `
  <details class="card" id="f-order" ${open('order')}><summary>같은 시각 정산 순서 <span class="small muted">— 순수 생산을 먼저 지급하고, 소모 콘텐츠는 이 순서로 재고를 씁니다(저장됨)</span></summary>
    ${r ? `<div class="small">먼저 지급: ${r.settle.producers.map((c) => esc(cName(c))).join(', ') || '없음'}</div>
    <ol class="fl-orderlist">${cons.map((c, i) => `<li data-oc="${esc(c)}">${esc(cName(c))} <button class="link" data-up="${esc(c)}" ${i ? '' : 'disabled'}>↑</button><button class="link" data-down="${esc(c)}" ${i < cons.length - 1 ? '' : 'disabled'}>↓</button></li>`).join('') || '<li class="muted">소모 콘텐츠 없음</li>'}</ol>` : ''}
  </details>
  <details class="card" id="f-ledger" ${open('ledger')}><summary>시점별 상세(거래 기록) <span class="small muted">— 그래프·요약과 같은 기록</span></summary>
    ${r && F.item && r.items[F.item] ? tw(`<table class="small"><thead><tr><th class="num">분</th><th class="num">직전</th><th class="num">지급</th><th class="num">소모</th><th class="num">잔고</th><th>건너뜀</th></tr></thead><tbody>${r.items[F.item].timeline.map((t) => `<tr><td class="num">${t.t}</td><td class="num">${t.before}</td><td class="num">+${t.grant}</td><td class="num">${MINUS}${t.spend}</td><td class="num">${t.after}</td><td>${t.skips.map((k) => `${esc(cName(k.content))} ${k.short}개 부족`).join(', ')}</td></tr>`).join('')}</tbody></table>`) : ''}
  </details>
  <details class="card" id="f-valid" ${open('valid')}><summary>검증 상세 <span class="small muted">— 콘텐츠 상태·해금 조건(계산 제외)·계산 규칙</span></summary>
    <div class="small muted">${esc(F.meta.note)} 이 화면에는 시드·코호트가 없습니다(같은 입력이면 항상 같은 결과).</div>
    ${r ? `<table class="small"><thead><tr><th>콘텐츠</th><th>종류</th><th>주기</th><th>상태</th></tr></thead><tbody>${fContents().map((c) => `<tr><td>${esc(c.name)}</td><td>${esc(typeLabel(c.type))}</td><td>${esc(fSch(c.schedule))}</td><td>${esc(F.meta.status[r.status[c.id]])}</td></tr>`).join('')}</tbody></table>` : ''}
    ${(F.doc.unlocks || []).length ? `<div class="small">기존 팩의 해금 조건 ${F.doc.unlocks.length}개는 반복 비용이 아니므로 계산하지 않습니다(점선).</div>` : ''}
  </details>`;
  $$('details', el).forEach((dt) => { dt.ontoggle = () => { F.open = { ...(F.open || {}), [dt.id.slice(2)]: dt.open }; }; });
  $$('[data-up]', el).forEach((b) => { b.onclick = () => moveOrder(b.dataset.up, -1); });
  $$('[data-down]', el).forEach((b) => { b.onclick = () => moveOrder(b.dataset.down, 1); });
}

function moveOrder(cid, dir) {
  const cons = F.res.settle.consumers.slice(); const i = cons.indexOf(cid); const j = i + dir;
  if (i < 0 || j < 0 || j >= cons.length) return;
  [cons[i], cons[j]] = [cons[j], cons[i]];
  mutate((d) => { const rest = d.contents.map((c) => c.id).filter((x) => !cons.includes(x)); d.order = [...cons, ...rest]; }, '정산 순서를 바꿨습니다');
}

// ------------------------------------------------------------ 바인딩
function bindTop() {
  $('#f-name').onchange = (e) => { const v = e.target.value.trim(); if (v) mutate((d) => { d.name = v; }); };
  $('#f-horizon').onchange = (e) => { const v = Number(e.target.value); if (Number.isInteger(v) && v >= 1) mutate((d) => { d.horizon = v; }); else toast('조회 기간은 1 이상의 정수(분)'); };
  $('#f-add-content').onclick = () => openWizard({ mode: 'content', step: 'type' });
  $('#f-add-item').onclick = () => openWizard({ mode: 'item', step: 'newitem' });
  $('#f-search').onclick = () => openWizard({ mode: 'search', step: 'search', q: '' });
  $('#f-undo').onclick = flowUndo; $('#f-redo').onclick = flowRedo;
  $('#f-save').onclick = saveFlow;
  $('#f-open').onchange = (e) => { if (!e.target.value) return; if (dirty() && !confirm('저장하지 않은 변경이 있습니다. 다른 흐름을 열까요?')) { e.target.value = F.id || ''; return; } F.id = null; location.hash = `#/flow/${e.target.value}`; };
  $('#f-new').onclick = () => { if (dirty() && !confirm('저장하지 않은 변경이 있습니다. 새 흐름을 만들까요?')) return; newFlow(); };
  $('#f-import').onchange = async (e) => {
    const sid = e.target.value; if (!sid) return;
    if (dirty() && !confirm('저장하지 않은 변경이 있습니다. 기존 팩을 열까요?')) { e.target.value = ''; return; }
    try { const doc = await api('GET', `/api/flow/import?study=${encodeURIComponent(sid)}`); setDoc(doc, null); F.savedJson = null; if (location.hash !== '#/flow') history.replaceState(null, '', '#/flow'); renderFlow(); refresh(); toast('기존 팩을 열었습니다. 주기를 알 수 없는 콘텐츠는 ‘주기 설정 필요’입니다'); } catch (err) { toast(err.message); }
  };
  const fi = $('#f-focus-item'); if (fi) fi.onchange = (e) => { F.item = e.target.value; F.point = null; renderFlow(); refresh(); };
  const sa = $('#f-showall'); if (sa) sa.onclick = () => { F.showAll = !F.showAll; renderFlow(); refresh(); };
  const ea = $('#f-empty-add'); if (ea) ea.onclick = () => openWizard({ mode: 'content', step: 'type' });
}

function bindDiagram() {
  $$('.fl-c').forEach((el) => {
    const id = el.dataset.c;
    el.onclick = (e) => { if (e.target.closest('button,input,select')) return; F.sel = { type: 'content', id }; $$('.fl-card').forEach((c) => c.classList.toggle('sel', c === el)); };
    $('[data-cname]', el).onchange = (e) => { const v = e.target.value.trim(); if (v) mutate((d) => { byId(d.contents, id).name = v; }); };
    $('[data-schmode]', el).onchange = (e) => {
      const m = e.target.value; const c = byId(fContents(), id); const cur = c.schedule;
      const v = cur ? (cur.every || cur.at) : 10;
      mutate((d) => { byId(d.contents, id).schedule = m === 'none' ? null : m === 'every' ? { mode: 'every', every: v } : { mode: 'once', at: v }; });
    };
    const sv = $('[data-schval]', el);
    if (sv) sv.onchange = (e) => { const v = Number(e.target.value); if (!Number.isInteger(v) || v < 1) { toast('시간은 1분 이상(0분에는 시작 재고만)'); return; } mutate((d) => { const s = byId(d.contents, id).schedule; if (s.mode === 'every') s.every = v; else s.at = v; }); };
    $('[data-addgrant]', el).onclick = () => openWizard({ mode: 'fromContent', content: id, dir: 'grant', step: 'pickitem', q: '' });
    $('[data-addspend]', el).onclick = () => openWizard({ mode: 'fromContent', content: id, dir: 'spend', step: 'pickitem', q: '' });
    $('[data-delc]', el).onclick = () => { const c = byId(fContents(), id); mutate((d) => { d.contents = d.contents.filter((x) => x.id !== id); d.links = d.links.filter((l) => l.content !== id); d.order = (d.order || []).filter((x) => x !== id); d.unlocks = (d.unlocks || []).filter((u) => u.content !== id); }, `콘텐츠 삭제: ${c.name} (아이템은 그대로, 실행 취소 가능)`); };
  });
  $$('.fl-i').forEach((el) => {
    const id = el.dataset.i;
    el.onclick = (e) => { if (e.target.closest('button,input,select')) return; showItem(id); };
    $('[data-iname]', el).onchange = (e) => { const v = e.target.value.trim(); if (v) mutate((d) => { byId(d.items, id).name = v; }); };
    $('[data-start]', el).onchange = (e) => { const v = Number(e.target.value); if (!Number.isInteger(v) || v < 0) { toast('시작 재고는 0 이상의 정수'); return; } mutate((d) => { byId(d.items, id).start = v; }); };
    $('[data-addprod]', el).onclick = () => openWizard({ mode: 'fromItem', item: id, dir: 'grant', step: 'pickcontent', q: '' });
    $('[data-adduse]', el).onclick = () => openWizard({ mode: 'fromItem', item: id, dir: 'spend', step: 'pickcontent', q: '' });
    $('[data-showi]', el).onclick = () => showItem(id);
    $('[data-deli]', el).onclick = () => { const it = byId(fItems(), id); mutate((d) => { d.items = d.items.filter((x) => x.id !== id); d.links = d.links.filter((l) => l.item !== id); d.unlocks = (d.unlocks || []).filter((u) => u.item !== id); }, `아이템 삭제: ${it.name} (콘텐츠는 그대로, 실행 취소 가능)`); };
  });
}

function showItem(id) {
  F.item = id; F.point = null; F.sel = { type: 'item', id };
  if (fContents().length > FOCUS_LIMIT && !F.showAll) { renderFlow(); return; }
  $$('.fl-i').forEach((c) => c.classList.toggle('sel', c.dataset.i === id));
  renderChart(); renderDetails();
}

async function saveFlow() {
  try {
    const r = await api('POST', '/api/flows', { id: F.id, doc: F.doc });
    F.id = r.id; F.doc = r.doc; F.savedJson = JSON.stringify(r.doc);
    F.flows = await api('GET', '/api/flows');
    if (location.hash !== `#/flow/${r.id}`) history.replaceState(null, '', `#/flow/${r.id}`);
    renderFlow(); refresh(); toast(`저장했습니다: ${r.name}`);
  } catch (e) { toast(e.data && e.data.errors ? `저장 안 됨: ${e.data.errors[0].message}` : e.message); }
}

window.addEventListener('keydown', (e) => {
  if (currentPage() !== 'flow' || !F.doc) return;
  if (e.target.closest && e.target.closest('input,select,textarea')) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); if (e.shiftKey) flowRedo(); else flowUndo(); }
  else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y') { e.preventDefault(); flowRedo(); }
  else if ((e.key === 'Delete' || e.key === 'Backspace') && F.sel && F.sel.type === 'link') { e.preventDefault(); unlink(F.sel.id); }
});
window.addEventListener('resize', () => { if (currentPage() === 'flow' && $('#f-svg')) { drawEdges(); renderChart(); } });
window.addEventListener('beforeunload', (e) => { if (currentPage() === 'flow' && F.doc && F.id && dirty()) { e.preventDefault(); e.returnValue = ''; } });

// ------------------------------------------------------------ 추가 마법사(클릭만으로)
const SCHED_PRESETS = [5, 10, 15, 20, 30, 60];
const QTY_PRESETS = [1, 2, 3, 4, 5, 6, 8, 10, 20];

function openWizard(w) { F.W = w; renderWizard(); }
function closeWizard() { F.W = null; const d = $('#flow-dlg'); if (d) { d.classList.remove('on'); d.innerHTML = ''; } }

function renderWizard() {
  const W = F.W; const dlg = $('#flow-dlg'); if (!W || !dlg) return;
  let title = ''; let body = '';
  const typeBtns = () => `<div class="fl-choices">${Object.entries(F.meta.types).map(([k, v]) => `<button data-type="${k}" class="${v.needs_input ? 'fl-need' : ''}">${esc(v.label)}${v.needs_input ? '<span class="small muted"> (재료 소모)</span>' : ''}</button>`).join('')}</div>`;
  const schedBtns = () => `<div class="fl-choices">${SCHED_PRESETS.map((n) => `<button data-every="${n}">${n}분마다</button>`).join('')}</div>
    <div class="row small"><span>직접: <input type="number" min="1" id="w-every" value="12">분마다 <button data-every-custom>확인</button></span>
    <span>지정 시각에 한 번: <input type="number" min="1" id="w-at" value="10">분 <button data-once>확인</button></span>
    <button class="link" data-nosched>나중에 정하기(주기 설정 필요)</button></div>`;
  const qtyBtns = () => `<div class="fl-choices">${QTY_PRESETS.map((n) => `<button data-qtyp="${n}">${n}개</button>`).join('')}</div>
    <div class="row small">직접: <input type="number" min="1" id="w-qty" value="1">개 <button data-qty-custom>확인</button></div>`;
  const itemName = W.item ? iName(W.item) : W.newItem ? W.newItem.name : '';
  const dirWord = W.dir === 'grant' ? '지급' : '소모';
  if (W.mode === 'content' && W.step === 'type') { title = '콘텐츠 추가 — 종류'; body = typeBtns(); }
  else if (W.step === 'schedule') { title = `${esc(typeLabel(W.type))} — 실행 주기`; body = `<div class="small muted">0분에는 시작 재고만 있습니다. ‘5분마다’의 첫 실행은 5분입니다.</div>${schedBtns()}`; }
  else if (W.mode === 'fromItem' && W.step === 'pickcontent') {
    const q = (W.q || '').trim();
    const ex = fContents().filter((c) => !q || c.name.includes(q));
    title = `${esc(itemName)}의 ${W.dir === 'grant' ? '생산처' : '사용처'} 추가`;
    body = `<h3>새 콘텐츠</h3>${typeBtns()}<h3>기존 콘텐츠에 연결</h3><input type="text" id="w-q" placeholder="콘텐츠 검색" value="${esc(W.q || '')}">
      <div class="fl-choices">${ex.map((c) => `<button data-pickc="${esc(c.id)}">${esc(c.name)} <span class="small muted">${esc(typeLabel(c.type))} · ${esc(fSch(c.schedule))}</span></button>`).join('') || '<span class="muted small">없음</span>'}</div>`;
  } else if ((W.mode === 'fromContent' && W.step === 'pickitem') || (W.mode === 'item' && W.step === 'newitem')) {
    const q = (W.q || '').trim();
    const ex = fItems().filter((it) => !q || it.name.includes(q));
    title = W.mode === 'item' ? '아이템 추가' : `${esc(cName(W.content))}의 ${dirWord} 아이템 추가`;
    const regs = Object.entries(F.doc.regions || {});
    body = `${W.mode === 'item' ? '' : `<h3>기존 아이템(같은 재고에 합산)</h3><input type="text" id="w-q" placeholder="아이템 검색" value="${esc(W.q || '')}">
      <div class="fl-choices">${ex.map((it) => `<button data-picki="${esc(it.id)}">${esc(it.name)} ${kindBadge(it)}</button>`).join('') || '<span class="muted small">없음</span>'}</div>`}
      <h3>새 아이템</h3><div class="row"><label class="f">이름<input type="text" id="w-iname" value="${esc(W.iname || '')}" placeholder="예: 광석" maxlength="60"></label>
      <label class="f">분류<select id="w-ikind"><option value="material">지역 재료(원산지)</option><option value="currency">공용 재화</option><option value="progress">진행 지표</option></select></label>
      <label class="f" id="w-origin-wrap">원산지<select id="w-origin">${regs.map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join('')}<option value="__new">새 지역…</option></select></label>
      <label class="f" id="w-newreg-wrap">새 지역 이름<input type="text" id="w-newreg" value="${regs.length ? '' : '1지역'}" maxlength="30"></label>
      <button class="primary" data-newitem>${W.mode === 'item' ? '추가' : '다음: 수량'}</button></div>`;
  } else if (W.step === 'qty') {
    const what = W.mode === 'fromItem' ? (W.pickc ? cName(W.pickc) : `${typeLabel(W.type)}(${fSch(W.schedule)})`) : cName(W.content);
    title = `${esc(what)} — 회당 ${dirWord} 수량 (${esc(itemName)})`; body = qtyBtns();
  } else if (W.mode === 'search') {
    title = '기존 콘텐츠·아이템 검색';
    const q = (W.q || '').trim();
    const sid = W.study || F.doc.study || '';
    const cat = F.catalog[sid];
    const mine = [...fContents().map((c) => ({ t: 'c', o: c })), ...fItems().map((i) => ({ t: 'i', o: i }))].filter((x) => !q || x.o.name.includes(q));
    const fromCat = cat ? [...cat.contents.map((c) => ({ t: 'c', o: c })), ...cat.items.map((i) => ({ t: 'i', o: i }))].filter((x) => (!q || x.o.name.includes(q)) && !byId(x.t === 'c' ? fContents() : fItems(), x.o.id)).slice(0, 60) : [];
    body = `<input type="text" id="w-q" placeholder="이름으로 검색" value="${esc(W.q || '')}">
      <h3>이 흐름</h3><div class="fl-choices">${mine.map((x) => `<button data-goto="${x.t}:${esc(x.o.id)}">${x.t === 'c' ? '콘텐츠' : '아이템'} · ${esc(x.o.name)}</button>`).join('') || '<span class="muted small">없음</span>'}</div>
      <h3>기존 게임 팩에서 가져오기 <select id="w-study"><option value="">팩 선택…</option>${F.meta.studies.map((s) => `<option value="${esc(s.id)}" ${s.id === sid ? 'selected' : ''}>${esc(s.label)}</option>`).join('')}</select></h3>
      <div class="small muted">가져온 콘텐츠는 반복 지급선과 함께 들어오고 주기는 ‘주기 설정 필요’로 시작합니다. 같은 아이템은 하나의 재고로 합칩니다.</div>
      <div class="fl-choices">${fromCat.map((x) => `<button data-cat="${x.t}:${esc(x.o.id)}">${x.t === 'c' ? '콘텐츠' : '아이템'} · ${esc(x.o.name)}${x.t === 'i' ? ' ' + kindBadge(x.o) : ''}</button>`).join('') || (cat ? '<span class="muted small">없음</span>' : '')}</div>`;
  }
  dlg.innerHTML = `<div class="dlg-in" id="w-box"><div class="row"><h2 style="margin:0">${title}</h2><span style="flex:1"></span><button id="w-close">닫기</button></div>${body}</div>`;
  dlg.classList.add('on');
  bindWizard();
}

function bindWizard() {
  const W = F.W; const dlg = $('#flow-dlg');
  $('#w-close').onclick = closeWizard;
  dlg.onclick = (e) => { if (e.target === dlg) closeWizard(); };
  const q = $('#w-q'); if (q) { q.oninput = () => { W.q = q.value; const pos = q.selectionStart; renderWizard(); const n = $('#w-q'); n.focus(); n.setSelectionRange(pos, pos); }; }
  $$('[data-type]', dlg).forEach((b) => { b.onclick = () => { W.type = b.dataset.type; W.step = 'schedule'; renderWizard(); }; });
  const toQtyOrCreate = (sch) => { W.schedule = sch; if (W.mode === 'content') { createContent(); } else { W.step = 'qty'; renderWizard(); } };
  $$('[data-every]', dlg).forEach((b) => { b.onclick = () => toQtyOrCreate({ mode: 'every', every: Number(b.dataset.every) }); });
  const ec = $('[data-every-custom]', dlg); if (ec) ec.onclick = () => { const v = Number($('#w-every').value); if (Number.isInteger(v) && v >= 1) toQtyOrCreate({ mode: 'every', every: v }); else toast('1 이상의 정수'); };
  const on = $('[data-once]', dlg); if (on) on.onclick = () => { const v = Number($('#w-at').value); if (Number.isInteger(v) && v >= 1) toQtyOrCreate({ mode: 'once', at: v }); else toast('1분 이상(0분에는 시작 재고만)'); };
  const ns = $('[data-nosched]', dlg); if (ns) ns.onclick = () => toQtyOrCreate(null);
  $$('[data-pickc]', dlg).forEach((b) => { b.onclick = () => { W.pickc = b.dataset.pickc; W.step = 'qty'; renderWizard(); }; });
  $$('[data-picki]', dlg).forEach((b) => { b.onclick = () => { W.item = b.dataset.picki; W.step = 'qty'; renderWizard(); }; });
  const kind = $('#w-ikind');
  if (kind) {
    const sync = () => { const m = kind.value === 'material'; $('#w-origin-wrap').style.display = m ? '' : 'none'; $('#w-newreg-wrap').style.display = m && ($('#w-origin').value === '__new') ? '' : 'none'; };
    kind.onchange = sync; $('#w-origin').onchange = sync; sync();
    $('[data-newitem]', dlg).onclick = () => {
      const name = $('#w-iname').value.trim() || `아이템 ${fItems().length + 1}`;
      const k = kind.value; let origin = null; let newReg = null;
      if (k === 'material') {
        origin = $('#w-origin').value;
        if (origin === '__new') { const rn = $('#w-newreg').value.trim() || `${Object.keys(F.doc.regions || {}).length + 1}지역`; origin = nextId('r', Object.keys(F.doc.regions || {}).map((id) => ({ id }))); newReg = rn; }
      }
      W.newItem = { name, kind: k, origin, newReg };
      if (W.mode === 'item') createItemOnly(); else { W.step = 'qty'; renderWizard(); }
    };
  }
  $$('[data-qtyp]', dlg).forEach((b) => { b.onclick = () => finishLink(Number(b.dataset.qtyp)); });
  const qc = $('[data-qty-custom]', dlg); if (qc) qc.onclick = () => { const v = Number($('#w-qty').value); if (Number.isInteger(v) && v >= 1) finishLink(v); else toast('1 이상의 정수'); };
  const st = $('#w-study'); if (st) st.onchange = async () => { W.study = st.value; if (W.study && !F.catalog[W.study]) { try { F.catalog[W.study] = await api('GET', `/api/flow/import?study=${encodeURIComponent(W.study)}`); } catch (e) { toast(e.message); } } renderWizard(); };
  $$('[data-goto]', dlg).forEach((b) => { b.onclick = () => { const [t, id] = [b.dataset.goto[0], b.dataset.goto.slice(2)]; closeWizard(); if (t === 'i') showItem(id); else { F.sel = { type: 'content', id }; const el = $(`#fc-${CSS.escape(id)}`); if (el) { el.scrollIntoView({ block: 'center' }); el.classList.add('sel'); } else { F.showAll = true; renderFlow(); } } }; });
  $$('[data-cat]', dlg).forEach((b) => { b.onclick = () => importFromCatalog(W.study || F.doc.study, b.dataset.cat[0], b.dataset.cat.slice(2)); });
}

function addItemTo(d, ni) {
  if (ni.newReg) d.regions = { ...(d.regions || {}), [ni.origin]: ni.newReg };
  const id = nextId('i', d.items);
  d.items.push({ id, name: ni.name, kind: ni.kind, origin: ni.kind === 'material' ? ni.origin : null, start: 0 });
  return id;
}

function createContent() {
  const W = F.W; closeWizard();
  mutate((d) => {
    const id = nextId('c', d.contents);
    d.contents.push({ id, name: `${typeLabel(W.type)} ${d.contents.filter((c) => c.type === W.type).length + 1}`, type: W.type, region: null, schedule: W.schedule });
    d.order = [...(d.order || []), id];
    F.sel = { type: 'content', id };
  }, `콘텐츠 추가: ${typeLabel(W.type)} · ${fSch(W.schedule)} — 카드의 ‘+ 지급 아이템’으로 아이템을 연결하세요`);
}

function createItemOnly() {
  const W = F.W; closeWizard();
  mutate((d) => { const id = addItemTo(d, W.newItem); F.item = id; }, `아이템 추가: ${W.newItem.name}`);
}

function finishLink(qty) {
  const W = F.W; closeWizard();
  let msg = '';
  mutate((d) => {
    let cid = W.content || W.pickc; let iid = W.item;
    if (W.mode === 'fromItem' && !cid) {
      cid = nextId('c', d.contents);
      d.contents.push({ id: cid, name: `${typeLabel(W.type)} ${d.contents.filter((c) => c.type === W.type).length + 1}`, type: W.type, region: null, schedule: W.schedule });
      d.order = [...(d.order || []), cid];
    }
    if (!iid) iid = addItemTo(d, W.newItem);
    d.links.push({ id: nextId('l', d.links), content: cid, item: iid, dir: W.dir, qty });
    if (!F.item || W.mode === 'fromContent') F.item = iid;
    const c = byId(d.contents, cid); const it = byId(d.items, iid);
    msg = `연결: ${c.name} ${W.dir === 'grant' ? '→ 지급' : '← 소모'} ${it.name} ${qty}개/회`;
  }, null);
  toast(msg);
}

function importFromCatalog(sid, t, id) {
  const cat = F.catalog[sid]; if (!cat) return;
  mutate((d) => {
    d.regions = { ...(cat.regions || {}), ...(d.regions || {}) };
    const addItem = (iid) => { if (!byId(d.items, iid)) { const it = byId(cat.items, iid); if (it) d.items.push(clone(it)); } };
    if (t === 'i') { addItem(id); F.item = id; return; }
    const c = byId(cat.contents, id); if (!c || byId(d.contents, id)) return;
    d.contents.push(clone(c)); d.order = [...(d.order || []), id];
    for (const l of cat.links.filter((x) => x.content === id)) { addItem(l.item); if (!byId(d.links, l.id)) d.links.push(clone(l)); }
    for (const u of (cat.unlocks || []).filter((x) => x.content === id)) { addItem(u.item); d.unlocks = [...(d.unlocks || []), clone(u)]; }
    if (!d.study) d.study = sid;
  }, t === 'i' ? '아이템을 가져왔습니다' : '콘텐츠를 가져왔습니다(주기 설정 필요)');
  if (F.W) renderWizard();
}

window.viewFlow = viewFlow;
})();
