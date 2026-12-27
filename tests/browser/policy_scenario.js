// 보상 정책 실사용 흐름(37차 §7-7, 1366×768, 터미널·JSON 없이):
// 지도에서 광차 호송 선택 → 지급 목적·권장량 가이드 → 보상 정책 화면 → 예시 사본 → 계획 수량 2(빈칸·음수 확인) →
// 기준 밖 사유 → 새로 고침 복구 → 초소장 계획 1·0 → 비교 실행 → 지급 기준·성장 결과·공급 → 내보내기(HTML·CSV·JSON) →
// 다시 들어오기(결과 복원) → 지난 실행 지도(읽기 전용, 그 실행의 정책) → 게임 데이터 표의 「보상 정책」·「지급 내역」.
// 실행: BASE=http://127.0.0.1:PORT node tests/browser/policy_scenario.js   (OUT=폴더 를 주면 화면 캡처 저장)
// tests/test_browser.py가 임시 데이터 폴더로 서버를 띄워 실행한다(사용자 webdata는 건드리지 않음).
'use strict';
const { chromium } = require('playwright');
const fs = require('fs');

const BASE = (process.env.BASE || 'http://127.0.0.1:8765').replace(/\/$/, '');
const OUT = process.env.OUT || '';
const RUNS = Number(process.env.RUNS || 20);
let failed = 0;
function check(ok, name, detail = '') {
  if (!ok) failed += 1;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`);
}

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: OUT ? 2 : 1, acceptDownloads: true });
  const p = await ctx.newPage();
  const errors = [];
  p.on('pageerror', (e) => errors.push('pageerror ' + e.message));
  p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push('console ' + m.text()); });
  let answer = '';
  p.on('dialog', (d) => d.accept(answer));
  const shot = async (name, full = false) => { if (OUT) await p.screenshot({ path: `${OUT}/${name}.png`, fullPage: full }); };
  const txt = async (sel) => ((await p.textContent(sel)) || '').replace(/\s+/g, ' ').trim();
  const noHScroll = async (where) => {
    const w = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check(w <= 0, `가로 스크롤 없음: ${where}`, `${w}px`);
  };
  const pick = async (name) => {
    await p.click(`[data-pol-pick]:text-is("${name}")`);
    await p.waitForFunction((n) => document.querySelector('#pol-guide .pol-card') && document.querySelector('#pol-guide').textContent.includes(n) === false || true, name);
    await p.waitForSelector('#pol-guide [data-pol-head]');
    await p.waitForTimeout(300);
  };
  const setPlan = async (key, v) => {
    const sel = `#pol-guide [data-pol-in="${key}"]`;
    await p.fill(sel, v);
    await p.dispatchEvent(sel, 'change');
    await p.waitForTimeout(600);
  };
  const lineVal = (key) => p.$eval(`#pol-guide [data-pol-line="${key}"]`, (tr) => ({ cur: tr.querySelector('[data-pol-cur]').textContent.trim(), rec: tr.querySelector('[data-pol-rec]').textContent.trim(), st: tr.querySelector('[data-pol-status]').dataset.polStatus }));

  // 1. 지도 → 광차 호송: 주는 것 위에 지급 목적·권장량
  await p.goto(BASE + '/#/map/last_light');
  await p.waitForSelector('#a-find-btn', { timeout: 30000 });
  await p.click('#a-find-btn');
  await p.fill('#a-q', '광차 호송');
  await p.waitForSelector('#a-hits [data-a-pick="activity:x26_r2_wagon"]');
  await p.click('#a-hits button.link[data-a-pick="activity:x26_r2_wagon"]');
  await p.waitForSelector('.a-detail [data-pol-head]', { timeout: 20000 });
  const head = await txt('.a-detail [data-pol-head]');
  check(head === '반복 미션 / 첫 장비 / 잿빛 선별장 / 첫 설계도 확보(P05) 후', '지도 가이드 첫 줄', head);
  check((await txt('.a-detail [data-pol-goal]')).includes('합금'), '지급 목적(합금)');
  check((await txt('.a-detail [data-pol-diff]')) === '권장 범위 안', '현행 1 · 권장 1 → 권장 범위 안');
  const order = await p.evaluate(() => { const d = document.querySelector('.a-detail'); const slot = d.querySelector('[data-pol-slot]'); const out = [...d.querySelectorAll('h4')].find((h) => h.textContent.startsWith('주는 것')); return !!(slot && out && (slot.compareDocumentPosition(out) & Node.DOCUMENT_POSITION_FOLLOWING)); });
  check(order, '가이드가 「주는 것」 위에 있음');
  await shot('01_map_guide');
  await noHScroll('지도 가이드');

  // 2. 보상 정책 화면(예시는 읽기 전용) → 사본
  await p.click('.a-detail [data-pol-open]');
  await p.waitForSelector('#pol-guide [data-pol-head]', { timeout: 20000 });
  check(await p.isVisible('#pol-clone'), '예시는 읽기 전용(사본 만들기 버튼)');
  check((await p.$$('#pol-guide [data-pol-in]')).length === 0, '예시에서는 계획 입력 없음');
  const ovTxt = await txt('.pol-list .small.muted');
  check(/유형 6 · 계획 27 · 콘텐츠 43\(연결 43\) · 지급 규칙 75 · 별도 수령 13/.test(ovTxt), '시드 규모(유형 6·계획 27·콘텐츠 43·규칙 75·수령 13)', ovTxt);
  const oor = await txt('#pol-oor');
  check(/기준 밖 1건/.test(oor) && oor.includes('초소장 격파'), '초기 주요 범위 밖은 초소장 격파 하나', oor);
  await shot('02_policy_example');
  await p.click('#pol-clone');
  await p.waitForSelector('#pol-guide [data-pol-in]', { timeout: 20000 });
  check((await txt('#pol-meta')).includes('(사본)'), '사본 만들어 편집 가능');

  // 3. 계획 수량: 빈칸 = 유지, 음수·소수 거절, 2 → 권장보다 1개 많음 · 2회 → 1회
  const wk = 'R/x26_r2_wagon/repeat|alloy_chip';
  let lv = await lineVal(wk);
  check(lv.cur === '1' && lv.rec === '1', '현행 1 / 권장 1', JSON.stringify(lv));
  await setPlan(wk, '-1');
  check(await p.isVisible('#pol-in-err'), '음수는 입력란에서 거절');
  await setPlan(wk, '1.5');
  check(await p.isVisible('#pol-in-err'), '소수는 입력란에서 거절');
  await setPlan(wk, '');
  check((await txt('#pol-guide [data-pol-diff]')).startsWith('권장 범위 안'), '빈칸은 현행 유지');
  await setPlan(wk, '2');
  const diff = await txt('#pol-guide [data-pol-diff]');
  check(diff.startsWith('권장량보다 1개 많음 · 2회 → 1회'), '계획 2 → 권장량보다 1개 많음 · 2회 → 1회', diff);
  lv = await lineVal(wk);
  check(lv.cur === '1' && lv.st === 'above', '현행 1은 그대로(원본 불변), 판정 많음', JSON.stringify(lv));
  check(/광석 3/.test(await txt('#pol-guide [data-pol-keep]')) && /골드 2/.test(await txt('#pol-guide [data-pol-keep]')), '광석 3·골드 2 유지 표시');
  check((await txt('#pol-guide [data-pol-note]')).includes('재료 확보와 실제 성장 완료는 달라요'), '재료 확보 ≠ 실제 숙련 완료 안내');
  await p.click('#pol-guide details.pol-more > summary');
  const cum2 = await p.$$eval('#pol-guide [data-pay-row="cum"] td', (td) => td.slice(1).map((x) => x.querySelector('[data-cum="2"]').textContent));
  check(/합금 조각 2/.test(cum2[0]) && /합금 조각 4/.test(cum2[1]), '두 번 누적 합금 2 → 4', cum2.join(' | '));
  await shot('03_plan_2');
  await noHScroll('콘텐츠별 가이드');

  // 4. 새로 고침 → 저장 안 한 계획 복구 → 이름 붙여 저장
  await p.reload();
  await p.waitForSelector('#pol-recovered', { timeout: 20000 });
  await p.waitForSelector('#pol-guide [data-pol-head]');
  check((await p.inputValue(`#pol-guide [data-pol-in="${wk}"]`)) === '2', '새로 고침 뒤 계획 수량 복구');
  answer = '광차 합금 2';
  await p.click('#pol-save-new');
  await p.waitForSelector('#pol-meta:has-text("광차 합금 2")', { timeout: 20000 });
  check(true, '수량 계획 「광차 합금 2」 저장');

  // 5. 기준 밖 사유(예외 요청)
  await p.waitForSelector('#pol-guide [data-pol-head]');
  await p.click('#pol-exc');
  await p.waitForSelector('#ex-ok');
  await p.click('#ex-ok');
  check((await txt('#ex-reason-err')).length > 0, '사유 없으면 저장 안 됨');
  await p.fill('#ex-reason', '반복 피로를 줄이려고 숙련 재료를 한 번에 모으는 안 검토');
  await p.fill('#ex-by', '밸런스 담당 A');
  await p.fill('#ex-at', '2027-01-31');
  await shot('04_exception');
  await p.click('#ex-ok');
  await p.waitForSelector('#pol-meta:has-text("2판")', { timeout: 20000 });
  check(true, '예외 요청 저장 → 정책 2판');

  // 6. 초소장 격파 1·0 계획(새 수량 계획 두 개)
  await p.waitForSelector('#pol-guide [data-pol-head]');
  await p.selectOption('#pol-qsel', '');
  await p.waitForSelector('#pol-guide [data-pol-head]');
  await pick('초소장 격파');
  const bk = 'R/b_region/first|alloy_chip';
  lv = await lineVal(bk);
  check(lv.cur === '2' && lv.st === 'above', '초소장 계정 첫 성공 합금 현행 2(기준 밖)', JSON.stringify(lv));
  await setPlan(bk, '1');
  await p.click('#pol-guide details.pol-more > summary');
  const payRow = (row) => p.$$eval(`#pol-guide [data-pay-row="${row}"] td`, (td) => td.slice(1).map((x) => x.textContent));
  const [f0, f1] = await payRow('first'), [r0, r1] = await payRow('repeat'), [n0, n1] = await payRow('next');
  check(/합금 조각 2/.test(f0) && /합금 조각 1/.test(f1) && /기술점 1/.test(f1) && /bp_t1/.test(f1), '계획 1: 계정 첫 성공 합금 2 → 1, 기술점·설계도 유지', f1);
  check(!/합금/.test(r1) && !/합금/.test(n1), '계획 1: 같은 회차·다음 회차 첫 성공 합금 0(회차 규칙 안 생김)', `${r1} | ${n1}`);
  answer = '초소장 합금 1';
  await p.click('#pol-save-new');
  await p.waitForSelector('#pol-meta:has-text("초소장 합금 1")', { timeout: 20000 });
  await p.selectOption('#pol-qsel', '');
  await p.waitForSelector('#pol-guide [data-pol-head]');
  await pick('초소장 격파');
  await setPlan(bk, '0');
  answer = '초소장 합금 0';
  await p.click('#pol-save-new');
  await p.waitForSelector('#pol-meta:has-text("초소장 합금 0")', { timeout: 20000 });
  // 비교용 변경안(검증 통과·중복 클릭에도 하나)
  await p.waitForSelector('#pol-draft');
  await p.click('#pol-draft');
  await p.waitForSelector('#pol-draft-ok', { timeout: 30000 });
  check(/검증을 통과한 새 변경안/.test(await txt('#pol-draft-ok')), '변경안 생성(검증 통과)');
  const draftHref = await p.$eval('#pol-draft-ok a[href^="#/design/"]', (a) => a.getAttribute('href'));
  await p.click('#pol-draft');
  await p.waitForFunction(() => /이미 있어요/.test((document.querySelector('#pol-draft-ok') || {}).textContent || ''), null, { timeout: 30000 });
  check(true, '같은 계획으로 다시 눌러도 중복 반영 안 함');

  // 7. 유형별·단계별 화면, 영향 미리보기(수량은 안 바뀜)
  await p.click('#pol-tabs [data-tab="types"], #pol-tabs button:has-text("유형별 정책")');
  await p.waitForSelector('[data-pol-type="mission"]', { timeout: 20000 });
  await p.fill('[data-t="mission"][data-k="metric"]', '숙련 재료 2회 이내 확보율');
  await p.dispatchEvent('[data-t="mission"][data-k="metric"]', 'change');
  await p.click('#pt-impact');
  await p.waitForSelector('#pol-impact');
  check((await txt('#pol-impact')).includes('지급 수량은 자동으로 바꾸지 않습니다'), '영향 미리보기: 수량 자동 변경 없음');
  await shot('05_types');
  await p.fill('#pt-reason', '반복 미션 검토 지표 구체화');
  await p.click('#pt-save');
  await p.waitForSelector('#pol-meta:has-text("3판")', { timeout: 20000 });
  check(true, '유형 정책 저장 → 3판');
  await p.click('#pol-tabs button:has-text("단계별 계획")');
  await p.waitForSelector('[data-pol-plan]', { timeout: 20000 });
  await shot('06_plans');
  await noHScroll('단계별 계획');

  // 8. 검토·공유: 비교 실행 → 지급 기준 / 성장 결과 / 공급 따로
  await p.click('#pol-tabs button:has-text("검토·공유")');
  await p.waitForSelector('#cmp-q');
  const opts = await p.$$eval('#cmp-q option', (os) => os.map((o) => [o.value, o.textContent]));
  const want = opts.filter(([, t]) => /초소장 합금/.test(t)).map(([v]) => v);
  check(want.length === 2, '비교할 계획 두 개(초소장 1·0)');
  await p.selectOption('#cmp-q', want);
  await p.fill('#cmp-seeds', '4101');
  await p.fill('#cmp-runs', String(RUNS));
  await p.click('#cmp-go');
  await p.waitForSelector('#cmp-supply', { timeout: 600000 });
  const sup = await p.$$eval('#cmp-supply tbody tr', (rs) => rs.map((r) => r.querySelector('[data-in-total]').textContent.trim()));
  check(sup.length === 3 && sup.every((x) => /^\d+$/.test(x)), '공급표: 기준·후보 2개 유입 합계', sup.join(','));
  check(await p.isVisible('#cmp-policy') && await p.isVisible('#cmp-growth'), '지급 기준과 성장 결과를 따로 표시');
  check((await txt('#cmp-policy')).includes('모두 기준 안'), '초소장 1·0 후보는 지급 기준 안');
  check((await txt('#rv-cmp')).includes('자동으로 채택하지 않아요'), '후보 자동 채택 안 함');
  await p.$eval('#rv-cmp', (e) => e.scrollIntoView());
  await shot('07_compare', false);
  await noHScroll('비교 결과');

  // 9. 내보내기: HTML(서버 없이 열림)·CSV·JSON(버전·해시)
  const dl = async (sel) => { const [d] = await Promise.all([p.waitForEvent('download'), p.click(sel)]); const f = await d.path(); return fs.readFileSync(f, 'utf-8'); };
  const html = await dl('#ex-html');
  check(html.includes('읽기 전용 공유본') && !/<script/i.test(html), 'HTML 공유본(스크립트 없음)');
  const csv = await dl('#ex-csv');
  check(csv.charCodeAt(0) === 0xfeff && csv.slice(1).startsWith('콘텐츠 ID'), 'CSV(BOM·콘텐츠 ID 첫 열)');
  const js = JSON.parse(await dl('#ex-json'));
  check(js.revision === 3 && js.pack && /^[0-9a-f]{64}$/.test(js.pack.sha256 || ''), 'JSON에 판·게임 데이터 해시', JSON.stringify(js.pack || {}).slice(0, 120));
  // 가져오기(검사 → 같은 ID 충돌 먼저 표시)
  const tmp = `${require('os').tmpdir()}/policy_import_${Date.now()}.json`;
  fs.writeFileSync(tmp, JSON.stringify(js));
  await p.setInputFiles('#imp-file', tmp);
  await p.waitForSelector('#imp-check');
  check(/같은|충돌|이미/.test(await txt('#imp-check')), '가져오기 전 충돌 표시');
  fs.unlinkSync(tmp);

  // 10. 다시 들어오기: 다른 화면 → 새로 고침 → 비교 결과·판 복원
  await p.goto(BASE + '/#/flow');
  await p.waitForTimeout(800);
  await p.goto(BASE + '/#/policy/review');
  await p.reload();
  await p.waitForSelector('#cmp-supply', { timeout: 60000 });
  check((await txt('#pol-meta')).includes('3판'), '다시 들어와도 같은 정책·판');
  const rid = await p.$eval('#cmp-res a[href^="#/results/run:"]', (a) => a.getAttribute('href').replace('#/results/run:', ''));

  // 11. 지난 실행 지도(읽기 전용): 그 실행 당시 정책·후보 데이터
  const k1 = await p.$$eval('#cmp-policy tbody tr', (rs) => rs.find((r) => r.textContent.includes('초소장 합금 1')).dataset.cand);
  await p.click(`#cmp-policy a[href="#/map/run/run:${rid}/${k1}"]`);
  await p.waitForSelector('#a-find-btn', { timeout: 30000 });
  await p.click('#a-find-btn');
  await p.fill('#a-q', '초소장');
  await p.click('#a-hits button.link[data-a-pick="activity:b_region"]');
  await p.waitForSelector('.a-detail [data-pol-line]', { timeout: 20000 });
  const rl = await p.$eval('.a-detail [data-pol-line="R/b_region/first|alloy_chip"]', (tr) => tr.querySelector('[data-pol-cur]').textContent.trim());
  check(rl === '1', `지난 실행 후보 ${k1}(초소장 합금 1) 지도: 현행 1`, rl);
  check((await p.$$('.a-detail [data-pol-in]')).length === 0 && !(await p.$('.a-detail [data-pol-open]')), '지난 실행은 읽기 전용');
  await shot('08_run_readonly');

  // 12. 게임 데이터 표: 콘텐츠 행의 「보상 정책」, 「지급 내역」 이름과 확장 열
  await p.goto(BASE + '/' + draftHref);
  await p.waitForSelector('#d-tabs', { timeout: 30000 });
  await p.click('#d-tabs [data-tab="contents"]');
  await p.waitForSelector('[data-pol-row="x26_r2_wagon"]', { timeout: 20000 });
  await p.click('[data-pol-row="x26_r2_wagon"]');
  await p.waitForSelector('#pol-dlg [data-pol-head]', { timeout: 20000 });
  check((await txt('#pol-dlg [data-pol-head]')).startsWith('반복 미션 / 첫 장비'), '표에서 같은 가이드');
  await shot('09_table_guide');
  await p.click('#pol-dlg-x');
  await p.click('#d-tabs [data-tab="policy"]');
  await p.waitForSelector('#policy-table');
  await p.check('#dp-ext');
  const ths = await p.$$eval('#policy-table th', (t) => t.map((x) => x.textContent));
  check(ths.includes('관련 목표') && ths.includes('사용처(투자 ID 비용)') && ths.includes('발동 조건'), '지급 내역 확장 열(사용처·관련 목표 따로)');
  const ci = ths.indexOf('기준 대비 변경');                       // 변경 열은 「바뀐 것만」 적는 기존 형식(빈칸 = 변경 없음)
  const blanks = await p.$$eval('#policy-table tbody tr', (rs, ci) => rs.flatMap((r) => [...r.children].map((td, i) => (i !== ci && td.textContent.trim() === '' ? i : -1)).filter((i) => i >= 0)), ci);
  check(blanks.length === 0, '지급 내역 확장 열에 빈칸 없음(해당 없음 표기)', [...new Set(blanks.map((i) => ths[i]))].join(','));

  check(errors.length === 0, '브라우저 오류 없음', errors.slice(0, 5).join(' | '));
  console.log(failed ? `FAILED ${failed}` : 'ALL OK');
  await browser.close();
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.log('FAIL exception', e.stack); process.exit(1); });
