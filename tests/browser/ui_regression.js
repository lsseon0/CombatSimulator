// 사용자가 여는 index.html(app.js · map.js · payout.js · flow.js를 모두 로드)을 실제 브라우저로 여는 회귀 검사.
// 스크립트를 하나씩 따로 시험하면 전역 함수가 서로 덮이는 결함(undo/redo/bindChart/niceStep/openFlow)을 놓친다.
// 실행: BASE=http://127.0.0.1:PORT node tests/browser/ui_regression.js   (OUT=폴더 를 주면 화면 캡처 저장)
// tests/test_browser.py가 임시 데이터 폴더로 서버를 띄워 실행한다(사용자 webdata는 건드리지 않음).
'use strict';
const { chromium } = require('playwright');

const BASE = (process.env.BASE || 'http://127.0.0.1:8765').replace(/\/$/, '');
const OUT = process.env.OUT || '';
const results = [];
let failed = 0;
function check(ok, name, detail = '') {
  results.push({ ok: !!ok, name, detail: String(detail) });
  if (!ok) failed += 1;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`);
}
const api = async (method, path, body) => {
  const r = await fetch(BASE + path, { method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined });
  const d = await r.json();
  if (!r.ok) throw new Error(`${path} ${r.status} ${JSON.stringify(d).slice(0, 200)}`);
  return d;
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1500, height: 1000 }, deviceScaleFactor: OUT ? 2 : 1 });
  const errors = [];
  page.on('pageerror', (e) => errors.push('pageerror ' + e.message));
  page.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push('console ' + m.text()); });
  page.on('dialog', (d) => d.accept());
  const p = page;
  const sum = async () => {
    await p.waitForTimeout(300);
    const g = async (k) => (await p.textContent(`#f-sum [data-k=${k}]`)).trim();
    return `${await g('produced')}/${await g('consumed')}/${await g('end')}`;
  };
  const point = async (t) => { await p.click(`.fl-pt[data-t="${t}"] .fl-ptHit`); await p.waitForTimeout(150); return (await p.textContent('#f-detail')).replace(/\s+/g, ' '); };

  // ---------------------------------------------------------------- 0. 전역 함수: 화면별 이름이 살아 있다
  await p.goto(BASE + '/');
  await p.waitForSelector('#f-empty');
  const globals = await p.evaluate(() => ({
    undo: typeof undo === 'function' && /M\.undo/.test(undo.toString()),
    redo: typeof redo === 'function' && /M\.redo/.test(redo.toString()),
    bindChart: typeof bindChart === 'function' && /q-run/.test(bindChart.toString()),
    niceStep: typeof niceStep === 'function' && niceStep.length === 1 && /range/.test(niceStep.toString()),
    openPayoutFlowMap: typeof openPayoutFlowMap === 'function' && /map\/run/.test(openPayoutFlowMap.toString()),
    flowHidden: typeof flowUndo === 'undefined' && typeof openFlowDoc === 'undefined' && typeof viewFlow === 'function',
  }));
  for (const [k, v] of Object.entries(globals)) check(v, `전역 함수가 자기 화면 것: ${k}`);

  // ---------------------------------------------------------------- 1. 첫 화면·메뉴 세 묶음
  check(await p.isVisible('nav a.navtop.on[data-nav=flow]'), '기본 진입 = 흐름 편집');
  const groups = await p.$$eval('nav > a.navtop, nav > details > summary', (els) => els.map((e) => e.textContent.trim()));
  check(JSON.stringify(groups) === JSON.stringify(['흐름 편집', '플레이 실험', '고급 도구']), '상단 메뉴 세 묶음', groups.join(' / '));
  const play = await p.$$eval('details[data-group=play] a', (els) => els.map((e) => e.textContent.trim()));
  const tools = await p.$$eval('details[data-group=tools] a', (els) => els.map((e) => e.textContent.trim()));
  check(play.join(',') === '새 실험,실행 기록,결과·판정', '플레이 실험 하위', play.join(','));
  check(tools.join(',') === '게임 팩 지도,설계 작업대,지급 정책 비교,과거 스타일 비교', '고급 도구 하위', tools.join(','));
  check(await p.isVisible('#f-add-content') && !(await p.isVisible('#f-import')) && !(await p.isVisible('#f-new')), '+ 콘텐츠 추가는 보이고 파일 작업은 파일 메뉴에 묶임');
  check((await p.textContent('#f-open-map')).includes('원본 게임 팩 지도'), '다른 화면 링크 이름: 원본 게임 팩 지도');
  if (OUT) await p.screenshot({ path: `${OUT}/first_screen.png` });

  // ---------------------------------------------------------------- 2. 시연(시작 0, 채집 5분 +3, 제작 10분, 조회 30분)
  await p.click('#f-add-content'); await p.click('[data-type=gather]'); await p.click('[data-every="5"]');
  await p.click('.fl-c [data-addgrant]');
  await p.fill('#w-iname', '광석'); await p.click('[data-newitem]'); await p.click('[data-qtyp="3"]');
  check(await sum() === '18/0/18', '채집만: 생산 18 · 소모 0 · 잔고 18', await sum());
  await p.click('.fl-i [data-adduse]'); await p.click('[data-type=craft]'); await p.click('[data-every="10"]'); await p.click('[data-qtyp="4"]');
  check(await sum() === '18/12/6', '제작 4개: 18/12/6', await sum());
  check(/직전 3 · 지급 \+3 · 소모 −4 · 잔고 2/.test(await point(10)), '10분 상세: 직전 3 · +3 · −4 · 잔고 2');
  if (OUT) await p.screenshot({ path: `${OUT}/flow_4.png`, fullPage: true });
  await p.click('.fl-lab.spend [data-qty]');
  await p.fill('.fl-lab.spend input[data-qtyin]', '8'); await p.press('.fl-lab.spend input[data-qtyin]', 'Enter');
  check(await sum() === '18/16/2', '4 → 8: 18/16/2', await sum());
  const skipTimes = await p.$$eval('.fl-pt.skip', (els) => els.map((e) => Number(e.dataset.t)));
  check(JSON.stringify(skipTimes) === '[10]', '건너뜀은 10분만(20·30분 성공)', JSON.stringify(skipTimes));
  const d10 = await point(10);
  check(/8개 요구 · 보유 6개 → 2개 부족/.test(d10), '10분: 2개 부족해 제작 건너뜀', d10.slice(d10.indexOf('⚠')));
  if (OUT) await p.screenshot({ path: `${OUT}/flow_8_short.png`, fullPage: true });
  await p.click('.fl-lab.spend [data-qty]'); await p.click('[data-unlink]');
  check(await sum() === '18/0/18', '비용선 해제: 잔고 18', await sum());
  await p.click('#f-undo');
  check(await sum() === '18/16/2' && await p.isVisible('.fl-warn') && await p.isVisible('.fl-pt.skip[data-t="10"]'), '실행 취소: 잔고 2와 부족 표시 복원', await sum());
  // 키보드 Ctrl+Z / Ctrl+Y도 흐름 편집 이력에서
  await p.click('.fl-lab.spend [data-qty]'); await p.click('[data-unlink]');
  await p.click('h1'); await p.keyboard.press('Control+z');
  check(await sum() === '18/16/2', 'Ctrl+Z: 흐름 편집 변경 되돌림', await sum());
  await p.keyboard.press('Control+y'); check(await sum() === '18/0/18', 'Ctrl+Y: 다시 실행', await sum());
  await p.keyboard.press('Control+z'); await sum();
  await p.click('#f-save'); await p.waitForTimeout(500);
  const flowUrl = p.url();
  check(/#\/flow\/\w+$/.test(flowUrl), '저장 → 문서 주소', flowUrl);
  const p2 = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
  p2.on('pageerror', (e) => errors.push('pageerror(재열기) ' + e.message));
  await p2.goto(flowUrl); await p2.waitForSelector('#f-sum'); await p2.waitForTimeout(400);
  const s2 = [await p2.textContent('#f-sum [data-k=produced]'), await p2.textContent('#f-sum [data-k=consumed]'), await p2.textContent('#f-sum [data-k=end]')].join('/');
  const labels2 = await p2.$$eval('.fl-qty', (els) => els.map((e) => e.textContent.trim()).sort());
  const skips2 = await p2.$$eval('.fl-pt.skip', (els) => els.map((e) => Number(e.dataset.t)));
  check(s2 === '18/16/2' && JSON.stringify(labels2) === JSON.stringify(['+3개/회', '−8개/회']) && JSON.stringify(skips2) === '[10]',
    '저장 후 다시 열기: 연결·수량·부족 시각·종료 잔고 동일', `${s2} ${labels2.join(',')} skip ${skips2}`);
  await p2.close();

  // ---------------------------------------------------------------- 3. 게임 지도 ↔ 흐름 편집 왕복: 실행 취소가 화면별
  await p.click('details[data-group=tools] > summary'); await p.click('details[data-group=tools] a[data-nav=map]');
  await p.waitForSelector('#m-svg .node', { timeout: 120000 });
  await p.goto(BASE + '/#/map/expedition'); await p.waitForSelector('#m-svg .node', { timeout: 120000 });
  check(await p.isDisabled('#m-undo'), '지도 실행 취소 버튼: 흐름 편집 이력과 무관(지도 변경 없음 → 비활성)');
  await p.evaluate(() => { M.sel = { type: 'node', id: 'activity:x26_r2_sieve' }; renderMap(); });
  const inp = '[data-set="reward_rules.R/x26_r2_sieve/first.grant.alloy_chip"]';
  await p.waitForSelector(inp);
  await p.fill(inp, '2'); await p.dispatchEvent(inp, 'change'); await p.waitForTimeout(1500);
  const ch1 = (await p.textContent('#m-changes')).replace(/\s+/g, ' ');
  await p.click('#m-svg'); await p.keyboard.press('Control+z'); await p.waitForTimeout(1500);
  const ch2 = (await p.textContent('#m-changes')).replace(/\s+/g, ' ');
  check(/변경 1곳/.test(ch1) && /변경 0곳/.test(ch2), '지도 Ctrl+Z: 지도 변경만 되돌림', `${ch1} → ${ch2}`);
  await p.goto(flowUrl); await p.waitForSelector('#f-sum'); await p.waitForTimeout(300);
  check(await sum() === '18/16/2', '왕복 뒤 흐름 문서 그대로', await sum());
  await p.click('.fl-lab.spend [data-qty]'); await p.fill('.fl-lab.spend input[data-qtyin]', '4'); await p.press('.fl-lab.spend input[data-qtyin]', 'Enter');
  check(await sum() === '18/12/6', '왕복 뒤 흐름 편집', await sum());
  await p.click('#f-undo'); check(await sum() === '18/16/2', '왕복 뒤 흐름 실행 취소 버튼', await sum());

  // ---------------------------------------------------------------- 4. 지도 빠른 비교·코호트 변경
  await p.goto(BASE + '/#/map/campaign'); await p.waitForSelector('#m-svg .node', { timeout: 120000 });
  await p.waitForSelector('#q-run', { timeout: 60000 });
  await p.fill('#q-runs', '10'); await p.dispatchEvent('#q-runs', 'change');
  await p.click('#q-run');
  await p.waitForFunction(() => (M.q && M.q.status === 'done' && !M.busy && M.S && String(M.q.rid).startsWith('run:')) || M.qErr, null, { timeout: 600000 });
  const qErr = await p.evaluate(() => M.qErr || null);
  check(!qErr && await p.evaluate(() => String(M.S.rid || M.q.rid).startsWith('run:')), '지도 빠른 비교 실행(버튼 처리기 연결)', qErr || await p.evaluate(() => M.q.rid));
  const cos = await p.$$eval('#c-cohort option', (o) => o.map((x) => x.value));
  if (cos.length > 1) {
    const before = await p.evaluate(() => M.S.cohort);
    const target = cos.find((c) => c !== before);
    await p.selectOption('#c-cohort', target); await p.waitForTimeout(2500);
    check(await p.evaluate(() => M.S.cohort) === target, '지도 코호트 변경', `${before} → ${target}`);
  } else check(false, '지도 코호트 변경', '코호트 선택지 없음');

  // ---------------------------------------------------------------- 5. 지급 정책 결과 → 그 후보의 실행 당시 지도
  const ex = await api('POST', '/api/payout/example', { study: 'campaign_seal' });   // 지급 정책 예제가 있는 비교 기준
  const eid = ex.id || (ex.experiment && ex.experiment.id);
  const runRes = await api('POST', `/api/payout/${eid}/run`, { kind: 'quick', runs: 10, seeds: [1] });
  let prid = runRes.rid || runRes.id || (runRes.run && runRes.run.id);
  for (let i = 0; i < 600; i++) {
    const st = await api('GET', `/api/runs/${prid}`).catch(() => null);
    if (st && (st.status === 'done' || st.status === 'failed')) { check(st.status === 'done', '지급 정책 빠른 실행 완료', st.error || ''); break; }
    await sleep(1000);
  }
  await p.goto(`${BASE}/#/payout/${eid}`); await p.waitForSelector('[data-openrun]', { timeout: 60000 });
  await p.click('[data-openrun]');
  await p.waitForFunction(() => /^#\/payout\/\w+\/run:/.test(location.hash) && document.querySelector('[data-flow]'), null, { timeout: 60000 });
  // 결과 화면은 실행 상태를 주기적으로 다시 그리므로 같은 순간의 버튼을 읽고 누른다
  const { k, co } = await p.evaluate(() => { const b = document.querySelector('[data-flow]'); const r = { k: b.dataset.flow, co: b.dataset.co }; b.click(); return r; });
  await p.waitForFunction(() => location.hash.startsWith('#/map/run/'), null, { timeout: 30000 });
  await p.waitForSelector('#m-svg .node', { timeout: 120000 }); await p.waitForTimeout(1500);
  const hash = await p.evaluate(() => location.hash);
  const mc = await p.evaluate(() => ({ cand: M.chart.cand, cohort: M.chart.cohort, ro: !!M.ro }));
  check(hash.includes(`/map/run/run:`) && hash.endsWith('/' + k) && mc.cand === k && mc.cohort === co && mc.ro,
    '지급 정책 결과 → 맵에서 재화 흐름 보기: 그 후보의 실행 당시 지도(읽기 전용)', `${hash} cand=${mc.cand} cohort=${mc.cohort} ro=${mc.ro}`);

  // ---------------------------------------------------------------- 6. 기존 실행 기록·저장 결과의 장부
  await p.goto(`${BASE}/#/runs`); await p.waitForSelector('tr[data-run]', { timeout: 30000 });
  check((await p.$$('tr[data-run]')).length >= 2, '실행 기록 목록', String((await p.$$('tr[data-run]')).length));
  for (const src of [`run:${String(prid).replace(/^run:/, '')}`, 'example:campaign']) {
    await p.goto(`${BASE}/#/results/${src}`); await p.waitForSelector('#r-tabs', { timeout: 120000 });
    await p.click('#r-tabs [data-tab=ledger]'); await p.waitForSelector('#ledger-cell .grid2', { timeout: 120000 });
    const txt = (await p.textContent('#ledger-cell')).replace(/\s+/g, ' ');
    const ok = /기초/.test(txt) && /유입/.test(txt) && /지출/.test(txt) && /= 기말/.test(txt) && /환전/.test(txt);
    const cyc = await p.isVisible('#ledger-cyc');
    check(ok && (src.startsWith('run:') || cyc), `장부 열기: ${src}${src.startsWith('example') ? ' (회차별 이월·유입·지출·환전·회차 말·정합)' : ''}`, `${txt.slice(0, 80)}… 회차표 ${cyc}`);
  }

  check(errors.length === 0, '브라우저 오류 없음', errors.join(' | '));
  await browser.close();
  console.log(`RESULT ${JSON.stringify({ failed, total: results.length })}`);
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error('FAIL 예외', e); process.exit(2); });
