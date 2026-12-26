// 웹 데모의 강화 설계(첫 화면). 공통 동선은 enhance_steps.js로 본편과 같은 사례를 본다. 여기서는 하위 경로·새로고침·조건 공유·브라우저 저장·판 충돌·미리 돌린 결과·옛 주소·자료 실패·휴대폰을 본다.
"use strict";
const { chromium } = require("playwright"), fs = require("fs"), path = require("path"), steps = require("./enhance_steps.js");
const BASE = process.env.BASE, PATHS = JSON.parse(fs.readFileSync(process.env.PATHS, "utf-8")), OUT = process.env.OUT || "";
let failed = 0;
const check = (ok, name, detail = "") => { if (!ok) failed += 1; console.log(`${ok ? "ok  " : "FAIL"} ${name}${detail ? ` — ${detail}` : ""}`); };

(async () => {
  const b = await chromium.launch(), errors = [], outside = []; let answer = "";
  const ctx = await b.newContext({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: OUT ? 2 : 1, permissions: ["clipboard-read", "clipboard-write"] });
  const open = async (hash = "", c = ctx) => {
    const p = await c.newPage();
    p.on("console", (m) => m.type() === "error" && errors.push(m.text())); p.on("pageerror", (e) => errors.push(e.message)); p.on("request", (r) => r.url().startsWith(BASE) || outside.push(r.url()));
    p.on("dialog", (d) => (d.type() === "prompt" ? d.accept(answer) : d.accept()));
    await p.goto(BASE + hash); await p.waitForSelector("#design[data-state=ready]"); await p.evaluate(() => document.fonts.ready); return p;
  };
  const shot = async (n, p) => { if (OUT) await p.screenshot({ path: path.join(OUT, `web_${n}.png`) }); };
  const p = await open(), { settle, open: pick, row, K } = await steps(p, check, { shot: (n) => shot(n, p) });

  // 미리 돌린 1,000명 결과: 처음 놓이는 안에만 붙고, 화면의 수는 결과 파일의 수와 같다
  const r1 = PATHS.docs[PATHS.runs[0].run], ko = (v, d = 1) => v.toLocaleString("ko-KR", { maximumFractionDigits: Math.abs(v) >= 1000 ? 0 : d });
  for (const x of r1.plans) {
    await settle(() => p.click(K(`pickp:${x.id}`))); await p.waitForSelector("#e-path[data-path=ok]");
    const got = await p.$$eval("#e-path [data-stage]", (rs) => rs.map((r) => [r.dataset.stage, r.children[2].textContent, r.children[4].textContent])), want = x.use.stages.map((s) => [String(s.stage), ko(s.tries, 2), ko(s.used, 2)]);
    const g = x.goals.filter((q) => q.gear).pop(), line = await p.$$eval("#e-path table", (ts) => [...ts[1].querySelectorAll("tbody tr")].pop().textContent), min = (v) => (v === null || v === undefined ? "미도달" : `${ko(v, 0)}분`);
    check(JSON.stringify(got) === JSON.stringify(want) && line.includes(min(g.p95)) && (await p.textContent(".e-cond")).includes("1,000명"), `[E53-WEB-PATH] ${x.name}: 실제 시도·투입·P95`, `${JSON.stringify(got)} ${min(g.p95)}`);
  }
  await settle(() => p.click('[data-k^="person:"] >> nth=1')); await p.waitForSelector(".e-led li"); check((await p.textContent("#e-path")).includes("원장 검산 맞음"), "[E53-WEB-PATH] 표본 한 명의 원장");
  await p.locator("#e-ledger").scrollIntoViewIfNeeded(); await shot("path", p);
  await settle(() => p.click(K("up-:high")));
  check((await p.textContent("#e-path")).includes("단계 계산 완료 / 성장 경로 미실행"), "[E53-WEB-PATH] 값을 바꾸면 경로 결과를 떼고 미실행으로 적음");

  // 새로고침 · 조건 공유(다른 사람의 브라우저)
  const want = await row("p1"); await p.reload(); await p.waitForSelector("#design[data-state=ready]");
  check(JSON.stringify(await row("p1")) === JSON.stringify(want), "[E53-WEB-SHARE] 새로고침해도 같은 조건");
  await settle(() => p.click(K("share"))); const url = await p.evaluate(() => navigator.clipboard.readText());
  const other = await b.newContext({ viewport: { width: 1366, height: 768 } }), q = await open(url.slice(BASE.length), other);
  check(url.startsWith(`${BASE}#d=`) && JSON.stringify(await row("p1")) === JSON.stringify(await q.$eval('[data-cmp="p1"]', (r) => Object.fromEntries([...r.querySelectorAll("td")].map((d) => [d.dataset.l, d.textContent])))), "[E53-WEB-SHARE] 복사한 주소로 같은 조건", `${url.length}자`);
  await other.close();
  const bad = await open(`#d=${Buffer.from(JSON.stringify(["d", [[["aids", '"><img src=x onerror=alert(1)>'], { name: "x" }]]])).toString("base64url")}`);
  check((await bad.textContent(".e-msg")).includes("읽지 못해") && (await bad.$(".enh img")) === null && (await bad.inputValue(K("up:high"))) === "6", "[E53-WEB-SHARE] 망가진 주소는 처음 값으로 열고 알림"); await bad.close();

  // 이 브라우저에 저장 · 다시 열기 · 다른 탭이 먼저 저장
  answer = "마지막 단계 보정안"; await settle(async () => { await p.fill(K("memo"), "위험 구간만 산다"); await p.press(K("memo"), "Tab"); }); await settle(() => p.click(K("save")));
  const t = await open(""); const id = await t.$eval(K("open"), (s) => [...s.options].find((o) => o.textContent.startsWith("마지막 단계 보정안")).value);
  await t.selectOption(K("open"), id); await t.waitForTimeout(500);
  check((await t.inputValue(K("memo"))) === "위험 구간만 산다" && (await t.inputValue(K("up:high"))) === "5" && (await t.textContent(".e-src")).includes("1판"), "[E53-WEB-SAVE] 새 탭에서 연 저장본");
  await t.click(K("up-:high")); await t.waitForTimeout(400); await t.click(K("save")); await t.waitForTimeout(300); await t.close();
  await settle(() => p.click(K("up+:high"))); await settle(() => p.click(K("save")));
  check((await p.textContent(".e-err")).includes("2판으로 바뀌었습니다") && (await p.inputValue(K("up:high"))) === "6", "[E53-WEB-SAVE] 늦은 저장은 거절 · 입력은 남음");

  // 옛 주소 · 자료 실패
  for (const h of ["#raid", "#stone", "#time", "#route=c&by=time&base=base&goal=8"]) { const o = await ctx.newPage(); await o.goto(BASE + h); await o.waitForSelector("body[data-state=ready] #verdict:not(:empty)"); check(o.url() === `${BASE}flow.html${h}`, `[E53-WEB-OLD] ${h}`, o.url().slice(BASE.length)); await o.close(); }
  const f = await ctx.newPage(); await f.route("**/data/path.json", (r) => r.abort()); await f.goto(BASE); await f.waitForSelector("#design[data-state=ready]");
  check((await f.textContent(".e-msg")).includes("읽지 못했습니다") && (await f.getAttribute("#e-path", "data-path")) === "none" && (await f.$(".e-cmp")) !== null, "[E53-WEB-FAIL] 경로 자료가 없으면 알리고 단계 계산은 됨");
  await f.route("**/data/enhance.json", (r) => r.abort()); await f.goto("about:blank"); await f.goto(BASE); await f.waitForSelector("body[data-state=error]"); check((await f.textContent("#design")).includes("읽지 못했습니다") && (await f.$("table")) === null, "[E53-WEB-FAIL] 강화 자료가 없으면 숫자 대신 안내"); await f.close();

  // 휴대폰
  const phone = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }), m = await open("", phone);
  await m.tap(K("up-:high")); await m.waitForTimeout(500);
  const s = await m.evaluate(() => ({ over: document.documentElement.scrollWidth - innerWidth, small: [...document.querySelectorAll("button, select, input, .d-top a")].filter((e) => e.offsetParent && e.getBoundingClientRect().height < 43.5).map((e) => e.outerHTML.slice(0, 70)), tiny: [...document.querySelectorAll("body *")].filter((e) => e.children.length === 0 && e.textContent.trim() && e.offsetParent && parseFloat(getComputedStyle(e).fontSize) < 13).map((e) => e.textContent.slice(0, 20)), five: document.querySelector('[data-cmp="p1"] [data-l="5회 안 성공"]').textContent }));
  check(s.over <= 0 && !s.small.length && !s.tiny.length && s.five === "89.42%", "[E53-WEB-PHONE] 390px: 넘침 · 누르는 크기 · 글자 · 같은 계산", JSON.stringify(s).slice(0, 400)); await shot("phone", m);
  const E = errors.filter((x) => !/ERR_FAILED/.test(x)); check(!E.length && !outside.length, "[E53-WEB-FIRST] 화면 오류 없음 · 바깥 요청 없음", JSON.stringify([...E, ...outside]).slice(0, 400));
  await b.close(); console.log(failed ? `실패 ${failed}건` : "PORTFOLIO ENHANCE OK"); process.exit(failed ? 1 : 0);
})().catch((e) => { console.log(`FAIL 시험이 멈춤 — ${String(e.message).split("\n").join(" / ").slice(0, 600)}`); process.exit(1); });
