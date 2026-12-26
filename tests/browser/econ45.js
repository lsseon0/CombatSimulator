// 45차 화면 정리 사용자 흐름(1366×768 · 1920×1080, 클릭·선택·파일 올리기만):
// 시작 화면(대표 예시·최근 파일·파일 열기, 검증 전용 파일은 일반 목록에서 숨김) → 주 메뉴 원본·실험·결과 + 「이전 자료 열기」 →
// 원본 전환 때 실험 방식·조합 축 초기화 → 지도(조회 전용: 광맥 정찰 → 철광석 매 성공 4 → 쓰는 곳 경비대 장비 제작 7, 쓰기 요청 0건) →
// 지도 → 보상 정책(같은 지급 행) → 웹에서 F2 최대 4→5 저장(새 판) → 정책 엑셀 받기(3~5, 지급표 4 그대로, 다른 시트 보존) →
// 판 1 엑셀에서 최대 6으로 고쳐 올리기 → 기준 4 · 웹 5 · 엑셀 6 충돌(자동 선택 없음) → 고른 값만 반영, 지급 수량 4 유지 →
// 두 탭 동시 편집(늦은 저장 = 409, 입력 유지, 최신 판으로 옮겨 저장) → 지도에서 실험 조건 만들기 → 조건별 정책 판정 →
// E08 복사(내부 키 없음) → 이전 화면 쓰기 410 · 이전 자료 읽기 전용(쓰기 요청 0건) → 두 화면 크기 가로 넘침 없음.
// 실행: BASE=http://127.0.0.1:PORT PYTHON=python node tests/browser/econ45.js  (tests/test_browser.py가 임시 데이터 폴더로 띄운다)
// 엑셀을 「사람이 고친」 단계는 PYTHON(openpyxl, tests/requirements.txt)으로 칸 하나만 바꾼다(제품 코드는 쓰지 않음).
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFileSync } = require('child_process');
const { chromium } = require('playwright');

const BASE = (process.env.BASE || 'http://127.0.0.1:8765').replace(/\/$/, '');
const OUT = process.env.OUT || '';
const PY = process.env.PYTHON || 'python3';
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'econ45-'));
let failed = 0;
function check(ok, name, detail = '') {
  if (!ok) failed += 1;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`);
}

// 내려받은 엑셀 읽기·고치기(시험 쪽 도구). 정책계획 시트에서 A열 키로 행을 찾는다.
const XL = `
import sys, json, openpyxl
op, f = sys.argv[1], sys.argv[2]
wb = openpyxl.load_workbook(f)
def row_of(ws, key):
    for r in range(1, ws.max_row + 1):
        if str(ws.cell(r, 1).value) == key:
            return r
def col_of(ws, label):
    for r in range(1, 8):
        for c in range(1, ws.max_column + 1):
            if str(ws.cell(r, c).value or '').strip() == label:
                return r, c
if op == 'read':
    ws = wb['정책계획']; hr, cmin = col_of(ws, '최소'); _, cmax = col_of(ws, '최대'); r = row_of(ws, sys.argv[3])
    pay = wb['지급표']; _, crule = col_of(pay, '규칙 키'); _, citem = col_of(pay, '품목'); _, cq = col_of(pay, '수량')
    q = [pay.cell(i, cq).value for i in range(1, pay.max_row + 1) if pay.cell(i, crule).value == sys.argv[4] and pay.cell(i, citem).value == sys.argv[5]]
    props = {p.name: getattr(p, 'value', None) for p in wb.custom_doc_props.props}
    print(json.dumps({'min': ws.cell(r, cmin).value, 'max': ws.cell(r, cmax).value, 'pay': q, 'sheets': wb.sheetnames, 'props': props}, ensure_ascii=False, default=str))
elif op == 'setmax':
    ws = wb['정책계획']; _, cmax = col_of(ws, '최대'); r = row_of(ws, sys.argv[3]); ws.cell(r, cmax).value = int(sys.argv[4]); wb.save(sys.argv[5]); print('{}')
`;
const waitVer = (pg, v) => pg.waitForFunction((x) => { const e = document.querySelector('#st-policy'); return e && e.dataset.version === x; }, String(v), { timeout: 120000 });
const xl = (...a) => JSON.parse(execFileSync(PY, ['-c', XL, ...a], { encoding: 'utf8' }));

async function functional(p, ctx) {
  const errors = [];
  p.on('pageerror', (e) => errors.push('pageerror ' + e.message));
  // 일부러 낸 거부 응답(고르지 않은 반영 400 · 이전 쓰기 410 · 없는 초안 404)의 네트워크 줄은 빼고, 스크립트 오류는 모두 센다
  p.on('console', (m) => { if (m.type() === 'error' && !/^Failed to load resource: the server responded with a status of (400|404|409|410)/.test(m.text())) errors.push('console ' + m.text()); });
  const writes = [];
  p.on('request', (r) => { if (r.method() !== 'GET') writes.push(`${r.method()} ${new URL(r.url()).pathname}`); });
  const txt = async (s) => (await p.textContent(s)).replace(/\s+/g, ' ');
  const dl = async (sel, name) => { const [d] = await Promise.all([p.waitForEvent('download'), p.click(sel)]); const f = path.join(TMP, name || d.suggestedFilename()); await d.saveAs(f); return { f, name: d.suggestedFilename() }; };
  const api = (u) => p.evaluate(async (x) => (await fetch(x)).json(), u);

  // T03 · T04 시작 화면 · 주 메뉴 · 검증 전용 파일
  // 53차 지시서: 첫 화면은 강화 설계다. 파일 열기(시작 화면)는 #/start에 그대로 있다
  await p.goto(BASE + '/');
  await p.waitForSelector('#enh-root, #enh-none', { timeout: 120000 });
  check((await p.evaluate(() => location.hash)) === '#/enhance', '[T03] 첫 주소 = 강화 설계');
  await p.click('#open-start');
  await p.waitForSelector('#start-rep', { timeout: 120000 });
  check((await p.evaluate(() => location.hash)) === '#/start', '[T03] 파일 열기 = 시작 화면');
  check(!!(await p.$('#start-recent')) && !!(await p.$('#start-open #ec-up')), '[T03] 시작: 대표 예시 · 최근 파일 · 파일 열기');
  const mains = await p.$$eval('nav.mainnav a', (els) => els.map((e) => e.textContent.trim()));
  check(mains.join(',') === '강화 설계,원본,실험,결과', '[T03] 주 메뉴 강화 설계·원본·실험·결과 4개', mains.join(','));
  check((await txt('#open-old')) === '이전 자료 열기' && !(await p.$('nav.mainnav #open-old')), '[T03] 「이전 자료 열기」는 보조 동작(주 메뉴 밖)');
  const startTxt = await txt('#start');
  check(!/check_B|check_C|check_D|errors/.test(await txt('#start-rep')) && !!(await p.$('#start-tests')), '[T04] 검증 전용 파일은 접힌 칸에만', startTxt.slice(0, 160));
  await p.click('#open-rep'); await p.waitForSelector('#ec-structure', { timeout: 120000 });
  const opts = await p.$$eval('#ec-src option', (os2) => os2.map((o) => o.value));
  check(opts.includes('ex-economy') && !opts.some((v) => /check_|errors/.test(v)), '[T04] 현재 파일 목록에 검증 전용 파일 없음', opts.join(','));
  check((await p.$$('#st-policy')).length === 1 && (await p.$$('#ec-src')).length === 1 && (await p.$$('#st-save')).length === 1, '[T03] 현재 파일 · 정책 판 · 저장 상태를 한 번만 표시');
  check(!(await p.$('nav.stepnav')) && !(await p.$('nav.toolnav')), '[T03] 예전 단계 메뉴·기존 도구 메뉴 없음(기본 화면)');

  // T05 원본 전환 → 실험 방식·조합 축 초기화
  await p.click('nav.mainnav a[data-main=exp]'); await p.waitForSelector('#ec-explist');
  await p.click('[data-mode=combo]'); await p.waitForSelector('#ec-add-axis');
  await p.click('#ec-add-axis'); await p.waitForFunction(() => document.querySelectorAll('.ec-axis').length === 2);
  await p.selectOption('#ec-src', 'ex-expansion');
  await p.waitForFunction(() => document.querySelector('#ec-src').value === 'ex-expansion' && (document.querySelector('#ec-explist') || document.querySelector('#ec-err') || document.querySelector('#ec-add-axis')));
  await p.waitForSelector('#ec-explist, #ec-err', { timeout: 60000 });
  const listOn = await p.$('[data-mode=list].on');
  check(!!listOn || !!(await p.$('#ec-err')), '[T05] 원본 전환 → 실험 방식이 목록으로 돌아감');
  if (await p.$('[data-mode=combo]')) { await p.click('[data-mode=combo]'); await p.waitForSelector('#ec-add-axis'); check((await p.$$('.ec-axis')).length === 1, '[T05] 원본 전환 → 이전 원본의 조합 축이 남지 않음'); }
  await p.selectOption('#ec-src', 'ex-economy'); await p.waitForFunction(() => document.querySelector('#ec-src').value === 'ex-economy');
  await p.waitForSelector('#ec-explist, #ec-add-axis', { timeout: 60000 });

  // T10 지도(조회 전용)
  writes.length = 0;
  await p.goto(BASE + '/#/source/map');
  await p.waitForSelector('#src-map-tree');
  check((await p.$$('details.src-kind[open]')).length === 0, '[T10] 처음에는 종류·지역 모두 접힘');
  await p.click('details.src-kind[data-kind="필드 탐색"] > summary');
  await p.click('details.src-kind[data-kind="필드 탐색"] details.src-region[data-region="잿빛 선별장"] > summary');
  await p.click('a[data-map-content="f_ore"]'); await p.waitForSelector('#src-map-path[data-content="f_ore"]');
  check((await p.$$('details.src-kind[open]')).length === 1 && (await p.$$('details.src-region[open]')).length === 1, '[T10] 고른 경로 하나만 펼침');
  await p.click('[data-grant="R/f_ore/repeat|ore"] a'); await p.waitForSelector('#src-map-item[data-item="ore"]');
  const head = await txt('#src-map-path h3'), itm = await txt('#src-map-item');
  check(head.includes('광맥 정찰') && itm.includes('철광석') && itm.includes('매 성공') && (await txt('#src-map-qty')) === '4', '[T10] 광맥 정찰 → 철광석 매 성공 4', itm.slice(0, 120));
  const uses = await p.$$eval('#src-map-uses tbody tr', (rs) => rs.map((r) => [...r.cells].map((c) => c.textContent.trim())));
  check(uses.some((u) => u[2] === '경비대 장비 제작' && u[3] === '7'), '[T10] 쓰는 곳: 경비대 장비 제작 7', JSON.stringify(uses.slice(0, 3)));
  check((await p.$$('#app input, #app select, #app textarea')).length === 0, '[T10] 지도에 입력 칸 없음');
  check(writes.length === 0, '[T10] 지도 조회 중 쓰기 요청 0건', writes.join(','));

  // 지도 → 보상 정책(같은 지급 행)
  await p.click('#src-map-pol'); await p.waitForSelector('#sp-head', { timeout: 120000 });
  check(!!(await p.$('tr[data-plan="F2"][data-sp-focus]')), '[T13] 지도 → 보상 정책: 광맥 정찰·철광석 계획(F2) 표시');
  check((await p.getAttribute('#st-policy', 'data-version')) === '1', '[T17] 처음 판 = 1(원본)');
  // 파일 이름: 링크의 download 이름과 서버 머리글(RFC 5987) 둘 다 확인(이 시험 브라우저는 한글 이름을 suggestedFilename에 못 담는다)
  const nameOf = async () => p.evaluate(async () => { const a = document.querySelector('#sp-export'); const r = await fetch(a.href);
    const cd = r.headers.get('content-disposition') || ''; const m = /filename\*=UTF-8''([^;]+)/.exec(cd); return [a.getAttribute('download'), m ? decodeURIComponent(m[1]) : cd]; });
  const n1 = await nameOf();
  check(/_정책_판1_원본\.xlsx$/.test(n1[0]) && n1[0] === n1[1], '[T13] 판 1 정책 엑셀 이름 = 판·상태 표시', n1.join(' | '));
  const v1 = await dl('#sp-export', 'v1.xlsx');

  // T13 웹 편집 F2 최대 4 → 5 (새 판) → 정책 엑셀 받기
  await p.fill('[data-sp="pol_plans|F2|max"]', '5'); await p.dispatchEvent('[data-sp="pol_plans|F2|max"]', 'change');
  check((await p.getAttribute('#sp-count', 'data-n')) === '1' && (await p.getAttribute('#st-save', 'data-save')) === 'dirty', '[T13] 바꾼 칸 1 · 상태 줄 「저장 안 한 변경」');
  await p.fill('#sp-reason', '광맥 정찰 철광석 범위 넓힘'); await p.fill('#sp-author', '기획A');
  await p.click('#sp-save'); await waitVer(p, 2);
  check((await p.getAttribute('#st-policy', 'data-version')) === '2' && (await p.getAttribute('#st-save', 'data-save')) === 'saved', '[T13] 저장 → 판 2 · 모두 저장됨', await txt('#sp-msg'));
  const n2 = await nameOf();
  const v2 = await dl('#sp-export', 'v2.xlsx');
  const r2 = xl('read', v2.f, 'F2', 'R/f_ore/repeat', 'ore');
  const src = await p.evaluate(async () => { const r = await fetch('/api/roadmap/source?source=ex-economy'); return r.ok ? r.json() : null; });
  check(r2.min === 3 && r2.max === 5, '[T13] 받은 엑셀 F2 = 3~5', JSON.stringify([r2.min, r2.max]));
  check(r2.pay.length === 1 && r2.pay[0] === 4, '[T13] 받은 엑셀 지급표 광맥 정찰 철광석 = 4(그대로)', JSON.stringify(r2.pay));
  const r1 = xl('read', v1.f, 'F2', 'R/f_ore/repeat', 'ore');
  check(JSON.stringify(r1.sheets) === JSON.stringify(r2.sheets) && r1.sheets.length > 10, '[T13] 다른 시트 그대로', `${r2.sheets.length}개`);
  check(String(r2.props['growthsim.version']) === '2' && /draft/.test(String(r2.props['growthsim.state'])) && /_정책_판2_초안\.xlsx$/.test(n2[0]) && n2[0] === n2[1], '[T13] 검토 단계 파일 = 판·상태 표시(초안)', JSON.stringify([n2, r2.props]));
  void src;

  // T15 판 1 엑셀에서 최대 6 → 올리기: 기준 4 · 웹 5 · 엑셀 6
  const edited = path.join(TMP, 'v1_edited.xlsx');
  xl('setmax', v1.f, 'F2', '6', edited);
  await p.setInputFiles('#sp-up', edited); await p.waitForSelector('#sp-preview', { timeout: 120000 });
  const row = await p.$('tr[data-item="pol_plans|F2|max"]');
  check(!!row && (await row.getAttribute('data-kind')) === 'conflict', '[T15] F2 최대 = 양쪽이 다르게 바뀜');
  const rowTxt = row ? (await row.textContent()).replace(/\s+/g, ' ') : '';
  check(/기준 4/.test(rowTxt) && /웹 5/.test(rowTxt) && /엑셀 6/.test(rowTxt), '[T15] 4 · 5 · 6 함께 표시', rowTxt);
  check((await p.$$('tr[data-item="pol_plans|F2|max"] input:checked')).length === 0, '[T15] 충돌은 자동으로 고르지 않음');
  check((await p.$$('#sp-diff tbody tr')).length === 1, '[T15] 바뀐 항목은 그 칸 하나뿐(나머지 같음)', String((await p.$$('#sp-diff tbody tr')).length));
  await p.click('#sp-apply'); await p.waitForSelector('#sp-conflict');
  check((await p.getAttribute('#st-policy', 'data-version')) === '2' && !!(await p.$('#sp-preview')), '[T15] 고르지 않고 반영 → 거부 · 판 그대로 · 비교 유지', await txt('#sp-conflict'));
  await p.check('tr[data-item="pol_plans|F2|max"] input[value=excel]');
  await p.click('#sp-apply'); await waitVer(p, 3); await p.waitForSelector('[data-sp="pol_plans|F2|max"]');
  check((await p.getAttribute('#st-policy', 'data-version')) === '3' && (await p.inputValue('[data-sp="pol_plans|F2|max"]')) === '6', '[T15] 엑셀 값 6을 골라 판 3', await txt('#sp-msg'));
  const ov = await api('/api/econ/overview?source=ex-economy');
  const ore = ov.contents.find((c) => c.key === 'f_ore').rewards.flatMap((r) => r.grant).find((g) => g.item === 'ore');
  check(ore.qty === 4, '[T15] 지급 수량은 4 그대로(정책만 바뀜)', String(ore.qty));

  // T15 두 탭 동시 편집: 늦은 저장 = 409, 입력 유지 → 최신 판으로 옮겨 저장
  const p2 = await ctx.newPage();
  await p2.goto(BASE + '/#/source/policy'); await p2.waitForSelector('#sp-head', { timeout: 120000 });
  await p2.fill('#sp-q', 'F2'); await p2.dispatchEvent('#sp-q', 'change'); await p2.waitForSelector('[data-sp="pol_plans|F2|note"]');
  await p2.fill('[data-sp="pol_plans|F2|note"]', '탭2 메모'); await p2.dispatchEvent('[data-sp="pol_plans|F2|note"]', 'change');
  await p.fill('[data-sp="pol_plans|F2|goal"]', '탭1 목표'); await p.dispatchEvent('[data-sp="pol_plans|F2|goal"]', 'change');
  await p.click('#sp-save'); await waitVer(p, 4);
  check((await p.getAttribute('#st-policy', 'data-version')) === '4', '[T15] 탭1 저장 = 판 4');
  await p2.click('#sp-save'); await p2.waitForSelector('#sp-conflict[data-conflict=stale]');
  check((await p2.getAttribute('#sp-count', 'data-n')) === '1' && (await p2.inputValue('[data-sp="pol_plans|F2|note"]')) === '탭2 메모', '[T15] 탭2 늦은 저장 = 충돌 · 입력 유지', await p2.textContent('#sp-conflict'));
  check((await p2.getAttribute('#st-save', 'data-save')) === 'error', '[T15] 상태 줄 = 저장 실패');
  await p2.click('#sp-rebase'); await waitVer(p2, 4); await p2.waitForSelector('#sp-msg');
  check((await p2.getAttribute('#sp-count', 'data-n')) === '1' && (await p2.inputValue('[data-sp="pol_plans|F2|goal"]')) === '탭1 목표', '[T15] 최신 판(탭1 목표)에 내 입력만 옮김');
  await p2.click('#sp-save'); await waitVer(p2, 5);
  check((await p2.getAttribute('#st-policy', 'data-version')) === '5', '[T15] 옮긴 뒤 저장 = 판 5');
  await p2.close();

  // T17 판 이력
  await p.goto(BASE + '/#/source/policy'); await p.waitForSelector('#sp-hist');
  await p.click('#sp-hist > summary');
  const hv = await p.$$eval('#sp-hist tbody tr', (rs) => rs.map((r) => r.dataset.ver));
  check(hv.join(',') === '5,4,3,2,1', '[T17] 판 이력 5개(웹·엑셀 반영·웹)', hv.join(','));
  const htxt = await txt('#sp-hist');
  check(htxt.includes('엑셀') && htxt.includes('기획A'), '[T17] 이력에 출처·작성자', htxt.slice(0, 200));

  // T12 지도 → 실험 조건 → 조건별 정책 판정(조건 수량만 다르고 원본은 그대로)
  await p.goto(BASE + '/#/source/map/f_ore/ore'); await p.waitForSelector('#src-map-exp');
  await p.click('#src-map-exp'); await p.waitForSelector('.ec-cust');
  const cust = await txt('.ec-cust');
  check(cust.includes('광맥 정찰') && cust.includes('철광석') && !/R\/f_ore/.test(cust), '[T12] 지도에서 만든 조건(이름으로 표시, 내부 키 없음)', cust.slice(0, 120));
  await p.fill('.ec-cust [data-c=value]', '9'); await p.dispatchEvent('.ec-cust [data-c=value]', 'change');
  await p.click('#ec-none').catch(() => {});
  await p.waitForSelector('.ec-cust');
  await p.click('#ec-preview'); await p.waitForSelector('#ec-plan-policy', { timeout: 120000 });
  const pv = await p.$$eval('#ec-plan-policy tr[data-pv]', (rs) => rs.map((r) => [r.dataset.pv, r.querySelector('[data-verdict]').dataset.verdict, r.textContent.replace(/\s+/g, ' ')]));
  const mine = pv.find((x) => x[0].endsWith('|R/f_ore/repeat|ore'));
  check(!!mine && mine[1] === '범위 초과' && /4 → 9/.test(mine[2]), '[T12] 조건 수량 9 → 판정 「범위 초과」(정책 판 5의 3~6)', mine ? mine[2] : JSON.stringify(pv));
  check(/정책 판 5/.test(await txt('#ec-plan-policy')), '[T12] 판정에 쓴 정책 판 표시');

  // T11 E08 복사(내부 키 없이 이름으로)
  await p.click('#ec-all'); await p.waitForSelector('[data-copy="E08"]');
  await p.click('[data-copy="E08"]'); await p.waitForFunction(() => document.querySelectorAll('.ec-cust').length === 2);
  const e08 = (await p.$$eval('.ec-cust', (cs) => cs.map((c) => c.textContent.replace(/\s+/g, ' '))))[1];
  const vals = await p.$$eval('.ec-cust', (cs) => { const c = cs[1]; const sel = (k) => { const e = c.querySelector(`[data-kind=reward] [data-c=${k}]`); return e ? (e.tagName === 'SELECT' ? e.options[e.selectedIndex].textContent : e.value) : null; };
    return { content: sel('content'), grant: sel('grant'), value: sel('value'), raw: c.querySelectorAll('[data-kind=raw]').length, inputs: [...c.querySelectorAll('input[type=text]')].map((x) => x.value) }; });
  check(vals.inputs.some((x) => x.endsWith('(복사)')) && !/R\/[a-z_]+\//.test(e08) && vals.raw === 0 && !vals.inputs.some((x) => /R\/|^ore$/.test(x)), '[T11] E08 복사 = 내부 키(R/f_ore/repeat · ore) 없음', JSON.stringify(vals));
  check(/^광맥 정찰/.test(vals.content || '') && /매 성공/.test(vals.grant || '') && /철광석/.test(vals.grant || '') && vals.value === '6', '[T11] 광맥 정찰 · 매 성공 · 철광석 · 6 이름으로 표시', JSON.stringify(vals));
  const exps = await api('/api/econ/overview?source=ex-economy');
  check(exps.experiments.find((c) => c.key === 'E08').vars.some((v) => v.target === 'R/f_ore/repeat' && String(v.value) === '6'), '[T11] 엑셀 원본 E08은 그대로(복사본만 고침)');

  // T06 · D06 이전 화면 쓰기 차단 · 이전 자료 읽기 전용
  const blocked = await p.evaluate(async () => { const r = await fetch('/api/drafts', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }); return [r.status, (await r.json()).archived]; });
  check(blocked[0] === 410 && blocked[1] === true, '[T06] 이전 화면 쓰기(POST /api/drafts) = 410', JSON.stringify(blocked));
  writes.length = 0;
  await p.goto(BASE + '/#/flow/31e1f457a1a1'); await p.waitForSelector('#ar-one', { timeout: 60000 });
  check((await p.evaluate(() => location.hash)) === '#/old/flow/31e1f457a1a1' && !!(await p.$('#ar-ro')), '[T07] 예전 주소 #/flow/<ID> → 이전 자료(같은 ID, 읽기 전용)');
  await p.goto(BASE + '/#/new/abc123'); await p.waitForSelector('#ar-err, #ar-one');
  check((await p.evaluate(() => location.hash)) === '#/old/new/abc123', '[T07] #/new/<초안 ID> → 이전 자료로 열기', await p.evaluate(() => location.hash));
  await p.goto(BASE + '/#/old'); await p.waitForSelector('#ar-kinds');
  await p.click('a[data-ar=results]'); await p.waitForSelector('#ar-list');
  check(writes.length === 0, '[T07] 이전 자료 조회 중 쓰기 요청 0건', writes.join(','));
  check(errors.length === 0, '[T09] 콘솔 오류 없음', errors.join(' | '));
}

async function screens(p, size, tag) {
  const errors = [];
  p.on('pageerror', (e) => errors.push('pageerror ' + e.message));
  for (const [h, sel, name] of [['#/start', '#start', 'start'], ['#/source', '#ec-structure', 'source'], ['#/source/time', '.src-time', 'time'],
    ['#/source/map/f_ore/ore', '#src-map-item', 'map'], ['#/source/policy', '#sp-head', 'policy'], ['#/exp', '#ec-explist', 'exp'],
    ['#/result', '#ec-noresult, #ec-table', 'result'], ['#/old', '#ar-kinds', 'old']]) {
    await p.goto(BASE + '/' + h); await p.waitForSelector(sel, { timeout: 120000 });
    const over = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check(over <= 1, `[T09] ${name} 가로 넘침 없음(${size})`, String(over));
    if (OUT) await p.screenshot({ path: `${OUT}/${tag}_${name}.png`, fullPage: false });
  }
  check(errors.length === 0, `[T09] 화면 오류 없음(${size})`, errors.join(' | '));
}

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 }, acceptDownloads: true });
  await functional(await ctx.newPage(), ctx);
  await ctx.close();
  for (const [w, h, tag] of [[1366, 768, 's1366'], [1920, 1080, 's1920']]) {
    const c2 = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: OUT ? 2 : 1 });
    await screens(await c2.newPage(), `${w}×${h}`, tag);
    await c2.close();
  }
  await browser.close();
  fs.rmSync(TMP, { recursive: true, force: true });
  console.log(failed ? `FAILED ${failed}` : 'ALL OK');
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.log('FAIL exception', e && e.stack); process.exit(1); });
