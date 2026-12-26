// 53차 강화 설계(본편). 공통 동선은 enhance_steps.js. 여기서는 저장·판 충돌·끊김·경로 적용·원장·대체 복제·엑셀·재시작·휴대폰을 본다. 경로 표본은 시험용으로 줄인다(요청의 samples만 바꾼다).
'use strict';
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const net = require('net');
const http = require('http');
const steps = require('./enhance_steps.js');

const PY = process.env.PYTHON || 'python3', ROOT = path.resolve(__dirname, '..', '..'), OUT = process.env.OUT || '', N = Number(process.env.N || 6);
const DATA = process.env.DATA || fs.mkdtempSync(path.join(os.tmpdir(), 'h53-'));
let failed = 0;
function check(ok, name, detail = '') { if (!ok) failed += 1; console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`); }
const freePort = () => new Promise((res) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); }); });
const ping = (base) => new Promise((res) => { http.get(base + '/api/health', (r) => { r.resume(); res(r.statusCode === 200); }).on('error', () => res(false)); });
async function startServer(port) {
  const proc = spawn(PY, ['-m', 'growthsim', 'serve', '--host', '127.0.0.1', '--port', String(port), '--data-dir', DATA, '--workers', '2'], { cwd: ROOT, env: { ...process.env, PYTHONPATH: ROOT, PYTHONDONTWRITEBYTECODE: '1' }, stdio: 'ignore' });
  process.on('exit', () => { try { proc.kill('SIGKILL'); } catch (e) { /* 이미 끝남 */ } });
  for (let i = 0; i < 150; i += 1) { if (await ping(`http://127.0.0.1:${port}`)) return proc; await new Promise((r) => setTimeout(r, 200)); }
  throw new Error('서버가 뜨지 않음');
}
const stop = (proc) => new Promise((res) => { proc.once('exit', res); proc.kill('SIGTERM'); setTimeout(() => { try { proc.kill('SIGKILL'); } catch (e) { /* 이미 끝남 */ } }, 8000); });

(async () => {
  const port = await freePort(), BASE = `http://127.0.0.1:${port}`;
  let srv = await startServer(port);
  const b = await chromium.launch(), ctx = await b.newContext({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: OUT ? 2 : 1, acceptDownloads: true });
  let answer = '';
  const wire = (q) => { q.on('dialog', (d) => (d.type() === 'prompt' ? d.accept(answer) : d.accept())); q.on('pageerror', (e) => check(false, '화면 오류', e.message)); };
  const p = await ctx.newPage(); wire(p);
  const shot = async (n, q = p) => { if (OUT) await q.screenshot({ path: path.join(OUT, `${n}.png`) }); };
  const get = (u) => p.evaluate(async (x) => (await fetch(x)).json(), u);
  await p.route('**/api/enhance/apply', (r) => r.continue({ postData: JSON.stringify({ ...r.request().postDataJSON(), samples: N }) }));
  await p.goto(BASE + '/'); await p.waitForSelector('#enh-root[data-state=ready]');
  check((await p.evaluate(() => location.hash)) === '#/enhance', '[E53-FIRST] 여는 즉시 강화 설계');
  const { settle, open, row, K } = await steps(p, check, { shot });
  const msg = () => p.textContent('.e-msg'), err = () => p.textContent('.e-err');

  // ③ 혼합안 저장: 앞은 일반, 마지막만 상위(+5) · 까닭과 보류 근거 · 끊긴 저장은 한 번만 남는다
  await settle(() => p.click(K('pickp:mix')));
  await settle(() => p.click(K('up-:high')));
  await settle(async () => { await p.fill(K('memo'), '+14→+15의 6회까지 가는 위험을 줄이는 대신 재료를 더 쓴다'); await p.press(K('memo'), 'Tab'); });
  await settle(async () => { await p.fill(K('hold'), '상위 +6%p는 이용자 글이라 +5로 본다'); await p.press(K('hold'), 'Tab'); });
  answer = '마지막 단계 보정안'; let sent = 0;
  const cut = async (r) => { sent += 1; if (sent === 1) { await r.fetch(); return r.abort(); } return r.continue(); };        // 서버에는 갔지만 응답이 끊긴 경우
  await p.route('**/api/enhance/save', cut);
  await settle(() => p.click(K('save')));
  check((await err()).includes('저장하지 못했습니다') && (await p.textContent('.e-src')).includes('저장 안 한 변경'), '[E53-SAVE] 끊긴 저장은 실패로 남음', await err());
  await settle(() => p.click(K('save'))); await p.unroute('**/api/enhance/save', cut);
  let list = (await get('/api/enhance/base?source=ex-heroes_kr_route_a_52')).saved;
  check((await msg()).includes('1판') && list.length === 1 && list[0].version === 1, '[E53-SAVE] 다시 눌러도 한 번만 저장', JSON.stringify(list.map((x) => [x.name, x.version])));
  const id = list[0].id;

  // 다른 탭이 먼저 저장하면 409로 멈추고 덮어쓰지 않는다
  const q = await ctx.newPage(); wire(q); await q.goto(`${BASE}/#/enhance/${id}`); await q.waitForSelector('#enh-root[data-state=ready]');
  check((await q.inputValue(K('up:high'))) === '5' && (await q.inputValue(K('memo'))).startsWith('+14→+15의'), '[E53-SAVE] 주소로 연 저장본: 보정과 채택 까닭');
  await q.click(K('up-:high')); await q.waitForTimeout(400); await q.click(K('save')); await q.waitForTimeout(500);
  await settle(() => p.click(K('up+:high'))); await settle(() => p.click(K('save')));
  const doc = await get(`/api/enhance/open?id=${id}`);
  check(/판/.test(await err()) && doc.version === 2 && doc.design.aids.high.up === 4 && (await p.inputValue(K('up:high'))) === '6', '[E53-CONFLICT] 늦은 저장은 거절 · 내 입력은 남음', await err());
  await q.close();

  // ⑤ 저장본을 다시 열어 경로에 적용
  await open(id); await settle(() => p.click(K('up+:high'))); await settle(() => p.click(K('up+:high')));
  check((await p.textContent('#e-path')).includes('단계 계산 완료 / 성장 경로 미실행'), '[E53-PATH] 돌리기 전에는 미실행으로 적음');
  // ④ 대체 복제: 혼합안을 복사해 상위를 강화석 10개 대체로 바꾼 설계를 새 이름으로 둔다(원래 설계는 그대로)
  await settle(() => p.click(K('run')));
  await p.waitForSelector('#e-path[data-path=ok]', { timeout: 600000 });
  const cond = await p.textContent('.e-cond'), gold = await p.$$eval('.e-flow tr', (rs) => rs.map((r) => r.textContent));
  check(cond.includes(`${N}명`) && cond.includes('기술 오류 0명') && gold.length > 5, '[E53-PATH] 같은 설정의 결과가 붙음', cond.trim().slice(0, 120));
  const runs = await get('/api/enhance/runs?source=ex-heroes_kr_route_a_52'), pd = await get(`/api/enhance/path?run=${runs.runs[0].run}`), mix = pd.plans.find((x) => x.id === 'mix');
  await settle(() => p.selectOption(K('flow'), mix.use.flows.find((f) => f.name === '뉴에라의 강화석').item));
  const flow = await p.$$eval('.e-flow tbody tr', (rs) => rs.map((r) => [r.querySelector('th').textContent, r.querySelectorAll('td')[1].textContent])), st = mix.use.flows.find((f) => f.name === '뉴에라의 강화석');
  const num = (s) => Number(s.replace(/,/g, '')), at = (n) => num(flow.find((r) => r[0].includes(n))[1]);
  check(Math.abs(at('시작 재고') + at('받은 양') - at('쓴 양') - at('끝 재고')) < 0.21 && Math.abs(at('쓴 양') - st.spent) < 0.06, '[E53-PATH] 시작 + 받은 양 − 쓴 양 = 끝 재고', JSON.stringify(flow.filter((r) => /재고|양/.test(r[0]))));
  check(flow.some((r) => r[0].includes('이 장비 강화')) && flow.some((r) => r[0].includes('제작')) && flow.some((r) => r[0].includes('다른 장비 강화')), '[E53-PATH] 직접 강화 · 제작용 · 다른 장비가 나뉨');
  await p.locator('#e-path').scrollIntoViewIfNeeded(); await shot('03_path');
  await settle(() => p.click('[data-k^="person:"]')); await p.waitForSelector('.e-led');
  const led = await p.$$eval('.e-led li[data-to="15"]:last-child tbody tr', (rs) => rs.map((r) => [r.querySelector('th').textContent, ...[...r.querySelectorAll('td')].map((d) => d.textContent)]));
  const val = (s) => (s === '·' ? 0 : Number(s.replace(/,/g, '').replace('−', '-')));
  check(led.length > 3 && led.every((r) => Math.abs(r.slice(2, -1).reduce((g, v) => g + val(v), 0) - val(r[r.length - 1])) < 1e-6), '[E53-LEDGER] 한 시도: 시도 전 + 제작 + 결제 = 시도 뒤(모든 품목)', JSON.stringify(led[2]));
  await p.locator('#e-ledger').scrollIntoViewIfNeeded(); await shot('04_ledger');

  // ④ 대체로 바꾼 복제본: 빠지는 품목은 직접 강화 결제에서만 없어진다
  answer = '대체 투입 복제본'; await settle(() => p.click(K('copy')));
  for (const s of await p.$$('details[data-d="aid-high"]')) await s.evaluate((x) => { x.open = true; });
  await settle(() => p.click(K('mode:high:swap')));
  const stone = await p.$eval(K('swapi:high'), (x) => [...x.options].find((o) => o.textContent.includes('뉴에라')).value);
  await settle(() => p.selectOption(K('swapi:high'), stone));
  check((await p.textContent('.e-2nd .e-r')).length > 0 && (await p.$('#e-path[data-path=ok]')) === null, '[E53-SWAP] 설정이 달라지면 앞의 경로 결과를 붙이지 않음');
  await settle(async () => { await p.fill(K('swapq:high'), '10'); await p.press(K('swapq:high'), 'Tab'); });
  const pay = await p.$$eval('.e-2nd .e-r table', (ts) => [...ts[0].querySelectorAll('tbody tr')].map((r) => r.textContent));
  check(pay.some((t) => t.startsWith('뉴에라') && /0$/.test(t)) && (await p.textContent('.e-r')).includes('설계 가정'), '[E53-SWAP] 영수증에서 강화석 10개가 빠지고 설계 가정으로 적힘', JSON.stringify(pay));
  await settle(() => p.click(K('save')));
  await settle(() => p.click(K('run'))); await p.waitForSelector('#e-path[data-path=ok]', { timeout: 600000 });
  await settle(() => p.click('[data-k^="person:"]')); await p.waitForSelector('.e-led');
  const sw = await p.$$eval('.e-led li[data-to="15"]', (ls) => ls.filter((l) => l.textContent.includes('+게브네의 강화석 사용')).map((l) => { const h = [...l.querySelectorAll('thead th')].map((x) => x.textContent).indexOf('강화 결제'); return Object.fromEntries([...l.querySelectorAll('tbody tr')].map((r) => [r.children[0].textContent, r.children[h].textContent])); }));
  check(sw.length > 0 && sw.every((x) => (x['뉴에라'] || '·') === '·' && x['고급 비약'] === '−10'), '[E53-SWAP] 원장: 직접 강화의 강화석 0, 비약 10은 그대로', JSON.stringify(sw[0]));
  check((await get(`/api/enhance/open?id=${id}`)).design.aids.high.mode === 'add', '[E53-SWAP] 원래 설계는 그대로');

  // 구하는 비용을 모르면 실행하지 않는다 · 서버가 실패하면 이전 화면이 남는다
  await open('@base'); for (const s of await p.$$('details[data-d="aid-high"]')) await s.evaluate((x) => { x.open = true; });
  await settle(() => p.click(K('get:high:buy')));
  const n0 = (await get('/api/enhance/runs?source=ex-heroes_kr_route_a_52')).runs.length;
  await p.route('**/api/enhance/apply', (r) => r.fulfill({ status: 500, contentType: 'application/json', body: '{"error":"시험용 실패"}' }));
  await settle(() => p.click(K('run')));
  check((await err()).length > 0 && (await get('/api/enhance/runs?source=ex-heroes_kr_route_a_52')).runs.length === n0 && (await p.$('.e-steps')) !== null, '[E53-FAIL] 적용 실패: 까닭을 보이고 설계는 남음', await err());
  await p.unroute('**/api/enhance/apply');

  // 엑셀 · 재시작 · 새로고침
  await open('@base'); await settle(() => p.click(K('up-:high')));
  const [dl] = await Promise.all([p.waitForEvent('download'), p.click(K('xlsx'))]); const f = path.join(DATA, 'out.xlsx'); await dl.saveAs(f);
  check(fs.statSync(f).size > 5000 && fs.readFileSync(f).subarray(0, 2).toString() === 'PK', '[E53-XLSX] 엑셀 받기', `${fs.statSync(f).size}바이트`);
  const before = await row('p1'); await stop(srv); srv = await startServer(port); await p.reload(); await p.waitForSelector('#enh-root[data-state=ready]');
  check(JSON.stringify(await row('p1')) === JSON.stringify(before) && (await p.textContent('.e-src')).includes('저장 안 한 변경'), '[E53-RESTART] 서버를 다시 켜고 새로 고쳐도 편집 중인 값이 남음');
  await open(id);
  check((await p.inputValue(K('memo'))).startsWith('+14→+15의') && (await p.textContent('.e-src')).includes('2판') && /[0-9a-f]{8}/.test(await p.textContent('.e-src')), '[E53-RESTART] 저장본의 까닭 · 판 · 기준 원본', await p.textContent('.e-src'));
  await open('@base'); await p.waitForSelector('#e-path[data-path=ok]'); check(true, '[E53-RESTART] 같은 설정의 경로 결과가 다시 붙음');

  // 휴대폰
  await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(500);
  const m = await p.evaluate(() => ({ over: document.documentElement.scrollWidth - innerWidth, small: [...document.querySelectorAll('.enh button, .enh select')].filter((e) => { const r = e.getBoundingClientRect(); return r.width && r.height < 40; }).length, tiny: [...document.querySelectorAll('.enh *')].filter((e) => e.childNodes.length && parseFloat(getComputedStyle(e).fontSize) < 13).length }));
  check(m.over <= 0 && m.small === 0 && m.tiny === 0, '[E53-PHONE] 가로 넘침 · 누르는 크기 · 글자 크기', JSON.stringify(m)); await shot('05_phone');
  await b.close(); await stop(srv);
  console.log(failed ? `실패 ${failed}건` : 'ALL OK'); process.exit(failed ? 1 : 0);
})().catch((e) => { console.log('FAIL 시험이 멈춤 — ' + String(e.message).split('\n').join(' / ').slice(0, 600)); process.exit(1); });
