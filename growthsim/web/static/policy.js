// 보상 정책: 콘텐츠를 고르면 지급 목적과 권장량부터 보여 주고(공통 가이드), 유형별 정책·단계별 계획·검토·공유를 편집한다.
// 판정·지급 합계·변경안·비교 실행은 모두 서버(/api/content-policy/*)가 한다. 이 파일은 표시와 입력만 한다.
// 다른 화면 스크립트와 이름이 겹치지 않게 감싸고, 바깥에는 viewPolicy · polMount · polGuideDialog만 내보낸다.
(() => {
  'use strict';
  const TABS = [['guide', '콘텐츠별 가이드'], ['types', '유형별 정책'], ['plans', '단계별 계획'], ['review', '검토·공유']];
  const P = { sid: 'last_light', pid: null, pay: null, tab: 'guide', content: null, q: '', gen: 0, edits: {}, qplan: null,
    doc: null, dirty: false, ov: null, cmp: null, cmpRes: null, cmpStale: false, conflict: null, imp: null, diff: null, src: null,
    srcSel: null, staleBuf: null, bundle: null, reqKey: null };
  // 편집 버퍼는 탭마다 따로(sessionStorage): 게임 · 출처 · 정책 · 계획 ID와 판이 모두 같을 때만 되살린다.
  // 다른 탭과는 저장된 판의 선택(localStorage: 마지막 정책·계획)만 나눈다.
  const fnv = (t) => { let h = 0x811c9dc5; for (let i = 0; i < t.length; i += 1) { h ^= t.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; } return h.toString(16); };
  const srcStoreKey = () => `growthsim.policy.src.${P.sid}`;
  function loadSrc() { try { P.srcSel = JSON.parse(sessionStorage.getItem(srcStoreKey()) || 'null'); } catch (e) { P.srcSel = null; } }
  function srcBody() {
    const s = P.srcSel; if (!s) return {};
    if (s.kind === 'editing') return s.draft ? { pack: s.pack, draft: s.draft } : { pack: s.pack };
    if (s.kind === 'draft') return { draft: s.draft };
    if (s.kind === 'run') return { run: s.run, cand: s.cand };
    return {};
  }
  const srcId = () => { const s = P.srcSel; if (!s) return 'base'; if (s.kind === 'editing') return `edit-${fnv(JSON.stringify(s.pack))}`; return `${s.kind}-${s.draft || s.run || ''}-${s.cand || ''}`; };
  const qTag = () => (P.qplan ? `${P.qplan.id}.${P.qplan.revision}` : 'new');
  const bufPrefix = () => `growthsim.policy.buf.${P.sid}.${P.pid}.${P.qplan ? P.qplan.id : 'new'}.`;
  const lsKey = () => `${bufPrefix()}${P.qplan ? P.qplan.revision : 0}.${srcId()}`;
  const lastQKey = () => `growthsim.policy.lastq.${P.sid}.${P.pid}`;
  const formKey = () => `growthsim.policy.cmpform.${P.sid}.${P.pid}`;
  const STATUS_CLS = { in: 'v-pass', below: 'v-hold', above: 'v-fail', zero: 'v-hold', forbidden_hit: 'v-fail', missing_required: 'v-fail',
    no_plan: 'v-none', unlinked: 'v-none', check: 'v-hold', unbound: 'v-hold', hold: 'v-hold' };
  const num0 = (v) => (v == null ? '—' : String(v));
  const recText = (c) => { if (!c) return '기준 없음'; const lo = c.min, hi = c.max; if (lo == null && hi == null) return '수량 기준 없음'; return lo === hi ? String(lo) : `${lo ?? ''}~${hi ?? ''}`; };
  const grantText = (g, names) => Object.entries(g || {}).filter(([, v]) => v).map(([k, v]) => `${esc((names || {})[k] || k)} ${v}`).join(' · ') || '없음';

  // ------------------------------------------------------------ 저장 안 한 계획 수량(브라우저 임시 보관)
  function loadEdits() {
    try { const s = JSON.parse(sessionStorage.getItem(lsKey()) || '{}'); P.edits = s.edits || {}; P.docDraft = s.doc && s.docRev === (P.pay && P.pay.revision) ? s.doc : null; } catch (e) { P.edits = {}; P.docDraft = null; }
    // 같은 계획의 다른(이전) 판을 기준으로 입력한 값: 자동으로 넣지 않고 비교부터 보여 준다(낡은 판 = 충돌)
    P.staleBuf = null;
    const pre = bufPrefix();
    for (let i = 0; i < sessionStorage.length; i += 1) {
      const k = sessionStorage.key(i);
      if (!k || !k.startsWith(pre) || k === lsKey() || !k.endsWith(`.${srcId()}`)) continue;
      try { const s = JSON.parse(sessionStorage.getItem(k)); if (s && s.edits && Object.keys(s.edits).length) P.staleBuf = { key: k, rev: Number(k.slice(pre.length).split('.')[0]), edits: s.edits }; } catch (e) { /* 무시 */ }
    }
  }
  function saveEdits() { sessionStorage.setItem(lsKey(), JSON.stringify({ edits: P.edits, doc: P.dirty ? P.doc : null, docRev: P.pay && P.pay.revision })); }
  function clearEdits() { sessionStorage.removeItem(lsKey()); P.edits = {}; }
  function mergedQ() {
    const out = JSON.parse(JSON.stringify((P.qplan && P.qplan.quantities) || {}));
    for (const [c, m] of Object.entries(P.edits)) for (const [k, v] of Object.entries(m)) { out[c] = out[c] || {}; if (v === null) delete out[c][k]; else out[c][k] = v; }
    return out;
  }

  // ------------------------------------------------------------ 공통 가이드 카드(지도·표·흐름·정책 화면이 같이 씀)
  function guideHtml(g, opt = {}) {
    if (!g) return '';
    const s = g.summary || {};
    const names = {}; g.lines.forEach((l) => { names[l.item] = l.item_name; });
    const main = g.lines.filter((l) => l.criterion);
    const rest = g.lines.filter((l) => !l.criterion);
    const ro = opt.ro || !g.policy;
    const head = `<div class="pol-head small muted" data-pol-head>${esc(s.head || '')}</div>`;
    if (!g.linked) {
      return `<div class="pol-card" data-pol="${esc(g.content.id)}">${head}
        <div class="warn small" data-pol-unlinked>${esc(g.policy_none || '정책 미연결: 이 콘텐츠에 맞는 지급 유형·계획이 없어요.')}
          ${opt.ro ? '' : ` <a href="#/policy/plans/${encodeURIComponent(g.content.id)}" class="btnlike" data-pol-link>정책 연결</a>`}</div>
        ${rest.length ? `<div class="small">지금 지급(기준 없음): ${rest.map((l) => `${esc(l.item_name)} ${num0(l.current)} <span class="muted">${esc(l.when_label)}</span>`).join(' · ')}</div>` : ''}</div>`;
    }
    const tpTxt = (l) => (l.timepoint && l.timepoint.multi ? `<div class="small muted" data-pol-tp>같은 시점 합계 ${num0(l.timepoint.current)} → ${num0(l.timepoint.planned)}</div>` : '');
    const rows = main.map((l) => `<tr data-pol-line="${esc(l.key)}">
        <td>${esc(l.item_name)} <span class="tag">${esc(l.item_class || '')}</span></td><td class="small">${esc(l.when_label)}${l.role !== 'recommended' ? ` · <b>${esc(l.role_label)}</b>` : ''}</td>
        <td class="num" data-pol-cur>${num0(l.current)}${tpTxt(l)}</td><td class="num" data-pol-rec>${esc(recText(l.criterion))}${l.criterion && l.criterion.original ? `<div class="small muted">원래 기준 ${esc(recText(l.criterion.original))}</div>` : ''}</td>
        <td class="num">${ro || !opt.inPolicy || l.status === 'check' ? `<span data-pol-plan>${num0(l.planned)}</span>` : `<input type="number" min="0" step="1" class="pol-in" data-pol-in="${esc(l.key)}" data-pol-c="${esc(g.content.id)}" value="${l.plan_set ? l.planned : ''}" placeholder="${l.current ?? ''}" aria-label="${esc(l.item_name)} 계획 수량">`}</td>
        <td class="num" data-pol-dev>${l.deviation == null ? '—' : (l.deviation > 0 ? '+' : '') + l.deviation}</td>
        <td><span class="badge ${STATUS_CLS[l.status] || 'v-none'}" data-pol-status="${esc(l.status)}">${esc(l.status_label)}</span></td></tr>`).join('');
    const keep = rest.filter((l) => l.current);
    const P0 = g.payout.current, P1 = g.payout.planned;
    const pay = (p, k) => grantText(p[k], names);
    const cum = (p) => (p.cumulative || []).map((c, i) => `<div data-cum="${i + 1}">${i + 1}회 ${grantText(c, names)}</div>`).join('');
    const changed = (g.changed || []).length;
    const qtag = g.qplan ? `<div class="small" data-pol-qplan="${esc(g.qplan.id)}" data-pol-qrev="${g.qplan.revision}">수량 계획 「${esc(g.qplan.name)}」 ${g.qplan.revision}판 · 출처 ${esc((g.source || {}).label || '')}</div>` : (g.source ? `<div class="small muted" data-pol-src>출처 ${esc(g.source.label)}</div>` : '');
    const dir = g.type ? `<div class="small pol-dir" data-pol-dir><b>지급 방향</b> ${esc(g.type.guide || '—')} <span class="muted">· 유형 ${esc(g.type.name)}${g.stage ? ` · 단계 ${esc(g.stage.name)}` : ''}</span>${opt.inPolicy && !ro ? ` · <a href="#/policy/plans/${encodeURIComponent(g.content.id)}" data-pol-plan-link>이 콘텐츠의 계획 바로가기</a>` : ''}</div>` : '';
    return `<div class="pol-card" data-pol="${esc(g.content.id)}">${head}${qtag}${dir}
      <div class="pol-goal" data-pol-goal><b>지급 목적</b> ${esc(s.goal || '')}</div>
      ${s.reason ? `<div class="small" data-pol-reason>${esc(s.reason)}</div>` : ''}
      ${s.diff ? `<div class="pol-diff" data-pol-diff><b>${esc(s.diff)}</b>${changed ? ' <span class="small muted">(계획 · 원본 데이터는 그대로)</span>' : ''}</div>` : ''}
      ${main.length ? tw(`<table class="pol-lines"><thead><tr><th>품목</th><th>지급 시점</th><th class="num">현행</th><th class="num">권장</th><th class="num">계획</th><th class="num">차이</th><th>판정</th></tr></thead><tbody>${rows}</tbody></table>`) : '<p class="small muted">이 콘텐츠의 계획에 수량 기준이 없어요(문구 목표만 있음 · 직접 검토).</p>'}
      ${keep.length ? `<div class="small" data-pol-keep>그 밖의 지급(정책 기준 없음 · 그대로 유지): ${keep.map((l) => `${esc(l.item_name)} ${num0(l.current)}${l.plan_set && l.planned !== l.current ? `→${num0(l.planned)}` : ''} <span class="muted">${esc(l.when_label)}</span>`).join(' · ')}</div>` : ''}
      <div class="small muted" data-pol-note>재료 확보와 실제 성장 완료는 달라요: 이 재료가 모여도 골드·선행 조건이 모자라면 성장은 늦어질 수 있어요. 실제 완료는 「기준과 비교」 실행 결과로 봐요.</div>
      ${(g.quantity_mismatch) ? `<div class="warn small">${esc(g.quantity_mismatch.message)}</div>` : ''}
      ${(g.quantity_errors || []).length ? `<div class="errbox small">${g.quantity_errors.map((e) => esc(e.message)).join('<br>')}</div>` : ''}
      <details class="pol-more" ${opt.open ? 'open' : ''}><summary class="small">처음·반복·다음 회차 실제 합계</summary>
        ${tw(`<table class="small" data-pol-pay><thead><tr><th></th><th>현행</th><th>계획</th></tr></thead><tbody>
          <tr data-pay-row="first"><td>계정 첫 성공</td><td>${pay(P0, 'first')}${P0.first_items.length ? ` + ${esc(P0.first_items.join(', '))}` : ''}</td><td>${pay(P1, 'first')}${P1.first_items.length ? ` + ${esc(P1.first_items.join(', '))}` : ''}</td></tr>
          <tr data-pay-row="repeat"><td>같은 회차 재성공</td><td>${pay(P0, 'repeat')}</td><td>${pay(P1, 'repeat')}</td></tr>
          ${P0.campaign ? `<tr data-pay-row="next"><td>다음 회차 첫 성공</td><td>${pay(P0, 'next_cycle_first')}</td><td>${pay(P1, 'next_cycle_first')}</td></tr>` : ''}
          <tr data-pay-row="cum"><td>같은 회차 누적</td><td>${cum(P0)}</td><td>${cum(P1)}</td></tr></tbody></table>`)}
        <div class="small muted">실패·성공 0회에는 추가 지급이 없어요. 아이템은 이미 가지면 다시 주지 않아요. 별도 수령 ${g.claims_excluded}건(레벨·보급 실적)은 활동 자동 지급에 넣지 않았어요.</div>
        ${[...(P0.check || []), ...(P0.notes || [])].map((x) => `<div class="small warn">조건 확인 필요: ${esc(x)}</div>`).join('')}
      </details>
      <details class="pol-more"><summary class="small">정책 근거(유형·단계·예외)</summary>
        ${g.type ? `<div class="small"><b>${esc(g.type.name)}</b> · ${esc(g.type.goal)}<br>지급 방향: ${esc(g.type.guide)}<br>주의: ${esc(g.type.avoid)}<br>검토 지표: ${esc(g.type.metric)} · 목표: ${esc(g.type.target)} · <span class="badge v-none">${esc(g.type.check)}</span> <span class="muted">(연결: ${esc(g.type.source)})</span></div>` : ''}
        ${g.stage ? `<div class="small">단계 <b>${esc(g.stage.name)}</b> · ${esc(g.stage.goal || '')}${g.stage.from_plan ? '' : ' <span class="muted">(지역으로 추정)</span>'}</div>` : ''}
        ${g.plans.map((p) => `<div class="small">계획 <b>${esc(p.id)}</b> ${esc(p.goal)} <span class="muted">${esc(p.note)}</span></div>`).join('')}
        ${main.map((l) => `<div class="small">${esc(l.item_name)} 기준 출처: ${l.chain.map((c) => esc(`${c.label}${c.min != null || c.max != null ? ` ${recText(c)}` : ''}${c.reason ? ` · 사유 ${c.reason}` : ''}`)).join(' → ')}${l.growth ? ` · 근거 성장: ${esc(l.growth.name)} 비용 ${l.growth.cost} (${esc(l.growth.source)})` : ''}</div>`).join('')}
        ${g.policy ? `<div class="small muted">정책 ${esc(g.policy.title)} · 버전 ${esc(g.policy.version)} · ${esc(g.policy.revision)}판 · ${esc(g.source ? g.source.label : '')}</div>` : ''}
      </details>
      <details class="pol-more small"><summary>내부 ID</summary><code>${esc(g.content.id)}</code> ${main.map((l) => `<code>${esc(l.rule || l.new_rule)}</code>`).join(' ')}</details>
      ${opt.ro ? '' : `<div class="row small">${opt.inPolicy ? '' : `<a class="btnlike" href="#/policy/guide/${encodeURIComponent(g.content.id)}" data-pol-open>보상 정책에서 열기</a>`}${changed ? '<span class="muted">계획 수량은 「보상 정책」에서 저장·반영해요(원본은 안 바뀜).</span>' : ''}</div>`}
    </div>`;
  }

  // 어디서든 콘텐츠 가이드를 끼워 넣는다. 이전 요청의 늦은 응답은 버린다(빠르게 다른 항목을 눌러도 섞이지 않음).
  const mounts = new WeakMap();
  const mountCache = new Map();
  // 지도(아틀라스·인스펙터)에서 쓰는 출처: 지난 실행 스냅숏이면 그 실행, 아니면 저장 안 한 편집까지 포함한 지금 데이터
  function polMapOpts(cid) {
    const m = window.M || (typeof M !== 'undefined' ? M : null);
    if (m && m.ro) return { study: m.sid, content: cid, run: m.ro.rid, cand: m.ro.cand, title: (m.pack.contents[cid] || {}).name };
    return { study: m.sid, content: cid, pack: m.pack, title: (m.pack.contents[cid] || {}).name };
  }
  async function polMount(el, o) {
    if (!el) return;
    const tok = (mounts.get(el) || 0) + 1; mounts.set(el, tok);
    el.innerHTML = '<div class="small muted">보상 정책 불러오는 중…</div>';
    const body = { study: o.study, content: o.content };
    if (o.run) Object.assign(body, { run: o.run, cand: o.cand }); else if (o.pack) body.pack = o.pack; else if (o.draft) body.draft = o.draft;
    if (o.quantities) body.quantities = o.quantities;
    else {
      const key = `growthsim.policy.${o.study}.`;
      // 이 게임의 마지막으로 연 정책과 그 저장 안 한 계획 수량(같은 출처일 때만)
      const pid = localStorage.getItem(`growthsim.policy.last.${o.study}`);
      if (pid && !o.run) {
        body.policy = pid;
        const qid = localStorage.getItem(`growthsim.policy.lastq.${o.study}.${pid}`);   // 저장된 계획 판의 선택만 공유
        if (qid) body.qplan = qid;
      }
      void key;
    }
    let g;
    const ck = JSON.stringify(body);
    try { g = mountCache.get(ck) || await api('POST', '/api/content-policy/guide', body); } catch (e) {
      if (mounts.get(el) !== tok) return;
      if (body.policy && e.status === 404) { localStorage.removeItem(`growthsim.policy.last.${o.study}`); return polMount(el, o); }
      el.innerHTML = `<div class="small muted">보상 정책을 볼 수 없어요: ${esc(e.message)}</div>`; return;
    }
    if (mounts.get(el) !== tok) return;
    mountCache.set(ck, g); if (mountCache.size > 40) mountCache.delete(mountCache.keys().next().value);
    el.innerHTML = guideHtml(g, { ro: !!o.run || !!o.ro });
    el.dataset.polReady = g.content.id;
    const op = el.querySelector('[data-pol-open]');
    if (op) op.onclick = () => {                       // 지도·표에서 정책 화면으로: 같은 출처(저장 안 한 편집 포함)로 이어서 본다
      const sel = o.run ? { kind: 'run', run: o.run, cand: o.cand } : o.pack ? { kind: 'editing', pack: o.pack, draft: o.draft || null } : o.draft ? { kind: 'draft', draft: o.draft } : null;
      if (sel) sessionStorage.setItem(`growthsim.policy.src.${o.study}`, JSON.stringify(sel)); else sessionStorage.removeItem(`growthsim.policy.src.${o.study}`);
    };
  }

  function polGuideDialog(o) {
    dlgOpen(`<h3>보상 정책 · ${esc(o.title || o.content)}</h3><div id="pol-dlg"></div><div class="row"><button id="pol-dlg-x">닫기</button></div>`, (box, close) => {
      $('#pol-dlg-x').onclick = close; polMount($('#pol-dlg'), o);
    }, '보상 정책');
  }

  // ------------------------------------------------------------ 화면
  async function viewPolicy(tab, arg) {
    P.tab = TABS.some(([k]) => k === tab) ? tab : 'guide';
    const ss = await studies();
    const sp = location.hash.match(/[?&]study=(\w+)/);
    if (sp) P.sid = sp[1];
    if (!ss.find((x) => x.id === P.sid)) P.sid = (ss.find((x) => x.group === 'default') || ss[0]).id;
    loadSrc();
    const docs = await api('GET', `/api/content-policy/docs?study=${P.sid}`);
    P.docs = docs;
    if (!docs.length) { P.pid = null; P.pay = null; P.qplan = null; P.qplans = []; }
    const want = localStorage.getItem(`growthsim.policy.last.${P.sid}`);
    const pid = docs.some((d) => d.id === want) ? want : (docs.find((d) => !d.example) || docs[0] || {}).id;
    if (pid && (pid !== P.pid || !P.pay)) await loadDoc(pid);
    if (P.tab === 'guide' && arg) P.content = decodeURIComponent(arg);
    if (P.tab === 'plans' && arg) P.linkContent = decodeURIComponent(arg);
    render();
  }

  async function loadDoc(pid, rev) {
    P.pid = pid; P.pay = await api('GET', `/api/content-policy/doc/${encodeURIComponent(pid)}?study=${P.sid}${rev ? `&revision=${rev}` : ''}`);
    localStorage.setItem(`growthsim.policy.last.${P.sid}`, pid);
    const qs = await api('GET', `/api/content-policy/qplans?study=${P.sid}&policy=${encodeURIComponent(pid)}`);
    P.qplans = qs;
    const lq = localStorage.getItem(lastQKey());
    const pickQ = qs.find((x) => x.id === lq) || qs[0];
    P.qplan = pickQ ? await api('GET', `/api/content-policy/qplan/${pickQ.id}?study=${P.sid}`) : null;
    if (P.qplan) localStorage.setItem(lastQKey(), P.qplan.id);
    loadEdits();
    P.doc = P.docDraft && !P.pay.readonly ? P.docDraft : clone(P.pay.doc);
    P.dirty = !!(P.docDraft && !P.pay.readonly);
    P.recovered = P.dirty || Object.keys(P.edits).length > 0;
    P.ov = null; P.conflict = null; P.diff = null;
    try { P.cmp = JSON.parse(sessionStorage.getItem(`growthsim.policy.cmp.${P.sid}.${P.pid}`) || 'null'); } catch (e) { P.cmp = null; }
  }

  const ro = () => !P.pay || P.pay.readonly || (P.srcSel && P.srcSel.kind === 'run');

  function headerHtml() {
    const d = P.pay ? P.pay.doc : null;
    const st = d && d.review ? d.review.state : 'draft';
    const opts = (P.docs || []).map((x) => `<option value="${esc(x.id)}" ${x.id === P.pid ? 'selected' : ''}>${esc(x.title)}${x.example ? ' [예시 · 읽기 전용]' : ''} · ${esc(x.version || '')} · ${x.revision}판</option>`).join('');
    return `<div class="row"><h1>보상 정책</h1>
      <label class="f grow">정책 문서<select id="pol-doc">${opts}</select></label>
      ${P.pay && P.pay.example ? '<button class="primary" id="pol-clone">사본 만들어 편집</button>' : ''}</div>
      <div class="small" id="pol-meta">${d ? `${esc(d.title)} · 버전 ${esc(d.version)} · ${P.pay.revision}판 · <span class="badge v-none" data-pol-state="${esc(st)}">${esc(P.pay.labels.review[st] || st)}</span>
        · 게임 데이터 ${esc(d.pack.id)} ${esc(d.pack.version)}${d.pack.sha256 ? ` · 해시 ${esc(d.pack.sha256.slice(0, 12))}` : ''}
        ${P.pay.readonly ? ' · <b>읽기 전용</b>' : ''}${P.dirty ? ' · <span class="badge v-hold" data-pol-dirty>저장 안 한 정책 수정</span>' : ''}
        ${Object.keys(P.edits).length ? ` · <span class="badge v-hold" data-pol-edits>저장 안 한 계획 수량 ${Object.values(P.edits).reduce((a, m) => a + Object.keys(m).length, 0)}개</span>` : ''}
        ${P.qplan ? ` · 수량 계획 「${esc(P.qplan.name)}」 <span data-pol-qmeta="${esc(P.qplan.id)}">${P.qplan.revision}판</span>(${esc((P.qplan.source || {}).label || '')})` : ''}` : '<span id="pol-empty">이 게임에는 보상 정책이 아직 없어요.</span> <button class="primary" id="pol-first">첫 정책 만들기</button>'}</div>
      ${P.srcSel ? `<div class="card small" id="pol-src" data-src-kind="${esc(P.srcSel.kind)}">출처: <b>${esc({ editing: '지도·표에서 편집 중(저장 안 한 수정 포함)', draft: `저장한 변경안 ${P.srcSel.draft}`, run: `지난 실행 ${P.srcSel.run} · ${P.srcSel.cand}(읽기 전용)` }[P.srcSel.kind] || P.srcSel.kind)}</b> · 이 출처로 판정·계획·변경안·비교를 이어서 해요 <button id="pol-src-base">원본 기준으로 보기</button></div>` : ''}
      ${P.recovered ? `<div class="card flash small" id="pol-recovered">저장하지 않은 수정을 복구했어요(같은 계획 ${P.qplan ? P.qplan.revision + '판' : '새 계획'} · 같은 출처). <button id="pol-discard">버리기</button></div>` : ''}
      ${P.staleBuf ? `<div class="warn small" id="pol-stalebuf" data-stale-rev="${P.staleBuf.rev}"><b>이전 판(${P.staleBuf.rev}판)을 기준으로 입력한 값이 있어요. 지금 계획은 ${P.qplan ? P.qplan.revision : '-'}판이에요.</b> 자동으로 넣지 않았어요.<ul>${Object.entries(P.staleBuf.edits).flatMap(([c, m]) => Object.entries(m).map(([k, v]) => `<li>${esc(c)} ${esc(k)}: 내 입력 ${num0(v)} · 지금 판 ${num0(((P.qplan || {}).quantities || {})[c] ? P.qplan.quantities[c][k] : null)}</li>`)).join('')}</ul><button id="pol-stale-apply">비교했고 내 값으로 다시 입력</button> <button id="pol-stale-drop">버리기</button></div>` : ''}
      ${P.conflict ? `<div class="errbox" id="pol-conflict"><b>${esc(P.conflict.message)}</b>${(P.conflict.changes || []).length ? `<ul>${P.conflict.changes.slice(0, 12).map((c) => `<li>${esc(c.path)}: ${esc(JSON.stringify(c.from))} → ${esc(JSON.stringify(c.to))}</li>`).join('')}</ul>` : ''}${(P.conflict.options || []).length ? `<div class="row" id="pol-conf-opts">${P.conflict.options.map((o) => `<button data-conf-opt="${esc(o.id)}">${esc(o.label)}</button>`).join('')}</div>` : '<button id="pol-reload">최신 판 다시 불러오기(내 입력은 이전 판 입력으로 남아요)</button>'}</div>` : ''}
      ${(P.pay && P.pay.warnings || []).length ? `<details class="warn small"><summary>확인할 연결 ${P.pay.warnings.length}건(미연결·중복·모르는 ID)</summary><ul>${P.pay.warnings.map((w) => `<li>${esc(w.path)}: ${esc(w.message)}</li>`).join('')}</ul></details>` : ''}
      ${tabsHtml('pol-tabs', TABS, P.tab)}`;
  }

  function render() {
    app().innerHTML = `${headerHtml()}<div id="pol-body" role="tabpanel"></div>`;
    const sel = $('#pol-doc'); if (sel) sel.onchange = async () => { await loadDoc(sel.value); render(); };
    const cl = $('#pol-clone'); if (cl) cl.onclick = cloneDoc;
    const dc = $('#pol-discard'); if (dc) dc.onclick = () => { clearEdits(); P.doc = clone(P.pay.doc); P.dirty = false; P.recovered = false; render(); };
    const rl = $('#pol-reload'); if (rl) rl.onclick = async () => { await loadDoc(P.pid); P.conflict = null; render(); };
    const sb = $('#pol-src-base'); if (sb) sb.onclick = async () => { sessionStorage.removeItem(srcStoreKey()); P.srcSel = null; await loadDoc(P.pid); render(); };
    const sa = $('#pol-stale-apply'); if (sa) sa.onclick = () => { P.edits = P.staleBuf.edits; sessionStorage.removeItem(P.staleBuf.key); P.staleBuf = null; saveEdits(); P.ov = null; render(); };
    const sd = $('#pol-stale-drop'); if (sd) sd.onclick = () => { sessionStorage.removeItem(P.staleBuf.key); P.staleBuf = null; render(); };
    const fp = $('#pol-first'); if (fp) fp.onclick = firstPolicy;
    $$('[data-conf-opt]').forEach((b) => b.onclick = () => { const o = b.dataset.confOpt; const retry = P.retry; P.conflict = null; P.retry = null; if (o === 'cancel' || !retry) { render(); return; } retry(o); });
    bindTabs('pol-tabs', (t) => { location.hash = `#/policy/${t}${t === 'guide' && P.content ? '/' + encodeURIComponent(P.content) : ''}`; });
    if (!P.pay) { $('#pol-body').innerHTML = ''; return; }
    ({ guide: renderGuideTab, types: renderTypesTab, plans: renderPlansTab, review: renderReviewTab })[P.tab]($('#pol-body'));
  }

  async function firstPolicy() {
    try {
      const t = await api('GET', `/api/content-policy/blank?study=${P.sid}`);
      const r = await api('POST', '/api/content-policy/doc', { study: P.sid, doc: t, by: '', reason: '첫 정책 만들기' });
      P.docs = await api('GET', `/api/content-policy/docs?study=${P.sid}`);
      await loadDoc(r.doc.id); P.tab = 'types'; location.hash = '#/policy/types'; render();
      toast('첫 정책을 만들었어요. 유형 목표부터 적어 주세요');
    } catch (e) { showErr(e); }
  }

  async function cloneDoc() {
    const r = await api('POST', '/api/content-policy/doc', { study: P.sid, id: P.pid, doc: P.pay.doc, by: '', reason: '예시에서 사본 만들기' });
    toast('사본을 만들었어요. 이제 편집할 수 있어요');
    P.docs = await api('GET', `/api/content-policy/docs?study=${P.sid}`);
    await loadDoc(r.doc.id); render();
  }

  async function overview(force) {
    if (P.ov && !force) return P.ov;
    const tok = ++P.gen;
    const ov = await api('POST', '/api/content-policy/overview', { study: P.sid, policy: P.pid, quantities: mergedQ(), ...srcBody() });
    if (tok === P.gen) P.ov = ov;
    return P.ov || ov;
  }

  // ---- 콘텐츠별 가이드
  async function renderGuideTab(el) {
    el.innerHTML = '<div class="muted">불러오는 중…</div>';
    const ov = await overview();
    if (!P.content || !ov.types_list.some((t) => t.contents.includes(P.content)) && !ov.unlinked.includes(P.content)) P.content = P.content || (ov.types_list[0] || {}).contents?.[0];
    const q = P.q.trim();
    const pk = (await studyPack(P.sid)).pack;
    const nm = (c) => (pk.contents[c] || {}).name || c;
    const groups = ov.types_list.map((t) => ({ t, cs: t.contents.filter((c) => !q || nm(c).includes(q) || c.includes(q)) }));
    const unl = Object.keys(pk.contents).filter((c) => !ov.types_list.some((t) => t.contents.includes(c)));
    el.innerHTML = `<div class="pol-guide-layout">
      <aside class="pol-list"><label class="f">찾기<input id="pol-q" type="search" value="${esc(P.q)}" placeholder="콘텐츠 이름"></label>
        <div class="small muted">유형 ${ov.types} · 계획 ${ov.plans} · 콘텐츠 ${ov.contents}(연결 ${ov.linked_contents}) · 지급 규칙 ${ov.rules} · 별도 수령 ${ov.claims}</div>
        ${groups.map(({ t, cs }) => `<details open><summary><b>${esc(t.name)}</b> <span class="muted small">${cs.length}</span></summary><ul class="pol-ul">${cs.map((c) => `<li><button class="link ${c === P.content ? 'on' : ''}" data-pol-pick="${esc(c)}">${esc(nm(c))}</button>${ov.out_of_range.some((r) => r.content === c) ? ' <span class="badge v-fail small">기준 밖</span>' : ''}</li>`).join('')}</ul></details>`).join('')}
        ${unl.length ? `<details open><summary><b>정책 미연결</b> ${unl.length}</summary><ul class="pol-ul">${unl.map((c) => `<li><button class="link" data-pol-pick="${esc(c)}">${esc(nm(c))}</button></li>`).join('')}</ul></details>` : ''}
      </aside>
      <section class="pol-main"><div id="pol-guide" class="card"></div>
        <div class="row pol-bar" id="pol-actions">
          <span class="small" id="pol-nchg" data-n="${Object.values(P.edits).reduce((a, m) => a + Object.keys(m).length, 0)}">저장 안 한 계획 수량 <b>${Object.values(P.edits).reduce((a, m) => a + Object.keys(m).length, 0)}</b>개</span>
          <label class="f">수량 계획<select id="pol-qsel">${(P.qplans || []).map((x) => `<option value="${esc(x.id)}" ${P.qplan && x.id === P.qplan.id ? 'selected' : ''}>${esc(x.name)} · ${x.revision}판</option>`).join('')}<option value="" ${P.qplan ? '' : 'selected'}>(새 수량 계획)</option></select></label>
          <button class="primary" id="pol-save-q" ${Object.keys(P.edits).length ? '' : 'disabled'}>계획 수량 저장</button>
          <button id="pol-save-new">새 이름으로 저장</button>
          <button id="pol-exc">기준 밖 사유 남기기</button>
          <button id="pol-impact-btn">영향 보기</button>
          <button id="pol-draft">비교용 변경안 만들기</button>
          <a class="btnlike" href="#/policy/review" id="pol-to-cmp">기준과 비교 →</a>
          <span class="small muted">계획 수량을 바꿔도 원본·지금 지급은 그대로예요. 변경안을 만들 때만 게임 데이터 사본에 들어가요.</span></div>
        <div id="pol-msg"></div><div id="pol-imp-g"></div>
        ${ov.out_of_range.length ? `<div class="card small" id="pol-oor"><b>주요 보상 기준 밖 ${ov.out_of_range.length}건</b> ${ov.out_of_range.map((r) => `<button class="link" data-pol-pick="${esc(r.content)}">${esc(r.name)}</button> ${esc(r.item_name || r.item)} ${num0(r.planned)}(기준 ${esc(recText(r.criterion))})`).join(' · ')}</div>` : ''}
      </section></div>`;
    $$('[data-pol-pick]', el).forEach((b) => b.onclick = () => { P.content = b.dataset.polPick; history.replaceState(null, '', `#/policy/guide/${encodeURIComponent(P.content)}`); renderGuideTab(el); });
    const qi = $('#pol-q'); qi.oninput = () => { P.q = qi.value; clearTimeout(P.qt); P.qt = setTimeout(() => { renderGuideTab(el).then(() => { const x = $('#pol-q'); x.focus(); x.setSelectionRange(x.value.length, x.value.length); }); }, 200); };
    $('#pol-save-q').onclick = saveQplan;
    $('#pol-save-new').onclick = () => { const nm = prompt('새 수량 계획 이름(예: 초소장 합금 1)'); if (nm && nm.trim()) saveQplan(nm.trim()); };
    $('#pol-qsel').onchange = (e) => switchQplan(e.target.value, e.target);
    $('#pol-exc').onclick = () => exceptionDialog();
    $('#pol-draft').onclick = makeDraft;
    $('#pol-impact-btn').onclick = () => impactPreview($('#pol-imp-g'));
    await drawGuide();
  }

  // 계획 바꾸기: 저장 안 한 입력이 있으면 저장 · 따로 보관 · 취소 중에서 고른다(입력은 그 계획·판의 버퍼에만 남는다)
  async function switchQplan(id, selEl) {
    const go = async () => { P.qplan = id ? await api('GET', `/api/content-policy/qplan/${id}?study=${P.sid}`) : null; if (P.qplan) localStorage.setItem(lastQKey(), P.qplan.id); loadEdits(); P.recovered = Object.keys(P.edits).length > 0; P.ov = null; render(); };
    if (!Object.keys(P.edits).length) { await go(); return; }
    dlgOpen(`<h3>저장하지 않은 계획 수량이 있어요</h3><p class="small">지금 계획(${P.qplan ? esc(P.qplan.name) + ' ' + P.qplan.revision + '판' : '새 계획'})의 입력 ${Object.values(P.edits).reduce((a, m) => a + Object.keys(m).length, 0)}개</p>
      <div class="row"><button class="primary" id="sw-save">저장하고 바꾸기</button><button id="sw-keep">따로 보관하고 바꾸기</button><button id="sw-cancel">취소</button></div>`, (box, close) => {
      $('#sw-save').onclick = async () => { close(); if (await saveQplan()) await go(); else if (selEl) selEl.value = P.qplan ? P.qplan.id : ''; };
      $('#sw-keep').onclick = async () => { saveEdits(); close(); await go(); };
      $('#sw-cancel').onclick = () => { close(); if (selEl) selEl.value = P.qplan ? P.qplan.id : ''; };
    }, '계획 바꾸기');
  }

  async function drawGuide() {
    const box = $('#pol-guide'); if (!box || !P.content) return;
    const tok = ++P.gen;
    let g;
    const gb = { study: P.sid, policy: P.pid, content: P.content, ...srcBody() };
    if (Object.keys(P.edits).length || !P.qplan) gb.quantities = mergedQ(); else Object.assign(gb, { qplan: P.qplan.id, qplan_revision: P.qplan.revision });
    try { g = await api('POST', '/api/content-policy/guide', gb); } catch (e) { if (tok === P.gen) box.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    if (tok !== P.gen) return;                     // 다른 콘텐츠를 이미 골랐다
    P.g = g;
    box.innerHTML = guideHtml(g, { ro: ro(), inPolicy: true, open: true });
    $$('[data-pol-in]', box).forEach((inp) => inp.onchange = () => {
      const raw = inp.value.trim();
      const c = inp.dataset.polC, k = inp.dataset.polIn;
      if (raw !== '' && !(/^\d+$/.test(raw))) { inp.classList.add('bad'); $('#pol-msg').innerHTML = '<div class="errbox small" id="pol-in-err">0 이상의 정수만 넣을 수 있어요(빈칸 = 현행 유지, 0 = 지급 안 함)</div>'; return; }
      inp.classList.remove('bad'); $('#pol-msg').innerHTML = '';
      P.edits[c] = P.edits[c] || {};
      P.edits[c][k] = raw === '' ? null : Number(raw);
      saveEdits(); P.ov = null;
      const sb = $('#pol-save-q'); if (sb) sb.disabled = false;
      const nc = $('#pol-nchg'); if (nc) { const n = Object.values(P.edits).reduce((a, m) => a + Object.keys(m).length, 0); nc.dataset.n = n; nc.innerHTML = `저장 안 한 계획 수량 <b>${n}</b>개`; }
      drawGuide();
    });
  }

  // 저장 성공 여부를 호출한 쪽에 돌려준다. 409·입력 오류·연결 끊김이면 false: 변경안·비교·확정·공유를 멈추고 입력은 남긴다.
  async function saveQplan(newName) {
    const asNew = typeof newName === 'string';
    const body = { study: P.sid, policy: P.pid, policy_revision: P.pay.revision, quantities: mergedQ(), name: asNew ? newName : (P.qplan && P.qplan.name) || '수량 계획', reason: '가이드에서 계획 수량 수정', ...srcBody() };
    if (P.qplan && !asNew) Object.assign(body, { id: P.qplan.id, base_revision: P.qplan.revision });
    const before = lsKey();
    let saved;
    try { saved = await api('POST', '/api/content-policy/qplan', body); } catch (e) { showErr(e); return false; }
    sessionStorage.removeItem(before);
    P.qplan = saved; P.edits = {}; P.cmpStale = true;
    localStorage.setItem(lastQKey(), P.qplan.id);
    saveEdits(); sessionStorage.removeItem(lsKey());
    try { P.qplans = await api('GET', `/api/content-policy/qplans?study=${P.sid}&policy=${encodeURIComponent(P.pid)}`); } catch (e) { /* 목록은 다음에 */ }
    P.ov = null; P.recovered = false;
    toast(`계획 수량을 저장했어요(${P.qplan.revision}판)`); render();
    return true;
  }

  async function makeDraft() {
    if (document.querySelector('.pol-in.bad')) { $('#pol-msg').innerHTML = '<div class="errbox small" id="pol-in-err">잘못된 계획 수량을 먼저 고치세요. 변경안을 만들지 않았어요.</div>'; return; }
    try {
      if (Object.keys(P.edits).length && !(await saveQplan())) return;    // 저장이 실패하면 변경안을 만들지 않는다
      if (!P.qplan) { toast('먼저 계획 수량을 바꾸고 저장하세요'); return; }
      const r = await api('POST', '/api/content-policy/draft', { study: P.sid, policy: P.pid, qplan: P.qplan.id, qplan_revision: P.qplan.revision, require_latest: true, ...srcBody() });
      $('#pol-msg').innerHTML = `<div class="card small" id="pol-draft-ok">${r.reused ? '같은 계획으로 만든 변경안이 이미 있어요(중복 반영 안 함)' : '검증을 통과한 새 변경안을 만들었어요'}: <a href="#/map/${P.sid}/${r.draft}">지도에서 열기</a> · <a href="#/design/${P.sid}/${r.draft}">표에서 열기</a>
        <ul>${r.changed.map((c) => `<li>${esc(c.rule)} ${esc(c.item)} ${c.from} → ${c.to}</li>`).join('')}</ul>${(r.warnings || []).length ? `<div class="warn">${r.warnings.map(esc).join('<br>')}</div>` : ''}</div>`;
    } catch (e) { showErr(e); }
  }

  function showErr(e) {
    if (e.status === 409) { P.conflict = { message: e.message, changes: (e.data || {}).changes, options: (e.data || {}).options }; render(); return; }
    if (!e.status) { const m0 = $('#pol-msg') || $('#cmp-res'); if (m0) m0.insertAdjacentHTML('afterbegin', `<div class="errbox small" data-pol-err data-net-err><b>응답을 받지 못했어요(연결 끊김). 입력은 그대로 있어요.</b> 다시 시도하면 같은 요청으로 확인해요.</div>`); return; }
    const m = $('#pol-msg') || $('#cmp-res') || $('#pol-body');
    const errs = (e.data && e.data.errors) || [];
    if (m) m.insertAdjacentHTML('afterbegin', `<div class="errbox small" data-pol-err><b>${esc(e.message)}</b>${errs.length ? `<ul>${errs.slice(0, 10).map((x) => `<li>${esc(x.path || '')} ${esc(x.message)}</li>`).join('')}</ul>` : ''}</div>`);
    else toast(e.message);
  }

  // ---- 예외(기준 밖 사유)
  function exceptionDialog() {
    if (ro()) { toast('예시 정책은 사본을 만든 뒤 예외를 남길 수 있어요'); return; }
    const g = P.g; if (!g) return;
    const lines = g.lines.filter((l) => l.criterion);
    if (!lines.length) { toast('이 콘텐츠에는 수량 기준이 없어요'); return; }
    dlgOpen(`<h3>기준 밖 사유 · ${esc(g.content.name)}</h3>
      <div class="formgrid">
        <label class="f">품목·시점<select id="ex-line">${lines.map((l, i) => `<option value="${i}">${esc(l.item_name)} · ${esc(l.when_label)} (기준 ${esc(recText(l.criterion))}, 계획 ${num0(l.planned)})</option>`).join('')}</select></label><div></div>
        <label class="f">허용 최소<input id="ex-min" type="number" min="0" step="1"></label><div class="ferr" id="ex-min-err"></div>
        <label class="f">허용 최대<input id="ex-max" type="number" min="0" step="1"></label><div class="ferr" id="ex-max-err"></div>
        <label class="f">사유<input id="ex-reason" type="text" maxlength="300" placeholder="예: 보스 첫 승리 보상 체감 유지"></label><div class="ferr" id="ex-reason-err"></div>
        <label class="f">재검토 날짜<input id="ex-at" type="date"></label><div></div>
        <label class="f">요청자(기록용 · 인증 아님)<input id="ex-by" type="text" maxlength="40"></label><div></div>
      </div><div class="row"><button class="primary" id="ex-ok">예외 요청 저장</button><button id="ex-x">취소</button></div>`, (box, close) => {
      const sync = () => { const l = lines[Number($('#ex-line').value)]; $('#ex-min').value = l.planned ?? ''; $('#ex-max').value = l.planned ?? ''; };
      $('#ex-line').onchange = sync; sync();
      $('#ex-x').onclick = close;
      $('#ex-ok').onclick = async () => {
        box.querySelectorAll('.ferr').forEach((x) => { x.textContent = ''; });
        const l = lines[Number($('#ex-line').value)];
        const mn = $('#ex-min').value === '' ? null : Number($('#ex-min').value), mx = $('#ex-max').value === '' ? null : Number($('#ex-max').value);
        let bad = false;
        if (mn != null && (!Number.isInteger(mn) || mn < 0)) { $('#ex-min-err').textContent = '0 이상의 정수'; bad = true; }
        if (mx != null && (!Number.isInteger(mx) || mx < 0)) { $('#ex-max-err').textContent = '0 이상의 정수'; bad = true; }
        if (mn != null && mx != null && mn > mx) { $('#ex-min-err').textContent = '최소가 최대보다 커요'; bad = true; }
        if (!$('#ex-reason').value.trim()) { $('#ex-reason-err').textContent = '사유를 적어 주세요'; bad = true; }
        if (bad) return;
        const doc = clone(P.doc);
        doc.exceptions = (doc.exceptions || []).filter((x) => !(x.content === g.content.id && x.item === l.item && x.when === l.when));
        doc.exceptions.push({ id: `X${Date.now().toString(36)}`, content: g.content.id, item: l.item, when: l.when, min: mn, max: mx, reason: $('#ex-reason').value.trim(),
          review_at: $('#ex-at').value || null, status: 'requested', requested_by: $('#ex-by').value.trim(), from: l.criterion ? { min: l.criterion.min, max: l.criterion.max } : null });
        close();
        await saveDoc(doc, `예외 요청: ${g.content.name} ${l.item_name}`, $('#ex-by').value.trim());
      };
    }, '기준 밖 사유');
  }

  async function saveDoc(doc, reason, by) {
    try {
      const r = await api('POST', '/api/content-policy/doc', { study: P.sid, id: P.pid, doc, base_revision: P.pay.revision, reason, by });
      P.pay = r; P.doc = clone(r.doc); P.dirty = false; P.ov = null; P.cmpStale = true; saveEdits();
      P.docs = await api('GET', `/api/content-policy/docs?study=${P.sid}`);
      toast(`정책을 저장했어요(${r.revision}판)`); render();
      return true;
    } catch (e) { showErr(e); return false; }
  }

  // ---- 유형별 정책
  function renderTypesTab(el) {
    const d = P.doc, R = ro();
    const dis = R ? 'disabled' : '';
    el.innerHTML = `<p class="small muted">유형마다 목표·지급 방향·주의사항·검토 지표를 둬요. 문구 목표는 「직접 검토」로 시작하고, 성장 기준 ID와 판을 지정한 경우에만 자동 판정해요. 정책을 바꿔도 지급 수량은 바뀌지 않아요.</p>
      ${Object.entries(d.types).map(([tid, t]) => `<div class="card" data-pol-type="${esc(tid)}"><div class="row"><h3>${esc(t.name)}</h3><span class="small muted">별칭 ${esc((t.aliases || []).join(', ') || '없음')} · 콘텐츠 종류 ${esc((t.kinds || []).join(', '))}</span></div>
        <div class="formgrid pol-form">
          ${[['name', '이름'], ['goal', '목표'], ['guide', '지급 방향'], ['avoid', '주의사항'], ['metric', '검토 지표'], ['target', '목표 수치(문구)'], ['owner', '담당자(기록용)']].map(([k, l]) => `<label class="f">${l}<input type="text" data-t="${esc(tid)}" data-k="${k}" value="${esc(t[k] || '')}" ${dis}></label>`).join('')}
          <label class="f">판정 방식<select data-t="${esc(tid)}" data-k="check.mode" ${dis}>${[['manual', '직접 검토'], ['criteria', '성장 기준(ID·판 지정)']].map(([v, l]) => `<option value="${v}" ${(t.check || {}).mode === v ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
          <label class="f">성장 기준 ID<input type="text" data-t="${esc(tid)}" data-k="check.criteria_id" value="${esc((t.check || {}).criteria_id || '')}" ${dis}></label>
          <label class="f">기준 판<input type="number" min="1" data-t="${esc(tid)}" data-k="check.criteria_revision" value="${(t.check || {}).criteria_revision ?? ''}" ${dis}></label>
          <label class="f">목표 값<input type="number" min="0" data-t="${esc(tid)}" data-k="check.value" value="${(t.check || {}).value ?? ''}" ${dis}></label>
          <label class="f">단위<input type="text" data-t="${esc(tid)}" data-k="check.unit" value="${esc((t.check || {}).unit || '')}" ${dis}></label>
          <label class="f">기한<input type="text" data-t="${esc(tid)}" data-k="check.deadline" value="${esc((t.check || {}).deadline || '')}" ${dis}></label>
          <label class="f">대상<input type="text" data-t="${esc(tid)}" data-k="check.subject" value="${esc((t.check || {}).subject || '')}" ${dis}></label>
        </div><div class="small muted">버전 ${esc(t.version || d.version)}</div></div>`).join('')}
      ${R ? '' : `<div class="row pol-bar" id="pt-bar"><span class="small" data-pol-dirtyn>${P.dirty ? '<b>저장 안 한 정책 수정 있음</b>' : '저장 안 한 수정 없음'}</span><button id="pt-add">+ 유형 추가</button><label class="f">변경 사유<input id="pt-reason" type="text" maxlength="300"></label><button class="primary" id="pt-save" ${P.dirty ? '' : 'disabled'}>정책 저장</button><button id="pt-impact" ${P.dirty ? '' : 'disabled'}>영향 미리보기</button></div><div id="pol-msg"></div><div id="pt-imp"></div>`}`;
    if (R) return;
    $$('[data-t]', el).forEach((x) => x.onchange = () => {
      const t = P.doc.types[x.dataset.t]; const k = x.dataset.k;
      let v = x.value; if (x.type === 'number') v = v === '' ? null : Number(v);
      if (k.startsWith('check.')) { t.check = t.check || {}; t.check[k.slice(6)] = v; } else t[k] = v;
      P.dirty = true; saveEdits(); $('#pt-save').disabled = false; $('#pt-impact').disabled = false;
    });
    $('#pt-add').onclick = () => {
      let i = 1; while (P.doc.types[`type_${i}`]) i++;
      P.doc.types[`type_${i}`] = { name: `새 유형 ${i}`, goal: '', guide: '', avoid: '', metric: '', target: '', aliases: [], kinds: [], owner: '', version: P.doc.version, check: { mode: 'manual' } };
      P.dirty = true; saveEdits(); renderTypesTab(el);
    };
    $('#pt-impact').onclick = () => impactPreview($('#pt-imp'));
    $('#pt-save').onclick = () => saveDoc(P.doc, $('#pt-reason').value.trim(), '');
  }

  async function impactPreview(box) {
    try {
      const r = await api('POST', '/api/content-policy/impact', { study: P.sid, policy: P.pid, doc: P.doc, quantities: mergedQ(), ...srcBody() });
      box.innerHTML = `<div class="card small" id="pol-impact"><b>판정이 바뀌는 콘텐츠 ${r.affected.length}곳</b> <span class="muted">${esc(r.note)}</span><ul>${r.affected.slice(0, 40).map((a) => `<li>${esc(a.name)}: 유형 ${esc(a.before.type || '없음')}→${esc(a.after.type || '없음')} · 단계 ${esc(a.before.stage || '없음')}→${esc(a.after.stage || '없음')}</li>`).join('')}</ul></div>`;
    } catch (e) { showErr(e); }
  }

  // ---- 단계별 계획
  async function renderPlansTab(el) {
    const d = P.doc, R = ro(), dis = R ? 'disabled' : '';
    const pk = (await studyPack(P.sid)).pack;
    const nm = (c) => (pk.contents[c] || {}).name || c;
    const items = Object.entries(pk.currencies).map(([k, v]) => [k, v.name]).concat(Object.entries(pk.items || {}).map(([k, v]) => [k, v.name]));
    const rulesOf = (c, when) => Object.entries(pk.reward_rules).filter(([, r]) => r.content === c && r.when === when).map(([rid]) => rid);
    const link = P.linkContent;
    const focus = link || P.content;
    const relSt = new Set(d.plans.filter((p) => focus && p.contents.includes(focus)).map((p) => p.stage));
    const stages = Object.entries(d.stages).sort((a, b) => (relSt.has(b[0]) ? 1 : 0) - (relSt.has(a[0]) ? 1 : 0));
    el.innerHTML = `<p class="small muted">단계(기획 구간)는 지역·이정표·최초 이용 회차와 따로 보관해요. 이정표 번호만으로 해금이나 수량을 바꾸지 않아요. 한 계획에 여러 콘텐츠, 한 콘텐츠에 여러 품목·지급 시점을 넣을 수 있어요.</p>
      ${link && !d.plans.some((p) => !p.archived && p.contents.includes(link)) ? `<div class="card" id="pl-link">「${esc(nm(link))}」를 계획에 연결: <select id="pl-link-plan">${d.plans.filter((p) => !p.archived).map((p) => `<option value="${esc(p.id)}">${esc(p.id)} · ${esc(p.goal)}</option>`).join('')}</select> <button id="pl-link-ok" ${dis}>연결</button> <button id="pl-link-x">닫기</button></div>` : ''}
      ${focus && relSt.size ? `<p class="small" id="pl-focus">「${esc(nm(focus))}」와 관련된 단계 ${relSt.size}개를 먼저 보여 줘요. 나머지 ${stages.length - relSt.size}개는 아래에 접혀 있어요.</p>` : ''}
      ${stages.map(([sid, s], si) => `${focus && relSt.size && si === relSt.size ? `<details class="pol-other"><summary class="small">다른 단계 ${stages.length - relSt.size}개</summary>` : ''}<div class="card" data-pol-stage="${esc(sid)}" ${relSt.has(sid) ? 'data-related="1"' : ''}><div class="row"><h3>${esc(s.name)}</h3><span class="small muted">${esc(s.region_name || s.region || '')} · 이정표 ${esc((s.milestones || []).join(', ') || '없음')}${s.first_cycle ? ` · ${s.first_cycle}회차부터` : ''}${s.archived ? ' · 보관됨' : ''}</span></div>
        <div class="small">${esc(s.goal)}</div>
        ${R ? '' : `<div class="row small"><label class="f">단계 이름<input type="text" data-s="${esc(sid)}" data-k="name" value="${esc(s.name)}"></label><label class="f">목표<input type="text" data-s="${esc(sid)}" data-k="goal" value="${esc(s.goal)}"></label><button data-s-arch="${esc(sid)}">${s.archived ? '보관 해제' : '보관'}</button></div>`}
        ${tw(`<table class="pol-plans"><thead><tr><th>계획</th><th>유형</th><th>목표</th><th>대상 콘텐츠</th><th>품목 줄(역할 · 품목 · 시점 · 최소~최대 · 근거)</th><th></th></tr></thead><tbody>
          ${d.plans.map((p, pi) => p.stage !== sid ? '' : `<tr data-pol-plan="${esc(p.id)}" class="${p.archived ? 'muted' : ''}"><td><b>${esc(p.id)}</b>${p.archived ? ' <span class="tag">보관</span>' : ''}</td>
            <td><select data-p="${pi}" data-k="type" ${dis}>${Object.entries(d.types).map(([t, x]) => `<option value="${esc(t)}" ${t === p.type ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select></td>
            <td><input type="text" data-p="${pi}" data-k="goal" value="${esc(p.goal)}" ${dis}></td>
            <td>${p.contents.map((c) => `<span class="tag">${esc(nm(c))}${R ? '' : ` <button class="link" data-p-rm="${pi}" data-c="${esc(c)}" aria-label="${esc(nm(c))} 연결 해제">×</button>`}</span>`).join(' ')}
              ${R ? '' : `<select data-p-add="${pi}"><option value="">+ 콘텐츠</option>${Object.keys(pk.contents).filter((c) => !p.contents.includes(c)).map((c) => `<option value="${esc(c)}">${esc(nm(c))}</option>`).join('')}</select>`}</td>
            <td>${p.lines.map((l, li) => `<div class="pol-lrow" data-pol-l="${esc(l.id)}">
                <select data-p="${pi}" data-l="${li}" data-k="role" ${dis}>${Object.entries(P.pay.labels.roles).map(([k, v]) => `<option value="${k}" ${k === l.role ? 'selected' : ''}>${v}</option>`).join('')}</select>
                <select data-p="${pi}" data-l="${li}" data-k="item" ${dis}>${items.map(([k, v]) => `<option value="${esc(k)}" ${k === l.item ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select>
                <select data-p="${pi}" data-l="${li}" data-k="when" ${dis}>${['success', 'first_success', 'cycle_first_success'].map((w) => `<option value="${w}" ${w === l.when ? 'selected' : ''}>${esc(P.pay.labels.when[w])}</option>`).join('')}</select>
                <input type="number" min="0" step="1" class="pol-n" data-p="${pi}" data-l="${li}" data-k="min" value="${l.min ?? ''}" aria-label="최소" ${dis}>~<input type="number" min="0" step="1" class="pol-n" data-p="${pi}" data-l="${li}" data-k="max" value="${l.max ?? ''}" aria-label="최대" ${dis}>
                <input type="text" data-p="${pi}" data-l="${li}" data-k="basis" value="${esc(l.basis || '')}" placeholder="산정 근거" ${dis}>
                <details class="small"><summary>지급 규칙 연결</summary>${p.contents.map((c) => `<label class="f">${esc(nm(c))}<select data-p="${pi}" data-l="${li}" data-bind="${esc(c)}" ${dis}><option value="">(자동: 시점이 같은 규칙)</option>${rulesOf(c, l.when).map((rid) => `<option value="${esc(rid)}" ${(l.bind || {})[c] === rid ? 'selected' : ''}>${esc(rid)}</option>`).join('')}</select></label>`).join('')}</details>
                ${R ? '' : `<button class="link" data-l-rm="${pi}:${li}">줄 삭제</button>`}</div>`).join('')}
              ${R ? '' : `<button class="link" data-l-add="${pi}">+ 품목 줄(필수·권장·금지·보조)</button>`}</td>
            <td>${R ? '' : `<button data-p-dup="${pi}">복제</button> <button data-p-arch="${pi}">${p.archived ? '복원' : '보관'}</button>`}</td></tr>`).join('')}
        </tbody></table>`)}
        ${R ? '' : `<button data-p-new="${esc(sid)}">+ 이 단계에 계획 추가</button>`}</div>${focus && relSt.size && si === stages.length - 1 && stages.length > relSt.size ? '</details>' : ''}`).join('')}
      ${R ? '' : `<div class="row pol-bar" id="pl-bar"><span class="small" data-pol-dirtyn>${P.dirty ? '<b>저장 안 한 정책 수정 있음</b>' : '저장 안 한 수정 없음'}</span><button id="st-add">+ 단계 추가</button><label class="f">변경 사유<input id="pl-reason" type="text" maxlength="300"></label><button id="pl-impact" ${P.dirty ? '' : 'disabled'}>영향 미리보기</button><button class="primary" id="pl-save" ${P.dirty ? '' : 'disabled'}>정책 저장</button></div><div id="pol-msg"></div><div id="pl-imp"></div>`}`;
    const lx = $('#pl-link-x'); if (lx) lx.onclick = () => { P.linkContent = null; renderPlansTab(el); };
    if (R) return;
    const dirty = () => { P.dirty = true; saveEdits(); P.ov = null; const s = $('#pl-save'); if (s) s.disabled = false; const i = $('#pl-impact'); if (i) i.disabled = false; };
    const lo = $('#pl-link-ok'); if (lo) lo.onclick = () => { const p = P.doc.plans.find((x) => x.id === $('#pl-link-plan').value); if (!p.contents.includes(link)) { p.contents.push(link); p.roles = p.roles || {}; p.roles[link] = 'main'; } P.linkContent = null; dirty(); renderPlansTab(el); };
    $$('[data-s]', el).forEach((x) => x.onchange = () => { P.doc.stages[x.dataset.s][x.dataset.k] = x.value; dirty(); });
    $$('[data-s-arch]', el).forEach((b) => b.onclick = () => { const s = P.doc.stages[b.dataset.sArch]; s.archived = !s.archived; dirty(); renderPlansTab(el); });
    $$('[data-p]', el).forEach((x) => x.onchange = () => {
      const p = P.doc.plans[Number(x.dataset.p)];
      if (x.dataset.bind) { const l = p.lines[Number(x.dataset.l)]; l.bind = l.bind || {}; if (x.value) l.bind[x.dataset.bind] = x.value; else delete l.bind[x.dataset.bind]; dirty(); return; }
      const tgt = x.dataset.l != null ? p.lines[Number(x.dataset.l)] : p;
      let v = x.value;
      if (x.type === 'number') {
        if (v === '') v = null; else if (!/^\d+$/.test(v)) { x.classList.add('bad'); $('#pol-msg').innerHTML = '<div class="errbox small" id="pl-num-err">0 이상의 정수만 넣을 수 있어요(빈칸 = 기준 없음)</div>'; return; } else v = Number(v);
        x.classList.remove('bad'); $('#pol-msg').innerHTML = '';
      }
      tgt[x.dataset.k] = v;
      if (x.dataset.k === 'when') tgt.bind = {};
      if (tgt.min != null && tgt.max != null && tgt.min > tgt.max) $('#pol-msg').innerHTML = '<div class="errbox small" id="pl-range-err">최소가 최대보다 커요. 저장할 때 거부돼요.</div>';
      dirty();
    });
    $$('[data-p-add]', el).forEach((x) => x.onchange = () => { if (!x.value) return; const p = P.doc.plans[Number(x.dataset.pAdd)]; p.contents.push(x.value); p.roles = p.roles || {}; p.roles[x.value] = 'main'; dirty(); renderPlansTab(el); });
    $$('[data-p-rm]', el).forEach((b) => b.onclick = () => { const p = P.doc.plans[Number(b.dataset.pRm)]; p.contents = p.contents.filter((c) => c !== b.dataset.c); (p.lines || []).forEach((l) => { if (l.bind) delete l.bind[b.dataset.c]; }); dirty(); renderPlansTab(el); });
    $$('[data-l-add]', el).forEach((b) => b.onclick = () => { const p = P.doc.plans[Number(b.dataset.lAdd)]; let i = p.lines.length + 1; while (p.lines.some((l) => l.id === `L${i}`)) i++; p.lines.push({ id: `L${i}`, role: 'support', item: (p.lines[0] || {}).item || items[0][0], when: 'success', min: null, max: null, basis: '', bind: {}, growth: null }); dirty(); renderPlansTab(el); });
    $$('[data-l-rm]', el).forEach((b) => b.onclick = () => { const [pi, li] = b.dataset.lRm.split(':').map(Number); P.doc.plans[pi].lines.splice(li, 1); dirty(); renderPlansTab(el); });
    $$('[data-p-dup]', el).forEach((b) => b.onclick = () => { const p = clone(P.doc.plans[Number(b.dataset.pDup)]); let i = 2; while (P.doc.plans.some((x) => x.id === `${p.id}_${i}`)) i++; p.id = `${p.id}_${i}`; p.contents = []; p.roles = {}; p.lines.forEach((l) => { l.bind = {}; }); P.doc.plans.push(p); dirty(); renderPlansTab(el); });
    $$('[data-p-arch]', el).forEach((b) => b.onclick = () => { const p = P.doc.plans[Number(b.dataset.pArch)]; p.archived = !p.archived; dirty(); renderPlansTab(el); });
    $$('[data-p-new]', el).forEach((b) => b.onclick = () => { let i = 1; while (P.doc.plans.some((x) => x.id === `N${i}`)) i++; P.doc.plans.push({ id: `N${i}`, type: Object.keys(P.doc.types)[0], stage: b.dataset.pNew, goal: '', note: '', contents: [], roles: {}, archived: false, lines: [{ id: 'L1', role: 'recommended', item: items[0][0], when: 'success', min: null, max: null, basis: '', bind: {}, growth: null }] }); dirty(); renderPlansTab(el); });
    $('#st-add').onclick = () => { let i = 1; while (P.doc.stages[`stage_${i}`]) i++; P.doc.stages[`stage_${i}`] = { name: `새 단계 ${i}`, region: null, region_name: '', goal: '', milestones: [], first_cycle: null, trigger: '', archived: false }; dirty(); renderPlansTab(el); };
    $('#pl-impact').onclick = () => impactPreview($('#pl-imp'));
    $('#pl-save').onclick = () => saveDoc(P.doc, $('#pl-reason').value.trim(), '');
  }

  // ---- 검토·공유
  async function renderReviewTab(el) {
    const d = P.pay.doc, R = P.pay.example, st = (d.review || {}).state || 'draft';
    const next = { draft: ['review', 'archived'], review: ['final', 'needs_work', 'draft'], needs_work: ['review', 'draft', 'archived'], final: ['archived'], archived: [] }[st] || [];
    const revs = P.pay.meta.revisions || [];
    const ex = d.exceptions || [];
    const qps = P.qplans || [];
    const blockShare = !!(P.conflict || P.dirty || Object.keys(P.edits).length);
    const expQ = `study=${P.sid}&policy=${encodeURIComponent(P.pid)}&revision=${P.pay.revision}${P.qplan ? `&qplan=${P.qplan.id}` : ''}`;
    el.innerHTML = `<div class="grid2">
      <div class="card" id="rv-state"><h3>검토 상태</h3><p>지금: <span class="badge v-none" data-pol-state="${esc(st)}">${esc(P.pay.labels.review[st])}</span> · 담당 ${esc((d.review || {}).owner || '-')} · 검토 ${esc((d.review || {}).reviewer || '-')}</p>
        ${R ? '<p class="small muted">예시는 읽기 전용이에요. 사본을 만든 뒤 검토를 요청하세요.</p>' : `<div class="row"><label class="f">이름(기록용 · 인증 아님)<input id="st-by" type="text" maxlength="40"></label><label class="f">메모<input id="st-note" type="text" maxlength="300"></label></div>
        <div class="row">${next.map((s) => `<button data-st="${s}">${esc(P.pay.labels.review[s])}(으)로</button>`).join('') || '<span class="small muted">더 바꿀 수 있는 상태가 없어요</span>'}</div>`}
        ${st === 'draft' || st === 'needs_work' ? `<label class="small"><input type="checkbox" id="st-withq" ${P.qplan ? 'checked' : 'disabled'}> 수량 계획 ${P.qplan ? `「${esc(P.qplan.name)}」 ${P.qplan.revision}판` : '없음'}을 함께 검토 요청${P.cmp && !staleWhy() ? ' · 최근 비교 실행으로 검증' : ' · 실행 미검증'}</label>` : ''}
        ${(() => { let bd = P.bundle; try { bd = bd || JSON.parse(sessionStorage.getItem(`growthsim.policy.bundle.${P.sid}.${P.pid}`) || 'null'); } catch (e) { bd = null; } return bd && !blockShare ? `<div class="small" id="rv-bundle" data-bundle="${esc(bd.id)}">검토 묶음 <code>${esc(bd.id)}</code> · ${esc((bd.labels || []).join(' · ') || '수량·실행 포함')} · 링크(묶음 고정): <a id="bx-html" href="/api/content-policy/export?study=${P.sid}&bundle=${esc(bd.id)}&format=html">HTML</a> · <a id="bx-csv" href="/api/content-policy/export?study=${P.sid}&bundle=${esc(bd.id)}&format=csv">CSV</a> · <a id="bx-json" href="/api/content-policy/export?study=${P.sid}&bundle=${esc(bd.id)}&format=json">JSON</a></div>` : ''; })()}
        <p class="small muted">정책 확정과 게임 데이터 반영은 따로예요. 확정은 검토 요청 때 고정한 묶음(정책·계획 판·수량·출처·실행)과 지금 내용이 같을 때만 돼요.</p></div>
      <div class="card" id="rv-export"><h3>공유</h3>${blockShare ? `<div class="warn small" id="ex-blocked">${P.conflict ? '저장 충돌을 먼저 해결하세요.' : '저장하지 않은 수정이 있어요.'} 화면과 저장된 판이 달라서 내보내지 않아요.</div>` : ''}<div class="row">${[['ex-html', 'html', '읽기 전용 HTML'], ['ex-csv', 'csv', '지급표 CSV'], ['ex-json', 'json', '정책 JSON(버전·해시)']].map(([id, f, l]) => blockShare ? `<span class="btnlike disabled" id="${id}" aria-disabled="true">${l}</span>` : `<a class="btnlike" id="${id}" href="/api/content-policy/export?${expQ}&format=${f}">${l}</a>`).join('')}</div>
        <p class="small muted">HTML은 서버 없이 열려요. JSON은 다른 환경에서 검사한 뒤 새 초안으로 가져와요.</p>
        <label class="f">정책 JSON 가져오기<input type="file" id="imp-file" accept=".json,application/json"></label><div id="imp-res"></div></div></div>
      <div class="card" id="rv-exc"><h3>예외 ${ex.length}건</h3>${ex.length ? tw(`<table><thead><tr><th>콘텐츠</th><th>품목</th><th>시점</th><th>원래 기준</th><th>허용</th><th>상태</th><th>사유</th><th>재검토</th><th></th></tr></thead><tbody>${ex.map((x, i) => `<tr data-exc="${esc(x.id || i)}"><td>${esc(x.content)}</td><td>${esc(x.item)}</td><td>${esc(P.pay.labels.when[x.when] || x.when)}</td><td>${esc(recText(x.from))}</td><td>${esc(recText(x))}</td><td>${esc({ requested: '요청', approved: '승인', rejected: '반려', expired: '만료' }[x.status] || x.status)}${x.decided_by ? ` · ${esc(x.decided_by)}` : ''}</td><td>${esc(x.reason)}</td><td>${esc(x.review_at || '-')}</td><td>${R ? '' : `<button data-exc-ok="${i}">승인</button><button data-exc-no="${i}">반려</button>`}</td></tr>`).join('')}</tbody></table>`) : '<p class="small muted">예외가 없어요. 콘텐츠 가이드에서 「기준 밖 사유 남기기」로 요청해요.</p>'}
        <p class="small muted">예외를 승인해도 원래 기준과 이탈량은 계속 보여요.</p></div>
      <div class="card" id="rv-hist"><h3>판 기록</h3>${tw(`<table><thead><tr><th>판</th><th>저장</th><th>이름</th><th>상태</th><th>사유</th></tr></thead><tbody>${revs.slice().reverse().map((r) => `<tr><td>${r.revision}</td><td>${esc(r.saved || '-')}</td><td>${esc(r.by || '-')}</td><td>${esc(P.pay.labels.review[r.state] || r.state || '')}</td><td>${esc(r.reason || '')}</td></tr>`).join('')}</tbody></table>`)}
        ${revs.length > 1 ? `<div class="row"><label class="f">비교 A<select id="df-a">${revs.map((r) => `<option ${r.revision === revs[0].revision ? 'selected' : ''}>${r.revision}</option>`).join('')}</select></label><label class="f">비교 B<select id="df-b">${revs.map((r) => `<option ${r.revision === revs[revs.length - 1].revision ? 'selected' : ''}>${r.revision}</option>`).join('')}</select></label><button id="df-go">두 판 비교</button></div><div id="df-res"></div>` : ''}</div>
      <div class="card" id="rv-cmp"><h3>기준과 비교(자동 플레이)</h3>
        <p class="small muted">반영 전 데이터를 기준(BASE)으로 고정하고, 고른 계획마다 검증한 새 변경안을 만들어 같은 시드·표본·성향으로 돌려요. 수량만 바꾼 상태로는 성장 결과를 통과시키지 않아요.</p>
        <div class="row"><label class="f">비교할 수량 계획<select id="cmp-q" multiple size="${Math.min(4, Math.max(2, qps.length))}">${qps.map((q, i) => `<option value="${esc(q.id)}" ${i < 2 ? 'selected' : ''}>${esc(q.name)} · ${q.revision}판 · 바꾼 값 ${q.changes}</option>`).join('')}</select></label>
          <label class="f">볼 품목<select id="cmp-item">${Object.entries((await studyPack(P.sid)).pack.currencies).map(([k, v]) => `<option value="${esc(k)}" ${k === 'alloy_chip' || (P.g && P.g.lines[0] && P.g.lines[0].item === k) ? 'selected' : ''}>${esc(v.name)}</option>`).join('')}</select></label>
          <label class="f">시드<input id="cmp-seeds" type="text" value="3101,3102,3103"></label><label class="f">시드당 인원<input id="cmp-runs" type="number" min="10" max="2000" value="40"></label>
          <label class="f">누적 분(T)<input id="cmp-t" type="number" min="1" value="150"></label>
          <label class="f">플레이 집단<select id="cmp-coh" multiple size="2">${Object.keys((await studyPack(P.sid)).pack.cohorts).map((c) => `<option value="${esc(c)}" ${c === 'novice_25' ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select></label>
          <button class="primary" id="cmp-go" ${qps.length ? '' : 'disabled'}>비교 실행</button></div>
        ${qps.length ? '' : '<p class="small">먼저 콘텐츠 가이드에서 계획 수량을 저장하세요(계획마다 후보 하나).</p>'}
        <div id="cmp-res">${P.cmp ? '' : '<span class="badge v-none" data-cmp-state="before">검증 전</span>'}</div></div>`;
    $$('[data-st]', el).forEach((b) => b.onclick = async () => {
      if (P.conflict) { toast('저장 충돌을 먼저 해결하세요'); return; }
      const body = { study: P.sid, id: P.pid, state: b.dataset.st, base_revision: P.pay.revision, by: $('#st-by').value.trim(), note: $('#st-note').value.trim(), ...srcBody() };
      if (b.dataset.st === 'review') {
        if (Object.keys(P.edits).length && !(await saveQplan())) return;      // 저장 안 한 수량이 있으면 먼저 저장, 실패면 멈춤
        const withQ = $('#st-withq') && $('#st-withq').checked && P.qplan;
        if (withQ) Object.assign(body, { qplan: P.qplan.id, qplan_revision: P.qplan.revision });
        if (withQ && P.cmp && !staleWhy() && P.cmp.q.includes(P.qplan.id)) Object.assign(body, { run: P.cmp.run, cand: `P${P.cmp.q.indexOf(P.qplan.id) + 1}` });
        delete body.run_from_source;
      }
      if (body.run && !body.cand) delete body.run;
      if (P.srcSel && P.srcSel.kind === 'run') { body.source_run = P.srcSel.run; body.source_cand = P.srcSel.cand; delete body.run; delete body.cand; if (b.dataset.st === 'review' && P.cmp && !staleWhy() && P.qplan && P.cmp.q.includes(P.qplan.id)) Object.assign(body, { run: P.cmp.run, cand: `P${P.cmp.q.indexOf(P.qplan.id) + 1}` }); }
      try { P.pay = await api('POST', '/api/content-policy/state', body); if (P.pay.bundle) { P.bundle = P.pay.bundle; sessionStorage.setItem(`growthsim.policy.bundle.${P.sid}.${P.pid}`, JSON.stringify(P.bundle)); } P.doc = clone(P.pay.doc); toast('상태를 바꿨어요'); render(); } catch (e) { showErr(e); }
    });
    $$('[data-exc-ok],[data-exc-no]', el).forEach((b) => b.onclick = async () => {
      const by = prompt('검토자 이름(기록용 · 인증 아님)') || '';
      if (!by.trim()) { toast('검토자 이름을 적어 주세요'); return; }
      const doc = clone(P.pay.doc); const x = doc.exceptions[Number(b.dataset.excOk ?? b.dataset.excNo)];
      x.status = b.dataset.excOk != null ? 'approved' : 'rejected'; x.decided_by = by.trim(); x.decided_at = new Date().toISOString().slice(0, 10);
      await saveDoc(doc, `예외 ${x.status === 'approved' ? '승인' : '반려'}: ${x.content} ${x.item}`, by.trim());
    });
    const dg = $('#df-go'); if (dg) dg.onclick = async () => { const r = await api('GET', `/api/content-policy/diff/${encodeURIComponent(P.pid)}?study=${P.sid}&a=${$('#df-a').value}&b=${$('#df-b').value}`); $('#df-res').innerHTML = `<div class="small" id="df-out"><b>${r.a}판 → ${r.b}판: 바뀐 값 ${r.changes.length}개</b><ul>${r.changes.slice(0, 40).map((c) => `<li>${esc(c.path)}: ${esc(JSON.stringify(c.from))} → ${esc(JSON.stringify(c.to))}</li>`).join('')}</ul>사유: ${r.reasons.map((x) => `${x.revision}판 ${esc(x.reason || '')}`).join(' · ')}</div>`; };
    $('#imp-file').onchange = async (e) => {
      const f = e.target.files[0]; if (!f) return;
      const text = await f.text();
      try {
        const r = await api('POST', '/api/content-policy/import', { study: P.sid, data: text });
        $('#imp-res').innerHTML = `<div class="card small" id="imp-check">${r.ok ? `유형 ${r.summary.types} · 계획 ${r.summary.plans} · 예외 ${r.summary.exceptions}` : '<b>가져올 수 없어요</b>'}
          ${r.errors.length ? `<ul class="bad">${r.errors.slice(0, 10).map((x) => `<li>${esc(x.path)} ${esc(x.message)}</li>`).join('')}</ul>` : ''}
          ${(r.conflicts || []).length ? `<div class="warn">${r.conflicts.map(esc).join('<br>')}</div>` : ''}
          ${(r.warnings || []).length ? `<div class="warn">모르는 ID·확인할 연결 ${r.warnings.length}건<ul>${r.warnings.slice(0, 10).map((x) => `<li>${esc(x.path)} ${esc(x.message)}</li>`).join('')}</ul></div>` : ''}
          ${r.ok ? '<button class="primary" id="imp-ok">새 초안으로 가져오기</button>' : ''}</div>`;
        const ok = $('#imp-ok'); if (ok) ok.onclick = async () => { const r2 = await api('POST', '/api/content-policy/import', { study: P.sid, data: text, confirm: true }); P.docs = await api('GET', `/api/content-policy/docs?study=${P.sid}`); await loadDoc(r2.saved); toast('새 초안으로 가져왔어요'); render(); };
      } catch (err) { showErr(err); }
    };
    $('#cmp-go').onclick = () => runCompare();
    restoreForm();
    ['#cmp-q', '#cmp-item', '#cmp-seeds', '#cmp-runs', '#cmp-t', '#cmp-coh'].forEach((sel) => { const x = $(sel); if (x) x.onchange = () => { saveForm(); if (P.cmp) drawCompare(); }; });
    if (P.cmp) drawCompare();
  }

  // 비교 입력 서명: 계획 판·품목·기간·집단·시드·표본·출처. 결과를 만든 뒤 하나라도 바뀌면 「이전 결과」(다시 실행 필요)
  function formNow() {
    const v = (sel) => ($(sel) || {}).value;
    const multi = (sel) => [...(($(sel) || {}).selectedOptions || [])].map((o) => o.value);
    return { q: multi('#cmp-q'), item: v('#cmp-item'), seeds: v('#cmp-seeds'), runs: v('#cmp-runs'), T: v('#cmp-t'), coh: multi('#cmp-coh') };
  }
  function saveForm() { if ($('#cmp-go')) sessionStorage.setItem(formKey(), JSON.stringify(formNow())); }
  function restoreForm() {
    let f; try { f = JSON.parse(sessionStorage.getItem(formKey()) || 'null'); } catch (e) { f = null; }
    if (!f) return;
    const setMulti = (sel, vals) => { const x = $(sel); if (x) [...x.options].forEach((o) => { o.selected = vals.includes(o.value); }); };
    setMulti('#cmp-q', f.q || []); setMulti('#cmp-coh', f.coh || []);
    for (const [sel, k] of [['#cmp-item', 'item'], ['#cmp-seeds', 'seeds'], ['#cmp-runs', 'runs'], ['#cmp-t', 'T']]) { const x = $(sel); if (x && f[k] != null) x.value = f[k]; }
  }
  const revOf = (id) => ((P.qplans || []).find((x) => x.id === id) || {}).revision;
  function sigOf(f) { return JSON.stringify({ q: (f.q || []).map((id) => [id, revOf(id)]), item: f.item, seeds: f.seeds, runs: String(f.runs), T: String(f.T), coh: f.coh, src: srcId() }); }
  function staleWhy() {
    if (!P.cmp || !P.cmp.sig) return null;
    const why = [];
    if (Object.keys(P.edits).length) why.push('저장 안 한 계획 수량');
    if (!$('#cmp-go')) return why.length ? why : null;
    const a = JSON.parse(P.cmp.sig), b = JSON.parse(sigOf(formNow()));
    if (JSON.stringify(a.q) !== JSON.stringify(b.q)) why.push('계획(수량·판)');
    if (a.T !== b.T) why.push('기간');
    if (JSON.stringify(a.coh) !== JSON.stringify(b.coh)) why.push('플레이 집단');
    if (a.item !== b.item) why.push('볼 품목');
    if (a.seeds !== b.seeds || a.runs !== b.runs) why.push('시드·표본');
    if (a.src !== b.src) why.push('출처');
    return why.length ? why : null;
  }

  async function runCompare(resolve) {
    const f = formNow();
    const ids = f.q;
    const seeds = String(f.seeds || '').split(/[,\s]+/).filter(Boolean).map(Number);
    if (!ids.length || seeds.some((x) => !Number.isInteger(x))) { toast('계획과 시드를 확인하세요'); return; }
    if (Object.keys(P.edits).length && !(await saveQplan())) return;        // 저장 실패면 비교하지 않는다
    const cands = ids.map((id, i) => ({ key: `P${i + 1}`, label: ((P.qplans || []).find((x) => x.id === id) || {}).name || id, qplan: id, qplan_revision: revOf(id), require_latest: true }));
    const body = { study: P.sid, policy: P.pid, policy_revision: P.pay.revision, candidates: cands, seeds, runs: Number(f.runs), item: f.item, T: Number(f.T), cohorts: f.coh.length ? f.coh : ['novice_25'], ...srcBody() };
    if (resolve) body.resolve = resolve;
    const sig = sigOf(f);
    if (!P.reqKey || P.reqKey.sig !== sig + (resolve || '')) P.reqKey = { sig: sig + (resolve || ''), key: `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}` };
    body.request_key = P.reqKey.key;                    // 두 번 눌러도·응답을 잃고 다시 보내도 같은 실행 하나
    const btn = $('#cmp-go'); if (btn) btn.disabled = true;
    try {
      const r = await api('POST', '/api/content-policy/compare', body);
      P.cmp = { run: r.run, item: f.item, T: Number(f.T), q: ids, coh: body.cohorts, sig }; P.cmpStale = false; P.cmpRes = null; P.reqKey = null;
      sessionStorage.setItem(`growthsim.policy.cmp.${P.sid}.${P.pid}`, JSON.stringify(P.cmp));
      drawCompare();
    } catch (e) { P.retry = (o) => runCompare(o); showErr(e); } finally { const b2 = $('#cmp-go'); if (b2) b2.disabled = false; }
  }

  async function drawCompare() {
    const box = $('#cmp-res'); if (!box || !P.cmp) return;
    const tok = ++P.gen;
    let r;
    const view = ($('#cmp-view-coh') || {}).value || P.cmpView || '';
    try { r = await api('POST', '/api/content-policy/compare-result', { run: P.cmp.run, item: P.cmp.item, T: P.cmp.T, ...(view ? { cohort: view } : {}) }); } catch (e) { if (tok === P.gen) box.innerHTML = `<div class="errbox">${esc(e.message)}</div>`; return; }
    if (tok !== P.gen || !$('#cmp-res')) return;
    if (r.status && r.status !== 'done') {
      box.innerHTML = `<span class="badge v-hold" data-cmp-state="running">검증 전 · 실행 ${esc(RUN_STATUS[r.status] || r.status)}</span> <a href="#/runs/${esc(P.cmp.run)}">실행 기록</a>`;
      clearTimeout(P.cmpT); P.cmpT = setTimeout(() => { if (location.hash.startsWith('#/policy/review')) drawCompare(); }, 3000); return;
    }
    const keys = Object.keys(r.candidates);
    const lab = (k) => (r.labels || {})[k] || k;
    const gm = (k) => { const g = r.growth && r.growth.by_candidate && r.growth.by_candidate[k]; return g ? g.metrics : null; };
    const mkeys = (gm(keys[0]) || []).map((m) => m.key);
    const curs = (await studyPack(P.sid)).pack.currencies;
    const short = (m) => Object.entries(m.short_currencies || {}).map(([c, n]) => `${esc((curs[c] || {}).name || c)} 부족 ${n}명`).join(' · ');
    const cell = (m) => (!m ? '<span class="badge v-none">해당 없음</span>' : `${m.achieved != null && m.n ? `${m.achieved}/${m.n} · ` : ''}${rvFmt(m, m.value)} ${rvBadge(m.verdict, m.verdict_label)}${short(m) ? `<div class="small muted" data-short>${short(m)}</div>` : ''}`);
    const allSrc = [...new Set(keys.flatMap((k) => Object.keys(r.candidates[k].supply.by_source)))];
    const sname = (s) => keys.map((k) => (r.candidates[k].supply.names || {})[s]).find(Boolean) || s;
    const why = staleWhy();
    P.cmpStaleNow = !!why;
    const sel = r.selection || {};
    const c2 = (k) => ((r.candidates[k].supply.cycle || {})['2']);
    box.innerHTML = `${why ? `<div class="stale" data-cmp-state="stale"><b>이전 결과</b> · 결과를 만든 뒤 바뀜: ${esc(why.join(', '))} · <b>다시 실행 필요</b>(이 결과로 새 계획을 확정할 수 없어요) <button id="cmp-rerun">다시 실행</button></div>` : '<span class="badge v-pass" data-cmp-state="done">결과 있음</span>'} <a href="#/results/run:${esc(r.run)}">결과 화면</a> · <a href="#/review">성장·재화 검토</a>
      <div class="row small" id="cmp-sel">표 기준: 집단 <b data-sel-coh>${esc((sel.cohorts || []).join(', ') || '없음')}</b> · ${esc(sel.mode || '')} · 누적 ${r.T}분 · 분모 ${esc(sel.denominator || '')}
        <label class="f">보기(집계만 다시)<select id="cmp-view-coh"><option value="">기준 집단</option><option value="all" ${view === 'all' ? 'selected' : ''}>전체</option>${(P.cmp.coh || []).map((c) => `<option value="${esc(c)}" ${view === c ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select></label></div>
      <h4>지급 기준(정책 범위 판정)</h4>${tw(`<table id="cmp-policy"><thead><tr><th>후보</th><th>기준 밖 주요 보상</th></tr></thead><tbody>${keys.map((k) => { const p = r.candidates[k].policy || {}; return `<tr data-cand="${esc(k)}"><td>${esc(lab(k))} <a class="small" href="#/map/run/run:${esc(r.run)}/${esc(k)}">지도에서 보기</a></td><td>${p.none ? `<span class="badge v-none">${esc(p.none)}</span>` : p.count ? `<span class="badge v-fail">${p.count}건</span> ${p.out_of_range.map((x) => `${esc(x.name)} ${esc(x.item_name || x.item)} ${x.current}(기준 ${esc(recText(x.criterion))})`).join(', ')}` : '<span class="badge v-pass">모두 기준 안</span>'}</td></tr>`; }).join('')}</tbody></table>`)}
      <h4>성장 결과(자동 플레이 · 기준 ${esc((r.growth || {}).criteria || '')})</h4>${r.growth && r.growth.error ? `<div class="warn">${esc(r.growth.error)}</div>` : tw(`<table id="cmp-growth"><thead><tr><th>후보</th>${(gm(keys[0]) || []).map((m) => `<th>${esc(m.label)}</th>`).join('')}</tr></thead><tbody>${keys.map((k) => `<tr data-cand="${esc(k)}"><td>${esc(lab(k))}</td>${mkeys.map((mk) => `<td>${cell((gm(k) || []).find((m) => m.key === mk))}</td>`).join('')}</tr>`).join('')}</tbody></table>`)}
      <h4>공급: ${esc((curs[r.item] || {}).name || r.item || '')} · 누적 ${r.T}분까지(같은 기간·같은 분모)</h4>${tw(`<table id="cmp-supply"><thead><tr><th>후보</th><th class="num">인원</th>${allSrc.map((s) => `<th class="num">${esc(sname(s))}</th>`).join('')}<th class="num">유입 합계</th><th class="num">지출</th><th class="num">잔고 합계</th><th class="num">관측(기한까지)</th><th class="num">2회차 진입: 기초(이월) · 소비 · 잔고</th></tr></thead><tbody>${keys.map((k) => { const s = r.candidates[k].supply; return `<tr data-cand="${esc(k)}"><td>${esc(lab(k))}</td><td class="num">${s.n}</td>${allSrc.map((x) => `<td class="num">${s.by_source[x] || 0}</td>`).join('')}<td class="num" data-in-total>${s.in_total}</td><td class="num">${s.out_total}</td><td class="num">${s.balance}</td><td class="num" data-observed>${s.observed ?? '—'}/${s.n}${s.state === '보류' ? ' <span class="badge v-hold">보류</span>' : ''}</td><td class="num" data-cycle2>${c2(k) ? `${num(c2(k).open_mean, 1)} · ${num(c2(k).out_mean, 1)} · ${num(c2(k).bal_mean, 1)} (${c2(k).entered}/${c2(k).of}명)` : '—'}</td></tr>`; }).join('')}</tbody></table>`)}
      ${r.notes.map((n) => `<div class="small muted">${esc(n)}</div>`).join('')}
      <p class="small muted">특정 후보를 자동으로 채택하지 않아요. 결정은 검토 상태와 예외 기록으로 남겨요.</p>`;
    const rr = $('#cmp-rerun'); if (rr) rr.onclick = () => runCompare();
    const vc = $('#cmp-view-coh'); if (vc) vc.onchange = () => { P.cmpView = vc.value; drawCompare(); };
  }

  window.viewPolicy = viewPolicy;
  window.polMount = polMount;
  window.polGuideDialog = polGuideDialog;
  window.polGuideHtml = guideHtml;
  window.polMapOpts = polMapOpts;
})();
