// 강화 설계 화면의 공통 동선(본편 enhance53.js와 웹 데모 portfolio_enhance.js가 함께 쓴다).
// 기대값은 지시서 v2의 검산표(+14→+15: 25·27·30·35·38·100%, 가상 원가 100/120/150, 재료 7·19)를 손으로 적은 것이다. 화면이 낸 값을 기대값으로 쓰지 않는다.
'use strict';
const K = (k) => `[data-k="${k}"]`;

module.exports = async function steps(p, check, { shot = async () => {} } = {}) {
  const settle = async (fn) => { await fn(); await p.waitForTimeout(450); await p.waitForFunction(() => { const r = document.querySelector('[data-state=ready]'); return r && !r.dataset.busy; }); };
  const row = (c) => p.$eval(`[data-cmp="${c}"]`, (r) => Object.fromEntries([...r.querySelectorAll('td')].map((d) => [d.dataset.l, d.textContent])));
  const plan = (n) => p.$$eval('#e-plans tbody tr', (rs, n) => { const r = rs.find((x) => x.querySelector('th').textContent === n); return r ? [...r.querySelectorAll('td')].map((d) => d.textContent) : null; }, n);
  const same = (got, want) => Object.entries(want).every(([k, v]) => got[k] === v);
  const open = (v) => settle(() => p.selectOption(K('open'), v));

  // ① 첫 화면에서 +6 → +5 → 되돌리기
  await p.setViewportSize({ width: 1366, height: 768 });
  await p.evaluate(() => window.scrollTo(0, 0));
  const first = await p.evaluate(() => ['.e-steps', '[data-k="up:high"]', '.e-cmp [data-cmp="p1"]'].map((s) => { const r = document.querySelector(s).getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }));
  check(first.every(Boolean), '[E53-FIRST] 단계표 · 보정 입력 · 단계 비교가 첫 화면에 함께 보임', JSON.stringify(first));
  const six = await row('p1'), none = await row('p0');
  check(same(none, { '첫 시도': '25%', '5회 안 성공': '84.56%', '평균 시도': '3.084회', '시도 P90': '6회', '확정까지': '15.44%' }), '[E53-FIRST] 기본 강화', JSON.stringify(none));
  check(same(six, { '첫 시도': '31%', '5회 안 성공': '90.22%', '평균 시도': '2.72회', '시도 P90': '5회', '확정까지': '9.78%', '평균 비용': '미산정' }), '[E53-FIRST] 상위 +6%p', JSON.stringify(six));
  await settle(() => p.click(K('up-:high')));
  const five = await row('p1');
  check(same(five, { '첫 시도': '30%', '5회 안 성공': '89.42%', '평균 시도': '2.777회', '시도 P90': '6회', '확정까지': '10.58%' }) && same(await row('pp'), six), '[E53-FIRST] +5%p로 내리면 P90이 5회 → 6회, 바꾸기 전 줄이 남음', JSON.stringify(five));
  check((await p.textContent('#e-read')).includes('5회까지 89.42%') && (await p.inputValue(K('up:basic'))) === '3', '[E53-FIRST] 경계의 까닭을 읽는 줄 · 일반 보정은 그대로');
  check((await p.textContent('[data-row="13"] [data-l="보정 후 확률"]')) === '40 42 45 100%' , '[E53-FIRST] 다른 단계도 함께 바뀌고 확정 시도는 그대로', await p.textContent('[data-row="13"] [data-l="보정 후 확률"]'));
  await shot('01_first');
  await settle(() => p.click(K('undo')));
  check(JSON.stringify(await row('p1')) === JSON.stringify(six), '[E53-FIRST] 되돌리면 처음 값');

  const cut = await p.$eval('#e-pay .e-wrap', (e) => [e.scrollWidth, e.clientWidth]);
  check(cut[0] <= cut[1], '[E53-FIRST] 손익분기 단가 열이 잘리지 않음(1366px)', cut.join(' / '));

  // 영수증: 확정 시도에는 재료를 쓰지 않는다
  await settle(() => p.selectOption(K('try'), '5'));
  const rc = await p.$eval('.e-2nd .e-r', (x) => x.textContent);
  check(rc.includes('100%') && !/강화석(·|0)*1$/.test(rc), '[E53-FIRST] 확정(6번째) 시도의 영수증', rc.slice(0, 60));
  await settle(() => p.selectOption(K('try'), '0'));

  // ② 가상 예시: 상위 단가 19 → 30, 비우면 금액만 미산정
  await open('@virtual');
  const cost = { none: ['1,014', '1,480', '1,600'], basic: ['1,008', '1,483', '1,614'], high: ['1,036', '1,520', '1,670'], last: ['1,009', '1,507', '1,635'], mix: ['1,012', '1,483', '1,647'] };
  const names = { none: '기본 강화', basic: '일반 상시', high: '상위 상시', last: '마지막만 상위', mix: '내 혼합안' };
  for (const [k, w] of Object.entries(cost)) { const r = await plan(names[k]); check(!!r && r.slice(8, 11).join() === w.join(), `[E53-VIRTUAL] ${names[k]} 평균·P90·P95`, r && r.slice(8, 11).join(' / ')); }
  const v19 = await row('p1');
  check(v19['평균 비용'] === '457.91', '[E53-VIRTUAL] 단가 19: 상위 평균이 기본(462.65)보다 낮음', v19['평균 비용']);
  await settle(async () => { await p.fill(K('price:high'), '30'); await p.press(K('price:high'), 'Tab'); });
  const v30 = await row('p1');
  check(v30['평균 비용'] === '486.76' && v30['5회 안 성공'] === '90.22%' && (await row('p0'))['평균 비용'] === '462.65', '[E53-VIRTUAL] 단가 30: 순서가 뒤집히고 확률은 그대로', JSON.stringify(v30));
  await shot('02_virtual');
  await settle(async () => { await p.fill(K('price:high'), ''); await p.press(K('price:high'), 'Tab'); });
  const blank = await row('p1');
  check(blank['평균 비용'] === '미산정' && blank['비용 P90'] === '미산정' && blank['시도 P90'] === '5회' && blank['평균 재료'] === '2.62개', '[E53-VIRTUAL] 단가를 비우면 금액만 미산정', JSON.stringify(blank));
  check((await p.getAttribute('#e-path', 'data-path')) === 'none' && (await p.textContent('#e-path')).includes('성장 경로에 넣지 않는다'), '[E53-VIRTUAL] 가상 예시에는 경로 결과가 붙지 않음');
  await open('@base');

  // 기준: 적기 전에는 넘음·못 넘음이 없고, 모두 못 넘으면 그대로 알린다
  check(!/넘음/.test(await p.$eval('#e-plans tbody', (x) => x.textContent)), '[E53-FIRST] 관찰만일 때 합격·불합격 없음');
  await settle(() => p.selectOption(K('cm'), 'within')); await settle(async () => { await p.fill(K('cv'), '99.9'); await p.press(K('cv'), 'Tab'); });
  check((await p.$('#e-none')) !== null, '[E53-FIRST] 모든 안이 기준을 못 넘으면 그 사실을 남김');
  await open('@base');
  const body = await p.evaluate(() => document.body.innerText);
  check(!/정답|최적안|추천안/.test(body), '[E53-FIRST] 정답·추천을 고르지 않음');
  return { row, plan, settle, open, same, K };
};
