// 제출용 웹 데모의 성장 흐름 비교(flow.html) 브라우저 시험. 첫 화면인 강화 설계는 portfolio_enhance.js가 본다. 기대 글자는 tests/test_portfolio.py가 원본 엑셀에서 따로 만들어 WANT로 넘긴다.
const fs = require("fs"), assert = require("assert"), { chromium } = require("playwright");
const SITE = process.env.BASE, BASE = `${SITE}flow.html`, W = JSON.parse(fs.readFileSync(process.env.WANT, "utf-8"));
const ok = (t) => console.log(t);

(async () => {
  const browser = await chromium.launch(), errors = [], outside = [];
  const open = async (hash, w, h, opt = {}) => {
    const ctx = await browser.newContext({ viewport: { width: w, height: h }, ...opt }), p = await ctx.newPage();
    p.on("console", (m) => ["error", "warning"].includes(m.type()) && errors.push(m.text()));
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (r) => r.url().startsWith(SITE) || outside.push(r.url()));
    await p.goto(BASE + hash);
    await p.waitForSelector("body[data-state=ready]");
    await p.evaluate(() => document.fonts.ready);
    return p;
  };
  const bars = (p, side) => p.$$eval(`.bar[data-side="${side}"]`, (e) => Object.fromEntries(e.map((x) => [x.dataset.field, [x.dataset.value, x.querySelector("strong").textContent]])));
  const text = (p, s) => p.$eval(s, (e) => e.textContent);
  const shown = (v, u) => (v === "미도달" ? "미도달" : `${Math.round(v).toLocaleString("ko-KR")}${u}`);
  const same = async (p, side, key) => { const b = await bars(p, side); assert.equal(b.p50[1], shown(W[key].p50, "분"), key); assert.equal(b.d50[1], shown(W[key].d50, "일"), key); return b; };

  // 첫 화면: 두 화면 크기에서 결론·두 비교가 스크롤 전에 다 보인다
  for (const [w, h] of [[1440, 900], [1366, 768]]) for (const hash of ["", "#stone", "#time"]) {
    const p = await open(hash, w, h);
    for (const s of ["#about", "#title", "#verdict", "#towhy", "#charts"]) { const b = await p.locator(s).boundingBox(); assert(b.y >= 0 && b.y + b.height <= h, `${w}×${h} ${hash} ${s} 아래 ${b.y + b.height}`); }
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await p.context().close();
  }
  const p = await open("", 1440, 900);
  assert.match(await text(p, "#about"), /마비노기 영웅전 KR 공개 자료 기반 개인 프로젝트 · 조건별 가상 캐릭터 1,000명 · 사전 계산 결과/);
  assert.equal((await text(p, "#title")).trim(), "레이드를 빨리 끝내면 무기 +15도 빨라질까?");
  assert.equal(await text(p, "#verdict"), "플레이 시간은 약 24시간 줄었지만, 달성일은 하루 빨라졌습니다.");
  assert.match(await text(p, "#read"), /두 중앙값을 뺀 값이고, 한 사람이 아낀 시간의 평균이 아닙니다/);
  await same(p, "기준", "a/base/120/17"); await same(p, "비교", "a/raid/120/17");
  const wd = await p.$$eval('[data-chart="p50"] .fill', (e) => e.map((x) => x.getBoundingClientRect().width));
  assert(Math.abs(wd[1] / wd[0] - W["a/raid/120/17"].p50 / W["a/base/120/17"].p50) < 0.03, "막대 길이가 0부터 값에 비례해야 한다");
  ok("[D-FIRST] 1440×900·1366×768 첫 화면");

  // 사례 전환 → 뒤로 가기 → 새로고침
  await p.click("[data-case=stone]");
  assert.equal(await text(p, "#verdict"), "중앙값은 3시간 45분 줄었지만, 느린 쪽 기준인 P90은 4,103분 그대로입니다.");
  assert.equal((await bars(p, "비교")).p90[1], shown(W["a/stone/120/17"].p90, "분"));
  assert.match(p.url(), /#stone$/);
  await p.click("[data-case=time]");
  for (const m of [60, 120, 240]) await same(p, `하루 ${m}분`, `a/base/${m}/17`);
  assert.equal(await text(p, "#verdict"), "하루 플레이를 60분에서 240분으로 4배 늘려도 달성일은 36일에서 23일로 13일 빨라지는 데 그칩니다.");
  await p.goBack(); assert.match(p.url(), /#stone$/); assert.match(await text(p, "#title"), /게브네/);
  await p.goBack(); assert.match(await text(p, "#title"), /레이드를/);
  await p.goForward(); await p.reload(); await p.waitForSelector("body[data-state=ready]");
  assert.match(await text(p, "#title"), /게브네/);
  ok("[D-CASE] 사례 전환·뒤로 가기");

  // 목표를 바꾸면 제목·차트·근거가 함께 바뀌고, 고른 재화까지 링크로 되살아난다
  await p.click("[data-case=raid]");
  await p.click('.st[data-goal="14"] > button');
  assert.equal(await p.inputValue("#goal"), "14");
  const b14 = await bars(p, "비교"); assert.equal(b14.p50[1], shown(W["a/raid/120/14"].p50, "분"));
  assert.equal(await p.$eval('.st[data-goal="14"] > button', (e) => e.getAttribute("aria-expanded")), "true");
  await p.click('[data-item="여정의 인장"]');
  const url = p.url();
  await p.reload(); await p.waitForSelector("body[data-state=ready]");
  assert.equal(p.url(), url);
  assert.equal(await p.inputValue("#goal"), "14");
  assert.equal(await p.getAttribute('[data-item="여정의 인장"]', "aria-pressed"), "true");
  const q = await open(url.slice(url.indexOf("#")), 1366, 768); assert.equal(await q.inputValue("#goal"), "14"); await q.context().close();
  await p.click("#reset"); assert.match(p.url(), /#raid$/); assert.equal(await p.inputValue("#goal"), "17");
  ok("[D-RELOAD] 목표·재화 링크 복원·초기화");

  // 재화 상세: 실제 평균과 규칙 최대를 나누고, 집계하지 않은 조건은 기준안이라고 밝힌다
  assert.equal(await text(p, "#flowof"), "기준안 120분의 수급 구조");
  assert.match(await text(p, "#flowbasis"), /「레이드 시간 단축」의 실제 거래는 집계하지 않았으므로 기준안의 수량으로 설명합니다/);
  assert.equal(await text(p, '[data-total="in"]'), "167.1개"); assert.equal(await text(p, '[data-total="out"]'), "164개");
  assert.match(await text(p, "#detail"), /실제로 받은 양110\.8개.*규칙으로 얻을 수 있는 최대한 주 20개/);
  assert((await p.$$('#detail a[href^="https://heroes.nexon.com/"]')).length > 0);
  await p.click('.nd:has-text("115레벨 무기 +15")'); assert.match(await text(p, "#detail"), /성공 확률/);
  assert.equal(await p.$('[data-deal="comp"]'), null);
  await p.click("[data-case=stone]"); await p.click('[data-deal="comp"]'); assert.equal(await text(p, '[data-total="in"]'), "159.7개"); assert.match(await text(p, "#flowof"), /게브네의 강화석 사용/);
  await p.fill("#find", "AP"); await p.press("#find", "Enter"); assert.match(await text(p, "#flow"), /집계하지 않은 재화/); assert.equal(await p.$("[data-total]"), null);
  assert.deepEqual(await p.$$eval(".day .dayrow", (e) => e.map((x) => x.dataset.session)), ["120"]);
  ok("[D-ITEM] 재화 상세·미집계 표시");

  // 직접 고르기: 결과가 없는 조합은 바꾸지 않고 가능한 비교를 안내한다
  await p.click("[data-case=raid]"); await p.click("#free > summary"); await p.click('[data-key="min-60"]');
  assert.match(await text(p, "#freenote"), /하루 60분으로 계산한 결과가 없습니다/); assert.match(p.url(), /#raid$/);
  await p.click('#freenote button:has-text("하루 플레이 시간끼리 비교")'); assert.match(p.url(), /#time$/);
  await p.click('[data-key="route-c"]'); await same(p, "하루 60분", "c/base/60/8");
  await p.click('[data-key="by-condition"]'); await p.click('[data-key="comp-core"]');
  assert.match(await text(p, '[data-key="comp-core"]'), /가정/); assert.match(await text(p, "#changed"), /가정/);
  ok("[D-FREE] 직접 고르기·없는 조합 안내");

  // 전 조합 순회: 원본의 모든 행이 화면 표에 정확히 한 번씩 나온다(시간 비교 + 기준 대 나머지 조건)
  const demo = await (await p.request.get(SITE + "data/demo.json")).json(), seen = new Set(); let states = 0;
  await p.evaluate(() => { location.hash = "#raid"; }); await p.click('[data-view="table"]');
  const walk = async (hash, keyOf, sides, goals) => {
    await p.evaluate((h) => { location.hash = h; }, hash); await p.waitForFunction((h) => location.hash === h && document.querySelector("#controls"), hash);
    await p.waitForTimeout(20); states++;
    assert.equal(await p.isHidden("#notice"), true, hash);
    const got = await p.$$eval("#stages .full tbody", (tb) => tb.map((b) => ({ no: b.dataset.goal, rows: [...b.rows].map((r, i) => { const c = [...r.children].map((x) => x.textContent); return i ? { who: c[0], v: c.slice(1) } : { who: c[1], plan: c[2], v: c.slice(3) }; }) })));
    assert.deepEqual(got.map((g) => +g.no).sort((a, b) => a - b), goals.map((g) => g.no), hash);
    for (const g of got) sides.forEach((s, i) => { const k = keyOf(s, g.no); assert(W[k], k); assert.deepEqual(g.rows[i].v, W[k].cells, k); if (!i) assert.equal(g.rows[0].plan, W[k].plan); seen.add(k); });
    const body = await p.evaluate(() => document.body.innerText);
    assert.doesNotMatch(body, /NaN|undefined|Infinity|\[object|null/, hash);
    assert.doesNotMatch(body, /\b(N01|M0[12]|L01|V[12]|U[1-8])\b/, hash);
    for (const x of body.matchAll(/([\d,.]+)%/g)) assert(parseFloat(x[1].replace(/,/g, "")) <= 100 || /증가/.test(body), `${hash} ${x[0]}`);
  };
  for (const r of demo.routes) {
    for (const c of r.conds) {
      if (c.minutes.length > 1) await walk(`#route=${r.id}&by=time&base=${c.id}&goal=1`, (m, no) => `${r.id}/${c.id}/${m}/${no}`, c.minutes, r.goals);
      for (const m of c.minutes) if (!c.base && r.conds[0].minutes.includes(m)) await walk(`#route=${r.id}&by=condition&minutes=${m}&base=base&comp=${c.id}&goal=1`, (s, no) => `${r.id}/${s}/${m}/${no}`, ["base", c.id], r.goals);
    }
  }
  assert.deepEqual(Object.keys(W).filter((k) => !seen.has(k)), [], "화면에 나오지 않은 행");
  // 대표 목표만이 아니라 모든 목표에서 위쪽 막대도 같은 값이다
  let n = 0;
  for (const r of demo.routes) for (const g of r.goals) {
    const s = `#route=${r.id}&by=time&base=base&goal=${g.no}`;
    await p.evaluate((h) => { location.hash = h; }, s); await p.waitForTimeout(15);
    for (const m of r.conds[0].minutes) { await same(p, `하루 ${m}분`, `${r.id}/base/${m}/${g.no}`); n++; }
  }
  ok(`[D-ALL] 조합 ${new Set([...seen].map((k) => k.split("/").slice(0, 3).join("/"))).size}개 · 행 ${seen.size}개 · 비교 화면 ${states}개 · 막대 ${n}쌍`);

  // 잘못된 링크
  for (const bad of ["#zzz", "#route=a&by=condition&minutes=60&base=base&comp=raid&goal=17", "#route=c&by=time&base=base&goal=99", "#raid&item=%E0%A4%A", "#route=b&by=condition&minutes=120&base=base&comp=base&goal=1", "#raid&deal=comp", "#raid&item=<img>"]) {
    const e = await open(bad, 1366, 768);
    assert.match(await text(e, "#notice"), /찾을 수 없어 기본 사례를 열었습니다/, bad); assert.match(e.url(), /#raid$/, bad); assert.equal(await e.isVisible("#notice"), true);
    await same(e, "비교", "a/raid/120/17"); await e.context().close();
  }
  ok("[D-LINK] 잘못된 링크 안내");

  // 키보드와 링크 복사
  const k = await open("", 1366, 768, { permissions: ["clipboard-read", "clipboard-write"] });
  await k.keyboard.press("Tab"); assert.equal(await k.evaluate(() => document.activeElement.className), "skip");
  await k.keyboard.press("Tab"); await k.keyboard.press("Tab"); await k.keyboard.press("Enter"); assert.match(k.url(), /#stone$/);
  assert.equal(await k.evaluate(() => document.activeElement.dataset.case), "stone", "사례를 고른 뒤에도 초점이 남는다");
  for (const [sel, read] of [['.st[data-goal="14"] > button', () => document.activeElement.parentElement.dataset.goal], ['[data-item="골드"]', () => document.activeElement.dataset.item], ['[data-node="out:left"]', () => document.activeElement.dataset.node], ['[data-view="table"]', () => document.activeElement.dataset.view]]) {
    await k.focus(sel); const was = await k.evaluate(read); await k.keyboard.press("Enter"); assert.equal(await k.evaluate(read), was, sel);
  }
  await k.click("[data-case=stone]"); await k.click("#copy"); assert.equal(await k.evaluate(() => navigator.clipboard.readText()), BASE + "#stone");
  await k.focus("#towhy"); await k.keyboard.press("Enter"); await k.waitForTimeout(900); assert.equal(await k.evaluate(() => document.activeElement.id), "why");
  const names = await k.$$eval("button, select, input, a", (e) => e.filter((x) => !(x.textContent.trim() || x.getAttribute("aria-label") || x.labels?.length)).length); assert.equal(names, 0);
  ok("[D-KEY] 키보드·링크 복사");

  // 390px: 가로로 넘치지 않고, 두 차트가 위아래로 놓이고, 누르는 크기가 44px 이상이다
  const m = await open("", 390, 844, { hasTouch: true, isMobile: true });
  const over = () => m.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  assert((await over()) <= 0);
  const ch = await m.$$eval(".chart", (e) => e.map((x) => x.getBoundingClientRect().toJSON())); assert(ch[1].top >= ch[0].bottom && ch[0].width > 330);
  await m.tap("[data-case=time]"); await m.tap('.st[data-goal="14"] > button'); await same(m, "하루 240분", "a/base/240/14"); await m.tap('[data-item="골드"]'); assert((await over()) <= 0);
  await m.tap('[data-view="table"]'); assert((await over()) <= 0); assert(await m.$eval("#stages .scroll", (e) => e.scrollWidth > e.clientWidth), "표는 줄이지 않고 옆으로 민다");
  await m.tap("#free > summary"); assert((await over()) <= 0);
  const small = await m.$$eval("button, select, summary, input[type=search]", (e) => e.filter((x) => x.offsetParent && x.getBoundingClientRect().height < 43.5).map((x) => x.outerHTML.slice(0, 90))); assert.deepEqual(small, []);
  const tiny = await m.evaluate(() => [...document.querySelectorAll("body *")].filter((e) => e.children.length === 0 && e.textContent.trim() && e.offsetParent && parseFloat(getComputedStyle(e).fontSize) < 13).map((e) => e.textContent)); assert.deepEqual(tiny, []);
  ok("[D-390] 390px");
  assert.deepEqual(errors, []); assert.deepEqual(outside, [], "바깥으로 나간 요청");

  // 자료를 못 읽으면 숫자 대신 안내가 나온다
  const c = await browser.newContext(), f = await c.newPage();
  await f.route("**/data/demo.json", (r) => r.abort()); await f.goto(BASE); await f.waitForSelector("body[data-state=error]");
  assert.match(await text(f, "#notice"), /불러오지 못했습니다/); assert.equal(await f.$$eval(".bar", (e) => e.length), 0);
  await f.unroute("**/data/demo.json"); await f.click("#notice button"); await f.waitForSelector("body[data-state=ready]"); await same(f, "비교", "a/raid/120/17");
  ok("[D-FAIL] 자료를 못 읽을 때 안내·다시 불러오기");
  await browser.close();
  console.log("PORTFOLIO OK");
})().catch((e) => {
  // 원격 기록에는 첫 줄만 남으므로 어디서 무엇이 달랐는지 한 줄에 적는다
  const at = (String(e.stack).match(/portfolio\.js:\d+/g) || []).join(" < "), v = (x) => (JSON.stringify(x) || String(x)).slice(0, 400);
  console.log(`FAIL 시험이 멈춤 — ${at} · ${String(e.message).split("\n")[0]} · 실제 ${v(e.actual)} · 기대 ${v(e.expected)}`); process.exit(1);
});
