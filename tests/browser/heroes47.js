// 47차 R27 실제 브라우저 전체 흐름(1366×768, 클릭만): 시작 → 마영전 경제 원본 선택 → 시간표(로드맵) → 콘텐츠 → 품목 → 성장(자료 상태 칸)
// → 지도 → 자료 상태(전체 DB 검색·실행 가능 필터·제외 사유) → 기준 조건 실행 → 조건 바꿔 비교 실행 → 그래프 → 품목 바꾸기 → 원장(항등식)
// → 성장 정지·부족 → 전체 엑셀 받기 → 서버 재시작 → 같은 결과 다시 확인. 콘솔 오류·HTTP 5xx·화면 오류·빈 결과를 실패로 센다.
// 이 스크립트는 서버를 직접 띄운다(재시작 확인). 실행: PYTHON=python node tests/browser/heroes47.js  (tests/test_browser.py)
// 각 줄의 [H47-…] 꼬리표는 등록부(growthsim/web/consumers.py)와 tests/test_browser.py가 찾는다.
'use strict';
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const net = require('net');
const http = require('http');

const PY = process.env.PYTHON || 'python3';
const ROOT = path.resolve(__dirname, '..', '..');
const OUT = process.env.OUT || '';
const DATA = fs.mkdtempSync(path.join(os.tmpdir(), 'h47-'));
let failed = 0;
function check(ok, name, detail = '') {
  if (!ok) failed += 1;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`);
}
const freePort = () => new Promise((res) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); }); });
const ping = (base) => new Promise((res) => { http.get(base + '/api/health', (r) => { r.resume(); res(r.statusCode === 200); }).on('error', () => res(false)); });
async function startServer(port) {
  const env = { ...process.env, PYTHONPATH: ROOT, PYTHONDONTWRITEBYTECODE: '1' };
  const proc = spawn(PY, ['-m', 'growthsim', 'serve', '--host', '127.0.0.1', '--port', String(port), '--data-dir', DATA, '--workers', '2'],
    { cwd: ROOT, env, stdio: 'ignore' });
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 150; i += 1) { if (await ping(base)) return { proc, base }; await new Promise((r) => setTimeout(r, 200)); }
  throw new Error('서버가 뜨지 않음');
}
const stop = (proc) => new Promise((res) => { proc.once('exit', res); proc.kill('SIGTERM'); setTimeout(() => { try { proc.kill('SIGKILL'); } catch (e) { /* 이미 끝남 */ } }, 8000); });

async function waitDone(p) {
  for (let i = 0; i < 1200; i += 1) {
    if (await p.$('#ec-table')) return true;
    const st = await p.$eval('#ec-state', (e) => e.dataset.state).catch(() => null);
    if (st === 'error') return false;
    await p.waitForTimeout(250);
  }
  return false;
}

(async () => {
  const port = await freePort();
  let srv = await startServer(port);
  const BASE = srv.base;
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: OUT ? 2 : 1, acceptDownloads: true });
  const p = await ctx.newPage();
  const errors = [], http5 = [];
  p.on('pageerror', (e) => errors.push('pageerror ' + e.message));
  p.on('console', (m) => { if (m.type() === 'error' && !/^Failed to load resource: the server responded with a status of 4\d\d/.test(m.text())) errors.push('console ' + m.text()); });
  p.on('response', (r) => { if (r.status() >= 500) http5.push(`${r.status()} ${r.url()}`); });
  const txt = async (s) => ((await p.textContent(s)) || '').replace(/\s+/g, ' ');
  const shot = async (name) => { if (OUT) await p.screenshot({ path: `${OUT}/h47_${name}.png` }); };
  const noErrBox = async (where) => check(!(await p.$('.errbox#route-err')) && !(await p.$('#ec-err')), `[H47-FLOW] 화면 오류 없음: ${where}`);

  // 1 시작 → 마영전 경제 원본
  await p.goto(BASE + '/#/start');
  await p.waitForSelector('#start-rep', { timeout: 120000 });
  await p.click('#start-rep details summary');
  const btn = await p.$('[data-open-src="ex-heroes_kr"]');
  check(!!btn, '[H47-FLOW] 시작 화면에 마영전 경제 원본');
  await btn.click();
  await p.waitForSelector('#ec-structure', { timeout: 120000 });
  check((await p.$eval('#ec-src', (e) => e.value)) === 'ex-heroes_kr', '[H47-FLOW] 원본 = 마영전 KR 90~115 경제 실험');
  const subs = await p.$$eval('#subnav a', (els) => els.map((e) => e.textContent.trim()));
  check(subs.includes('자료 상태'), '[H47-STATUS] 원본 탭에 자료 상태', subs.join(','));
  // 47차 결함 3: 본문만 보던 검사가 바닥 안내의 「가상 게임 데이터」를 놓쳤다 → 보이는 화면 전체에서 찾는다
  const noVirtual = async (where) => { const all = await p.evaluate(() => document.body.innerText.replace(/\s+/g, ' ')); check(!/가설 데이터|가상 데이터|가상 게임|출시 게임 수치 아님/.test(all), `[H47-FLOW] 마영전 원본에 「가상 데이터」 안내 없음: ${where}`, (all.match(/.{20}가상.{20}/) || [''])[0]); };
  await p.waitForFunction(() => document.querySelector('#data-notice').textContent.includes('공식'));
  await noVirtual('개요');
  await noErrBox('개요'); await shot('01_home');

  // 2 시간표(로드맵) · 콘텐츠 · 품목 · 성장 · 지도
  await p.click('#subnav a[data-sub=time]'); await p.waitForSelector('.src-time, #src-time-empty');
  check((await p.$$('.src-time tbody tr')).length >= 3, '[H47-FLOW] 시간표(로드맵) 행');
  await p.click('#subnav a[data-sub=contents]'); await p.waitForSelector('#ec-contents');
  const nCont = (await p.$$('#ec-contents tbody tr')).length;
  check(nCont >= 20, '[H47-FLOW] 콘텐츠 표', String(nCont));
  await p.click('#subnav a[data-sub=items]'); await p.waitForSelector('.ec-items');
  const it = await txt('#ec-body');
  check(['골드', 'AP', '뉴에라의 강화석', '고급 강화의 비약', '봉인의 힘: 파편'].every((k) => it.includes(k)), '[H47-FLOW] 품목: 핵심 재료');
  check(!/hk_[0-9a-f]{6}|n47_/.test(it), '[H47-FLOW] 품목 화면에 내부 키 없음');
  const src0 = await p.$$eval('.ec-items tr[data-item-name]', (trs) => Object.fromEntries(trs.map((t) => [t.dataset.itemName, Number(t.cells[1].textContent)])));
  check(['AP', '봉인의 힘: 파편', '뉴에라의 강화석', '여명의 광석', '강화의 비약', '낙원의 강화석'].every((k) => src0[k] > 0), '[H47-FLOW] 교환·개봉·확률표로 얻는 재료도 얻는 곳이 0이 아님', JSON.stringify(src0).slice(0, 160));
  await noVirtual('품목');
  await p.click('#subnav a[data-sub=growth]'); await p.waitForSelector('.ec-sys');
  const st = await p.$$eval('.ec-stage [data-status]', (xs) => xs.map((x) => x.dataset.status));
  check(st.includes('official') && st.includes('assumed'), '[H47-FLOW] 성장 단계마다 공식 확인·가정 적용 구분', `${st.filter((x) => x === 'official').length}/${st.filter((x) => x === 'assumed').length}`);
  await shot('02_growth');
  await p.click('#subnav a[data-sub=map]'); await p.waitForSelector('#src-map-tree');
  check((await p.$$('#app input, #app select, #app textarea')).length === 0, '[H47-FLOW] 지도 = 조회 전용');
  await p.evaluate(() => { location.hash = '#/source/map/redmoon'; }); await p.waitForSelector('#src-map-path [data-draw]');
  const drawT = await p.$$eval('#src-map-path [data-draw] b', (xs) => xs.map((x) => x.textContent));
  check(drawT.length >= 2 && drawT.every((x) => /평균 0\.\d*[1-9]|평균 [1-9]/.test(x)), '[H47-FLOW] 채광 확률표가 수량 0이 아니라 평균 수량으로 보임', drawT.slice(0, 3).join(' / '));
  const shard = await p.evaluate(async () => (await (await fetch('/api/econ/overview?source=ex-heroes_kr')).json()).items.find((i) => i.name === '봉인의 힘: 파편').key);
  await p.evaluate((k) => { location.hash = `#/source/map/redmoon/${k}`; }, shard); await p.waitForSelector('#src-map-item');
  check((await p.$$('#src-map-item [data-src-conv]')).length > 0, '[H47-FLOW] 지도에 교환으로 얻는 곳 표시');
  await noErrBox('지도');

  // 3 자료 상태: 전체 DB 검색 · 실행 가능 필터 · 제외 사유
  await p.click('#subnav a[data-sub=status]'); await p.waitForSelector('#ds-sum');
  const sum = await p.evaluate(async () => (await fetch('/api/econ/status?source=ex-heroes_kr')).json());
  const rowsSum = await p.$$eval('#ds-sum tbody tr', (trs) => trs.map((t) => [t.dataset.area, Number(t.cells[1].textContent), Number(t.cells[2].textContent)]));
  check(sum.available && rowsSum.every(([a, n, r]) => sum.summary[a].total === n && sum.summary[a].runnable === r), '[H47-STATUS] 화면 요약 = 서버 자료 상태', JSON.stringify(rowsSum));
  check(sum.summary['품목'].total >= 840 && sum.summary['콘텐츠'].total >= 78 && sum.summary['성장 단계'].total >= 722, '[H47-STATUS] 공식 DB 전체(품목·콘텐츠·성장 단계)', JSON.stringify(Object.fromEntries(Object.entries(sum.summary).map(([a, x]) => [a, x.total]))));
  await p.fill('#ds-q', '강화의 비약'); await p.waitForFunction(() => document.querySelector('#ds-count'));
  const hit = await txt('#ds-rows');
  check(hit.includes('강화의 비약') && hit.includes('추가 입력 필요'), '[H47-STATUS] 이름으로 찾기 → 상태·필요한 입력', hit.slice(0, 120));
  await p.fill('#ds-q', '');
  await p.selectOption('#ds-run', 'y'); await p.waitForTimeout(100);
  const runN = Number(await p.getAttribute('#ds-count', 'data-n'));
  check(runN === Object.values(sum.summary).reduce((a, x) => a + x.runnable, 0), '[H47-STATUS] 실행 가능만 필터', String(runN));
  await p.selectOption('#ds-run', 'n'); await p.waitForTimeout(100);
  const unused = await p.$$eval('#ds-table tbody tr', (trs) => trs.map((t) => t.cells[5].textContent.trim()));
  check(unused.length > 0 && unused.every((x) => x.length > 0), '[H47-STATUS] 실행에 안 쓰는 행마다 제외 사유');
  check((await p.$$('#ds-norm tbody tr')).length >= 5, '[H47-STATUS] 정규화 전후 표');
  check(sum.summary['레시피'].total === 338 && sum.summary['전리품'].total === 486, '[H47-STATUS] 레시피 338 · 전리품 486줄', JSON.stringify([sum.summary['레시피'], sum.summary['전리품']]));
  check((await p.$$('#ds-growth tbody tr')).length >= 17 && (await p.$$('#ds-official tbody tr')).length === 286 && (await p.$$('#ds-held tbody tr')).length > 0, '[H47-STATUS] 성장 시스템 검토 · 공식 검산 · 보류 사유');
  await shot('03_status'); await noErrBox('자료 상태');

  // 3-1 가정값 바꾸기: 자료 상태 → 새 조건 → 직접 값 → 실행 전 확인 → 기준값으로 되돌리기 → 전리품 가정
  await p.click('[data-asm-exp="clear_per_day_raid"]'); await p.waitForSelector('.ec-chg[data-kind="assume"]');
  await p.selectOption('.ec-chg [data-c="level"]', '직접'); await p.waitForSelector('.ec-chg [data-c="value"]');
  await p.fill('.ec-chg [data-c="value"]', '2');
  await p.click('#ec-preview'); await p.waitForSelector('#ec-custom .ec-applied');
  const asmT = await txt('#ec-custom .ec-applied');
  check(/1 → 2/.test(asmT), '[H47-RUN] 가정값을 직접 바꾸면 연결된 보상 횟수가 1 → 2', asmT.slice(0, 160));
  await p.click('[data-reset-asm]'); await p.waitForFunction(() => document.querySelector('.ec-chg [data-c="level"]').value === '기준');
  await p.click('#ec-preview'); await p.waitForSelector('#ec-custom .ec-applied');
  check((await txt('#ec-custom .ec-applied')).includes('바뀌는 값 없음'), '[H47-RUN] 기준값으로 되돌리면 바뀌는 값 없음');
  await p.click('[data-add-chg$="|loot"]'); await p.waitForSelector('.ec-chg[data-kind="loot"]');
  await p.fill('.ec-chg [data-c="qty"]', '2'); await p.fill('.ec-chg [data-c="chance"]', '0.5');
  await p.click('#ec-preview'); await p.waitForSelector('#ec-custom .ec-applied');
  check((await txt('#ec-custom .ec-applied')).includes('2@0.5'), '[H47-RUN] 전리품 수량·확률 가정 입력');
  const ik = (await txt('#ec-body')).match(/.{0,40}(hk_[0-9a-f]{6}|n47_).{0,20}/g) || []; check(!ik.length, '[H47-RUN] 실험 화면(조건·실행 전 확인)에 내부 키 없음', JSON.stringify(ik.slice(0, 6)));
  const gw = await p.$eval('#ec-explist .ec-cgrow', (e) => e.getBoundingClientRect().width); check(gw >= 90, '[H47-RUN] 추가 성장 칸이 세로로 눌리지 않음', String(gw));
  await shot('03b_assume');
  await p.click('[data-del-cust]'); await p.waitForFunction(() => !document.querySelector('.ec-cust'));

  // 4 실험: 기준 조건 실행 → 조건 바꿔 비교 실행
  await p.click('nav.mainnav a[data-main=exp]'); await p.waitForSelector('#ec-explist');
  check((await p.$$('#ec-explist [data-exp]')).length >= 18, '[H47-RUN] 기본 실험 조건 18개 이상');
  await p.click('#ec-none'); await p.waitForSelector('#ec-explist');
  await p.check('[data-exp="C01"]');
  await p.click('#ec-adv summary'); await p.fill('#ec-samples', '2');
  await p.click('#ec-run');
  check(await waitDone(p), '[H47-RUN] 기준 조건 실행 완료');
  const job1 = (await p.evaluate(() => location.hash)).split('/').pop();
  await p.click('nav.mainnav a[data-main=exp]'); await p.waitForSelector('#ec-explist');
  await p.click('#ec-none'); await p.waitForSelector('#ec-explist');
  for (const k of ['C01', 'C05', 'C11']) await p.check(`[data-exp="${k}"]`);
  await p.click('#ec-adv summary').catch(() => {}); await p.fill('#ec-samples', '2');
  await p.click('#ec-run');
  check(await waitDone(p), '[H47-RUN] 비교 실행(기준·골드 +20%·신규 반복 파밍) 완료');
  const job = (await p.evaluate(() => location.hash)).split('/').pop();
  check(job !== job1, '[H47-RUN] 비교 실행은 새 결과');
  const res = await p.evaluate(async (j) => (await fetch(`/api/econ/result?job=${j}`)).json(), job);
  check(res.rows && res.rows.length === 3 && res.rows.every((r) => r.prod > 0), '[H47-RUN] 빈 결과 아님(3조건 모두 생산 > 0)', JSON.stringify((res.rows || []).map((r) => r.prod)));
  const g = Object.fromEntries(res.rows.map((r) => [r.key, r]));
  // 골드 +20%는 생산이 늘어야 한다. 신규 반복 파밍은 하루 시간을 나눠 쓰므로 늘거나 줄 수 있다(달라지기만 하면 된다)
  check(g.C05.prod > g.C01.prod && g.C11.prod !== g.C01.prod, '[H47-RUN] 조건 바꾸면 골드 생산이 달라짐', `${g.C01.prod} / ${g.C05.prod} / ${g.C11.prod}`);
  const table1 = await p.$$eval('#ec-table tbody tr', (trs) => trs.map((t) => [t.dataset.cond, t.querySelector('[data-col=prod]').textContent.trim(), t.querySelector('[data-col=stock]').textContent.trim()]));
  check(!!(await p.$('#ec-effects')), '[H47-RUN] 기준 대비 효과 요약');
  await shot('04_table');

  // 5 그래프 · 품목 바꾸기 · 원장 · 성장 정지
  await p.click('[data-tab=flow]'); await p.waitForSelector('#ec-ch-cum');
  check((await p.$$('#ec-ch-cum polyline')).length >= 4, '[H47-FLOW] 시간 흐름 그래프(조건별 생산·소비)');
  await shot('05_flow');
  await p.click('[data-tab=table]'); await p.waitForSelector('#ec-item');
  const stoneKey = await p.$$eval('#ec-item option', (os2) => (os2.find((o) => o.textContent.trim() === '뉴에라의 강화석') || {}).value);
  check(!!stoneKey, '[H47-FLOW] 품목 선택에 뉴에라의 강화석');
  await p.selectOption('#ec-item', stoneKey); await p.waitForFunction((k) => document.querySelector('#ec-item') && document.querySelector('#ec-item').value === k && document.querySelector('#ec-table'), stoneKey);
  const stoneRows = await p.$$eval('#ec-table tbody tr', (trs) => trs.length);
  check(stoneRows === 3, '[H47-FLOW] 품목을 바꿔도 3조건 비교표');
  await p.click('[data-tab=ledger]'); await p.waitForSelector('#ec-ledger', { timeout: 60000 });
  const idt = await txt('#ec-identity');
  check(idt.includes('✓') && idt.includes('초기 보유량') && idt.includes('콘텐츠 생산량'), '[H47-LEDGER] 원장 항등식(8개 흐름) 성립', idt.slice(0, 160));
  await shot('06_ledger');
  await p.click('[data-tab=stall]'); await p.waitForSelector('.ec-stall');
  const stall = await txt('#ec-tab');
  check(stall.includes('부족으로 정지') && stall.includes('뉴에라의 강화석'), '[H47-STALL] 성장 정지·부족: 상태·품목·부족량');
  await shot('07_stall');

  // 6 전체 엑셀 받기
  const [dl] = await Promise.all([p.waitForEvent('download'), p.click('#ec-xlsx')]);
  const f = path.join(DATA, 'export.xlsx'); await dl.saveAs(f);
  const zip = fs.readFileSync(f);
  check(zip.length > 1000 && zip.slice(0, 2).toString() === 'PK', '[H47-EXPORT] 전체 결과 엑셀 받기', String(zip.length));
  check(errors.length === 0, '[H47-FLOW] 콘솔 오류 없음', errors.join(' | '));
  check(http5.length === 0, '[H47-FLOW] HTTP 5xx 없음', http5.join(' | '));

  // 7 서버 재시작 → 같은 결과
  await stop(srv.proc);
  srv = await startServer(port);
  await p.goto(`${BASE}/#/result/${job}`);
  await p.reload();                                  // 새 문서(화면 메모리 없이 서버 기록에서 다시 그림)
  await p.waitForSelector('#ec-table', { timeout: 120000 });
  const res2 = await p.evaluate(async (j) => (await fetch(`/api/econ/result?job=${j}`)).json(), job);
  check(JSON.stringify(res2.rows) === JSON.stringify(res.rows), '[H47-RESTART] 재시작 뒤 같은 결과(서버)');
  const table2 = await p.$$eval('#ec-table tbody tr', (trs) => trs.map((t) => [t.dataset.cond, t.querySelector('[data-col=prod]').textContent.trim(), t.querySelector('[data-col=stock]').textContent.trim()]));
  check(JSON.stringify(table2) === JSON.stringify(table1), '[H47-RESTART] 재시작 뒤 같은 비교표(화면)', JSON.stringify(table2));
  await shot('08_restart');
  check(errors.length === 0 && http5.length === 0, '[H47-RESTART] 재시작 뒤 콘솔·HTTP 오류 없음', errors.concat(http5).join(' | '));

  await browser.close();
  await stop(srv.proc);
  fs.rmSync(DATA, { recursive: true, force: true });
  console.log(failed ? `FAILED ${failed}` : 'ALL OK');
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.log('FAIL exception', e && e.stack); process.exit(1); });
