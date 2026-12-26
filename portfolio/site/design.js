// 웹 데모의 강화 설계: 공용 화면에 브라우저 안 계산(enhance_calc.js)과 미리 돌린 성장 경로 결과(data/path.json)를 잇는다.
// 저장은 이 브라우저 안에만 하고, 조건 공유는 주소에 처음 값과 달라진 것만 담는다. 서버로 보내는 것은 없다.
import { mount } from "./enhance_ui.js";
import * as C from "./enhance_calc.js";

const root = document.getElementById("design"), foot = document.getElementById("foot");
const OLD = /^#(raid|stone|time|route=|result|why|stages|explore|method)/;
const KEY = "enhance:";
const say = (t) => { root.replaceChildren(Object.assign(document.createElement("p"), { textContent: t })); root.setAttribute("role", "alert"); document.body.dataset.state = "error"; };
const copy = (o) => JSON.parse(JSON.stringify(o));
const isObj = (v) => v && typeof v === "object" && !Array.isArray(v);
async function read(name) {
  const r = await fetch(`data/${name}.json`);
  if (!r.ok) throw new Error(`${name} ${r.status}`);
  return r.json();
}
const store = {
  get(k) { try { return JSON.parse(localStorage.getItem(KEY + k)); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(KEY + k, JSON.stringify(v)); } catch { throw new Error("이 브라우저가 저장을 막고 있거나 공간이 부족합니다. 링크 복사로 조건을 보관하세요"); } },
};

// ── 주소에 담기: 처음 값과 다른 칸만 [경로, 값]으로. 배열 길이가 다르면 배열을 통째로 담는다
function diff(a, b, at = [], out = []) {
  if (isObj(a) && isObj(b)) {
    for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) { if (!(k in b) || b[k] === undefined) out.push([[...at, k]]); else if (!(k in a)) out.push([[...at, k], b[k]]); else diff(a[k], b[k], [...at, k], out); }
  } else if (Array.isArray(a) && Array.isArray(b) && a.length === b.length) a.forEach((x, i) => diff(x, b[i], [...at, i], out));
  else if (JSON.stringify(a) !== JSON.stringify(b)) out.push([at, b]);
  return out;
}
function patch(base, list) {
  const d = copy(base);
  for (const [at, ...v] of list) {
    if (!Array.isArray(at) || !at.length || at.some((k) => ["__proto__", "constructor", "prototype"].includes(String(k)))) throw new Error("path");
    const o = at.slice(0, -1).reduce((x, k) => { if (!x || typeof x !== "object" || !Object.hasOwn(x, k)) throw new Error("path"); return x[k]; }, d), k = at[at.length - 1];
    if (Array.isArray(o) && !(Number.isInteger(k) && k >= 0 && k <= o.length)) throw new Error("path");
    if (v.length) o[k] = v[0]; else delete o[k];
  }
  return d;
}
const pack = (o) => btoa(String.fromCharCode(...new TextEncoder().encode(JSON.stringify(o)))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const unpack = (s) => JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0))));

// 주소·저장소에서 온 문서는 처음 값과 같은 모양인지 본 뒤에만 쓴다(키는 화면의 속성에 들어간다)
function sound(d, base) {
  const id = /^[\p{L}\p{N}_ :+.-]{1,64}$/u, names = new Set([...Object.keys(base.names)]), text = (v, n = 2000) => v === undefined || v === null || (typeof v === "string" && v.length <= n);
  C.check(d);
  const from = [base.design, base.virtual, ...Object.values(base.designs)].find((x) => x && x.gear.key === d.gear.key && x.source.sha === (d.source || {}).sha);
  if (!from || !text(d.name, 200) || !text(d.note, 200) || d.plans.length > 12 || Object.keys(d.aids).some((k) => !Object.hasOwn(from.aids, k))) throw new Error("모양");
  for (const k of [...d.steps.flatMap((s) => [...Object.keys(s.cost), ...Object.keys((s.loss || {}).items || {})]), ...Object.keys(d.prices || {}), ...Object.values(d.aids).flatMap((a) => [a.item, ...Object.keys(a.make || {})])]) if (!names.has(k)) throw new Error("품목");
  for (const p of d.plans) if (!id.test(p.id) || !text(p.name, 60) || !text(p.memo) || !text(p.hold) || !Object.hasOwn(base.shorts, p.short || "base")) throw new Error("안");
  for (const [k, a] of Object.entries(d.aids)) for (const f of ["name", "full", "level", "assume"]) if (a[f] !== from.aids[k][f] && !(f === "assume" && text(a[f]))) throw new Error("재료");
  for (const x of [d.gear.name, d.source.label, d.source.name, d.source.id]) if (!text(x, 200)) throw new Error("이름");
  C.evaluate(d);
  return d;
}

async function start() {
  if (OLD.test(location.hash)) { location.replace(`flow.html${location.hash}`); return; }
  let base, path = null, pathErr = "";
  try { base = await read("enhance"); } catch { say("강화 자료를 읽지 못했습니다. 연결을 확인하고 새로 고침하세요."); return; }
  try { path = await read("path"); } catch { pathErr = "미리 돌린 성장 경로 결과를 읽지 못했습니다. 단계 계산은 그대로 쓸 수 있습니다"; }
  if (path && path.sha !== base.source.sha) { path = null; pathErr = "성장 경로 결과가 다른 원본의 것이라 붙이지 않았습니다"; }
  const bases = () => ({ d: base.design, v: base.virtual, ...Object.fromEntries(Object.entries(base.designs).map(([k, x]) => [`g:${k}`, x])) });
  let notice = pathErr, open = null, mine = "";
  const fromHash = () => {
    const m = /^#d=([\w-]+)$/.exec(location.hash);
    if (!m) return null;
    try { const [k, list] = unpack(m[1]), b = bases(); if (!Object.hasOwn(b, k)) throw new Error("base"); return { design: sound(patch(b[k], list), base), saved: null, dirty: true }; } catch { notice = "주소에 담긴 조건을 읽지 못해 처음 값으로 열었습니다"; return null; }
  };
  const link = (d) => {
    const b = bases(), k = !d.source.id ? "v" : d.gear.key === base.design.gear.key ? "d" : `g:${d.gear.key}`, list = diff(b[k], JSON.parse(JSON.stringify(d)));
    return list.length || k !== "d" ? `#d=${pack([k, list])}` : "";
  };
  // 새로고침·링크: 주소의 조건이 먼저, 없으면 이 탭에서 보던 것
  open = fromHash();
  let last = null;
  try { last = JSON.parse(sessionStorage.getItem(KEY + "tab")); } catch { last = null; }
  if (last && last.sha === base.source.sha && (!location.hash || location.hash === last.hash)) { try { open = { design: sound(last.design, base), saved: last.saved, dirty: last.dirty }; } catch { /* 이 탭의 값이 망가졌으면 주소·처음 값을 쓴다 */ } }
  const list = () => store.get("list") || [];
  root.removeAttribute("role");
  const v = mount(root, {
    base, start: open, notice,
    compute: async (d) => C.evaluate(d),
    keep: (design, saved, clean) => {
      mine = link(design);
      history.replaceState(null, "", mine || location.pathname + location.search);
      try { sessionStorage.setItem(KEY + "tab", JSON.stringify({ sha: base.source.sha, hash: mine, design, saved, dirty: !clean && v.state.dirty })); } catch { /* 탭 보관이 막혀도 주소에 남는다 */ }
    },
    saved: list, confirm: (t) => window.confirm(t), ask: (t, x) => window.prompt(t, x),
    open: async (id) => { const x = store.get(id); if (!x) throw new Error("저장한 설계가 없습니다"); const w = x.versions[x.versions.length - 1]; return { id, version: w.version, design: sound(copy(w.design), { ...base, designs: { ...base.designs, was: w.design } }), note: w.design.source.sha && w.design.source.sha !== base.source.sha ? "저장한 뒤 원본이 바뀌었습니다. 저장할 때의 확률과 비용으로 열었습니다" : "" }; },
    save: async (design, saved) => {
      const id = saved ? saved.id : `w-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`, x = saved ? store.get(id) || { versions: [] } : { versions: [] }, now = x.versions.length ? x.versions[x.versions.length - 1].version : 0;
      if (saved && now !== saved.version) throw new Error(`다른 탭에서 ${now}판으로 바뀌었습니다. 새 이름으로 복사하거나 다시 열어 주세요`);
      const w = { version: now + 1, saved: new Date().toISOString(), design };
      store.set(id, { versions: [...x.versions, w].slice(-20) });
      store.set("list", [{ id, name: design.name, version: w.version, saved: w.saved }, ...list().filter((y) => y.id !== id)]);
      return { id, version: w.version, saved: w.saved };
    },
    share: async (d) => {
      const u = location.href.split("#")[0] + link(d);
      try { await navigator.clipboard.writeText(u); } catch { window.prompt("이 주소를 복사하세요", u); }
    },
    runs: () => (path ? path.runs : []),
    path: async (run) => path.docs[run],
    person: async (run, cond, idx) => { const x = ((path.people[run] || {})[cond] || {})[idx]; if (!x) throw new Error("이 표본의 원장은 데모에 담지 않았습니다"); return x; },
  });
  addEventListener("hashchange", () => {
    if (location.hash === mine || (!location.hash && !mine)) return;
    if (OLD.test(location.hash)) { location.replace(`flow.html${location.hash}`); return; }
    sessionStorage.removeItem(KEY + "tab"); location.reload();
  });
  const p = (...k) => { const e = document.createElement("p"); e.append(...k); return e; }, a = (href, t) => Object.assign(document.createElement("a"), { href, textContent: t, rel: "noopener noreferrer", target: "_blank" });
  foot.replaceChildren(p("마비노기 영웅전 KR 공개 자료로 만든 개인 프로젝트입니다. 넥슨과 관계가 없습니다. 공식 규칙과 가정은 「규칙의 근거」에 나눠 적었습니다."),
    p(`기준 원본 ${base.source.sha.slice(0, 12)}${path ? ` · 성장 경로 ${path.at} 실행` : ""} · 입력은 이 브라우저에만 저장됩니다. `, a("https://github.com/lsseon0/EconomySimulator", "소스 코드")));
  document.body.dataset.state = "ready";
}
start();
