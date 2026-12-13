// 성장·재화 검토 실사용 흐름(터미널 없이): 메뉴 → 예시 실행 → 기준 바꾸기 → 원인 → 지급처 → 보상 수정·저장 →
// 같은 조건으로 다시 실행 → 비교 → 새 성장 비용 가늠 → 변경안에 넣기 → 실제 실행 → 영향 확인 → 새로 고침 뒤 유지.
// 실행: BASE=http://127.0.0.1:PORT node tests/browser/review_scenario.js   (OUT=폴더 를 주면 1366×768 화면 캡처 저장)
// tests/test_browser.py가 임시 데이터 폴더로 서버를 띄워 실행한다(사용자 webdata는 건드리지 않음).
'use strict';
const { chromium } = require('playwright');

const BASE = (process.env.BASE || 'http://127.0.0.1:8765').replace(/\/$/, '');
const OUT = process.env.OUT || '';
let failed = 0;
function check(ok, name, detail = '') {
  if (!ok) failed += 1;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`);
}

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: OUT ? 2 : 1 });
  const p = page;
  const errors = [];
  p.on('pageerror', (e) => errors.push('pageerror ' + e.message));
  p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push('console ' + m.text()); });
  p.on('dialog', (d) => d.accept());
  const shot = async (name, full = true) => { if (OUT) await p.screenshot({ path: `${OUT}/${name}.png`, fullPage: full }); };
  const noHScroll = async (where) => {
    const w = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check(w <= 0, `가로 스크롤 없음: ${where}`, `${w}px`);
  };
  const waitCards = async (t = 240000) => { await p.waitForSelector('.rv-card', { timeout: t }); await p.waitForTimeout(300); };
  const cardText = async (key) => (await p.textContent(`.rv-card[data-metric=${key}]`)).replace(/\s+/g, ' ');

  // 1. 메뉴 → 성장·재화 검토(기록 없음 → 예시 실행)
  await p.goto(BASE + '/');
  await p.click('details[data-group=play] > summary');
  await p.click('a[data-nav=review]');
  await p.waitForSelector('#rv-body');
  check(await p.isVisible('#rv-empty'), '기록이 없으면 안내와 예시 실행 버튼');
  await shot('01_empty', false);
  await p.click('[data-example=quick]');
  await p.waitForSelector('#rv-active .bar', { timeout: 20000 }).catch(() => {});
  await shot('02_progress', false);
  await waitCards();
  check(await p.isVisible('.rv-ex'), '예시 실행 표시(내 결과와 구분)');
  check(/자동 플레이 재실행/.test(await p.textContent('#rv-mode')), '실행 방식 표시');
  const m0 = await cardText('mastery');
  check(/91\.7%/.test(m0) && /110명/.test(m0), '예시 기준: 150분 숙련 91.7%(110/120)', m0);
  await noHScroll('성장 기준표');
  await shot('03_targets');

  // 2. 기준 바꾸기(예시 → 사본, 숙련 기한 150 → 175): 같은 기록으로 다시 계산
  await p.click('#rv-crit-edit');
  await p.waitForSelector('.rv-ed .rv-met');
  await p.fill('.rv-met[data-mi="1"] [data-m=deadline_inclusive]', '175');
  await shot('04_editor', false);
  await p.click('#rv-ed-save');
  await p.waitForFunction(() => /175분/.test((document.querySelector('.rv-card[data-metric=mastery]') || {}).textContent || ''), null, { timeout: 30000 });
  const m1 = await cardText('mastery');
  check(/175분 안에/.test(m1), '기준 변경이 바로 반영(다시 실행 없음)', m1);
  check(!(await p.$('#rv-active')), '기준만 바꿨을 때 새 실행이 생기지 않음');
  const critLabel = await p.$eval('#rv-crit-sel', (s) => s.selectedOptions[0].textContent);
  check(!/\[예시\]/.test(critLabel) && /v1/.test(critLabel), '예시를 고치면 내 사본으로 저장', critLabel);
  // 잘못된 값은 칸 옆에 알림
  await p.click('#rv-crit-edit');
  await p.waitForSelector('.rv-ed .rv-met');
  await p.fill('.rv-met[data-mi="1"] [data-m=min]', '95');
  await p.fill('.rv-met[data-mi="1"] [data-m=max]', '80');
  await p.click('#rv-ed-check');
  await p.waitForFunction(() => /최대가 최소보다/.test(document.querySelector('[data-err="metrics[1]"]').textContent), null, { timeout: 10000 });
  check(true, '최소 > 최대면 그 항목 옆에 오류');
  await p.click('#rv-ed-cancel');
  // 원래 예시 기준(150분)으로 되돌려 원인 확인
  await p.selectOption('#rv-crit-sel', 'ex_first_gear');
  await waitCards();

  // 3. 원인 → 재화 관리표(합금) → 지급처
  await p.click('#rv-causes .rv-link');
  await p.waitForSelector('#rv-chart', { timeout: 30000 });
  await p.waitForTimeout(300);
  const h2 = await p.textContent('#rv-detail h2');
  check(h2.trim() === '합금 조각', '원인의 재화로 이동', h2);
  check((await p.$eval('#rv-T', (i) => i.value)) === '150', '시각 150분 유지');
  const alloyRow = (await p.textContent('#rv-wallet-table tr[data-cur=alloy_chip]')).replace(/\s+/g, ' ');
  check(/2\.87/.test(alloyRow) && /2\.78/.test(alloyRow) && /115명/.test(alloyRow) && /4명/.test(alloyRow), '합금 150분: 획득 2.87 · 소비 2.78 · 잔고 0 115명 · 부족 4명', alloyRow);
  check(/모두 일치/.test(await p.textContent('#rv-ledger')), '장부 검산 일치');
  await noHScroll('재화 관리표');
  await shot('05_wallet');
  // 그래프를 누르면 시각이 바뀌고 표·그래프가 같은 시각을 쓴다
  const box = await (await p.$('#rv-chart')).boundingBox();
  await p.click('#rv-chart', { position: { x: box.width * 0.5, y: box.height * 0.5 } });   // 화면 밖이면 스크롤해서 누름
  await p.waitForFunction(() => document.querySelector('#rv-T') && document.querySelector('#rv-T').value !== '150' && document.querySelector('#rv-chart'), null, { timeout: 30000 }).catch(() => {});
  const t2 = Number(await p.$eval('#rv-T', (i) => i.value));
  check(/누적 \d+분까지/.test(await p.textContent('.rv-time h2')) && (await p.textContent('.rv-time h2')).includes(String(t2)), '표 제목도 같은 시각');
  check(t2 > 150, '그래프 클릭으로 시각 선택', String(t2));
  await p.click('[data-t="150"]');
  await p.waitForFunction(() => document.querySelector('#rv-T') && document.querySelector('#rv-T').value === '150' && document.querySelector('#rv-chart'), null, { timeout: 30000 });
  await p.waitForTimeout(300);

  // 4. 지급처(초소장 첫 성공) → 게임 데이터 표에서 합금 2 → 1로 고치고 저장
  await p.click('[data-src="R/b_region/first"]');
  await p.waitForSelector('#rule-edit', { timeout: 20000 });
  const sel = `[data-p='["reward_rules","R/b_region/first","grant","alloy_chip"]']`;
  check(await p.isVisible(sel), '지급처 행이 바로 보임(검색어 적용)');
  await p.fill(sel, '1');
  await p.dispatchEvent(sel, 'change');
  await p.waitForTimeout(300);
  await p.click('#d-save');
  await p.waitForTimeout(800);
  await shot('06_table', false);

  // 5. 같은 조건으로 다시 실행 → 비교
  await p.click('details[data-group=play] > summary');
  await p.click('a[data-nav=review]');
  await p.waitForSelector('#rv-chart', { timeout: 60000 });
  check(await p.isVisible('#rv-tabs [data-tab=wallet].on'), '돌아오면 마지막으로 보던 탭(재화 관리표)');
  await p.click('#rv-draft-run');
  await p.check('.rv-drafts input');
  await p.click('#rv-dr-go');
  await p.waitForSelector('#rv-active', { timeout: 20000 });
  await shot('07_rerun_progress', false);
  await p.waitForFunction(() => !document.querySelector('#rv-active') && document.querySelector('#rv-cand-table'), null, { timeout: 300000 });
  await waitCards();
  const ct = (await p.textContent('#rv-cand-table')).replace(/\s+/g, ' ');
  check(/원본\(수정 전\)/.test(ct) && /검토에서 고친 변경안/.test(ct), '원본과 변경안 나란히', ct.slice(0, 160));
  check(await p.isVisible('.rv-mine'), '내 설정 실행 표시');
  await shot('08_compare');

  // 6. 새 성장 비용 가늠하기 → 변경안에 넣기 → 실제 실행
  await p.click('#rv-tabs [data-tab=wallet]');
  await p.waitForSelector('#rv-chart', { timeout: 30000 });
  await p.click('#rv-price-open');
  await p.waitForSelector('#pr-run');
  await p.fill('#pr-name', '경비대 선택 기술');
  await p.selectOption('#pr-req', 't1_craft');
  await p.selectOption('#pr-ev', 'crafted');
  await p.click('#pr-run');
  await p.waitForSelector('#pr-table', { timeout: 30000 });
  const prt = (await p.textContent('#pr-table')).replace(/\s+/g, ' ');
  check(/범위 안/.test(prt), '목표 범위 안 후보 표시', prt.slice(0, 200));
  await shot('09_price', false);
  await p.fill('#pr-id', 'guard_choice');
  await p.click('#pr-apply');
  await p.waitForSelector('#pr-rerun', { timeout: 20000 });
  check(/소비만 하는 성장/.test(await p.textContent('#pr-after')), '효과 없는 성장은 소비만 하는 성장으로 표시');
  await p.click('#pr-rerun');
  await p.waitForSelector('#rv-active', { timeout: 20000 });
  await p.waitForFunction(() => !document.querySelector('#rv-active') && document.querySelector('#rv-cand-table'), null, { timeout: 300000 });
  await waitCards();
  const ct2 = (await p.textContent('#rv-cand-table')).replace(/\s+/g, ' ');
  check(/새 성장 경비대 선택 기술/.test(ct2), '새 성장 넣은 결과가 비교표에 나옴', ct2.slice(0, 160));
  await p.click('#rv-tabs [data-tab=actors]');
  await p.waitForSelector('.rv-funnel', { timeout: 30000 });
  check((await p.$$('.rv-funnel')).length >= 2, '캐릭터별 단계');
  await noHScroll('캐릭터 비교');
  await shot('10_actors');

  // 7. 새로 고침해도 선택·기준·변경안 유지
  const before = await p.$eval('#rv-run', (s) => s.value);
  await p.reload();
  await p.waitForSelector('.rv-funnel', { timeout: 60000 });
  check((await p.$eval('#rv-run', (s) => s.value)) === before, '새로 고침 뒤 같은 실행·탭 유지');
  await p.click('#rv-tabs [data-tab=targets]');
  await waitCards();
  const opts = await p.$$eval('#rv-crit-sel option', (os) => os.map((o) => o.textContent));
  check(opts.some((o) => /첫 장비 제작과 숙련 간격/.test(o) && !/\[예시\]/.test(o)), '저장한 기준이 남아 있음');
  await p.goto(BASE + '/#/design/last_light');
  await p.waitForSelector('#d-draft');
  const dopts = await p.$$eval('#d-draft option', (os) => os.map((o) => o.textContent));
  check(dopts.some((o) => /검토에서 고친 변경안/.test(o)) && dopts.some((o) => /새 성장 경비대 선택 기술/.test(o)), '변경안 2개 저장', dopts.join(' | ').slice(0, 200));

  // 8. 좁은 창(1100px)에서도 가로 스크롤 없음
  await p.setViewportSize({ width: 1100, height: 768 });
  await p.goto(BASE + '/#/review/wallet');
  await p.waitForSelector('#rv-chart', { timeout: 60000 });
  await noHScroll('좁은 창 재화 관리표');
  await shot('11_narrow', false);

  check(errors.length === 0, '브라우저 오류 없음', errors.join(' | ').slice(0, 300));
  await browser.close();
  console.log(failed ? `FAILED ${failed}` : 'ALL OK');
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
