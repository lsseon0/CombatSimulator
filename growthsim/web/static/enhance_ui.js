// 강화 설계 화면. 본편(enhance.js)과 웹 데모(portfolio/site)가 이 파일 하나를 함께 쓴다.
// 여기서는 확률·비용을 셈하지 않는다. 계산은 어댑터의 compute(본편: 서버, 데모: enhance_calc.js)가 하고, 이 파일은 입력과 표·그래프만 맡는다.
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clone = (o) => JSON.parse(JSON.stringify(o));
const isNum = (v) => typeof v === "number" && Number.isFinite(v);
const n0 = (v, d = 2) => (isNum(v) ? v.toLocaleString("ko-KR", { maximumFractionDigits: Math.abs(v) >= 1000 ? 0 : d }) : "-");
const pc = (v, d = 1) => (isNum(v) ? `${(v * 100).toLocaleString("ko-KR", { minimumFractionDigits: d, maximumFractionDigits: d })}%` : "-");
const sg = (v, f) => (v > 0 ? "+" : v < 0 ? "−" : "") + f(Math.abs(v));
const NONE = '<span class="e-none">미산정</span>';
const lv = (to) => `+${to - 1}→+${to}`;
const LEVEL = { "공식": "ok", "이용자 글": "user", "사용자 조건": "user", "미확인": "un" };

export function mount(root, A) {
  const S = { d: null, r: null, prev: null, undo: [], saved: null, ui: { n: null, chart: "rate", sweep: "high", item: null, scope: "all", person: null, goals: "gear" }, path: null, personDoc: null, msg: "", err: "", token: 0, dirty: false };
  const names = { ...A.base.names };
  const nm = (k) => names[k] || String(k).replace(/^new:/, "");
  const short = (k) => nm(k).replace("고급 강화의 비약", "고급 비약").replace("강화의 비약", "비약").replace("뉴에라의 강화석", "뉴에라").replace("신비의 힘: 파편", "파편");
  const vec = (o, sep = " · ") => Object.entries(o || {}).filter(([, v]) => v).map(([k, v]) => `${esc(short(k))} ${n0(v)}`).join(sep) || "-";
  const plan = (id) => S.d.plans.find((p) => p.id === id);
  const tos = () => S.d.steps.map((s) => s.to).filter((t) => t > S.d.from && t <= S.d.to);
  const stepRes = (id, to = S.d.focus) => S.r.plans[id].steps[String(to)];
  const within = (x, n) => (x.rows ? x.rows[Math.min(n, x.rows.length) - 1].cum : null);
  const ruleOf = (p, to) => ((p.use || {})[String(to)] || []).filter((r) => r.aid).sort((a, b) => (a.from || 0) - (b.from || 0));
  const upAt = (a, to) => (a.ups || {})[String(to)] ?? a.up;
  const ruleText = (p, to) => { const r = ruleOf(p, to); return r.length ? r.map((x) => `${S.d.aids[x.aid].name}${x.from ? `(${x.from}회 실패 뒤)` : ""}`).join(" → ") : "없음"; };

  // ---------------------------------------------------------------- 상태 바꾸기
  function snap() {
    if (!S.r) return null;
    const x = stepRes(S.d.pick);
    return x.error ? null : { focus: S.d.focus, pick: S.d.pick, res: x, label: ruleOf(plan(S.d.pick), S.d.focus).map((r) => `${S.d.aids[r.aid].name} +${n0(upAt(S.d.aids[r.aid], S.d.focus))}%p${isNum(S.r.unit[r.aid].v) ? ` · ${n0(S.r.unit[r.aid].v)}` : ""}`).join(" → ") || "재료 없음" };
  }
  async function refresh() {
    const t = ++S.token;
    root.dataset.busy = "1";
    try {
      const r = await A.compute(S.d);
      if (t !== S.token) return;
      S.r = r; S.err = "";
    } catch (e) { if (t !== S.token) return; S.err = e.message; }
    delete root.dataset.busy;
    draw();
  }
  function act(fn, view = false) {
    const before = clone(S.d), old = snap();
    fn(S.d);
    if (JSON.stringify(before) === JSON.stringify(S.d)) return Promise.resolve();
    if (!view) { S.undo.push(before); if (S.undo.length > 50) S.undo.shift(); S.prev = old; S.msg = ""; setDirty(true); } else S.prev = null;
    A.keep(S.d, S.saved);
    return refresh();
  }
  function setDirty(on) { S.dirty = on; if (A.dirty) A.dirty(on); }
  function load(d, saved, dirty = false) { S.d = clone(d); S.saved = saved; S.undo = []; S.prev = null; S.ui.n = null; setDirty(dirty); return refresh(); }
  // 고정 비교안(기본·일반 상시·상위 상시·마지막만 상위)은 그대로 두고, 사용 단계를 고치면 내 혼합안으로 옮겨 고친다
  function mine(d) {
    let p = d.plans.find((x) => x.id === d.pick);
    if (!p.fixed) return p;
    const m = d.plans.find((x) => !x.fixed);
    if (!m) return p;
    m.use = clone(p.use || {}); d.pick = m.id;
    S.after = `고정 비교안은 그대로 두고 「${m.name}」에 옮겨 고쳤습니다`;
    return m;
  }

  // ---------------------------------------------------------------- 그리기
  const opt = (v, t, cur) => `<option value="${esc(v)}"${String(v) === String(cur) ? " selected" : ""}>${esc(t)}</option>`;
  const inp = (k, v, o = {}) => `<input type="number" inputmode="decimal" data-k="${k}" value="${isNum(v) ? v : ""}" min="${o.min ?? 0}"${o.max != null ? ` max="${o.max}"` : ""} step="${o.step ?? "any"}" placeholder="${esc(o.ph || "")}" aria-label="${esc(o.label || "")}"${o.cls ? ` class="${o.cls}"` : ""}>`;
  const seg = (k, items, cur, label) => `<div class="e-seg" role="group" aria-label="${esc(label)}">${items.map(([v, t]) => `<button type="button" data-k="${k}:${v}" aria-pressed="${v === cur}">${esc(t)}</button>`).join("")}</div>`;

  function draw() {
    const el = document.activeElement, key = root.contains(el) ? el.dataset.k : null, typed = key && el.type === "number" ? el.value : null, open = new Set([...root.querySelectorAll("details[data-d][open]")].map((x) => x.dataset.d)), sx = [...root.querySelectorAll("[data-sx]")].map((x) => [x.dataset.sx, x.scrollLeft]);
    if (!S.r) { root.innerHTML = `<div class="enh"><p class="e-err" role="alert">${esc(S.err || "계산 중")}</p></div>`; return; }
    if (S.after) { S.msg = S.after; S.after = ""; }
    S.ui.n = S.ui.n || Math.max(1, S.d.steps.find((s) => s.to === S.d.focus).rates.length - 1);
    root.innerHTML = `<div class="enh">${bar()}<p class="e-err" role="alert"${S.err ? "" : " hidden"}>${esc(S.err)}</p><p class="e-msg" role="status">${esc(S.msg)}</p>
      <div class="e-work"><div class="e-l">${table()}${compare()}</div><div class="e-r">${panel()}</div></div>
      <div class="e-work e-2nd"><div class="e-l">${chart()}</div><div class="e-r">${receipt()}${payable()}</div></div>
      ${sweep()}${plans()}${pathView()}${facts()}</div>`;
    for (const x of root.querySelectorAll("details[data-d]")) if (open.has(x.dataset.d)) x.open = true;
    for (const [k, v] of sx) { const x = root.querySelector(`[data-sx="${k}"]`); if (x) x.scrollLeft = v; }
    if (key) { const x = root.querySelector(`[data-k="${CSS.escape(key)}"]`); if (x) { if (typed !== null && x.type === "number" && Number(typed) === Number(x.value) && typed !== "") x.value = typed; x.focus({ preventScroll: true }); } }
    root.dataset.state = "ready";
    if (A.drawn) A.drawn();
  }

  function bar() {
    const d = S.d, gs = A.base.gears, lvls = [...new Set(gs.map((g) => g.level))], g = gs.find((x) => x.key === d.gear.key) || gs[0], v = d.source && !d.source.id;
    const range = (k, cur, list) => `<select data-k="${k}" aria-label="${k === "from" ? "시작 강화" : "목표 강화"}">${list.map((t) => opt(t, `+${t}`, cur)).join("")}</select>`;
    const all = g.steps.map((s) => s.to);
    return `<div class="e-bar">
      <label>장비 레벨<select data-k="level">${lvls.map((l) => opt(l, l, d.gear.level)).join("")}</select></label>
      <label>장비·부위<select data-k="gear">${gs.filter((x) => x.level === d.gear.level).map((x) => opt(x.key, x.name, d.gear.key)).join("")}</select></label>
      <label>강화 범위<span class="e-range">${range("from", d.from, [g.from, ...all.slice(0, -1)])} → ${range("to", d.to, all.filter((t) => t > d.from))}</span></label>
      <label>기준안<select data-k="base">${d.plans.map((p) => opt(p.id, p.name, d.base)).join("")}</select></label>
      <label>비교안<select data-k="pick">${d.plans.map((p) => opt(p.id, p.name, d.pick)).join("")}</select></label>
      <div class="e-src"><b>${esc(d.name)}</b><span title="${esc((d.source || {}).sha || "")}">${v ? esc(d.note || "가상 예시") : `기준 원본 ${esc((d.source.label || "").split("(")[0].trim())} · ${esc((d.source.sha || "").slice(0, 8))}`}${S.saved ? ` · 저장 ${S.saved.version}판` : ""}${S.dirty ? " · 저장 안 한 변경" : ""}</span></div>
      <div class="e-tools"><button type="button" data-k="undo"${S.undo.length ? "" : " disabled"}>되돌리기</button><button type="button" class="pri" data-k="save">저장</button><button type="button" data-k="copy">새 이름으로 복사</button>
        <select data-k="open" aria-label="저장한 설계 열기"><option value="">열기…</option>${opt("@base", "처음 값", "")}${A.base.virtual ? opt("@virtual", "가상 단가 예시", "") : ""}${(A.saved() || []).map((x) => opt(x.id, `${x.name} · ${x.version}판 · ${String(x.saved).slice(0, 10)}`, "")).join("")}</select>
        ${A.share ? '<button type="button" data-k="share">링크 복사</button>' : ""}${A.exportXlsx ? '<button type="button" data-k="xlsx">엑셀</button>' : ""}</div></div>`;
  }

  const pair = (a, b, f, low = true) => { const x = f(a), y = f(b); return x === y ? `<span class="v1">${x}</span>` : `<span class="v0">${x}</span><span class="v1">${y}</span>`; };
  function table() {
    const d = S.d, b = d.base, p = d.pick, P = plan(p);
    const row = (to) => {
      const st = d.steps.find((s) => s.to === to), x = stepRes(b, to), y = stepRes(p, to), on = to === d.focus, lo = st.loss || {}, err = y.error || x.error, aids = Object.keys(d.aids), r = ruleOf(P, to), cur = r.length ? r[r.length - 1].aid : "";
      const loss = [vec(lo.items) !== "-" ? vec(lo.items) : "", lo.gear ? `장비 가치 ${n0(lo.gear)}%` : ""].filter(Boolean).join(" · ");
      const after = y.rows ? y.rows.map((q) => (q.up ? `<b>${n0(q.rate)}</b>` : n0(q.rate))).join(" ") : "-";
      return `<tr class="${on ? "on" : ""}" data-row="${to}"><th scope="row"><button type="button" class="e-step" data-k="focus:${to}" aria-pressed="${on}">${lv(to)}</button></th>
        <td class="num" data-l="기본 확률">${st.rates.map((q) => n0(q)).join(" ")}<small>%</small><small class="b">${st.rates[st.rates.length - 1] >= 100 ? `${st.rates.length}번째에 확정` : "확정 없음"}</small></td>
        <td data-l="1회 비용" class="cost">${vec(st.cost)}</td><td data-l="실패하면">${loss ? esc(loss) + " 더 잃음" : "단계 유지"}</td>
        <td data-l="선택 재료"><select data-k="use:${to}" aria-label="${lv(to)} 선택 재료">${opt("", "없음", cur)}${aids.map((k) => opt(k, `${d.aids[k].name} +${n0(upAt(d.aids[k], to))}`, cur)).join("")}</select>${r.length && (r.length > 1 || r[0].from) ? `<small>${esc(ruleText(P, to))}</small>` : ""}</td>
        ${err ? `<td colspan="4" class="e-why">${esc(err)}</td>` : `<td class="num" data-l="보정 후 확률">${after}<small>%</small></td><td class="num" data-l="평균 시도">${pair(x, y, (q) => n0(q.tries))}</td><td class="num" data-l="시도 P90">${pair(x, y, (q) => `${q.p90}회`)}</td><td class="num" data-l="평균 비용">${x.money && y.money ? pair(x, y, (q) => n0(q.money.mean)) : NONE}</td>`}</tr>`;
    };
    const x = S.r.plans[b].path, y = S.r.plans[p].path;
    return `<div class="e-wrap" data-sx="t"><table class="e-steps"><caption>단계표 <span class="key"><i class="k0"></i>${esc(plan(b).name)} <i class="k1"></i>${esc(P.name)}</span></caption><thead><tr><th>단계</th><th class="num">기본 확률(1번째부터)</th><th>1회 비용</th><th>실패하면</th><th>선택 재료</th><th class="num">보정 후 확률</th><th class="num">평균 시도</th><th class="num">시도 P90</th><th class="num">평균 비용</th></tr></thead>
      <tbody>${tos().map(row).join("")}</tbody><tfoot><tr><th scope="row">전체</th><td colspan="5">${x.error || y.error ? esc(y.error || x.error) : "이어서 끝까지 갔을 때의 분포(단계별 P90의 합이 아니다)"}</td>${x.error || y.error ? '<td colspan="3">-</td>' : `<td class="num">${pair(x, y, (q) => n0(q.tries))}</td><td class="num">${pair(x, y, (q) => `${q.p90}회`)}</td><td class="num">${x.money && y.money ? pair(x, y, (q) => n0(q.money.mean)) : NONE}</td>`}</tr></tfoot></table></div>`;
  }

  function compare() {
    const d = S.d, n = S.ui.n, a = stepRes(d.base), b = stepRes(d.pick), pv = S.prev && S.prev.focus === d.focus && S.prev.pick === d.pick ? S.prev : null;
    if (a.error || b.error) return `<p class="e-why">${esc(b.error || a.error)}</p>`;
    const cols = [["첫 시도", (x) => pc(x.rows[0].rate / 100, 0)], [`${n}회 안 성공`, (x) => pc(within(x, n), 2)], ["평균 시도", (x) => `${n0(x.tries, 3)}회`], ["시도 P90", (x) => `${x.p90}회`], ["시도 P95", (x) => `${x.p95}회`], ["확정까지", (x) => pc(x.sure, 2)],
      ["평균 재료", (x) => `${n0(Object.values(x.aid).reduce((s, v) => s + v, 0))}개`], ["평균 비용", (x) => (x.money ? n0(x.money.mean) : NONE)], ["비용 P90", (x) => (x.money ? n0(x.money.p90) : NONE)], ["비용 P95", (x) => (x.money ? n0(x.money.p95) : NONE)]];
    const line = (cls, label, x, ref) => `<tr class="${cls}" data-cmp="${cls}"><th scope="row">${label}</th>${cols.map(([c, f]) => { const v = f(x), was = ref && f(ref); return `<td class="num${ref && was !== v ? " chg" : ""}" data-l="${esc(c)}">${v}</td>`; }).join("")}</tr>`;
    const cut = (x, q, t) => (x[q] > 1 ? `${x[q] - 1}회까지 ${pc(within(x, x[q] - 1), 2)}, ${x[q]}회까지 ${pc(within(x, x[q]), 2)}이므로 ${t}은 ${x[q]}회` : `1회에 ${pc(within(x, 1), 2)}이므로 ${t}은 1회`);
    return `<div class="e-wrap" data-sx="c"><table class="e-cmp"><caption>${lv(d.focus)} 한 단계 <label class="mini">성공률을 볼 횟수 ${inp("n", n, { min: 1, max: 40, step: 1, label: "성공률을 볼 횟수" })}</label></caption><thead><tr><th></th>${cols.map(([c]) => `<th>${c}</th>`).join("")}</tr></thead><tbody>
      ${line("p0", esc(plan(d.base).name), a)}${line("p1", esc(plan(d.pick).name), b, pv && pv.res)}${pv ? line("pp", `바꾸기 전 <small>${esc(pv.label)}</small>`, pv.res) : ""}</tbody></table></div>
      <p class="e-read" id="e-read">${esc(plan(d.pick).name)}: ${b.p90 === b.p95 ? cut(b, "p90", "P90·P95") : `${cut(b, "p90", "P90")}, ${cut(b, "p95", "P95")}`}다. ${mc()}</p>`;
  }
  function mc() {
    const m = S.r.plans[S.d.pick].mc;
    return m && !m.error ? `정확한 분포에서 읽은 값이고, 같은 확률로 ${n0(m.n)}명을 뽑아 보면 평균 ${n0(m.tries, 3)}회 · P90 ${m.p90}회 · P95 ${m.p95}회다.` : "";
  }

  function panel() {
    const d = S.d, to = d.focus, p = plan(d.pick), r = ruleOf(p, to), last = r[r.length - 1], first = r.length > 1 ? r[0] : null, aids = Object.entries(d.aids), st = d.steps.find((s) => s.to === to);
    const aid = ([k, a]) => {
      const own = (a.ups || {})[String(to)] !== undefined, up = upAt(a, to), used = last && r.some((x) => x.aid === k), u = S.r.unit[k];
      return `<fieldset class="e-aid${used ? " used" : ""}" data-aid="${k}"><legend>${esc(a.name)} <span>${esc(a.full || "")}</span> ${a.level ? `<em class="lv ${LEVEL[a.level] || "un"}">보정 근거: ${esc(a.level)}</em>` : ""}</legend>
        <div class="e-line"><span>보정</span><button type="button" data-k="up-:${k}" aria-label="${esc(a.name)} 보정 1%p 내리기">−</button>${inp(`up:${k}`, up, { max: 100, label: `${a.name} 보정(%p)`, cls: "big" })}<button type="button" data-k="up+:${k}" aria-label="${esc(a.name)} 보정 1%p 올리기">+</button><span>%p${own ? ` · ${lv(to)}만` : ""}</span></div>
        <div class="e-line"><label>개당 단가 ${inp(`price:${k}`, a.get === "buy" ? (a.price || {}).v : u.v, { ph: "비어 있음", label: `${a.name} 개당 단가` })}</label>${a.get === "make" ? `<small>제작: ${vec(a.make)}</small>` : `<select data-k="kind:${k}" aria-label="${esc(a.name)} 단가의 뜻">${opt("buy", "실제 구입비", (a.price || {}).kind)}${opt("eval", "평가 단가", (a.price || {}).kind)}</select>`}</div>
        <details data-d="aid-${k}"><summary>획득·투입 규칙 <small>${a.get === "make" ? "제작" : "구입"} · 보유 ${n0(a.have || 0)}개 · ${a.mode === "swap" ? `대체(설계 가정) ${a.swap && a.swap.item ? `${esc(short(a.swap.item))} ${n0(a.swap.qty)}개` : "입력 필요"}` : "추가 투입"}</small></summary>
          <div class="e-line"><span>획득</span>${seg(`get:${k}`, [["make", "제작"], ["buy", "구입"]], a.get || "buy", "획득 경로")}<label>보유 ${inp(`have:${k}`, a.have || 0, { step: 1, label: `${a.name} 보유 수량` })}</label></div>
          ${a.get === "make" ? `<div class="e-line e-items">${Object.entries(a.make || {}).map(([i, q]) => `<label>${esc(short(i))} ${inp(`make:${k}:${i}`, q, { label: `${a.name} 제작 재료 ${short(i)}` })}</label>`).join("")}</div>` : ""}
          <div class="e-line"><span>투입</span>${seg(`mode:${k}`, [["add", "추가 투입"], ["swap", "기본 재료 대체"]], a.mode || "add", "투입 방식")}<label>한 번에 ${inp(`per:${k}`, a.per || 1, { min: 1, step: 1, label: `${a.name} 한 번에 쓰는 개수` })}개</label></div>
          ${a.mode === "swap" ? `<div class="e-line"><select data-k="swapi:${k}" aria-label="빠지는 기본 재료">${opt("", "빠지는 재료", (a.swap || {}).item)}${Object.keys(st.cost).map((i) => opt(i, short(i), (a.swap || {}).item)).join("")}</select><label>빠지는 수량 ${inp(`swapq:${k}`, (a.swap || {}).qty, { label: "빠지는 수량" })}</label></div><small class="e-asm">설계 가정: 공식 자료에서 대체 여부와 수량을 확인하지 못했다</small>` : ""}</details></fieldset>`;
    };
    const items = [...new Set([...d.steps.flatMap((s) => Object.keys(s.cost)), ...aids.flatMap(([, a]) => (a.get === "make" ? Object.keys(a.make || {}) : []))])].filter((i) => !aids.some(([, a]) => a.item === i));
    return `<div class="e-panel"><h2>${lv(to)} 고치기 <small>${esc(p.name)}</small></h2>
      <div class="e-line"><span>쓸 재료</span>${seg("aid", [["", "없음"], ...aids.map(([k, a]) => [k, a.name])], last ? last.aid : "", "이 단계에 쓸 선택 재료")}</div>
      ${last ? `<div class="e-line"><label>${inp("after", last.from || 0, { max: 40, step: 1, label: "몇 번 실패한 뒤부터" })}번 실패한 뒤부터</label>${last.from ? `<label>그 전에는 <select data-k="early">${opt("", "없음", first ? first.aid : "")}${aids.filter(([k]) => k !== last.aid).map(([k, a]) => opt(k, a.name, first ? first.aid : "")).join("")}</select></label>` : ""}<button type="button" data-k="everywhere">모든 단계에 같게</button></div>` : ""}
      <div class="e-line"><span>보정을 고칠 범위</span>${seg("scope", [["all", "모든 단계"], ["one", `${lv(to)}만`]], S.ui.scope, "보정을 고칠 범위")}</div>
      ${aids.map(aid).join("")}
      <details data-d="cost"><summary>1회 비용·확률·단가 고치기</summary><div class="e-grid"><b></b><b>${lv(to)} 수량</b><b>개당 단가</b><b>단가의 뜻</b>${items.map((i) => { const pr = d.prices[i] || {}; return `<span>${esc(short(i))}</span>${i in st.cost ? inp(`cost:${i}`, st.cost[i], { label: `${short(i)} 수량` }) : "<i>-</i>"}${inp(`pv:${i}`, pr.v, { ph: "비어 있음", label: `${short(i)} 단가` })}<select data-k="pk:${i}" aria-label="${esc(short(i))} 단가의 뜻">${opt("eval", "평가 단가", pr.kind)}${opt("buy", "실제 구입비", pr.kind)}</select><input type="text" class="wide" data-k="ps:${i}" value="${esc(pr.src || "")}" placeholder="${esc(short(i))} 단가의 출처" aria-label="${esc(short(i))} 단가의 출처">`; }).join("")}</div>
        <label class="e-line">차수별 확률(%) <input type="text" data-k="rates" value="${st.rates.join(", ")}"></label></details>
      <details data-d="loss"><summary>실패했을 때 잃는 것 <small>${(st.loss || {}).gear ? `장비 가치 ${n0(st.loss.gear)}%` : "없음"}</small></summary>
        <div class="e-line"><label>장비 가치 ${inp("gearv", d.gear.value, { ph: "비어 있음", label: "장비 가치" })}</label><label>실패마다 잃는 비율 ${inp("lossg", (st.loss || {}).gear || 0, { max: 100, label: "실패마다 잃는 장비 가치 비율" })}%</label></div>
        ${Object.keys(st.cost).map((i) => `<label class="e-line">${esc(short(i))} 추가 손실 ${inp(`lossi:${i}`, ((st.loss || {}).items || {})[i] || 0, { label: `${short(i)} 추가 손실` })}</label>`).join("")}
        <small>${gearNote()}</small></details></div>`;
  }
  function gearNote() {
    const d = S.d, x = S.r.plans[d.pick].path, st = d.steps.find((s) => s.to === d.focus), g = d.gear.value;
    const a = (st.loss || {}).gear ? "실패할 때마다 적은 비율만큼 장비 값을 다시 채우는 비용으로 더한다." : "실패해도 장비가 남으므로 장비 가치를 바꿔도 강화 비용은 그대로다.";
    return `${a} ${isNum(g) && g > 0 && x.money ? `전체 평균 비용은 장비 가치의 ${pc(x.money.mean / g)}이다.` : ""} 강화 단계가 내려가는 규칙은 아직 셈하지 못한다.`;
  }

  // 그래프: 폭에 맞춰 다시 그려 글자 크기를 유지한다
  const W = () => Math.max(300, Math.min(900, (root.clientWidth || 900) * (root.clientWidth > 1000 ? 0.6 : 1) - 40));
  function chart() {
    const d = S.d, a = stepRes(d.base), b = stepRes(d.pick), c = S.ui.chart, pv = S.prev && S.prev.focus === d.focus && S.prev.pick === d.pick ? S.prev.res : null;
    const head = `<div class="e-head"><h2>${lv(d.focus)} ${c === "rate" ? "시도 횟수와 누적 성공률" : "예산과 달성률"}</h2>${seg("chart", [["rate", "시도 횟수"], ["cost", "예산"]], c, "그래프 가로축")}</div>`;
    if (a.error || b.error) return `<section class="e-card">${head}<p class="e-why">${esc(b.error || a.error)}</p></section>`;
    return `<section class="e-card" id="e-chart">${head}${c === "rate" ? rate(a, b, pv) : cost(a, b)}</section>`;
  }
  const PLOT = { l: 46, r: 42, t: 14, b: 34, h: 250 };
  function frame(w, xt) {
    const { l, r, t, b, h } = PLOT, y = (v) => t + (1 - v) * (h - t - b);
    return [y, `${[0, 0.25, 0.5, 0.75, 1].map((v) => `<line class="grid" x1="${l}" x2="${w - r}" y1="${y(v)}" y2="${y(v)}"/><text class="ax" x="${l - 6}" y="${y(v) + 4}" text-anchor="end">${v * 100}%</text>`).join("")}
      ${[0.9, 0.95].map((v) => `<line class="ref" x1="${l}" x2="${w - r}" y1="${y(v)}" y2="${y(v)}"/><text class="ax" x="${w - r + 4}" y="${y(v) + (v === 0.9 ? 12 : 0)}">${v * 100}%</text>`).join("")}<text class="ax" x="${(l + w - r) / 2}" y="${h - 3}" text-anchor="middle">${xt}</text>`];
  }
  const ticks = (max) => { const p = 10 ** Math.floor(Math.log10(max / 4)), st = [1, 2, 2.5, 5, 10].map((m) => m * p).find((m) => max / m <= 5); return Array.from({ length: Math.floor(max / st) }, (_, i) => (i + 1) * st); };
  function rate(a, b, pv) {
    const w = W(), n = Math.max(a.rows.length, b.rows.length), [y, bg] = frame(w, "시도 횟수"), x = (i) => PLOT.l + 14 + (n > 1 ? ((i - 1) / (n - 1)) * (w - PLOT.l - PLOT.r - 28) : 0);
    const at = (r, i) => r.rows[Math.min(i, r.rows.length) - 1].cum, pts = Array.from({ length: n }, (_, i) => i + 1);
    const line = (r, c) => `<path class="ln ${c}" d="${pts.map((i, k) => `${k ? "L" : "M"}${x(i).toFixed(1)} ${y(at(r, i)).toFixed(1)}`).join("")}"/>`;
    const dot = (r, c, t) => pts.map((i) => `<circle class="pt ${c}" cx="${x(i)}" cy="${y(at(r, i))}" r="4.5"><title>${esc(t)} ${i}회까지 ${pc(at(r, i), 2)}</title></circle>`).join("");
    const A0 = plan(S.d.base).name, B0 = plan(S.d.pick).name;
    return `<svg class="e-svg" width="${w}" height="${PLOT.h}" viewBox="0 0 ${w} ${PLOT.h}" role="img" aria-label="${esc(`${B0} ${b.p90}회까지 ${pc(at(b, b.p90))}`)}">${bg}${pts.map((i) => `<text class="ax" x="${x(i)}" y="${PLOT.h - 18}" text-anchor="middle">${i}</text>`).join("")}
      ${pv ? line(pv, "pp") : ""}${line(a, "p0")}${line(b, "p1")}${dot(a, "p0", A0)}${dot(b, "p1", B0)}</svg>
      <p class="e-key"><i class="k0"></i>${esc(A0)} <i class="k1"></i>${esc(B0)}${pv ? ' <i class="kp"></i>바꾸기 전' : ""}</p>
      <div class="e-wrap" data-sx="r"><table class="e-tries"><thead><tr><th>시도</th>${pts.map((i) => `<th class="num">${i}번째</th>`).join("")}</tr></thead><tbody>
      ${[[a, "p0", A0], [b, "p1", B0]].map(([r, c, t]) => `<tr class="${c} hd"><th scope="row">${esc(t)} · 누적 성공</th>${pts.map((i) => `<td class="num">${pc(at(r, i), 2)}</td>`).join("")}</tr>
      <tr><th scope="row">이번 확률</th>${pts.map((i) => `<td class="num">${r.rows[i - 1] ? `${n0(r.rows[i - 1].rate)}%` : "-"}</td>`).join("")}</tr><tr><th scope="row">남은 실패자</th>${pts.map((i) => `<td class="num">${pc(1 - at(r, i), 2)}</td>`).join("")}</tr>
      <tr><th scope="row">여기까지 쓴 비용</th>${pts.map((i) => `<td class="num">${r.rows[i - 1] ? (r.money ? n0(r.rows[i - 1].spent) : spentQty(r === a ? S.d.base : S.d.pick, i)) : "-"}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }
  function spentQty(id, i) {           // 단가가 없으면 가장 많이 드는 강화석 대신 영수증의 품목 수량을 그대로 쌓아 보인다
    const o = {};
    for (const r of (S.r.plans[id].receipts || []).slice(0, i)) { for (const [k, v] of Object.entries(r.pay)) o[k] = (o[k] || 0) + v; for (const [k, v] of Object.entries(r.use)) o[k] = (o[k] || 0) + v; }
    return `<small>${vec(o, "<br>")}</small>`;
  }
  function cost(a, b) {
    const d = S.d, bud = d.budget || {}, A0 = plan(d.base).name, B0 = plan(d.pick).name;
    if (!a.money || !b.money) {
      const f = [S.r.plans[d.base].afford, S.r.plans[d.pick].afford], st = d.steps.find((s) => s.to === d.focus), its = [...new Set([...Object.keys(st.cost), ...Object.keys(b.make)])].filter((i) => !Object.values(d.aids).some((x) => x.item === i && x.get === "make"));
      return `<p>단가가 비어 있어 금액 대신 가진 재료로 셈한다. 가진 양을 적으면 그만큼으로 몇 번까지 시도할 수 있는지 나온다.</p><div class="e-line e-items">${its.map((i) => `<label>${esc(short(i))} ${inp(`bud:${i}`, bud[i], { ph: "넉넉함", label: `${short(i)} 예산` })}</label>`).join("")}</div>
        ${f[0] ? `<table class="e-mini"><thead><tr><th></th><th>가능한 시도</th><th>그 안에 성공</th><th>먼저 떨어지는 것</th></tr></thead><tbody>${f.map((x, i) => `<tr class="p${i}"><th scope="row">${esc(i ? B0 : A0)}</th><td class="num">${x.p > 1 - 1e-9 ? "끝까지" : `${x.tries}회`}</td><td class="num">${pc(x.p, 2)}</td><td>${x.short.map((k) => esc(short(k))).join(", ") || "없음"}</td></tr>`).join("")}</tbody></table>` : ""}`;
    }
    const w = W(), max = Math.max(a.money.dist.at(-1)[0], b.money.dist.at(-1)[0], bud.money || 0) * 1.02, [y, bg] = frame(w, "총비용"), x = (v) => PLOT.l + (v / max) * (w - PLOT.l - PLOT.r);
    const cum = (m, v) => m.dist.reduce((s, [c, p]) => s + (c <= v + 1e-9 ? p : 0), 0);
    const line = (m, c) => { let s = 0, q = `M${x(0)} ${y(0)}`; for (const [v, p] of m.dist) { q += `L${x(v).toFixed(1)} ${y(s).toFixed(1)}`; s += p; q += `L${x(v).toFixed(1)} ${y(s).toFixed(1)}`; } return `<path class="ln ${c}" d="${q}L${x(max)} ${y(s)}"/>`; };
    return `<svg class="e-svg" width="${w}" height="${PLOT.h}" viewBox="0 0 ${w} ${PLOT.h}" role="img" aria-label="총비용의 누적 분포">${bg}${ticks(max).map((v) => `<text class="ax" x="${x(v)}" y="${PLOT.h - 18}" text-anchor="middle">${n0(v, 0)}</text>`).join("")}${line(a.money, "p0")}${line(b.money, "p1")}${isNum(bud.money) ? `<line class="bud" x1="${x(bud.money)}" x2="${x(bud.money)}" y1="${PLOT.t}" y2="${y(0)}"/>` : ""}</svg>
      <p class="e-key"><i class="k0"></i>${esc(A0)} <i class="k1"></i>${esc(B0)}</p><div class="e-line"><label>예산 ${inp("bud:money", bud.money, { ph: "금액", label: "예산 금액" })}</label></div>
      <table class="e-mini"><thead><tr><th></th><th>비용 P50</th><th>P90</th><th>P95</th><th>${isNum(bud.money) ? `${n0(bud.money)} 안에 성공` : "예산 안 성공"}</th></tr></thead><tbody>${[[a, A0], [b, B0]].map(([r, t], i) => `<tr class="p${i}"><th scope="row">${esc(t)}</th><td class="num">${n0(r.money.p50)}</td><td class="num">${n0(r.money.p90)}</td><td class="num">${n0(r.money.p95)}</td><td class="num">${isNum(bud.money) ? pc(cum(r.money, bud.money), 2) : "-"}</td></tr>`).join("")}</tbody></table>`;
  }

  function receipt() {
    const d = S.d, rs = S.r.plans[d.pick].receipts;
    if (!rs) return "";
    const i = Math.min(S.ui.try || 0, rs.length - 1), r = rs[i], a = r.aid ? d.aids[r.aid] : null;
    const its = [...new Set([...Object.keys(r.base), ...Object.keys(r.use)])], q = (v) => (v ? n0(v) : "·");
    return `<section class="e-card" id="e-receipt"><div class="e-head"><h2>시도 전 영수증</h2><select data-k="try" aria-label="몇 번째 시도">${rs.map((_, k) => opt(k, `${k + 1}번째 시도`, i)).join("")}</select></div>
      <table class="e-mini"><thead><tr><th>품목</th><th>기본 비용</th><th>빠진 비용</th><th>선택 재료</th><th>실제 결제</th></tr></thead><tbody>${its.map((k) => `<tr><th scope="row">${esc(short(k))}</th><td class="num">${q(r.base[k])}</td><td class="num">${r.off[k] ? `−${n0(r.off[k])}` : "·"}</td><td class="num">${q(r.use[k])}</td><td class="num"><b>${n0((r.pay[k] || 0) + (r.use[k] || 0))}</b></td></tr>`).join("")}</tbody></table>
      <p>성공 확률 ${n0(r.base_rate)}%${r.aid ? ` + ${n0(r.up)}%p = ${n0(r.rate)}%` : r.base_rate >= 100 ? " · 확정이라 선택 재료를 쓰지 않는다" : ""}</p>
      ${a ? `<p class="e-craft">${r.own ? `보유품 ${n0(r.own)}개 사용` : ""}${r.own && r.got ? " · " : ""}${r.got ? (a.get === "make" ? `따로 제작 ${n0(r.got)}개: ${made(r)}` : `따로 구입 ${n0(r.got)}개`) : r.own ? " · 제작비는 다시 들지 않는다" : ""}</p>` : ""}</section>`;
  }

  // 제작식 중간에 드는 다른 선택 재료는 그 재료의 원료로 풀어 셌으므로 따로 적는다
  function made(r) {
    const mid = Object.values(S.d.aids).filter((x) => x.item in r.make && !(x.item in r.use) && x.get === "make" && Object.keys(x.make || {}).length).map((x) => x.item);
    return vec(Object.fromEntries(Object.entries(r.make).filter(([i]) => !mid.includes(i)))) + (mid.length ? ` (중간에 만드는 ${mid.map((i) => `${esc(short(i))} ${n0(r.make[i])}개`).join(", ")}의 원료 포함)` : "");
  }
  function payable() {
    const d = S.d, R = S.r.plans, L = [];
    const add = (id, ref, k) => { const be = ((R[id] || {}).be || {})[ref]; if (be && be[k]) L.push([`${d.aids[k].name}(+${n0(upAt(d.aids[k], d.focus))}%p) ↔ ${plan(ref).name}`, be[k], k]); };
    const ks = Object.keys(d.aids);
    for (const k of ks) if (plan(k)) add(k, "none", k);
    if (plan(ks[0]) && plan(ks[1])) add(ks[1], ks[0], ks[1]);
    if (!plan(d.pick).fixed && d.base !== d.pick) for (const k of ks) if ((stepRes(d.pick).aid || {})[k] && !(d.base === "none" && stepRes(d.pick).aid[k] === stepRes(k).aid[k])) add(d.pick, d.base, k);
    if (!L.length) return "";
    const u = (k) => S.r.unit[k].v;
    return `<section class="e-card" id="e-pay"><h2>재료 하나에 더 낼 수 있는 값</h2><div class="e-wrap" data-sx="y"><table class="e-mini"><thead><tr><th>${lv(d.focus)}</th><th>개당 줄어드는 시도</th><th>평균 비용이 같아지는 단가</th><th>지금 단가</th></tr></thead><tbody>
      ${L.map(([t, b, k]) => `<tr><th scope="row">${esc(t)}</th><td class="num">${n0(b.per_try, 4)}회</td><td class="num wrap">${b.step.v !== null ? `<b>${n0(b.step.v)}</b>` : `${esc(b.step.why)}${b.step.missing ? `<small>${b.step.missing.map((m) => esc(short(m))).join(", ")}</small>` : ""}`}</td><td class="num">${isNum(u(k)) ? n0(u(k)) : NONE}</td></tr>`).join("")}</tbody></table></div><p><small>단가가 이 값보다 낮으면 평균 비용이 줄고, 높으면 는다. 단가가 비어 있으면 줄어드는 시도 횟수에 1회 비용을 곱해 견준다.</small></p></section>`;
  }

  function sweep() {
    const d = S.d, k = d.aids[S.ui.sweep] ? S.ui.sweep : Object.keys(d.aids)[0], sw = S.r.sweep[k], n = S.ui.n;
    const head = `<div class="e-head"><h2>보정폭 비교 <small>${lv(d.focus)}</small></h2>${seg("sweep", Object.entries(d.aids).map(([x, a]) => [x, a.name]), k, "비교할 재료")}</div>`;
    if (sw.error) return `<section class="e-card" id="e-sweep">${head}<p class="e-why">${esc(sw.error)}</p></section>`;
    const at = (r) => r.cum[Math.min(n, r.cum.length) - 1], w = Math.min(520, W()), rs = sw.rows, ys = rs.map(at), lo = Math.floor(Math.min(...ys) * 20) / 20, hi = Math.ceil(Math.max(...ys, 0.9) * 20) / 20, H = 230, mx = Math.max(...rs.map((r) => r.up)) || 1;
    const x = (v) => 48 + (v / mx) * (w - 76), y = (v) => 14 + ((hi - v) / (hi - lo || 1)) * (H - 52), grid = Array.from({ length: Math.round((hi - lo) / 0.05) + 1 }, (_, i) => lo + i * 0.05);
    return `<section class="e-card" id="e-sweep">${head}<div class="e-two"><div><svg class="e-svg" width="${w}" height="${H}" viewBox="0 0 ${w} ${H}" role="img" aria-label="보정에 따른 ${n}회 안 성공률">${grid.map((v) => `<line class="${Math.abs(v - 0.9) < 1e-9 || Math.abs(v - 0.95) < 1e-9 ? "ref" : "grid"}" x1="48" x2="${w - 28}" y1="${y(v)}" y2="${y(v)}"/><text class="ax" x="42" y="${y(v) + 4}" text-anchor="end">${pc(v, 0)}</text>`).join("")}
      <path class="ln p1" d="${rs.map((r, i) => `${i ? "L" : "M"}${x(r.up).toFixed(1)} ${y(at(r)).toFixed(1)}`).join("")}"/>${rs.map((r) => `<circle class="pt ${r.mine ? "p1 me" : "p1"}" cx="${x(r.up)}" cy="${y(at(r))}" r="${r.mine ? 7 : 4}"><title>+${n0(r.up)}%p ${pc(at(r), 2)}</title></circle><text class="ax" x="${x(r.up)}" y="${H - 20}" text-anchor="middle">${n0(r.up)}</text>`).join("")}<text class="ax" x="${w / 2}" y="${H - 4}" text-anchor="middle">보정(%p) · 세로는 ${n}회 안 성공률</text></svg></div>
      <div class="e-wrap" data-sx="s"><table class="e-mini e-sw"><thead><tr><th>보정</th><th>${n}회 안 성공</th><th>확정까지</th><th>평균 시도</th><th>P90</th><th>P95</th><th>재료</th><th>더 낼 수 있는 단가</th></tr></thead><tbody>${rs.map((r) => `<tr class="${r.mine ? "on" : ""}" data-up="${r.up}"><th scope="row"><button type="button" data-k="setup:${k}:${r.up}">+${n0(r.up)}%p</button>${r.mine ? " 지금" : ""}</th><td class="num">${pc(at(r), 2)}</td><td class="num">${pc(r.sure, 2)}</td><td class="num">${n0(r.tries, 3)}</td><td class="num">${r.p90}회</td><td class="num">${r.p95}회</td><td class="num">${n0(r.aid)}개</td><td class="num">${r.payable !== null ? n0(r.payable) : r.per_try === null ? "해당 없음" : `1회 비용 × ${n0(r.per_try, 4)}`}</td></tr>`).join("")}</tbody></table></div></div></section>`;
  }

  // ---------------------------------------------------------------- 비교안 표 · 기준 · 메모
  const found = (id) => { const k = S.r.plans[id].key; for (const x of A.runs()) { const p = x.plans.find((q) => q.key === k); if (p && x.state === "done") return [x, p]; } return null; };
  const waiting = (id) => { const k = S.r.plans[id].key; return A.runs().find((x) => ["queued", "running"].includes(x.state) && x.plans.some((q) => q.key === k)); };
  function status(id) {
    if (S.r.plans[id].path.error) return '<span class="e-st no">쓸 수 없음</span>';
    return found(id) ? '<span class="e-st ok">성장 경로 결과 있음</span>' : waiting(id) ? '<span class="e-st">성장 경로 실행 중</span>' : '<span class="e-st">단계 계산 완료 / 성장 경로 미실행</span>';
  }
  function plans() {
    const d = S.d, c = d.crit, M = A.base.metrics, P = plan(d.pick), items = [...new Set(d.plans.flatMap((p) => { const x = S.r.plans[p.id].path; return x.error ? [] : [...Object.keys(x.qty), ...Object.keys(x.make)]; }))],
      both = items.filter((i) => d.steps[0].cost[i] && Object.values(d.aids).some((x) => (x.make || {})[i])).sort((x, y) => d.steps[0].cost[x] - d.steps[0].cost[y]), it = items.includes(S.ui.item) ? S.ui.item : both[0] || items[0];
    S.ui.item = it;
    return `<section class="e-card" id="e-plans"><div class="e-head"><h2>비교안 <small>+${d.from}→+${d.to} 전체</small></h2><button type="button" data-k="addplan">안 추가</button></div>
      <div class="e-wrap" data-sx="p"><table class="e-mini"><thead><tr><th>안</th>${tos().map((t) => `<th class="txt">${lv(t)}</th>`).join("")}<th>평균 시도</th><th>P90</th><th>P95</th><th>선택 재료</th><th><select data-k="item" aria-label="총소비를 볼 품목">${items.map((i) => opt(i, short(i), it)).join("")}</select> 강화+제작</th><th>평균 비용</th><th>비용 P90</th><th>비용 P95</th>${c ? '<th class="txt">기준</th>' : ""}<th class="txt">상태</th></tr></thead><tbody>
      ${d.plans.map((p) => { const x = S.r.plans[p.id], q = x.path, on = p.id === d.pick; return `<tr class="${on ? "on" : ""}" data-plan="${esc(p.id)}"><th scope="row"><button type="button" data-k="pickp:${esc(p.id)}" aria-pressed="${on}">${esc(p.name)}</button></th>${tos().map((t) => `<td>${esc(ruleText(p, t))}</td>`).join("")}
        ${q.error ? `<td colspan="8" class="e-why">${esc(q.error)}</td>` : `<td class="num">${n0(q.tries)}</td><td class="num">${q.p90}회</td><td class="num">${q.p95}회</td><td class="num">${Object.entries(q.aid).filter(([, v]) => v).map(([k, v]) => `${esc(d.aids[k].name)} ${n0(v)}`).join("<br>") || "-"}</td><td class="num">${n0((q.qty[it] || 0) + (q.make[it] || 0), 1)}<small>${n0(q.qty[it] || 0, 1)} + ${n0(q.make[it] || 0, 1)}</small></td><td class="num">${q.money ? n0(q.money.mean) : NONE}</td><td class="num">${q.money ? n0(q.money.p90) : NONE}</td><td class="num">${q.money ? n0(q.money.p95) : NONE}</td>`}
        ${c ? `<td>${x.meets === null ? "셀 수 없음" : x.meets ? "넘음" : "못 넘음"}${x.metric !== null ? `<small>${n0(x.metric)}</small>` : ""}</td>` : ""}<td>${status(p.id)}</td></tr>`; }).join("")}</tbody></table></div>
      ${c && S.r.none_meets ? '<p class="e-why" id="e-none">적은 기준을 넘는 안이 없습니다.</p>' : ""}
      <div class="e-two e-memo"><fieldset><legend>줄이려는 위험과 기준</legend><div class="e-line"><select data-k="cm" aria-label="기준 지표">${opt("", "관찰만", c ? c.metric : "")}${Object.entries(M).map(([k, t]) => opt(k, t, c ? c.metric : "")).join("")}</select>${c ? `${c.metric === "within" ? `<label>N ${inp("ct", c.tries, { min: 1, max: 40, step: 1, label: "횟수 N" })}회</label>` : ""}<label>${c.metric === "within" ? "이상" : "이하"} ${inp("cv", c.value, { label: "기준값" })}</label>${["within", "sure"].includes(c.metric) ? `<small>${lv(d.focus)} 한 단계</small>` : `<select data-k="cs" aria-label="기준 범위">${opt("step", `${lv(d.focus)} 한 단계`, c.scope)}${opt("path", "전체", c.scope)}</select>`}` : "<small>기준을 적기 전에는 넘음·못 넘음을 붙이지 않는다</small>"}</div></fieldset>
      <fieldset><legend>「${esc(P.name)}」 판단 기록</legend>${P.fixed ? "" : `<label>이름 <input type="text" data-k="pname" maxlength="60" value="${esc(P.name)}"></label>`}<label>채택한 까닭과 감수한 비용<textarea data-k="memo" rows="2" maxlength="2000">${esc(P.memo || "")}</textarea></label><label>보류한 근거<textarea data-k="hold" rows="2" maxlength="2000">${esc(P.hold || "")}</textarea></label></fieldset></div></section>`;
  }

  // ---------------------------------------------------------------- 성장 경로
  function pathView() {
    const d = S.d, P = plan(d.pick), virt = !(d.source || {}).id, SH = A.base.shorts;
    const a = found(d.base), b = found(d.pick), w = waiting(d.pick);
    const head = `<div class="e-head"><h2>성장 경로에 적용</h2><label>재료가 없으면 <select data-k="short"${P.fixed ? " disabled" : ""}>${Object.entries(SH).map(([k, t]) => opt(k, t, P.short || "base")).join("")}</select></label>${A.run ? `<label>표본 <select data-k="samples">${[100, 1000].map((n) => opt(n, `${n0(n)}명`, S.ui.samples || 1000)).join("")}</select></label><button type="button" class="pri" data-k="run"${virt || S.busy ? " disabled" : ""}>비교안 모두 실행</button>` : ""}</div>`;
    const no = virt ? "가상 단가 예시는 원본과 이어지지 않아 성장 경로에 넣지 않는다." : w ? `실행 중이다. ${A.progress ? esc(A.progress(w)) : ""}` : `단계 계산 완료 / 성장 경로 미실행. ${A.run ? "실행하면 실제 수급·달력·다른 투자와 함께 돌린 결과가 여기에 붙는다." : "이 설정으로 미리 돌린 성장 경로 결과가 없다. 처음 값의 비교안을 고르면 미리 돌린 결과를 볼 수 있다."}`;
    if (!b) return `<section class="e-card" id="e-path" data-path="none">${head}<p class="e-off">${no}</p></section>`;
    const doc = S.path && S.path.run === b[0].run ? S.path : null, doc0 = a && S.path0 && S.path0.run === a[0].run ? S.path0 : null;
    if (!doc || (a && !doc0)) { fetchPath(b[0].run, a && a[0].run); return `<section class="e-card" id="e-path" data-path="load">${head}<p class="e-off">결과를 읽는 중</p></section>`; }
    const y = doc.plans.find((p) => p.key === b[1].key), x = doc0 ? doc0.plans.find((p) => p.key === a[1].key) : null, two = x && x !== y;
    const theo = S.r.plans[d.pick].steps, th = (t) => theo[String(t)];
    const U = y.use, stage = U.stages.map((s) => { const q = th(s.stage), m = Object.values(q.aid || {}).reduce((g, v) => g + v, 0); return `<tr data-stage="${s.stage}"><th scope="row"><button type="button" data-k="focus:${s.stage}">${lv(s.stage)}</button></th><td class="num">${n0(q.tries)}</td><td class="num">${n0(s.tries)}</td><td class="num">${n0(m)}</td><td class="num">${n0(s.used)}</td><td class="num">${s.share === null ? "해당 없음" : pc(s.share)}</td><td class="num">${n0(s.lower)}</td><td class="num">${n0(s.plain)}</td><td class="num">${n0(s.waits)}회 · ${n0(s.waited, 0)}분</td></tr>`; }).join("");
    const never = (v) => (v === null || v === undefined ? "미도달" : `${n0(v, 0)}분`);
    const fl = y.use.flows.find((f) => f.item === S.ui.flow) || y.use.flows.find((f) => f.item === S.ui.item) || y.use.flows[0], f0 = two ? x.use.flows.find((f) => f.item === fl.item) : null;
    const rows = (kind) => { const m = new Map(); for (const [i, f] of [[0, f0], [1, fl]]) for (const [t, q, late] of f ? f[kind] : []) { const r = m.get(t) || [0, 0, 0]; r[i] = q; if (i) r[2] = late || 0; m.set(t, r); } return [...m].sort((p, q) => q[1][1] - p[1][1] || q[1][0] - p[1][0]); };
    const fr = (kind) => rows(kind).filter(([, v]) => v[0] >= 0.05 || v[1] >= 0.05).map(([t, v]) => `<tr><th scope="row">${/강화$/.test(t) && kind === "out" ? `<button type="button" data-k="toledger">${esc(t)}</button>` : esc(t)}</th>${two ? `<td class="num">${n0(v[0], 1)}</td>` : ""}<td class="num">${n0(v[1], 1)}</td>${two ? `<td class="num">${sg(v[1] - v[0], (z) => n0(z, 1))}</td>` : ""}<td class="num">${kind === "out" ? n0(v[2], 1) : ""}</td></tr>`).join("");
    const tot = (t, k) => `<tr class="sum"><th scope="row">${t}</th>${two ? `<td class="num">${n0(f0 ? f0[k] : 0, 1)}</td>` : ""}<td class="num">${n0(fl[k], 1)}</td>${two ? `<td class="num">${sg(fl[k] - (f0 ? f0[k] : 0), (z) => n0(z, 1))}</td>` : ""}<td></td></tr>`;
    const G = S.ui.goals, list = G === "ch" ? "chapters" : "goals", gl = y[list].filter((g) => G !== "gear" || g.gear);
    const goal = gl.map((g) => { const h = two ? x[list].find((q) => q.key === g.key) : null, c = (k, f) => (h ? pair(h, g, (q) => f(q[k])) : f(g[k])); return `<tr><th scope="row">${esc(g.name)}</th><td class="num">${n0(g.plan)}분</td><td class="num">${c("ontime", (v) => pc(v))}</td><td class="num">${c("done", (v) => `${n0(v)}명`)}</td><td class="num">${c("mean", never)}</td><td class="num">${c("p50", never)}</td><td class="num">${c("p90", never)}</td><td class="num">${c("p95", never)}</td></tr>`; }).join("");
    return `<section class="e-card" id="e-path" data-path="ok">${head}
      <p class="e-cond">${esc(doc.source.label || "")} · ${esc(doc.cohort.name)} · ${n0(doc.samples)}명 · 최대 ${doc.days}일 · 시드 ${doc.seed} · 기술 오류 ${doc.tech}명. ${two ? `<i class="k0"></i>${esc(x.name)} <i class="k1"></i>${esc(y.name)}` : ""}</p>
      <h3>재료가 넉넉할 때의 계산과 실제 적용 <small>${esc(y.name)}, 전체 표본 1인 평균</small></h3>
      <div class="e-wrap" data-sx="u"><table class="e-mini"><thead><tr><th>단계</th><th>계산한 시도</th><th>실제 시도</th><th>계산한 재료</th><th>실제 넣은 재료</th><th>실제 적용률</th><th>낮은 재료로 바꿈</th><th>재료 없이 진행</th><th>기다림</th></tr></thead><tbody>${stage}</tbody></table></div>
      ${U.short.length ? `<p>재료 없이 진행하거나 낮은 재료로 바꾼 시도에서 모자란 것: ${U.short.map(([t, q]) => `${esc(t)} ${n0(q)}회`).join(" · ")} (1인 평균)</p>` : ""}
      <h3>무기·장비 목표에 닿는 시간 ${seg("goals", [["gear", "이 장비"], ["all", "모든 목표"], ["ch", "챕터"]], G, "볼 목표")}</h3>
      <div class="e-wrap" data-sx="g"><table class="e-mini"><thead><tr><th>목표</th><th>목표 시간</th><th>기한 내 달성(전체 분모)</th><th>달성</th><th>달성자 평균</th><th>P50</th><th>P90</th><th>P95</th></tr></thead><tbody>${goal}</tbody></table></div>
      <h3>재료 수지 <select data-k="flow" aria-label="수지를 볼 품목">${y.use.flows.map((f) => opt(f.item, short(f.item) === f.item ? f.name : short(f.item), fl.item)).join("")}</select></h3>
      <div class="e-wrap" data-sx="f"><table class="e-mini e-flow"><thead><tr><th></th>${two ? `<th>${esc(x.name)}</th>` : ""}<th>${esc(y.name)}</th>${two ? "<th>차이</th>" : ""}<th>그중 ${esc(d.gear.name)} +${doc.to} 이후</th></tr></thead><tbody>${tot("시작 재고", "open")}${fr("in")}${tot("받은 양", "got")}${fr("out")}${tot("쓴 양", "spent")}${tot("끝 재고", "left")}</tbody></table></div>
      ${ledger(doc, y)}</section>`;
  }
  async function fetchPath(run, run0) {
    if (S.loading === `${run}|${run0}`) return;
    S.loading = `${run}|${run0}`;
    try { S.path = await A.path(run); S.path0 = run0 ? (run0 === run ? S.path : await A.path(run0)) : null; } catch (e) { S.err = e.message; S.path = null; }
    S.loading = null;
    if (S.path) draw();
  }
  function ledger(doc, p) {
    const u = S.ui.person, D = S.personDoc, on = D && D.run === doc.run && D.cond === p.cond ? D : null;
    const head = `<h3 id="e-ledger">표본 한 명의 강화 원장 ${p.pick.map((q) => `<button type="button" data-k="person:${q.idx}" aria-pressed="${!!on && on.idx === q.idx}">${esc(q.name)} ${n0(q.idx)}번</button>`).join("")}${A.anyone ? `<label>번호 ${inp("person", on ? on.idx : null, { max: doc.samples - 1, step: 1, label: "표본 번호" })}</label>` : ""}</h3>`;
    if (!on) return head + (u ? "<p>원장을 읽는 중</p>" : "<p>표본을 고르면 시도마다 가진 양, 제작, 결제, 결과, 남은 양이 나온다.</p>");
    const its = Object.keys(on.items).filter((i) => on.rows.some((r) => r.pay[i] || r.craft.some((c) => c.items[i]))), q = (v) => (v ? n0(v) : "0");
    return `${head}<p class="e-cond">${n0(on.idx)}번 표본 · 시드 ${on.seed} · 원장 검산 ${on.identity_ok ? "맞음" : "어긋남"}. 앞 시도가 끝난 뒤의 보유에 그 사이 받고 쓴 양을 더하면 다음 시도 전 보유가 된다.</p>
      <ol class="e-led">${on.rows.map((r) => `<li class="${r.ok ? "ok" : ""}" data-to="${r.to}"><h4><button type="button" data-k="focus:${r.to}">${lv(r.to)}</button> ${r.fails + 1}번째 시도 · ${n0(r.play, 0)}분 · ${n0(r.base * 100)}%${r.rate !== r.base ? `→${n0(r.rate * 100)}%` : ""} · <b>${r.ok ? "성공" : "실패"}</b>${r.want ? ` · ${r.aid ? `${esc(short(r.aid))} 사용${r.aid !== r.want ? `(쓰려던 것: ${esc(r.want)})` : ""}` : `${esc(r.want)} 없이 진행${r.short.length ? `(${r.short.map((x) => esc(short(x))).join(", ")} 부족)` : ""}`}` : ""}${r.wait !== null && r.wait !== undefined ? ` · ${n0(r.wait, 0)}분 기다림` : ""}</h4>
        <div class="e-wrap"><table class="e-mini"><thead><tr><th>품목</th><th>앞 시도 뒤 받고 쓴 양</th><th>시도 전 보유</th>${r.craft.map((c) => `<th>${esc(c.name)}</th>`).join("")}<th>강화 결제</th><th>시도 뒤 보유</th></tr></thead><tbody>${its.map((i) => `<tr><th scope="row">${esc(short(i))}</th><td class="num">${r.between[i] ? sg(r.between[i], n0) : "·"}</td><td class="num">${i in r.before ? q(r.before[i]) : "·"}</td>${r.craft.map((c) => `<td class="num">${c.items[i] ? sg(c.items[i], n0) : "·"}</td>`).join("")}<td class="num">${r.pay[i] ? `−${n0(r.pay[i])}` : "·"}</td><td class="num">${i in r.after ? q(r.after[i]) : "·"}</td></tr>`).join("")}</tbody></table></div></li>`).join("")}</ol>`;
  }
  function facts() {
    return `<section class="e-card" id="e-facts"><details data-d="facts"><summary>규칙의 근거 ${A.base.facts.length}가지 <small>${["공식", "이용자 글", "사용자 조건", "미확인"].map((l) => `${l} ${A.base.facts.filter((f) => f.level === l).length}`).join(" · ")}</small></summary><ul>${A.base.facts.map((f) => `<li><em class="lv ${LEVEL[f.level] || "un"}">${esc(f.level)}</em> <b>${esc(f.what)}</b> ${f.url ? `<a href="${esc(f.url)}" target="_blank" rel="noopener noreferrer">${esc(f.doc)}</a>` : ""}<br><small>${esc(f.note)}</small></li>`).join("")}</ul></details>${A.footer || ""}</section>`;
  }

  // ---------------------------------------------------------------- 조작
  const val = (el) => (el.value.trim() === "" ? null : Number(el.value));
  const setUp = (k, v) => act((d) => { const a = d.aids[k]; if (S.ui.scope === "one") a.ups = { ...(a.ups || {}), [String(d.focus)]: v }; else { a.up = v; a.ups = {}; } });
  const setUse = (to, aid, from = 0, early = "") => act((d) => { const p = mine(d); p.use = p.use || {}; if (!aid) delete p.use[String(to)]; else p.use[String(to)] = [...(from && early ? [{ aid: early, from: 0 }] : []), { aid, from }]; });
  function put(k, el) {
    const [h, a, ...rest] = k.split(":"), b = rest.join(":"), v = el.type === "number" ? val(el) : el.value, d = S.d, st = (x) => x.steps.find((s) => s.to === x.focus);
    if (el.type === "number" && el.value.trim() !== "" && !Number.isFinite(v)) return;
    switch (h) {
      case "level": { const g = A.base.gears.find((x) => String(x.level) === v); return changeGear(g.key); }
      case "gear": return changeGear(v);
      case "from": return act((x) => { x.from = Number(v); if (x.focus <= x.from) x.focus = x.from + 1; });
      case "to": return act((x) => { x.to = Number(v); if (x.focus > x.to) x.focus = x.to; });
      case "base": return act((x) => { x.base = v; }, true);
      case "pick": return act((x) => { x.pick = v; }, true);
      case "use": return setUse(Number(a), v);
      case "n": if (v >= 1) { S.ui.n = Math.trunc(v); draw(); } return;
      case "up": if (v === null || v < 0 || v > 100) { S.err = "보정은 0~100%p 숫자로 적어 주세요"; return draw(); } return setUp(a, v);
      case "price": return act((x) => { const q = x.aids[a]; if (q.get === "make" && v === null) return; if (q.get === "make" && v === S.r.unit[a].v) return; if (q.get === "make") { q.get = "buy"; S.after = `${q.name}: 단가를 직접 적어 획득 경로를 구입으로 바꿨습니다`; } q.price = { ...(q.price || {}), v }; });
      case "kind": return act((x) => { x.aids[a].price = { ...(x.aids[a].price || {}), kind: v }; });
      case "have": return act((x) => { x.aids[a].have = v || 0; });
      case "per": if (v >= 1) return act((x) => { x.aids[a].per = v; }); return;
      case "make": if (v > 0) return act((x) => { x.aids[a].make[b] = v; }); return;
      case "swapi": return act((x) => { x.aids[a].swap = { ...(x.aids[a].swap || {}), item: v || null }; });
      case "swapq": return act((x) => { x.aids[a].swap = { ...(x.aids[a].swap || {}), qty: v }; });
      case "after": { const r = ruleOf(plan(d.pick), d.focus), l = r[r.length - 1]; return setUse(d.focus, l.aid, Math.trunc(v || 0), r.length > 1 ? r[0].aid : ""); }
      case "early": { const r = ruleOf(plan(d.pick), d.focus), l = r[r.length - 1]; return setUse(d.focus, l.aid, l.from, v); }
      case "cost": return act((x) => { st(x).cost[a] = v || 0; });
      case "pv": return act((x) => { x.prices[a] = { kind: "eval", ...(x.prices[a] || {}), v }; });
      case "pk": return act((x) => { x.prices[a] = { ...(x.prices[a] || { v: null }), kind: v }; });
      case "ps": return act((x) => { x.prices[a] = { v: null, kind: "eval", ...(x.prices[a] || {}), src: v }; });
      case "rates": { const r = v.split(/[,\s]+/).filter(Boolean).map(Number); if (!r.length || r.some((q) => !Number.isFinite(q))) { S.err = "확률은 쉼표로 나눈 숫자로 적어 주세요"; return draw(); } return act((x) => { st(x).rates = r; }); }
      case "gearv": return act((x) => { x.gear.value = v; });
      case "lossg": return act((x) => { st(x).loss = { items: {}, ...(st(x).loss || {}), gear: v || 0 }; });
      case "lossi": return act((x) => { const l = st(x).loss = { gear: 0, items: {}, ...(st(x).loss || {}) }; if (v) l.items[a] = v; else delete l.items[a]; });
      case "bud": return act((x) => { x.budget = { ...(x.budget || {}) }; if (v === null) delete x.budget[[a, ...rest].join(":")]; else x.budget[[a, ...rest].join(":")] = v; if (!Object.keys(x.budget).length) x.budget = null; });
      case "try": S.ui.try = Number(v); return draw();
      case "item": S.ui.item = v; return draw();
      case "flow": S.ui.flow = v; return draw();
      case "samples": S.ui.samples = Number(v); return;
      case "cm": return act((x) => { x.crit = v ? { metric: v, tries: S.ui.n, value: null, scope: "step" } : null; });
      case "ct": return act((x) => { x.crit.tries = Math.max(1, Math.trunc(v || 1)); });
      case "cv": return act((x) => { x.crit.value = v; });
      case "cs": return act((x) => { x.crit.scope = v; });
      case "short": return act((x) => { x.plans.find((p) => p.id === x.pick).short = v; });
      case "memo": case "hold": return act((x) => { x.plans.find((p) => p.id === x.pick)[h] = v; });
      case "pname": if (v.trim()) return act((x) => { x.plans.find((p) => p.id === x.pick).name = v.trim(); }); return;
      case "person": if (v !== null) return person(Math.trunc(v)); return;
      case "open": return openIt(v);
      default: return;
    }
  }
  function changeGear(key) {
    const g = A.base.gears.find((x) => x.key === key), d = A.base.design;
    return act((x) => { const t = clone(A.base.designs[g.key]); Object.assign(x, { gear: { ...t.gear }, from: t.from, to: t.to, focus: t.to, steps: t.steps, name: t.name, source: t.source, prices: x.source.id ? x.prices : t.prices, aids: x.source.id ? x.aids : t.aids, plans: t.plans, note: undefined, base: d.base, pick: d.pick }); S.ui.n = null; });
  }
  async function openIt(v) {
    if (!v) return;
    if (S.dirty && !A.confirm("저장하지 않은 변경이 사라집니다. 계속할까요?")) return draw();
    try {
      if (v === "@base") await load(A.base.design, null);
      else if (v === "@virtual") await load(A.base.virtual, null);
      else { const x = await A.open(v); await load(x.design, { id: x.id, version: x.version }); S.msg = x.note || ""; }
      A.keep(S.d, S.saved, true); draw();
    } catch (e) { S.err = e.message; draw(); }
  }
  async function save(copy) {
    if (S.busySave) return;
    let name = S.d.name;
    if (copy || !S.saved) { name = A.ask("저장할 이름", copy ? `${S.d.name} (복사)` : S.d.name); if (!name || !name.trim()) return; }
    S.busySave = true;
    try {
      const doc = clone(S.d); doc.name = name.trim();
      const r = await A.save(doc, copy ? null : S.saved);
      S.d.name = doc.name; S.saved = { id: r.id, version: r.version }; setDirty(false); S.err = ""; S.msg = `「${doc.name}」 ${r.version}판으로 저장했습니다`; A.keep(S.d, S.saved, true);
    } catch (e) { S.err = `저장하지 못했습니다. ${e.message}`; }
    S.busySave = false; draw();
  }
  async function person(idx) {
    const b = found(S.d.pick); if (!b) return;
    S.ui.person = idx; S.personDoc = null; draw();
    try { S.personDoc = await A.person(b[0].run, b[1].cond, idx); for (const [i, t] of Object.entries(S.personDoc.items)) names[i] = names[i] || t; S.err = ""; } catch (e) { S.err = e.message; S.ui.person = null; }
    draw();
  }
  async function press(k) {
    const [h, a, b] = k.split(":"), d = S.d;
    switch (h) {
      case "focus": S.ui.n = null; S.ui.try = 0; return act((x) => { x.focus = Number(a); }, true);
      case "up-": case "up+": { const v = Math.max(0, Math.min(100, Math.round((upAt(d.aids[a], d.focus) + (h === "up+" ? 1 : -1)) * 1e6) / 1e6)); return setUp(a, v); }
      case "setup": return setUp(a, Number(b));
      case "aid": { const r = ruleOf(plan(d.pick), d.focus), l = r[r.length - 1]; return setUse(d.focus, a, l ? l.from : 0); }
      case "everywhere": return act((x) => { const p = mine(x), r = clone(p.use[String(x.focus)] || []); for (const t of tos()) p.use[String(t)] = clone(r); });
      case "get": return act((x) => { x.aids[a].get = b; });
      case "mode": return act((x) => { x.aids[a].mode = b; x.aids[a].swap = x.aids[a].swap || { item: null, qty: null }; });
      case "scope": S.ui.scope = a; return draw();
      case "chart": S.ui.chart = a; return draw();
      case "sweep": S.ui.sweep = a; return draw();
      case "goals": S.ui.goals = a; return draw();
      case "pickp": return act((x) => { x.pick = a; }, true);
      case "addplan": return act((x) => { let i = 1; while (x.plans.some((p) => p.id === `u${i}`)) i += 1; if (x.plans.length >= 12) { S.after = "비교안은 12개까지입니다"; return; } const s = x.plans.find((p) => p.id === x.pick); x.plans.push({ id: `u${i}`, name: `${s.name} 복사 ${i}`, use: clone(s.use || {}), short: s.short || "base" }); x.pick = `u${i}`; });
      case "undo": { const x = S.undo.pop(); if (!x) return; S.prev = snap(); S.d = x; S.msg = ""; setDirty(S.undo.length > 0); A.keep(S.d, S.saved); return refresh(); }
      case "save": return save(false);
      case "copy": return save(true);
      case "share": try { await A.share(S.d); S.msg = "이 조건이 담긴 주소를 복사했습니다"; } catch (e) { S.err = e.message; } return draw();
      case "xlsx": try { const f = found(d.pick); await A.exportXlsx(d, names, f && f[0].run); } catch (e) { S.err = e.message; draw(); } return;
      case "person": return person(Number(a));
      case "toledger": { const p = S.path.plans.find((q) => q.key === S.r.plans[d.pick].key); if (!S.personDoc && p.pick.length) await person(p.pick[1].idx); root.querySelector("#e-ledger").scrollIntoView({ block: "start" }); return; }
      case "run": S.busy = true; draw(); try { S.msg = await A.run(S.d, S.ui.samples || 1000, () => draw()); S.err = ""; } catch (e) { S.err = e.message; } S.busy = false; return draw();
      default: return;
    }
  }
  let timer = null;
  const NOW = /^(up|price|pv|cost|bud|cv|n|after|have|per|make|swapq|gearv|lossg|lossi|ct):?/;
  root.addEventListener("click", (e) => { const b = e.target.closest("button[data-k]"); if (b && !b.disabled) { clearTimeout(timer); press(b.dataset.k); } });
  root.addEventListener("change", (e) => { const k = e.target.dataset && e.target.dataset.k; if (k) { clearTimeout(timer); put(k, e.target); } });
  root.addEventListener("input", (e) => { const k = e.target.dataset && e.target.dataset.k; if (k && e.target.type === "number" && NOW.test(k)) { clearTimeout(timer); timer = setTimeout(() => e.target.isConnected && e.target.value.trim() !== "" && put(k, e.target), 350); } });
  let wide = root.clientWidth;
  new ResizeObserver(() => { if (Math.abs(root.clientWidth - wide) > 4) { wide = root.clientWidth; if (S.r) draw(); } }).observe(root);
  const s0 = A.start || { design: A.base.design, saved: null, dirty: false };
  S.msg = A.notice || "";
  load(s0.design, s0.saved, s0.dirty);
  return { redraw: draw, state: S };
}
