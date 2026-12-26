// 화면과 떨어진 계산부: 주소 ↔ 상태, 두 조건의 차이, 문장. 숫자는 demo.json에서만 읽는다.
export const NONE = "미도달";
export const isNum = (v) => typeof v === "number" && Number.isFinite(v);

export function load(demo) {
  const R = new Map(demo.routes.map((r) => [r.id, { ...r, cond: new Map(r.conds.map((c) => [c.id, c])), goal: new Map(r.goals.map((g, i) => [g.no, { ...g, i }])) }]));
  const C = new Map(demo.combos.map((c) => [`${c.route}/${c.cond}/${c.minutes}`, c]));
  const has = (r, c, m) => C.has(`${r}/${c}/${m}`);
  const row = (r, c, m, goal) => {
    const v = C.get(`${r}/${c}/${m}`)?.rows[R.get(r).goal.get(goal).i];
    return v ? Object.fromEntries(demo.fields.map((f, i) => [f, v[i]])) : null;
  };
  return { demo, R, C, has, row };
}

// ── 상태와 주소
const CASE = (D, id) => D.demo.cases.find((c) => c.id === id);
export function caseState(D, id) {
  const c = CASE(D, id);
  const r = D.R.get(c.route);
  return { case: id, by: c.by, route: c.route, minutes: c.by === "time" ? null : c.minutes, base: c.base, comp: c.comp ?? null, goal: c.goal, slow: c.slow, item: null, deal: "base", clock: r.clock };
}
export const first = (D) => D.demo.cases[0].id;
const plain = (s) => ({ by: s.by, route: s.route, minutes: s.minutes, base: s.base, comp: s.comp, goal: s.goal, slow: s.slow });

export function settle(D, s) {                       // 조건이 대표 사례와 똑같아지면 그 사례로 본다
  const hit = D.demo.cases.find((c) => JSON.stringify(plain(caseState(D, c.id))) === JSON.stringify(plain(s)));
  return { ...s, case: hit ? hit.id : null };
}
export function toHash(s) {
  const p = [];
  if (s.case) p.push(s.case);
  else {
    p.push(`route=${s.route}`, `by=${s.by}`);
    if (s.by === "condition") p.push(`minutes=${s.minutes}`, `base=${s.base}`, `comp=${s.comp}`);
    else p.push(`base=${s.base}`);
    p.push(`goal=${s.goal}`);
    if (s.slow) p.push("slow=1");
  }
  if (s.item) p.push(`item=${encodeURIComponent(s.item)}`);
  if (s.deal !== "base") p.push(`deal=${s.deal}`);
  return "#" + p.join("&");
}
export function fromHash(D, hash) {                   // 읽을 수 없으면 null(부르는 쪽이 안내하고 기본 사례를 연다)
  const t = hash.replace(/^#/, "");
  if (!t) return caseState(D, first(D));
  const parts = t.split("&"), q = new Map();
  let s = null;
  for (const [i, p] of parts.entries()) {
    const k = p.indexOf("=");
    if (k < 0) {
      if (i || !CASE(D, p)) return null;
      s = caseState(D, p);
      continue;
    }
    const name = p.slice(0, k);
    if (q.has(name) || !["route", "by", "minutes", "base", "comp", "goal", "slow", "item", "deal"].includes(name)) return null;
    try { q.set(name, decodeURIComponent(p.slice(k + 1))); } catch { return null; }
  }
  if (s && [...q.keys()].some((k) => k !== "item" && k !== "deal")) return null;
  const int = (v) => (/^\d{1,4}$/.test(v ?? "") ? Number(v) : NaN);
  if (!s) {
    const r = D.R.get(q.get("route")), by = q.get("by");
    if (!r || !["condition", "time"].includes(by) || !r.goal.has(int(q.get("goal"))) || (q.has("slow") && q.get("slow") !== "1")) return null;
    s = { case: null, by, route: r.id, minutes: null, base: q.get("base"), comp: null, goal: int(q.get("goal")), slow: q.has("slow"), item: null, deal: "base", clock: r.clock };
    if (!r.cond.has(s.base)) return null;
    if (by === "condition") {
      s.minutes = int(q.get("minutes"));
      s.comp = q.get("comp");
      if (s.comp === s.base || !D.has(r.id, s.base, s.minutes) || !D.has(r.id, s.comp, s.minutes)) return null;
    } else if (q.has("minutes") || q.has("comp") || r.cond.get(s.base).minutes.length < 2) return null;
    s = settle(D, s);
  }
  if (q.has("item")) {
    s.item = q.get("item");
    if (!itemNames(D, s.route).includes(s.item)) return null;
  }
  if (q.has("deal")) {
    s.deal = q.get("deal");
    if (s.deal !== "comp" || !dealOf(D, s, "comp")) return null;
  }
  return s;
}

// ── 비교하는 양쪽
export const TIME_COLOR = ["t0", "t1", "t2"];
export function sides(D, s) {
  const r = D.R.get(s.route);
  if (s.by === "time") {
    const c = r.cond.get(s.base);
    return c.minutes.map((m, i) => ({ role: `하루 ${m}분`, name: c.name, cond: c, minutes: m, color: TIME_COLOR[i], row: D.row(r.id, c.id, m, s.goal) }));
  }
  return [["기준", s.base], ["비교", s.comp]].map(([role, id]) => ({ role, name: r.cond.get(id).name, cond: r.cond.get(id), minutes: s.minutes, color: `c-${id}`, row: D.row(r.id, id, s.minutes, s.goal) }));
}
export const goalName = (g) => (g.twin ? `${g.name} (목표 ${n0(g.plan)}분)` : g.name);

// ── 글자
export const n0 = (v) => Math.round(v).toLocaleString("ko-KR");
export const n1 = (v) => (Math.round(v * 10) / 10).toLocaleString("ko-KR", { maximumFractionDigits: 1 });
export const pct = (f) => `${(Math.round(f * 1000) / 10).toLocaleString("ko-KR", { maximumFractionDigits: 1 })}%`;   // f는 0~1
export const share = (a, b) => (b ? `${Math.round((a / b) * 100)}%` : "0%");
export function span(min) {                            // 걸린 시간: 열 시간이 넘으면 「약 24시간」, 아니면 「3시간 45분」
  const t = Math.abs(min);
  if (t >= 600) return `약 ${n0(t / 60)}시간`;
  const h = Math.floor(t / 60), m = Math.round(t % 60);
  return [h ? `${n0(h)}시간` : "", m || !h ? `${m}분` : ""].filter(Boolean).join(" ");
}
export const hm = (min) => { const h = Math.floor(min / 60), m = Math.round(min % 60); return `${n0(h)}시간${m ? ` ${m}분` : ""}`; };
export const dayText = (d) => (Math.abs(d) === 1 ? "하루" : `${n0(Math.abs(d))}일`);
export function amount(v, item) {                      // 큰 수는 만 단위. 0은 0으로 적는다
  const u = unit(item);
  const t = Math.abs(v) >= 1e8 ? `${n1(v / 1e8)}억` : Math.abs(v) >= 1e4 ? `${n0(v / 1e4)}만` : n1(v);
  return u ? `${t}${/^[A-Z골]/.test(u) ? " " : ""}${u}` : t;
}
export const unit = (item) => (/^골드/.test(item) ? "골드" : item === "AP" ? "AP" : item === "경험치" ? "" : "개");

export function delta(a, b) {                          // 두 중앙값의 차이. 하나라도 미도달이면 null
  if (!isNum(a.p50) || !isNum(b.p50) || !isNum(a.d50) || !isNum(b.d50)) return null;
  const dt = b.p50 - a.p50, dd = b.d50 - a.d50;
  const rt = a.p50 ? dt / a.p50 : 0, rd = a.d50 ? dd / a.d50 : 0;
  return { dt, dd, rt, rd, uneven: Math.sign(dt) !== Math.sign(dd) || (dt < 0 && Math.abs(rt) >= 3 * Math.abs(rd)) };
}

export function title(D, s) {
  const r = D.R.get(s.route), g = r.goal.get(s.goal), ask = s.by === "time" ? D.demo.time_ask : r.cond.get(s.comp).ask;
  return ask ? [`${ask}`, `${g.short}도 빨라질까?`] : [`${r.cond.get(s.base).name} 대신`, `${r.cond.get(s.comp).name}이면?`];
}

export function verdict(D, s) {
  const v = sides(D, s);
  if (s.by === "time") {
    const a = v[0], b = v.at(-1), k = b.minutes / a.minutes;
    if (!isNum(a.row.d50) || !isNum(b.row.d50)) return v.map((x) => reach(`${x.role}이면`, x.row)).join(" ");
    const d = b.row.d50 - a.row.d50, head = `하루 플레이를 ${a.minutes}분에서 ${b.minutes}분으로 ${n1(k)}배 `;
    if (!d) return `${head}늘려도 달성일은 ${n0(a.row.d50)}일로 같습니다.`;
    return `${head}${d < 0 && a.row.d50 / b.row.d50 >= k ? "늘리면" : "늘려도"} 달성일은 ${n0(a.row.d50)}일에서 ${n0(b.row.d50)}일로 ${dayText(d)} ${d > 0 ? "늦어집니다" : a.row.d50 / b.row.d50 >= k ? "빨라집니다" : "빨라지는 데 그칩니다"}.`;
  }
  const [a, b] = v, d = delta(a.row, b.row);
  if (!d) return `${reach("기준은", a.row)} ${reach("비교는", b.row)}`;
  const t = d.dt ? `${span(d.dt)} ${d.dt < 0 ? "줄" : "늘"}` : "", day = d.dd ? `${dayText(d.dd)} ${d.dd < 0 ? "빨라졌" : "늦어졌"}` : "";
  if (s.slow) {
    const p = isNum(a.row.p90) && isNum(b.row.p90) ? b.row.p90 - a.row.p90 : null;
    const mid = `중앙값은 ${t || "그대로이"}`;
    const tail = p === null ? `느린 쪽 기준인 P90은 ${isNum(b.row.p90) ? `${n0(b.row.p90)}분입니다` : "미도달입니다"}.` : p === 0 ? `느린 쪽 기준인 P90은 ${n0(a.row.p90)}분 그대로입니다.` : `느린 쪽 기준인 P90${Math.sign(p) === Math.sign(d.dt) ? "도" : d.dt ? "은 오히려" : "은"} ${span(p)} ${p < 0 ? "줄" : "늘"}었습니다.`;
    if (!d.dt && p === 0) return "중앙값과 느린 쪽 기준인 P90이 모두 그대로입니다.";
    const but = p === 0 ? !!d.dt : p === null || Math.sign(p) !== Math.sign(d.dt);
    return `${mid}${t ? (but ? "었지만" : "었고") : "고"}, ${tail}`;
  }
  if (!d.dt && !d.dd) return "플레이 시간과 달성일의 중앙값이 모두 그대로입니다.";
  if (!d.dd) return `플레이 시간은 ${t}었지만, 달성일은 그대로입니다.`;
  if (!d.dt) return `플레이 시간은 그대로지만, 달성일은 ${day}습니다.`;
  return `플레이 시간은 ${t}었${d.uneven ? "지만" : "고"}, 달성일은 ${day}습니다.`;
}
const reach = (who, r) => (isNum(r.d50) ? `${who} 중앙값이 ${n0(r.p50)}분(${n0(r.d50)}일)입니다.` : `${who} ${n0(r.n)}명 가운데 ${r.done ? `${n0(r.done)}명만 달성해` : "아무도 달성하지 못해"} 중앙값이 없습니다.`);

export function whyTitle(D, s) {
  const v = sides(D, s), a = v[0], b = v.at(-1);
  if (s.by === "time") return isNum(a.row.d50) && isNum(b.row.d50) && a.row.d50 / b.row.d50 < b.minutes / a.minutes ? "왜 늘린 시간만큼 빨라지지 않을까?" : "무엇이 달성일을 정할까?";
  const d = delta(a.row, b.row);
  if (d && d.dt < 0 && d.dd < 0 && d.uneven) return `왜 ${dayText(d.dd)}만 줄었을까?`;
  if (d && d.dt && !d.dd) return "왜 날짜는 그대로일까?";
  return "무엇이 달성일을 정할까?";
}

// ── 재화
export function dealOf(D, s, which) {                 // 보고서에 실제 거래 표가 있는 것은 하루 120분의 일부 조건뿐이다
  const r = D.R.get(s.route), at = Math.min(...D.demo.combos.filter((c) => c.route === r.id && r.deals[c.cond] && c.minutes === dealMinutes(D)).map((c) => c.minutes));
  if (which === "comp") return s.by === "condition" && s.minutes === at && s.comp !== baseCond(r).id && r.deals[s.comp] ? { cond: r.cond.get(s.comp), items: r.deals[s.comp] } : null;
  return { cond: baseCond(r), items: r.deals[baseCond(r).id] };
}
export const baseCond = (r) => r.conds.find((c) => c.base);
export const dealMinutes = (D) => CASE(D, first(D)).minutes;
export const used = (d) => (d.out + d.end ? d.out / (d.out + d.end) : 0);          // 가진 것(시작 + 받은 것) 가운데 쓴 비율
export const defaultItem = (deal) => Object.entries(deal.items).sort((a, b) => used(b[1]) - used(a[1]))[0][0];
export const itemNames = (D, route) => { const r = D.R.get(route); return [...new Set([...Object.keys(r.items), ...Object.values(r.deals).flatMap((d) => Object.keys(d))])]; };

// ── 달력(시작한 날이 1일째)
export function dayInfo(clock, d) {
  const t = new Date(`${clock.start}T00:00:00Z`);
  t.setUTCDate(t.getUTCDate() + d - 1);
  const w = (t.getUTCDay() + 6) % 7;                  // 월요일 0
  return { month: t.getUTCMonth() + 1, date: t.getUTCDate(), week: "월화수목금토일"[w], open: w === clock.weekday };
}
