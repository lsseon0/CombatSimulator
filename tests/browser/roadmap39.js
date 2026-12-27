// 39차 엑셀 원본 · 성장 로드맵 실사용 흐름(1366×768, 명령줄·키 입력 없이 클릭과 파일 선택만):
// 첫 화면(파일·목표 단계·실제 성장·다음 행동) → 오류 사본(시트·칸·고칠 방법, 실행 막힘) → 기획자 엑셀(신규 콘텐츠·신규 품목·지급처·
// 비용·지급량 변경)을 올려 검증 → 실행 → 검토선·축 그래프·목표 → 73분 역산 → 신규 품목·콘텐츠 상세(엑셀 칸) →
// 기준 확장판 실행 후 변경 전후 비교(입력 차이 칸) → 검토 묶음 공유 → 묶음 다시 열기(재현됨) → 잘못된 파일 올리기(기준 유지).
// 40차: 정책 판정(분자·분모·셀) · 엑셀 한 칸 변경 → 위반 해소 · 로드맵 품질 · 가장 이른 필수 미달 → 역산·배분(수량) ·
// 실제 성장 그래프 구간 → 사건·장부·엑셀 칸(필터 유지) · 콘텐츠 첫 화면 순서(목적→권장→현재→위반→근거) · 승인 묶음 차단.
// 실행: BASE=http://127.0.0.1:PORT PYTHON=python node tests/browser/roadmap39.js  (tests/test_browser.py가 임시 데이터 폴더로 띄운다)
// 각 줄의 [R-…] 꼬리표는 growthsim/web/consumers.py 등록부가 화면 시험 탐침으로 찾는다.
'use strict';
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const BASE = (process.env.BASE || 'http://127.0.0.1:8765').replace(/\/$/, '');
const PY = process.env.PYTHON || 'python3';
const ROOT = path.resolve(__dirname, '..', '..');
const OUT = process.env.OUT || '';
const XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
let failed = 0;
function check(ok, name, detail = '') {
  if (!ok) failed += 1;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`);
}

(async () => {
  // 기획자가 엑셀에서 고친 파일(tools/make_variants39.py planner: openpyxl로 행 추가·값 변경 후 저장)
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'rm39-'));
  const planner = path.join(tmp, 'planner.xlsx');
  execFileSync(PY, [path.join(ROOT, 'tools', 'make_variants39.py'), 'planner', planner], { cwd: ROOT });
  const broken = path.join(tmp, 'broken.xlsx');
  fs.writeFileSync(broken, Buffer.from('this is not an excel file'));
  const errCopy = path.join(ROOT, 'packs', 'workbook', 'last_light_expansion_39_errors.xlsx');
  // 엑셀 한 칸 변경(지급표 H64 합금 조각 2 → 1): 정책 B2 권장 0~1 안으로
  const oneCell = path.join(tmp, 'one_cell.xlsx');
  execFileSync(PY, ['-c', [
    'import sys; sys.path.insert(0, "tools")',
    'from xledit import Book',
    'b = Book(open("packs/workbook/last_light_expansion_39.xlsx", "rb").read())',
    'b.update("rewards", {"rule": "R/b_region/first", "item": "alloy_chip"}, qty=1)',
    `open(${JSON.stringify(oneCell)}, "wb").write(b.save())`].join('\n')], { cwd: ROOT });

  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: OUT ? 2 : 1 });
  const p = await ctx.newPage();
  const errors = [];
  p.on('pageerror', (e) => errors.push('pageerror ' + e.message));
  p.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push('console ' + m.text()); });
  if (process.env.DEBUG) p.on('request', (r) => { if (r.url().includes('/api/')) console.log('req', r.method(), r.url().replace(BASE, '')); });
  const shot = async (n) => { if (OUT) await p.screenshot({ path: `${OUT}/${n}.png` }); };
  const txt = async (sel) => ((await p.textContent(sel)) || '').replace(/\s+/g, ' ').trim();
  const noHScroll = async (where) => {
    const w = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check(w <= 0, `[R-FIRST] 가로 스크롤 없음: ${where}`, `${w}px`);
  };
  const tab = async (t) => { await p.click(`[role=tab][data-tab="${t}"]`); await p.waitForTimeout(300); };
  const pickSrc = async (id) => { await p.selectOption('#rm-src', id); await p.waitForSelector('#rm-summary'); await p.waitForTimeout(400); };
  const runAndWait = async () => {
    await p.click('#rm-run');
    await p.waitForSelector('#rm-progress[data-state="done"]', { timeout: 600000 });
    await p.waitForSelector('#rm-growth [data-k="req-ok"]', { timeout: 60000 });
  };
  const upload = async (file) => {
    const before = await p.$$eval('#rm-src option', (os) => os.length);
    // 한글 파일 이름은 경로가 아니라 이름으로 넘긴다(Playwright는 비ASCII 경로 파일을 넣지 못함 · 앱은 이름을 데이터로만 쓴다)
    await p.setInputFiles('#rm-file', { name: '기획자_수정본.xlsx', mimeType: XLSX, buffer: fs.readFileSync(file) });
    await p.waitForFunction((n) => document.querySelectorAll('#rm-src option').length > n, before, { timeout: 180000 });
    return before;
  };

  // 1. 첫 화면: 메뉴 첫 항목 → 확장판. 1366×768 첫 화면 안에 원본·목표 단계·실제 성장·다음 행동
  await p.goto(BASE + '/');
  await p.click('a[data-nav="roadmap"]');
  await p.waitForSelector('#rm-summary');
  const box = await p.$eval('#rm-summary', (e) => { const r = e.getBoundingClientRect(); return { top: r.top, bottom: r.bottom }; });
  check(box.bottom <= 768, '[R-FIRST] 요약이 첫 화면 안', `bottom ${Math.round(box.bottom)}`);
  const sum = await txt('#rm-summary');
  check(['원본 파일', '목표 단계', '실제 성장', '다음 행동'].every((k) => sum.includes(k)), '[R-FIRST] 요약 네 칸', sum.slice(0, 160));
  check(/last_light_expansion_39\.xlsx|확장판/.test(sum), '[R-FIRST] 기본 원본은 96개 확장판', sum.slice(0, 80));
  await noHScroll('첫 화면');
  await shot('r1_first');

  // 2. 검증 탭: 규모
  const scale = await p.$$eval('#rm-scale [data-k]', (bs) => Object.fromEntries(bs.map((b) => [b.dataset.k, Number(b.textContent)])));
  check(scale.contents === 96 && scale.items >= 24 && scale.growth >= 161, '[R-VALIDATE] 확장판 규모 96 · 품목 ≥24 · 성장 ≥161', JSON.stringify(scale));
  check(!!(await p.$('#rm-valid-ok')), '[R-VALIDATE] 확장판 오류 없음');
  // 40차 D: 지급 행 정책 판정(실행 차단 0 · 확정 차단 2 = B2 권장 초과 지급표!H64 + 미승인 예외)
  const polState = async () => p.$eval('#rm-policy', (e) => ({ run: Number(e.dataset.runBlock), confirm: Number(e.dataset.confirmBlock) }));
  const polRows = async () => p.$$eval('#rm-policy-findings tbody tr', (trs) => trs.map((tr) => [tr.dataset.pcode, tr.dataset.plevel, ...[...tr.querySelectorAll('code.cell')].map((c) => c.textContent)]));
  const pol0 = await polState(), pf0 = await polRows();
  check(pol0.run === 0 && pol0.confirm === 2 && pf0.length === 2 && pf0.some((r) => r[0] === 'above' && r[1] === 'confirm' && r.includes('지급표!H64'))
    && pf0.some((r) => r[0] === 'exception_unapproved'), '[R-POLICY] 확장판 정책 판정: 실행 차단 0 · 확정 차단 2 · 지급표!H64', JSON.stringify({ pol0, pf0 }));
  const q = await p.$eval('#rm-quality', (e) => ({ ...e.dataset }));
  check(q.total === '96' && q.linked === '19' && q.empty === '18' && q.regress === '16' && q.nameConflict === '1', '[R-VALIDATE] 로드맵 품질 96단계 · 연결 19 · 빈 18 · 역행 16 · 이름 불일치 1', JSON.stringify(q));
  // 엑셀 한 칸(H64 2→1)만 고쳐 올리면 같은 판정 경로에서 위반이 0이 된다
  const nOne = await p.$$eval('#rm-src option', (os) => os.length);
  await p.setInputFiles('#rm-file', { name: '한칸_수정.xlsx', mimeType: XLSX, buffer: fs.readFileSync(oneCell) });
  await p.waitForFunction((n) => document.querySelectorAll('#rm-src option').length > n, nOne, { timeout: 180000 });
  await p.waitForSelector('#rm-policy');
  const pol1 = await polState();
  check(pol1.run === 0 && pol1.confirm === 0 && (await polRows()).length === 0 && (await txt('#rm-src-name')).includes('한칸_수정'), '[R-POLICY] 한 칸 변경 → 확정 차단 2 → 0', JSON.stringify(pol1));
  await pickSrc('ex-expansion');

  // 3. 오류 사본: 모든 오류가 시트·칸·고칠 방법과 함께, 실행 버튼 막힘
  await pickSrc('ex-errors');
  await p.waitForSelector('#rm-errors');
  const errs = await p.$$eval('#rm-errors tbody tr', (trs) => trs.map((tr) => [...tr.children].map((td) => td.textContent.trim())));
  check(errs.length >= 10 && errs.every((r) => r[0] && /^[A-Z]+\d+$/.test(r[1]) && r[3] && r[4]), '[R-ERRORS] 오류 10칸 이상 · 시트·칸·내용·고칠 방법', `${errs.length}행 ${JSON.stringify(errs[0])}`);
  check(errs.some((r) => /순환/.test(r[3])) && errs.some((r) => /수식/.test(r[3])) && errs.some((r) => /음수|0보다/.test(r[3])), '[R-ERRORS] 순환·수식·음수 오류 포함');
  check(await p.$eval('#rm-run', (b) => b.disabled), '[R-ERRORS] 오류가 있으면 실행 막힘');
  check((await txt('#rm-next')).includes('오류'), '[R-ERRORS] 다음 행동이 오류 수정');
  await shot('r2_errors');

  // 4. 기획자 엑셀 올리기(신규 콘텐츠 exp39_901 · 신규 품목 slag_seal · 지급처·비용·지급량 변경)
  const nBefore = await upload(planner);
  await p.waitForSelector('#rm-valid-ok', { timeout: 180000 });
  const nAfter = await p.$$eval('#rm-src option', (os) => os.length);
  const scale2 = await p.$$eval('#rm-scale [data-k]', (bs) => Object.fromEntries(bs.map((b) => [b.dataset.k, Number(b.textContent)])));
  check(nAfter === nBefore + 1 && scale2.contents === 97 && scale2.items === scale.items + 1, '[R-VALIDATE] 올린 파일 검증 통과 · 콘텐츠 97 · 품목 +1', JSON.stringify(scale2));
  check((await txt('#rm-src-name')).includes('기획자_수정본'), '[R-VALIDATE] 올린 파일 이름 표시');
  const upId = await p.$eval('#rm-src', (s) => s.value);

  // 5. 실행(빠른 확인) → 결과 탭
  await runAndWait();
  await tab('result');
  await p.waitForSelector('#rm-lines');
  const lines = await p.$$eval('#rm-lines [data-line]', (trs) => trs.map((tr) => [tr.dataset.line, tr.querySelector('[data-verdict]')?.dataset.verdict]));
  check(lines.length === 3 && lines.every((l) => ['충족', '미달', '미관측'].includes(l[1])), '[R-RESULT] 검토선 3개 · 판정', JSON.stringify(lines));
  const chart = await p.$eval('#rm-axis-chart', (s) => ({ paths: s.querySelectorAll('path,polyline').length, titles: s.querySelectorAll('title').length }));
  check(chart.paths >= 2 && chart.titles >= 2, '[R-RESULT] 성장 축 그래프(실제 기록) · 마우스 올림 설명', JSON.stringify(chart));
  const goals = await p.$$eval('#rm-goals [data-goal]', (trs) => trs.length);
  check(goals >= 10, '[R-RESULT] 목표 표', `${goals}개`);
  check(/\d+\/\d+/.test(await txt('#rm-growth')), '[R-RESULT] 요약의 실제 성장 갱신', await txt('#rm-growth'));
  // 40차 G·K: 실제 성장 그래프 → 구간 → 사건·장부·엑셀 칸. 화면 값 = 같은 조건의 API 값(독립 집계 대조는 tests/test_growth_api40.py)
  const getJ = (u) => p.evaluate(async (x) => (await fetch(x)).json(), u);
  const drillCheck = async (label, n) => {
    const cols = await p.$$('#rm-axis-chart rect.rm-hitcol');
    await cols[Math.floor(cols.length / 3)].click();
    await p.waitForSelector('#rm-gdrill-box', { timeout: 60000 });
    const dr = await p.$eval('#rm-gdrill-box', (e) => ({ t0: e.dataset.t0, t1: e.dataset.t1 }));
    const ord = await p.$eval('#rm-f-order', (s) => s.value);
    const g = await getJ(`/api/roadmap/growth?source=${upId}&preset=quick&mode=prob&gmode=current&x=time&t0=${dr.t0}&t1=${dr.t1}${ord ? `&order=${ord}` : ''}`);
    const evs = await p.$$eval('#rm-gdrill-ev tbody tr[data-ev]', (trs) => trs.map((tr) => [tr.dataset.ev, Number(tr.dataset.samples), tr.querySelectorAll('code.cell').length]));
    const led = await p.$$eval('#rm-gdrill-led tbody tr[data-led]', (trs) => trs.map((tr) => [tr.dataset.led, Number(tr.dataset.earned), Number(tr.dataset.spent)]));
    const okEv = evs.length === Math.min(30, g.drill.events.length) && evs.every((r, i) => r[0] === `${g.drill.events[i].investment}|${g.drill.events[i].owner}` && r[1] === g.drill.events[i].samples && r[2] >= 1);
    const okLed = led.length === g.drill.ledger.length && led.every((r, i) => r[0] === g.drill.ledger[i].item && r[1] === g.drill.ledger[i].earned && r[2] === g.drill.ledger[i].spent);
    check(g.n === n && okEv && okLed && evs.length > 0, `[R-GROWTH] ${label}: 구간 ${dr.t0}~${dr.t1}분 사건 ${evs.length} · 장부 ${led.length} · 표본 ${g.n}/${n}`, JSON.stringify({ evs: evs.slice(0, 3), led: led.slice(0, 2) }));
    return g;
  };
  const nAll = Number(((await txt('#rm-growth')).match(/표본 (\d+)명/) || [])[1]);
  // 기본 = 로드맵 단계 종료 시점의 현재 상태. 분 축으로 바꿔 구간을 누른다
  const ch0 = await p.$eval('#rm-axis-chart', (s) => ({ x: s.dataset.x, mode: s.dataset.mode, pts: Number(s.dataset.points) }));
  check(ch0.x === 'stage' && ch0.mode === 'current' && ch0.pts >= 3, '[R-GROWTH] 기본 그래프 = 단계 축 · 현재 효과', JSON.stringify(ch0));
  await p.selectOption('#rm-gx', 'time');
  await p.waitForFunction(() => document.querySelector('#rm-axis-chart')?.dataset.x === 'time', null, { timeout: 60000 });
  const ch = await p.$eval('#rm-axis-chart', (s) => ({ x: s.dataset.x, pts: Number(s.dataset.points) }));
  check(ch.x === 'time' && ch.pts >= 6, '[R-GROWTH] 실제 성장 그래프(분 축)', JSON.stringify(ch));
  await drillCheck('전체', nAll);
  await p.selectOption('#rm-f-order', 'choice_first');
  await p.waitForTimeout(800);
  check((await txt('#rm-growth')).includes('표본 20명'), '[R-RESULT] 필터(선택 우선) → 표본 20명', await txt('#rm-growth'));
  await drillCheck('선택 우선 필터 유지', 20);
  check(/표본 20명/.test(await txt('.rm-fig figcaption')), '[R-GROWTH] 그래프도 같은 필터(표본 20명)');
  await p.selectOption('#rm-f-order', '');
  await p.waitForTimeout(800);
  await noHScroll('성장 결과');
  await shot('r3_result');

  // 6. 성장 로드맵 탭: 73분 역산(필수만 / 반격 포함), 두 행동 탐색
  await tab('roadmap');
  await p.waitForSelector('#rm-stages');
  await p.click('#rm-check-btn');
  await p.waitForSelector('#rm-check');
  const ck = await txt('#rm-check');
  check(/73분/.test(ck) && /ore 5/.test(ck), '[R-CHECK] 73분 고정 경로 잔고', ck.slice(0, 140));
  const defs = await p.$$eval('li[data-deficit]', (ls) => ls.map((l) => l.textContent.replace(/\s+/g, ' ').trim()));
  check(defs.length === 2, '[R-CHECK] 부족분(필수만 · 반격 포함)', JSON.stringify(defs).slice(0, 300));
  // 40차 K: 가장 이른 필수 미달 → 그 목표·단계로 역산(실제 표본 재고). 입력칸에 고른 값이 그대로 남고, 분포 분모 = 단계 진입 표본
  const em = await p.$eval('#rm-earliest', (e) => ({ goal: e.dataset.goal, stage: e.dataset.stage || '' }));
  const resJ = await getJ(`/api/roadmap/result?source=${upId}&preset=quick&mode=prob`);
  const order = resJ.result.stages.map((st) => st.key);
  const miss = resJ.result.goals.filter((g) => g.need === 'required' && g.verdict === '미달')
    .sort((a, b) => (order.indexOf(a.stage) < 0 ? 1e9 : order.indexOf(a.stage)) - (order.indexOf(b.stage) < 0 ? 1e9 : order.indexOf(b.stage)));
  check(em.goal === (miss[0] ? miss[0].id : ''), '[R-PLAN] 가장 이른 필수 미달 = 단계 순서 첫 미달', `${em.goal} / ${miss.map((g) => g.id).join(',')}`);
  // 오른쪽 칸 펼침: 단계별 새 콘텐츠의 해금·플레이·성공 표본 수 = 결과 API
  const stc = await p.$$eval('#rm-stages details.rm-stage-c li[data-content]', (ls) => ls.map((l) => [l.dataset.content, l.textContent.replace(/\s+/g, ' ')]));
  const byId = Object.fromEntries(resJ.result.contents.map((c) => [c.id, c]));
  check(stc.length >= 20 && stc.every(([id, t]) => t.includes(`해금 ${byId[id].unlocked} · 플레이 ${byId[id].tried} · 성공 ${byId[id].succeeded}`)),
    '[R-PLAN] 단계 펼침: 콘텐츠별 해금·플레이·성공 표본 수', `${stc.length}개 ${JSON.stringify(stc.slice(0, 2))}`);
  if (em.goal) {
    await p.click('#rm-earliest-plan');
    await p.waitForSelector('#rm-plan-res, #rm-plan-err', { timeout: 120000 });
    const pv = await p.$eval('#rm-plan-bundle', (i) => i.value);
    const ps = await p.$eval('#rm-plan-seg', (i) => i.value);
    const pr = await p.$('#rm-plan-res') ? await p.$eval('#rm-plan-res', (e) => ({ paths: Number(e.dataset.paths), basis: e.dataset.basis })) : null;
    const dist = await p.$$eval('#rm-plan-items tbody tr', (trs) => trs.map((tr) => [tr.dataset.planItem, Number(tr.dataset.short), tr.children[5].textContent]));
    check(pv === em.goal && ps === em.stage && pr && pr.paths >= 1 && pr.basis.startsWith('samples') && dist.length > 0, '[R-PLAN] 미달 목표 역산: 목표·단계 유지 · 표본 재고 기준', JSON.stringify({ pv, ps, pr, dist: dist.slice(0, 3) }));
  }
  // 고정 경로(73분) 기준 G80+G80X @ L23: 철광석 부족 2 · 기술점 2 → 폐갱 구조·철광 채집 배분(수량 대조)
  await p.fill('#rm-plan-bundle', 'G80+G80X');
  await p.selectOption('#rm-plan-seg', 'L23');
  await p.selectOption('#rm-plan-basis', 'path');
  await p.click('#rm-plan-btn');
  await p.waitForSelector('#rm-plan-res[data-basis="path"]', { timeout: 120000 });
  const shorts = Object.fromEntries(await p.$$eval('#rm-plan-items tbody tr', (trs) => trs.map((tr) => [tr.dataset.planItem, Number(tr.dataset.short)])));
  const alloc = Object.fromEntries(await p.$$eval('#rm-plan-alloc tbody tr[data-alloc]', (trs) => trs.map((tr) => [tr.dataset.alloc, Number(tr.dataset.assigned)])));
  check(shorts.ap === 2 && (shorts.ore ?? 0) >= 2 && Object.entries(alloc).filter(([k]) => k.startsWith('ore|')).reduce((a, [, v]) => a + v, 0) === shorts.ore
    && alloc['ap|z39_rescue'] === 2, '[R-PLAN] 고정 경로 G80+G80X 부족 → 배분 합 = 부족량', JSON.stringify({ shorts, alloc }));
  await shot('r4_roadmap');

  // 7. 지급·소비 탭: 신규 품목의 지급처·사용처, 신규 콘텐츠의 지급 행(엑셀 칸)
  await tab('flow');
  await p.waitForSelector('#rm-items');
  await p.click('#rm-items tr[data-item="slag_seal"]');
  await p.waitForSelector('#rm-item-detail');
  const it = await txt('#rm-item-detail');
  const itCells = await p.$$eval('#rm-item-detail code.cell', (cs) => cs.map((c) => c.textContent));
  check(/지급처 2/.test(it) && /사용처\(비용\) 2/.test(it) && itCells.length >= 5, '[R-ITEM] 신규 품목 지급처 2 · 사용처 2 · 엑셀 칸', `${it.slice(0, 160)} ${itCells.join(',')}`);
  await p.click('#rm-contents tr[data-content="exp39_901"]');
  await p.waitForSelector('#rm-content-detail');
  const ct = await txt('#rm-content-detail');
  const ctCells = await p.$$eval('#rm-content-detail code.cell', (cs) => cs.map((c) => c.textContent));
  check(/녹슨 배수로/.test(ct) && /플레이 \d+/.test(ct) && ctCells.length >= 3, '[R-CONTENT] 신규 콘텐츠 지급 행·플레이 수·엑셀 칸', ct.slice(0, 200));
  // 40차 K: 콘텐츠 첫 화면 = 보상 목적 → 권장량 → 현재 지급량 → 정책 판정 → 근거·칸 (문서 순서로 대조)
  const orderOk = await p.evaluate(() => {
    const a = document.querySelector('#rm-content-purpose'), b = document.querySelector('#rm-content-rewards'), c = document.querySelector('#rm-content-stat');
    const hd = [...document.querySelectorAll('#rm-content-rewards thead th')].map((t) => t.textContent);
    return !!(a && b && c) && (a.compareDocumentPosition(b) & 4) && (b.compareDocumentPosition(c) & 4) && hd.join('|') === '품목|권장|현재 · 시점|정책 판정|근거 · 원본 칸';
  });
  const rw = Object.fromEntries(await p.$$eval('#rm-content-rewards tbody tr', (trs) => trs.map((tr) => [tr.dataset.reward, [Number(tr.dataset.qty), tr.dataset.verdict]])));
  check(orderOk && JSON.stringify(rw['R/exp39_901/repeat|slag_seal']) === '[2,"위반"]' && JSON.stringify(rw['R/exp39_901/repeat|hanner']) === '[2,"기준 미설정"]'
    && (await p.$eval('#rm-content-detail', (e) => e.dataset.violations)) === '1', '[R-POLICY] 신규 콘텐츠: 목적→권장→현재→판정→근거 · 슬래그 2개 정책 없음(위반) · 골드 2 기준 미설정', JSON.stringify(rw));
  await p.click('#rm-contents tr[data-content="b_region"]');
  await p.waitForFunction(() => document.querySelector('#rm-content-detail h4')?.textContent.includes('b_region'));
  const br = await p.$eval('#rm-content-rewards tr[data-reward="R/b_region/first|alloy_chip"]', (tr) => [Number(tr.dataset.qty), tr.dataset.verdict, tr.children[1].dataset.rec, tr.querySelector('code.cell').textContent]);
  check(JSON.stringify(br) === JSON.stringify([2, '위반', '0~1', '지급표!H64']), '[R-POLICY] 초소장 격파 합금 조각: 현재 2 · 권장 0~1 · 위반 · 지급표!H64', JSON.stringify(br));
  // 품목 시각별 장부(획득·소비·재고·다음 투자 필요)
  await p.click('#rm-items tr[data-item="ore"]');
  await p.waitForSelector('#rm-item-timeline');
  const tl = await p.$$eval('#rm-item-timeline tbody tr', (trs) => trs.map((tr) => [Number(tr.dataset.t1), Number(tr.dataset.earned), Number(tr.dataset.spent), Number(tr.dataset.stock)]));
  const itJ = await getJ(`/api/roadmap/item?source=${upId}&id=ore&preset=quick&mode=prob`);
  check(tl.length >= 4 && tl.every((r, i) => r[0] === itJ.timeline.rows[i].t1 && r[1] === itJ.timeline.rows[i].earned && r[3] === itJ.timeline.rows[i].stock), '[R-ITEM] 철광석 시각별 획득·소비·재고', JSON.stringify(tl.slice(0, 3)));
  await shot('r5_flow');

  // 8. 비교: 기준 확장판을 같은 범위로 실행 → 올린 파일로 돌아와 비교(입력 차이는 엑셀 칸으로)
  await pickSrc('ex-expansion');
  await runAndWait();
  await pickSrc(upId);
  await tab('result');
  await p.waitForSelector('#rm-cmp-b');
  await p.selectOption('#rm-cmp-b', 'ex-expansion');
  await p.click('#rm-cmp-btn');
  await p.waitForSelector('#rm-cmp-diff', { timeout: 60000 });
  const diff = await p.$$eval('#rm-cmp-diff tbody tr', (trs) => trs.map((tr) => [...tr.children].map((td) => td.textContent.trim())));
  const has = (re) => diff.some((r) => re.test(r.join(' ')));
  check(has(/exp39_901/) && has(/slag_seal/) && has(/t1_mastery/) && has(/z39_rescue/), '[R-COMPARE] 입력 차이: 신규 콘텐츠·품목·비용·지급량', JSON.stringify(diff).slice(0, 400));
  check(diff.filter((r) => /^[^!]+![A-Z]+\d+$/.test(r[3])).length >= 4, '[R-COMPARE] 차이마다 엑셀 칸', JSON.stringify(diff.map((r) => r[3])));
  check((await p.$$('#rm-cmp-lines tbody tr')).length === 3, '[R-COMPARE] 검토선 전후');
  const dt = Number(await p.$eval('#rm-cmp-diff-total', (e) => e.dataset.total));
  check(dt === diff.length && dt >= 8, '[R-COMPARE] 입력 차이 건수 = 표 행 수', `${dt} / ${diff.length}`);
  await shot('r6_compare');

  // 9. 검토 묶음 공유 → 다시 열기(새 페이지): 같은 원본·같은 결과
  // 승인 묶음: 미해결 정책 5건(권장 초과 2 · 정책 없음 2 · 미승인 예외 1)이 있으면 409와 사유
  await p.selectOption('#rm-purpose', 'approve');
  await p.click('#rm-bundle-btn');
  await p.waitForSelector('#rm-bundle-err');
  const unr = Number(await p.$eval('#rm-bundle-err', (e) => e.dataset.unresolved));
  check(unr === 5 && (await p.$$('#rm-bundle-err li')).length === 5, '[R-BUNDLE] 승인 묶음 차단: 미해결 정책 5건과 칸', `${unr}`);
  await p.selectOption('#rm-purpose', 'review');
  await p.fill('#rm-note', '기획자 수정본: 배수로 신규·광석 지급 3');
  await p.click('#rm-bundle-btn');
  await p.waitForSelector('#rm-bundle-info');
  check(await p.$eval('#rm-bundle-info', (e) => e.dataset.reopen) === '재현됨', '[R-BUNDLE] 묶음 만들기 · 결과 재현됨', await txt('#rm-bundle-info'));
  check(await p.$eval('#rm-bundle-info', (e) => `${e.dataset.purpose}|${e.dataset.unresolved}|${e.dataset.engineSame}`) === 'review|5|1', '[R-BUNDLE] 검토 공유 묶음은 미해결 5건을 그대로 기록');
  const href = await p.$eval('#rm-bundle-link', (a) => a.getAttribute('href'));
  const p2 = await ctx.newPage();
  await p2.goto(BASE + '/' + href);
  await p2.waitForSelector('#rm-bundle-info', { timeout: 60000 });
  const re2 = await p2.$eval('#rm-bundle-info', (e) => e.dataset.reopen);
  const nm2 = ((await p2.textContent('#rm-src-name')) || '').trim();
  check(re2 === '재현됨' && nm2.includes('기획자_수정본') && /원본 같음|같음/.test(await p2.textContent('#rm-bundle-info')), '[R-BUNDLE] 다른 탭에서 /api/roadmap/bundle/ 다시 열기 → 같은 원본·재현됨', `${re2} ${nm2}`);
  await p2.close();

  // 10. 잘못된 파일 올리기: 기준 원본은 그대로, 목록·선택 유지
  const before = await p.$$eval('#rm-src option', (os) => os.map((o) => o.value));
  await p.setInputFiles('#rm-file', broken);
  await p.waitForTimeout(1500);
  const after = await p.$$eval('#rm-src option', (os) => os.map((o) => o.value));
  check(JSON.stringify(before) === JSON.stringify(after) && (await p.$eval('#rm-src', (s) => s.value)) === upId, '[R-ERRORS] xlsx가 아닌 파일은 거부 · 원본 유지');
  // 오류 사본 올리기: 새 원본으로 들어오지만 실행은 막히고 기존 원본은 그대로
  await p.setInputFiles('#rm-file', errCopy);
  await p.waitForSelector('#rm-errors', { timeout: 180000 });
  check(await p.$eval('#rm-run', (b) => b.disabled), '[R-ERRORS] 오류 파일을 올려도 실행 막힘');
  await pickSrc(upId);
  check(!!(await p.$('#rm-valid-ok')) || (await txt('#rm-summary')).includes('검증 통과'), '[R-ERRORS] 이전에 올린 원본은 그대로 검증 통과');

  check(errors.length === 0, '[R-FIRST] 콘솔 오류 없음', errors.join(' | '));
  await browser.close();
  fs.rmSync(tmp, { recursive: true, force: true });
  console.log(failed ? `FAILED ${failed}` : 'ALL OK');
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.log('FAIL exception', e && e.stack); process.exit(1); });
