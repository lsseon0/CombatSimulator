// 강화 설계 계산(브라우저). growthsim/enhance.py와 같은 규칙이다. 두 쪽이 같은 값을 내는지는 tests/test_enhance.py가 독립 계산으로 확인한다.
export const CALC = "enhance/1";
const EPS = 1e-12, MAX_TRIES = 400;
const MC = 1000;
export const SHORTS = { base: "선택 재료 없이 진행", lower: "한 단계 낮은 재료로 진행", wait: "재료를 구할 때까지 대기" };
export const METRICS = { within: "N회 안에 성공할 확률(%)", p90: "시도 P90(회)", p95: "시도 P95(회)", sure: "확정 강화까지 가는 비율(%)", mean_cost: "평균 총비용", p90_cost: "총비용 P90", p95_cost: "총비용 P95" };
const r6 = (x) => Math.floor(x * 1e6 + 0.5) / 1e6;
const num = (v) => typeof v === "number" && Number.isFinite(v);
const addTo = (d, items, k = 1) => { for (const [c, n] of Object.entries(items)) if (n) d[c] = (d[c] || 0) + n * k; return d; };
const uniq = (a) => [...new Set(a)];
const sum = (o) => Object.values(o).reduce((a, b) => a + b, 0);

export const stepOf = (d, to) => d.steps.find((s) => s.to === to);
export const rateAt = (st, i) => st.rates[Math.min(i, st.rates.length - 1)];
export const upOf = (a, to) => (a.ups || {})[String(to)] ?? (a.up || 0);
export function ruleAt(plan, to, i) {
  let got = null;
  for (const r of (plan.use || {})[String(to)] || []) if ((r.from || 0) <= i && (!got || (r.from || 0) >= (got.from || 0))) got = r;
  return got && got.aid ? got.aid : null;
}
export function blocked(d, plan, to) {
  const st = stepOf(d, to);
  for (const r of (plan.use || {})[String(to)] || []) {
    if (!r.aid) continue;
    const a = d.aids[r.aid];
    if (!a) return "없는 선택 재료입니다";
    if (a.cap !== null && a.cap !== undefined && to - 1 > a.cap) return `${a.name}: 현재 +${to - 1} 장비에는 쓸 수 없습니다(현재 +${a.cap}까지)`;
    const up = upOf(a, to);
    if (!num(up) || up < 0 || up > 100) return `${a.name}: 보정은 0~100%p 숫자여야 합니다`;
    if (st && a.mode === "swap") {
      const sw = a.swap || {};
      if (!sw.item || !num(sw.qty) || sw.qty <= 0) return `${a.name}: 대체할 기본 재료와 수량을 입력해야 합니다`;
      if (sw.qty > (st.cost[sw.item] || 0)) return `${a.name}: 대체 수량이 +${to} 1회 비용보다 많습니다`;
    }
  }
  return st ? null : `+${to} 강화 단계의 자료가 없습니다`;
}
export function priceOf(d, item) { const p = (d.prices || {})[item] || {}; return num(p.v) ? [p.v, p.kind || "eval"] : [null, null]; }
const aidByItem = (d, item) => Object.keys(d.aids).find((k) => d.aids[k].item === item) || null;
export function getOne(d, key, seen = []) {
  const a = d.aids[key], out = { items: {}, buy: 0, eval: 0, missing: [] };
  if (a.get !== "make") {
    const p = a.price || {};
    if (num(p.v)) out[p.kind === "buy" ? "buy" : "eval"] += p.v; else out.missing.push(a.item);
    return out;
  }
  if (!a.make || !Object.keys(a.make).length) { out.missing.push(a.item); return out; }
  for (const [it, n] of Object.entries(a.make)) {
    const sub = aidByItem(d, it);
    if (sub && sub !== key && !seen.includes(sub)) {
      const g = getOne(d, sub, [...seen, key]);
      addTo(out.items, { [it]: n }); addTo(out.items, g.items, n);
      out.buy += g.buy * n; out.eval += g.eval * n; out.missing = uniq([...out.missing, ...g.missing]);
      continue;
    }
    addTo(out.items, { [it]: n });
    const [v, kind] = priceOf(d, it);
    if (v === null) out.missing = uniq([...out.missing, it]); else out[kind] += v * n;
  }
  return out;
}
export function receipt(d, plan, to, i, used = {}) {
  const st = stepOf(d, to), base = rateAt(st, i), key = base < 100 ? ruleAt(plan, to, i) : null, a = key ? d.aids[key] : null, up = a ? upOf(a, to) : 0;
  const pay = { ...st.cost }, make = {}, m = { base: 0, acq: 0, buy: 0, eval: 0, miss: [], miss_aid: [] };
  let off = {}, use = {}, own = 0, got = 0;
  if (a) {
    const n = a.per || 1;
    if (a.mode === "swap") { off = { [a.swap.item]: a.swap.qty }; pay[a.swap.item] -= a.swap.qty; }
    use = { [a.item]: n };
    own = Math.min(n, Math.max(0, (a.have || 0) - (used[key] || 0))); got = n - own;
    if (got) { const g = getOne(d, key); addTo(make, g.items, got); m.miss_aid = g.missing; m.buy += g.buy * got; m.eval += g.eval * got; m.acq = (g.buy + g.eval) * got; }
  }
  for (const [it, n] of Object.entries(pay)) {
    if (!n) continue;
    const [v, kind] = priceOf(d, it);
    if (v === null) m.miss.push(it); else { m[kind] += v * n; m.base += v * n; }
  }
  return { aid: key, base_rate: base, up, rate: Math.min(100, base + up), base: { ...st.cost }, off, pay: Object.fromEntries(Object.entries(pay).filter(([, v]) => v)), use, make, own, got, money: m };
}
function lossOf(d, st) {
  const lo = st.loss || {}, miss = [];
  let money = 0;
  for (const [it, n] of Object.entries(lo.items || {})) { const [v] = priceOf(d, it); if (v === null) miss.push(it); else money += v * n; }
  if (lo.gear) { const g = (d.gear || {}).value; if (num(g)) money += g * lo.gear / 100; else miss.push("장비 가치"); }
  return [lo.items || {}, money, miss];
}
export function quant(dist, q) { let c = 0; for (const [v, p] of dist) { c += p; if (c >= q - EPS) return v; } return dist.length ? dist[dist.length - 1][0] : null; }
const distOf = (states, f) => { const m = new Map(); for (const s of states.values()) m.set(s[f], (m.get(s[f]) || 0) + s.p); return [...m].sort((a, b) => a[0] - b[0]); };
const blank = () => ({ tries: 0, qty: {}, make: {}, loss: {}, aid: {}, own: {}, got: {}, m_base: 0, m_acq: {}, m_loss: 0, buy: 0, eval: 0, miss: [], miss_aid: {} });
const put = (map, used, cost, n, p) => { const k = `${Object.values(used).join(",")}|${cost}|${n}`, s = map.get(k); if (s) s.p += p; else map.set(k, { used, cost, n, p }); };
const mass = (map) => { let t = 0; for (const s of map.values()) t += s.p; return t; };
function walk(d, plan, tos) {
  let states = new Map(), tot = blank(), per = {}, rows = {};
  put(states, Object.fromEntries(Object.keys(d.aids).map((k) => [k, 0])), 0, 0, 1);
  for (const to of tos) {
    const st = stepOf(d, to), acc = blank(), [lItems, lMoney, lMiss] = lossOf(d, st), out = new Map(), tab = [];
    let cur = states, i = 0;
    while (cur.size && i < MAX_TRIES) {
      const reach = mass(cur), nxt = new Map();
      let spent = 0, first = null;
      for (const s of cur.values()) {
        const r = receipt(d, plan, to, i, s.used), p = r.rate / 100, m = r.money;
        first = first || r;
        acc.tries += s.p; addTo(acc.qty, r.pay, s.p); addTo(acc.make, r.make, s.p);
        acc.m_base += m.base * s.p; acc.buy += m.buy * s.p; acc.eval += m.eval * s.p; acc.miss = uniq([...acc.miss, ...m.miss]);
        let used = s.used;
        if (r.aid) {
          const q = sum(r.use);
          for (const [f, v] of [["aid", q], ["own", r.own], ["got", r.got], ["m_acq", m.acq]]) acc[f][r.aid] = (acc[f][r.aid] || 0) + v * s.p;
          if (m.miss_aid.length) acc.miss_aid[r.aid] = m.miss_aid;
          used = { ...used, [r.aid]: used[r.aid] + q };
        }
        const c1 = r6(s.cost + m.base + m.acq);
        spent += c1 * s.p;
        if (p > 0) put(out, used, c1, s.n + 1, s.p * p);
        if (p < 1) { const f = s.p * (1 - p); addTo(acc.loss, lItems, f); acc.m_loss += lMoney * f; acc.miss = uniq([...acc.miss, ...lMiss]); put(nxt, used, r6(c1 + lMoney), s.n + 1, f); }
      }
      tab.push({ n: i + 1, reach, base: first.base_rate, up: first.aid ? first.up : 0, rate: first.rate, aid: first.aid, cum: 1 - mass(nxt), spent: spent / reach });
      cur = nxt; i += 1;
      if (mass(cur) < 1e-10) break;
    }
    states = out; per[to] = acc; rows[to] = tab;
    for (const f of ["tries", "m_base", "m_loss", "buy", "eval"]) tot[f] += acc[f];
    for (const f of ["qty", "make", "loss", "aid", "own", "got", "m_acq"]) addTo(tot[f], acc[f]);
    tot.miss = uniq([...tot.miss, ...acc.miss]); Object.assign(tot.miss_aid, acc.miss_aid);
  }
  return [states, tot, per, rows];
}
export function solve(d, plan, tos) {
  for (const to of tos) { const why = blocked(d, plan, to); if (why) return { error: why }; }
  const [states, e, per, rows] = walk(d, plan, tos), t = distOf(states, "n"), missing = uniq([...e.miss, ...Object.values(e.miss_aid).flat()]);
  const out = { tries: e.tries, p50: quant(t, 0.5), p90: quant(t, 0.9), p95: quant(t, 0.95), qty: e.qty, make: e.make, loss: e.loss, aid: e.aid, own: e.own, got: e.got, missing, money: null };
  if (!missing.length) { const c = distOf(states, "cost"); out.money = { mean: e.m_base + sum(e.m_acq) + e.m_loss, buy: e.buy, eval: e.eval, loss: e.m_loss, acq: { ...e.m_acq }, p50: quant(c, 0.5), p90: quant(c, 0.9), p95: quant(c, 0.95), dist: c }; }
  out._e = e;
  out.steps = Object.fromEntries(tos.map((to) => [String(to), { tries: per[to].tries, aid: per[to].aid, qty: per[to].qty, make: per[to].make, mean: missing.length ? null : per[to].m_base + sum(per[to].m_acq) + per[to].m_loss }]));
  if (tos.length === 1) { const r = rows[tos[0]], last = r[r.length - 1]; out.rows = r; [out.sure, out.sure_n] = last.rate >= 100 ? [last.reach, r.length] : [null, null]; }
  return out;
}
export const within = (res, n) => (n >= 1 ? res.rows[Math.min(n, res.rows.length) - 1].cum : 0);
export function breakeven(pr, rr, key) {
  if (pr.error || rr.error) return { v: null, why: "계산할 수 없는 안입니다" };
  const p = pr._e, r = rr._e, q = p.got[key] || 0;
  if (q <= EPS) return { v: null, why: "새로 구하는 수량이 0이라 해당 없음" };
  const miss = uniq([...p.miss, ...r.miss, ...Object.values(r.miss_aid).flat(), ...Object.entries(p.miss_aid).filter(([k]) => k !== key).flatMap(([, v]) => v)]);
  if (miss.length) return { v: null, why: "단가 미입력", missing: miss };
  const ref = r.m_base + r.m_loss + sum(r.m_acq), rest = p.m_base + p.m_loss + Object.entries(p.m_acq).reduce((t, [k, v]) => t + (k === key ? 0 : v), 0);
  return { v: (ref - rest) / q, why: null };
}
export function perTry(pr, rr, key) { if (pr.error || rr.error) return null; const q = pr.aid[key] || 0; return q > EPS ? (rr.tries - pr.tries) / q : null; }
export function metric(res, c) {
  if (res.error) return null;
  if (c.metric === "within") return res.rows ? within(res, Math.trunc(c.tries || 1)) * 100 : null;
  if (c.metric === "sure") return res.sure === null || res.sure === undefined ? null : res.sure * 100;
  if (c.metric === "p90" || c.metric === "p95") return res[c.metric];
  return res.money ? res.money[{ mean_cost: "mean", p90_cost: "p90", p95_cost: "p95" }[c.metric]] : null;
}
export function meets(res, c) {
  if (!c || !METRICS[c.metric] || !num(c.value)) return null;
  const v = metric(res, c);
  return v === null ? null : c.metric === "within" ? v >= c.value - 1e-9 : v <= c.value + 1e-9;
}
export function sweep(d, to, key) {
  const a = d.aids[key], mine = upOf(a, to), ref = solve(d, { use: {} }, [to]), plan = { use: { [to]: [{ aid: key, from: 0 }] } }, out = [];
  for (const up of uniq([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, mine]).sort((x, y) => x - y)) {
    const r = solve({ ...d, aids: { ...d.aids, [key]: { ...a, up, ups: {} } } }, plan, [to]);
    if (r.error) return { error: r.error };
    out.push({ up, mine: up === mine, sure: r.sure, tries: r.tries, p90: r.p90, p95: r.p95, cum: r.rows.map((x) => x.cum), aid: r.aid[key] || 0, per_try: perTry(r, ref, key), payable: breakeven(r, ref, key).v, money: r.money ? Object.fromEntries(Object.entries(r.money).filter(([k]) => k !== "dist")) : null });
  }
  return { rows: out };
}
function rng(seed) { let s = seed >>> 0; return () => { s = (s + 0x6D2B79F5) >>> 0; let t = Math.imul(s ^ (s >>> 15), 1 | s); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
export function sample(d, plan, tos, n = 1000, seed = 1) {
  for (const to of tos) { const why = blocked(d, plan, to); if (why) return { error: why }; }
  const rnd = rng(seed), keys = Object.keys(d.aids), tries = [], costs = [], memo = new Map();
  let known = true;
  for (let x = 0; x < n; x++) {
    const used = Object.fromEntries(keys.map((k) => [k, 0]));
    let c = 0, t = 0;
    for (const to of tos) {
      const st = stepOf(d, to), lm = lossOf(d, st);
      for (let i = 0; ;) {
        const mk = `${to}|${Math.min(i, st.rates.length + 50)}|${Object.values(used)}`;
        let r = memo.get(mk);
        if (!r) memo.set(mk, r = receipt(d, plan, to, i, used));
        const m = r.money;
        known = known && !(m.miss.length || m.miss_aid.length || lm[2].length);
        c += m.base + m.acq; t += 1; i += 1;
        if (r.aid) used[r.aid] += sum(r.use);
        if (rnd() < r.rate / 100 || i >= MAX_TRIES) break;
        c += lm[1];
      }
    }
    tries.push(t); costs.push(r6(c));
  }
  tries.sort((a, b) => a - b); costs.sort((a, b) => a - b);
  const q = (v, p) => v[Math.max(0, Math.ceil(p * n - 1e-9) - 1)], mean = (v) => v.reduce((a, b) => a + b, 0) / n;
  return { n, seed, tries: mean(tries), p90: q(tries, 0.9), p95: q(tries, 0.95), money: known ? { mean: mean(costs), p90: q(costs, 0.9), p95: q(costs, 0.95) } : null };
}
export const tosOf = (d) => Array.from({ length: d.to - d.from }, (_, i) => d.from + 1 + i);
export function receipts(d, plan, to) {
  const used = Object.fromEntries(Object.keys(d.aids).map((k) => [k, 0]));
  return stepOf(d, to).rates.map((_, i) => { const r = receipt(d, plan, to, i, { ...used }); if (r.aid) used[r.aid] += sum(r.use); return r; });
}
export function afford(d, plan, to, budget) {
  const have = Object.fromEntries(Object.entries(budget || {}).filter(([, v]) => num(v)));
  if (!Object.keys(have).length) return null;
  const left = { ...have }, free = [], used = Object.fromEntries(Object.keys(d.aids).map((k) => [k, 0])), [lost] = lossOf(d, stepOf(d, to));
  let n = 0, alive = 1, short = [];
  while (n < MAX_TRIES && alive > EPS) {
    const r = receipt(d, plan, to, n, used), want = {};
    addTo(want, r.pay); addTo(want, r.make); if (n) addTo(want, lost);
    for (const [k, a] of Object.entries(d.aids)) if (a.item in want && k !== r.aid) delete want[a.item];
    if (r.aid && d.aids[r.aid].get !== "make" && r.got) want[d.aids[r.aid].item] = r.got;
    for (const c of Object.keys(want)) if (!(c in have) && !free.includes(c)) free.push(c);
    short = Object.keys(want).filter((c) => c in left && left[c] < want[c] - 1e-9);
    if (short.length) break;
    for (const c of Object.keys(want)) if (c in left) left[c] -= want[c];
    if (r.aid) used[r.aid] += sum(r.use);
    alive *= 1 - r.rate / 100; n += 1;
  }
  return { tries: n, p: 1 - alive, short, free };
}
const clean = ({ _e, ...r }) => r;
export function evaluate(d) {
  check(d);
  const tos = tosOf(d), f = d.focus, c = d.crit, one = {}, path = {}, out = { calc: CALC, plans: {}, sweep: {}, unit: {} };
  for (const p of d.plans) { one[p.id] = Object.fromEntries(tos.map((to) => [to, solve(d, p, [to])])); path[p.id] = solve(d, p, tos); }
  for (const k of Object.keys(d.aids)) { const g = getOne(d, k); out.unit[k] = { items: g.items, missing: g.missing, v: g.missing.length ? null : g.buy + g.eval, buy: g.buy, eval: g.eval }; out.sweep[k] = sweep(d, f, k); }
  for (const p of d.plans) {
    const me = one[p.id][f], mp = path[p.id], be = {};
    for (const r of d.plans) if (r.id !== p.id) be[r.id] = Object.fromEntries(Object.keys(d.aids).filter((k) => !me.error && (me.aid[k] || (!mp.error && mp.aid[k]))).map((k) => [k, { step: breakeven(me, one[r.id][f], k), path: breakeven(mp, path[r.id], k), per_try: perTry(me, one[r.id][f], k) }]));
    const scope = c && c.scope === "path" ? mp : me;
    out.plans[p.id] = { steps: Object.fromEntries(tos.map((to) => [String(to), clean(one[p.id][to])])), path: clean(mp), be, meets: meets(scope, c), metric: c && METRICS[c.metric] ? metric(scope, c) : null, key: pathKey(d, p) };
    if (!me.error) Object.assign(out.plans[p.id], { receipts: receipts(d, p, f), afford: afford(d, p, f, d.budget), mc: sample(d, p, [f], MC, d.seed || 1) });
  }
  const v = d.plans.map((p) => out.plans[p.id].meets);
  out.none_meets = v.length > 0 && v.every((x) => x === false);
  return out;
}
export function check(d) {
  const bad = (t) => { throw new Error(t); }, int = Number.isInteger, obj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
  if (!obj(d)) bad("설계 문서가 아닙니다");
  if (!Array.isArray(d.steps) || !obj(d.aids) || !Array.isArray(d.plans) || !obj(d.gear)) bad("설계 문서에 빠진 부분이 있습니다");
  if (!int(d.from) || !int(d.to) || d.from < 0 || d.from >= d.to || d.to > 40 || d.to - d.from > 12) bad("시작·목표 강화는 0~40, 목표는 시작보다 1~12단계 위여야 합니다");
  if (!d.plans.length || d.plans.length > 12 || Object.keys(d.aids).length > 4) bad("비교안은 1~12개, 선택 재료는 4개까지입니다");
  for (const s of d.steps) {
    const r = s.rates, lo = s.loss || {}, g = lo.gear || 0;
    if (!Array.isArray(r) || !r.length || r.length > 40 || !r.every((x) => num(x) && x >= 0 && x <= 100) || r[r.length - 1] <= 0) bad(`+${s.to}: 확률은 0~100 숫자 1~40개이고 마지막은 0보다 커야 합니다`);
    for (const q of [s.cost, lo.items || {}]) if (!obj(q) || !Object.values(q).every((x) => num(x) && x >= 0)) bad(`+${s.to}: 비용은 0 이상의 숫자여야 합니다`);
    if (!num(g) || g < 0 || g > 100) bad(`+${s.to}: 실패 때 잃는 장비 가치는 0~100%여야 합니다`);
  }
  if (new Set(d.steps.map((s) => s.to)).size !== d.steps.length) bad("같은 단계가 두 번 있습니다");
  for (const a of Object.values(d.aids)) {
    if (!obj(a) || !a.name || !a.item) bad("선택 재료의 이름과 품목이 필요합니다");
    if (!["add", "swap", undefined].includes(a.mode) || !["buy", "make", undefined].includes(a.get)) bad(`${a.name}: 투입 방식·획득 경로가 올바르지 않습니다`);
    for (const [f, lo] of [["per", 1], ["have", 0]]) if (a[f] !== undefined && a[f] !== null && (!int(a[f]) || a[f] < lo || a[f] > 1e6)) bad(`${a.name}: 수량은 ${lo} 이상의 정수여야 합니다`);
    const p = (a.price || {}).v;
    if (p !== null && p !== undefined && (!num(p) || p < 0)) bad(`${a.name}: 단가는 0 이상의 숫자이거나 비워야 합니다`);
    if (!Object.values(a.make || {}).every((x) => num(x) && x > 0)) bad(`${a.name}: 제작 재료 수량은 0보다 커야 합니다`);
  }
  for (const [it, p] of Object.entries(d.prices || {})) if (p && p.v !== null && p.v !== undefined && (!num(p.v) || p.v < 0)) bad(`${it}: 단가는 0 이상의 숫자이거나 비워야 합니다`);
  if (d.plans.some((p) => !p.id) || new Set(d.plans.map((p) => p.id)).size !== d.plans.length) bad("비교안마다 다른 ID가 필요합니다");
  for (const p of d.plans) {
    if (!SHORTS[p.short || "base"]) bad(`${p.name}: 부족할 때의 행동이 올바르지 않습니다`);
    for (const rs of Object.values(p.use || {})) if (!Array.isArray(rs) || !rs.every((r) => obj(r) && int(r.from || 0) && (r.from || 0) >= 0)) bad(`${p.name}: 사용 규칙이 올바르지 않습니다`);
  }
  if (!tosOf(d).includes(d.focus)) bad("고른 단계가 강화 범위 밖입니다");
}
function stable(v) {
  if (Array.isArray(v)) return `[${v.map(stable).join(",")}]`;
  if (v !== null && typeof v === "object") return `{${Object.keys(v).sort((a, b) => (a < b ? -1 : a > b ? 1 : 0)).map((k) => `${JSON.stringify(k)}:${stable(v[k])}`).join(",")}}`;
  return JSON.stringify(v === undefined ? null : v);
}
export function pathKey(d, plan) {
  const use = {}, aids = {}, tos = tosOf(d), order = Object.keys(d.aids);
  const put = (k, to) => {
    const a = d.aids[k] || {};
    aids[k] = aids[k] || { item: a.item, ups: {}, per: a.per || 1, mode: a.mode || "add", get: a.get || "buy", make: a.get === "make" ? a.make : null, have: a.have || 0, swap: a.mode === "swap" ? a.swap : null };
    if (to) aids[k].ups[to] = upOf(a, to);
    if (a.get === "make") for (const it of Object.keys(a.make || {})) { const sub = aidByItem(d, it); if (sub && !aids[sub]) put(sub); }
  };
  for (const to of tos) {
    const rs = ((plan.use || {})[String(to)] || []).filter((r) => r.aid).map((r) => [r.from || 0, r.aid]).sort((a, b) => a[0] - b[0] || (a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));
    if (!rs.length) continue;
    use[to] = rs;
    for (const [, k] of rs) { put(k, to); if (plan.short === "lower") for (const low of order.slice(0, order.indexOf(k))) if (Object.keys(d.aids[low].make || {}).length) put(low, to); }
  }
  const steps = Object.fromEntries(tos.filter((t) => stepOf(d, t)).map((t) => [t, [stepOf(d, t).rates, stepOf(d, t).cost]]));
  return stable({ source: (d.source || {}).sha, gear: d.gear.key, steps, use, aids, short: Object.keys(use).length ? plan.short || "base" : "base" });
}
