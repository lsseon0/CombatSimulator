// 42차 경제 실험 사용자 흐름(1366×768 · 1920×1080, 클릭·선택만 — 개발자 도구·터미널 없음):
// 엑셀 조건 복사 → 내부 키 없이 콘텐츠(광맥 정찰 → 철광석 현재 4 → 6)·성장 단계(주무기 +1 → 골드 현재 3 → 5) 고치기 →
// 실행 전 「변경 전 → 후」·실제 활성 성장 확인(입력을 바꾸면 미리보기 무효) → 조건 파일 저장·지우기·불러오기 →
// 실행(미실행 → 실행 중 → 완료) → 같은 원본·설정 재실행(같은 실행) → 관측 시각 변경 → 짧은 조건 「관측 종료」 →
// 소비처 단계 드릴(전 표본, 미결제 포함 분모) = 원장 독립 합산 → 현재 보기·전체 엑셀 내려받기와 파일 비교 →
// 금액·비율 줄바꿈 없음 → 원본 전환(이전 실행·선택·캐시가 새 원본에 섞이지 않음) → 이전 원본 결과 주소 열기(원본 표시).
// 기다림은 고정 대기 대신 응답·상태 변화(waitForSelector·waitForFunction·download 이벤트)로 한다.
// 실행: BASE=http://127.0.0.1:PORT node tests/browser/econ42.js  (tests/test_browser.py가 임시 데이터 폴더로 띄운다)
// 각 줄의 [E-…] 꼬리표는 growthsim/web/consumers.py 등록부가 화면 시험 탐침으로 찾는다.
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const zlib = require('zlib');
const { chromium } = require('playwright');

const BASE = (process.env.BASE || 'http://127.0.0.1:8765').replace(/\/$/, '');
const OUT = process.env.OUT || '';
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'econ42-'));
let failed = 0;
function check(ok, name, detail = '') {
  if (!ok) failed += 1;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`);
}
const close = (a, b, eps = 0.011) => a != null && b != null && Math.abs(Number(a) - Number(b)) <= eps;

// 표준 zip 읽기(중앙 디렉터리 → 이름별 내용). 내려받은 엑셀 파일을 비교하는 데만 쓴다
function unzip(buf) {
  let e = buf.length - 22;
  while (e >= 0 && buf.readUInt32LE(e) !== 0x06054b50) e -= 1;
  const n = buf.readUInt16LE(e + 10), off = buf.readUInt32LE(e + 16);
  const out = {};
  let p = off;
  for (let i = 0; i < n; i += 1) {
    const method = buf.readUInt16LE(p + 10), csize = buf.readUInt32LE(p + 20);
    const nl = buf.readUInt16LE(p + 28), xl = buf.readUInt16LE(p + 30), cl = buf.readUInt16LE(p + 32), lo = buf.readUInt32LE(p + 42);
    const name = buf.slice(p + 46, p + 46 + nl).toString('utf8');
    const lnl = buf.readUInt16LE(lo + 26), lxl = buf.readUInt16LE(lo + 28);
    const data = buf.slice(lo + 30 + lnl + lxl, lo + 30 + lnl + lxl + csize);
    out[name] = (method === 8 ? zlib.inflateRawSync(data) : data).toString('utf8');
    p += 46 + nl + xl + cl;
  }
  return out;
}

async function flowFor(p, size, tag) {
  const errors = [];
  p.on('pageerror', (e) => errors.push('pageerror ' + e.message));
  p.on('console', (m) => { if (m.type() === 'error') errors.push('console ' + m.text()); });
  const txt = async (s) => (await p.textContent(s)).replace(/\s+/g, ' ');
  const shot = async (name) => { if (OUT) await p.screenshot({ path: `${OUT}/${tag}_${name}.png`, fullPage: false }); };
  const api = (u) => p.evaluate(async (x) => (await fetch(x)).json(), u);

  await p.goto(BASE + '/#/econ/exp');                     // 예전 주소 → 새 주소(#/exp)
  await p.waitForSelector('#ec-explist', { timeout: 120000 });
  check((await p.evaluate(() => location.hash)) === '#/exp', `[E-STATE] 예전 주소 #/econ/exp → #/exp(${size})`, await p.evaluate(() => location.hash));
  const src0 = await p.$eval('#ec-src', (e) => e.value);
  check(src0 === 'ex-economy', `[E-EDIT] 기본 원본 = 경제 실험판(${size})`, src0);
  const head = await txt('#ec-explist');
  check(head.includes('추가 성장 없음') && head.includes('선택: 무기 강화'), '[E-EDIT] 엑셀 조건의 추가 성장 고정 표시', head.slice(0, 160));

  // 1) 엑셀 조건 복사 → 이름 · 추가 성장 · 콘텐츠 보상 · 성장 비용(내부 키 입력 없음)
  await p.click('[data-copy="E01"]');
  await p.waitForSelector('.ec-cust[data-cust="0"]');
  await p.fill('[data-cn="0"]', '광맥 6 · 무기 강화(골드 5)');
  await p.selectOption('[data-cg="0"]', 'selected');
  await p.waitForSelector('[data-cs="0"][value="weapon_enh"]');
  await p.check('[data-cs="0"][value="weapon_enh"]');
  await p.click('[data-add-chg="0|reward"]');
  await p.waitForSelector('.ec-chg[data-kind=reward]');
  const contentOpts = await p.$$eval('.ec-chg[data-kind=reward] [data-c=content] option', (os2) => os2.map((o) => ({ v: o.value, t: o.textContent })));
  const ore = contentOpts.find((o) => o.t.startsWith('광맥 정찰'));
  check(!!ore && !/[a-z]_[a-z]/.test(ore.t), '[E-EDIT] 콘텐츠를 이름으로 고름(키 입력 없음)', ore && ore.t);
  await p.selectOption('.ec-chg[data-kind=reward] [data-c=content]', ore.v);
  await p.waitForFunction(() => [...document.querySelectorAll('.ec-chg[data-kind=reward] [data-c=grant] option')].some((o) => o.textContent.includes('철광석')));
  const grantOpt = await p.$$eval('.ec-chg[data-kind=reward] [data-c=grant] option', (os2) => os2.map((o) => ({ v: o.value, t: o.textContent })));
  const oreG = grantOpt.find((o) => o.t.startsWith('매 성공 · 철광석'));   // 45차: 지급 사건(매 성공)을 품목 앞에 함께 표시
  check(!!oreG && oreG.t.includes('현재 4') && oreG.t.includes('지역 재료'), '[E-EDIT] 보상 규칙·품목·현재 수량 자동(철광석 · 지역 재료 · 현재 4)', oreG && oreG.t);
  await p.selectOption('.ec-chg[data-kind=reward] [data-c=grant]', oreG.v);
  await p.waitForFunction(() => document.querySelector('.ec-chg[data-kind=reward] [data-c=value]').value === '4');
  await p.fill('.ec-chg[data-kind=reward] [data-c=value]', '6');
  await p.click('[data-add-chg="0|cost"]');
  await p.waitForSelector('.ec-chg[data-kind=cost]');
  const stOpts = await p.$$eval('.ec-chg[data-kind=cost] [data-c=stage] option', (os2) => os2.map((o) => ({ v: o.value, t: o.textContent })));
  const w1 = stOpts.find((o) => o.t === '무기 강화 · 주무기 +1');
  check(!!w1, '[E-EDIT] 성장 단계를 이름으로 고름(무기 강화 · 주무기 +1)', stOpts.map((o) => o.t).slice(0, 3).join(','));
  await p.selectOption('.ec-chg[data-kind=cost] [data-c=stage]', w1.v);
  await p.waitForFunction(() => [...document.querySelectorAll('.ec-chg[data-kind=cost] [data-c=item] option')].some((o) => o.selected && o.textContent.startsWith('골드')));
  check((await p.$eval('.ec-chg[data-kind=cost] [data-c=value]', (e) => e.value)) === '3', '[E-EDIT] 기존 비용(골드 3)을 불러온 뒤 값만 바꿈');
  await p.fill('.ec-chg[data-kind=cost] [data-c=value]', '5');
  // 짧은 비교 조건: 새 조건 + 고급 변수 플레이 시간 60
  await p.click('#ec-new-cust'); await p.waitForSelector('.ec-cust[data-cust="1"]');
  await p.fill('[data-cn="1"]', '기존 성장만 60분');
  await p.selectOption('[data-cg="1"]', 'none');
  await p.click('[data-add-chg="1|raw"]'); await p.waitForSelector('.ec-cust[data-cust="1"] .ec-chg[data-kind=raw]');
  await p.selectOption('.ec-cust[data-cust="1"] [data-c=var]', '플레이 시간');
  await p.fill('.ec-cust[data-cust="1"] [data-c=value]', '60');
  await p.click('#ec-none'); await p.waitForSelector('#ec-explist');
  await p.check('[data-exp="E01"]');
  await p.click('#ec-adv summary'); await p.fill('#ec-samples', '1');

  // 2) 실행 전 확인: 변경 전 → 후, 실제 활성 성장, 조건별 표본 구성
  await p.click('#ec-preview'); await p.waitForSelector('#ec-plan');
  const plan = await txt('#ec-plan');
  check(plan.includes('4 → 6') && plan.includes('3 → 5'), '[E-EDIT] 실행 전 「변경 전 → 변경 후」', plan.slice(0, 240));
  const ap = await txt('.ec-applied[data-applied="C01"]');
  check(ap.includes('실제 활성 성장: 무기 강화') && !ap.includes('스킬 레벨'), '[E-EDIT] 실제 활성 성장 목록', ap.slice(0, 120));
  const rowC02 = await txt('#ec-planrows tr[data-plan="C02"]');
  check(rowC02.includes('60분'), '[E-EDIT] 조건별 실제 플레이 시간', rowC02);
  check(plan.includes('조건 3개'), '[E-EDIT] 조건 3개(엑셀 1 + 내 조건 2)');
  await shot('01_preview');
  await p.fill('.ec-chg[data-kind=reward] [data-c=value]', '7');
  await p.dispatchEvent('.ec-chg[data-kind=reward] [data-c=value]', 'change');
  await p.waitForFunction(() => !document.querySelector('#ec-plan'));
  check(!(await p.$('#ec-plan')), '[E-EDIT] 입력을 바꾸면 이전 미리보기는 바로 사라짐');
  await p.fill('.ec-chg[data-kind=reward] [data-c=value]', '6');
  await p.dispatchEvent('.ec-chg[data-kind=reward] [data-c=value]', 'change');

  // 3) 조건 파일 저장 → 조건 지우기 → 불러오기
  const [dl] = await Promise.all([p.waitForEvent('download'), p.click('#ec-save-cust')]);
  const saved = path.join(TMP, `${tag}_conds.json`);
  await dl.saveAs(saved);
  const sj = JSON.parse(fs.readFileSync(saved, 'utf8'));
  check(sj.format === 'econ-conditions/1' && sj.conditions.length === 2 && sj.source.id === 'ex-economy' && sj.run.samples === 1, '[E-EDIT] 조건 파일 저장(원본·실행 설정 포함)', JSON.stringify(sj.source));
  await p.click('[data-del-cust="1"]'); await p.waitForFunction(() => !document.querySelector('.ec-cust[data-cust="1"]'));
  await p.click('[data-del-cust="0"]'); await p.waitForFunction(() => !document.querySelector('.ec-cust'));
  await p.setInputFiles('#ec-load-cust', saved);
  await p.waitForSelector('#ec-load-note');
  check((await txt('#ec-load-note')).includes('같은 원본') && (await p.$$('.ec-cust')).length === 2, '[E-EDIT] 조건 파일 불러오기(2개, 같은 원본)');
  check((await p.$eval('.ec-chg[data-kind=cost] [data-c=value]', (e) => e.value)) === '5', '[E-EDIT] 불러온 값 유지(골드 5)');

  // 4) 실행: 미실행 → 실행 중 → 완료
  check((await p.getAttribute('#ec-state', 'data-state')) === 'idle', '[E-STATE] 실행 전 = 미실행');
  const states = [];
  await p.exposeFunction(`seen_${tag}`, (s) => states.push(s)).catch(() => {});
  await p.evaluate((t) => { const el = document.querySelector('#ec-state'); new MutationObserver(() => window[`seen_${t}`](el.dataset.state)).observe(el, { attributes: true }); }, tag);
  await p.click('#ec-run');
  await p.waitForSelector('#ec-table', { timeout: 300000 });
  check((await p.getAttribute('#ec-state', 'data-state')) === 'done', '[E-STATE] 끝나면 완료', states.join(','));
  const job = (await p.evaluate(() => location.hash)).split('/').pop();
  const R = await api(`/api/econ/result?job=${job}&item=hanner`);
  check(R.rows.length === 3 && R.t === 420, '[E-TABLE] 결과 3조건 · 기본 시각 = 가장 늦은 실제 종료(420)', `${R.rows.length} ${R.t}`);
  const c02 = await txt('#ec-table tr[data-cond="C02"]');
  check(c02.includes('관측 종료') && !/\b0\.00\b/.test(c02), '[E-TABLE] 60분 조건은 420분에 「관측 종료」(0·마지막 값 아님)', c02.slice(0, 120));
  check(R.conds.find((c) => c.key === 'C01').changes.some((x) => x.before === 4 && x.after === 6), '[E-TABLE] 결과에 적용 값(4 → 6) 보관');
  await shot('02_table');

  // 5) 금액·비율 줄바꿈 없음
  const wrapped = await p.$$eval('#ec-table td.num', (tds) => tds.filter((td) => {
    const r = document.createRange(); r.selectNodeContents(td); return new Set([...r.getClientRects()].filter((x) => x.width > 0).map((x) => Math.round(x.top))).size > 1;
  }).map((td) => td.textContent));
  check(wrapped.length === 0, `[E-TABLE] 금액·비율 셀 줄바꿈 없음(${size})`, wrapped.slice(0, 3).join('|'));

  // 6) 같은 원본·설정으로 재실행 = 같은 실행(저장 결과)
  await p.click('nav.mainnav a[data-main=exp]'); await p.waitForSelector('#ec-run');
  await p.click('#ec-run');
  await p.waitForSelector('#ec-table', { timeout: 120000 });
  const job2 = (await p.evaluate(() => location.hash)).split('/').pop();
  check(job2 === job, '[E-STATE] 같은 원본·조건·설정 재실행 = 같은 실행', `${job} ${job2}`);

  // 7) 관측 시각 변경 → 150분
  await p.selectOption('#ec-t', '150');
  // 표가 150분 값으로 다시 그려질 때까지(예전 420분 표가 남아 있는 동안 읽지 않게)
  await p.waitForSelector('#ec-table[data-t="150"]', { timeout: 60000 });
  const R150 = await api(`/api/econ/result?job=${job}&item=hanner&t=150`);
  const prod150 = await p.$eval('#ec-table tr[data-cond="C01"] [data-col=prod]', (e) => e.textContent);
  check(close(prod150, R150.rows.find((r) => r.key === 'C01').prod), '[E-TABLE] 시각 변경 → 표 = 150분 서버 값', prod150);

  // 8) 소비처 단계 드릴: 전 표본 · 선택 시각까지 · 미결제 포함 분모 = 원장 독립 합산
  await p.click('[data-tab=sink]'); await p.waitForSelector('.ec-sink[data-cond="C01"]');
  await p.click('.ec-sink[data-cond="C01"] tr[data-sink$="무기 강화"]');
  await p.waitForSelector('.ec-sink[data-cond="C01"] tr.ec-sub');
  await p.click('.ec-sink[data-cond="C01"] tr.ec-sub');
  await p.waitForSelector('#ec-drill');
  await p.waitForSelector('#ec-ledger');
  const dh = await txt('#ec-drill-head');
  const D = await api(`/api/econ/sink?job=${job}&cond=C01&inv=weapon%401&item=hanner&t=150`);
  check(dh.includes('150분까지') && dh.includes(String(D.n)), '[E-SINK] 드릴 머리: 조건·단계·시각·표본 수', dh);
  const indep = await p.evaluate(async ([j, n]) => {
    let tot = 0;
    for (let s = 0; s < n; s += 1) {
      const d = await (await fetch(`/api/econ/ledger?job=${j}&cond=C01&sample=${s}&item=hanner`)).json();
      for (const x of d.rows) if (x.t <= 150 + 1e-9 && x.source_name === '주무기 +1') tot += x.out;
    }
    return tot;
  }, [job, D.n]);
  check(indep === D.total && close(D.mean, D.total / D.n), '[E-SINK] 드릴 합계 = 원장 독립 합산, 1인 평균 = 합계 ÷ 전체 표본', `${indep} / ${D.total} / ${D.mean}`);
  check(D.rows.every((r) => r.tx.every((t) => t.t <= 150)), '[E-SINK] 선택 시각 뒤 결제를 섞지 않음');
  check(close(await p.$eval('#ec-drill-mean', (e) => e.textContent), D.mean), '[E-SINK] 화면 평균 = 서버');
  check((await p.getAttribute('#ec-identity', 'data-ok')) === 'true', '[E-LEDGER] 원장 수지: 독립 기초 + 흐름 = 엔진 기말');
  check((await txt('#ec-audit')).includes('없음'), '[E-LEDGER] 원장 감사 문제 없음');
  await shot('03_drill');

  // 9) 내려받기: 현재 보기 엑셀 vs 전체 엑셀 — 파일 비교
  const get = async (sel) => { const [d] = await Promise.all([p.waitForEvent('download'), p.click(sel)]); const f = path.join(TMP, `${tag}_${d.suggestedFilename()}`); await d.saveAs(f); return { name: d.suggestedFilename(), z: unzip(fs.readFileSync(f)) }; };
  await p.click('[data-tab=table]'); await p.waitForSelector('#ec-table');
  const all = await get('#ec-xlsx');
  const view = await get('#ec-xlsx-view');
  const ov = await api('/api/econ/overview?source=ex-economy');
  const econItems = ov.items.filter((i) => i.cls !== 'progress' && i.cls !== 'item');
  const wbAll = all.z['xl/workbook.xml'], wbView = view.z['xl/workbook.xml'];
  check(econItems.length === 12 && econItems.every((i) => wbAll.includes(`(${i.key})`)), '[E-EXPORT] 전체 엑셀 = 원본의 경제 품목 12개 전부', `${econItems.length}`);
  check(wbView.includes('(hanner)') && !wbView.includes('(ore)'), '[E-EXPORT] 현재 보기 엑셀 = 고른 품목만');
  check(all.name !== view.name && /_all\.xlsx$/.test(all.name) && /_view\.xlsx$/.test(view.name), '[E-EXPORT] 두 내보내기 이름 구분', `${all.name} ${view.name}`);
  check(['공급처별생산', '소비처별결제', '실행정보', '실험조건'].every((s) => wbAll.includes(s)), '[E-EXPORT] 공급처·소비처·실행 정보·적용 조건 시트');
  const strings = (all.z['xl/sharedStrings.xml'] || '') + Object.keys(all.z).filter((k) => k.startsWith('xl/worksheets/')).map((k) => all.z[k]).join('');
  check(strings.includes('광맥 6 · 무기 강화(골드 5)') && strings.includes('관측 종료'), '[E-EXPORT] 조건 이름·관측 종료가 파일에 있음');

  // 10) 원본 전환: 이전 실행·선택·캐시가 새 원본에 섞이지 않음
  const other = await p.$$eval('#ec-src option', (os2) => os2.map((o) => o.value).find((v) => v !== 'ex-economy' && v.startsWith('ex-')));
  await p.selectOption('#ec-src', other);
  await p.waitForFunction((o) => document.querySelector('#ec-src') && document.querySelector('#ec-src').value === o && !location.hash.includes('/result/e-'), other);
  await p.waitForSelector('#ec-noresult, #ec-err', { timeout: 60000 });
  check(!(await p.$('#ec-table')) && (await p.evaluate(() => location.hash)) === '#/result', '[E-STATE] 원본 전환 → 이전 실행 주소·표·선택이 새 원본에 남지 않음', await p.evaluate(() => location.hash));
  await p.click('nav.mainnav a[data-main=exp]'); await p.waitForSelector('#ec-run, #ec-err');
  check((await p.$$('.ec-cust')).length === 0, '[E-STATE] 다른 원본에는 이전 원본의 내 조건이 없음');
  // 이전 원본 결과 주소를 직접 열면 그 결과가 만든 원본을 보인다
  await p.goto(BASE + `/#/econ/result/${job}`);
  await p.waitForSelector('#ec-runinfo', { timeout: 60000 });
  check((await txt('#ec-runinfo')).includes('경제 실험판') && !!(await p.$('#ec-othersrc')), '[E-STATE] 이전 원본 결과는 그 원본·설정을 표시', (await txt('#ec-runinfo')).slice(0, 120));
  await p.selectOption('#ec-src', 'ex-economy');
  // 고른 원본으로 결과가 다시 그려질 때까지(직전 화면의 표·경고가 남아 있는 동안 읽지 않게)
  await p.waitForSelector('#ec-runinfo[data-cur-src="ex-economy"]', { timeout: 60000 });
  await p.waitForSelector('#ec-table', { timeout: 60000 });
  check(!(await p.$('#ec-othersrc')), '[E-STATE] 원래 원본으로 돌아오면 그 원본의 마지막 결과');
  await shot('04_back');
  check(errors.length === 0, `[E-EDIT] 콘솔 오류 없음(${size})`, errors.join(' | '));
}

(async () => {
  const browser = await chromium.launch();
  for (const [w, h, tag] of [[1366, 768, 's1366'], [1920, 1080, 's1920']]) {
    const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: OUT ? 2 : 1, acceptDownloads: true });
    const p = await ctx.newPage();
    await flowFor(p, `${w}×${h}`, tag);
    await ctx.close();
  }
  await browser.close();
  fs.rmSync(TMP, { recursive: true, force: true });
  console.log(failed ? `FAILED ${failed}` : 'ALL OK');
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.log('FAIL exception', e && e.stack); process.exit(1); });
