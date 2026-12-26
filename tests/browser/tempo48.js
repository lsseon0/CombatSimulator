// 48차 첫 회차 성장 템포 실제 브라우저 전체 흐름(1366×768): 엑셀 올리기 → 성장 기준 고치기(새 원본) → 기준안 실행 → 전체 로드맵 →
// 지연 구간 → 부족 재료 → 느린 표본의 거래 → 한 값만 바꾼 비교안 → 변경 전후 → 결과 엑셀 → 기준만 고쳐 재평가 → 서버 재시작 → 같은 결과.
// 기준이 없는 원본의 안내와 기존 경제 실험 비교 탭도 확인한다. 콘솔 오류·HTTP 5xx를 실패로 센다. 서버는 스크립트가 직접 띄운다.
// 올릴 원본은 WB(기본 48차 원본). 50차 보급 장비 원본도 같은 흐름으로 돈다. 표본 수는 N(기본 30). 납품 확인은 N=1000으로 같은 스크립트를 돌린다. 각 줄의 [T48-…] 꼬리표는 등록부와 tests/test_browser.py가 찾는다.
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
const N = Number(process.env.N || 30);
const WB = process.env.WB || 'heroes_kr_first_48.xlsx';
const DATA = process.env.DATA || fs.mkdtempSync(path.join(os.tmpdir(), 't48-'));
let failed = 0;
function check(ok, name, detail = '') { if (!ok) failed += 1; console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`); }
const freePort = () => new Promise((res) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); }); });
const ping = (base) => new Promise((res) => { http.get(base + '/api/health', (r) => { r.resume(); res(r.statusCode === 200); }).on('error', () => res(false)); });
async function startServer(port) {
  const env = { ...process.env, PYTHONPATH: ROOT, PYTHONDONTWRITEBYTECODE: '1' };
  const proc = spawn(PY, ['-m', 'growthsim', 'serve', '--host', '127.0.0.1', '--port', String(port), '--data-dir', DATA, '--workers', '2'], { cwd: ROOT, env, stdio: 'ignore' });
  const base = `http://127.0.0.1:${port}`;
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
  p.setDefaultTimeout(60000);
  const errors = [], http5 = [];
  p.on('pageerror', (e) => errors.push('pageerror ' + e.message));
  p.on('console', (m) => { if (m.type() === 'error' && !/^Failed to load resource: the server responded with a status of 4\d\d/.test(m.text())) errors.push('console ' + m.text()); });
  p.on('response', (r) => { if (r.status() >= 500) http5.push(`${r.status()} ${r.url()}`); });
  const txt = async (s) => ((await p.textContent(s)) || '').replace(/\s+/g, ' ').trim();
  const shot = async (name, full) => { if (OUT) await p.screenshot({ path: `${OUT}/t48_${name}.png`, fullPage: !!full }); };
  const el = async (sel, name) => { if (OUT) await (await p.$(sel)).screenshot({ path: `${OUT}/t48_${name}.png` }); };
  const get = (u) => p.evaluate(async (x) => (await fetch(x)).json(), u);
  const num = (s) => (/[\d,.]+/.test(s) ? Number(s.match(/-?[\d,]+(\.\d+)?/)[0].replace(/,/g, '')) : null);
  const waitRun = async () => { const limit = 120000 + N * 2500; await p.waitForFunction(() => document.querySelector('#tp-flow') || (document.querySelector('#tp-state') || { dataset: {} }).dataset.state === 'error', null, { timeout: limit }); };

  const legend = () => p.$$eval('#tp-flow .ec-legend span', (xs) => Object.fromEntries(xs.filter((x) => x.querySelector('i')).map((x) => [x.textContent.replace('(견줄 조건)', '').trim(), x.querySelector('i').style.background])));

  // 1 엑셀 올리기
  await p.goto(BASE + '/#/start');
  await p.waitForSelector('#open-first');
  // 시작 화면의 첫 회차 예시는 원본마다 버튼이 하나씩 있고, 누르면 그 원본의 실험 화면이 열린다
  const firsts = await p.$$eval('.start-first button', (bs) => bs.map((b) => [b.id, b.dataset.openSrc]));
  check(firsts.map((x) => x[1]).join(' ') === 'ex-heroes_kr_route_a ex-heroes_kr_route_b ex-heroes_kr_first ex-heroes_kr_supply', '[T48-START] 시작 화면에 첫 회차 예시 네 개(51차 두 경로 · 48차 · 50차)', JSON.stringify(firsts));
  for (const [id, src] of firsts) {
    await p.goto(BASE + '/#/start'); await p.waitForSelector(`#${id}`); await p.click(`#${id}`);
    await p.waitForFunction((x) => document.querySelector('#ec-src') && document.querySelector('#ec-src').value === x && document.querySelector('#tp-go'), src);
    check((await p.$('#tp-missing')) === null, '[T48-START] 예시를 열면 그 원본의 첫 회차 본 실행 화면', src);
  }
  await p.goto(BASE + '/#/start'); await p.waitForSelector('#open-first');
  await p.setInputFiles('#ec-up', path.join(ROOT, 'packs', 'workbook', WB));
  await p.waitForSelector('#ec-structure', { timeout: 120000 });
  const src1 = await p.$eval('#ec-src', (e) => e.value);
  check(/^u-/.test(src1), '[T48-LOAD] 엑셀을 올려 새 원본으로 열림', src1);

  // 2 성장 기준 고치기 → 새 원본(올린 파일은 그대로)
  await p.click('nav.mainnav a[data-main=exp]'); await p.waitForSelector('#tp-run');
  await p.click('#tp-crit > summary');
  const o1 = await get(`/api/tempo/overview?source=${src1}`);
  const c1 = o1.criteria.find((c) => c.unit === '보유' && c.need === 'required') || o1.criteria.find((c) => c.unit === '단계' && c.need === 'required');
  await p.fill(`[data-ed="criteria|${c1.key}|plan"]`, String(c1.plan - 60)); await p.dispatchEvent(`[data-ed="criteria|${c1.key}|plan"]`, 'change');
  check((await txt('#st-save')).includes('성장 기준'), '[T48-CRIT] 고친 기준이 저장 전임을 상태 줄에 표시');
  await shot('criteria');
  await p.click('#tp-crit-save');
  await p.waitForFunction((s) => document.querySelector('#ec-src') && document.querySelector('#ec-src').value !== s && document.querySelector('#tp-run'), src1, { timeout: 120000 });
  const src2 = await p.$eval('#ec-src', (e) => e.value);
  const o1b = await get(`/api/tempo/overview?source=${src1}`), o2 = await get(`/api/tempo/overview?source=${src2}`);
  check(o1b.criteria.find((c) => c.key === c1.key).plan === c1.plan && o2.criteria.find((c) => c.key === c1.key).plan === c1.plan - 60, '[T48-CRIT] 새 원본에만 새 기준, 올린 원본은 그대로');

  // 3 기준안 실행
  await p.click('#ec-none'); await p.waitForSelector(`[data-exp="${o2.conds[0].key}"]`); await p.check(`[data-exp="${o2.conds[0].key}"]`);
  await p.fill('#tp-samples', String(N));
  for (const c of o2.cohorts) { const b = await p.$(`[data-tp-cohort="${c.key}"]`); if ((await b.isChecked()) !== (c.key === 'base_120')) await b.click(); }
  await p.click('#tp-plan'); await p.waitForSelector('#tp-planbox');
  check((await txt('#tp-planbox')).includes(`= ${N.toLocaleString('ko-KR')}명`), '[T48-PLAN] 실행 수 확인 = 조건 1 × 유형 1 × 표본', (await txt('#tp-planbox')).slice(0, 90));
  await p.click('#tp-go');
  await p.waitForFunction(() => ['running', 'queued', 'done'].includes(document.querySelector('#tp-state').dataset.state));
  await shot('running');
  await waitRun();
  const rid = await p.evaluate(() => location.hash.split('/')[2]);

  // 4 결과 첫 화면
  const R = await get(`/api/tempo/result?run=${rid}`);
  check((await txt('h1')) === '첫 회차 성장 흐름' && num(await txt('#tp-n')) === N && R.summary.n === N, '[T48-FLOW] 결과 첫 화면 = 첫 회차 성장 흐름, 표본 수', await txt('#tp-n'));
  check((await txt('#tp-info')).includes(N < 1000 ? '미리보기' : '본 실행'), '[T48-FLOW] 미리보기/본 실행 구분');
  check((await p.$$('.tp-row')).length === R.summary.chapters.length, '[T48-FLOW] 챕터마다 한 행', String(R.summary.chapters.length));
  const rowT = await p.$$eval('.tp-row', (gs) => gs.map((g) => g.textContent.replace(/\s+/g, ' ')));
  check(R.summary.chapters.every((c, i) => rowT[i].includes(`${Math.round(c.time.play.p50).toLocaleString('ko-KR')} / ${Math.round(c.time.play.p90).toLocaleString('ko-KR')}`)), '[T48-FLOW] 화면의 P50·P90 = 서버 값', rowT[3]);
  check(rowT.every((t) => /빠름|범위 안|지연|미달|미관측/.test(t)), '[T48-FLOW] 속도 상태를 글자로도 표시');
  check(!/hk_[0-9a-f]{6}|n47_|@\d|_t\b/.test(await txt('#ec-body')), '[T48-FLOW] 내부 키가 화면에 없음');
  const col0 = (await legend())[R.head.conds[0].name];
  await shot('first_screen'); await el('#tp-flow', 'roadmap');
  await p.selectOption('#tp-f-axis', 'day'); await p.waitForFunction(() => document.querySelector('#tp-chart').textContent.includes('경과일'));
  check((await p.$$('#tp-chart line[stroke-dasharray="4 3"]')).length === 0, '[T48-FLOW] 경과일 보기에는 플레이 분 계획선을 그리지 않음');
  await p.selectOption('#tp-f-axis', 'play'); await p.waitForFunction(() => document.querySelector('#tp-chart').textContent.includes('누적 플레이 분'));
  await p.click('[data-act=all]'); await p.waitForFunction(() => document.querySelectorAll('#tp-table tr[data-crit]').length > 5);
  const need = R.summary.criteria.filter((c) => c.need === 'required');
  const rates = await p.$$eval('#tp-table tr[data-crit]', (trs) => Object.fromEntries(trs.map((t) => [t.dataset.crit, (t.querySelector('[data-rate]') || { dataset: {} }).dataset.rate])));
  check(need.every((c) => c.by_plan == null || Math.abs(Number(rates[c.key]) - c.by_plan / N) < 1e-9), '[T48-FLOW] 기한 내 달성률 = 달성 표본 ÷ 전체 표본');

  // 5 지연·미달이 가장 큰 구간 → 부족 재료 → 표본 거래
  // 필수 기준에 미달이 있으면 그중 가장 큰 것, 모두 달성했으면 선택 기준에서 고른다. 미달이 하나도 없으면 이 흐름을 확인할 수 없으므로 실패다
  const missed = R.summary.criteria.filter((c) => c.by_plan != null && c.by_plan < N).sort((a, b) => (a.need === 'required' ? 0 : 1) - (b.need === 'required' ? 0 : 1) || a.by_plan - b.by_plan);
  check(missed.length > 0 && !!missed[0].why, '[T48-SEG] 목표 분에 미달한 기준과 이유가 있음', missed.map((c) => `${c.name} ${c.by_plan}/${N}`).join(' · '));
  const worst = missed[0];
  if (worst.need !== 'required') { await p.selectOption('#tp-f-need', 'all'); await p.waitForSelector(`#tp-table tr[data-crit="${worst.key}"]`); }
  const ch = R.summary.chapters[worst.ch];
  await p.click(`#tp-table tr[data-crit="${worst.key}"] button[data-ch]`); await p.waitForSelector('#tp-seg');
  await p.click(`[data-pick-crit="${worst.key}"]`); await p.waitForSelector('#tp-curve svg');
  check((await txt('#tp-seg h2')).includes(ch.name), '[T48-SEG] 구간 열기', `${ch.name} · ${worst.name} ${worst.by_plan}/${N}`);
  const S = await get(`/api/tempo/segment?run=${rid}&ch=${ch.key}`);
  const cn = S.main.chain[worst.key];
  if (worst.why) check((await p.$$('.tp-causes li')).length > 0, '[T48-SEG] 막힌 이유', await txt('.tp-causes li'));
  const it = (cn.plan || cn.entry).items[0];
  const needRow = await p.$$eval('#tp-need [data-short-item]', (trs) => trs.map((t) => [...t.cells].map((c) => c.textContent)));
  check(needRow[0][0] === it.name && num(needRow[0][1]) === Math.round(it.need * 10) / 10 && needRow[0][6].length > 1, '[T48-SEG] 필요 → 보유 → 부족 → 받은 곳', needRow[0].slice(0, 5).join(' / '));
  check(S.main.ledger.rows.every((r) => Math.abs(r.opening + r.received + r.ex_in + r.refund - r.spent - r.ex_out - r.other_out - r.expired - r.closing) < 0.01) && !(await txt('#tp-ledger')).includes('수지 불일치'), '[T48-SEG] 챕터 수지 항등식');
  await el('#tp-seg', 'segment');
  const met = S.criteria.find((c) => c.by_plan === N);
  if (met) {
    await p.click(`[data-pick-crit="${met.key}"]`); await p.waitForFunction((k) => document.querySelector(`[data-pick-crit="${k}"]`).classList.contains('on') && document.querySelector('#tp-why'), met.key);
    check((await txt('#tp-why')).includes('목표 분에 미달한 표본이 없어요') && !/\d+명\(/.test(await txt('#tp-why')), '[T48-SEG] 모두 달성한 기준은 막힌 이유 없음', met.name);
    await p.click(`[data-pick-crit="${worst.key}"]`); await p.waitForFunction((k) => document.querySelector(`[data-pick-crit="${k}"]`).classList.contains('on') && document.querySelector('#tp-curve svg'), worst.key);
  }
  await p.click('#tp-slow button'); await p.waitForSelector('#tp-led');
  check((await txt('#tp-led')).includes('전체 수지 맞음') && (await p.$$('#tp-led-rows tbody tr')).length > 5 && (await p.$$('#tp-led-rows tr.tp-ev')).length > 0, '[T48-LEDGER] 느린 표본의 거래와 성장', (await txt('#tp-led .row')).slice(0, 80));
  // 품목 목록에는 이 표본이 이 챕터에서 받거나 쓴 것만 나온다. 부족 품목 가운데 거래가 있는 첫 품목으로 거른다
  const traded = await p.$$eval('#tp-led-item option', (os) => os.map((x) => x.value)), its = (cn.plan || cn.entry).items.find((x) => traded.includes(x.item));
  check(!!its, '[T48-LEDGER] 부족 품목 가운데 거래가 있는 것이 있음', its && its.name);
  await p.selectOption('#tp-led-item', its.item); await p.waitForFunction((n) => { const r = document.querySelectorAll('#tp-led-rows tbody tr'); return r.length && [...r].every((t) => t.textContent.includes(n)); }, its.name);
  check(true, '[T48-LEDGER] 부족 품목만 보기', its.name);
  await el('#tp-led', 'ledger');

  // 6 한 값만 바꾼 비교안
  const lev = await p.$$eval('#tp-lv option', (os) => os.map((x) => [x.value, x.textContent]));
  const cost = lev.find(([v]) => v.startsWith('cost|') && v.split('|')[2] === it.item && Number(v.split('|')[4]) >= 2) || lev.find(([v]) => v.startsWith('cost|'));
  await p.selectOption('#tp-lv', cost[0]); await p.waitForFunction((v) => document.querySelector('#tp-lv').value === v, cost[0]);
  const qty = Number(cost[0].split('|')[4]), to = Math.max(0, Math.floor(qty / 2));
  await p.fill('#tp-lq', String(to)); await p.dispatchEvent('#tp-lq', 'change');
  await p.click('#tp-lgo');
  await p.waitForFunction((r) => location.hash.startsWith('#/result/t-') && !location.hash.includes(r) && document.querySelector('#tp-delta'), rid, { timeout: 120000 + N * 2500 });
  const rid2 = await p.evaluate(() => location.hash.split('/')[2]);
  const J = await get(`/api/tempo/job?run=${rid2}`), h2 = await get(`/api/tempo/result?run=${rid2}`);
  const cond2 = h2.head.conds[1].key, R2 = await get(`/api/tempo/result?run=${rid2}&cond=${cond2}&ref=${h2.head.conds[0].key}`);
  check(h2.head.conds[1].changes.length === 1 && h2.head.conds[1].changes[0].before === qty && h2.head.conds[1].changes[0].after === to, '[T48-DELTA] 비교안은 숫자 하나만 다름', `${h2.head.conds[1].changes[0].desc} ${qty} → ${to}`);
  check(J.state === 'done' && h2.head.reused >= N && R2.pair.pairs === N, '[T48-DELTA] 기준안 표본을 다시 쓰고 같은 표본끼리 짝지음', `재사용 ${h2.head.reused}, 짝 ${R2.pair.pairs}`);
  const dm = await p.$$eval('[data-dmean]', (tds) => Object.fromEntries(tds.map((t) => [t.dataset.dmean, t.textContent])));
  check(R2.pair.chapters.every((x) => x.mean == null || Math.abs(num(dm[x.key]) - Math.round(x.mean * 10) / 10) < 0.051), '[T48-DELTA] 후속 챕터까지 짝 차이 = 서버 값', JSON.stringify(dm).slice(0, 160));
  const dd = await p.$$eval('[data-dday]', (tds) => Object.fromEntries(tds.map((t) => [t.dataset.dday, t.textContent])));
  check(R2.pair.chapters.every((x) => x.day == null || Math.abs(num(dd[x.key]) - Math.round(x.day * 100) / 100) < 0.0051), '[T48-DELTA] 경과일 짝 차이 = 서버 값', JSON.stringify(dd).slice(0, 160));
  const lg = await legend(), nmB = h2.head.conds[0].name, nmC = h2.head.conds[1].name;
  check(!!col0 && lg[nmB] === col0 && !!lg[nmC] && lg[nmC] !== col0, '[T48-DELTA] 기준안 색은 비교 화면에서도 그대로, 비교안은 다른 색', JSON.stringify(lg));
  await el('#tp-flow', 'compare_roadmap'); await el('#tp-delta', 'delta');

  // 7 결과 엑셀
  const [dl] = await Promise.all([p.waitForEvent('download'), p.click('#tp-xlsx')]);
  const xf = path.join(OUT || DATA, dl.suggestedFilename()); await dl.saveAs(xf);
  check(fs.readFileSync(xf).subarray(0, 2).toString() === 'PK' && fs.statSync(xf).size > 30000, '[T48-XLSX] 결과 엑셀 내려받기', `${path.basename(xf)} ${fs.statSync(xf).size}바이트`);

  // 8 기준만 고치면 다시 실행하지 않고 저장된 표본을 평가
  const before = R2.summary.chapters.map((c) => c.time.play.p50);
  await p.click('nav.mainnav a[data-main=exp]'); await p.waitForSelector('#tp-crit');
  if (!(await p.$('#tp-crit[open]'))) await p.click('#tp-crit > summary');
  await p.fill(`[data-ed="criteria|${worst.key}|plan"]`, String(worst.plan + 120)); await p.dispatchEvent(`[data-ed="criteria|${worst.key}|plan"]`, 'change');
  await p.click('#tp-crit-save');
  await p.waitForFunction((r) => location.hash.startsWith('#/result/t-') && !location.hash.includes(r) && document.querySelector('#tp-flow'), rid2, { timeout: 180000 });
  const rid3 = await p.evaluate(() => location.hash.split('/')[2]);
  const J3 = await get(`/api/tempo/job?run=${rid3}`), R3 = await get(`/api/tempo/result?run=${rid3}&cond=${cond2}`);
  check(J3.reused === J3.total && JSON.stringify(R3.summary.chapters.map((c) => c.time.play.p50)) === JSON.stringify(before), '[T48-CRIT] 기준만 고치면 재실행 0명, 실제 시각은 그대로', `재사용 ${J3.reused}/${J3.total}`);
  check(R3.summary.criteria.find((c) => c.key === worst.key).plan === worst.plan + 120, '[T48-CRIT] 새 목표 분으로 다시 평가');

  // 9 서버 재시작 → 같은 결과
  const snap = JSON.stringify((await get(`/api/tempo/result?run=${rid2}&cond=${cond2}`)).summary);
  await stop(srv.proc); srv = await startServer(port);
  await p.goto(`${BASE}/#/start`); await p.reload(); await p.waitForSelector(`#start-recent a[href="#/result/${rid2}"]`, { timeout: 60000 });
  await p.click(`#start-recent a[href="#/result/${rid2}"]`); await p.waitForSelector('#tp-flow', { timeout: 60000 });
  check(JSON.stringify((await get(`/api/tempo/result?run=${rid2}&cond=${cond2}`)).summary) === snap, '[T48-RESTART] 재시작 뒤 같은 결과');

  // 10 기준이 없는 원본: 안내, 기존 경제 비교 탭
  await p.selectOption('#ec-src', 'ex-heroes_kr'); await p.waitForSelector('#tp-tabs a.on[data-rtab=econ]').catch(() => null);
  check((await p.$('#tp-tabs a.on[data-rtab=econ]')) !== null && (await p.$('#tp-flow')) === null, '[T48-ECON] 기준이 없는 원본은 경제 실험 비교를 먼저 엶');
  await p.click('[data-rtab=flow]'); await p.waitForSelector('#tp-missing');
  check(/로드맵/.test(await txt('#tp-missing')) && /성장목표/.test(await txt('#tp-missing')) && /종료 이벤트/.test(await txt('#tp-missing')), '[T48-ECON] 설정할 엑셀 시트·열 안내');

  check(errors.length === 0, '콘솔 오류 없음', errors.slice(0, 3).join(' | '));
  check(http5.length === 0, 'HTTP 5xx 없음', http5.slice(0, 3).join(' | '));
  await browser.close(); await stop(srv.proc);
  if (!process.env.DATA) fs.rmSync(DATA, { recursive: true, force: true });
  console.log(failed ? `FAILED ${failed}` : 'ALL OK');
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.log('FAIL 예외', e.stack || e); console.log('FAILED'); process.exit(1); });
