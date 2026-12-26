import * as M from "./model.js";
const { n0, n1, pct, hm, isNum } = M;
const $ = (id) => document.getElementById(id);
const wide = matchMedia("(min-width: 900px)");
let D, S, view = "graph", node = null, freeNote = "";

// ── 도우미: 글자는 언제나 textContent로만 넣는다
function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "on") for (const [t, f] of Object.entries(v)) e.addEventListener(t, f);
    else if (k === "css") for (const [p, x] of Object.entries(v)) e.style.setProperty(p, x);
    else if (k === "class") e.className = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kids.flat(9).filter((x) => x !== null && x !== undefined && x !== false));
  return e;
}
const put = (id, ...kids) => $(id).replaceChildren(...kids.flat(9).filter((x) => x !== null && x !== undefined && x !== false));
const svg = (tag, attrs, ...kids) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v); e.append(...kids); return e; };
const link = (href, text) => el("a", { href, target: "_blank", rel: "noopener noreferrer" }, text);
const cell = (v, f) => (v === M.NONE ? "미도달" : v === null || v === undefined ? "집계 없음" : f(v));
const min = (v) => cell(v, (x) => `${n0(x)}분`);
const day = (v) => cell(v, (x) => `${n0(x)}일`);
const tag = (t) => el("span", { class: `tag ${t === "공식 규칙" ? "ok" : "guess"}` }, t);
const STATUS = { 공식: "공식 자료", 커뮤니티: "이용자 글", 가정: "가정", 미확인: "미확인" };

// ── 상태 바꾸기
function go(next, { push = true, keep = false } = {}) {
  next = M.settle(D, { ...S, ...next });
  if (!keep) freeNote = "";
  if (next.route !== S.route || next.item !== S.item || next.deal !== S.deal) node = null;
  if (next.deal === "comp" && !M.dealOf(D, next, "comp")) next.deal = "base";
  if (next.item && !M.itemNames(D, next.route).includes(next.item)) next.item = null;
  S = next;
  const h = M.toHash(S);
  if (push && location.hash !== h) history.pushState(null, "", h);
  $("notice").hidden = true;
  draw();
}
function openHash() {
  const s = M.fromHash(D, location.hash);
  node = null; freeNote = "";
  S = s || M.caseState(D, M.first(D));
  if (!s) {
    history.replaceState(null, "", M.toHash(S));
    put("notice", "이 링크의 조건을 찾을 수 없어 기본 사례를 열었습니다.");
    $("notice").hidden = false;
  } else $("notice").hidden = true;
  draw();
}
function jump(id, focus = true) {
  const e = $(id);
  e.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  if (focus) e.focus({ preventScroll: true });
}

// 다시 그려도 누르던 단추에 초점이 남게 한다(키보드로 이어서 고를 수 있도록)
const MARKS = ["case", "item", "node", "deal", "view", "key"];
function keepFocus(paint) {
  const a = document.activeElement, k = MARKS.find((x) => a?.dataset?.[x] !== undefined), goal = a?.closest?.("#stagebody [data-goal]")?.dataset.goal;
  const find = k ? `[data-${k}="${CSS.escape(a.dataset[k])}"]` : goal && a.tagName === "BUTTON" ? `#stagebody [data-goal="${goal}"] button` : a?.id ? `#${CSS.escape(a.id)}` : null;
  paint();
  if (find && !a.isConnected) document.querySelector(find)?.focus({ preventScroll: true });
}
const draw = () => keepFocus(drawAll);
function drawAll() {
  const r = D.R.get(S.route), v = M.sides(D, S);
  drawHero(r, v);
  drawWhy(r, v);
  drawStages(r);
  drawFree(r);
  drawMini(r, v);
}

// ── 첫 화면
function drawHero(r, v) {
  const g = r.goal.get(S.goal), t = M.title(D, S);
  put("cases", D.demo.cases.map((c) => el("button", { type: "button", "aria-pressed": String(S.case === c.id), "data-case": c.id, on: { click: () => { go(M.caseState(D, c.id)); } } }, c.name)));
  put("title", el("span", {}, t[0]), " ", el("span", {}, t[1]));
  document.title = `${t.join(" ")} · 마비노기 영웅전 성장 시뮬레이션`;
  put("about", `마비노기 영웅전 KR 공개 자료 기반 개인 프로젝트 · 조건별 가상 캐릭터 ${n0(D.demo.samples)}명 · 사전 계산 결과`);
  put("verdict", M.verdict(D, S));
  put("towhy", M.whyTitle(D, S));
  put("scope", el("b", {}, r.name), ` ${r.from}`, S.by === "condition" ? ` · 하루 ${S.minutes}분` : ` · ${v[0].name}`);
  const sel = $("goal");
  sel.replaceChildren(...ordered(r).map((x) => el("option", { value: x.no, selected: x.no === S.goal }, M.goalName(x))));
  sel.value = String(S.goal);
  const d = S.by === "condition" ? M.delta(v[0].row, v[1].row) : null;
  put("charts",
    chart("누적 플레이 시간", "콘텐츠를 플레이한 시간의 합입니다", v, "p50", "p90", "분", S.slow, d && { v: d.dt, r: d.rt, t: `${n0(Math.abs(d.dt))}분` }, (x) => hm(x)),
    chart("달력상 경과일", "시작한 날이 1일째입니다", v, "d50", "d90", "일", S.slow, d && { v: d.dd, r: d.rd, t: M.dayText(d.dd) }, (x) => { const i = M.dayInfo(S.clock, x); return `${i.month}월 ${i.date}일(${i.week})`; }));
  put("changed", changedLine(r, v));
  const n = D.demo.samples;
  put("read", S.slow
    ? `중앙값(P50)은 ${n0(n)}명 중 ${n0(n * 0.5)}명이, P90은 ${n0(n * 0.9)}명이 목표를 달성하는 데 걸린 시간입니다. `
    : `막대는 중앙값(P50)입니다. ${n0(n)}명 중 ${n0(n * 0.5)}명이 목표를 달성하는 데 걸린 시간을 뜻합니다. `,
  S.by === "condition" ? "차이는 두 중앙값을 뺀 값이고, 한 사람이 아낀 시간의 평균이 아닙니다." : "하루 플레이 시간만 다르고 나머지 규칙은 같습니다.");
  put("facts", facts(g, v));
}
function changedLine(r, v) {
  if (S.by === "time") return [el("b", {}, "바꾼 조건"), " 하루 플레이 시간 ", v.map((x) => `${x.minutes}분`).join(" · ")];
  const list = (x) => x.cond.changes.slice(0, 3).map(([w, a, b, n], i) => [i ? ", " : "", `${w}${n > 1 ? `(${n}종)` : ""} ${a} → ${b}`]);
  return v.filter((x) => !x.cond.base).map((x) => el("p", {}, el("b", {}, x.name), " ", tag(x.cond.tag), " ", x.cond.desc, " ", el("span", { class: "chg" }, list(x), x.cond.changes.length > 3 ? ` 외 ${x.cond.changes.length - 3}가지` : "")));
}
function step(max, want) {                             // 눈금 간격: 1·2·5의 10배수 가운데 눈금이 want개를 넘지 않는 가장 작은 것
  for (let p = 1; ; p *= 10) for (const k of [1, 2, 5]) if (max / (k * p) <= want) return k * p;
}

function chart(name, note, v, f50, f90, unit, slow, d, sub) {
  const fs = slow ? [f50, f90] : [f50], vals = v.flatMap((x) => fs.map((f) => x.row[f])).filter(isNum);
  const top = Math.max(...vals, 1), isDay = unit === "일", max = top * 1.02;
  const st = isDay ? Math.max(1, Math.ceil(top / 7 / 6)) * 7 : step(top, 4), ticks = [];
  for (let t = 0; t <= max; t += st) ticks.push(t);
  const bar = (x, f) => {
    const a = x.row[f], ok = isNum(a);
    const text = ok ? `${n0(a)}${unit}` : "미도달";
    return el("div", { class: "bar", "data-side": x.role, "data-field": f, "data-value": ok ? a : "none" },
      el("span", { class: "who" }, el("b", {}, x.role), S.by === "condition" ? ` ${x.name}` : ""),
      el("div", { class: "track" }, ok ? el("i", { class: `fill ${x.color}${isDay ? " days" : ""}`, css: { width: `${(a / max) * 100}%`, "--n": a } }) : null,
        el("span", { class: `val${ok ? "" : " none"}`, css: { left: ok ? `${(a / max) * 100}%` : "0" } }, el("strong", {}, text), el("small", {}, ok ? sub(a) : `${n0(x.row.n)}명 중 ${n0(x.row.done)}명 달성`))));
  };
  return el("figure", { class: "chart", "data-chart": f50, "aria-label": `${name}: ${v.map((x) => fs.map((f) => `${x.role} ${f.includes("9") ? "P90" : "P50"} ${isNum(x.row[f]) ? n0(x.row[f]) + unit : "미도달"}`).join(", ")).join(", ")}` },
    el("figcaption", {}, el("div", {}, el("h2", {}, name), el("small", {}, note)),
      d ? el("p", { class: "diff" }, d.v ? [el("strong", {}, `${Math.round(Math.abs(d.r) * 100)}%`), ` ${d.v < 0 ? "감소" : "증가"}`, el("small", {}, `${d.t} ${isDay ? (d.v < 0 ? "빨라짐" : "늦어짐") : d.v < 0 ? "줄어듦" : "늘어남"}`)] : el("strong", {}, "그대로")) : null),
    fs.map((f) => el("div", { class: "group" }, slow ? el("p", { class: "gname" }, f.includes("9") ? "느린 쪽 기준(P90)" : "중앙값(P50)") : null, v.map((x) => bar(x, f)))),
    el("div", { class: "axis", "aria-hidden": "true" }, ticks.map((t) => el("span", { css: { left: `${(t / max) * 100}%` } }, isDay ? (t ? `${t / 7}주` : "0") : n0(t)))));
}
function facts(g, v) {
  const rows = [
    [`목표 ${n0(g.plan)}분 안에 달성`, (r) => pct(r.ontime)], ["달성한 사람", (r) => `${n0(r.done)}명 / ${n0(r.n)}명`],
    ["달성자 평균", (r) => (r.mean === null ? "달성한 사람 없음" : min(r.mean))], ["느린 쪽 기준(P90)", (r) => (r.p90 === M.NONE ? "미도달" : `${min(r.p90)} · ${day(r.d90)}`)]];
  return el("table", {}, el("caption", { class: "sr" }, `${M.goalName(g)} 자세한 결과`),
    el("thead", {}, el("tr", {}, el("td", {}), rows.map(([h]) => el("th", { scope: "col" }, h)))),
    el("tbody", {}, v.map((x) => el("tr", {}, el("th", { scope: "row" }, el("i", { class: `dot ${x.color}` }), x.role), rows.map(([h, f]) => el("td", { "data-h": h }, f(x.row)))))));
}

// ── 왜
function drawWhy(r, v) {
  put("whytitle", M.whyTitle(D, S));
  const elixir = D.demo.elixir.item, deal = M.dealOf(D, S, S.deal === "comp" ? "comp" : "base"), bottle = M.defaultItem(M.dealOf(D, S, "base")) === elixir;
  const coupon = v.find((x) => x.cond.coupon);
  put("whylead", r.why, coupon ? ` 「${coupon.name}」 조건은 재료 없이 단계를 올린다고 가정해 이 제약을 건너뜁니다.` : "");
  put("pair", bottle ? drawDay(r, v) : null, drawCalendar(r, v));
  $("pair").classList.toggle("one", !bottle);
  drawFlow(r, deal);
}
function drawDay(r, v) {
  const total = (c) => r.raids.reduce((a, x) => a + x.min[c] * x.times, 0), count = r.raids.reduce((a, x) => a + x.times, 0);
  const box = D.demo.elixir;
  const rows = S.by === "time" ? v.map((x) => ({ ...x, need: total(x.cond.id) })) : v.map((x) => ({ ...x, need: total(x.cond.id) }));
  const same = S.by === "condition" && rows[0].need === rows[1].need, list = same ? rows.slice(0, 1) : rows;
  const max = Math.max(...list.map((x) => Math.max(x.minutes, x.need)));
  const say = (x) => (x.need > x.minutes ? `${n0(x.need)}분이 필요해 ${n0(x.minutes)}분으로는 ${Math.floor((x.minutes / x.need) * 100)}%까지` : x.need === x.minutes ? `${n0(x.need)}분을 모두 씀` : `${n0(x.need)}분이면 끝, ${n0(x.minutes - x.need)}분이 남음`);
  const a = rows[0], b = rows.at(-1);
  let text = `${box.item}을 주는 레이드 ${n0(count)}종은 전투마다 하루 한 번만 이길 수 있습니다. `;
  if (S.by === "time") text += `모두 도는 데 ${n0(a.need)}분이 듭니다. 그보다 오래 플레이해도 그날 더 받을 비약이 없습니다.`;
  else if (same) text += `두 조건 모두 한 바퀴에 ${n0(a.need)}분이 듭니다.`;
  else text += `기준에서도 하루 ${n0(a.minutes)}분이면 ${a.need <= a.minutes ? "모두 돕니다" : "다 돌지 못합니다"}. 한 바퀴가 ${n0(b.need)}분으로 줄어도 남은 ${n0(Math.max(0, b.minutes - b.need))}분에 비약을 더 받을 레이드가 없습니다.`;
  const permit = v.find((x) => x.cond.permit);
  return el("figure", { class: "card day", id: "day" }, el("h3", {}, "비약을 주는 레이드는 하루 한 바퀴"), el("p", {}, text, permit ? ` 「${permit.name}」 조건은 하루 ${permit.cond.permit}판을 더 돌 수 있어 이 그림보다 많이 받습니다.` : ""),
    el("div", { class: "tracks" }, list.map((x) => el("div", { class: "dayrow", "data-need": x.need, "data-session": x.minutes },
      el("p", {}, el("b", {}, same ? "두 조건" : x.role), " ", say(x)),
      el("div", { class: "session", css: { width: `${(Math.max(x.minutes, x.need) / max) * 100}%` } },
        r.raids.map((q) => el("i", { class: `blk ${x.color}`, title: `${q.n} ${n0(q.min[x.cond.id])}분`, css: { "flex-grow": q.min[x.cond.id] } })),
        x.minutes > x.need ? el("i", { class: "idle", css: { "flex-grow": x.minutes - x.need } }, x.minutes - x.need > max * 0.2 ? "비약 없는 시간" : "") : null,
        x.minutes < x.need ? el("i", { class: "cut", css: { left: `${(x.minutes / x.need) * 100}%` } }, `${n0(x.minutes)}분`) : null)))),
    el("figcaption", {}, `한 칸은 레이드 한 판입니다. 원본 규칙의 횟수와 한 판 시간으로 계산했고, 시뮬레이션 평균이 아닙니다. 한 판 시간은 `, tag("가정"), "입니다."));
}
function drawCalendar(r, v) {
  const marks = [];
  for (const x of v) for (const [f, n] of [["d50", "중앙값"], ["d90", "P90"]]) if (isNum(x.row[f])) marks.push({ ...x, d: x.row[f], f, n });
  const last = Math.max(7, ...marks.map((m) => m.d)), weeks = Math.ceil(last / 7), b = D.demo.elixir.box[r.id], open = marks.filter((m) => M.dayInfo(S.clock, m.d).open);
  const h = `${String(Math.floor(S.clock.reset / 60)).padStart(2, "0")}시`, wk = "월화수목금토일"[S.clock.weekday];
  const heads = Array.from({ length: 7 }, (_, i) => M.dayInfo(S.clock, i + 1));
  const cells = [];
  for (let d = 1; d <= weeks * 7; d++) {
    const i = M.dayInfo(S.clock, d), m = marks.filter((x) => x.d === d);
    cells.push(el("div", { class: `cd${i.open ? " open" : ""}${m.length ? " hit" : ""}${d > r.days ? " off" : ""}`, "data-day": d }, el("span", {}, d === 1 || i.date === 1 ? `${i.month}/${i.date}` : i.date),
      m.length ? el("em", {}, m.map((x) => el("i", { class: `mk ${x.color} ${x.f}` }))) : null));
  }
  const same = open.length === marks.length && marks.length > 1;
  return el("figure", { class: "card cal", id: "calendar" }, el("h3", {}, `주간 보상은 ${wk}요일마다 한 번`),
    el("p", {}, `${b.why[0].replace(/^주간 레이드 보상: /, "")}하면 상자 ${n0(b.week)}개, 비약 ${n0(b.week * b.gives)}개를 받습니다. 매주 ${wk}요일 ${h}에 새로 열립니다. `,
      open.length ? `${same ? "표시한 날이 모두" : open.map((m) => `${m.role} ${m.n}(${n0(m.d)}일째)`).join(", ") + (open.length > 1 ? "이 모두" : "이")} ${wk}요일입니다.` : ""),
    el("div", { class: "week head", "aria-hidden": "true" }, heads.map((x) => el("div", { class: x.open ? "open" : "" }, x.week))), el("div", { class: "week", "aria-hidden": "true" }, cells),
    el("ul", { class: "marks" }, marks.map((m) => { const i = M.dayInfo(S.clock, m.d); return el("li", { "data-mark": `${m.role}/${m.f}`, "data-day": m.d }, el("i", { class: `mk ${m.color} ${m.f}` }), `${m.role} ${m.n} ${n0(m.d)}일째 `, el("small", {}, `${i.month}월 ${i.date}일 ${i.week}`)); }),
      v.filter((x) => !isNum(x.row.d50)).map((x) => el("li", {}, `${x.role} 중앙값 미도달`))));
}

// ── 재화 흐름
const ICON = {
  flask: ["M13 5h6M14.500 5v7L8 23.500A2.400 2.400 0 0 0 10 27h12a2.400 2.400 0 0 0 2-3.500L17.500 12V5", "M11 19.500h10"], stone: ["M8 13l5-7h7l5 7-5 13h-7z", "M8 13h17M13 13l3 13 4-13-3.500-7"],
  coin: ["M16 6a10 10 0 1 0 0 20 10 10 0 0 0 0-20z", "M16 10v12M12.500 13.500h5a2.300 2.300 0 0 1 0 4.500h-5"], seal: ["M16 5l9 4v7c0 6-4 9-9 11-5-2-9-5-9-11V9z", "M12 16l3 3 5-6"],
  box: ["M6 12l10-5 10 5v9l-10 5-10-5z", "M6 12l10 5 10-5M16 17v9"], ticket: ["M6 10h20v4a2.500 2.500 0 0 0 0 5v4H6v-4a2.500 2.500 0 0 0 0-5z", "M19 10v13"] };
const kind = (n) => (/상자/.test(n) ? "box" : /비약|AP|캡슐/.test(n) ? "flask" : /골드/.test(n) ? "coin" : /인장/.test(n) ? "seal" : /허가증|티켓|스크롤|쿠폰/.test(n) ? "ticket" : "stone");
const icon = (n) => svg("svg", { viewBox: "0 0 32 32", class: "ic", "aria-hidden": "true" }, ...ICON[kind(n)].map((d) => svg("path", { d })));

function drawFlow(r, deal) {
  const base = M.dealOf(D, S, "base"), comp = M.dealOf(D, S, "comp"), names = Object.keys(deal.items), item = S.item || M.defaultItem(base), dm = M.dealMinutes(D);
  put("flowtitle", el("span", {}, "얻는 곳"), el("i", { "aria-hidden": "true" }, "→"), el("span", {}, item), el("i", { "aria-hidden": "true" }, "→"), el("span", {}, "쓰는 곳"));
  const others = M.sides(D, S).filter((x) => !(x.cond.id === deal.cond.id && x.minutes === dm));
  const missing = others.filter((x) => !(x.minutes === dm && r.deals[x.cond.id])).map((x) => (S.by === "time" ? x.role : x.minutes === dm ? x.name : `${x.name} 하루 ${x.minutes}분`));
  put("flowbasis", el("b", { id: "flowof" }, deal.cond.base ? `기준안 ${dm}분의 수급 구조` : `「${deal.cond.name}」 ${dm}분의 수급 구조`), ` 1인 평균, ${r.days}일 관측. `,
    missing.length ? `${[...new Set(missing)].map((x) => `「${x}」`).join(", ")}의 실제 거래는 집계하지 않았으므로 기준안의 수량으로 설명합니다.` : "",
    comp ? el("span", { class: "seg small", role: "group", "aria-label": "어느 조건의 거래" }, [["base", "기준안"], ["comp", comp.cond.name]].map(([k, t]) => el("button", { type: "button", "aria-pressed": String(S.deal === k), "data-deal": k, on: { click: () => go({ deal: k, item: S.item && (k === "base" ? base : comp).items[S.item] ? S.item : null }) } }, t))) : null);
  const extra = !names.includes(item);
  put("slots", names.map((n) => { const d = deal.items[n], u = M.used(d); return el("button", { type: "button", class: "slot", "aria-pressed": String(n === item), "data-item": n, on: { click: () => go({ item: n }) } }, icon(n), el("span", { class: "sn" }, n), el("span", { class: "meter" }, el("i", { css: { width: `${u * 100}%` } })), el("span", { class: "su" }, `가진 것의 ${Math.round(u * 100)}% 사용`)); }),
    el("label", { class: "slot find" }, el("span", { class: "sn" }, "다른 재화 찾기"), el("input", { type: "search", id: "find", list: "itemlist", placeholder: "이름 입력", value: extra ? item : null, autocomplete: "off", on: { change: (e) => findItem(e.target, r), search: (e) => findItem(e.target, r) } }), el("datalist", { id: "itemlist" }, M.itemNames(D, r.id).map((n) => el("option", { value: n }))), el("span", { class: "su", id: "findnote" }, `${n0(M.itemNames(D, r.id).length)}가지`)));
  const nodes = extra ? ruleNodes(r, item) : dealNodes(r, deal.items[item], item);
  if (!node || !nodes.all.some((x) => x.id === node)) node = nodes.all[0]?.id ?? null;
  const btn = (x) => el("button", { type: "button", class: `nd${x.left ? " left" : ""}`, "aria-pressed": String(x.id === node), "data-node": x.id, on: { click: () => { node = x.id; keepFocus(() => drawFlow(r, deal)); } } },
    el("span", { class: "nn" }, x.name), el("span", { class: "nv" }, x.text), el("span", { class: "nb", "aria-hidden": "true" }, el("i", { css: { width: `${x.w * 100}%` } })));
  const d = deal.items[item], f = r.items[item];
  put("flow", el("div", { class: "col" }, el("h4", {}, "얻는 곳"), nodes.from.length ? nodes.from.map(btn) : el("p", { class: "none" }, extra ? "반복해서 얻는 곳이 원본에 없습니다." : "받지 못했습니다.")),
    el("div", { class: "mid" }, icon(item), el("strong", {}, item),
      d ? el("dl", {}, el("dt", {}, "받은 양"), el("dd", { "data-total": "in" }, M.amount(d.in, item)), el("dt", {}, "쓴 양"), el("dd", { "data-total": "out" }, M.amount(d.out, item)), el("dt", {}, "남은 양"), el("dd", { "data-total": "end" }, M.amount(d.end, item)))
        : el("p", {}, "실제 거래를 집계하지 않은 재화입니다. 원본 규칙으로 센 양만 보입니다.")),
    el("div", { class: "col" }, el("h4", {}, "쓰는 곳"), nodes.to.length ? nodes.to.map(btn) : el("p", { class: "none" }, "이 출발점에서는 쓰는 곳이 없습니다.")));
  ribbons(nodes);
  put("detail", detail(r, item, nodes, f));
}
function findItem(input, r) {
  const q = input.value.trim(), all = M.itemNames(D, r.id);
  if (!q) { if (S.item) go({ item: null }); return; }
  const hit = all.find((n) => n === q) || all.filter((n) => n.includes(q))[0];
  if (!hit) { $("findnote").textContent = "이 출발점에 없는 이름입니다"; return; }
  if (hit !== S.item) go({ item: hit });
}
const nice = (n) => n.replace(/ 개봉$/, "").replace(/\(공식\)$|\(가정\)$/, "").replace(/\(골드 공식 .*\)$/, "").trim();
function dealNodes(r, d, item) {
  const from = d.by.groups.map((g) => ({ id: `in:${g.g}`, side: "in", key: g.g, name: nice(g.g), q: g.q, g }));
  if (d.by.rest) from.push({ id: "in:rest", side: "in", name: `그 밖 ${n0(d.by.rest[0])}곳`, q: d.by.rest[1] });
  const start = d.out + d.end - d.in;
  if (start > Math.max(0.25, d.in * 1e-6)) from.push({ id: "in:start", side: "in", key: "시작할 때 가진 것", name: "시작할 때 가진 것", q: Math.round(start * 10) / 10 });
  const to = d.to.map(([n, q]) => ({ id: `out:${n}`, side: "out", key: n, name: n, q }));
  if (d.torest) to.push({ id: "out:rest", side: "out", name: `그 밖 ${n0(d.torest[0])}곳`, q: d.torest[1] });
  if (d.end) to.push({ id: "out:left", side: "out", name: "쓰지 않고 남음", q: d.end, left: true });
  const top = Math.max(...from.map((x) => x.q), ...to.map((x) => x.q), 1e-9);
  for (const x of [...from, ...to]) { x.w = x.q / top; x.text = M.amount(x.q, item); }
  from.sort((a, b) => (a.id === "in:rest") - (b.id === "in:rest") || b.q - a.q);
  return { from, to, all: [...from, ...to], total: Math.max(d.in + Math.max(0, start), 1e-9) };
}
function ruleNodes(r, item) {
  const f = r.items[item] || { src: [], sink: [] };
  const from = f.src.map((s) => ({ id: `in:${s.g}`, side: "in", key: s.g, name: nice(s.g), w: 0, g: { g: s.g, names: s.names.map((n) => [n]) }, text: [s.week ? `한 주 최대 ${M.amount(s.week, item)}` : "", s.once ? `한 번 ${M.amount(s.once, item)}` : ""].filter(Boolean).join(" · ") || "양을 세지 않음" }));
  const to = f.sink.map((s) => ({ id: `out:${s.g}`, side: "out", key: s.g, name: s.g, w: 0, text: s.q === null ? "양을 세지 않음" : M.amount(s.q, item), per: s.per }));
  return { from, to, all: [...from, ...to], rule: true };
}
function ribbons(nodes) {
  if (!wide.matches || !nodes.total) return;
  const box = $("flow"), B = box.getBoundingClientRect(), mid = box.querySelector(".mid").getBoundingClientRect(), H = Math.min(mid.height - 40, 190);
  const s = svg("svg", { class: "rib", width: B.width, height: B.height, viewBox: `0 0 ${B.width} ${B.height}`, "aria-hidden": "true" });
  for (const [list, left] of [[nodes.from, true], [nodes.to, false]]) {
    let y = mid.top - B.top + (mid.height - H) / 2;
    for (const x of list) {
      const e = box.querySelector(`[data-node="${CSS.escape(x.id)}"]`).getBoundingClientRect(), h = Math.max(1.5, (x.q / nodes.total) * H), c = e.top - B.top + e.height / 2, w = Math.min(h, e.height - 8);
      const x0 = left ? e.right - B.left : mid.right - B.left, x1 = left ? mid.left - B.left : e.left - B.left, ya = left ? c - w / 2 : y, yb = left ? y : c - w / 2, ha = left ? w : h, hb = left ? h : w, k = (x1 - x0) / 2;
      s.append(svg("path", { d: `M${x0} ${ya}C${x0 + k} ${ya} ${x1 - k} ${yb} ${x1} ${yb}V${yb + hb}C${x1 - k} ${yb + hb} ${x0 + k} ${ya + ha} ${x0} ${ya + ha}Z`, class: `${x.id === node ? "on" : ""}${x.left ? " left" : ""}` }));
      y += h;
    }
  }
  box.prepend(s);
}
function detail(r, item, nodes, f0) {
  const x = nodes.all.find((n) => n.id === node);
  if (!x) return null;
  const f = r.items[M.itemNames(D, r.id).includes(item) && r.items[item] ? item : item.replace("(캐릭터 귀속)", "")] || { src: [], terms: {}, cost: {} }, wallet = f !== f0;
  const src = f.src.find((s) => s.g === x.key) || f.src.find((s) => x.key && s.names.includes(x.key)), share = nodes.total ? M.share(x.q, nodes.total) : null;
  const real = el("div", { class: "box" }, el("h4", {}, x.side === "in" ? "실제로 받은 양" : x.left ? "관측이 끝났을 때 남은 양" : "실제로 쓴 양"),
    nodes.rule ? el("p", { class: "big none" }, "집계 없음") : [el("p", { class: "big", "data-real": x.q }, M.amount(x.q, item)), el("p", {}, `${n0(D.demo.samples)}명 평균 · ${r.days}일 · ${x.side === "in" ? "받은 양과 시작할 때 가진 양" : "전체"}의 ${share}`)]);
  let rule = null; const say = [], docs = new Set(); let guess = false;
  if (x.side === "in") {
    if (src) {
      const whole = src.g === x.key;
      rule = el("div", { class: "box" }, el("h4", {}, "규칙으로 얻을 수 있는 최대"), el("p", { class: "big", "data-max": src.week ?? src.once ?? "" }, src.week ? `한 주 ${M.amount(src.week, item.replace("(캐릭터 귀속)", ""))}` : src.once ? `한 번 ${M.amount(src.once, item)}` : "세지 않음"),
        el("p", {}, `${whole ? "" : `「${src.g}」 전체의 양입니다. `}${wallet ? "귀속 골드와 일반 골드를 합친 양입니다. " : ""}하루 ${M.dealMinutes(D)}분을 이 재화만 보고 쓸 때의 상한이며 실제로 받은 양과 다릅니다.`));
    }
    const names = x.g?.names.map(([n]) => n).concat(x.g.rest?.[0] || []) || (x.key ? [x.key] : []), box = D.demo.elixir.box[r.id];
    if (box && x.key === box.open) say.push(el("li", {}, `${box.why[0]} → ${box.name} ${n0(box.week)}개 → 상자마다 비약 ${n0(box.gives)}개`));
    const seen = new Map();
    for (const n of names) for (const t of f.terms?.[n] || []) {
      const k = `${t.when === "매 성공" ? "이길 때마다" : t.when === "수령" ? "한 번 받을 때" : t.when} ${M.amount(t.q, item)}${t.p < 1 ? `, 확률 ${pct(t.p)}` : ""}`;
      if (!seen.has(k)) seen.set(k, []); seen.get(k).push(n);
      t.docs.forEach((d) => docs.add(d)); guess ||= t.guess;
    }
    for (const [k, ns] of [...seen].slice(0, 6)) say.push(el("li", {}, `${k} `, el("small", {}, ns.length > 1 ? `${ns.map(nice).join(", ")}` : names.length > 1 ? nice(ns[0]) : "")));
    if (!say.length && src && names.length) say.push(el("li", {}, names.map(nice).slice(0, 8).join(", ") + (names.length > 8 ? ` 외 ${names.length - 8}곳` : "")));
    if (x.id === "in:rest") say.push(el("li", {}, "보고서가 양이 적은 곳을 묶어 적었습니다. 이름별 양은 집계하지 않았습니다."));
  } else {
    const c = f.cost?.[x.key];
    if (c) {
      say.push(el("li", {}, `한 번 시도할 때 ${M.amount(c.q, item)}`));
      if (c.p !== null) say.push(el("li", {}, `성공 확률 ${pct(c.p)}`, c.streak ? `, 연속으로 실패하면 ${c.streak.map(pct).join(" → ")}` : "", c.fail ? `. 실패하면 ${c.fail === "단계 유지" ? "단계는 그대로이고 재료는 사라집니다." : c.fail}` : ""));
      c.docs.slice(0, 3).forEach((d) => docs.add(d));
    }
    if (x.per) say.push(el("li", {}, x.per));
    if (x.id === "out:rest") say.push(el("li", {}, "보고서가 양이 적은 곳을 묶어 적었습니다."));
    if (x.left) say.push(el("li", {}, x.q > nodes.total / 2 ? "절반 넘게 남았습니다. 이 재화는 성장을 막지 않았습니다." : "관측 기간 안에 쓰지 못한 양입니다."));
    const b = f0;
    if (b?.need && !x.left) rule = el("div", { class: "box" }, el("h4", {}, "필요한 양과 모으는 속도"), el("p", { class: "big" }, `한 주 최대 ${M.amount(b.week || 0, item)}`), el("p", {}, b.aim ? `이 경로의 목표를 모두 이루려면 기대값으로 ${M.amount(b.aim, item)}가 듭니다.` : `원본의 성장을 끝까지 하려면 ${M.amount(b.need, item)}가 듭니다.`, isNum(b.aimdays) && b.aimdays > 0 ? ` 최대로 모아도 ${n1(b.aimdays)}일입니다.` : ""));
  }
  const rules = (D.demo.sources[x.key] || []).map((k) => D.demo.rules[k]);
  const ev = [...rules.map((q) => el("li", {}, el("span", { class: `tag ${q.status === "공식" ? "ok" : "guess"}` }, STATUS[q.status]), " ", q.rule, " ", q.url ? link(q.url, "근거 보기") : "")),
    ...(rules.length ? [] : [...docs].filter((d) => D.demo.docs[d]).slice(0, 4).map((d) => el("li", {}, el("span", { class: "tag ok" }, "공식 자료"), " ", link(D.demo.docs[d], `마비노기 영웅전 공식 문서 ${d.slice(1)}`))))];
  if (guess && !rules.length) ev.push(el("li", {}, tag("가정"), " 공식 자료에 이름만 있어 수량이나 확률을 가정했습니다."));
  return [el("h4", { class: "dt" }, x.name), el("div", { class: "boxes" }, real, rule), el("div", { class: "cols" }, say.length ? el("div", {}, el("h4", {}, x.side === "in" ? "받는 조건" : "쓰는 조건"), el("ul", {}, say)) : null, el("div", {}, el("h4", {}, "근거"), ev.length ? el("ul", {}, ev) : el("p", {}, nodes.rule ? "원본 표의 값입니다." : "시뮬레이션 거래를 센 값입니다.")))];
}

// ── 성장 단계
function ordered(r) {
  const b = M.baseCond(r).id, m = M.dealMinutes(D), at = (g) => { const v = D.row(r.id, b, m, g.no).p50; return isNum(v) ? v : Infinity; };
  return [...r.goal.values()].sort((x, y) => at(x) - at(y) || x.no - y.no);
}
function drawStages(r) {
  const gs = ordered(r), all = gs.map((g) => ({ g, v: M.sides(D, { ...S, goal: g.no }) })), n = D.demo.samples;
  put("views", [["graph", "그래프"], ["table", "표"]].map(([k, t]) => el("button", { type: "button", "aria-pressed": String(view === k), "data-view": k, on: { click: () => { view = k; keepFocus(() => drawStages(r)); } } }, t)));
  put("stagelead", `목표를 달성한 순서대로 놓았습니다. 목표를 누르면 위쪽 그래프도 그 목표로 바뀝니다. 점은 중앙값, 선의 끝은 P90입니다. P90은 ${n0(n)}명 중 ${n0(n * 0.9)}명이 목표를 달성하는 데 걸린 시간입니다.`);
  if (view === "table") return put("stagebody", stageTable(all));
  const max = Math.max(...all.flatMap(({ v }) => v.flatMap((x) => [x.row.p50, x.row.p90])).filter(isNum), 1) * 1.02, st = step(max, 5), ticks = [];
  for (let t = 0; t <= max; t += st) ticks.push(t);
  const pos = (v) => `${(v / max) * 100}%`;
  const head = el("div", { class: "strow sthead" }, el("span", { class: "legend" }, all[0].v.map((x) => el("span", {}, el("i", { class: `dot ${x.color}` }), S.by === "condition" ? `${x.role} ${x.name}` : x.role))), el("div", { class: "stx", "aria-hidden": "true" }, ticks.map((t) => el("span", { css: { left: pos(t) } }, `${n0(t)}${t ? "" : "분"}`))), el("span", { class: "stv" }, "중앙값"));
  put("stagebody", el("div", { class: "stlist" }, head, all.map(({ g, v }) => {
    const on = g.no === S.goal;
    return el("div", { class: `st${on ? " on" : ""}`, "data-goal": g.no },
      el("button", { type: "button", class: "strow", "aria-expanded": String(on), on: { click: () => go({ goal: g.no }) } }, el("span", { class: "stn" }, M.goalName(g)),
        el("span", { class: "stx", "aria-hidden": "true" }, ticks.map((t) => el("u", { css: { left: pos(t) } })), v.map((x) => el("span", { class: "ln" },
          isNum(x.row.p50) ? [isNum(x.row.p90) ? el("i", { class: `wh ${x.color}`, css: { left: pos(x.row.p50), width: pos(x.row.p90 - x.row.p50) } }) : el("i", { class: `wh open ${x.color}`, css: { left: pos(x.row.p50), right: "0" } }), el("i", { class: `pt ${x.color}`, css: { left: pos(x.row.p50) } })] : el("em", {}, "미도달")))),
        el("span", { class: "stv" }, v.map((x) => el("span", {}, el("span", { class: "sr" }, `${x.role} `), min(x.row.p50))))),
      on ? stageDetail(g, v) : null);
  })));
}
const METRICS = [["목표 시간 안에 달성", (r) => pct(r.ontime)], ["달성자 평균", (r) => (r.mean === null ? "달성한 사람 없음" : min(r.mean))], ["P50", (r) => min(r.p50)], ["P90", (r) => min(r.p90)], ["P95", (r) => min(r.p95)], ["경과일 P50", (r) => day(r.d50)], ["경과일 P90", (r) => day(r.d90)], ["미달 인원", (r) => `${n0(r.miss)}명`]];
function stageDetail(g, v) {
  const t = (rows) => el("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": "단계별 수치" }, el("table", {}, el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "항목"), v.map((x) => el("th", { scope: "col" }, el("i", { class: `dot ${x.color}` }), x.role)))), el("tbody", {}, rows.map(([h, f]) => el("tr", {}, el("th", { scope: "row" }, h), v.map((x) => el("td", {}, f(x.row))))))));
  const why = (r) => (r.why ? r.why.map(([w, p]) => `${w} ${p}%`).join(", ") : "멈춘 구간 없음"), words = [...new Set(v.flatMap((x) => (x.row.why || []).map(([w]) => w)))];
  return el("div", { class: "stdetail" }, el("p", {}, `목표 시간 ${n0(g.plan)}분`), t(METRICS),
    el("details", {}, el("summary", {}, "성장 조건과 멈춘 까닭 보기"), t([["성장 조건", () => g.cond], ["직전 단계 이후 P50", (r) => (r.prev50 === null ? "직전 단계보다 먼저 달성" : min(r.prev50))], ["직전 단계 이후 P90", (r) => (r.prev90 === null ? "직전 단계보다 먼저 달성" : min(r.prev90))], ["강화하지 못한 시간 P50", (r) => min(r.idle50)], ["강화하지 못한 시간 P90", (r) => min(r.idle90)], ["강화하지 못한 시간 최대", (r) => min(r.idlemax)], ["멈춘 까닭(많은 순)", why]]),
      el("ul", { class: "words" }, words.filter((w) => D.demo.reasons[w]).map((w) => el("li", {}, el("b", {}, w), ` ${D.demo.reasons[w]}`))), el("p", { class: "fine" }, "직전 단계 이후 시간은 같은 캐릭터의 두 달성 시각을 뺀 뒤 나눈 분위수입니다. P50끼리 뺀 값이 아닙니다.")));
}
function stageTable(all) {
  return el("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": "성장 단계별 결과 표" }, el("table", { class: "full" }, el("thead", {}, el("tr", {}, ["목표", "조건", "목표 시간", ...METRICS.map(([h]) => h)].map((h) => el("th", { scope: "col" }, h)))),
    all.map(({ g, v }) => el("tbody", { class: g.no === S.goal ? "on" : "", "data-goal": g.no }, v.map((x, i) => el("tr", {}, i ? null : el("th", { scope: "rowgroup", rowspan: v.length }, el("button", { type: "button", on: { click: () => go({ goal: g.no }) } }, M.goalName(g))), el("td", {}, el("i", { class: `dot ${x.color}` }), x.role), i ? null : el("td", { rowspan: v.length }, `${n0(g.plan)}분`), METRICS.map(([, f]) => el("td", {}, f(x.row)))))))));
}

// ── 조건 직접 고르기
function drawFree(r) {
  const t = S.minutes ?? M.dealMinutes(D), at = r.conds.filter((c) => c.minutes.includes(t));
  const radio = (key, on, title, sub, act) => el("button", { type: "button", class: "pick", role: "radio", "aria-checked": String(on), "data-key": key, on: { click: act } }, el("b", {}, title), sub ? el("span", {}, sub) : null);
  const toCond = (route, minutes, base, comp) => {
    const q = D.R.get(route), list = q.conds.filter((c) => c.minutes.includes(minutes)), b = list.find((c) => c.id === base) || M.baseCond(q), c = list.find((x) => x.id === comp && x !== b) || list.find((x) => x !== b);
    return { by: "condition", route, minutes, base: b.id, comp: c.id, clock: q.clock };
  };
  const setRoute = (id) => { const q = D.R.get(id); if (id === S.route) return; go({ ...(S.by === "time" ? { by: "time", route: id, base: M.baseCond(q).id, comp: null, minutes: null, clock: q.clock } : toCond(id, t, "base", S.comp)), goal: q.hero, item: null, deal: "base" }); };
  const setMinutes = (m) => {
    if (D.has(r.id, S.base, m) && D.has(r.id, S.comp, m)) return go({ minutes: m });
    const lost = r.cond.get(D.has(r.id, S.base, m) ? S.comp : S.base), can = r.conds.filter((c) => c.minutes.includes(m));
    freeNote = { m, lost, can }; drawFree(r); $("freenote")?.focus();
  };
  const note = freeNote ? el("div", { class: "hint", id: "freenote", tabindex: "-1", role: "status" }, el("p", {}, `「${freeNote.lost.name}」은 하루 ${freeNote.m}분으로 계산한 결과가 없습니다. 하루 ${freeNote.m}분에는 ${freeNote.can.map((c) => `「${c.name}」`).join(", ")} 결과가 있습니다.`),
    freeNote.can.length > 1 ? el("button", { type: "button", on: { click: () => go(toCond(r.id, freeNote.m, "base", null)) } }, `하루 ${freeNote.m}분에서 이 조건들 비교`) : null, el("button", { type: "button", on: { click: () => go({ by: "time", base: M.baseCond(r).id, comp: null, minutes: null }) } }, "하루 플레이 시간끼리 비교")) : null;
  const pick = (c, on, act, dis) => el("button", { type: "button", class: "pick cond", role: "radio", "aria-checked": String(on), disabled: dis, "data-key": `comp-${c.id}`, on: { click: act } }, el("b", {}, el("i", { class: `dot c-${c.id}` }), c.name, " ", c.base ? null : tag(c.tag)), el("span", {}, c.desc));
  const timed = r.conds.filter((c) => c.minutes.length > 1);
  put("controls", el("fieldset", {}, el("legend", {}, "시작 조건"), el("div", { class: "picks", role: "radiogroup", "aria-label": "시작 조건" }, [...D.R.values()].map((x) => radio(`route-${x.id}`, x.id === S.route, x.name, `${x.from}. ${x.about}`, () => setRoute(x.id)))), el("p", { class: "fine" }, "시작 조건마다 목표와 출발점이 달라 서로의 속도를 비교하지 않습니다.")),
    el("fieldset", {}, el("legend", {}, "비교할 것"), el("div", { class: "picks", role: "radiogroup", "aria-label": "비교할 것" }, radio("by-condition", S.by === "condition", "플레이 방식", "같은 시간을 플레이할 때 방식의 차이", () => S.by === "condition" || go(toCond(r.id, M.dealMinutes(D), S.base, null))), radio("by-time", S.by === "time", "하루 플레이 시간", "같은 방식으로 더 오래 플레이할 때의 차이", () => S.by === "time" || go({ by: "time", base: timed.find((c) => c.id === S.base)?.id || M.baseCond(r).id, comp: null, minutes: null })))),
    S.by === "condition" ? [
      el("fieldset", {}, el("legend", {}, "하루 플레이 시간"), el("div", { class: "picks tight", role: "radiogroup", "aria-label": "하루 플레이 시간" }, D.demo.minutes.map(([m, w]) => radio(`min-${m}`, m === S.minutes, `${m}분`, w, () => m === S.minutes || setMinutes(m)))), note),
      el("fieldset", {}, el("legend", {}, "기준"), el("select", { id: "basesel", "aria-label": "기준 방식", on: { change: (e) => go(toCond(r.id, S.minutes, e.target.value, S.comp)) } }, at.map((c) => el("option", { value: c.id, selected: c.id === S.base }, c.name + (c.base || c.tag === "공식 규칙" ? "" : ` (${c.tag})`))))),
      el("fieldset", {}, el("legend", {}, "비교"), el("div", { class: "picks", role: "radiogroup", "aria-label": "비교할 방식" }, at.map((c) => pick(c, c.id === S.comp, () => go({ comp: c.id, deal: "base" }), c.id === S.base))))]
      : el("fieldset", {}, el("legend", {}, "플레이 방식"), el("div", { class: "picks", role: "radiogroup", "aria-label": "플레이 방식" }, timed.map((c) => pick(c, c.id === S.base, () => go({ base: c.id }))))),
    el("label", { class: "check" }, el("input", { type: "checkbox", id: "slow", on: { change: (e) => go({ slow: e.target.checked }) } }), " 느린 쪽 기준(P90)도 함께 보기"),
    el("div", { class: "result" }, el("p", {}, M.verdict(D, S)), el("button", { type: "button", on: { click: () => jump("result") } }, "위 그래프 보기")));
  $("slow").checked = S.slow;
  if ($("basesel")) $("basesel").value = S.base;
}

// ── 방법과 한계
function drawMethod(build) {
  const st = D.demo.status, total = Object.values(st).reduce((a, b) => a + b, 0), n = D.demo.samples, c = build["세어 본 것"];
  const card = (h, ...k) => el("div", {}, el("h3", {}, h), k);
  put("methodbody", el("div", { class: "grid" },
    card("무엇을 계산했나", el("p", {}, `공개 자료로 만든 규칙표에서 조건마다 가상 캐릭터 ${n0(n)}명을 돌린 결과입니다. 이 페이지는 미리 계산한 결과를 보여 주며, 조건을 바꿀 때 새로 시뮬레이션하지 않습니다.`), el("p", {}, `시작 조건과 플레이 방식 ${n0(c["경로×조건"])}가지, 하루 플레이 시간까지 나누면 ${n0(c["경로×조건×하루 접속"])}가지입니다.`), el("p", {}, `자료 기준일 ${D.demo.basis}. 관측 기간은 ${[...D.R.values()].map((r) => `${r.name} ${r.days}일`).join(", ")}입니다.`)),
    card("읽을 때 주의할 점", el("ul", {}, ["실제 이용자의 플레이 기록이 아닙니다. 재미나 숙련도를 잰 결과도 아닙니다.", "전투는 언제나 이긴다고 고정했습니다. 레이드 한 판 시간은 입력한 가정입니다.", "거래소에서 비약을 사는 길과 여러 캐릭터를 함께 키우는 길은 넣지 않았습니다. 실제로는 더 빠를 수 있습니다.", "미도달은 관측 기간 안에 그 비율만큼 달성하지 못했다는 뜻입니다. 0이나 집계 없음과 다릅니다.", "경과일의 P95는 집계하지 않아 표시하지 않습니다."].map((x) => el("li", {}, x)))),
    card("규칙의 근거", el("div", { class: "stack", role: "img", "aria-label": Object.entries(st).map(([k, v]) => `${STATUS[k]} ${v}개`).join(", ") }, Object.entries(st).sort((a, b) => b[1] - a[1]).map(([k, v]) => el("i", { class: `s-${{ 공식: "a", 커뮤니티: "b", 가정: "c", 미확인: "d" }[k]}`, css: { "flex-grow": v } }))), el("ul", { class: "keys" }, Object.entries(st).sort((a, b) => b[1] - a[1]).map(([k, v]) => el("li", {}, el("i", { class: `dot s-${{ 공식: "a", 커뮤니티: "b", 가정: "c", 미확인: "d" }[k]}` }), `${STATUS[k]} ${n0(v)}개`))), el("p", {}, `결과에 쓴 규칙 ${n0(total)}개를 근거에 따라 나눴습니다. 이용자 글은 행동을 정할 때만 쓰고 공식 수치로 적지 않았습니다.`)),
    card("가정한 것과 넣지 않은 것", el("ul", {}, D.demo.methods.map((k) => D.demo.rules[k]).map((q) => el("li", {}, el("span", { class: "tag guess" }, STATUS[q.status]), " ", q.rule, q.off ? el("b", {}, " (계산에 넣지 않음)") : "", " ", q.url ? link(q.url, "근거 보기") : ""))))));
  put("foot", el("p", {}, "마비노기 영웅전은 넥슨의 게임입니다. 이 페이지는 넥슨과 관계없는 개인 프로젝트입니다."), el("p", {}, "데이터 원본 ", link(`${build["저장소"]}/tree/${build["커밋"]}/docs/52-money-flow`, `커밋 ${build["커밋"].slice(0, 7)}`), " · ", el("a", { href: "data/build.json" }, "원본 파일과 해시")));
}

function drawMini(r, v) {
  const g = r.goal.get(S.goal);
  put("mini", el("div", {}, el("b", {}, g.short), el("span", {}, v.map((x) => el("span", {}, el("i", { class: `dot ${x.color}` }), `${x.role} ${min(x.row.p50)} · ${day(x.row.d50)}`, " ")))), el("button", { type: "button", on: { click: () => jump("result") } }, "그래프 보기"));
}

async function start() {
  try {
    const get = async (u) => { const q = await fetch(u); if (!q.ok) throw new Error(`${u} ${q.status}`); return q.json(); };
    const [demo, build] = await Promise.all([get("data/demo.json"), get("data/build.json")]);
    D = M.load(demo);
    drawMethod(build);
  } catch (e) {
    console.error(e);
    put("notice", "결과 데이터를 불러오지 못했습니다. ", el("button", { type: "button", on: { click: () => location.reload() } }, "다시 불러오기"));
    $("notice").hidden = false;
    document.body.dataset.state = "error";
    return;
  }
  openHash();
  $("goal").addEventListener("change", (e) => go({ goal: Number(e.target.value) }));
  $("towhy").addEventListener("click", () => jump("why"));
  $("reset").addEventListener("click", () => { view = "graph"; node = null; go(M.caseState(D, M.first(D))); $("free").open = false; scrollTo({ top: 0 }); });
  $("copy").addEventListener("click", async () => {
    const url = location.href.replace(/#.*$/, "") + M.toHash(S);
    try { await navigator.clipboard.writeText(url); $("copy").textContent = "복사했습니다"; } catch { put("notice", "주소를 직접 복사해 주세요: ", el("input", { readonly: true, value: url, "aria-label": "공유 주소" })); $("notice").hidden = false; $("notice").querySelector("input").select(); }
    setTimeout(() => { $("copy").textContent = "링크 복사"; }, 1800);
  });
  document.querySelector(".skip").addEventListener("click", (e) => { e.preventDefault(); jump("result"); });
  addEventListener("popstate", openHash);
  let w = innerWidth;
  addEventListener("resize", () => { if (innerWidth !== w) { w = innerWidth; drawFlow(D.R.get(S.route), M.dealOf(D, S, S.deal === "comp" ? "comp" : "base")); } });
  new IntersectionObserver(([e]) => { $("mini").hidden = e.isIntersecting; }, { rootMargin: "-80px 0px 0px 0px" }).observe($("result"));
  document.fonts?.ready.then(() => drawFlow(D.R.get(S.route), M.dealOf(D, S, S.deal === "comp" ? "comp" : "base")));
  document.body.dataset.state = "ready";
}
start();
