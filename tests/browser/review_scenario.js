// 성장·재화 검토 실사용 흐름(터미널·JSON 없이, 35차 §12):
// 마지막 등대 실행 → 장비 목표 가져오기 → 기한 바꾸기 → 원래 기록 시각과 비교 → A안 선택 → 합금 변경 → 비교 →
// A 위에 새 성장(선행·해금) → 비용 3개 이상 탐색 → 후보 만들기 → A 정책 유지 확인 → 실제 구매율 → 기존 성장 지연 →
// 캐릭터·회차 바꾸기 → 저장·새로 고침 뒤 복원.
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

let PAGE = null;
const ERRS = [];
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: OUT ? 2 : 1 });
  const p = page;
  PAGE = p;
  const errors = ERRS;
  p.on('pageerror', (e) => errors.push('pageerror ' + e.message));
  p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push('console ' + m.text()); });
  p.on('dialog', (d) => d.accept());
  const shot = async (name, full = true) => { if (OUT) await p.screenshot({ path: `${OUT}/${name}.png`, fullPage: full }); };
  const noHScroll = async (where) => {
    const w = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check(w <= 0, `가로 스크롤 없음: ${where}`, `${w}px`);
  };
  const waitCards = async (t = 300000) => { await p.waitForSelector('.rv-card', { timeout: t }); await p.waitForTimeout(300); };
  const txt = async (sel) => ((await p.textContent(sel)) || '').replace(/\s+/g, ' ');
  const waitRunDone = async () => {
    await p.waitForSelector('#rv-active', { timeout: 20000 });
    await p.waitForFunction(() => !document.querySelector('#rv-active') && document.querySelector('#rv-cand-table'), null, { timeout: 400000 });
    await waitCards();
  };

  // 1. 메뉴 → 성장·재화 검토 → 예시 실행(마지막 등대, C·A)
  await p.goto(BASE + '/');
  await p.click('details[data-group=play] > summary');
  await p.click('a[data-nav=review]');
  await p.waitForSelector('#rv-body');
  check(await p.isVisible('#rv-empty'), '기록이 없으면 안내와 예시 실행 버튼');
  await shot('01_empty', false);
  await p.click('[data-example=quick]');
  await waitCards();
  check(await p.isVisible('.rv-ex'), '예시 실행 표시(내 결과와 구분)');
  await p.waitForFunction(() => /검토 중/.test((document.querySelector('#rv-changes') || {}).textContent || ''), null, { timeout: 20000 });
  check(/검토 중: C/.test(await txt('#rv-changes')) && /원본 그대로/.test(await txt('#rv-changes')), '검토 중인 후보와 원본 대비 변경 표시', await txt('#rv-changes'));

  // 2. 장비 목표(C1B: 장비 숙련·기술 변형·동료 배정) 가져오기 → 조건 보존 확인 → 기한 150분으로
  await p.selectOption('#rv-goal', 'C1B');
  await p.waitForSelector('.rv-ed .rv-met');
  await p.waitForFunction(() => document.querySelectorAll('#rv-ed-desc li').length > 0, null, { timeout: 20000 });
  const locked = await p.$$('.rv-ed .rv-locked');
  check(locked.length >= 2, '양식에 없는 게임 조건(습득 수·동료 배정)을 잠가서 보존', `${locked.length}개`);
  const desc = await txt('#rv-ed-desc');
  check(/1회차 안에서/.test(desc) && /목표 대상 캐릭터/.test(desc), '조건 설명: 회차 범위·판정 캐릭터', desc.slice(0, 200));
  await p.fill('.rv-met[data-mi="0"] [data-m=deadline_inclusive]', '150');
  await shot('02_goal_import', false);
  await p.click('#rv-ed-save');
  await p.waitForFunction(() => /150분/.test((document.querySelector('.rv-card[data-metric=rate]') || {}).textContent || ''), null, { timeout: 60000 });
  const c1 = await txt('.rv-card[data-metric=rate]');
  check(/0명 \/ 120명/.test(c1), 'C1B 1회차 150분: 0/120명(이전 화면 110명)', c1.slice(0, 200));
  // 3. 원래 기록의 목표 달성 시각과 사람별 비교
  const sc = await txt('.rv-card[data-metric=rate] [data-source-check]');
  check(/같음 120명/.test(sc) && !/다름/.test(sc), '게임 목표 판정과 사람별 최초 시각 일치', sc);
  check(/미달|관측 미완료/.test(await txt('.rv-card[data-metric=rate] .rv-states')), '관측 상태 표시');
  await noHScroll('성장 기준표');
  await shot('03_targets');

  // 4. A안 선택 → 원본 대비 변경(초소장 첫 성공 합금 제거) 확인
  await p.selectOption('#rv-cand', 'A');
  await p.waitForFunction(() => /검토 중: A/.test((document.querySelector('#rv-changes') || {}).textContent || ''), null, { timeout: 30000 });
  const chA = await txt('#rv-changes');
  check(/원본 대비 변경 1개/.test(chA), 'A안: 원본 대비 변경 1개', chA.slice(0, 120));
  await p.click('#rv-changes summary');
  check(/R\/b_region\/first/.test(await txt('#rv-change-table')), '바뀐 값 목록에 초소장 첫 성공 합금');

  // 5. 재화 관리표(합금) → 쓰는 곳(숙련) → A와 연결된 변경안의 게임 데이터 표 → 숙련 합금 2→3 저장
  await p.click('#rv-tabs [data-tab=wallet]');
  await p.waitForSelector('#rv-chart', { timeout: 60000 });
  await p.click('#rv-wallet-table tr[data-cur=alloy_chip]');
  await p.waitForFunction(() => /합금 조각/.test((document.querySelector('#rv-detail h2') || {}).textContent || '') && document.querySelector('#rv-cost-history'), null, { timeout: 30000 });
  const ch = await txt('#rv-cost-history');
  check(/경비대 장비/.test(ch), '합금을 쓰는 성장의 비용 이력(선행·확보·투자 가능·투자)', ch.slice(0, 160));
  await shot('04_wallet_cost');
  await p.click('[data-sink="t1_mastery"]');
  const sel = `[data-p='["investments","t1_mastery","cost","alloy_chip"]']`;
  await p.waitForSelector(sel, { timeout: 30000 });
  const draftId = await p.evaluate(() => location.hash.split('/').pop());
  const d0 = await p.evaluate(async (id) => (await (await fetch(`/api/drafts/${id}`)).json()), draftId);
  check(d0.origin && d0.origin.cand === 'A', '검토 중인 A안과 연결된 변경안을 엶(가장 최근 변경안이 아님)', JSON.stringify(d0.origin || {}).slice(0, 120));
  check(JSON.stringify(((d0.patch.reward_rules || {})['R/b_region/first'] || {}).grant || {}).includes('"alloy_chip":null'), '변경안에 A의 합금 제거가 들어 있음');
  await p.fill(sel, '3');
  await p.dispatchEvent(sel, 'change');
  await p.waitForTimeout(300);
  await p.click('#d-save');
  await p.waitForTimeout(800);
  await shot('05_table', false);

  // 6. 검토로 돌아와 A안(검토 중인 후보)과 변경안 비교 실행
  await p.click('details[data-group=play] > summary');
  await p.click('a[data-nav=review]');
  await p.waitForSelector('#rv-chart', { timeout: 60000 });
  await p.click('#rv-draft-run');
  await p.waitForSelector('.rv-drafts input');
  await p.check(`.rv-drafts input[value="${draftId}"]`);
  await p.click('#rv-dr-go');
  await waitRunDone();
  const ct = await txt('#rv-cand-table');
  check(/A · .*검토 중인 후보/.test(ct), '비교 기준은 검토 중인 A안', ct.slice(0, 200));
  await shot('06_compare');

  // 7. 변경안 후보(A + 숙련 합금 3)를 검토 중으로 → 새 성장 비용 가늠(선행 t1_craft, 골드 2~4 → 3개 조합)
  await p.selectOption('#rv-cand', 'D1');
  await p.waitForFunction(() => /원본 대비 변경 2개/.test((document.querySelector('#rv-changes') || {}).textContent || ''), null, { timeout: 30000 }).catch(() => {});
  check(/원본 대비 변경 2개/.test(await txt('#rv-changes')), '변경안 후보: A의 변경 + 숙련 합금(2개)', await txt('#rv-changes'));
  await p.click('#rv-tabs [data-tab=wallet]');
  await p.waitForSelector('#rv-chart', { timeout: 60000 });
  await p.click('#rv-price-open');
  await p.waitForSelector('#pr-run');
  await p.fill('#pr-name', '경비대 선택 기술');
  await p.selectOption('#pr-req', 't1_craft');
  await p.selectOption('.rv-range [data-r=cur]', 'hanner');
  await p.fill('.rv-range [data-r=min]', '2');
  await p.fill('.rv-range [data-r=max]', '4');
  await p.click('#pr-run');
  await p.waitForSelector('#pr-table', { timeout: 30000 });
  const rows = await p.$$('#pr-table tbody tr');
  check(rows.length >= 3, '비용 3개 이상 탐색', `${rows.length}개`);
  const fn = await txt('#pr-funnel');
  check(/전체 \d+/.test(fn) && /해금 \d+/.test(fn), '깔때기: 전체 → 대상 → 해금', fn.slice(0, 200));
  const th = await txt('#pr-table thead');
  check(/해금자 중/.test(th) && /대상 전체 중/.test(th), '비율 두 가지(해금자 중·전체 중)');
  await shot('07_price', false);
  // 입력을 바꾸면 이전 결과는 지워진다
  await p.fill('.rv-range [data-r=max]', '5');
  await p.dispatchEvent('.rv-range [data-r=max]', 'change');
  check(await p.isVisible('#pr-stale'), '입력이 바뀌면 이전 결과를 지우고 다시 계산 안내');
  // 회차 2 해금 → 누적 150분에는 해금자 0명 → 대상 없음
  await p.selectOption('#pr-cycle', '2');
  await p.click('#pr-run');
  await p.waitForSelector('#pr-none', { timeout: 30000 });
  check(/대상 없음/.test(await txt('#pr-none')), '2회차 해금 + 150분: 해금 0명 → 대상 없음(0% 아님)');
  await p.selectOption('#pr-cycle', '');
  await p.fill('.rv-range [data-r=max]', '4');
  await p.click('#pr-run');
  await p.waitForFunction(() => document.querySelector('#pr-table') && !document.querySelector('#pr-none'), null, { timeout: 30000 });

  // 8. 능력치 상승 효과로 후보 만들기 → A 정책 유지 확인
  await p.selectOption('#pr-kind', 'stat');
  await p.waitForSelector('#pr-stat');
  check(await p.$eval('#pr-kind option[value=repeat]', (o) => o.disabled), '엔진이 계산하지 않는 효과(반복 구매)는 고를 수 없음');
  await p.fill('#pr-id', 'guard_choice');
  await p.click('#pr-apply');
  await p.waitForSelector('#pr-applied', { timeout: 30000 });
  const ap = await txt('#pr-applied');
  check(/출처 후보:/.test(ap) && /2개 항목을 그대로 유지/.test(ap), '출처 후보와 유지한 변경 표시', ap.slice(0, 200));
  await p.click('#pr-applied details:nth-of-type(2) summary');
  const kept = await txt('#pr-applied details:nth-of-type(2)');
  check(/R\/b_region\/first/.test(kept) && /t1_mastery/.test(kept), 'A의 합금 제거와 숙련 합금 변경을 유지', kept.slice(0, 200));
  await shot('08_applied', false);

  // 9. 실제 구매율: 출처 후보(새 성장 전)와 같은 시드로 실행 → 새 성장 보고서
  await p.click('#pr-rerun');
  await waitRunDone();
  await p.waitForSelector('#rv-growth-report h2', { timeout: 60000 });
  const gr = await txt('#rv-growth-report');
  check(/실제 구매/.test(gr) && /해금된 사람/.test(gr) && /효과 실제 적용/.test(gr), '새 성장 자체 성과', gr.slice(0, 200));
  check(/가늠값/.test(gr), '가늠값과 실제값 비교');
  check(await p.isVisible('#rv-impact'), '기존 성장 영향 표');
  const gcx = await txt('#rv-gr-context');
  check(/평가 시각/.test(gcx) && /관측한 \d+명/.test(gcx), '보고서 대상·평가 시각·관측 인원 표시(36차)', gcx.slice(0, 200));
  check(/효과 단계/.test(await txt('#rv-gr-stages')), '효과 단계(구매 → 실제 적용) 표시(36차)', (await txt('#rv-gr-stages')).slice(0, 200));
  check(/소비 합계/.test(await txt('#rv-gr-spent')), '평가 시각까지 소비 합계·1인 평균 표시(36차)', (await txt('#rv-gr-spent')).slice(0, 200));
  check(!(await p.isVisible('#rv-gr-mismatch')), '가격 탐색과 같은 조건으로 보고(조건 불일치 경고 없음)');
  const ct2 = await txt('#rv-cand-table');
  check(/새 성장 전/.test(ct2) && /경비대 선택 기술/.test(ct2), '원래 후보와 새 성장 후보 나란히', ct2.slice(0, 200));
  await noHScroll('새 성장 보고서');
  await shot('09_growth_report');

  // 10. 캐릭터·회차 바꾸기
  const roan = await p.$eval('#rv-char', (s) => [...s.options].find((o) => /로안/.test(o.textContent)).value);
  await p.selectOption('#rv-char', roan);
  await p.click('#rv-tabs [data-tab=actors]');
  await p.waitForSelector('.rv-funnel, #rv-actor-none', { timeout: 60000 });
  const fun = await p.$$('.rv-funnel');
  check(fun.length === 1 && /로안/.test(await txt('.rv-funnel h3')), '캐릭터 비교도 고른 캐릭터만(전체 강제 없음)');
  check((await p.$$('.rv-funnel [data-state]')).length >= 1, '사람마다 멈춘 단계 표시');
  await shot('10_actors');
  await p.selectOption('#rv-char', 'all');
  await p.click('#rv-tabs [data-tab=wallet]');
  await p.waitForSelector('#rv-wallet-table', { timeout: 60000 });
  await p.selectOption('#rv-clock', 'cycle_minutes');
  await p.waitForSelector('#rv-cycle', { timeout: 30000 });
  await p.selectOption('#rv-cycle', '2');
  await p.waitForFunction(() => /2회차 진입 후/.test((document.querySelector('.rv-time h2') || {}).textContent || ''), null, { timeout: 60000 });
  check(/이월/.test(await txt('#rv-wallet-table thead')) || await p.isVisible('#rv-no-target'), '회차 기준: 이월 열(또는 대상 없음 안내)');
  await shot('11_cycle2');

  // 11. 새로 고침 뒤 복원
  const before = await p.$eval('#rv-run', (s) => s.value);
  await p.reload();
  await p.waitForSelector('#rv-wallet-table', { timeout: 60000 });
  check((await p.$eval('#rv-run', (s) => s.value)) === before, '새로 고침 뒤 같은 실행·탭 유지');
  check((await p.$eval('#rv-clock', (s) => s.value)) === 'cycle_minutes', '시간 기준 유지');
  await p.selectOption('#rv-clock', 'play_minutes');
  await p.waitForSelector('#rv-wallet-table', { timeout: 60000 });
  await p.click('#rv-tabs [data-tab=targets]');
  await waitCards();
  const opts = await p.$$eval('#rv-crit-sel option', (os) => os.map((o) => o.textContent));
  check(opts.some((o) => /게임 목표 C1B/.test(o) && !/\[예시\]/.test(o)), '저장한 기준(목표에서 가져온 것)이 남아 있음');
  await p.goto(BASE + '/#/design/last_light');
  await p.waitForSelector('#d-draft');
  const dopts = await p.$$eval('#d-draft option', (os) => os.map((o) => o.textContent));
  check(dopts.some((o) => /검토에서 연 변경안/.test(o)) && dopts.some((o) => /경비대 선택 기술/.test(o)), '변경안 2개 저장', dopts.join(' | ').slice(0, 200));

  // 12. 좁은 창(1100px)
  await p.setViewportSize({ width: 1100, height: 768 });
  await p.goto(BASE + '/#/review/wallet');
  await p.waitForSelector('#rv-chart', { timeout: 60000 });
  await noHScroll('좁은 창 재화 관리표');

  check(errors.length === 0, '브라우저 오류 없음', errors.join(' | ').slice(0, 300));
  await browser.close();
  console.log(failed ? `FAILED ${failed}` : 'ALL OK');
  process.exit(failed ? 1 : 0);
})().catch(async (e) => {
  console.error(e);
  console.error('errors:', ERRS.join(' | ').slice(0, 1500));
  try { console.error('hash:', await PAGE.evaluate(() => location.hash), 'body:', ((await PAGE.textContent('#rv-body')) || '').replace(/\s+/g, ' ').slice(0, 600)); } catch (_e) { /* 화면 없음 */ }
  process.exit(1);
});
