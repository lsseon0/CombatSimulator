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
  await p.goto(BASE + '/#/flow');            // 41차: 첫 화면은 경제 실험(tests/browser/econ41.js). 흐름 편집은 「기존 도구」 메뉴
  await p.waitForSelector('#f-start');
  const globals = await p.evaluate(() => ({
    undo: typeof undo === 'function' && /M\.undo/.test(undo.toString()),
    redo: typeof redo === 'function' && /M\.redo/.test(redo.toString()),
    bindChart: typeof bindChart === 'function' && /q-run/.test(bindChart.toString()),
    niceStep: typeof niceStep === 'function' && niceStep.length === 1 && /range/.test(niceStep.toString()),
    openPayoutFlowMap: typeof openPayoutFlowMap === 'function' && /map\/run/.test(openPayoutFlowMap.toString()),
    atlas: typeof atlasRender === 'function' && typeof viewPlayers === 'function',
    flowHidden: typeof flowUndo === 'undefined' && typeof openFlowDoc === 'undefined' && typeof viewFlow === 'function',
  }));
  for (const [k, v] of Object.entries(globals)) check(v, `전역 함수가 자기 화면 것: ${k}`);

  // ---------------------------------------------------------------- 1. 첫 화면·메뉴
  check(await p.isVisible('nav a.navtop.on[data-nav=flow]'), '흐름 편집 진입 = 흐름 편집 메뉴 켜짐');
  const groups = await p.$$eval('nav > a.navtop, nav > details > summary', (els) => els.map((e) => e.textContent.trim()));
  check(JSON.stringify(groups) === JSON.stringify(['엑셀 원본·성장 로드맵', '흐름 편집', '보상·성장 지도', '보상 정책', '플레이 실험', '게임 설정과 분석']), '상단 메뉴', groups.join(' / '));
  const play = await p.$$eval('details[data-group=play] a', (els) => els.map((e) => e.textContent.trim()));
  const tools = await p.$$eval('details[data-group=tools] a', (els) => els.map((e) => e.textContent.trim()));
  check(play.join(',') === '새 실험,실행 기록,결과,성장·재화 검토,플레이 성향 비교', '플레이 실험 하위', play.join(','));
  check(tools.join(',') === '게임 데이터 표,보상 주는 방법 비교,이전 실험 비교', '게임 설정과 분석 하위', tools.join(','));
  check((await p.textContent('#guide')).includes('얼마나 자주 주고 얼마나 쓸지'), '메뉴 한 줄 안내(흐름 편집)');
  const startBtns = await p.$$eval('#f-start button', (els) => els.map((e) => e.textContent.trim()));
  check(startBtns.join(',') === '마지막 등대 예시 열기,표에서 찾기,빈 흐름 만들기', '빈 화면 시작 버튼', startBtns.join(','));
  check(!(await p.isVisible('#f-add-content')), '시작 화면에서는 편집 도구를 접음');
  await p.click('#f-start-empty'); await p.waitForSelector('#f-empty');
  check(await p.isVisible('#f-add-content') && !(await p.isVisible('#f-import')) && !(await p.isVisible('#f-new')), '+ 콘텐츠 추가는 보이고 파일 작업은 파일 메뉴에 묶임');
  check((await p.textContent('#f-open-map')).includes('보상·성장 지도'), '다른 화면 링크 이름: 보상·성장 지도');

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
  await p.click('nav a.navtop[data-nav=map]');
  await p.waitForSelector('#atlas', { timeout: 120000 });
  check(await p.evaluate(() => M.sid) === 'last_light', '보상·성장 지도 기본 게임 = 마지막 등대', await p.evaluate(() => M.sid));
  await p.goto(BASE + '/#/map/expedition'); await p.waitForSelector('#atlas', { timeout: 120000 });
  await p.click('#a-to-graph'); await p.waitForSelector('#m-svg .node', { timeout: 120000 });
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
    // 주소의 # 뒤만 바뀌면 페이지를 다시 읽지 않으므로, 이전 결과 화면의 #r-tabs 가 아니라 이 결과(src)가 그려진 화면을 기다린다
    await p.goto(`${BASE}/#/results/${src}`);
    await p.waitForFunction((s) => R.rid === s && R.doc && document.querySelector('#r-src') && document.querySelector('#r-src').value === s && document.querySelector('#r-tabs'), src, { timeout: 120000 });
    await p.click('#r-tabs [data-tab=ledger]');
    // 결과 화면이 주기적으로 다시 그려 요소가 잠깐 사라질 수 있으므로, 표가 있는 순간의 글을 한 번에 읽는다
    const txt = (await (await p.waitForFunction(() => { const c = document.querySelector('#ledger-cell'); return c && c.querySelector('.grid2') ? c.textContent : null; }, null, { timeout: 120000 })).jsonValue()).replace(/\s+/g, ' ');
    const ok = /기초/.test(txt) && /유입/.test(txt) && /지출/.test(txt) && /= 기말/.test(txt) && /환전/.test(txt);
    const cyc = await p.isVisible('#ledger-cyc');
    check(ok && (src.startsWith('run:') || cyc), `장부 열기: ${src}${src.startsWith('example') ? ' (회차별 이월·유입·지출·환전·회차 말·정합)' : ''}`, `${txt.slice(0, 80)}… 회차표 ${cyc}`);
  }


  // ---------------------------------------------------------------- 7. 마지막 등대: 접힌 지도에서 철광석의 출처·비용(1366×768, 3번 이내)
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: OUT ? 2 : 1 });
  const q = await ctx.newPage();
  q.on('pageerror', (e) => errors.push('pageerror(지도) ' + e.message));
  q.on('dialog', (d) => d.accept());
  await q.goto(BASE + '/#/flow');
  await q.waitForSelector('#f-start');
  if (OUT) await q.screenshot({ path: `${OUT}/01_first_launch.png` });
  await q.goto(BASE + '/#/map'); await q.waitForSelector('#atlas', { timeout: 120000 });
  const heads = await q.$$eval('.a-col h2', (els) => els.map((e) => e.textContent.replace('→', '').trim()));
  check(heads.join(',') === '얻는 곳,얻는 것,쓰는 곳', '지도 세 열(목표 열은 접힘)', heads.join(','));
  check((await q.$$('.a-item')).length === 3 && !(await q.$('#a-detail')) && !(await q.$('#m-chart')), '처음에는 분류만(공용 재화 3개만 개별), 상세·그래프 접힘', String((await q.$$('.a-item')).length));
  check((await q.textContent('#a-lead')).includes('어디서 얻고 어디에 쓸까요?'), '지도 제목 아래 한 줄');
  if (OUT) await q.screenshot({ path: `${OUT}/02_map_collapsed.png` });
  await q.click('[data-a-toggle="재료"]'); await q.click('[data-a-toggle="재료/잿빛 선별장"]'); await q.click('[data-a-pick="currency:ore"]');
  await q.waitForSelector('#a-detail');
  const v = async (path) => q.$eval(`#a-detail [data-a-set="${path}"]`, (e) => e.value).catch(() => null);
  const oreIn = await v('reward_rules.R/f_ore/repeat.grant.ore'), oreOut = await v('investments.t1_craft.cost.ore');
  check(oreIn === '4' && oreOut === '7', '3번 클릭: 광맥 정찰 성공마다 4 · 경비대 장비 제작 비용 7', `${oreIn} / ${oreOut}`);
  const lit = await q.$eval('[data-a-pick="activity:f_ore"]', (e) => e.className + ' ' + e.textContent).catch(() => '');
  check(/lit/.test(lit) && /성공마다 4/.test(lit), '얻는 곳 열에 광맥 정찰 강조·수량', lit.replace(/\s+/g, ' '));
  if (OUT) await q.screenshot({ path: `${OUT}/03_ore_selected.png` });
  await q.click('#a-detail [data-a-pick="investment:t1_craft"]'); await q.waitForSelector('#a-detail [data-a-list="cost"]');
  const craft = (await q.textContent('#a-detail')).replace(/\s+/g, ' ');
  const cv = [await v('investments.t1_craft.cost.ore'), await v('investments.t1_craft.cost.hanner')];
  check(cv.join(',') === '7,5' && /가지고 있어야 하는 것/.test(craft) && /설계도/.test(await q.textContent('#a-detail [data-a-list="req"]')),
    '경비대 장비 제작: 실제로 쓰는 것 철광석 7·골드 5, 설계도는 가지고 있어야 하는 것', cv.join(','));
  // 수량 수정 → 변경안 생성·플레이 결과는 이전 표시 → 실행 취소
  await q.fill('#a-detail [data-a-set="investments.t1_craft.cost.ore"]', '6'); await q.dispatchEvent('#a-detail [data-a-set="investments.t1_craft.cost.ore"]', 'change');
  await q.waitForFunction(() => M.changes.length === 1, null, { timeout: 30000 });
  check(await q.isVisible('#a-stale'), '수량 수정 뒤 플레이 실험 결과는 수정 전 값으로 표시');
  await q.click('#m-undo'); await q.waitForFunction(() => M.changes.length === 0, null, { timeout: 30000 });
  check(await v('investments.t1_craft.cost.ore') === '7', '지도 실행 취소: 비용 7 복원');
  await q.click('#a-collapse');
  check(!(await q.$('#a-detail')) && (await q.$$('.a-item')).length === 3, '전체 접기');
  await q.click('#a-find-btn'); await q.fill('#a-q', '철광'); await q.waitForTimeout(400);
  check(!!(await q.$('#a-hits [data-a-pick="currency:ore"]')), '지도 표에서 찾기: 철광석');

  // ---------------------------------------------------------------- 8. 흐름 예시 02(읽기 전용 원본 → 내 사본)
  await q.goto(BASE + '/#/flow/31e1f457a1a2'); await q.waitForSelector('#f-sum'); await q.waitForTimeout(500);
  const qsum = async () => { await q.waitForTimeout(350); const g = async (k) => (await q.textContent(`#f-sum [data-k=${k}]`)).trim(); return `${await g('produced')}/${await g('consumed')}/${await g('end')}`; };
  const endOf = async (it) => { await q.selectOption('#f-item', it); return (await qsum()).split('/')[2]; };
  check(await q.isVisible('#f-ro'), '예시는 읽기 전용 표시');
  const skip19 = await q.$$eval('.fl-pt.skip', (els) => els.map((e) => Number(e.dataset.t)));
  const e0 = [await endOf('hanner'), await endOf('ore'), await endOf('alloy_chip')];
  check(e0.join(',') === '6,2,1' && JSON.stringify(skip19) === '[19]', '흐름 02: 19분 합금 1 부족 → 충전 연속타 건너뜀, 골드 6·철광석 2·합금 1', `${e0} skip ${skip19}`);
  if (OUT) await q.screenshot({ path: `${OUT}/05a_flow02_before.png`, fullPage: true });
  await q.click('[data-lwrap="l8"] [data-qty]'); await q.fill('[data-lwrap="l8"] input[data-qtyin]', '2'); await q.press('[data-lwrap="l8"] input[data-qtyin]', 'Enter');
  const e1 = [await endOf('hanner'), await endOf('ore'), await endOf('alloy_chip')];
  check(e1.join(',') === '3,2,0' && (await q.$$('.fl-pt.skip')).length === 0, '선별 2: 골드 3·철광석 2·합금 0, 부족 없음', e1.join(','));
  if (OUT) await q.screenshot({ path: `${OUT}/05b_flow02_after.png`, fullPage: true });
  await q.click('#f-undo');
  check([await endOf('hanner'), await endOf('ore'), await endOf('alloy_chip')].join(',') === '6,2,1', '실행 취소: 원래 잔고');
  await q.click('[data-lwrap="l8"] [data-qty]'); await q.fill('[data-lwrap="l8"] input[data-qtyin]', '2'); await q.press('[data-lwrap="l8"] input[data-qtyin]', 'Enter');
  await q.click('#f-save'); await q.waitForTimeout(700);
  const copyId = (q.url().match(/#\/flow\/(\w+)$/) || [])[1];
  const orig = await api('GET', '/api/flows/31e1f457a1a2');
  check(copyId && copyId !== '31e1f457a1a2' && await q.isVisible('#f-copy') && orig.readonly && orig.doc.links.find((l) => l.id === 'l8').qty === 1,
    '저장하면 내 사본(원본 예시 수량 그대로)', `${copyId}`);

  // ---------------------------------------------------------------- 9. 표에서 찾기 → 흐름에 추가(같은 출처는 한 벌, 다른 게임 같은 ID는 별도)
  await q.goto(BASE + '/#/flow'); await q.evaluate(() => location.reload()); await q.waitForSelector('#f-start');
  await q.click('#f-start-find'); await q.waitForSelector('#find-box');
  await q.fill('#find-q', '광맥'); await q.waitForTimeout(300); await q.click('[data-fpick="c:f_ore"]');
  const lead = await q.textContent('#find-lead');
  check(/성공 보상 4종/.test(lead) && /철광석 \+4/.test(await q.textContent('#find-links')), '광맥 정찰: 성공 보상 4종(철광석 +4)', lead);
  check(/주기 계산에서 제외/.test(await q.textContent('#find-ex summary')), '반복이 아닌 보상: 주기 계산에서 제외 · 이유 보기');
  if (OUT) await q.screenshot({ path: `${OUT}/04_lookup_import.png` });
  await q.click('#find-add'); await q.waitForSelector('[data-every="10"]');
  check(/몇 분마다 실행할까요/.test(await q.textContent('#w-box h2')), '활동 추가 뒤 「몇 분마다 실행할까요?」');
  await q.click('[data-every="10"]'); await q.waitForTimeout(400);
  await q.click('#f-search'); await q.fill('#find-q', '경비대 장비 제작'); await q.waitForTimeout(300); await q.click('[data-fpick="i:t1_craft"]');
  check(/보유 조건/.test(await q.textContent('#find-ex')), '제작: 설계도는 보유 조건(소모선 아님)');
  await q.click('#find-add'); await q.waitForTimeout(400);
  await q.click('#f-search'); await q.fill('#find-q', '광맥'); await q.waitForTimeout(300); await q.click('[data-fpick="c:f_ore"]'); await q.click('#find-add'); await q.waitForTimeout(400);
  const names = await q.$$eval('.fl-i [data-iname]', (els) => els.map((e) => e.value));
  check(names.filter((n) => n === '철광석').length === 1 && names.filter((n) => n === '골드').length === 1, '같은 출처 두 번: 철광석·골드 한 벌', names.join(','));
  await q.click('#f-search'); await q.selectOption('#find-sid', 'campaign'); await q.waitForTimeout(600); await q.fill('#find-q', '광석'); await q.waitForTimeout(300);
  await q.click('[data-fpick="ore"]'); await q.click('#find-add'); await q.waitForTimeout(400);
  const names2 = await q.$$eval('.fl-i [data-iname]', (els) => els.map((e) => e.value));
  check(names2.includes('광석') && names2.filter((n) => n === '철광석').length === 1, '다른 게임의 같은 ID(ore)는 합치지 않음', names2.join(','));

  // ---------------------------------------------------------------- 10. 플레이 성향 비교
  await q.goto(BASE + '/#/players'); await q.waitForSelector('#pl-table', { timeout: 60000 });
  const rows = await q.$$eval('#pl-table tbody tr', (els) => els.length);
  check(rows === 5 && /성향/.test(await q.textContent('#guide')), '플레이 성향 비교: 5개 성향', String(rows));
  if (OUT) await q.screenshot({ path: `${OUT}/06_player_styles.png` });
  await q.selectOption('#pl-src', 'policy_fix'); await q.waitForSelector('#pl-table');
  const fx = await q.$$eval('#pl-table tbody tr', (els) => els.map((e) => e.children[1].textContent.replace(/\s+/g, '')));
  check(fx.length === 16 && fx[0].startsWith('105/120') && fx[2].startsWith('76/120'), '정책 수정 전후: 이전 규칙 C 105 · A 76 재현', fx.slice(0, 4).join(' '));
  await ctx.close();

  check(errors.length === 0, '브라우저 오류 없음', errors.join(' | '));
  await browser.close();
  console.log(`RESULT ${JSON.stringify({ failed, total: results.length })}`);
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error('FAIL 예외', e); process.exit(2); });
