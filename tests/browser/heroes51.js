// 51차 제품 화면 전체 흐름(1366×768): 시작 화면(마영전 원본만) → 비시즌 경로 A 실행 → 성장 순서표 → 줄 상세(누적 달성 곡선·주간 수령·품목 수지·교환 양쪽) →
// 원본 엑셀 행 → 막힌 표본의 원장 → 화면에서 상점 가격 하나만 바꾼 비교 → 인장 가격을 고친 엑셀 올리기 → 다시 실행 → 구매 수·재고·원장 변동 →
// 원본 내보내기·다시 불러오기 → 결과 엑셀 → 서버 재시작 → 같은 결과. 콘솔 오류·HTTP 5xx를 실패로 센다. 서버는 스크립트가 직접 띄운다(운영 자료를 쓰지 않는다).
// 화면 수치는 서버 값과, 원장 합계는 화면이 아니라 원장 API의 행을 직접 더해 견준다. [H51-…] 꼬리표는 등록부와 tests/test_browser.py가 찾는다.
'use strict';
const { chromium } = require('playwright');
const { spawn, execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const net = require('net');
const http = require('http');

const PY = process.env.PYTHON || 'python3';
const ROOT = path.resolve(__dirname, '..', '..');
const OUT = process.env.OUT || '';
const N = Number(process.env.N || 12);
const DATA = process.env.DATA || fs.mkdtempSync(path.join(os.tmpdir(), 'h51-'));
const A = 'ex-heroes_kr_route_a';
let failed = 0;
function check(ok, name, detail = '') { if (!ok) failed += 1; console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`); }
const freePort = () => new Promise((res) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); }); });
const ping = (base) => new Promise((res) => { http.get(base + '/api/health', (r) => { r.resume(); res(r.statusCode === 200); }).on('error', () => res(false)); });
async function startServer(port) {
  const env = { ...process.env, PYTHONPATH: ROOT, PYTHONDONTWRITEBYTECODE: '1' };
  const proc = spawn(PY, ['-m', 'growthsim', 'serve', '--host', '127.0.0.1', '--port', String(port), '--data-dir', DATA, '--workers', '2'], { cwd: ROOT, env, stdio: 'ignore' });
  const base = `http://127.0.0.1:${port}`;
  process.on('exit', () => { try { proc.kill('SIGKILL'); } catch (e) { /* 이미 끝남 */ } });    // 중간에 실패해도 띄운 서버를 남기지 않는다
  for (let i = 0; i < 150; i += 1) { if (await ping(base)) return { proc, base }; await new Promise((r) => setTimeout(r, 200)); }
  throw new Error('서버가 뜨지 않음');
}
const stop = (proc) => new Promise((res) => { proc.once('exit', res); proc.kill('SIGTERM'); setTimeout(() => { try { proc.kill('SIGKILL'); } catch (e) { /* 이미 끝남 */ } }, 8000); });

(async () => {
  const port = await freePort();
  let srv = await startServer(port);
  const BASE = srv.base;
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: OUT ? 2 : 1, acceptDownloads: true });
  const p = await ctx.newPage();
  p.setDefaultTimeout(90000);
  const errors = [], http5 = [];
  p.on('pageerror', (e) => errors.push('pageerror ' + e.message));
  p.on('console', (m) => { if (m.type() === 'error' && !/^Failed to load resource: the server responded with a status of 4\d\d/.test(m.text())) errors.push('console ' + m.text()); });
  p.on('response', (r) => { if (r.status() >= 500) http5.push(`${r.status()} ${r.url()}`); });
  const txt = async (s) => ((await p.textContent(s)) || '').replace(/\s+/g, ' ').trim();
  const shot = async (name, sel) => { if (!OUT) return; const o = { path: `${OUT}/${name}.png` }; if (sel) await (await p.$(sel)).screenshot(o); else await p.screenshot(o); };
  const get = (u) => p.evaluate(async (x) => (await fetch(x)).json(), u);
  const ko = (v, d = 0) => Number(v).toLocaleString('ko-KR', { maximumFractionDigits: d });
  const hash = () => p.evaluate(() => location.hash.split('/')[2]);
  const pickRun = async (keys) => {
    await p.click('nav.mainnav a[data-main=exp]'); await p.waitForSelector('#tp-run');
    const o = await get(`/api/tempo/overview?source=${await p.$eval('#ec-src', (e) => e.value)}`);
    await p.click('#ec-none');
    for (const k of keys) { await p.waitForSelector(`[data-exp="${k}"]`); await p.check(`[data-exp="${k}"]`); }
    await p.fill('#tp-samples', String(N));
    for (const c of o.cohorts) { const b = await p.$(`[data-tp-cohort="${c.key}"]`); if ((await b.isChecked()) !== (c.key === 'base_120')) await b.click(); }
    const old = await p.evaluate(() => location.hash);
    await p.click('#tp-plan'); await p.waitForSelector('#tp-planbox'); await p.click('#tp-go');
    await p.waitForFunction((h) => (location.hash !== h && location.hash.startsWith('#/result/t-') && document.querySelector('#st-table')) || (document.querySelector('#tp-state') || { dataset: {} }).dataset.state === 'error', old, { timeout: 120000 + N * 6000 });
    return hash();
  };
  // 한글 이름은 내용과 함께 넘긴다(시험 컨테이너의 크롬은 UTF-8 로캘이 아니라 한글 경로를 열지 못한다)
  const xlsx = (name, buffer) => ({ name, mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', buffer });
  // 원장 API의 행을 직접 더한다: 교환 한 종류의 횟수·낸 양, 그 품목의 마지막 잔고
  const deals = async (rid, cond, idx, item, src) => {
    const L = await get(`/api/tempo/ledger?run=${rid}&cond=${cond}&cohort=base_120&idx=${idx}&item=${encodeURIComponent(item)}`), rows = L.rows.filter((r) => r.source === src);
    return { ok: L.identity_ok, n: rows.length, paid: rows.reduce((a, r) => a + r.out, 0), each: [...new Set(rows.map((r) => r.out))], left: L.rows.length ? L.rows[L.rows.length - 1].after : 0, rows: L.rows.length };
  };

  // 1 시작 화면: 마영전 원본만, 대표 결과는 51차 두 경로
  await p.goto(BASE + '/#/start'); await p.waitForSelector('#start-rep');
  const src0 = await get('/api/roadmap/sources');
  check(src0.sources.length > 0 && src0.sources.every((s) => s.id.startsWith('ex-heroes_kr')), '[H51-START] 원본 목록에 마영전 원본만', src0.sources.map((s) => s.id).join(' '));
  check(src0.sources[0].id === A && !/마지막 등대|잿빛|표류/.test(await txt('body')), '[H51-START] 첫 원본은 비시즌 경로 A, 가상 게임 이름이 화면에 없음');
  await shot('01_start');

  // 2 경로 A 실행: 50차 기준안 다시 계산과 통합안
  await p.click(`.start-first button[data-open-src="${A}"]`);
  await p.waitForFunction((x) => document.querySelector('#ec-src') && document.querySelector('#ec-src').value === x && document.querySelector('#tp-go'), A);
  const rid = await pickRun(['F00', 'N01']);
  check(/^t-/.test(rid), '[H51-RUN] 두 조건 본 실행 경로로 실행', `${rid} · ${N}명`);

  // 3 성장 순서표
  const q = (c, ref) => `/api/tempo/result?run=${rid}&cond=${c}&cohort=base_120${ref ? `&ref=${ref}` : ''}`;
  await p.selectOption('#tp-f-cond', 'N01').catch(() => null);
  await p.waitForFunction(() => document.querySelector('#st-card') && /통합안/.test(document.querySelector('#st-card').textContent));
  const R = await get(q('N01')), S = R.summary.steps;
  const head = await txt('#st-table thead');
  check(['챕터', '성장 조건', '목표 분', '전체 N', '기한 내 달성률', '달성자 평균', 'P50', 'P90', 'P95', '미달', '경과일', '최장 무투자', '주요 정체 이유'].every((x) => head.includes(x)), '[H51-STEP] 순서표 열', head);
  const T = await p.$$eval('#st-table .st-row', (trs) => trs.map((t) => [t.dataset.goal, [...t.cells].map((c) => c.textContent.replace(/\s+/g, ' ').trim())]));
  check(T.length === S.rows.length && T.every(([k], i) => k === S.rows[i].key) && S.rows.every((r, i) => !i || r.plan >= S.rows[i - 1].plan), '[H51-STEP] 한 줄 = 성장 목표 하나, 목표 분 순서', `${T.length}줄`);
  check(S.rows.every((r, i) => T[i][1][4] === ko(r.n) && r.n === N && (r.time.play.p50 == null ? T[i][1][7].includes('미도달') : T[i][1][7].startsWith(ko(r.time.play.p50)))), '[H51-STEP] 분모는 전체 표본, P50 = 서버 값');
  check(S.rows.every((r, i) => (r.time.play.achieved < Math.ceil(N * 0.95) ? T[i][1][9].includes('미도달') : !T[i][1][9].includes('미도달'))), '[H51-STEP] 95%가 이루지 못한 줄의 P95는 미도달');
  check(S.rows.every((r, i) => { const d = r.time.day; return ['p50', 'p90'].every((k, j) => { const c = T[i][1][11].split(' · ')[j]; return d[k] == null ? c.includes('미도달') : c === ko(d[k]); }); }), '[H51-STEP] 경과일 P50 · P90 = 서버 값', T[0][1][11]);
  check(S.rows.every((r) => r.miss === N - r.time.play.achieved && Object.values(r.state).reduce((a, b) => a + b, 0) >= r.miss), '[H51-STEP] 미달 수 = 전체 − 달성자');
  check(!/hk_[0-9a-f]{6}|n47_|@\d|_t\b/.test(await txt('#st-card')), '[H51-STEP] 내부 키가 화면에 없음');
  await shot('02_steps', '#st-card');

  // 4 줄 상세: 교환 거래가 있는 첫 줄을 연다
  let goal = null, D = null;
  for (const r of S.rows) { const d = await get(`/api/tempo/step?run=${rid}&goal=${encodeURIComponent(r.key)}&cond=N01&cohort=base_120`); if (d.main.flow && d.main.flow.conv.some((c) => c.pay.length && c.get.length) && d.main.weekly.length && d.slow.length) { goal = r.key; D = d; } if (goal && r.plan > 1500) break; }
  check(!!goal, '[H51-ROW] 교환·주간 수령·막힌 표본이 있는 목표', goal && D.main.row.name);
  await p.click(`.st-row[data-goal="${goal}"]`); await p.waitForSelector('#st-detail');
  const cv = await txt('#st-curve');
  check((await p.$$('#st-curve svg')).length > 0 && /\d주/.test(cv) && (D.main.row.plan == null || cv.includes(`목표 ${ko(D.main.row.plan)}분`)), '[H51-ROW] 누적 달성률 곡선에 목표선과 주간 수령 시점');
  check(D.main.flow.bad === 0 && (await txt('#st-detail')).includes('모든 표본에서 맞음'), '[H51-ROW] 품목별 시작 재고 + 유입 − 유출 = 기말 재고');
  check((await p.$$('#st-flow tbody tr')).length > 0 && (await p.$$eval('#st-flow tfoot', (x) => x.length)) === 0, '[H51-ROW] 품목마다 한 줄, 단위가 다른 품목을 더한 합계 줄 없음');
  check(D.main.row.rep.reduce((a, [, n]) => a + n, 0) === D.main.row.stalled, '[H51-ROW] 대표 원인의 합 = 멈춘 표본', JSON.stringify(D.main.row.rep));
  const cvRow = await txt('#st-conv tbody tr');
  check(cvRow.length > 0 && (await p.$$eval('#st-conv tbody tr', (trs) => trs.every((t) => t.cells[2].textContent.trim() !== ''))), '[H51-ROW] 교환의 낸 것과 받은 것', cvRow.slice(0, 120));
  await p.click('#st-conv [data-row-key]'); await p.waitForSelector('#st-row');
  check(/\d+행/.test(await txt('#st-row')), '[H51-ROW] 교환에서 원본 엑셀 행으로 이동', (await txt('#st-row')).slice(0, 110));
  await shot('03_detail', '#st-detail');
  await p.click('#st-row-close'); await p.waitForFunction(() => !document.querySelector('#st-row'));

  // 5 막힌 표본의 원장
  await p.click('#st-slow button'); await p.waitForSelector('#tp-led');
  check((await txt('#tp-led')).includes('전체 수지 맞음') && (await p.$$('#tp-led-rows tbody tr')).length > 3, '[H51-LEDGER] 막힌 표본의 거래', (await txt('#tp-led .row')).slice(0, 90));
  await p.click('#tp-led-rows [data-row-key]'); await p.waitForSelector('#st-row');
  check((await txt('#st-row')).length > 10, '[H51-LEDGER] 거래에서 원본 행으로 이동', (await txt('#st-row')).slice(0, 90));
  for (const id of ['#st-gates', '#st-shop', '#st-evidence', '#st-play']) check((await p.$(id)) !== null, `[H51-LEDGER] ${id} 표시`);
  await p.click('#st-evidence > summary');
  const ev = await p.$$eval('#st-evidence tbody tr', (trs) => trs.map((t) => [t.dataset.evKey, t.dataset.evStatus, t.cells[6].textContent, t.cells[3].textContent]));
  check(ev.some((e) => e[1] === 'OFFICIAL') && ev.filter((e) => e[1] === 'UNVERIFIED').length > 0, '[H51-LEDGER] 근거 상태(공식·미확인)를 나눠 표시', `${ev.length}개 · 미확인 ${ev.filter((e) => e[1] === 'UNVERIFIED').length}`);
  await shot('04_evidence', '#st-evidence');

  // 6 화면에서 상점 가격 하나만 바꾼 비교
  const names = (await get(`/api/tempo/overview?source=${A}`)), chs = R.summary.chapters;
  let lev = null, ch = null;
  for (const c of chs) { const s = await get(`/api/tempo/segment?run=${rid}&ch=${c.key}&cond=N01&cohort=base_120`); const l = s.levers.flatMap((x) => x.prices).find((x) => x.target === 'seal_box' && x.mean); if (l) { lev = l; ch = c.key; break; } }
  check(!!lev && !!names.conds.length, '[H51-PRICE] 인장 상점 가격이 바꿀 수 있는 값에 있음', lev && `${lev.name} ${lev.item_name} ${lev.qty}`);

  // 7 엑셀에서 인장 가격 1 → 200 (원본 파일은 그대로 두고 복사본을 올린다)
  const f0 = path.join(ROOT, 'packs', 'workbook', 'heroes_kr_route_a_51.xlsx'), f1 = path.join(DATA, 'seal200.xlsx');
  execFileSync(PY, ['-c', 'import sys; sys.path[:0]=[sys.argv[1], sys.argv[1]+"/tools"]\nfrom xledit import Book\nb=Book(open(sys.argv[2],"rb").read()); b.update("conv_lines", {"conv":"seal_box","item":sys.argv[4]}, qty=200); open(sys.argv[3],"wb").write(b.save())', ROOT, f0, f1, lev.item], { env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' } });
  await p.goto(BASE + '/#/start'); await p.waitForSelector('#start-rep');
  await p.setInputFiles('#ec-up', xlsx('인장 가격 200.xlsx', fs.readFileSync(f1))); await p.waitForSelector('#ec-structure', { timeout: 120000 });
  const up = await p.$eval('#ec-src', (e) => e.value);
  check(/^u-/.test(up), '[H51-PRICE] 가격을 고친 엑셀이 새 원본으로 열림', up);
  const rid2 = await pickRun(['N01']);
  const b0 = [], b1 = [];
  for (let i = 0; i < Math.min(N, 6); i += 1) { b0.push(await deals(rid, 'N01', i, lev.item, 'seal_box')); b1.push(await deals(rid2, 'N01', i, lev.item, 'seal_box')); }
  const sum = (xs, k) => xs.reduce((a, x) => a + x[k], 0);
  check([...b0, ...b1].every((x) => x.ok), '[H51-PRICE] 두 실행 모두 원장 수지 맞음');
  check(b0.some((x) => x.n) && b0.every((x) => x.each.every((v) => v === 1)) && b1.every((x) => x.each.every((v) => v === 200)), '[H51-PRICE] 한 번에 내는 인장 1 → 200', `${JSON.stringify(b0.map((x) => x.each))} → ${JSON.stringify(b1.map((x) => x.each))}`);
  check(sum(b1, 'n') < sum(b0, 'n') && JSON.stringify(b0.map((x) => x.left)) !== JSON.stringify(b1.map((x) => x.left)), '[H51-PRICE] 구매 수·인장 재고가 달라짐', `구매 ${sum(b0, 'n')} → ${sum(b1, 'n')} · 남은 인장 ${sum(b0, 'left')} → ${sum(b1, 'left')}`);

  // 8 고친 원본 내보내기 → 다시 불러오기, 결과 엑셀
  const raw = Buffer.from(await p.evaluate(async (u) => { const b = new Uint8Array(await (await fetch(u)).arrayBuffer()); let s = ''; b.forEach((x) => { s += String.fromCharCode(x); }); return btoa(s); }, `/api/roadmap/file/${up}.xlsx`), 'base64');
    await p.goto(BASE + '/#/start'); await p.waitForSelector('#start-rep'); await p.setInputFiles('#ec-up', xlsx('내보낸 원본.xlsx', raw)); await p.waitForSelector('#ec-structure', { timeout: 120000 });
  const up2 = await p.$eval('#ec-src', (e) => e.value), pl = await p.evaluate(async ([s, n]) => (await fetch('/api/tempo/plan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ source: s, keys: ['N01'], cohorts: ['base_120'], samples: n }) })).json(), [up2, N]);
  check(pl.stored === N && pl.todo === 0, '[H51-XLSX] 내보낸 원본을 다시 넣으면 같은 실행(다시 돌릴 표본 0)', JSON.stringify({ stored: pl.stored, todo: pl.todo }));
  await p.goto(`${BASE}/#/result/${rid}`); await p.waitForSelector('#st-table');
  const [dl] = await Promise.all([p.waitForEvent('download'), p.click('#tp-xlsx')]);
  const xf = path.join(DATA, dl.suggestedFilename()); await dl.saveAs(xf);
  const sheets = execFileSync(PY, ['-c', 'import sys,zipfile,re; z=zipfile.ZipFile(sys.argv[1]); print("|".join(re.findall(r\'<sheet [^>]*name="([^"]+)"\', z.read("xl/workbook.xml").decode())))', xf]).toString().trim();
  check(/성장순서표/.test(sheets) && /규칙근거/.test(sheets) && /교환양쪽/.test(sheets), '[H51-XLSX] 결과 엑셀에 성장 순서·근거 시트', sheets);

  // 9 서버 재시작 → 같은 결과
  const step = `/api/tempo/step?run=${rid}&goal=${encodeURIComponent(goal)}&cond=N01&cohort=base_120`, was = JSON.stringify([(await get(q('N01', 'F00'))).summary, await get(step)]);
  await stop(srv.proc); srv = await startServer(port);
  await p.goto(`${BASE}/#/result/${rid}`); await p.reload(); await p.waitForSelector('#st-table');
  check(JSON.stringify([(await get(q('N01', 'F00'))).summary, await get(step)]) === was, '[H51-RESTART] 재시작 뒤 순서표·상세가 같음');
  const bad = await p.evaluate(async (u) => (await fetch(u)).status, `/api/tempo/step?run=${rid}&goal=none&cond=N01&cohort=base_120`);
  check(bad >= 400 && bad < 500 && JSON.stringify(await get(step)) === JSON.stringify(JSON.parse(was)[1]), '[H51-RESTART] 없는 목표는 거부하고 앞 결과는 그대로', String(bad));
  check(await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), '화면이 가로로 넘치지 않음');

  check(errors.length === 0, '콘솔 오류 없음', errors.slice(0, 3).join(' | '));
  check(http5.length === 0, 'HTTP 5xx 없음', http5.slice(0, 3).join(' | '));
  await browser.close(); await stop(srv.proc);
  if (!process.env.DATA) fs.rmSync(DATA, { recursive: true, force: true });
  console.log(failed ? `FAILED ${failed}` : 'ALL OK');
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.log('FAIL 예외', e.stack || e); console.log('FAILED'); process.exit(1); });
