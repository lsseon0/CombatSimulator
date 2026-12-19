// 38차 필수 검수 사례 중 화면이 필요한 것(B01–B06, E01–E03, F01) — 1366×768, 실제 클릭·입력으로만 진행한다.
// 중간 데이터를 서버에 직접 심지 않는다(조회용 GET과 실행 대기만 API로 한다). 각 줄은 「[사례 ID] 설명」으로 찍고,
// tools/verify_policy.py가 사례 ID별 통과 여부를 모은다.
// 실행: BASE=http://127.0.0.1:PORT BASE2=http://127.0.0.1:PORT2 node tests/browser/policy_integrity.js  (OUT=폴더 → 화면 캡처)
// tests/test_browser.py가 임시 데이터 폴더 두 개로 서버 두 개(작업 앱·다른 앱)를 띄워 실행한다.
'use strict';
const { chromium } = require('playwright');
const fs = require('fs');
const os = require('os');
const path = require('path');

const BASE = (process.env.BASE || 'http://127.0.0.1:8765').replace(/\/$/, '');
const BASE2 = (process.env.BASE2 || '').replace(/\/$/, '');
const OUT = process.env.OUT || '';
let failed = 0;
const pages = [];
const seen = new Set();
function check(ok, name, detail = '') {
  if (!ok) failed += 1;
  const m = name.match(/^\[([A-F]\d\d)\]/); if (m) seen.add(m[1]);
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`);
}
const get = async (base, url) => { const r = await fetch(base + url); const t = await r.text(); try { return { status: r.status, data: JSON.parse(t), text: t }; } catch (e) { return { status: r.status, data: null, text: t }; } };
const WAGON_ALLOY = 'R/x26_r2_wagon/repeat|alloy_chip';
const WAGON_ORE = 'R/x26_r2_wagon/repeat|ore';
const BOSS_ALLOY = 'R/b_region/first|alloy_chip';

async function waitRun(rid, ms = 900000) {
  const t0 = Date.now();
  for (;;) {
    const r = await get(BASE, `/api/runs/${rid}`);
    const st = r.data && (r.data.status || (r.data.info || {}).status);
    if (st === 'done') return r.data;
    if (st === 'failed' || st === 'error' || st === 'cancelled') throw new Error(`run ${rid} ${st}`);
    if (Date.now() - t0 > ms) throw new Error(`run ${rid} timeout`);
    await new Promise((res) => setTimeout(res, 1000));
  }
}


// 따옴표·쉼표·줄바꿈을 지키는 작은 CSV 해석기(내보낸 파일을 그대로 읽는다)
function parseCsv(t) {
  const rows = []; let row = [], cur = '', q = false;
  for (let i = 0; i < t.length; i++) {
    const ch = t[i];
    if (q) { if (ch === '"') { if (t[i + 1] === '"') { cur += '"'; i++; } else q = false; } else cur += ch; continue; }
    if (ch === '"') q = true; else if (ch === ',') { row.push(cur); cur = ''; } else if (ch === '\n' || ch === '\r') { if (ch === '\r' && t[i + 1] === '\n') i++; row.push(cur); rows.push(row); row = []; cur = ''; } else cur += ch;
  }
  if (cur || row.length) { row.push(cur); rows.push(row); }
  return rows.filter((r) => r.length > 1 || r[0]);
}

// 아틀라스 찾기 결과 클릭: 같은 항목이 이미 열려 있으면 다시 누를 때 닫히므로, 상세가 열릴 때까지 확인하며 누른다
async function openAct(p, act) {
  const sel = `#a-hits button.link[data-a-pick="${act}"]`;
  await p.waitForSelector(sel); await p.waitForTimeout(300);
  for (let i = 0; i < 3; i++) {
    if (await p.$('#a-detail [data-pol-slot], #a-detail [data-pol-head]')) {
      const open = await p.$eval('#a-detail', (d, a) => !!d.querySelector(`[data-pol-slot="${a.split(':')[1]}"], [data-pol="${a.split(':')[1]}"]`), act).catch(() => false);
      if (open) return;
    }
    await p.click(sel); await p.waitForTimeout(800);
  }
}

(async () => {
  const browser = await chromium.launch();
  const mk = async () => {
    const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: OUT ? 2 : 1, acceptDownloads: true });
    return ctx;
  };
  const errors = [];
  const watch = (p, tag) => {
    pages.push(p);
    p.on('pageerror', (e) => errors.push(`${tag} pageerror ${e.message}`));
    p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource|status of 4\d\d|net::ERR_FAILED/.test(m.text())) errors.push(`${tag} console ${m.text()}`); });
    p.on('dialog', (d) => d.accept(p.__answer || ''));
    return p;
  };
  const H = (p) => ({
    txt: async (sel) => ((await p.textContent(sel)) || '').replace(/\s+/g, ' ').trim(),
    shot: async (name, full = false) => { if (OUT) await p.screenshot({ path: `${OUT}/${name}.png`, fullPage: full }); },
    hscroll: () => p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
    line: (root, key) => p.$eval(`${root} [data-pol-line="${key}"]`, (tr) => ({
      cur: tr.querySelector('[data-pol-cur]').childNodes[0].textContent.trim(), rec: tr.querySelector('[data-pol-rec]').childNodes[0].textContent.trim(),
      plan: (tr.querySelector('[data-pol-in]') || {}).value ?? (tr.querySelector('[data-pol-plan]') || {}).textContent,
      dev: tr.querySelector('[data-pol-dev]').textContent.trim(), st: tr.querySelector('[data-pol-status]').dataset.polStatus })),
    pick: async (name) => {
      await p.click(`[data-pol-pick]:text-is("${name}")`);
      await p.waitForFunction((n) => { const h = document.querySelector('#pol-guide [data-pol-head]'); return h && document.querySelector('#pol-guide .pol-card') && document.querySelector('[data-pol-pick].on') && document.querySelector('[data-pol-pick].on').textContent === n; }, name);
      await p.waitForTimeout(250);
    },
    setPlan: async (key, v) => { const sel = `#pol-guide [data-pol-in="${key}"]`; await p.fill(sel, v); await p.dispatchEvent(sel, 'change'); await p.waitForTimeout(500); },
    saveNew: async (name) => { p.__answer = name; await p.click('#pol-save-new'); await p.waitForSelector(`#pol-meta:has-text("${name}")`, { timeout: 20000 }); await p.waitForSelector('#pol-guide [data-pol-head]'); },
    openGuide: async () => { await p.goto(BASE + '/#/policy/guide'); await p.waitForSelector('#pol-guide [data-pol-head]', { timeout: 30000 }); },
  });
  const count = (p, re) => { const c = { n: 0 }; p.on('request', (r) => { if (r.method() !== 'GET' || /export/.test(r.url())) { if (re.test(r.url())) c.n += 1; } }); return c; };

  // 사례 하나가 예외로 멈춰도 다음 사례를 계속한다(사례별 결과를 남기기 위해). 예외는 그 사례의 실패로 센다.
  const kase = async (id, fn) => {
    try { await fn(); } catch (e) { check(false, `[${id}] 예외`, String(e && e.message || e).split('\n')[0].slice(0, 300)); }
  };

  // ============================================================ 준비: 예시 사본(모든 사례가 같은 편집 가능 정책을 쓴다)
  const ctxA = await mk();
  const a = watch(await ctxA.newPage(), 'A'); const ha = H(a);
  await ha.openGuide();
  await a.click('#pol-clone');
  await a.waitForSelector('#pol-guide [data-pol-in]', { timeout: 20000 });
  const pid = await a.$eval('#pol-doc', (s) => s.value);
  check(/^[\w-]+$/.test(pid) && !pid.startsWith('ex'), '준비: 예시 사본 정책', pid);
  const basePack0 = (await get(BASE, '/api/studies/last_light')).data.pack;
  const gw = (pk, rid, it) => ((pk.reward_rules[rid] || {}).grant || {})[it];

  // ============================================================ B01 지도 미저장 편집 → 정책 → 계획 → 비교
  await kase('B01', async () => {
    await a.goto(BASE + '/#/map/last_light');
    await a.waitForSelector('#a-find-btn', { timeout: 30000 });
    if (!(await a.isVisible('#a-q'))) await a.click('#a-find-btn'); await a.fill('#a-q', '광차 호송');
    await openAct(a, 'activity:x26_r2_wagon');
    await a.waitForSelector('#a-detail [data-pol-head]', { timeout: 20000 });
    for (const [it, v] of [['alloy_chip', '3'], ['ore', '6']]) {
      const sel = `#a-detail [data-a-set="reward_rules.R/x26_r2_wagon/repeat.grant.${it}"]`;
      await a.fill(sel, v); await a.dispatchEvent(sel, 'change');
      await a.waitForTimeout(800);
    }
    await a.waitForFunction(() => typeof M !== 'undefined' && M.changes.length === 2, null, { timeout: 30000 });
    await a.waitForSelector('#a-detail [data-pol-line]', { timeout: 20000 });
    await a.waitForFunction((k) => { const tr = document.querySelector(`#a-detail [data-pol-line="${k}"] [data-pol-cur]`); return tr && tr.childNodes[0].textContent.trim() === '3'; }, WAGON_ALLOY, { timeout: 20000 });
    check(true, '[B01] 지도 가이드가 미저장 편집(합금 3)을 현행으로 표시');
    await a.click('#a-detail [data-pol-open]');
    await a.waitForSelector('#pol-src[data-src-kind="editing"]', { timeout: 20000 });
    await a.waitForSelector('#pol-guide [data-pol-head]', { timeout: 20000 });
    if (await a.$('#pol-qsel')) { const v = await a.$eval('#pol-qsel', (s) => s.value); if (v) { await a.selectOption('#pol-qsel', ''); await a.waitForSelector('#pol-guide [data-pol-head]'); } }
    let l = await ha.line('#pol-guide', WAGON_ALLOY);
    check(l.cur === '3' && l.rec === '1' && l.dev === '+2', '[B01] 정책 화면: 현행 3 · 권장 1 · 차이 +2', JSON.stringify(l));
    await ha.setPlan(WAGON_ALLOY, '2');
    await ha.saveNew('B01 합금 2');
    l = await ha.line('#pol-guide', WAGON_ALLOY);
    check(l.cur === '3' && l.plan === '2', '[B01] 저장 뒤 현행 3 유지 · 계획 2', JSON.stringify(l));
    await a.click('#pol-tabs button:has-text("검토·공유")');
    await a.waitForSelector('#cmp-q');
    const qid = await a.$eval('#cmp-q', (s) => [...s.options].find((o) => o.textContent.startsWith('B01 합금 2')).value);
    await a.selectOption('#cmp-q', [qid]);
    await a.fill('#cmp-seeds', '3101'); await a.fill('#cmp-runs', '10');
    await a.click('#cmp-go');
    await a.waitForSelector('#cmp-res a[href^="#/results/run:"]', { timeout: 60000 });
    const rid = (await a.$eval('#cmp-res a[href^="#/results/run:"]', (x) => x.getAttribute('href'))).replace('#/results/run:', '');
    await waitRun(rid);
    const pb = (await get(BASE, `/api/results/run:${rid}/pack?cand=BASE`)).data.pack;
    const p1 = (await get(BASE, `/api/results/run:${rid}/pack?cand=P1`)).data.pack;
    const W = 'R/x26_r2_wagon/repeat';
    check(gw(pb, W, 'alloy_chip') === 3 && gw(p1, W, 'alloy_chip') === 2, '[B01] 실행 팩: BASE 합금 3 · 후보 2', `${gw(pb, W, 'alloy_chip')}/${gw(p1, W, 'alloy_chip')}`);
    check(gw(pb, W, 'ore') === 6 && gw(p1, W, 'ore') === 6, '[B01] 실행 팩: 철광석은 양쪽 모두 6', `${gw(pb, W, 'ore')}/${gw(p1, W, 'ore')}`);
    const nowPack = (await get(BASE, '/api/studies/last_light')).data.pack;
    check(gw(nowPack, W, 'alloy_chip') === 1 && gw(nowPack, W, 'ore') === 3, '[B01] 원본 합금 1 · 철광석 3 불변');
    await a.waitForSelector('#cmp-supply', { timeout: 120000 });
    await ha.shot('B01_compare');
    // 원본 기준으로 돌아가기(다음 사례를 위해)
    await a.click('#pol-src-base');
    await a.waitForFunction(() => !document.querySelector('#pol-src'));
  });

  let q2id;
  // ============================================================ B02 같은 계획을 지도·그래프 지도·표·정책에서 같은 값으로
  await kase('B02', async () => {
    await a.click('#pol-tabs button:has-text("콘텐츠별 가이드")');
    await a.waitForSelector('#pol-guide [data-pol-head]', { timeout: 20000 });
    await a.selectOption('#pol-qsel', '');
    await a.waitForSelector('#pol-guide [data-pol-head]');
    await ha.pick('광차 호송');
    await ha.setPlan(WAGON_ALLOY, '2');
    await ha.saveNew('광차 2');
    q2id = await a.$eval('#pol-qsel', (s) => s.value);
    const qrev = Number(await a.$eval(`[data-pol-qmeta]`, (x) => x.textContent.replace(/\D/g, '')));
    const expect = (l) => l.cur === '1' && l.rec === '1' && l.plan === '2' && l.dev === '+1';
    let l = await ha.line('#pol-guide', WAGON_ALLOY);
    check(expect(l), '[B02] 정책 화면: 현행 1 · 권장 1 · 계획 2 · 차이 +1', JSON.stringify(l));
    // 지도(아틀라스)
    await a.goto(BASE + '/#/map/last_light');
    await a.waitForSelector('#a-find-btn', { timeout: 30000 });
    if (await a.evaluate(() => typeof M !== 'undefined' && M.changes.length)) { await a.evaluate(async () => { for (let i = 0; i < 10 && M.changes.length; i++) await undo(); }); }
    if (!(await a.isVisible('#a-q'))) await a.click('#a-find-btn'); await a.fill('#a-q', '광차 호송');
    await openAct(a, 'activity:x26_r2_wagon');
    await a.waitForSelector('#a-detail [data-pol-line]', { timeout: 20000 });
    const mapSrcNote = await a.evaluate(() => (typeof M !== 'undefined' ? M.changes.length : -1));
    l = await ha.line('#a-detail', WAGON_ALLOY);
    const qtag = await a.$eval('#a-detail [data-pol-qplan]', (x) => [x.dataset.polQplan, Number(x.dataset.polQrev)]).catch(() => null);
    check(mapSrcNote === 0 && expect(l) && qtag && qtag[0] === q2id && qtag[1] === qrev, '[B02] 지도: 같은 값 · 같은 계획·판 표시', `${JSON.stringify(l)} ${JSON.stringify(qtag)} changes=${mapSrcNote}`);
    // 그래프 지도(인스펙터)
    await a.click('#a-to-graph'); await a.waitForSelector('#m-svg .node', { timeout: 120000 });
    await a.evaluate(() => { M.sel = { type: 'node', id: 'activity:x26_r2_wagon' }; renderMap(); });
    await a.waitForSelector('#m-insp [data-pol-line]', { timeout: 20000 });
    l = await ha.line('#m-insp', WAGON_ALLOY);
    check(expect(l), '[B02] 그래프 지도 인스펙터: 같은 값', JSON.stringify(l));
    // 새로 고침 뒤 정책 화면
    await a.goto(BASE + '/#/policy/guide/x26_r2_wagon'); await a.reload();
    await a.waitForSelector('#pol-guide [data-pol-line]', { timeout: 20000 });
    l = await ha.line('#pol-guide', WAGON_ALLOY);
    check(expect(l) && (await a.$eval('#pol-qsel', (s) => s.value)) === q2id, '[B02] 새로 고침 뒤 같은 계획·같은 값', JSON.stringify(l));
    // 변경안 → 표(게임 데이터 표)의 가이드
    await a.click('#pol-draft');
    await a.waitForSelector('#pol-draft-ok', { timeout: 30000 });
    const href = await a.$eval('#pol-draft-ok a[href^="#/design/"]', (x) => x.getAttribute('href'));
    await a.goto(BASE + '/' + href);
    await a.waitForSelector('#d-tabs', { timeout: 30000 });
    await a.click('#d-tabs [data-tab="contents"]');
    await a.click('[data-pol-row="x26_r2_wagon"]');
    await a.waitForSelector('#pol-dlg [data-pol-line]', { timeout: 20000 });
    l = await ha.line('#pol-dlg', WAGON_ALLOY);
    // 변경안(합금 2가 반영된 데이터)을 출처로 보면 현행이 2이고 같은 계획 2 → 차이 +1
    check(l.cur === '2' && l.rec === '1' && l.plan === '2' && l.dev === '+1', '[B02] 표(변경안 출처): 현행 2 · 권장 1 · 계획 2', JSON.stringify(l));
    await a.click('#pol-dlg-x');
    await ha.shot('B02_table');
  });

  // ============================================================ B03 두 탭 동시 편집: B는 409 뒤 아무 요청도 보내지 않는다
  await kase('B03', async () => {
    const tA = a, tB = watch(await ctxA.newPage(), 'B'); const hb = H(tB);
    for (const t of [tA, tB]) { await t.goto(BASE + '/#/policy/guide/x26_r2_wagon'); await t.waitForSelector('#pol-guide [data-pol-in]', { timeout: 30000 }); }
    check((await tB.$eval('#pol-qsel', (s) => s.value)) === q2id, '[B03] 두 탭이 같은 계획(광차 2)');
    await ha.setPlan(WAGON_ALLOY, '4');
    await tA.click('#pol-save-q'); await tA.waitForFunction(() => /저장했어요/.test(document.body.textContent) || !document.querySelector('[data-pol-edits]'), null, { timeout: 20000 });
    await hb.setPlan(WAGON_ALLOY, '3');
    const cnt = count(tB, /\/api\/content-policy\/(draft|compare|state|export)/);
    await tB.click('#pol-draft');
    await tB.waitForSelector('#pol-conflict', { timeout: 20000 });
    check(cnt.n === 0, '[B03] 409 뒤 변경안 요청 0건', String(cnt.n));
    check(!(await tB.$('#pol-draft-ok')), '[B03] 성공 문구 없음');
    await tB.click('#pol-tabs button:has-text("검토·공유")');
    await tB.waitForSelector('#cmp-go');
    check(await tB.isVisible('#ex-blocked') && !(await tB.$('#ex-html[href]')), '[B03] 내보내기 막힘(링크 없음)');
    await tB.click('#cmp-go'); await tB.waitForTimeout(1200);
    const stb = await tB.$('[data-st="review"]'); if (stb) { await stb.click(); await tB.waitForTimeout(1200); }
    check(cnt.n === 0, '[B03] 비교·확정·내보내기 요청 0건', String(cnt.n));
    const cur = (await get(BASE, `/api/content-policy/qplan/${q2id}?study=last_light`)).data;
    check(cur.quantities.x26_r2_wagon[WAGON_ALLOY] === 4, '[B03] 서버 현재값 4 유지', JSON.stringify(cur.quantities.x26_r2_wagon));
    await tB.goto(BASE + '/#/policy/guide/x26_r2_wagon'); await tB.reload();
    await tB.waitForSelector('#pol-stalebuf', { timeout: 20000 });
    const sb = await hb.txt('#pol-stalebuf');
    check(/내 입력 3/.test(sb) && /지금 판 4/.test(sb), '[B03] B의 3은 이전 판 입력으로 복구 가능(자동 적용 안 함)', sb);
    check((await tB.inputValue(`#pol-guide [data-pol-in="${WAGON_ALLOY}"]`)) === '4', '[B03] 입력란은 최신 4');
    await hb.shot('B03_stale');
    await tB.click('#pol-stale-drop');
    await tB.close();
  });

  // ============================================================ B04 계획 전환: 저장 안 한 6은 원 계획에서만
  await kase('B04', async () => {
    const ctx = await mk(); const p = watch(await ctx.newPage(), 'B04'); const h = H(p);
    await p.goto(BASE + '/#/policy/guide/x26_r2_wagon');
    await p.waitForSelector('#pol-guide [data-pol-in]', { timeout: 30000 });
    await p.selectOption('#pol-qsel', ''); await p.waitForSelector('#pol-guide [data-pol-in]');
    await h.setPlan(WAGON_ALLOY, '5'); await h.saveNew('광차 5'); const q5 = await p.$eval('#pol-qsel', (s) => s.value);
    await p.selectOption('#pol-qsel', ''); await p.waitForSelector('#pol-guide [data-pol-in]');
    await h.setPlan(WAGON_ALLOY, '4'); await h.saveNew('광차 4'); const q4 = await p.$eval('#pol-qsel', (s) => s.value);
    await p.selectOption('#pol-qsel', q5); await p.waitForSelector(`#pol-meta:has-text("광차 5")`); await p.waitForSelector('#pol-guide [data-pol-in]');
    await h.setPlan(WAGON_ALLOY, '6');
    // 취소
    await p.selectOption('#pol-qsel', q4); await p.waitForSelector('#sw-cancel'); await p.click('#sw-cancel'); await p.waitForTimeout(300);
    check((await p.$eval('#pol-qsel', (s) => s.value)) === q5 && (await p.inputValue(`#pol-guide [data-pol-in="${WAGON_ALLOY}"]`)) === '6', '[B04] 취소: 5개 계획 그대로 · 입력 6 유지');
    // 따로 보관하고 4개 계획으로
    await p.selectOption('#pol-qsel', q4); await p.waitForSelector('#sw-keep'); await p.click('#sw-keep');
    await p.waitForSelector(`#pol-meta:has-text("광차 4")`); await p.waitForSelector('#pol-guide [data-pol-in]');
    check((await p.inputValue(`#pol-guide [data-pol-in="${WAGON_ALLOY}"]`)) === '4' && !(await p.$('#pol-recovered')), '[B04] 4개 계획에는 6이 보이지 않음');
    await p.reload(); await p.waitForSelector('#pol-guide [data-pol-in]', { timeout: 20000 });
    check((await p.$eval('#pol-qsel', (s) => s.value)) === q4 && (await p.inputValue(`#pol-guide [data-pol-in="${WAGON_ALLOY}"]`)) === '4', '[B04] 새로 고침 뒤에도 4개 계획 · 4');
    const s4 = (await get(BASE, `/api/content-policy/qplan/${q4}?study=last_light`)).data;
    check(s4.quantities.x26_r2_wagon[WAGON_ALLOY] === 4 && s4.revision === 1, '[B04] 4개 계획 저장본에 6 없음', JSON.stringify(s4.quantities.x26_r2_wagon));
    await p.selectOption('#pol-qsel', q5); await p.waitForSelector('#pol-recovered', { timeout: 20000 });
    check((await p.inputValue(`#pol-guide [data-pol-in="${WAGON_ALLOY}"]`)) === '6', '[B04] 원래 5개 계획에서만 6 복구');
    // 다른 탭에서 5개 계획 판을 올린다 → 이 탭의 6은 낡은 판 입력(충돌)으로만 보인다
    const o = watch(await ctx.newPage(), 'B04o'); const ho = H(o);
    await o.goto(BASE + '/#/policy/guide/x26_r2_wagon'); await o.waitForSelector('#pol-guide [data-pol-in]', { timeout: 20000 });
    if (await o.$('#pol-discard')) { await o.click('#pol-discard'); await o.waitForSelector('#pol-guide [data-pol-in]'); }
    await ho.setPlan(WAGON_ALLOY, '7'); await o.click('#pol-save-q'); await o.waitForFunction(() => !document.querySelector('[data-pol-edits]'), null, { timeout: 20000 });
    await o.close();
    await p.click('#pol-save-q');
    await p.waitForSelector('#pol-conflict', { timeout: 20000 });
    check(true, '[B04] 낡은 판에서 저장 → 충돌(409)');
    await p.reload(); await p.waitForSelector('#pol-stalebuf', { timeout: 20000 });
    check((await p.inputValue(`#pol-guide [data-pol-in="${WAGON_ALLOY}"]`)) === '7' && /내 입력 6/.test(await h.txt('#pol-stalebuf')), '[B04] 새로 고침: 최신 7 표시 · 6은 이전 판 입력으로만');
    await p.click('#pol-stale-drop');
    await ctx.close();
  });

  // ============================================================ B05 느린 응답·끊김·잘못된 입력
  await kase('B05', async () => {
    const ctx = await mk(); const p = watch(await ctx.newPage(), 'B05'); const h = H(p);
    await p.goto(BASE + '/#/policy/guide/x26_r2_wagon');
    await p.waitForSelector('#pol-guide [data-pol-in]', { timeout: 30000 });
    // 느린 요청: 광차 가이드 응답을 늦추고 바로 초소장을 고른다 → 마지막 선택만
    await p.route('**/api/content-policy/guide', async (route) => {
      const b = route.request().postDataJSON() || {};
      if (b.content === 'x26_r2_sieve') await new Promise((r) => setTimeout(r, 2500));
      await route.continue();
    });
    await p.click('[data-pol-pick]:text-is("광석 체 거르기"), [data-pol-pick="x26_r2_sieve"]');
    await p.click('[data-pol-pick="b_region"]');
    await p.waitForTimeout(3500);
    const shown = await p.$eval('#pol-guide .pol-card', (x) => x.dataset.pol);
    check(shown === 'b_region', '[B05] 늦은 응답은 버리고 마지막 선택(초소장)만 표시', shown);
    await p.unroute('**/api/content-policy/guide');
    // 저장 중 연결 끊김 → 입력 유지 · 변경안 0건
    await h.setPlan(BOSS_ALLOY, '1');
    const drafts0 = (await get(BASE, '/api/drafts?study=last_light')).data.length;
    await p.route('**/api/content-policy/qplan', (route) => route.abort('connectionreset'));
    const cnt = count(p, /\/api\/content-policy\/draft/);
    await p.click('#pol-draft');
    await p.waitForSelector('[data-net-err]', { timeout: 20000 });
    await p.unroute('**/api/content-policy/qplan');
    check(cnt.n === 0 && (await p.inputValue(`#pol-guide [data-pol-in="${BOSS_ALLOY}"]`)) === '1', '[B05] 저장 끊김: 변경안 요청 0건 · 입력 유지');
    // 잘못된 입력 직후 실행 → 0건
    await h.setPlan(BOSS_ALLOY, '-3');
    await p.click('#pol-draft'); await p.waitForTimeout(800);
    check(cnt.n === 0, '[B05] 잘못된 입력 직후 변경안 요청 0건');
    const drafts1 = (await get(BASE, '/api/drafts?study=last_light')).data.length;
    check(drafts1 === drafts0, '[B05] 오류·취소 뒤 생성 0건', `${drafts0}→${drafts1}`);
    // 서버는 성공했지만 응답만 잃음 → 다시 누르면 같은 키로 같은 실행 하나
    await h.setPlan(BOSS_ALLOY, '1');
    await h.saveNew('초소장 1(B05)');
    await p.click('#pol-tabs button:has-text("검토·공유")');
    await p.waitForSelector('#cmp-q');
    const qb = await p.$eval('#cmp-q', (s) => [...s.options].find((o) => o.textContent.startsWith('초소장 1(B05)')).value);
    await p.selectOption('#cmp-q', [qb]); await p.fill('#cmp-seeds', '3101'); await p.fill('#cmp-runs', '10');
    const runs0 = (await get(BASE, '/api/runs')).data.length;
    let lost = 0;
    await p.route('**/api/content-policy/compare', async (route) => { if (lost === 0) { lost += 1; await route.fetch(); await route.abort('connectionreset'); } else await route.continue(); });
    await p.click('#cmp-go');
    await p.waitForSelector('[data-net-err]', { timeout: 30000 });
    await p.click('#cmp-go');
    await p.waitForSelector('#cmp-res a[href^="#/results/run:"]', { timeout: 60000 });
    await p.unroute('**/api/content-policy/compare');
    const runs1 = (await get(BASE, '/api/runs')).data.length;
    check(runs1 - runs0 === 1, '[B05] 응답 유실 뒤 재시도: 실행 1개(같은 요청 키)', `${runs0}→${runs1}`);
    const rid = (await p.$eval('#cmp-res a[href^="#/results/run:"]', (x) => x.getAttribute('href'))).replace('#/results/run:', '');
    await waitRun(rid);
    await ctx.close();
  });

  // ============================================================ B06 비교 뒤 입력이 바뀌면 「이전 결과」, 보기 필터만이면 재집계
  await kase('B06', async () => {
    const ctx = await mk(); const p = watch(await ctx.newPage(), 'B06'); const h = H(p);
    await p.goto(BASE + '/#/policy/guide/x26_r2_wagon');
    await p.waitForSelector('#pol-guide [data-pol-in]', { timeout: 30000 });
    await p.selectOption('#pol-qsel', q2id); await p.waitForSelector('#pol-guide [data-pol-in]');
    await p.click('#pol-tabs button:has-text("검토·공유")');
    await p.waitForSelector('#cmp-q');
    await p.selectOption('#cmp-q', [q2id]); await p.fill('#cmp-seeds', '3101'); await p.fill('#cmp-runs', '10');
    await p.selectOption('#cmp-coh', ['novice_25', 'expert_25']);
    await p.click('#cmp-go');
    await p.waitForSelector('#cmp-res a[href^="#/results/run:"]', { timeout: 60000 });
    const rid = (await p.$eval('#cmp-res a[href^="#/results/run:"]', (x) => x.getAttribute('href'))).replace('#/results/run:', '');
    await waitRun(rid);
    await p.waitForSelector('#cmp-supply', { timeout: 120000 });
    check(await p.$('[data-cmp-state="done"]') !== null, '[B06] 비교 직후 「결과 있음」');
    const inAll = async () => p.$$eval('#cmp-supply tbody tr', (rs) => rs.map((r) => r.querySelector('[data-in-total]').textContent.trim()).join(','));
    const both = await inAll();
    // 보기 필터만(집단 하나): 같은 실행을 다시 집계, 이전 결과 아님
    const selBefore = await h.txt('[data-sel-coh]');
    await p.selectOption('#cmp-view-coh', 'all');
    await p.waitForFunction((b) => { const r = [...document.querySelectorAll('#cmp-supply tbody tr [data-in-total]')].map((x) => x.textContent.trim()).join(','); return r && r !== b; }, both, { timeout: 30000 });
    const selAfter = await h.txt('[data-sel-coh]');
    check(!(await p.$('[data-cmp-state="stale"]')) && /novice_25/.test(selAfter) && /expert_25/.test(selAfter) && (await h.txt('#cmp-res a[href^="#/results/run:"]')) !== '' , '[B06] 보기 필터만 바꾸면 같은 실행을 재집계(이전 결과 아님)', `${selBefore} → ${selAfter}`);
    check((await p.$eval('#cmp-res a[href^="#/results/run:"]', (x) => x.getAttribute('href'))).endsWith(rid), '[B06] 재집계는 같은 실행 ID');
    await p.selectOption('#cmp-view-coh', '');
    const stale = async (what) => { await p.reload(); await p.waitForSelector('#cmp-res [data-cmp-state]', { timeout: 60000 }); await p.waitForTimeout(400); const s = await p.$('[data-cmp-state="stale"]'); const t = s ? await h.txt('[data-cmp-state="stale"]') : ''; return { s: !!s, t, what }; };
    // 기간
    await p.fill('#cmp-t', '120'); await p.dispatchEvent('#cmp-t', 'change');
    let r = await stale('기간');
    check(r.s && /기간/.test(r.t) && /다시 실행 필요/.test(r.t), '[B06] 관측 기간 변경 → 이전 결과 · 필요한 작업', r.t);
    await p.fill('#cmp-t', '150'); await p.dispatchEvent('#cmp-t', 'change');
    // 집단 선택
    await p.selectOption('#cmp-coh', ['novice_25']); await p.dispatchEvent('#cmp-coh', 'change');
    r = await stale('집단');
    check(r.s && /플레이 집단/.test(r.t), '[B06] 선택 집단 변경 → 이전 결과', r.t);
    await p.selectOption('#cmp-coh', ['novice_25', 'expert_25']); await p.dispatchEvent('#cmp-coh', 'change');
    r = await stale('원복');
    check(!r.s, '[B06] 입력을 되돌리면 다시 「결과 있음」');
    // 저장 안 한 수량
    await p.click('#pol-tabs button:has-text("콘텐츠별 가이드")'); await p.waitForSelector('#pol-guide [data-pol-head]', { timeout: 20000 });
    await h.pick('광차 호송');
    await h.setPlan(WAGON_ALLOY, '3');
    await p.click('#pol-tabs button:has-text("검토·공유")');
    r = await stale('수량');
    check(r.s && /저장 안 한 계획 수량/.test(r.t), '[B06] 저장 안 한 수량 → 이전 결과', r.t);
    await h.shot('B06_stale');
    // 이전 결과는 새 계획의 검증 근거가 될 수 없다: 수량을 저장(새 판)한 뒤 검토 요청 → 묶음은 실행 미검증
    await p.click('#pol-tabs button:has-text("콘텐츠별 가이드")'); await p.waitForSelector('#pol-guide [data-pol-head]', { timeout: 20000 });
    await p.click('#pol-save-q'); await p.waitForFunction(() => !document.querySelector('[data-pol-edits]'), null, { timeout: 20000 });
    await p.click('#pol-tabs button:has-text("검토·공유")'); await p.waitForSelector('[data-st="review"]');
    r = await stale('판');
    check(r.s && /계획/.test(r.t), '[B06] 계획 판이 바뀌면 이전 결과', r.t);
    await p.fill('#st-by', '작업자');
    await p.click('[data-st="review"]');
    await p.waitForSelector('#rv-bundle', { timeout: 20000 });
    const bid = await p.$eval('#rv-bundle', (x) => x.dataset.bundle);
    const bj = (await get(BASE, `/api/content-policy/bundle/${bid}?study=last_light`)).data;
    check(bj && (!bj.run || !bj.run.verified) && (bj.labels || []).includes('실행 미검증'), '[B06] 이전 결과로는 검증 완료가 안 됨(실행 미검증)', JSON.stringify((bj || {}).labels));
    // 다음 사례를 위해 초안으로 되돌린다
    await p.click('[data-st="draft"]'); await p.waitForSelector('[data-pol-state="draft"]', { timeout: 20000 });
    await ctx.close();
  });

  // ============================================================ E01 정책 없는 게임: 첫 정책 만들기 → 단계·계획 → 콘텐츠 연결 → 다시 열기
  await kase('E01', async () => {
    const ctx = await mk(); const p = watch(await ctx.newPage(), 'E01'); const h = H(p);
    await p.goto(BASE + '/#/policy/types?study=campaign');
    await p.waitForSelector('#pol-first', { timeout: 30000 });
    check((await p.$$eval('#pol-doc option', (o) => o.length)) === 0, '[E01] 정책 없는 게임: 다른 게임 문서 0건');
    await h.shot('E01_empty');
    await p.click('#pol-first');
    await p.waitForSelector('[data-pol-type]', { timeout: 20000 });
    check((await p.$$('[data-pol-type]')).length === 1, '[E01] 첫 정책: 유형 1개');
    const tsel = await p.$eval('[data-pol-type] [data-k="goal"]', (x) => x.dataset.t);
    await p.fill(`[data-t="${tsel}"][data-k="goal"]`, '첫 장비까지 재료 흐름 유지'); await p.dispatchEvent(`[data-t="${tsel}"][data-k="goal"]`, 'change');
    await p.fill('#pt-reason', '첫 유형 목표'); await p.click('#pt-save');
    await p.waitForSelector('#pol-meta:has-text("2판")', { timeout: 20000 });
    await p.click('#pol-tabs button:has-text("단계별 계획")');
    await p.waitForSelector('#st-add');
    await p.click('#st-add'); await p.waitForSelector('[data-p-new]');
    await p.click('[data-p-new]'); await p.waitForSelector('[data-p-add]');
    const c0 = await p.$eval('[data-p-add] option:nth-child(2)', (o) => o.value);
    await p.selectOption('[data-p-add]', c0);
    await p.waitForSelector(`[data-pol-plan] .tag`);
    await p.fill('#pl-reason', '첫 단계·계획'); await p.click('#pl-save');
    await p.waitForSelector('#pol-meta:has-text("3판")', { timeout: 20000 });
    const pidC = await p.$eval('#pol-doc', (s) => s.value);
    // last_light를 들렀다가 다시 campaign
    await p.goto(BASE + '/#/policy/guide?study=last_light'); await p.reload();
    await p.waitForFunction(() => [...document.querySelectorAll('#pol-doc option')].some((o) => /예시/.test(o.textContent)), null, { timeout: 20000 });
    const llOpts = await p.$$eval('#pol-doc option', (o) => o.map((x) => x.value));
    await p.goto(BASE + '/#/policy/guide?study=campaign'); await p.reload();
    await p.waitForSelector('#pol-tabs', { timeout: 20000 });
    await p.click('#pol-tabs button:has-text("단계별 계획")');
    await p.waitForSelector('[data-pol-plan]', { timeout: 20000 });
    const cOpts = await p.$$eval('#pol-doc option', (o) => o.map((x) => x.value));
    check(cOpts.length === 1 && cOpts[0] === pidC && !llOpts.includes(pidC) && !cOpts.includes(pid), '[E01] 게임별 문서 분리(다른 게임 문서 노출 0건)', `${cOpts} / ${llOpts.length}`);
    const tagTxt = await h.txt('[data-pol-plan] .tag');
    const ov = (await (await fetch(BASE + '/api/content-policy/overview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ study: 'campaign', policy: pidC }) })).json());
    check(tagTxt.length > 0 && ov.linked_contents >= 1, '[E01] 다시 열어도 단계·계획·콘텐츠 연결 유지', `${tagTxt} linked=${ov.linked_contents}`);
    await ctx.close();
  });

  // ============================================================ E02 1366×768 한 화면 흐름: 방침·목적·권장·차이 → 계획 바로가기 → 수정 → 영향 → 저장
  await kase('E02', async () => {
    const ctx = await mk(); const p = watch(await ctx.newPage(), 'E02'); const h = H(p);
    await p.goto(BASE + '/#/map/last_light');
    await p.waitForSelector('#a-find-btn', { timeout: 30000 });
    if (!(await p.isVisible('#a-q'))) await p.click('#a-find-btn'); await p.fill('#a-q', '광차 호송');
    await openAct(p, 'activity:x26_r2_wagon');
    await p.waitForSelector('#a-detail [data-pol-open]', { timeout: 20000 });
    await p.click('#a-detail [data-pol-open]');
    await p.waitForSelector('#pol-guide [data-pol-in]', { timeout: 20000 });
    if (await p.$('#pol-src-base')) { await p.click('#pol-src-base'); await p.waitForFunction(() => !document.querySelector('#pol-src'), null, { timeout: 20000 }); await p.waitForSelector('#pol-guide [data-pol-in]', { timeout: 20000 }); }   // 다시 그리기 전 옛 화면을 잡지 않도록
    const order = await p.evaluate(() => {
      const g = document.querySelector('#pol-guide'); const inp = g.querySelector('[data-pol-in]');
      const before = (sel) => { const x = g.querySelector(sel); return !!x && !!(x.compareDocumentPosition(inp) & Node.DOCUMENT_POSITION_FOLLOWING); };
      const r = inp.getBoundingClientRect();
      return { dir: before('[data-pol-dir]'), goal: before('[data-pol-goal]'), rec: before('[data-pol-rec]'), diff: before('[data-pol-diff]') || !!g.querySelector('[data-pol-dev]'), inView: r.top >= 0 && r.bottom <= window.innerHeight };
    });
    check(order.dir && order.goal && order.rec && order.diff, '[E02] 수량 입력 전에 지급 방향·목적·권장·차이', JSON.stringify(order));
    check(order.inView, '[E02] 첫 화면(1366×768) 안에 계획 입력');
    const barSeen = async () => p.evaluate(() => { const b = document.querySelector('#pol-actions'); const r = b.getBoundingClientRect(); const ids = ['#pol-nchg', '#pol-save-q', '#pol-impact-btn']; return r.top >= 0 && r.bottom <= window.innerHeight + 1 && ids.every((s) => { const x = document.querySelector(s); const q = x.getBoundingClientRect(); return q.width > 0 && q.top >= r.top - 1 && q.bottom <= r.bottom + 1; }); });
    const overlap = async () => p.evaluate(() => { const bs = [...document.querySelectorAll('#pol-actions button, #pol-actions a, #pol-actions label, #pol-actions #pol-nchg')].map((x) => x.getBoundingClientRect()).filter((r) => r.width); for (let i = 0; i < bs.length; i++) for (let j = i + 1; j < bs.length; j++) { const A = bs[i], B = bs[j]; if (A.left < B.right - 1 && B.left < A.right - 1 && A.top < B.bottom - 1 && B.top < A.bottom - 1) return true; } return false; });
    await p.evaluate(() => window.scrollTo(0, 0));
    check(await barSeen(), '[E02] 처음: 저장·영향·변경 수 보임');
    await p.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); await p.waitForTimeout(200);
    check(await barSeen(), '[E02] 끝: 저장·영향·변경 수 보임');
    check(!(await overlap()) && (await h.hscroll()) <= 0, '[E02] 버튼 겹침·가로 넘침 없음');
    await p.evaluate(() => window.scrollTo(0, 0));
    await p.click('#pol-guide [data-pol-plan-link]');
    await p.waitForSelector('[data-pol-stage][data-related="1"]', { timeout: 20000 });
    const first = await p.$eval('#pol-body [data-pol-stage]', (x) => x.dataset.related === '1');
    const others = await p.$('details.pol-other');
    check(first && !!others, '[E02] 계획 바로가기: 관련 단계만 먼저(나머지 접힘)');
    check(await p.isVisible('#pl-bar') && (await h.hscroll()) <= 0, '[E02] 단계 화면 저장 줄 고정 · 가로 넘침 없음');
    await h.shot('E02_plans');
    await p.click('#pol-tabs button:has-text("콘텐츠별 가이드")'); await p.waitForSelector('#pol-guide [data-pol-in]', { timeout: 20000 });
    await p.selectOption('#pol-qsel', ''); await p.waitForSelector('#pol-guide [data-pol-in]');
    await h.setPlan(WAGON_ALLOY, '2');
    check((await p.$eval('#pol-nchg', (x) => x.dataset.n)) === '1', '[E02] 변경 수 1 표시');
    await p.click('#pol-impact-btn'); await p.waitForSelector('#pol-impact', { timeout: 20000 });
    check((await h.txt('#pol-impact')).includes('지급 수량은 자동으로 바꾸지 않습니다'), '[E02] 영향 보기');
    await h.saveNew('E02 광차 2');
    check((await p.$eval('#pol-nchg', (x) => x.dataset.n)) === '0', '[E02] 저장 뒤 변경 수 0');
    await h.shot('E02_guide');
    await ctx.close();
  });

  // ============================================================ E03 정책만 편집: 원본·지급량 해시 불변, 잘못된 값 화면·서버 거부, 예시 읽기 전용
  await kase('E03', async () => {
    const ctx = await mk(); const p = watch(await ctx.newPage(), 'E03'); const h = H(p);
    await p.goto(BASE + '/#/policy/types');
    await p.waitForSelector('#pol-doc', { timeout: 30000 });
    const exId = await p.$eval('#pol-doc', (s) => [...s.options].find((o) => /예시/.test(o.textContent)).value);
    await p.selectOption('#pol-doc', exId); await p.waitForSelector('#pol-clone');
    check((await p.$$('[data-t]:not([disabled])')).length === 0, '[E03] 예시는 읽기 전용(입력 비활성)');
    const ovBefore = await (await fetch(BASE + '/api/content-policy/overview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ study: 'last_light', policy: exId }) })).json();
    await p.click('#pol-clone'); await p.waitForSelector('[data-t]:not([disabled])', { timeout: 20000 });
    const tid = await p.$eval('[data-pol-type]', (x) => x.dataset.polType);
    await p.fill(`[data-t="${tid}"][data-k="goal"]`, '목표만 고침'); await p.dispatchEvent(`[data-t="${tid}"][data-k="goal"]`, 'change');
    await p.fill(`[data-t="${tid}"][data-k="guide"]`, '방향만 고침'); await p.dispatchEvent(`[data-t="${tid}"][data-k="guide"]`, 'change');
    await p.fill('#pt-reason', '유형 목표·방향'); await p.click('#pt-save');
    await p.waitForSelector('#pol-meta:has-text("2판")', { timeout: 20000 });
    await p.click('#pol-tabs button:has-text("단계별 계획")'); await p.waitForSelector('#st-add');
    await p.click('#st-add'); await p.waitForSelector('[data-p-new]');
    const newStage = await p.$$eval('[data-p-new]', (b) => b[b.length - 1].dataset.pNew);
    await p.click(`[data-p-new="${newStage}"]`);
    const pi = await p.$$eval('[data-pol-plan]', (r) => r.length - 1);
    await p.click(`[data-p-dup="${pi}"]`);
    await p.selectOption(`[data-p-add="${pi}"]`, 'x26_r2_wagon');
    await p.selectOption(`[data-p="${pi}"][data-l="0"][data-k="item"]`, 'alloy_chip');
    const mn = `[data-p="${pi}"][data-l="0"][data-k="min"]`, mx = `[data-p="${pi}"][data-l="0"][data-k="max"]`;
    for (const bad of ['-1', '1.5']) { await p.fill(mn, bad); await p.dispatchEvent(mn, 'change'); check(await p.isVisible('#pl-num-err'), `[E03] 화면: ${bad} 거부`); }
    await p.fill(mn, '3'); await p.dispatchEvent(mn, 'change'); await p.fill(mx, '1'); await p.dispatchEvent(mx, 'change');
    check(await p.isVisible('#pl-range-err'), '[E03] 화면: 최소>최대 경고');
    await p.fill('#pl-reason', '잘못된 범위'); await p.click('#pl-save');
    await p.waitForSelector('[data-pol-err]', { timeout: 20000 });
    check(/최소|max|min/.test(await h.txt('[data-pol-err]')), '[E03] 서버: 최소>최대 저장 거부', await h.txt('[data-pol-err]'));
    await p.fill(mn, '0'); await p.dispatchEvent(mn, 'change'); await p.fill(mx, '1'); await p.dispatchEvent(mx, 'change');
    await p.click('#pl-save'); await p.waitForSelector('#pol-meta:has-text("3판")', { timeout: 20000 });
    check(true, '[E03] 단계 추가·계획 복제·품목 연결 저장(3판)');
    const pidE = await p.$eval('#pol-doc', (s) => s.value);
    const ovAfter = await (await fetch(BASE + '/api/content-policy/overview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ study: 'last_light', policy: pidE }) })).json();
    const rowsOf = async (pol) => (await get(BASE, `/api/content-policy/export?study=last_light&policy=${pol}&format=json`)).data;
    const jb = await rowsOf(exId), ja = await rowsOf(pidE);
    // 지급량 = 규칙·품목·시점별 현행 수량(정책 줄이 늘어도 같은 규칙은 한 번만)
    const payOf = (j) => JSON.stringify([...new Set((j.rows || []).map((r) => JSON.stringify([r.rule, r.item, r.when, r.current])))].sort());
    check(ja.pack.sha256 === jb.pack.sha256 && ja.pack.sha256 === 'feb89e947f3d323908f3c8790427611b56311535cb48a7e3f6f31e158118f50b', '[E03] 정책만 편집: 게임 데이터 해시 불변', ja.pack.sha256);
    check(payOf(ja) === payOf(jb) && ovAfter.rules === ovBefore.rules, '[E03] 정책만 편집: 지급량(현행) 불변');
    const now = (await get(BASE, '/api/studies/last_light')).data.pack;
    check(JSON.stringify(now.reward_rules) === JSON.stringify(basePack0.reward_rules), '[E03] 원본 지급 규칙 불변');
    // 계획 수량 입력: 빈칸 = 유지, 0 = 명시 제거, 잘못된 값 거부(화면·서버)
    await p.click('#pol-tabs button:has-text("콘텐츠별 가이드")'); await p.waitForSelector('#pol-guide [data-pol-head]', { timeout: 20000 });
    await h.pick('광차 호송');
    await h.setPlan(WAGON_ALLOY, '0');
    let l = await h.line('#pol-guide', WAGON_ALLOY);
    check(l.plan === '0', '[E03] 0은 명시 제거(계획 0)', JSON.stringify(l));
    await h.setPlan(WAGON_ALLOY, '');
    l = await h.line('#pol-guide', WAGON_ALLOY);
    check(l.plan === '' && (await h.txt('#pol-guide [data-pol-diff]')).startsWith('권장 범위 안'), '[E03] 빈칸 = 현행 유지');
    const srv = await fetch(BASE + '/api/content-policy/qplan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ study: 'last_light', policy: pidE, name: 'x', quantities: { x26_r2_wagon: { [WAGON_ALLOY]: -1 } } }) });
    check(srv.status === 400, '[E03] 서버: 음수 계획 수량 거부', String(srv.status));
    const srv2 = await fetch(BASE + '/api/content-policy/qplan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ study: 'last_light', policy: pidE, name: 'x', quantities: { x26_r2_wagon: { [WAGON_ALLOY]: 1.5 } } }) });
    check(srv2.status === 400, '[E03] 서버: 소수 계획 수량 거부', String(srv2.status));
    await p.selectOption('#pol-doc', exId); await p.waitForSelector('#pol-clone');
    check((await p.$$('#pol-guide [data-pol-in]')).length === 0, '[E03] 예시 정책은 여전히 읽기 전용');
    await ctx.close();
  });

  // ============================================================ F01 새 작업자: 지도 → 수정 → 비교 → 검토 요청 → (검토자) 확정 → 다운로드 → 다른 앱으로 가져오기
  await kase('F01', async () => {
    const cw = await mk(); const w = watch(await cw.newPage(), 'F01w'); const hw = H(w);
    await w.goto(BASE + '/#/map/last_light');
    await w.waitForSelector('#a-find-btn', { timeout: 30000 });
    if (!(await w.isVisible('#a-q'))) await w.click('#a-find-btn'); await w.fill('#a-q', '초소장');
    await openAct(w, 'activity:b_region');
    await w.waitForSelector('#a-detail [data-pol-open]', { timeout: 20000 });
    await w.click('#a-detail [data-pol-open]');
    await w.waitForSelector('#pol-guide [data-pol-head]', { timeout: 20000 });
    if (await w.$('#pol-src-base')) { await w.click('#pol-src-base'); await w.waitForFunction(() => !document.querySelector('#pol-src'), null, { timeout: 20000 }); await w.waitForSelector('#pol-guide [data-pol-head]', { timeout: 20000 }); }
    if (await w.$('#pol-clone')) { await w.click('#pol-clone'); await w.waitForSelector('#pol-guide [data-pol-in]', { timeout: 20000 }); }
    const pidF = await w.$eval('#pol-doc', (s) => s.value);
    await w.selectOption('#pol-qsel', ''); await w.waitForSelector('#pol-guide [data-pol-head]');
    await hw.pick('초소장 격파');
    await hw.setPlan(BOSS_ALLOY, '1');
    const domPlan = (await hw.line('#pol-guide', BOSS_ALLOY));
    await hw.saveNew('F01 초소장 1');
    const qF = await w.$eval('#pol-qsel', (s) => s.value);
    await w.click('#pol-tabs button:has-text("검토·공유")'); await w.waitForSelector('#cmp-q');
    await w.selectOption('#cmp-q', [qF]); await w.fill('#cmp-seeds', '3101'); await w.fill('#cmp-runs', '10');
    await w.click('#cmp-go');
    await w.waitForSelector('#cmp-res a[href^="#/results/run:"]', { timeout: 60000 });
    const rid = (await w.$eval('#cmp-res a[href^="#/results/run:"]', (x) => x.getAttribute('href'))).replace('#/results/run:', '');
    await waitRun(rid);
    await w.waitForSelector('#cmp-supply', { timeout: 120000 });
    const domSup = await w.$$eval('#cmp-supply tbody tr', (rs) => Object.fromEntries(rs.map((r) => [r.dataset.cand, Number(r.querySelector('[data-in-total]').textContent.trim())])));
    await w.fill('#st-by', '작업자'); await w.click('[data-st="review"]');
    await w.waitForSelector('#rv-bundle', { timeout: 20000 });
    const bid = await w.$eval('#rv-bundle', (x) => x.dataset.bundle);
    await hw.shot('F01_review_requested');
    // 검토자(다른 브라우저 세션)
    const cr = await mk(); const r = watch(await cr.newPage(), 'F01r'); const hr = H(r);
    await r.goto(BASE + '/#/policy/review'); await r.waitForSelector('#pol-doc', { timeout: 30000 });
    await r.selectOption('#pol-doc', pidF); await r.waitForSelector('#pol-meta:has-text("F01 초소장 1")', { timeout: 20000 });
    await r.waitForSelector('[data-st="final"]', { timeout: 20000 }); await r.waitForTimeout(1500);
    await r.evaluate((b) => sessionStorage.setItem(`growthsim.policy.bundle.last_light.${document.querySelector('#pol-doc').value}`, JSON.stringify({ id: b })), bid);
    await r.fill('#st-by', '검토자'); await r.click('[data-st="final"]');
    await r.waitForSelector('[data-pol-state="final"], [data-pol-err], #pol-conflict', { timeout: 20000 });
    if (!(await r.$('[data-pol-state="final"]'))) throw new Error('확정 실패: ' + (await hr.txt('[data-pol-err], #pol-conflict')));
    await r.waitForSelector('#rv-bundle #bx-json', { timeout: 20000 });
    const bidR = await r.$eval('#rv-bundle', (x) => x.dataset.bundle);
    check(bidR === bid, '[F01] 검토자가 같은 묶음 확정', `${bid} / ${bidR}`);
    await hr.shot('F01_final');
    const dl = async (pg, sel) => { const [d] = await Promise.all([pg.waitForEvent('download'), pg.click(sel)]); return fs.readFileSync(await d.path(), 'utf-8'); };
    const html = await dl(r, '#bx-html'), csv = await dl(r, '#bx-csv'), jtxt = await dl(r, '#bx-json');
    const js = JSON.parse(jtxt);
    const srvB = (await get(BASE, `/api/content-policy/bundle/${bid}?study=last_light`)).data;
    const pk = (await get(BASE, `/api/results/run:${rid}/pack?cand=P1`)).data;
    const cr2 = await (await fetch(BASE + '/api/content-policy/compare-result', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ run: rid }) })).json();
    const jRow = (js.rows || []).find((x) => x.content === 'b_region' && x.item === 'alloy_chip' && x.rule === 'R/b_region/first');
    const csvRows = parseCsv(csv.replace(/^\uFEFF/, ''));
    const hdr = csvRows[0];
    const cRow = csvRows.slice(1).find((c) => c[hdr.indexOf('콘텐츠 ID')] === 'b_region' && c[hdr.indexOf('품목 ID')] === 'alloy_chip' && c[hdr.indexOf('지급 규칙 ID')] === 'R/b_region/first');
    const vals = { dom: domPlan.plan, json: jRow && jRow.planned, csv: cRow && cRow[hdr.indexOf('계획 수량')], pack: ((pk.pack.reward_rules['R/b_region/first'] || {}).grant || {}).alloy_chip };
    check(String(vals.dom) === '1' && vals.json === 1 && vals.csv === '1' && vals.pack === 1, '[F01] 계획 1: 화면 = JSON = CSV = 실행 팩', JSON.stringify(vals));
    check(js.state === 'final' && srvB.state === 'final' && (js.run || {}).verified === true && !(js.labels || []).includes('실행 미검증'), '[F01] 확정 · 실행 검증 완료', JSON.stringify({ s: js.state, v: (js.run || {}).verified, l: js.labels }));
    check((js.run || {}).actual_sha === pk.sha256, '[F01] 묶음의 실행 해시 = 실행 팩 해시');
    const vs = ((js.run || {}).verdict || {}).supply || {};
    check(vs.in_total === domSup.P1 && vs.in_total === cr2.candidates.P1.supply.in_total, '[F01] 공급 유입 합계: 화면 = 서버 = 묶음', `${domSup.P1}/${cr2.candidates.P1.supply.in_total}/${vs.in_total}`);
    check(html.includes(bid) && !/<script/i.test(html) && /확정/.test(html), '[F01] HTML: 같은 묶음·스크립트 없음');
    check(JSON.stringify(srvB.rows) === JSON.stringify(js.rows) && srvB.content_sha === js.content_sha, '[F01] 다운로드 JSON = 서버 묶음');
    // 다른 앱(별도 데이터 폴더 서버)으로 가져오기
    if (!BASE2) { check(false, '[F01] 다른 앱 주소(BASE2) 없음'); } else {
      const c2 = await mk(); const o = watch(await c2.newPage(), 'F01o'); const ho = H(o);
      await o.goto(BASE2 + '/#/policy/review'); await o.waitForSelector('#pol-doc', { timeout: 30000 });
      const tmpd = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-imp-')); const f = path.join(tmpd, 'bundle.json'); fs.writeFileSync(f, jtxt);
      const docs0 = (await get(BASE2, '/api/content-policy/docs?study=last_light')).data.length;
      await o.setInputFiles('#imp-file', f);
      await o.waitForSelector('#imp-check', { timeout: 20000 });
      const docs1 = (await get(BASE2, '/api/content-policy/docs?study=last_light')).data.length;
      check(docs1 === docs0 && await o.isVisible('#imp-ok'), '[F01] 가져오기 미리보기: 쓰기 0건', `${docs0}→${docs1}`);
      await o.click('#imp-ok');
      await o.waitForFunction((n) => document.querySelectorAll('#pol-doc option').length > n, docs0, { timeout: 20000 });
      const newPid = await o.$eval('#pol-doc', (s) => s.value);
      const pay = (await get(BASE2, `/api/content-policy/doc/${newPid}?study=last_light`)).data;
      check(newPid !== pidF && pay.doc.review.state === 'draft', '[F01] 새 ID · 초안 상태로 가져옴', `${newPid} ${pay.doc.review.state}`);
      const qs = (await get(BASE2, `/api/content-policy/qplans?study=last_light&policy=${newPid}`)).data;
      const q2 = qs.length ? (await get(BASE2, `/api/content-policy/qplan/${qs[0].id}?study=last_light`)).data : null;
      check(q2 && q2.quantities.b_region && q2.quantities.b_region[BOSS_ALLOY] === 1, '[F01] 수량 계획 복원(초소장 1)', JSON.stringify(q2 && q2.quantities));
      // 다른 앱에서 다시 내보낸 JSON 행 = 원래 묶음 행
      const re = (await get(BASE2, `/api/content-policy/export?study=last_light&policy=${newPid}&qplan=${q2.id}&format=json`)).data;
      const key = (rows) => JSON.stringify((rows || []).map((x) => [x.content, x.rule, x.item, x.when, x.current, x.planned, x.status_key || x.status]).sort());
      check(key(re.rows) === key(js.rows), '[F01] 다른 앱 재출력 행 = 원래 묶음 행');
      fs.rmSync(tmpd, { recursive: true, force: true });
      await ho.shot('F01_imported');
      await c2.close();
    }
    await cr.close(); await cw.close();
  });

  await ctxA.close();
  for (const id of ['B01', 'B02', 'B03', 'B04', 'B05', 'B06', 'E01', 'E02', 'E03', 'F01']) if (!seen.has(id)) check(false, `[${id}] 실행되지 않음`);
  check(errors.length === 0, '브라우저 오류 없음', errors.slice(0, 6).join(' | '));
  console.log(`CASES ${[...seen].sort().join(',')}`);
  console.log(failed ? `FAILED ${failed}` : 'ALL OK');
  await browser.close();
  process.exit(failed ? 1 : 0);
})().catch(async (e) => {
  console.log('FAIL exception', e.stack);
  if (process.env.DBG) for (const [i, p] of pages.entries()) { try { if (!p.isClosed()) { await p.screenshot({ path: `${process.env.DBG}/fail_${i}.png` }); console.log('DBG', i, p.url(), ((await p.textContent('#app').catch(() => '')) || '').replace(/\s+/g, ' ').slice(0, 600)); } } catch (x) { /* 무시 */ } }
  process.exit(1);
});
