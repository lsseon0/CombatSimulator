// 45차 화면 틀: 주 메뉴는 원본 · 실험 · 결과 세 개, 「이전 자료 열기」는 보조 동작.
// 현재 파일 · 정책 판 · 저장 상태를 한 곳(상태 줄)에만 보인다. 예전 주소(#/econ/…, #/roadmap, #/map, #/policy, #/new …)는
// 새 위치나 이전 자료(읽기 전용)로 옮긴다. 계산은 하지 않는다.
'use strict';

const SH = { sources: null, fixtures: false, pol: null, polFor: null, dirty: {}, saveErr: null, showTest: false };
const SOURCE_TABS = [['overview', '개요'], ['contents', '콘텐츠'], ['items', '품목'], ['growth', '성장'], ['flow', '재화 흐름'], ['time', '시간표'],
  ['map', '지도'], ['policy', '보상 정책']];
const SH_GUIDE = {
  start: '대표 예시나 최근 파일을 열거나 엑셀 파일을 올려 시작해요.',
  overview: '불러온 엑셀 원본의 경제 구조예요. 여기서 고르는 파일이 원본·실험·결과 모두의 기준이에요.',
  contents: '어떤 콘텐츠가 몇 분에 무엇을 얼마나 주는지 봐요. 수량은 실험에서 조건별로 바꿔 봐요(원본은 그대로).',
  items: '공용 재화·지역 재료·보유품을 나눠 보고, 어디서 얻고 어디에 쓰는지 개수로 봐요.',
  growth: '성장 시스템 → 대상 → 단계 → 비용, 그리고 성장목표·행동목표를 봐요.',
  flow: '재화마다 어디서 나와 어디에 드는지, 콘텐츠별 재화 정책을 지키는지 봐요. 원본의 지급·비용으로 셈한 최대치이고 시뮬레이션 결과가 아니에요.',
  time: '회차와 누적 시간 순서로 어떤 단계·콘텐츠가 열리는지 봐요(조회 전용).',
  map: '종류·지역을 펼쳐 한 경로만 봐요. 지도에서는 입력·저장·실행을 하지 않아요(조회 전용).',
  status: '원본의 모든 자료(공식 DB 전체)를 상태별로 찾아봐요. 실행에 쓰지 않는 행은 제외 사유와 필요한 입력을 함께 보여요.',
  policy: '보상 정책을 웹에서 고치거나, 엑셀로 내려받아 고친 뒤 다시 올려 비교·반영해요. 고칠 때마다 새 판이 생겨요.',
  exp: '실험 조건을 고르거나 만들어 실행해요. 수량·비용 변경은 조건마다 가상으로만 적용되고 엑셀 지급표는 그대로예요.',
  result: '첫 회차 성장 흐름에서 계획과 실제를 견주고, 조건별 생산·소비·재고·부족을 같은 표본으로 비교해요. 자동 조정이나 순위는 없어요.',
  old: '예전 실험·초안·결과를 불러와 보기·내보내기만 해요(수정·새 실행 없음).',
};

// 예전 주소 → 새 주소(같은 ID를 그대로 넘긴다)
function shAlias(parts) {
  const [p, a, b, c] = parts;
  const rest = (xs) => xs.filter((x) => x != null && x !== '').join('/');
  if (!p) return '#/enhance';
  if (p === 'econ') {
    if (!a || a === 'home') return '#/source';
    if (['contents', 'items', 'growth'].includes(a)) return `#/source/${a}`;
    if (a === 'exp') return '#/exp';
    if (a === 'result') return b ? `#/result/${b}` : '#/result';
    return '#/source';
  }
  if (p === 'roadmap') return a === 'bundle' && b ? `#/old/bundle/${b}` : '#/source/time';
  if (p === 'map') return a ? `#/old/map/${rest([a, b, c])}` : '#/source/map';
  if (p === 'policy') return a ? `#/old/policy/${rest([a, b])}` : '#/source/policy';
  if (p === 'new') return a ? `#/old/new/${rest([a, b])}` : '#/exp';
  if (['flow', 'runs', 'results', 'review', 'players', 'design', 'payout', 'styles'].includes(p)) return `#/old/${rest([p, a, b, c])}`;
  return null;
}

function shParts() { return (location.hash || '#/').replace(/^#\/?/, '').split('/').map((x) => x || null); }
// 현재 화면: start · source · exp · result · old (econ.js·source.js가 늦은 응답을 버릴 때 쓴다)
function currentPage() { return shParts()[0] || 'enhance'; }

async function shSources(force) {
  if (!SH.sources || force) { const d = await api('GET', '/api/roadmap/sources'); SH.sources = d.sources; SH.fixtures = !!d.fixtures; }
  return SH.sources;
}
function shSrcLabel(s) { return `${s.kind === 'upload' ? '올린 파일 · ' : '예시 · '}${s.label || s.name}`; }

async function shPolicy(force) {
  if (!EC.src) return null;
  if (force || SH.polFor !== EC.src) {
    try { SH.pol = await api('GET', `/api/srcpolicy/history?source=${encodeURIComponent(EC.src)}`); SH.polFor = EC.src; }
    catch (e) { SH.pol = null; SH.polFor = EC.src; }
  }
  return SH.pol;
}

function shDirtyText() {
  if (SH.saveErr) return `<span class="bad" id="st-save" data-save="error">저장 실패: ${esc(SH.saveErr)}</span>`;
  const d = Object.entries(SH.dirty).filter(([, v]) => v).map(([k]) => k);
  return d.length ? `<span class="warn" id="st-save" data-save="dirty">저장 안 한 변경: ${esc(d.join(', '))}</span>`
    : '<span id="st-save" data-save="saved">모두 저장됨</span>';
}
function shSetDirty(what, on) { SH.dirty[what] = !!on; if (on) SH.saveErr = null; shStatus(); }

async function shStatus() {
  const el = $('#status'); if (!el) return;
  const page = currentPage();
  if (page === 'start' || page === 'old') { el.innerHTML = page === 'old' ? '<span class="small muted">이전 자료: 읽기 전용</span>' : ''; return; }
  const srcs = (SH.sources || []).filter((s) => SH.showTest || !s.test_only || s.id === EC.src);
  const pol = SH.pol;
  const cur = pol ? pol.versions.find((v) => v.version === pol.latest) : null;
  el.innerHTML = `<label class="f f-row">현재 파일<select id="ec-src">${srcs.map((s) => `<option value="${esc(s.id)}" ${s.id === EC.src ? 'selected' : ''}>${esc(shSrcLabel(s))}</option>`).join('')}</select></label>
    <span id="st-policy" data-version="${cur ? cur.version : ''}">보상 정책 <b>${cur ? `판 ${cur.version}` : '-'}</b>${cur ? ` · ${esc(cur.state_name)}` : ''}${pol && pol.approved ? ` <span class="small muted">(승인본 판 ${pol.approved})</span>` : ''}</span>
    ${shDirtyText()} <a href="#/start" class="small">다른 파일 열기</a>`;
  const s = $('#ec-src'); if (s) s.onchange = (e) => { ecResetSource(e.target.value); };
}

// ------------------------------------------------------------ 시작 화면
async function shStart() {
  const srcs = await shSources();
  let jobs = [];
  try { jobs = (await api('GET', '/api/econ/jobs')).jobs || []; } catch (e) { jobs = []; }
  let flows = [];
  try { flows = ((await api('GET', '/api/tempo/runs')).runs || []).filter((r) => r.state === 'done').slice(0, 3); } catch (e) { flows = []; }
  const rep = srcs.find((s) => s.representative) || srcs.find((s) => !s.test_only) || srcs[0];
  const ups = srcs.filter((s) => s.kind === 'upload');
  const firsts = srcs.filter((s) => s.first_cycle), news = srcs.filter((s) => s.latest);
  const examples = srcs.filter((s) => s.kind === 'example' && !s.test_only && s !== rep && !s.first_cycle && !s.latest);
  const tests = srcs.filter((s) => s.test_only);
  const recentJobs = jobs.filter((j) => j.state === 'done').slice(0, 5);
  // 긴 이름은 「제목(설명)」으로 나눠 제목부터 읽히게 한다
  const lab = (s) => { const t = s.label || s.name, m = t.match(/^([^(]+)\((.+)\)$/); return m ? `${esc(m[1])}<span class="small muted start-note">${esc(m[2])}</span>` : esc(t); };
  app().innerHTML = `<h1>무엇으로 시작할까요?</h1>
  <div class="grid3" id="start">
    <div class="card" id="start-rep">${rep && rep.latest ? '' : '<h3>대표 예시</h3>'}${rep && rep.latest ? '' : rep ? `<div><b>${esc(rep.label || rep.name)}</b></div><div class="small muted">${esc(rep.name)}</div>
      <button class="primary" data-open-src="${esc(rep.id)}" id="open-rep">이 파일 열기</button>` : '<p class="muted">예시가 없어요</p>'}
      ${news.length ? `<div class="start-new"><h3>최신 원본 ${news.length}개</h3>${news.map((s) => `<div class="start-line"><span>${lab(s)}</span>
        <span class="row"><button class="primary" data-open-src="${esc(s.id)}" ${s === rep ? 'id="open-rep"' : ''}>열기</button><button data-open-src="${esc(s.id)}" data-open-to="#/exp">실행 준비</button></span></div>`).join('')}</div>` : ''}
      ${firsts.length ? `<div class="small start-first"><b>이전 차수 첫 회차 원본(견주어 볼 때)</b>${firsts.map((s, i) => `<div class="start-line"><span>${lab(s)}</span>
        <button data-open-src="${esc(s.id)}" data-open-to="#/exp" id="open-first${i ? `-${i + 1}` : ''}">실행 준비</button></div>`).join('')}</div>` : ''}
      ${examples.length ? `<details><summary class="small">다른 예시 ${examples.length}개</summary>${examples.map((s) => `<div class="row"><button class="link" data-open-src="${esc(s.id)}">${esc(s.label || s.name)}</button></div>`).join('')}</details>` : ''}</div>
    <div class="card" id="start-recent"><h3>최근 파일·실험</h3>
      ${ups.length ? ups.slice(0, 6).map((s) => `<div class="row"><button class="link" data-open-src="${esc(s.id)}">${esc(s.name || s.id)}</button><span class="small muted">${esc((s.uploaded_at || '').replace('T', ' '))}${s.errors ? ` · 오류 ${s.errors}` : ''}</span></div>`).join('') : '<div class="small muted">올린 파일이 아직 없어요</div>'}
      ${flows.length ? `<div class="small"><b>최근 첫 회차 결과</b></div>${flows.map((r) => `<div class="row small"><a href="#/result/${esc(r.run)}" data-open-run-src="${esc(r.source.id || '')}">${esc(r.conds.map((c) => c.name).slice(0, 2).join(', '))} · ${Number(r.samples).toLocaleString()}명</a><span class="muted">${esc(r.source.label || r.source.name || '')} · ${esc(r.started || '')}</span></div>`).join('')}` : ''}
      ${recentJobs.length ? `<div class="small"><b>최근 실험 결과</b></div>${recentJobs.map((j) => `<div class="row small"><a href="#/result/${esc(j.job)}" data-recent-job="${esc(j.job)}">${esc((j.conds || []).map((c) => c.name).slice(0, 2).join(', '))}${(j.conds || []).length > 2 ? ` 외 ${(j.conds || []).length - 2}개` : ''}</a><span class="muted">${esc((j.source || {}).label || '')} · ${esc(j.saved || '')}</span></div>`).join('')}` : ''}</div>
    <div class="card" id="start-open"><h3>파일 열기</h3><label class="f">엑셀 파일(.xlsx) 올리기<input type="file" id="ec-up" accept=".xlsx"></label>
      <div class="small muted">올린 파일은 이 PC의 작업 폴더에만 보관해요. 원본 파일을 바꾸지 않아요.</div>
      ${tests.length ? `<details id="start-tests"><summary class="small muted">검증 전용 파일 ${tests.length}개(일반 작업에는 쓰지 않음)</summary>${tests.map((s) => `<div class="row"><button class="link small" data-open-src="${esc(s.id)}">${esc(s.label || s.name)}</button></div>`).join('')}</details>` : ''}</div>
  </div>
  <div class="small muted">예전 실험·초안·결과는 위 「이전 자료 열기」에서 볼 수 있어요(읽기 전용).</div>`;
  $$('[data-open-src]').forEach((b) => { b.onclick = () => { if (EC.src !== b.dataset.openSrc) ecResetSource(b.dataset.openSrc, true); location.hash = b.dataset.openTo || '#/source'; }; });
  $$('[data-open-run-src]').forEach((a) => { a.addEventListener('click', () => { const s = a.dataset.openRunSrc; if (srcs.some((x) => x.id === s) && EC.src !== s) ecResetSource(s, true); }); });
  const u = $('#ec-up'); if (u) u.onchange = async (e) => {
    const f = e.target.files[0]; if (!f) return;
    if (f.size > 2_500_000) { toast('파일이 너무 커요(최대 2.5MB)'); return; }
    try {
      const d = await api('POST', '/api/roadmap/upload', { name: f.name, data: await shB64(f), parent: EC.src });
      await shSources(true);
      toast(d.ok ? '올렸어요' : `검증 오류 ${d.errors.length}건이 있어요`);
      ecResetSource(d.source.id, true); location.hash = '#/source';
    } catch (err) { toast(err.message); }
  };
}

async function shB64(file) {
  const buf = new Uint8Array(await file.arrayBuffer());
  let bin = ''; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
  return btoa(bin);
}

// 바닥 안내: 지금 고른 원본의 「데이터 안내」를 그대로 보인다(공식 자료 원본에 가상 데이터라고 쓰지 않는다)
function shNotice(page) {
  const el = $('#data-notice'); if (!el) return;
  const ov = page !== 'start' && page !== 'old' && EC.ov && EC.ov.source.id === EC.src ? EC.ov : null;
  el.textContent = page === 'start' ? '원본마다 자료 출처가 달라요. 파일을 열면 여기에 그 원본의 데이터 안내가 보여요.'
    : page === 'old' ? '이전 자료의 수치는 검토용 가상 게임 데이터예요(실제 출시 게임 수치 아님).' : ov ? (ov.notice || '이 원본에는 데이터 안내가 없어요.') : '';
}

// ------------------------------------------------------------ 라우팅
async function route() {
  const parts = shParts();
  const page = parts[0];
  if (!['enhance', 'start', 'source', 'exp', 'result', 'old'].includes(page || '')) {
    const to = shAlias(parts);
    if (to && to !== location.hash) { history.replaceState(null, '', to); return route(); }
    history.replaceState(null, '', '#/enhance'); return route();
  }
  const sub = page === 'source' ? (parts[1] || 'overview') : null;
  $$('nav.mainnav a').forEach((x) => { x.classList.toggle('on', x.dataset.main === page); if (x.dataset.main === page) x.setAttribute('aria-current', 'page'); else x.removeAttribute('aria-current'); });
  const sn = $('#subnav');
  // 47차: 생성기가 만든 자료 상태 목록이 있는 원본에만 「자료 상태」 탭을 붙인다
  const subnav = () => {
    const cur = (SH.sources || []).find((s) => s.id === EC.src);
    const tabs = SOURCE_TABS.concat(cur && cur.has_status ? [['status', '자료 상태']] : []);
    sn.innerHTML = page === 'source' ? tabs.map(([k, l]) => `<a href="#/source/${k}" data-sub="${k}" class="${k === sub ? 'on' : ''}" ${k === sub ? 'aria-current="page"' : ''}>${l}</a>`).join('') : '';
  };
  subnav();
  sn.hidden = page !== 'source';
  const gl = $('#guide'); if (gl) gl.textContent = SH_GUIDE[sub || page] || '';
  try {
    if (page !== 'start' && page !== 'old') {
      await shSources();
      if (!EC.src) EC.src = localStorage.getItem('econ41:src') || ((SH.sources.find((s) => s.representative) || SH.sources[0]) || {}).id;
      await shPolicy();
      subnav();
    }
    shStatus();
    if (page === 'enhance') await viewEnhance();
    else if (page === 'start') await shStart();
    else if (page === 'old') await viewArchive(parts.slice(1));
    else if (page === 'source' && sub === 'flow') await viewMoney(parts.slice(2));
    else if (page === 'source' && ['time', 'map', 'policy', 'status'].includes(sub)) await viewSource(sub, parts.slice(2));
    else if (page === 'source') await viewEcon(sub === 'overview' ? 'home' : sub);
    else if (page === 'exp') await viewEcon('exp');
    else if (page === 'result') await viewEcon('result', parts[1]);
  } catch (e) {
    app().innerHTML = `<div class="errbox" id="route-err"><b>${esc(e.message)}</b></div>`;
  }
  shNotice(page);
  shTitle(page, sub);
}
// 탭·방문 기록·화면 읽기 도구에서 어느 화면인지 알 수 있게 화면 이름을 제목 앞에 둔다
const SH_TITLE = { enhance: '강화 설계', start: '시작', exp: '실험', result: '결과', old: '이전 자료' };
function shTitle(page, sub) {
  const tab = sub && (SOURCE_TABS.find(([k]) => k === sub) || [null, '자료 상태'])[1];
  document.title = `${tab ? `원본 · ${tab}` : SH_TITLE[page] || ''} — 성장·보상 밸런싱 작업대`;
}
// 본문으로 건너뛰기: 주소(#/…)를 바꾸지 않고 초점만 옮긴다
window.addEventListener('DOMContentLoaded', () => { const s = $('#skip-main'); if (s) s.onclick = (e) => { e.preventDefault(); app().focus(); app().scrollIntoView(); }; });
window.addEventListener('hashchange', route);
window.addEventListener('DOMContentLoaded', route);
window.addEventListener('beforeunload', (e) => { if (Object.values(SH.dirty).some(Boolean)) { e.preventDefault(); e.returnValue = ''; } });
