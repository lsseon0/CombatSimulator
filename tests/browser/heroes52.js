// 52차 화면(1366×768 · 390×844): 시작 화면(최신 원본 먼저) → 재화 흐름(정책 판정 · 재화별 나오는 곳·드는 곳 · 콘텐츠별 지급) → 조건·접속 시간 바꾸기 → 응답 실패와 되돌리기 →
// 엑셀을 고쳐 올리기 → 서버 재시작 → 실행 전 규모 확인(큰 실행은 한 번 더 묻기) → 실행 → 성장 순서표가 눌리지 않음 → 화면 규칙(대비 4.5 · 누르는 크기 24px · 입력칸 이름 · 가로 넘침).
// 화면의 수는 서버 값과 견주고, 서버 값의 정답은 tests/test_heroes52.py가 손계산으로 확인한다. [H52-…] 꼬리표는 등록부와 tests/test_browser.py가 찾는다.
'use strict';
const { chromium } = require('playwright');
const { spawn, execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const net = require('net');
const http = require('http');

const PY = process.env.PYTHON || 'python3';
const ROOT = path.resolve(__dirname, '..', '..');
const OUT = process.env.OUT || '';
const N = Number(process.env.N || 6);
const DATA = process.env.DATA || fs.mkdtempSync(path.join(os.tmpdir(), 'h52-'));
const A = 'ex-heroes_kr_route_a_52', C = 'ex-heroes_kr_route_c_52';
let failed = 0;
function check(ok, name, detail = '') { if (!ok) failed += 1; console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`); }
const freePort = () => new Promise((res) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); }); });
const ping = (base) => new Promise((res) => { http.get(base + '/api/health', (r) => { r.resume(); res(r.statusCode === 200); }).on('error', () => res(false)); });
async function startServer(port) {
  const env = { ...process.env, PYTHONPATH: ROOT, PYTHONDONTWRITEBYTECODE: '1' };
  const proc = spawn(PY, ['-m', 'growthsim', 'serve', '--host', '127.0.0.1', '--port', String(port), '--data-dir', DATA, '--workers', '2'], { cwd: ROOT, env, stdio: 'ignore' });
  const base = `http://127.0.0.1:${port}`;
  process.on('exit', () => { try { proc.kill('SIGKILL'); } catch (e) { /* 이미 끝남 */ } });    // 중간에 실패해도 띄운 서버를 남기지 않는다
  for (let i = 0; i < 150; i += 1) { if (await ping(base)) return { proc, base }; await new Promise((r) => setTimeout(r, 200)); }
  throw new Error('서버가 뜨지 않음');
}
const stop = (proc) => new Promise((res) => { proc.once('exit', res); proc.kill('SIGTERM'); setTimeout(() => { try { proc.kill('SIGKILL'); } catch (e) { /* 이미 끝남 */ } }, 8000); });


// 화면 규칙 측정(보이는 요소만). 대비는 WCAG 2.2 1.4.3, 크기는 2.5.8(글 속 링크 제외 · 이름표를 누를 수 있으면 이름표 크기), 이름은 4.1.2
const measure = (p) => p.evaluate(() => {
  const lum = (c) => { const f = (v) => { const x = v / 255; return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const rgb = (s) => { const x = s.match(/[\d.]+/g).map(Number); return x.length < 4 ? [...x, 1] : x; };
  const back = (e) => { for (let x = e; x; x = x.parentElement) { const c = rgb(getComputedStyle(x).backgroundColor); if (c[3] > 0.95) return c; } return [255, 255, 255, 1]; };
  const seen = (e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && r.left > -900; };
  const low = [], small = [], noname = [], tall = [];
  document.querySelectorAll('body *').forEach((e) => {
    if (!seen(e) || e.closest('svg')) return;
    const s = getComputedStyle(e);
    if ([...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) && !e.disabled && !e.closest(':disabled') && e.tagName !== 'OPTION') {
      const a = lum(rgb(s.color)), b = lum(back(e)), k = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05), z = parseFloat(s.fontSize);
      if (k < (z >= 24 || (z >= 18.66 && s.fontWeight >= 700) ? 3 : 4.5)) low.push(`${k.toFixed(2)} ${e.textContent.trim().slice(0, 20)}`);
    }
    if (e.matches('button, select, input, summary, a[href]')) {
      const r = (e.matches('input[type=checkbox], input[type=radio]') && e.closest('label') || e).getBoundingClientRect();
      if ((r.width < 24 || r.height < 24) && !(e.tagName === 'A' && s.display === 'inline')) small.push(`${e.tagName}.${e.className} ${Math.round(r.width)}×${Math.round(r.height)}`);
      if (e.matches('input, select') ? !((e.labels && e.labels.length) || e.getAttribute('aria-label') || e.title) : !e.textContent.trim() && !e.getAttribute('aria-label') && !e.title) noname.push(e.outerHTML.slice(0, 80));
    }
    // 한두 글자씩 세로로 접힌 낱말(석 줄 이상, 한 줄에 석 자 미만)이나 두 줄로 갈린 숫자
    if (e.matches('td, th, td *, th *')) {
      [...e.childNodes].filter((n) => n.nodeType === 3).forEach((n) => [...n.data.matchAll(/\S{3,}/g)].forEach((w) => {
        const r = document.createRange(); r.setStart(n, w.index); r.setEnd(n, w.index + w[0].length);
        const lines = new Set([...r.getClientRects()].map((x) => Math.round(x.top))).size;
        if ((lines > 2 && w[0].length / lines < 3) || (lines > 1 && /^[\d,.]+$/.test(w[0]))) tall.push(`갈린 글자 「${w[0].slice(0, 16)}」`);
      }));
    }
  });
  return { low, small, noname, tall, over: document.documentElement.scrollWidth - window.innerWidth, top: Math.round(document.querySelector('#app').getBoundingClientRect().top + window.scrollY), title: document.title };
});

(async () => {
  const port = await freePort();
  let srv = await startServer(port);
  const BASE = srv.base;
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 }, deviceScaleFactor: OUT ? 2 : 1, acceptDownloads: true });
  const p = await ctx.newPage();
  p.setDefaultTimeout(90000);
  const errors = [], http5 = [];
  p.on('pageerror', (e) => errors.push('pageerror ' + e.message));
  p.on('console', (m) => { if (m.type() === 'error' && !/^Failed to load resource: the server responded with a status of 4\d\d/.test(m.text())) errors.push('console ' + m.text()); });
  p.on('response', (r) => { if (r.status() >= 500) http5.push(`${r.status()} ${r.url()}`); });
  const txt = async (s) => ((await p.textContent(s)) || '').replace(/\s+/g, ' ').trim();
  const shot = async (name, sel) => { if (!OUT) return; const o = { path: `${OUT}/${name}.png` }; if (sel) await (await p.$(sel)).screenshot(o); else await p.screenshot(o); };
  const get = (u) => p.evaluate(async (x) => (await fetch(x)).json(), u);
  const ko = (v, d = 0) => Number(v).toLocaleString('ko-KR', { maximumFractionDigits: d });
  const fetchStatus = (u) => p.evaluate(async (x) => (await fetch(x)).status, u);
  const xlsx = (name, buffer) => ({ name, mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', buffer });
  const rules = async (where, top) => {
    const m = await measure(p);
    check(!m.low.length && !m.small.length && !m.noname.length && !m.tall.length && m.over <= 0 && (!top || m.top <= top), `[H52-UX] ${where}: 대비 · 누르는 크기 · 입력칸 이름 · 칸 너비 · 가로 넘침`,
      m.low.concat(m.small, m.noname, m.tall).slice(0, 4).join(' | ') || `본문 시작 ${m.top}px · 「${m.title}」`);
    return m;
  };

  // 1 시작 화면: 최신 원본 세 개가 맨 위, 이전 차수는 아래
  await p.goto(BASE + '/#/start'); await p.waitForSelector('.start-new');
  const news = await p.$$eval('.start-new [data-open-src]:not([data-open-to])', (bs) => bs.map((b) => b.dataset.openSrc));
  check(news.join(' ') === [A, 'ex-heroes_kr_route_b_52', C].join(' '), '[H52-START] 최신 원본 세 개', news.join(' '));
  check(await p.evaluate(() => document.querySelector('.start-new').getBoundingClientRect().top < document.querySelector('.start-first').getBoundingClientRect().top), '[H52-START] 최신 원본이 이전 차수보다 위');
  await rules('시작', 110); await shot('01_start');
  await p.click('#open-rep'); await p.waitForSelector('#ec-structure');
  check((await p.$eval('#ec-src', (e) => e.value)) === A && (await p.$eval('nav.mainnav [aria-current=page]', (e) => e.dataset.main)) === 'source', '[H52-START] 대표 원본을 열고 현재 메뉴를 표시');

  // 2 재화 흐름: 정책 판정
  const URL52 = `/api/econ/flow?source=${A}&minutes=120`;
  await p.click('#subnav a[data-sub=flow]'); await p.waitForSelector('#mf-pol');
  const d = await get(URL52);
  const chips = await p.$$eval('#mf-count [data-mf-f]', (bs) => Object.fromEntries(bs.map((b) => [b.dataset.mfF, Number(b.querySelector('b').textContent)])));
  check(JSON.stringify(chips) === JSON.stringify(Object.fromEntries(Object.keys(d.verdicts).filter((k) => d.count[k]).map((k) => [k, d.count[k]]))), '[H52-FLOW] 판정 개수 = 서버', JSON.stringify(chips));
  check((await p.$$('#mf-pol tbody tr')).length === d.policies.length && (await p.$$('#mf-off li')).length === d.count.off, '[H52-FLOW] 정책 줄 수와 어긋난 정책 요약');
  await rules('재화 흐름 · 정책', 180); await shot('02_flow_policy');
  await p.click('[data-mf-f=off]');
  check((await p.$$('#mf-pol tbody tr')).length === d.count.off && (await p.$$eval('#mf-pol tbody tr', (t) => t.every((x) => x.dataset.verdict === 'off'))), '[H52-FLOW] 어긋난 정책만 거르기');
  await p.click('[data-mf-f=off]');

  // 3 재화별: 고급 강화의 비약을 눌러 나오는 곳 · 드는 곳
  const el = d.items.find((x) => x.name === '고급 강화의 비약');
  await p.click(`#mf-pol [data-mf-item="${el.item}"]`); await p.waitForSelector(`#mf-flow[data-item="${el.item}"]`);
  const core = await txt('.mf-core');
  check(core.includes(ko(el.need, el.need >= 100 ? 0 : 1)) && core.includes(`${ko(el.days, 1)}`), '[H52-FLOW] 필요한 양 · 채우는 날 = 서버', core);
  check(core.includes('관측 목표까지') && core.includes(ko(el.aim, 0)) && core.includes(`${ko(el.aim_days, 1)}일`) && el.aim_days < el.days, '[H52-FLOW] 관측 목표까지의 양과 날도 함께', `${ko(el.aim, 1)}개 · ${ko(el.aim_days, 1)}일`);
  const left = await p.$$eval('#mf-flow section:first-of-type .mf-lab span', (xs) => xs.map((x) => x.textContent));
  check(el.sources.filter((s) => s.week || s.once).every((s) => left.includes(s.group)), '[H52-FLOW] 나오는 곳 묶음이 모두 보임', left.join(', '));
  const swap = await txt('#mf-flow .mf-swap'), shown = (await p.$$eval('#mf-flow section:first-of-type [data-week]', (xs) => xs.map((x) => Number(x.dataset.week)))).reduce((a, b) => a + b, 0);
  check(swap.includes('10개 묶음 상자') && Math.abs(shown - (el.week + el.via.week)) < 1e-6 && el.via.week > 0, '[H52-FLOW] 상자·교환으로 얻는 한 주 양까지 더하면 한 주 최대와 같음', `${swap} · 합 ${ko(shown, 1)}`);
  await rules('재화 흐름 · 재화', 180); await shot('03_flow_item', '#mf-flow');
  await p.fill('#mf-q', '골드'); check((await p.$$eval('#mf-itembody tr', (t) => t.map((x) => x.textContent))).every((x) => x.includes('골드')), '[H52-FLOW] 이름으로 찾기');
  await p.fill('#mf-q', '없는이름'); check((await txt('#mf-itembody')).includes('맞는 재화가 없어요'), '[H52-FLOW] 없으면 다음에 할 일을 알림');
  await p.fill('#mf-q', '');

  // 4 조건 · 접속 시간
  await p.selectOption('#mf-cond', 'U2'); await p.waitForFunction(() => document.querySelector('#mf-cond') && document.querySelector('#mf-cond').value === 'U2' && document.querySelector('#mf-flow'));
  const u2 = await get(`/api/econ/flow?source=${A}&minutes=120&cond=U2`), e2 = u2.items.find((x) => x.item === el.item);
  check(e2.days !== el.days && (await txt('.mf-core')).includes(ko(e2.days, 1)), '[H52-FLOW] 조건을 바꾸면 그 조건의 값', `${ko(el.days, 1)}일 → ${ko(e2.days, 1)}일`);
  await p.selectOption('#mf-min', '60'); await p.waitForFunction(() => document.querySelector('#mf-min') && document.querySelector('#mf-min').value === '60' && document.querySelector('#mf-flow'));
  const e60 = (await get(`/api/econ/flow?source=${A}&minutes=60&cond=U2`)).items.find((x) => x.item === el.item);
  check((await txt('.mf-core')).includes(ko(e60.days, 1)) && e60.days > e2.days, '[H52-FLOW] 하루 60분이면 더 오래 걸림', `${ko(e2.days, 1)}일 → ${ko(e60.days, 1)}일`);

  // 5 응답 실패: 까닭과 되돌리는 단추를 보이고, 되돌리면 원본 그대로
  await p.route('**/api/econ/flow*cond=U3*', (r) => r.fulfill({ status: 400, contentType: 'application/json', body: JSON.stringify({ error: '시험용 오류' }) }));
  await p.selectOption('#mf-cond', 'U3'); await p.waitForSelector('#mf-err');
  check((await txt('#mf-err')).includes('시험용 오류') && (await p.$('#mf-reset')) !== null, '[H52-FLOW] 실패하면 까닭과 되돌리는 단추', await txt('#mf-err'));
  await p.unroute('**/api/econ/flow*cond=U3*');
  await p.click('#mf-reset'); await p.waitForFunction(() => document.querySelector('#mf-cond') && document.querySelector('#mf-cond').value === '');
  check((await fetchStatus(`/api/econ/flow?source=${A}&minutes=0`)) === 400 && JSON.stringify(await get(URL52)) === JSON.stringify(d), '[H52-FLOW] 잘못된 요청 뒤에도 앞 값 그대로');

  // 5-1 날짜가 정해진 규칙: 그 조건에만 「규칙 기준일」이 보이고, 날짜를 바꾸면 그날 유효한 지급만 센다
  check((await p.$('#mf-day')) === null, '[H52-DATE] 바뀌는 날이 없는 원본에는 날짜 칸이 없음');
  await p.selectOption('#mf-cond', 'U3'); await p.waitForSelector('#mf-day');
  const dayTo = async (v) => { await Promise.all([p.waitForResponse((r) => r.url().includes(`day=${v}`)), p.selectOption('#mf-day', v)]); await p.waitForFunction((x) => MF.d && MF.d.day === x && document.querySelector('#mf-day').value === x, v); };
  await p.click('#mf-tabs [data-mf=items]'); await p.waitForSelector('#mf-itembody'); await p.fill('#mf-q', '출정 허가증');
  const before = await txt('#mf-itembody'); check(before.includes('21'), '[H52-DATE] 시작하는 날에는 한 주 21장', before.slice(0, 80));
  await rules('재화 흐름 · 날짜', 180); await shot('04b_flow_day');
  await dayTo('2027-01-07'); await p.fill('#mf-q', '출정 허가증');
  const gone = await txt('#mf-itembody'); check(!gone.includes('21') && (await txt('#mf-turns')).includes('길드 출정 허가증 하루 3장'), '[H52-DATE] 1월 7일부터는 없고 무엇이 끝나는지 적음', gone.slice(0, 80));
  await p.fill('#mf-q', ''); await p.selectOption('#mf-cond', ''); await p.waitForFunction(() => document.querySelector('#mf-cond') && document.querySelector('#mf-cond').value === '' && !document.querySelector('#mf-day'));

  // 5-2 얻는 곳: 임무·미션·달성 보상도 콘텐츠·품목·지도 세 화면에 나온다(주간 상자는 미션만 준다)
  const BOX = '고급 강화의 비약 10개 묶음 상자 (ID 공유 가능)', WEEK = '주간 레이드 보상: 지난주 오르나 레이드 10회 완료';
  await p.click('#subnav a[data-sub=contents]'); await p.waitForSelector('#ec-claims');
  const cl = await p.$$eval('#ec-claims tbody tr', (t) => t.map((x) => [...x.cells].map((c) => c.textContent.trim())));
  check(cl.some((r) => r[0] === WEEK && r[1] === '한 주마다' && r[2].includes(BOX)), '[H52-SRC] 콘텐츠 화면에 임무·미션 보상과 받는 때', `${cl.length}줄`);
  await p.selectOption('#ec-cf', BOX);
  check((await p.$$eval('#ec-claims tbody tr, #ec-contents tbody tr, #ec-convs tbody tr', (t) => t.filter((x) => x.style.display !== 'none').map((x) => x.textContent))).every((x) => x.includes(BOX)), '[H52-SRC] 품목으로 거르면 세 표가 함께 걸러짐');
  await p.selectOption('#ec-cf', ''); await rules('콘텐츠', 180); await shot('05b_claims', '#ec-claims');
  await p.click('#subnav a[data-sub=items]'); await p.waitForSelector('.ec-items');
  const nsrc = (nm) => p.$$eval('.ec-items tr[data-item-name]', (t, x) => Number(t.find((r) => r.dataset.itemName === x).cells[1].textContent), nm);
  check((await nsrc(BOX)) === cl.filter((r) => r[2].includes(BOX)).length && (await nsrc(BOX)) > 0, '[H52-SRC] 품목 화면의 얻는 곳 수에 미션이 들어감', String(await nsrc(BOX)));
  await p.evaluate(() => { const c = EC.ov.contents.find((x) => x.rewards.some((r) => r.grant.some((g) => g.name === '강화의 비약'))), g = c.rewards.flatMap((r) => r.grant).find((x) => x.name === '강화의 비약'); location.hash = `#/source/map/${encodeURIComponent(c.key)}/${encodeURIComponent(g.item)}`; });
  await p.waitForSelector('#src-map-item'); await p.click('#src-map-item details summary');
  const want = cl.filter((r) => /(^|, )강화의 비약 [\d,.]+(, |$)/.test(r[2])).map((r) => r[0]);
  const have = await p.$$eval('[data-src-claim]', (t) => t.map((x) => x.cells[0].textContent.trim()));
  check(want.length > 0 && JSON.stringify([...want].sort()) === JSON.stringify([...have].sort()), '[H52-SRC] 지도의 얻는 곳에도 같은 임무', have.join(' · '));
  await p.click('#subnav a[data-sub=flow]'); await p.waitForSelector('#mf-tabs');

  // 5-3 켠 강화 방식이 시도에 넣는 재화: 그 조건에서만 「바로 쓰는 것」이 있고, 끈 조건에서는 쓰는 곳이 없다
  await p.click('#mf-tabs [data-mf=items]'); await p.waitForSelector('#mf-itembody'); await p.check('#mf-unused');
  const useOf = async (nm) => { await p.fill('#mf-q', nm); return p.$$eval('#mf-itembody tr', (t, x) => t.filter((r) => r.querySelector('.mf-it').textContent === x).map((r) => r.cells[r.cells.length - 1].textContent.trim()), nm); };
  const GEB = '게브네의 강화석', off8 = await useOf(GEB);
  await p.fill('#mf-q', ''); await p.selectOption('#mf-cond', 'U8'); await p.waitForFunction(() => MF.d && MF.d.cond === 'U8' && document.querySelector('#mf-itembody'));
  const on8 = await useOf(GEB); check(off8.length === 1 && off8[0] === '쓰는 곳 없음' && on8.length === 1 && on8[0] === '바로 씀 1', '[H52-FLOW] 켠 강화 방식의 재료는 쓰는 곳이 있음', `${off8} → ${on8}`);
  const g8 = (await get(`/api/econ/flow?source=${A}&minutes=120&cond=U8`)).items.find((x) => x.name === GEB);
  await p.click(`#mf-itembody [data-pick="${g8.item}"]`); await p.waitForSelector(`#mf-flow[data-item="${g8.item}"]`);
  check((await txt('#mf-flow')).includes('강화를 시도할 때 넣음') && (await txt('#mf-flow')).includes('게브네의 강화석 제작'), '[H52-FLOW] 만드는 곳과 넣는 곳이 한 그림에', await txt('#mf-flow'));
  await rules('재화 흐름 · 보조재', 180); await shot('03b_flow_aid', '#mf-flow');
  await p.uncheck('#mf-unused'); await p.selectOption('#mf-cond', ''); await p.waitForFunction(() => MF.d && !MF.d.cond && document.querySelector('#mf-itembody'));

  // 6 콘텐츠별 지급
  await p.click('#mf-tabs [data-mf=contents]'); await p.waitForSelector('#mf-cont');
  check((await p.$$('#mf-cont tbody tr')).length === d.contents.length && (await txt('#mf-cont tr[data-cont=squad_1]')).includes('주 2회'), '[H52-FLOW] 콘텐츠마다 횟수 제한과 한 판 지급', await txt('#mf-cont tr[data-cont=squad_1]'));
  await rules('재화 흐름 · 콘텐츠', 180); await shot('04_flow_contents');

  // 7 정책 화면에서 엑셀을 받아 정책 범위와 결사대 골드를 고쳐 올리기 → 새 원본의 판정만 바뀐다 → 재시작해도 같다
  const f0 = path.join(DATA, 'flow_got.xlsx'), f1 = path.join(DATA, 'flow_edit.xlsx');
  await p.click('#mf-tabs [data-mf=policy]'); await p.waitForSelector('#mf-pol');
  check((await p.$('#mf-edit')) !== null && (await txt('#mf-edit')).includes('재화정책'), '[H52-EDIT] 정책 화면이 고치는 방법을 알림', (await p.$('#mf-edit')) ? await txt('#mf-edit') : '안내 없음');
  const [dl] = await Promise.all([p.waitForEvent('download'), p.click('#mf-edit a[download]')]); await dl.saveAs(f0);
  execFileSync(PY, ['-c', 'import sys; sys.path[:0]=[sys.argv[1], sys.argv[1]+"/tools"]\nfrom xledit import Book\nb=Book(open(sys.argv[2],"rb").read()); b.update("flow_policy", {"key":"high_days"}, hi=200); b.update("rewards", {"source_key":"squad_1","rule":"R/squad_1/gold"}, qty=110000); open(sys.argv[3],"wb").write(b.save())',
    ROOT, f0, f1], { env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' } });
  await p.goto(BASE + '/#/start'); await p.waitForSelector('#start-rep'); await p.setInputFiles('#ec-up', xlsx('정책 고침.xlsx', fs.readFileSync(f1))); await p.waitForSelector('#ec-structure');
  const up = await p.$eval('#ec-src', (e) => e.value);
  await p.click('#subnav a[data-sub=flow]'); await p.waitForSelector('#mf-tabs'); await p.click('#mf-tabs [data-mf=policy]'); await p.waitForSelector('#mf-pol');
  const ver = () => p.$eval('#mf-pol tr[data-pol=high_days]', (t) => t.dataset.verdict), e1 = await get(`/api/econ/flow?source=${up}&minutes=120`);
  const gold = (x) => x.items.find((i) => i.name === '골드').sources.find((s) => s.group === '결사대').week;
  check(up !== A && (await ver()) === 'ok' && gold(d) - gold(e1) === 220000, '[H52-EDIT] 고친 엑셀에만 반영(판정 · 결사대 골드)', `${ko(gold(d))} → ${ko(gold(e1))}`);
  await stop(srv.proc); srv = await startServer(port); await p.reload(); await p.waitForSelector('#mf-pol');
  check((await ver()) === 'ok' && JSON.stringify(await get(`/api/econ/flow?source=${up}&minutes=120`)) === JSON.stringify(e1), '[H52-EDIT] 재시작 뒤에도 같음');

  // 8 원본 다른 화면
  await p.goto(`${BASE}/#/start`); await p.waitForSelector('#open-rep'); await p.click('#open-rep'); await p.waitForSelector('#ec-structure');
  for (const [s, wait] of [['contents', '#ec-contents'], ['items', '.ec-items'], ['growth', '.ec-sys'], ['time', '.src-time'], ['map', '#src-map-tree'], ['policy', '#sp-head']]) {
    await p.click(`#subnav a[data-sub=${s}]`); await p.waitForSelector(wait); await rules(`원본 · ${s}`, 180);
  }
  check((await p.$('#sp-empty')) !== null && !(await txt('#sp-empty')).includes('undefined'), '[H52-UX] 정책 계획이 없는 원본은 까닭과 갈 곳을 알림', (await p.$('#sp-empty')) ? await txt('#sp-empty') : '설명 없이 0개만 보임');
  await p.click('#sp-empty a'); await p.waitForSelector('#mf-pol'); check((await p.evaluate(() => location.hash)).startsWith('#/source/flow'), '[H52-UX] 보상 정책 빈 화면에서 콘텐츠별 정책으로');
  await p.click('#subnav a[data-sub=growth]'); await p.waitForSelector('.ec-sys');
  const order = await p.$$eval('.ec-sys .badge.v-pass, .ec-sys .badge.v-none', (bs) => bs.map((b) => b.textContent).filter((x) => /^(사용|끔)/.test(x)).map((x) => x[0]).join(''));
  check(/^사+끔*$/.test(order), '[H52-UX] 쓰는 성장이 먼저', order.replace(/(.)\1*/g, (m) => `${m[0]}${m.length} `));
  await p.fill('[data-find=".ec-sys"]', '머리'); const some = await p.$$eval('.ec-sys', (xs) => [xs.filter((x) => !x.hidden).length, xs.length]);
  check(some[0] > 0 && some[0] < some[1] && (await txt('[data-find-n]')).includes(`${some[0]}개`), '[H52-UX] 성장 이름으로 찾기', some.join('/')); await shot('05_growth');

  // 9 실행 전: 처음에는 권한 비교만 골라 두고 규모를 보인다. 고른 것이 없으면 누를 수 없고, 큰 실행은 한 번 더 묻는다
  await p.goto(`${BASE}/#/start`); await p.waitForSelector('.start-new'); await p.click(`.start-new [data-open-src="${C}"][data-open-to]`); await p.waitForSelector('#tp-size');
  const o = await get(`/api/tempo/overview?source=${C}`), nExp = (await p.$$('[data-exp]')).length, on0 = (await p.$$('[data-exp]:checked')).length;
  check(on0 >= 1 && on0 < nExp && (await txt('#tp-size')).includes(`조건 ${on0}개`), '[H52-RUN] 처음에는 일부 조건만 고름', `${on0}/${nExp} · ${await txt('#tp-size')}`);
  await rules('실험', 150); await shot('06_run');
  const heads = await p.$$eval('#ec-explist th', (t) => t.map((x) => x.textContent)); check(heads.join(' ') === '고르기 실험 조건 추가 성장 무엇을 바꾸나 고치기', '[H52-UX] 적은 것이 없는 생산·소비 칸은 숨김', heads.join(' '));
  const raw = await p.$$eval('.ec-cwhat', (t) => t.map((x) => x.textContent).filter((x) => /[a-z]+[0-9]*_[a-z0-9]|[[\]{}]|undefined|null/.test(x)));
  check(raw.length === 0 && (await p.$$('.ec-cwhat li')).length > 10, '[H52-UX] 바꾸는 값에 내부 키나 JSON이 보이지 않음', raw.slice(0, 2).join(' | ').slice(0, 160));
  await p.click('#ec-none'); await p.waitForFunction(() => document.querySelector('#tp-go') && document.querySelector('#tp-go').disabled);
  check((await txt('#tp-size')).includes('하나 이상'), '[H52-RUN] 조건이 없으면 까닭을 적고 막음', await txt('#tp-size'));
  await p.click('#ec-all'); await p.waitForFunction(() => document.querySelector('#tp-go') && !document.querySelector('#tp-go').disabled);
  await p.click('#tp-go'); await p.waitForSelector('#tp-ask');
  check((await get(`/api/tempo/overview?source=${C}`)).runs.length === o.runs.length, '[H52-RUN] 큰 실행은 묻기만 하고 시작하지 않음', await txt('#tp-ask b'));
  await p.click('#tp-ask-no'); check((await p.$('#tp-ask')) === null, '[H52-RUN] 다시 고르기');
  await p.click('#ec-none'); await p.waitForSelector('[data-exp=L01]'); await p.check('[data-exp=L01]'); await p.check('[data-exp=V1]');
  for (const x of await p.$$('[data-tp-cohort]')) await x.setChecked((await x.getAttribute('data-tp-cohort')) === 'base_120');
  await p.fill('#tp-samples', String(N)); await p.dispatchEvent('#tp-samples', 'change');
  check((await txt('#tp-size')).includes(`= ${ko(2 * N)}명`), '[H52-RUN] 고른 만큼의 규모', await txt('#tp-size'));
  await p.click('#tp-go'); await p.waitForFunction(() => document.querySelector('#st-table') || (document.querySelector('#tp-state') || { dataset: {} }).dataset.state === 'error', null, { timeout: 300000 });

  // 10 결과: 요약 → 이동 단추 → 순서표
  const m = await rules('결과', 150); await shot('07_result');
  check(m.title.startsWith('결과'), '[H52-UX] 화면 제목', m.title);
  const w = await p.$$eval('#st-table tbody tr:first-child td', (ts) => [ts[2].clientWidth, ts[ts.length - 1].clientWidth]);
  check(w[0] >= 120 && w[1] >= 130, '[H52-UX] 순서표의 글자 열이 눌리지 않음', w.join(' · '));
  await p.click('#tp-jump [data-jump="#tp-flow"]');
  check(await p.evaluate(() => Math.abs(document.querySelector('#tp-flow').getBoundingClientRect().top) < 200 && location.hash.startsWith('#/result')), '[H52-UX] 이동 단추로 챕터 흐름까지');
  check((await txt('#st-table')).includes('기사단') || (await txt('#st-table')).includes('와드네'), '[H52-RUN] 경로 C 성장 순서');

  // 11 키보드: 첫 Tab이 본문으로 건너뛰기
  await p.goto(`${BASE}/#/source`); await p.reload(); await p.waitForSelector('#ec-structure'); await p.keyboard.press('Tab');
  check((await p.evaluate(() => document.activeElement.id)) === 'skip-main', '[H52-UX] 첫 Tab = 본문으로 건너뛰기');
  await p.keyboard.press('Enter'); check((await p.evaluate(() => document.activeElement.id)) === 'app' && (await p.evaluate(() => location.hash)) === '#/source', '[H52-UX] 본문으로 초점, 주소는 그대로');

  // 12 휴대폰 폭
  await p.setViewportSize({ width: 390, height: 844 });
  for (const [h, wait] of [['start', '.start-new'], ['source/flow/policy', '#mf-pol'], ['source/flow/items', '#mf-flow'], ['exp', '#tp-size']]) { await p.goto(`${BASE}/#/${h}`); await p.waitForSelector(wait); await rules(`휴대폰 · ${h}`); }
  for (const [h, tab, n] of [['source/flow/policy', '#mf-pol', 1], ['source/flow/items', '#mf-items', 1], ['result', '#st-table', 3]]) {   // 옆으로 끝까지 밀어도 행 이름은 왼쪽에 남는다
    await p.goto(`${BASE}/#/${h}`); await p.waitForSelector(tab);
    const g = await p.$eval(tab, (t, k) => { const w = t.closest('.tw'); w.scrollLeft = 99999; const c = t.querySelector(`tbody tr :nth-child(${k})`).getBoundingClientRect(), b = w.getBoundingClientRect(); return [w.scrollLeft, Math.round(c.left - b.left), Math.round(c.width), Math.round(b.width)]; }, n);
    check(g[0] > 0 && Math.abs(g[1]) <= 1 && g[2] < g[3] / 2, `[H52-UX] 휴대폰 · ${h}: 옆으로 밀어도 행 이름이 남음`, `민 거리 ${g[0]} · 이름 칸 ${g[2]}/${g[3]}px`);
    await shot(`m_${tab.slice(1)}`);
    if (tab === '#mf-items') { const y = await p.evaluate(() => ['#mf-flow h2', '#mf-flow h3'].map((q) => Math.round(document.querySelector(q).getBoundingClientRect().top))); check(y[0] < y[1], '[H52-UX] 휴대폰: 어떤 재화인지가 나오는 곳보다 먼저', y.join(' < ')); }
  }

  check(errors.length === 0, '콘솔 오류 없음', errors.slice(0, 3).join(' | '));
  check(http5.length === 0, 'HTTP 5xx 없음', http5.slice(0, 3).join(' | '));
  await browser.close(); await stop(srv.proc);
  if (!process.env.DATA) fs.rmSync(DATA, { recursive: true, force: true });
  console.log(failed ? `FAILED ${failed}` : 'ALL OK');
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.log('FAIL 예외', e.stack || e); console.log('FAILED'); process.exit(1); });
