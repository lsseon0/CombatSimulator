// 41차 경제 실험 화면 흐름(1366×768 · 1920×1080, 클릭만):
// 첫 화면(불러온 데이터·경제 구조·바꿀 것·실행·비교 위치, 내부 키 숨김) → 1 콘텐츠 → 2 재화·재료 → 3 성장(시스템·대상·단계·비용) →
// 4 실험(엑셀 조건 2개 골라 실행 수 확인 → 실행: 미실행 → 실행 중 → 완료) → 5 결과 비교(비교표 = API = 원장, 시간 흐름 그래프 2조건,
// 소비처 합 = 총 소비·단계 → 원장, 성장 누적, 시간 로드맵, 원장 항등식) → 잘못된 조합 변수 → 오류 상태.
// 실행: BASE=http://127.0.0.1:PORT node tests/browser/econ41.js  (tests/test_browser.py가 임시 데이터 폴더로 띄운다)
// 각 줄의 [E-…] 꼬리표는 growthsim/web/consumers.py 등록부가 화면 시험 탐침으로 찾는다.
'use strict';
const { chromium } = require('playwright');

const BASE = (process.env.BASE || 'http://127.0.0.1:8765').replace(/\/$/, '');
const OUT = process.env.OUT || '';
let failed = 0;
function check(ok, name, detail = '') {
  if (!ok) failed += 1;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`);
}
const close = (a, b, eps = 0.011) => a != null && b != null && Math.abs(Number(a) - Number(b)) <= eps;

async function flowFor(p, size, tag) {
  const errors = [];
  p.on('pageerror', (e) => errors.push('pageerror ' + e.message));
  p.on('console', (m) => { if (m.type() === 'error') errors.push('console ' + m.text()); });
  const txt = async (s) => (await p.textContent(s)).replace(/\s+/g, ' ');
  const shot = async (name) => { if (OUT) await p.screenshot({ path: `${OUT}/${tag}_${name}.png`, fullPage: false }); };

  // 0. 첫 화면
  // 45차: 첫 화면 = 시작(대표 예시·최근 파일·파일 열기) → 대표 예시 열기 → 원본 개요. 주 메뉴는 53차부터 강화 설계·원본·실험·결과 네 개
  await p.goto(BASE + '/#/start');
  await p.waitForSelector('#start-rep', { timeout: 120000 });
  check(!!(await p.$('#start-recent')) && !!(await p.$('#start-open')), `[E-FIRST] 시작 화면 세 칸(${size})`);
  await p.click('#open-rep');
  await p.waitForSelector('#ec-structure', { timeout: 120000 });
  const steps = await p.$$eval('nav.mainnav a', (els) => els.map((e) => e.textContent.trim()));
  check(steps.join(',') === '강화 설계,원본,실험,결과', `[E-FIRST] 주 메뉴 4개(${size})`, steps.join(','));
  const subs = await p.$$eval('#subnav a', (els) => els.map((e) => e.textContent.trim()));
  check(subs.join(',') === '개요,콘텐츠,품목,성장,재화 흐름,시간표,지도,보상 정책', `[E-FIRST] 원본 탭(${size})`, subs.join(','));
  const home = await txt('#app');
  check(['불러온 데이터', '경제 구조', '바꿀 수 있는 것', '어디서 실행하고 비교하나요'].every((k) => home.includes(k)), '[E-FIRST] 첫 화면 네 칸');
  check(/경제 실험판|economy_41/.test(home), '[E-FIRST] 기본 원본 = 경제 실험판', home.slice(0, 120));
  check(home.includes('전투 기능') && home.includes('성장 시스템이 아니에요'), '[E-FIRST] 전투 기능은 성장 시스템과 따로 셈');
  check(!/\bL0\d\b|N2-01|hanner|novice_25|gear_first|\{"/.test(home), '[E-FIRST] 내부 키·JSON 숨김');
  check((await txt('#guide')).length > 10, '[E-FIRST] 화면 위 한 줄 안내');
  const box = await p.$eval('#ec-where', (e) => e.getBoundingClientRect().bottom);
  check(box <= p.viewportSize().height + 260, '[E-FIRST] 실행·비교 위치가 첫 화면 근처', String(Math.round(box)));
  await shot('01_home');

  // 1~3
  await p.click('#subnav a[data-sub=contents]'); await p.waitForSelector('#ec-contents');
  check((await p.$$('#ec-contents tbody tr')).length >= 90, '[E-FIRST] 1 콘텐츠 표(96개)');
  await shot('02_contents');
  await p.click('#subnav a[data-sub=items]'); await p.waitForSelector('.ec-items');
  const it = await txt('#ec-body');
  check(['공용 재화', '지역 재료', '보유품'].every((k) => it.includes(k)), '[E-FIRST] 2 재화·재료 분류');
  await p.click('#subnav a[data-sub=growth]'); await p.waitForSelector('.ec-sys');
  const gr = await txt('#ec-body');
  check(['무기 강화', '스킬 레벨', '장비 옵션', '골드 3 + 철광석 1', '골드 8 + 방수 가죽 3'].every((k) => gr.includes(k)), '[E-GROWTH] 3 성장 단계·비용 표', gr.slice(0, 200));
  check(gr.includes('가설 데이터'), '[E-GROWTH] 가설 데이터 표시');
  await shot('03_growth');

  // 4 실험: 엑셀 조건 2개
  await p.click('nav.mainnav a[data-main=exp]'); await p.waitForSelector('#ec-explist');
  check((await p.$$('#ec-explist [data-exp]')).length === 14, '[E-RUN] 엑셀 실험 조건 14개');
  check((await p.getAttribute('#ec-state', 'data-state')) === 'idle' && (await txt('#ec-state')) === '미실행', '[E-STATE] 실행 전 = 미실행');
  await p.click('#ec-none');
  await p.waitForSelector('#ec-explist');
  await p.check('[data-exp="E01"]'); await p.check('[data-exp="E05"]');
  await p.click('#ec-adv summary');
  await p.fill('#ec-samples', '2');
  await p.click('#ec-preview'); await p.waitForSelector('#ec-plan');
  const plan = await txt('#ec-plan');
  check(plan.includes('조건 2개') && plan.includes('표본 16') && plan.includes('총 32회'), '[E-RUN] 실행 전 조건 수·총 실행 수', plan.slice(0, 80));
  await shot('04_exp');
  await p.click('#ec-run');
  let sawRunning = false;
  for (let i = 0; i < 400; i += 1) {
    const st = await p.$eval('#ec-state', (e) => e.dataset.state).catch(() => null);
    if (st === 'running') sawRunning = true;
    if (await p.$('#ec-table')) break;
    await p.waitForTimeout(150);
  }
  check(sawRunning || (await p.$('#ec-table')), '[E-STATE] 실행 중 상태를 거침');
  await p.waitForSelector('#ec-table', { timeout: 180000 });
  check((await p.getAttribute('#ec-state', 'data-state')) === 'done', '[E-STATE] 끝나면 완료');
  await shot('05_table');

  // 5 결과: 비교표 = API
  const job = (await p.evaluate(() => location.hash)).split('/').pop();
  const api = await p.evaluate(async (j) => (await fetch(`/api/econ/result?job=${j}&item=hanner`)).json(), job);
  const rows = await p.$$eval('#ec-table tbody tr', (trs) => trs.map((tr) => ({ key: tr.dataset.cond, prod: tr.querySelector('[data-col=prod]').textContent, total: tr.querySelector('[data-col=cons_total]').textContent, stock: tr.querySelector('[data-col=stock]').textContent })));
  check(rows.length === 2 && rows.every((r, i) => close(r.prod, api.rows[i].prod) && close(r.total, api.rows[i].cons_total) && close(r.stock, api.rows[i].stock)), '[E-TABLE] 화면 비교표 = 서버 집계', JSON.stringify(rows));
  const head = await p.$$eval('#ec-table th', (ths) => ths.map((t) => t.textContent.trim()));
  check(['누적 생산', '기존 성장 소비', '신규 성장 소비', '총 소비', '최종 재고(평균)', '재고 중앙값', '재고 0 표본 비율', '추가 성장 다음 단계 부족률', '평균 부족량'].every((h) => head.includes(h)), '[E-TABLE] 비교표 열', head.join(','));
  const e01 = api.rows.find((r) => r.key === 'E01');
  check(e01 && e01.cons_new === 0, '[E-TABLE] 기존 성장만 조건의 신규 소비 0');
  // 원장 재계산: 표본마다 원장을 받아 420분까지 독립 합산 → 비교표 생산·재고와 같다
  const led = await p.evaluate(async (j) => {
    const out = { prod: 0, out: 0, stock: 0, n: 0 };
    for (let s = 0; s < 16; s += 1) {
      const d = await (await fetch(`/api/econ/ledger?job=${j}&cond=E05&sample=${s}&item=hanner`)).json();
      let b = 0;
      for (const x of d.rows) { if (x.t > 420 + 1e-9) break; if (x.reason === '지급') out.prod += x.in; out.out += x.out; b = x.after; }
      out.stock += b; out.n += 1;
    }
    return out;
  }, job);
  const e05 = api.rows.find((r) => r.key === 'E05');
  check(close(led.prod / led.n, e05.prod) && close(led.stock / led.n, e05.stock), '[E-LEDGER] 화면 수치 = 원장 독립 합산', `${led.prod / led.n} vs ${e05.prod}`);

  // 시간 흐름(2조건)
  await p.click('[data-tab=flow]'); await p.waitForSelector('#ec-ch-cum');
  check((await p.$$('#ec-pick [data-sel]:checked')).length >= 2 && (await p.$$('#ec-ch-cum polyline')).length >= 4, '[E-FLOW] 누적 그래프에 2조건(생산·소비)');
  check(!!(await p.$('#ec-ch-int')) && !!(await p.$('#ec-ch-band')) && !!(await p.$('#ec-ch-stock')), '[E-FLOW] 구간·재고 분포 그래프');
  await shot('06_flow');
  // 소비처
  await p.click('[data-tab=sink]'); await p.waitForSelector('.ec-sink');
  const sinkOk = await p.$$eval('.ec-sink', (cs) => cs.map((c) => c.textContent));
  check(sinkOk.length === 2, '[E-SINK] 조건별 소비처');
  const sapi = api.sinks.E05;
  check(close(sapi.groups.reduce((a, g) => a + g.amount, 0), sapi.cons_total), '[E-SINK] 소비처 합 = 총 소비');
  await p.click('.ec-sink[data-cond=E05] tr[data-sink$="무기 강화"]');
  await p.waitForSelector('tr.ec-sub');
  check((await p.$$('tr.ec-sub')).length >= 1, '[E-SINK] 소비처 → 결제 단계');
  await shot('07_sink');
  await p.click('tr.ec-sub'); await p.waitForSelector('#ec-ledger');
  check((await txt('#ec-identity')).includes('✓'), '[E-LEDGER] 단계 → 원장, 항등식 성립');
  await shot('08_ledger');
  // 성장 누적
  await p.click('[data-tab=growth]'); await p.waitForSelector('.ec-grow');
  const g = await txt('#ec-tab');
  check(g.includes('평균 열린 단계') && g.includes('평균 투자 단계') && g.includes('켠 신규 성장이 없어요'), '[E-GROWTH] 열림·투자 구분, 끈 조건은 소비 0');
  await shot('09_growth');
  // 시간 로드맵
  await p.click('[data-tab=road]'); await p.waitForSelector('#ec-road');
  check(!!(await p.$('#ec-road-nosys')), '[E-ROAD] 신규 성장을 끈 조건은 성장 열 대신 안내');
  await p.selectOption('#ec-road-cond', 'E05'); await p.waitForFunction(() => !document.querySelector('#ec-road-nosys'));
  const rd = await txt('#ec-road');
  check(rd.includes('0~60') && rd.includes('360~420') && /무기 강화/.test(rd), '[E-ROAD] 시간 구간 행 · 성장 열', rd.slice(0, 160));
  check(!/\bL0\d\b|N2-01/.test(rd), '[E-ROAD] 내부 키 없음');
  await shot('10_road');

  // 오류 상태: 없는 변수 조합
  await p.click('nav.mainnav a[data-main=exp]'); await p.waitForSelector('[data-mode=combo]');
  await p.click('[data-mode=combo]'); await p.waitForSelector('#ec-add-axis');
  await p.click('[data-add-var="0.0"]'); await p.waitForSelector('.ec-var');
  await p.selectOption('.ec-var [data-k=var]', '지급 수량');
  await p.fill('.ec-var [data-k=target]', 'R/없는규칙'); await p.fill('.ec-var [data-k=item]', 'ore'); await p.fill('.ec-var [data-k=value]', '5');
  await p.click('#ec-preview'); await p.waitForSelector('#ec-problems');
  check((await txt('#ec-problems')).includes('없는 지급 규칙'), '[E-STATE] 잘못된 변수는 실행 전에 알림');
  await p.fill('.ec-var [data-k=target]', 'R/없는규칙');
  await p.click('#ec-run');
  await p.waitForTimeout(800);
  const st = await p.$eval('#ec-state', (e) => e.dataset.state);
  check(st === 'error' && (await txt('#ec-state')) === '오류' && (await txt('#ec-progress')).includes('실행하지 않았어요'), '[E-STATE] 오류 조건은 실행하지 않고 오류 상태', st);
  await shot('11_error');
  check(errors.length === 0, `[E-FIRST] 콘솔 오류 없음(${size})`, errors.join(' | '));
}

(async () => {
  const browser = await chromium.launch();
  for (const [w, h, tag] of [[1366, 768, 's1366'], [1920, 1080, 's1920']]) {
    const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: OUT ? 2 : 1 });
    const p = await ctx.newPage();
    await flowFor(p, `${w}×${h}`, tag);
    await ctx.close();
  }
  await browser.close();
  console.log(failed ? `FAILED ${failed}` : 'ALL OK');
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.log('FAIL exception', e && e.stack); process.exit(1); });
