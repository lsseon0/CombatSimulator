// 경제 실험 화면(45차: shell.js의 원본 · 실험 · 결과 세 메뉴 안에서 그린다). 원본 탭(개요·콘텐츠·품목·성장), 실험, 결과.
// 화면은 표시·입력만 한다. 변수 적용·실행·집계는 모두 서버(경제 실험 API, growthsim/econ.py). 결과 수치는 표본 원장에서만 계산한다.
'use strict';

const EC = { src: null, ov: null, job: null, jobState: 'idle', tab: 'table', item: null, t: null,
  sel: null, res: null, growth: null, road: null, ledger: null, cycle: 'all', mode: 'list', keys: null, axes: null,
  run: null, plan: null, poll: null, ledCond: null, ledSample: 0, ledItem: '', sinkOpen: null, dstat: null, tok: 0,
  custom: null, pollJid: null, drill: null, loadNote: null };
const EC_COLORS = ['#2f6db5', '#c2571a', '#2b8a3e', '#8f3fb3', '#b8860b', '#0f8a8a', '#a23b5a', '#5b6770'];
const EC_STATE = { idle: '미실행', running: '실행 중', done: '완료', error: '오류', cancelled: '취소됨' };
// 표시용 수: 소수 d자리까지, 네 자리부터 쉼표(자릿수를 세지 않고 읽게)
const ecN = (v, d = 2) => (v == null ? '-' : Number(Number(v).toFixed(d)).toLocaleString('ko-KR', { maximumFractionDigits: 6 }));
const ecQ = (v) => (typeof v === 'number' ? v.toLocaleString('ko-KR', { maximumFractionDigits: 6 }) : v == null ? '-' : String(v));
const ecP = (v) => (v == null ? '-' : `${(v * 100).toFixed(1)}%`);
const ecLS = (k) => `econ41:${k}:${EC.src}`;
const ecLim = (l) => (l ? ` · ${{ day: '하루', week: '주', none: '전체' }[l.period] || l.period} ${l.count}회까지` : '');
// 확률표(뽑기): 품목마다 한 번 실행의 기대 수량(확률 × 수량 × 뽑기 횟수의 합). 실행은 기대값이 아니라 실제로 뽑는다
function ecDraws(x) {
  const m = {};
  (x.draws || []).forEach((d) => d.grant.forEach((g) => { const y = m[g.item] = m[g.item] || { item: g.item, name: g.name, exp: 0 }; y.exp += d.p * g.qty * (x.rolls ?? 1); }));
  return Object.values(m);
}
const ecExp2 = (v) => (v >= 0.1 ? ecN(v, 2) : v.toFixed(4));
const EC_WHEN = { success: '매 성공', first_success: '계정 첫 성공', cycle_first_success: '회차 첫 성공', success_count_after: '조건부 1회', claim: '조건을 채우면 수령' };
const EC_GROWTH = { none: '추가 성장 없음', selected: '선택한 성장만', source: '원본의 활성 설정 사용' };
// 원본 품목 → 전리품 목록(품목 표에 아직 없는 것) → 키 순서로 이름을 찾는다
const ecIt = (k) => (EC.ov && EC.ov.items.find((i) => i.key === k)) || { key: k, name: ((EC.ov && EC.ov.loot) || []).find((l) => l.item === k)?.name || k };
// 같은 이름 품목 구분: 이름 · 종류 · 지역
const ecItLabel = (k) => { const i = ecIt(k); return `${i.name}${i.cls_name ? ` · ${i.cls_name}` : ''}${i.region_name ? ` · ${i.region_name}` : ''}`; };
const ecVal = (v) => (v == null ? '-' : typeof v === 'object' ? JSON.stringify(v) : ecQ(v));
// 42차: 원본을 바꾸면 이전 원본의 실행·진행 확인·선택 조건·표본·시각·캐시를 모두 비운다(새 원본에 섞이지 않게)
// 45차: 실험 방식(목록/조합)·조합 축·정책 판 표시도 함께 비운다(이전 원본의 축이 새 원본에 남지 않게)
function ecResetSource(id, noRoute) {
  clearTimeout(EC.poll); EC.pollJid = null; EC.tok += 1;
  Object.assign(EC, { src: id, ov: null, job: null, jobState: 'idle', res: null, growth: null, road: null, ledger: null,
    sel: null, t: null, keys: null, run: null, plan: null, custom: null, drill: null, loadNote: null, ledCond: null,
    ledSample: 0, ledItem: '', sinkOpen: null, dstat: null, cycle: 'all', axes: null, mode: 'list', item: null });
  SH.pol = null; SH.polFor = null; SH.dirty = {}; SH.saveErr = null;
  tpReset();
  localStorage.setItem('econ41:src', id);
  if (noRoute) return;
  if (/^#\/result\//.test(location.hash)) location.hash = '#/result'; else route();
}

async function viewEcon(a, b) {
  const step = a || 'home';
  // 응답이 늦게 와도 그 사이 다른 화면·단계로 옮겼으면 그리지 않는다(늦은 응답이 새 화면을 덮어쓰지 않게)
  const tok = ++EC.tok;
  const gone = () => tok !== EC.tok || !['source', 'exp', 'result'].includes(currentPage());
  if (!EC.ov || EC.ov.source.id !== EC.src) {
    app().innerHTML = '<p class="muted">원본을 읽는 중…</p>';
    let ov;
    try { ov = await api('GET', `/api/econ/overview?source=${encodeURIComponent(EC.src)}`); }
    catch (e) { if (gone()) return; EC.ov = null; app().innerHTML = `<div class="errbox" id="ec-err"><b>${esc(e.message)}</b><div class="small">위 상태 줄에서 다른 파일을 고르거나, 엑셀의 오류 칸을 고쳐 다시 올리세요.</div></div>`; return; }
    if (gone()) return;
    EC.ov = ov;
    EC.keys = null; EC.run = null; EC.plan = null;
    // 47차: 품목은 이 원본의 실제 품목에서만 고른다(이전 원본·다른 게임의 품목 키를 쓰지 않는다)
    if (!EC.item || !ov.items.some((i) => i.key === EC.item)) { EC.item = ov.default_item || null; EC.res = null; EC.ledger = null; }
  }
  // 48차: 결과 첫 화면은 「첫 회차 성장 흐름」. 진행 구간·성장 기준이 없는 원본은 경제 실험 비교를 먼저 연다(탭으로 오간다)
  if (step === 'result' || step === 'exp') await tpOverview();
  if (gone()) return;
  if (step === 'result' && (/^t-/.test(b || '') || b === 'flow' || (!b && TP.ov && TP.ov.ready))) {
    const html = await tpResult(b);
    if (gone()) return;
    app().innerHTML = `<div id="ec-body">${html}</div>`;
    tpBind();
    return;
  }
  if (b === 'econ') b = null;
  if (step === 'result') {
    const j = b || EC.job || localStorage.getItem(ecLS('job'));
    if (j && j !== EC.job) { EC.job = j; EC.res = null; EC.growth = null; EC.road = null; EC.ledger = null; EC.drill = null; }
  }
  const body = { home: ecHome, contents: ecContents, items: ecItems, growth: ecGrowth, exp: ecExp, result: ecResult }[step] || ecHome;
  const html = await body();
  if (gone()) return;
  app().innerHTML = `<div id="ec-body">${step === 'result' ? tpTabs('econ') : ''}${html}</div>`;
  ecBind(step);
  if (step === 'exp') tpBindRun();
}

// ------------------------------------------------------------ 첫 화면
function ecHome() {
  const o = EC.ov, c = o.counts;
  const vg = {}; o.vars.forEach((v) => { (vg[v.group] = vg[v.group] || []).push(v.name); });
  return `<h1>원본 개요</h1>
  <div class="grid2">
    <div class="card" id="ec-loaded"><h3>불러온 데이터</h3><div><b>${esc(o.title || o.source.label)}</b></div>
      <div class="small muted">${esc(o.source.name || '')} · ${o.source.kind === 'upload' ? '올린 파일' : '앱에 든 예시'}</div>
      ${o.notice ? `<div class="small">${esc(o.notice)}</div>` : ''}
      <div class="small">관측 목표 ${o.goals}개 — 목표가 없어도 실험은 돌아가요(목표는 관측만 해요).</div></div>
    <div class="card" id="ec-structure"><h3>경제 구조</h3><table class="ec-kv">
      <tr><th>생산 콘텐츠</th><td class="num">${c.contents}</td><th>공용 재화</th><td class="num">${c.currency}</td></tr>
      <tr><th>지역 재료</th><td class="num">${c.material}</td><th>보유품(설계도 등)</th><td class="num">${c.held}</td></tr>
      <tr><th>성장 시스템</th><td class="num">${c.systems}</td><th>성장 대상</th><td class="num">${c.targets}</td></tr>
      <tr><th>성장 단계(신규)</th><td class="num">${c.stages}</td><th>기존 성장 항목</th><td class="num">${c.existing_growth}</td></tr>
      <tr><th>전투 기능</th><td class="num">${c.combat_functions}</td><td colspan="2" class="small muted">전투 기능(액션)은 성장 시스템이 아니에요</td></tr></table></div>
    <div class="card" id="ec-changeable"><h3>바꿀 수 있는 것</h3>${Object.entries(vg).map(([g, ns]) => `<div class="small"><b>${esc(g)}</b> · ${ns.map(esc).join(', ')}</div>`).join('')}</div>
    <div class="card" id="ec-where"><h3>어디서 실행하고 비교하나요</h3>
      <div class="row"><a class="btnlink primary" href="#/exp" id="ec-go-exp">실험에서 실행</a><a class="btnlink" href="#/result" id="ec-go-result">결과 비교</a></div>
      <div class="small muted">엑셀에 실험 조건 ${o.experiments.length}개가 들어 있어요. 재화가 나오는 곳과 드는 곳, 콘텐츠별 정책은 <a href="#/source/flow">재화 흐름</a>에 있어요.</div></div>
  </div>`;
}

// 긴 목록에서 이름으로 찾기. 화면에 이미 있는 글자만 견주고(서버를 다시 부르지 않는다) 남은 개수를 바로 알린다
const ecFind = (sel, what) => `<label class="f">${esc(what)} 찾기<input type="search" data-find="${esc(sel)}" placeholder="이름 · 재화 · 단계" autocomplete="off"></label><span class="small muted" data-find-n role="status"></span>`;
function ecBindFind() {
  $$('[data-find]').forEach((el) => { const out = el.closest('.row').querySelector('[data-find-n]');
    el.oninput = () => {
      const q = el.value.trim().toLowerCase(), xs = $$(el.dataset.find); let n = 0;
      xs.forEach((x) => { const hit = !q || x.textContent.toLowerCase().includes(q); x.hidden = !hit; n += hit ? 1 : 0; });
      out.textContent = q ? (n ? `${xs.length}개 가운데 ${n}개` : '맞는 것이 없어요. 낱말을 줄여 보세요.') : '';
    }; });
}

// ------------------------------------------------------------ 1 콘텐츠
function ecContents() {
  const o = EC.ov;
  const when = EC_WHEN;
  const rows = o.contents.map((c) => `<tr><td>${esc(c.name)}</td><td>${esc(c.kind || '')}</td><td class="num">${ecN(c.minutes, 1)}</td>
    <td>${c.rewards.map((r) => `<div class="small">${esc(when[r.when] || r.when)}${r.chance < 1 ? ` · 확률 ${ecP(r.chance)}` : ''}: ${r.grant.map((g) => `${esc(g.name)} ${ecQ(g.qty)}`).join(', ')}${(r.draws || []).length ? `${r.grant.length ? ' + ' : ''}확률표(${r.rolls}번 뽑기) 평균 ${ecDraws(r).map((d) => `${esc(d.name)} ${ecExp2(d.exp)}`).join(', ')}` : ''}${ecLim(r.limit)}${r.items.length ? ` · ${r.items.map(esc).join(', ')}` : ''}</div>`).join('')}</td>
    <td>${c.open ? '처음부터' : '조건 후'}</td></tr>`).join('');
  return `<h1>콘텐츠 · 생산</h1>
  <div class="row"><label class="f">품목으로 거르기<select id="ec-cf"><option value="">전체</option>${o.items.filter((i) => i.cls !== 'item').map((i) => `<option value="${esc(i.name)}">${esc(i.name)}</option>`).join('')}</select></label>
  ${ecFind('#ec-contents tbody tr, #ec-claims tbody tr, #ec-convs tbody tr', '콘텐츠·보상·교환')}
  <span class="small muted">같은 원본의 <a href="#/source/policy">보상 정책</a> · <a href="#/source/map">지도(조회)</a></span></div>
  ${tw(`<table id="ec-contents"><thead><tr><th>콘텐츠</th><th>유형</th><th class="num">성공 분</th><th>지급(한 번 성공)</th><th>열림</th></tr></thead><tbody>${rows}</tbody></table>`)}
  ${(o.claims || []).length ? `<h2>임무 · 미션 · 달성 보상 <span class="small muted">${o.claims.length}개</span></h2>
  ${tw(`<table id="ec-claims"><thead><tr><th>이름</th><th>받는 때</th><th>받는 것</th><th>근거</th></tr></thead><tbody>${o.claims.map((c) => `<tr data-claim="${esc(c.key)}"><td>${esc(c.name)}</td><td class="small nowrap">${esc(c.every)}</td>
    <td class="small">${[...c.grant.map((x) => `${esc(x.name)} ${ecQ(x.qty)}`), ...(c.choose.length ? [`다음 중 하나: ${c.choose.map((g) => g.map((x) => `${esc(x.name)} ${ecQ(x.qty)}`).join(' + ')).join(' / ')}`] : []), ...(c.gear.length ? [`장비(${c.gear.map(esc).join(', ')})`] : [])].join(', ')}</td><td class="small">${esc(c.basis || '')}</td></tr>`).join('')}</tbody></table>`)}` : ''}
  ${(o.conversions || []).length ? `<h2>교환 · 개봉 · 분해 <span class="small muted">${o.conversions.length}개</span></h2>
  ${tw(`<table id="ec-convs"><thead><tr><th>이름</th><th>종류</th><th>넣는 것</th><th>받는 것</th><th>한도</th><th>근거</th></tr></thead><tbody>${o.conversions.map((c) => `<tr data-conv="${esc(c.key)}"><td>${esc(c.name)}</td><td>${esc(c.kind || '')}</td><td class="small">${c.inputs.map((x) => `${esc(x.name)} ${ecQ(x.qty)}`).join(' + ')}</td><td class="small">${c.outputs.map((x) => `${esc(x.name)} ${ecQ(x.qty)}`).concat(ecDraws(c).map((x) => `${esc(x.name)} 평균 ${ecExp2(x.exp)}`)).join(', ')}</td><td class="small">${esc(ecLim(c.limit).replace(' · ', '') || '없음')}</td><td class="small muted">${esc(c.basis || '')}</td></tr>`).join('')}</tbody></table>`)}` : ''}`;
}

// ------------------------------------------------------------ 2 재화·재료
function ecItems() {
  const o = EC.ov;
  const grp = {};
  o.items.forEach((i) => { (grp[i.cls_name] = grp[i.cls_name] || []).push(i); });
  return `<h1>품목 · 재화·재료</h1><div class="row">${ecFind('.ec-items tbody tr', '품목')}<span class="small muted">얼마나 나오고 드는지는 <a href="#/source/flow">재화 흐름</a>, 어디서 얻는지 경로는 <a href="#/source/map">지도(조회)</a>에서 봐요.</span></div>
  ${Object.entries(grp).map(([g, its]) => `<h2>${esc(g)} <span class="small muted">${its.length}개</span></h2>
    ${tw(`<table class="ec-items"><thead><tr><th>이름</th><th class="num" title="전투 보상 + 임무·미션·달성 보상 + 교환·개봉·분해">얻는 곳</th><th class="num" title="켜진 성장 항목 + 교환. 꺼 둔 성장은 따로 표시">쓰는 곳</th><th class="num">보유 한도</th></tr></thead><tbody>
    ${its.map((i) => `<tr data-item-name="${esc(i.name)}"><td>${esc(i.name)}</td><td class="num">${i.sources}</td><td class="num">${i.uses}${i.uses_off ? ` <span class="small muted">(꺼 둔 성장 ${i.uses_off})</span>` : ''}</td><td class="num">${ecQ(i.cap)}</td></tr>`).join('')}</tbody></table>`)}`).join('')}`;
}

// ------------------------------------------------------------ 3 성장
// 47차: 단계마다 자료 상태(공식 확인·가정 적용)와 근거를 함께 보인다(상태가 있는 원본만 칸을 더한다)
const EC_STATUS = { official: '공식 확인', assumed: '가정 적용', partial: '일부 확인', needs_input: '추가 입력 필요', no_calc: '계산 불가', out_of_scope: '적용 범위 외' };
function ecStageTable(s) {
  const st1 = s.stages.some((st) => st.status);
  return tw(`<table class="ec-stage"><thead><tr><th>단계</th><th class="num">투자 가능 분</th><th>비용</th>${st1 ? '<th>자료 상태</th><th>근거</th>' : ''}</tr></thead><tbody>
      ${s.stages.map((st) => `<tr><td>${esc(st.name || `${st.target} ${st.stage}단계`)}</td><td class="num">${st.minutes == null ? '-' : ecN(st.minutes, 0)}</td><td>${st.cost.map((c) => `${esc(c.name)} ${ecQ(c.qty)}`).join(' + ') || '<span class="muted">-</span>'}</td>${st1 ? `<td><span class="badge ${st.status === 'official' ? 'v-pass' : 'v-warn'}" data-status="${esc(st.status || '')}">${esc(EC_STATUS[st.status] || '-')}</span></td><td class="small">${esc(st.note || '')}</td>` : ''}</tr>`).join('')}</tbody></table>`);
}
function ecGrowth() {
  const o = EC.ov;
  const groups = {};
  o.existing_growth.forEach((g) => { groups[g.group] = (groups[g.group] || 0) + 1; });
  const few = o.systems.length <= 6, on = o.systems.filter((s) => s.enabled).length;
  const sys = [...o.systems].sort((a, b) => Number(b.enabled) - Number(a.enabled)).map((s) => `<details class="card ec-sys" data-sys="${esc(s.key)}" ${few ? 'open' : ''}><summary><h3>${esc(s.name)}</h3>
      <span class="badge ${s.enabled ? 'v-pass' : 'v-none'}">${s.enabled ? '사용' : '끔(소비 0)'}</span> <span class="small">단계 ${s.stages.length}개</span></summary>
      <div><span class="small muted">${esc(s.cls || '')} · ${s.scope === 'account' ? '계정' : '캐릭터마다'} · 회차 진입 때 ${s.carry === 'reset' ? '초기화' : '유지'} · 성능 효과 ${s.effects_on ? '적용' : '없음(경제만)'}</span></div>
    ${s.desc ? `<div class="small">${esc(s.desc)}</div>` : ''}
    ${s.targets.map((t) => `<div class="small">대상: <b>${esc(t.name)}</b> (${esc(t.slot || '')}) · 단계 ${t.start}→${t.max}${t.swap ? ` · ${esc(t.swap)}` : ''}</div>`).join('')}
    ${ecStageTable(s)}</details>`).join('');
  const gl = (o.goals_list || []), pl = (o.play_goals || []);
  const goalT = (xs, id, cap) => `<details id="${id}"><summary class="small">${cap} ${xs.length}개</summary>${tw(`<table><thead><tr><th>이름</th><th>설명</th></tr></thead><tbody>${xs.map((g) => `<tr><td>${esc(g.name || g.key)}</td><td class="small">${esc(g.desc || '')}</td></tr>`).join('')}</tbody></table>`)}</details>`;
  return `<h1>성장</h1>
  <div class="small muted">회차·누적 시간 순서는 <a href="#/source/time">시간표</a>에서 봐요.</div>
  <h2>목표 <span class="small muted">성장목표 ${gl.length} · 행동목표 ${pl.length} (관측만 해요)</span></h2>${goalT(gl, 'ec-goals', '성장목표')}${goalT(pl, 'ec-plays', '행동목표')}
  <h2>신규 성장 시스템 <span class="small muted">${o.counts.systems}개 · 대상 ${o.counts.targets} · 단계 ${o.counts.stages}</span></h2>${o.systems.length ? `<div class="row">${ecFind('.ec-sys', '성장')}${few ? '' : `<button data-sys-all="1">모두 펼치기</button><button data-sys-all="">모두 접기</button><span class="small muted">쓰는 성장 ${on}개를 먼저 놓았어요. 이름을 누르면 단계와 비용이 펼쳐져요.</span>`}</div>` : ''}${sys || '<p class="muted">이 원본에는 성장 시스템 표가 없어요(구버전 원본). 기존 성장만으로도 실험할 수 있어요.</p>'}
  <h2>기존 성장 <span class="small muted">${o.counts.existing_growth}개 항목</span></h2>
  <div class="row">${Object.entries(groups).map(([g, n]) => `<span class="badge v-none">${esc(g)} ${n}</span>`).join('')}</div>
  <details><summary class="small">기존 성장 항목 전체 보기</summary>${tw(`<table><thead><tr><th>이름</th><th>종류</th><th>비용</th></tr></thead><tbody>${o.existing_growth.map((g) => `<tr><td>${esc(g.name)}</td><td>${esc(g.group)}</td><td>${g.cost.map((c) => `${esc(c.name)} ${ecQ(c.qty)}`).join(' + ')}</td></tr>`).join('')}</tbody></table>`)}</details>`;
}

// ------------------------------------------------------------ 4 실험
function ecRunDefaults() {
  if (!EC.run) EC.run = clone(EC.ov.run);
  if (!EC.keys) {
    // 첫 회차 본 실행은 조건 하나가 1,000명이다. 원본이 권한 비교(없으면 기준안 하나)만 골라 두고, 나머지는 필요할 때 더한다
    const all = EC.ov.experiments.map((c) => c.key), want = (((EC.ov.run || {}).main || {}).conds || []).filter((k) => all.includes(k));
    EC.keys = TP.ov && TP.ov.chapters.length ? (want.length ? want : all.slice(0, 1)) : all;
  }
  if (!EC.custom) { try { EC.custom = JSON.parse(localStorage.getItem(ecLS('custom')) || '[]'); } catch (e) { EC.custom = []; } }
  if (!EC.axes) EC.axes = [{ name: '생산', levels: [{ name: '기준', vars: [] }] }];
  // 45차: 지도(조회 전용)에서 고른 보상 → 새 조건 한 개(값은 현재 수량에서 시작, 원본은 바꾸지 않는다)
  let pre = null; try { pre = JSON.parse(sessionStorage.getItem('ec:prefill') || 'null'); } catch (e) { pre = null; }
  sessionStorage.removeItem('ec:prefill');
  if (pre && pre.src === EC.src && pre.assume) {
    const a = (EC.ov.assumptions || []).find((x) => x.key === pre.assume && x.editable);
    if (a) {
      EC.custom.push({ key: ecNewKey(), name: `가정: ${a.name}`, base: null, growth: 'source', systems: [], vars: [{ _kind: 'assume', var: '가정값', target: a.key, item: null, stage: null, value: '높음' }] });
      EC.mode = 'list'; EC.plan = null; ecCustomSave();
      EC.loadNote = `가정 「${a.name}」(기준 ${a.base})을 바꾸는 새 조건을 만들었어요. 값을 고르고 실행 수를 확인하세요.`;
    }
  } else if (pre && pre.src === EC.src) {
    const ct = EC.ov.contents.find((c) => c.key === pre.content);
    const g = ct && ct.rewards.find((r) => r.rule === pre.rule);
    const gi = g && g.grant.find((x) => x.item === pre.item);
    if (gi) {
      EC.custom.push({ key: ecNewKey(), name: `${ct.name} ${ecIt(pre.item).name} 수량`, base: null, growth: 'source', systems: [],
        vars: [{ _kind: 'reward', var: '지급 수량', _content: ct.key, target: pre.rule, item: pre.item, stage: null, value: String(gi.qty) }] });
      EC.mode = 'list'; EC.plan = null; ecCustomSave();
      EC.loadNote = `지도에서 고른 「${ct.name} · ${ecIt(pre.item).name}」(현재 ${ecQ(gi.qty)})으로 새 조건을 만들었어요. 새 수량을 넣고 실행 수를 확인하세요.`;
    }
  }
}

function ecVarRow(v, path) {
  const vars = EC.ov.vars;
  return `<div class="row ec-var" data-path="${path}">
    <select data-k="var">${vars.map((x) => `<option ${x.name === v.var ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select>
    <input type="text" data-k="target" placeholder="대상" value="${esc(v.target || '')}" size="14">
    <input type="text" data-k="item" placeholder="품목" value="${esc(v.item || '')}" size="8">
    <input type="number" data-k="stage" placeholder="단계" value="${v.stage == null ? '' : v.stage}">
    <input type="text" data-k="value" placeholder="값" value="${esc(v.value || '')}" size="12">
    <button class="link" data-del-var="${path}">빼기</button></div>`;
}

// ---- 42차 조건 편집기: 내부 키를 입력하지 않고 콘텐츠·성장 단계를 골라 값만 바꾼다
function ecGrowthLabel(c) {
  const g = c.growth || 'source';
  if (g !== 'selected') return EC_GROWTH[g];
  const nm = (k) => (EC.ov.systems.find((s) => s.key === k) || { name: k }).name;
  return `선택: ${(c.systems || []).map(nm).join(', ') || '없음'}`;
}

function ecChangeRow(v, ci, vi) {
  const o = EC.ov, p = `${ci}.${vi}`;
  if (v._kind === 'reward') {
    const ct = o.contents.find((c) => c.key === v._content) || o.contents.find((c) => c.rewards.some((r) => r.rule === v.target));
    const opts = ct ? ct.rewards.flatMap((r) => r.grant.map((g) => ({ r, g }))) : [];
    const cur = opts.find((x) => x.r.rule === v.target && x.g.item === v.item);
    return `<div class="row ec-chg" data-chg="${p}" data-kind="reward"><span class="small">콘텐츠 보상</span>
      <select data-c="content">${o.contents.filter((c) => c.rewards.some((r) => r.grant.length)).map((c) => `<option value="${esc(c.key)}" ${ct && c.key === ct.key ? 'selected' : ''}>${esc(c.name)}${c.region_name ? ` · ${esc(c.region_name)}` : ''}</option>`).join('')}</select>
      <select data-c="grant">${opts.map((x) => `<option value="${esc(x.r.rule)}|${esc(x.g.item)}" ${cur && x === cur ? 'selected' : ''}>${esc(EC_WHEN[x.r.when] || x.r.when)} · ${esc(ecItLabel(x.g.item))} · 현재 ${ecQ(x.g.qty)}</option>`).join('')}</select>
      <label class="small">새 수량<input type="number" data-c="value" min="0" value="${esc(v.value ?? (cur ? cur.g.qty : ''))}"></label>
      <span class="small muted ec-cur">현재 ${cur ? ecQ(cur.g.qty) : '-'}</span><button class="link" data-del-chg="${p}">빼기</button></div>`;
  }
  if (v._kind === 'cost') {
    const sysL = o.systems.filter((s) => s.stages.some((x) => !x.disabled));
    const stages = sysL.flatMap((s) => s.stages.filter((x) => !x.disabled).map((x) => ({ s, x })));
    const cur = stages.find((y) => y.x.key === `${v.target}@${v.stage}`) || stages[0];
    const costs = cur ? cur.x.cost : [];
    const cc = costs.find((c) => c.item === v.item) || costs[0];
    return `<div class="row ec-chg" data-chg="${p}" data-kind="cost"><span class="small">성장 비용</span>
      <select data-c="stage">${stages.map((y) => `<option value="${esc(y.x.key)}" ${cur && y.x.key === cur.x.key ? 'selected' : ''}>${esc(y.s.name)} · ${esc(y.x.name)}</option>`).join('')}</select>
      <select data-c="item">${costs.map((c) => `<option value="${esc(c.item)}" ${cc && c.item === cc.item ? 'selected' : ''}>${esc(ecItLabel(c.item))} · 현재 ${ecQ(c.qty)}</option>`).join('')}</select>
      <label class="small">새 비용<input type="number" data-c="value" min="0" value="${esc(v.value ?? (cc ? cc.qty : ''))}"></label>
      <span class="small muted ec-cur">현재 ${cc ? ecQ(cc.qty) : '-'}</span><button class="link" data-del-chg="${p}">빼기</button></div>`;
  }
  if (v._kind === 'assume') {
    const as = (o.assumptions || []).filter((a) => a.editable);
    const a = as.find((x) => x.key === v.target) || as[0];
    const lv = ['낮음', '기준', '높음'].includes(v.value) ? v.value : '직접';
    return `<div class="row ec-chg" data-chg="${p}" data-kind="assume"><span class="small">가정값</span>
      <select data-c="assume">${as.map((x) => `<option value="${esc(x.key)}" ${x === a ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select>
      <select data-c="level">${[['낮음', a.low], ['기준', a.base], ['높음', a.high]].map(([l, y]) => `<option value="${l}" ${l === lv ? 'selected' : ''}>${l} · ${esc(String(y))}</option>`).join('')}<option value="직접" ${lv === '직접' ? 'selected' : ''}>직접 입력</option></select>
      ${lv === '직접' ? `<label class="small">새 값<input type="text" data-c="value" size="10" value="${esc(v.value ?? '')}"></label>` : ''}
      <span class="small muted ec-cur" title="${esc(a.why || '')}">기준 ${esc(String(a.base))} ${esc(a.unit || '')} · 공식 값 아님 · ${esc(a.scope || '')}</span>
      ${lv === '기준' ? '' : `<button class="link" data-reset-asm="${p}">기준값으로 되돌리기</button>`}<button class="link" data-del-chg="${p}">빼기</button></div>`;
  }
  if (v._kind === 'loot') {
    const lt = o.loot || [], cts = [...new Map(lt.map((x) => [x.content, x.content_name])).entries()];
    const ck = v.target || cts[0][0], its = lt.filter((x) => x.content === ck), l = its.find((x) => x.item === v.item) || its[0];
    const [q, pr] = String(v.value || '').split('@');
    return `<div class="row ec-chg" data-chg="${p}" data-kind="loot"><span class="small">전리품 가정</span>
      <select data-c="lcontent">${cts.map(([k, n]) => `<option value="${esc(k)}" ${k === ck ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select>
      <select data-c="litem">${its.map((x) => `<option value="${esc(x.item)}" ${x === l ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select>
      <label class="small">수량<input type="number" data-c="qty" min="1" value="${esc(q || '')}"></label>
      <label class="small">확률(0~1)<input type="number" data-c="chance" min="0" max="1" step="any" value="${esc(pr || '')}"></label>
      <span class="small muted ec-cur">${esc(l.basis || '')}</span><button class="link" data-del-chg="${p}">빼기</button></div>`;
  }
  const vars = o.vars;
  return `<div class="row ec-chg" data-chg="${p}" data-kind="raw"><span class="small">고급</span>
    <select data-c="var">${vars.map((x) => `<option ${x.name === v.var ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select>
    <input type="text" data-c="target" placeholder="대상" value="${esc(v.target || '')}" size="12">
    <input type="text" data-c="item" placeholder="품목" value="${esc(v.item || '')}" size="8">
    <input type="number" data-c="stage" placeholder="단계" value="${v.stage == null ? '' : v.stage}">
    <input type="text" data-c="value" placeholder="값" value="${esc(v.value || '')}" size="10">
    <button class="link" data-del-chg="${p}">빼기</button></div>`;
}

function ecCustomCard(c, ci) {
  const o = EC.ov;
  const ap = EC.plan && (EC.plan.applied || []).find((x) => x.key === c.key);
  return `<div class="card ec-cust" data-cust="${ci}"><div class="row"><label class="f">조건 이름<input type="text" data-cn="${ci}" value="${esc(c.name)}" size="34"></label>
      <span class="small muted">${c.base ? `엑셀 「${esc((o.experiments.find((x) => x.key === c.base) || { name: c.base }).name)}」에서 복사` : '새 조건'}</span>
      <button class="link" data-del-cust="${ci}">조건 빼기</button></div>
    <div class="row small"><label class="f">추가 성장<select data-cg="${ci}">${Object.entries(EC_GROWTH).map(([k, l]) => `<option value="${k}" ${(c.growth || 'source') === k ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
      ${(c.growth || 'source') === 'selected' ? o.systems.map((s) => `<label><input type="checkbox" data-cs="${ci}" value="${esc(s.key)}" ${(c.systems || []).includes(s.key) ? 'checked' : ''}> ${esc(s.name)}</label>`).join(' ') : ''}</div>
    ${c.vars.map((v, vi) => ecChangeRow(v, ci, vi)).join('')}
    <div class="row"><button data-add-chg="${ci}|reward">+ 콘텐츠 보상 바꾸기</button><button data-add-chg="${ci}|cost">+ 성장 비용 바꾸기</button>${(o.assumptions || []).some((a) => a.editable) ? `<button data-add-chg="${ci}|assume">+ 가정값 바꾸기</button>` : ''}${(o.loot || []).length ? `<button data-add-chg="${ci}|loot">+ 전리품 가정</button>` : ''}<button class="link" data-add-chg="${ci}|raw">+ 고급 변수</button></div>
    ${ap ? `<div class="small ec-applied" data-applied="${esc(c.key)}"><b>실행 전 확인</b> · 실제 활성 성장: ${esc((ap.active || []).map((x) => x.name).join(', ') || '없음')}
      ${(ap.changes || []).length ? `<ul>${ap.changes.map((x) => `<li>${esc(x.desc)}${x.field && x.field !== x.desc ? ` · ${esc(x.field)}` : ''}: <b class="nowrap">${esc(x.before_name || ecVal(x.before))} → ${esc(x.after_name || ecVal(x.after))}</b></li>`).join('')}</ul>` : '<div class="muted">바뀌는 값 없음</div>'}</div>` : ''}</div>`;
}

// 45차: 조건마다 바뀐 지급 행의 보상 정책 판정(실행 시점의 정책 판 · 원본과 같은 판정 함수). 판정만 보이고 수량을 맞추지 않는다.
function ecPolicyTable(pol, conds, id) {
  if (!pol || !(pol.rows || []).length) return '';
  const rows = [];
  (conds || []).forEach((c) => (pol.conds[c.key] || []).forEach((x) => {
    const m = pol.rows.find((r) => r.rule === x.rule && r.item === x.item) || {};
    const pl = (m.plans || []).map((p) => `${p.min ?? '-'}~${p.max ?? '-'}${p.forbid ? ' 금지' : ''}`).join(', ') || '-';
    const cls = x.verdict.startsWith('정상') || x.verdict === '승인된 예외' ? 'v-pass' : x.verdict === '정책 미설정' ? 'v-none' : 'v-fail';
    rows.push(`<tr data-pv="${esc(c.key)}|${esc(x.rule)}|${esc(x.item)}"><td class="ec-cname" title="${esc(c.name)}">${esc(c.name)}</td><td>${esc(m.content_name || '')} · ${esc(m.item_name || x.item)}</td>
      <td class="num">${ecQ(m.base_qty)} → <b>${ecQ(x.qty)}</b></td><td class="small">${esc(pl)}</td><td><span class="badge ${cls}" data-verdict="${esc(x.verdict)}">${esc(x.verdict)}</span></td><td class="small muted">${esc(x.why || '')}</td></tr>`);
  }));
  if (!rows.length) return '';
  return `<div class="card" id="${id}"><b>조건별 보상 정책 판정</b> <span class="small muted">정책 판 ${pol.version}${pol.state_name ? ` · ${esc(pol.state_name)}` : ''} · 원본 엑셀 지급표는 바뀌지 않아요</span>
    ${tw(`<table><thead><tr><th>조건</th><th>콘텐츠 · 품목</th><th class="num">원본 → 조건 수량</th><th>정책 범위</th><th>판정</th><th>이유</th></tr></thead><tbody>${rows.join('')}</tbody></table>`)}</div>`;
}
function ecPolicyBlock() {
  const P = EC.plan;
  return P && P.policy ? ecPolicyTable(P.policy, P.rows.map((r) => ({ key: r.key, name: r.name })), 'ec-plan-policy') : '';
}

// 45차: 엑셀 조건·조건 파일의 변수를 이름 편집 행(콘텐츠 보상·성장 비용)으로 연다. 규칙·품목 키는 그대로 두고 화면에는 이름만 보인다.
function ecTagVar(v) {
  if (v._kind) return v;
  if (v.var === '지급 수량' && v.target) {
    const ct = EC.ov.contents.find((c) => c.rewards.some((r) => r.rule === v.target && r.grant.some((g) => g.item === v.item)));
    if (ct) return { ...v, _kind: 'reward', _content: ct.key };
  }
  if (v.var === '단계 비용' && v.target && v.stage != null) {
    const st = EC.ov.systems.flatMap((x) => x.stages).find((x) => x.key === `${v.target}@${v.stage}` && x.cost.some((c) => c.item === v.item));
    if (st) return { ...v, _kind: 'cost' };
  }
  if (v.var === '가정값' && (EC.ov.assumptions || []).some((a) => a.key === v.target && a.editable)) return { ...v, _kind: 'assume' };
  if (v.var === '전리품 가정' && (EC.ov.loot || []).some((l) => l.content === v.target && l.item === v.item)) return { ...v, _kind: 'loot' };
  return v;
}

function ecCustomSave() { localStorage.setItem(ecLS('custom'), JSON.stringify(EC.custom || [])); }

function ecExp() {
  ecRunDefaults();
  const o = EC.ov, r = EC.run;
  const side = ['prod', 'cons'].filter((k) => o.experiments.some((c) => c[k]));                 // 적은 조건이 하나도 없는 칸은 자리를 차지하지 않게 뺀다
  const list = o.experiments.map((c) => `<tr><td><label class="ck"><input type="checkbox" data-exp="${esc(c.key)}" aria-label="${esc(c.name)} 고르기" ${EC.keys.includes(c.key) ? 'checked' : ''}></label></td>
    <td class="ec-cname" title="${esc(c.name)}">${esc(c.name)}</td><td class="small ec-cgrow">${esc(ecGrowthLabel(c))}</td>${side.map((k) => `<td class="small">${esc(c[k] || '')}</td>`).join('')}
    <td class="small ec-cwhat">${c.desc ? `<div>${esc(c.desc)}</div>` : ''}${c.desc && c.vars.length ? `<details><summary>바꾸는 값 ${c.vars.length}개</summary><ul>${c.said.map((x) => `<li>${esc(x)}</li>`).join('')}</ul></details>` : `<span class="muted">${esc(c.said.join('; ')) || '기준 그대로'}</span>`}</td>
    <td><button class="link" data-copy="${esc(c.key)}">복사해서 고치기</button></td></tr>`).join('');
  const axes = EC.axes.map((a, ai) => `<div class="card ec-axis"><div class="row"><label class="f">축 이름<input type="text" data-axis-name="${ai}" value="${esc(a.name)}"></label>
      <button class="link" data-del-axis="${ai}">축 빼기</button></div>
      ${a.levels.map((lv, li) => `<div class="ec-level"><div class="row"><label class="f">수준 이름<input type="text" data-level-name="${ai}.${li}" value="${esc(lv.name)}"></label>
        <button class="link" data-add-var="${ai}.${li}">+ 변수</button><button class="link" data-del-level="${ai}.${li}">수준 빼기</button></div>
        ${lv.vars.map((v, vi) => ecVarRow(v, `${ai}.${li}.${vi}`)).join('')}</div>`).join('')}
      <button data-add-level="${ai}">+ 수준</button></div>`).join('');
  const P = EC.plan;
  const plan = P ? `<div class="card" id="ec-plan"><b>${P.per_condition != null ? `조건 ${P.conditions}개 × 표본 ${P.per_condition} = 총 ${P.total.toLocaleString()}회 실행` : `조건 ${P.conditions}개 · 총 ${P.total.toLocaleString()}회 실행(조건마다 표본 수가 달라요)`}</b>${P.mixed ? ' <span class="badge v-warn" id="ec-mixed">조건마다 표본 구성·시간이 달라요(대응 비교 주의)</span>' : ''}
      <div class="small muted">기본: 플레이어 유형 ${P.cohorts.length} × 조작 순서 ${P.orders.length} × ${P.samples}명 · 시드 ${P.seed} · ${ecN(P.minutes, 0)}분. 모든 조건은 기준 원본에서 따로 만들고 같은 표본 번호는 같은 시드를 써요.</div>
      ${P.problems.length ? `<div class="errbox" id="ec-problems">${P.problems.map((p) => `<div>${esc(p.name)} · ${esc(p.desc || p.var || '')}: ${esc(p.message)}${p.cell ? ` <span class="small">(${esc(p.cell)})</span>` : ''}</div>`).join('')}</div>` : ''}
      ${(P.warnings || []).length ? `<div class="warnbox" id="ec-warnings">${P.warnings.map((w) => `<div>${esc(w.name)} · ${esc(w.message)}${w.cell ? ` <span class="small">(${esc(w.cell)})</span>` : ''}</div>`).join('')}</div>` : ''}
      ${tw(`<table id="ec-planrows"><thead><tr><th>조건</th><th>추가 성장(실제 활성)</th><th class="num">플레이 시간</th><th>표본 구성</th><th class="num">실행 수</th><th>바뀐 값(변경 전 → 후)</th></tr></thead><tbody>
        ${P.rows.map((x) => { const ap = (P.applied || []).find((a) => a.key === x.key) || {}; return `<tr data-plan="${esc(x.key)}"><td class="ec-cname" title="${esc(x.name)}">${esc(x.name)}</td>
          <td class="small">${esc((ap.active || []).map((a) => a.name).join(', ') || '없음')}</td><td class="num">${ecN(x.minutes, 0)}분</td>
          <td class="small">${x.cohorts.length}유형 × ${x.orders.length}순서 × ${x.samples}명${x.same_composition ? '' : ' <span class="badge v-warn">구성 다름</span>'}</td><td class="num">${x.runs}</td>
          <td class="small">${(ap.changes || []).map((c) => `${esc(c.desc)}: <span class="nowrap">${esc(c.before_name || ecVal(c.before))} → ${esc(c.after_name || ecVal(c.after))}</span>`).join('<br>') || '-'}</td></tr>`; }).join('')}</tbody></table>`)}</div>` : '';
  const pv = ecPolicyBlock();
  return `<h1>실험</h1>${tpRunCard()}
  <div class="tabs" role="tablist"><button data-mode="list" class="${EC.mode === 'list' ? 'on' : ''}">엑셀 실험 조건</button><button data-mode="combo" class="${EC.mode === 'combo' ? 'on' : ''}">조합 만들기</button></div>
  ${EC.mode === 'list' ? `<div class="row"><button class="link" id="ec-all">모두</button><button class="link" id="ec-none">모두 해제</button><span class="small muted">엑셀 「실험조건」·「실험변수」 표에서 읽었어요.</span></div>
    ${tw(`<table id="ec-explist"><thead><tr><th>고르기</th><th>실험 조건</th><th>추가 성장</th>${side.map((k) => `<th>${{ prod: '생산', cons: '소비' }[k]}</th>`).join('')}<th>무엇을 바꾸나</th><th>고치기</th></tr></thead><tbody>${list}</tbody></table>`)}
    <h2>내 조건 <span class="small muted">${EC.custom.length}개 · 엑셀 원본은 덮어쓰지 않아요</span></h2>
    <div class="row"><button id="ec-new-cust">+ 새 조건(기준 그대로에서)</button><button id="ec-save-cust" ${EC.custom.length ? '' : 'disabled'}>조건 파일로 저장</button>
      <label class="f">조건 파일 불러오기<input type="file" id="ec-load-cust" accept=".json,application/json"></label></div>
    ${EC.loadNote ? `<div class="warnbox" id="ec-load-note">${esc(EC.loadNote)}</div>` : ''}
    <div id="ec-custom">${EC.custom.map((c, ci) => ecCustomCard(c, ci)).join('')}</div>`
    : `<div class="small muted">축마다 수준을 정하면 모든 조합(예: 3×2×3=18)을 만들어요. 변수 이름은 원본 품목·성장 탭의 키를 대상으로 써요.</div>${axes}<button id="ec-add-axis">+ 축</button>`}
  <details class="card" id="ec-adv"><summary>실행 설정(고급)</summary><div class="row">
    <label class="f">표본(유형·순서마다)<input type="number" id="ec-samples" value="${r.samples}" min="1" max="200"></label>
    <label class="f">시드<input type="number" id="ec-seed" value="${r.seed}"></label>
    <label class="f">플레이 일수<input type="number" id="ec-days" value="${r.days ?? ''}" min="1" max="365" placeholder="비움"></label>
    <label class="f">플레이 시간(분) · 일수를 비울 때<input type="number" id="ec-minutes" value="${r.minutes}"></label>
    <label class="f">구간(분)<input type="number" id="ec-bins" value="${r.bins}"></label></div>
    <div class="row small">플레이어 유형: ${o.cohorts.map((c) => `<label><input type="checkbox" data-cohort="${esc(c.key)}" ${r.cohorts.includes(c.key) ? 'checked' : ''}> ${esc(c.name)}</label>`).join(' ')}</div>
    <div class="row small">조작 순서: ${o.orders.map((c) => `<label><input type="checkbox" data-order="${esc(c.key)}" ${r.orders.includes(c.key) ? 'checked' : ''}> ${esc(c.name)}</label>`).join(' ')}</div></details>
  ${TP.ov && TP.ov.ready ? '<h3 id="ec-run-h">경제 실험 비교로 실행 <span class="small muted">품목 흐름·원장을 조건끼리 견줘요. 챕터별 성장 시간은 위 「첫 회차 본 실행」에서 봐요.</span></h3>' : ''}
  <div class="row"><button id="ec-preview">실행 수 확인</button><button class="${TP.ov && TP.ov.ready ? '' : 'primary'}" id="ec-run">실행</button>
    <span class="badge" id="ec-state" data-state="${EC.jobState}">${EC_STATE[EC.jobState]}</span><span class="small" id="ec-progress"></span></div>
  ${plan}${pv}`;
}

const ecStrip = (c) => ({ key: c.key, name: c.name, prod: c.prod || null, cons: c.cons || null, growth: c.growth || 'source',
  systems: c.systems || [], base: c.base || null,
  vars: c.vars.map((v) => ({ var: v.var, target: v.target ?? null, item: v.item ?? null, stage: v.stage ?? null, value: v.value == null ? null : String(v.value) })) });
function ecBody() {
  const r = EC.run;
  const b = { source: EC.src, mode: EC.mode, run: { samples: r.samples, seed: r.seed, minutes: r.minutes, days: r.days ?? null, bins: r.bins, cohorts: r.cohorts, orders: r.orders } };
  if (EC.mode === 'list') {
    if (EC.custom && EC.custom.length) {
      b.conditions = EC.ov.experiments.filter((c) => EC.keys.includes(c.key)).map(ecStrip).concat(EC.custom.map(ecStrip));
    } else b.keys = EC.keys;
  } else b.axes = EC.axes;
  return b;
}

function ecReadForm() {
  const g = (id) => $(id) && Number($(id).value);
  if ($('#ec-samples')) Object.assign(EC.run, { samples: g('#ec-samples'), seed: g('#ec-seed'), minutes: g('#ec-minutes'), days: $('#ec-days') && $('#ec-days').value !== '' ? Number($('#ec-days').value) : null, bins: g('#ec-bins') });
  if ($('[data-cohort]')) EC.run.cohorts = $$('[data-cohort]').filter((x) => x.checked).map((x) => x.dataset.cohort);
  if ($('[data-order]')) EC.run.orders = $$('[data-order]').filter((x) => x.checked).map((x) => x.dataset.order);
  if ($('[data-exp]')) EC.keys = $$('[data-exp]').filter((x) => x.checked).map((x) => x.dataset.exp);
  $$('.ec-var').forEach((row) => {
    const [ai, li, vi] = row.dataset.path.split('.').map(Number);
    const v = EC.axes[ai].levels[li].vars[vi];
    row.querySelectorAll('[data-k]').forEach((el) => { const k = el.dataset.k; v[k] = el.value === '' ? null : (k === 'stage' ? Number(el.value) : el.value); });
  });
  $$('[data-axis-name]').forEach((el) => { EC.axes[Number(el.dataset.axisName)].name = el.value; });
  $$('[data-level-name]').forEach((el) => { const [ai, li] = el.dataset.levelName.split('.').map(Number); EC.axes[ai].levels[li].name = el.value; });
  ecReadCustom();
}

function ecReadCustom() {
  if (!EC.custom) return;
  $$('[data-cn]').forEach((el) => { EC.custom[Number(el.dataset.cn)].name = el.value.slice(0, 80) || EC.custom[Number(el.dataset.cn)].key; });
  $$('[data-cg]').forEach((el) => { EC.custom[Number(el.dataset.cg)].growth = el.value; });
  EC.custom.forEach((c, ci) => { if ($(`[data-cs="${ci}"]`)) c.systems = $$(`[data-cs="${ci}"]`).filter((x) => x.checked).map((x) => x.value); });
  $$('.ec-chg').forEach((row) => {
    const [ci, vi] = row.dataset.chg.split('.').map(Number);
    const v = EC.custom[ci].vars[vi];
    const g = (k) => row.querySelector(`[data-c="${k}"]`);
    if (row.dataset.kind === 'reward') {
      const [rule, item] = (g('grant').value || '|').split('|');
      Object.assign(v, { var: '지급 수량', _content: g('content').value, target: rule || null, item: item || null, stage: null, value: g('value').value === '' ? null : g('value').value });
    } else if (row.dataset.kind === 'cost') {
      const [tk, st] = (g('stage').value || '@').split('@');
      Object.assign(v, { var: '단계 비용', target: tk || null, stage: st ? Number(st) : null, item: g('item').value || null, value: g('value').value === '' ? null : g('value').value });
    } else if (row.dataset.kind === 'assume') {
      const lv = g('level').value, cur = g('value');
      Object.assign(v, { var: '가정값', target: g('assume').value, item: null, stage: null, value: lv !== '직접' ? lv : cur ? cur.value : null });
    } else if (row.dataset.kind === 'loot') {
      const q = g('qty').value, pr = g('chance').value;
      Object.assign(v, { var: '전리품 가정', target: g('lcontent').value, item: g('litem').value || null, stage: null, value: q === '' && pr === '' ? null : `${q}@${pr}` });
    } else {
      ['var', 'target', 'item', 'stage', 'value'].forEach((k) => { const el = g(k); v[k] = el.value === '' ? null : (k === 'stage' ? Number(el.value) : el.value); });
    }
  });
  ecCustomSave();
}

function ecNewKey() {
  const used = new Set([...EC.ov.experiments.map((c) => c.key), ...EC.custom.map((c) => c.key)]);
  let i = 1; while (used.has(`C${String(i).padStart(2, '0')}`)) i += 1;
  return `C${String(i).padStart(2, '0')}`;
}

function ecInvalidatePlan() {
  // 입력이 바뀌면 이전 미리보기를 바로 무효로 한다(다른 입력의 실행 수·변경 값을 보이지 않게)
  if (!EC.plan) return;
  EC.plan = null;
  const p = $('#ec-plan'); if (p) p.remove();
  const pp2 = $('#ec-plan-policy'); if (pp2) pp2.remove();
  $$('.ec-applied').forEach((x) => x.remove());
}

function ecSetState(st, extra) {
  EC.jobState = st;
  const el = $('#ec-state'); if (el) { el.textContent = EC_STATE[st]; el.dataset.state = st; el.className = `badge ${st === 'done' ? 'v-pass' : st === 'error' ? 'v-fail' : st === 'running' ? 's-running' : 'v-none'}`; }
  const p = $('#ec-progress'); if (p) p.textContent = extra || '';
}

async function ecPoll(jid) {
  clearTimeout(EC.poll);
  EC.pollJid = jid;
  const src = EC.src;
  try {
    const s = await api('GET', `/api/econ/job?id=${jid}`);
    if (EC.pollJid !== jid || EC.src !== src) return;        // 원본을 바꿨거나 다른 실행을 확인 중이면 늦은 응답은 버린다
    if (s.state === 'running') { ecSetState('running', `${s.done}/${s.total}`); EC.poll = setTimeout(() => ecPoll(jid), 700); return; }
    if (s.state === 'done') {
      ecSetState('done', '결과를 열어요'); localStorage.setItem(ecLS('job'), jid); EC.job = jid; EC.res = null; EC.growth = null; EC.road = null; EC.ledger = null;
      // 실행 화면에 남아 있을 때만 결과로 옮긴다(다른 화면으로 갔으면 결과는 「결과」에서 연다)
      if (currentPage() === 'exp') location.hash = `#/result/${jid}`;
      return;
    }
    ecSetState(s.state === 'cancelled' ? 'cancelled' : 'error', s.error || '');
  } catch (e) { if (EC.pollJid === jid && EC.src === src) ecSetState('error', e.message); }
}

// ------------------------------------------------------------ 5 결과 비교
async function ecLoadResult() {
  const q = `job=${EC.job}${EC.item ? `&item=${encodeURIComponent(EC.item)}` : ''}${EC.t ? `&t=${EC.t}` : ''}`;
  const job = EC.job, src = EC.src;
  const res = await api('GET', `/api/econ/result?${q}`);
  if (EC.job !== job || EC.src !== src) return;               // 늦은 응답이 지금 결과를 바꾸지 않게
  EC.res = res;
  EC.item = res.item;                                          // 서버가 고른 이 원본의 기본 품목
  if (EC.selJob !== job) { EC.sel = null; EC.selJob = job; }   // 47차: 다른 실행의 조건 선택을 넘기지 않는다
  if (!EC.sel) EC.sel = EC.res.rows.slice(0, Math.min(2, EC.res.rows.length)).map((r) => r.key);
  EC.sel = EC.sel.filter((k) => EC.res.names[k]);
  if (EC.sel.length === 0) EC.sel = EC.res.rows.slice(0, 2).map((r) => r.key);
}

async function ecResult() {
  if (!EC.job) return `<h1>결과 비교</h1><div class="card" id="ec-noresult"><span class="badge v-none" id="ec-state" data-state="idle">미실행</span> 아직 실행한 결과가 없어요. <a href="#/exp">실험</a>에서 실행하세요.</div>`;
  try {
    if (!EC.res || EC.res.job !== EC.job || EC.res.item !== EC.item || (EC.t && EC.res.t !== Number(EC.t))) await ecLoadResult();
  } catch (e) {
    if (e.status === 409) { ecPoll(EC.job); return `<h1>결과 비교</h1><div class="card"><span class="badge s-running" id="ec-state" data-state="running">실행 중</span> <span id="ec-progress"></span></div>`; }
    return `<h1>결과 비교</h1><div class="errbox" id="ec-err"><span class="badge v-fail" id="ec-state" data-state="error">오류</span> ${esc(e.message)}</div>`;
  }
  const R = EC.res;
  if (!R) return '<p class="muted">결과를 읽는 중…</p>';
  const other = R.source && R.source.id !== EC.src;
  const banner = `<div class="card small" id="ec-runinfo" data-cur-src="${esc(EC.src || '')}"><b>이 결과의 입력</b> · 원본 ${esc((R.source && (R.source.label || R.source.name)) || '-')}${R.source && R.source.sha ? ` <span class="muted">(${esc(R.source.sha.slice(0, 10))})</span>` : ''}
    · 시드 ${R.run.seed} · 기본 ${ecN(R.run.minutes, 0)}분 · 표본 ${R.run.samples}명/유형·순서${R.old ? ` <span class="badge v-warn" id="ec-oldcalc">${esc(R.note)}</span>` : ''}
    ${other ? `<div class="warnbox" id="ec-othersrc">지금 고른 원본과 다른 원본에서 만든 결과예요. 값은 그 원본 기준이에요.</div>` : ''}</div>`;
  const tabs = [['table', '비교표'], ['flow', '시간 흐름'], ['sink', '소비처'], ['growth', '성장 누적'], ['stall', '성장 정지·부족'], ['road', '시간 로드맵'], ['ledger', '원장']];
  let inner = '';
  if (EC.tab === 'table') inner = ecTable(R) + ecEffects(R) + ecPolicyTable(R.policy, R.conds, 'ec-res-policy');
  else if (EC.tab === 'stall') inner = await ecStallTab();
  else if (EC.tab === 'flow') inner = ecFlow(R);
  else if (EC.tab === 'sink') inner = ecSinks(R);
  else if (EC.tab === 'growth') inner = await ecGrowthTab();
  else if (EC.tab === 'road') inner = await ecRoadTab();
  else if (EC.tab === 'ledger') inner = await ecLedgerTab();
  return `<h1>결과 비교 <span class="badge v-pass" id="ec-state" data-state="done">완료</span></h1>${banner}
  <div class="row"><label class="f">품목<select id="ec-item">${R.items.map((i) => `<option value="${esc(i.key)}" ${i.key === R.item ? 'selected' : ''}>${esc(i.name)}</option>`).join('')}</select></label>
    <label class="f">관측 시각(분)<select id="ec-t">${R.times.map((t) => `<option value="${t}" ${t === R.t ? 'selected' : ''}>${ecN(t, 0)}</option>`).join('')}</select></label>
    <span class="small muted">조건 ${R.plan.conditions}개 · 조건마다 ${R.plan.per_condition}명 · ${esc(R.basis)}</span>
    <a class="small" href="/api/econ/export.csv?job=${EC.job}&kind=results&item=${encodeURIComponent(R.item)}" id="ec-csv">비교표 CSV</a>
    <a class="small" href="/api/econ/export.xlsx?job=${EC.job}&scope=view&item=${encodeURIComponent(R.item)}&t=${R.t}" id="ec-xlsx-view">현재 보기 엑셀</a>
    <a class="small" href="/api/econ/export.xlsx?job=${EC.job}&scope=all" id="ec-xlsx">전체 엑셀(모든 품목)</a></div>
  <div class="tabs" role="tablist">${tabs.map(([k, l]) => `<button data-tab="${k}" class="${EC.tab === k ? 'on' : ''}">${l}</button>`).join('')}</div>
  <div id="ec-tab">${inner}</div>`;
}

function ecTable(R) {
  const cols = R.columns;
  const fmt0 = (k, v) => (['zero_share', 'short_rate', 'short_all_rate'].includes(k) ? ecP(v) : typeof v === 'number' ? ecN(v) : esc(v ?? '-'));
  const txt = ['name', 'prod_change', 'cons_change', 'state'];
  const fmt = (k, v, r) => (r && r.ended && !txt.includes(k) && k !== 'n' ? '<span class="muted">관측 종료</span>'
    : r && r.short_na && k.startsWith('short') ? '<span class="muted ec-na">해당 없음</span>' : fmt0(k, v));
  return tw(`<table id="ec-table" data-t="${esc(R.t)}" data-item="${esc(R.item)}"><thead><tr>${cols.map((c) => `<th class="${c.key === 'name' ? '' : txt.includes(c.key) ? 'ec-ctext' : 'num'}">${esc(c.label)}</th>`).join('')}</tr></thead>
    <tbody>${R.rows.map((r) => `<tr data-cond="${esc(r.key)}" class="${r.ended ? 'ec-ended' : ''}">${cols.map((c) => `<td class="${txt.includes(c.key) || c.key.endsWith('change') ? (c.key === 'name' ? 'ec-cname' : 'ec-ctext') : 'num'}" data-col="${c.key}" ${c.key === 'name' ? `title="${esc(r.name)}"` : ''}>${fmt(c.key, r[c.key], r)}</td>`).join('')}</tr>`).join('')}</tbody></table>`)
    + `<div class="small muted">관측 시각 T = T 이하에 정산된 거래만. 조건의 종료 분보다 늦은 시각은 「관측 종료」(0이나 마지막 값으로 채우지 않음). 부족량 = 열린 다음 단계 비용을 모두 더한 뒤 잔고를 한 번만 뺀 값. 대상자 = 그 품목이 드는 다음 단계가 열린 표본, 전체 = 모든 표본(대상이 아니면 0). 소멸은 소비에 넣지 않아요. 행 순서는 조건 순서 그대로예요.</div>`;
}

function ecPick(R) {
  return `<div class="row small" id="ec-pick">비교할 조건(2개 이상): ${R.rows.map((r) => `<label><input type="checkbox" data-sel="${esc(r.key)}" ${EC.sel.includes(r.key) ? 'checked' : ''}> ${esc(r.name)}</label>`).join(' ')}</div>`;
}

function ecChart(id, title, series, unit) {
  // series: [{name, color, pts:[[x,y]], dash}] — 한 축만(이중 축 없음)
  const W = 520, H = 220, L = 58, B = 26, T = 18, Rr = 10;
  const xs = series.flatMap((s) => s.pts.map((p) => p[0])), ys = series.flatMap((s) => s.pts.map((p) => p[1])).filter((v) => v != null);
  if (!xs.length) return '';
  const x0 = 0, x1 = Math.max(...xs), y0 = Math.min(0, ...ys), y1 = Math.max(1, ...ys);
  const X = (v) => L + (v - x0) / (x1 - x0 || 1) * (W - L - Rr), Y = (v) => H - B - (v - y0) / (y1 - y0 || 1) * (H - B - T);
  const ticks = 4, grid = Array.from({ length: ticks + 1 }, (_, i) => y0 + (y1 - y0) * i / ticks);
  const ux = [...new Set(xs)].sort((a, b) => a - b), step = Math.max(1, Math.ceil(ux.length / 8));
  const xt = ux.filter((x, i) => (i % step === 0 && X(x1) - X(x) >= 44) || i === ux.length - 1);
  const dots = ux.length <= 40;                                 // 점이 많으면 표식 없이 선만(겹침 방지), 값은 표·툴팁 대신 표 보기
  const yl = (v) => { const a = Math.abs(v); return a >= 1e8 ? `${ecN(v / 1e8, 2)}억` : a >= 1e4 ? `${ecN(v / 1e4, 1)}만` : ecN(v, 1); };
  const lines = series.map((s) => `<polyline fill="none" stroke="${s.color}" stroke-width="2" ${s.dash ? 'stroke-dasharray="5 4"' : ''} points="${s.pts.filter((p) => p[1] != null).map((p) => `${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(' ')}"/>`
    + (dots ? s.pts : []).filter((p) => p[1] != null).map((p) => `<circle cx="${X(p[0]).toFixed(1)}" cy="${Y(p[1]).toFixed(1)}" r="4" fill="${s.color}" stroke="#fff" stroke-width="2"><title>${esc(s.name)} · ${ecN(p[0], 0)}분: ${ecN(p[1])}${unit || ''}</title></circle>`).join('')).join('');
  return `<figure class="ec-chart" id="${id}"><figcaption>${esc(title)}</figcaption><svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${esc(title)}">
    ${grid.map((g) => `<line x1="${L}" x2="${W - Rr}" y1="${Y(g)}" y2="${Y(g)}" stroke="#e6e9ed"/><text x="${L - 6}" y="${Y(g) + 4}" text-anchor="end" font-size="10" fill="#57606a">${yl(g)}</text>`).join('')}
    ${xt.map((x) => `<text x="${X(x)}" y="${H - 8}" text-anchor="${X(x) > W - Rr - 12 ? 'end' : 'middle'}" font-size="10" fill="#57606a">${ecN(x, 0)}</text>`).join('')}
    ${lines}</svg>
    <div class="ec-legend small">${series.map((s) => `<span><i style="background:${s.color}${s.dash ? ';opacity:.6' : ''}"></i>${esc(s.name)}</span>`).join('')}</div></figure>`;
}

function ecFlow(R) {
  const sel = EC.sel.filter((k) => R.flow[k]);
  const col = (k) => EC_COLORS[R.rows.findIndex((r) => r.key === k) % EC_COLORS.length];
  const mk = (f, suffix, dash) => sel.map((k) => ({ name: `${R.names[k]}${suffix}`, color: col(k), dash, pts: [[0, 0], ...R.flow[k].map((r) => [r.t, r[f]])] }));
  const iv = (f, suffix, dash) => sel.map((k) => ({ name: `${R.names[k]}${suffix}`, color: col(k), dash, pts: R.flow[k].map((r) => [r.t, r[f]]) }));
  return ecPick(R) + `<div class="grid2">
    ${ecChart('ec-ch-cum', `${R.item_name} · 누적 생산(실선)·누적 소비(점선)`, [...mk('cum_prod', ' 생산'), ...mk('cum_cons', ' 소비', true)])}
    ${ecChart('ec-ch-stock', `${R.item_name} · 재고(평균)`, mk('stock', ''))}
    ${ecChart('ec-ch-int', `${R.item_name} · 구간 생산(실선)·구간 소비(점선)`, [...iv('int_prod', ' 생산'), ...iv('int_cons', ' 소비', true)])}
    ${ecChart('ec-ch-net', `${R.item_name} · 구간 순증`, iv('int_net', ''))}
    ${ecChart('ec-ch-band', `${R.item_name} · 재고 p10(점선)·중앙값(실선)·p90(점선)`, [...iv('p10', ' p10', true), ...iv('median', ' 중앙값'), ...iv('p90', ' p90', true)])}
  </div>
  <details><summary class="small">표로 보기</summary>${sel.map((k) => tw(`<table class="ec-flowtab"><caption>${esc(R.names[k])}</caption><thead><tr><th class="num">분</th><th class="num">누적 생산</th><th class="num">누적 소비</th><th class="num">재고</th><th class="num">구간 생산</th><th class="num">구간 소비</th><th class="num">구간 순증</th><th class="num">p10</th><th class="num">중앙값</th><th class="num">p90</th></tr></thead><tbody>
    ${R.flow[k].map((r) => `<tr><td class="num">${ecN(r.t, 0)}</td>${['cum_prod', 'cum_cons', 'stock', 'int_prod', 'int_cons', 'int_net', 'p10', 'median', 'p90'].map((f) => `<td class="num">${ecN(r[f])}</td>`).join('')}</tr>`).join('')}</tbody></table>`)).join('')}</details>`;
}

function ecSinks(R) {
  const order = ['기존 장비 제작', '숙련', '기술 습득', '무기 강화', '스킬 레벨', '장비 옵션', '기타', '만료', '교환'];
  return `<div class="small muted">${esc(R.item_name)} 소비를 소비처별로 나눴어요(1인 평균, ${ecN(R.t, 0)}분까지). 합계 = 총 소비. 묶음을 누르면 결제 단계, 단계를 누르면 원장으로 가요.</div>`
    + R.rows.map((r) => {
      const s = R.sinks[r.key];
      const gs = [...s.groups].sort((a, b) => (order.indexOf(a.name) + 99 * (order.indexOf(a.name) < 0)) - (order.indexOf(b.name) + 99 * (order.indexOf(b.name) < 0)));
      const bar = gs.map((g, i) => `<span class="ec-seg" style="width:${(g.share || 0) * 100}%;background:${EC_COLORS[order.indexOf(g.name) >= 0 ? order.indexOf(g.name) % EC_COLORS.length : 7]}" title="${esc(g.name)} ${ecN(g.amount)}"></span>`).join('');
      return `<div class="card ec-sink" data-cond="${esc(r.key)}"><div class="row"><b>${esc(r.name)}</b><span class="small">총 소비 ${ecN(s.total)} (비교표 총 소비 ${ecN(s.cons_total)})</span></div>
        <div class="ec-bar">${bar}</div>
        ${tw(`<table><thead><tr><th>소비처</th><th class="num">양</th><th class="num">비중</th></tr></thead><tbody>${gs.map((g) => `<tr class="click" data-sink="${esc(r.key)}|${esc(g.name)}"><td>${esc(g.name)}</td><td class="num">${ecN(g.amount)}</td><td class="num">${ecP(g.share)}</td></tr>
          ${EC.sinkOpen === `${r.key}|${g.name}` ? g.stages.map((st) => `<tr class="ec-sub click" data-led="${esc(r.key)}|${esc(st.key)}"><td>　└ ${esc(st.name)}</td><td class="num">${ecN(st.amount)}</td><td class="small muted">단계 결제·원장 보기</td></tr>`).join('') : ''}`).join('')}</tbody></table>`)}</div>`;
    }).join('');
}

function ecDrill() {
  const D = EC.drill && EC.drill.data;
  if (!D) return '';
  return `<div class="card" id="ec-drill" data-inv="${esc(D.inv)}"><div class="row"><b>${esc(D.cond_name)} · ${esc(D.stage)} · ${esc(D.item_name)}</b><button class="link" id="ec-drill-close">닫기</button></div>
    <table class="ec-kv" id="ec-drill-head"><tr><th>관측 시각</th><td class="num">${ecN(D.t, 0)}분까지</td><th>표본 수</th><td class="num">${D.n}</td></tr>
      <tr><th>합계</th><td class="num">${ecN(D.total)}</td><th>1인 평균</th><td class="num" id="ec-drill-mean">${ecN(D.mean)}</td></tr>
      <tr><th>결제한 표본</th><td class="num">${D.payers}</td><td colspan="2" class="small muted">1인 평균 = 합계 ÷ 표본 수(결제하지 않은 표본 포함)</td></tr></table>
    ${tw(`<table id="ec-drill-rows"><thead><tr><th class="num">표본</th><th>플레이어 유형</th><th>조작 순서</th><th class="num">결제</th><th>결제 시각</th><th></th></tr></thead><tbody>
      ${D.rows.map((x) => `<tr><td class="num">${x.sample}</td><td>${esc(x.cohort_name)}</td><td>${esc(x.order_name)}</td><td class="num">${x.paid}</td><td class="small">${x.tx.map((t) => `${ecN(t.t, 1)}분`).join(', ') || '-'}</td>
        <td><button class="link" data-drill-led="${x.sample}">원장</button></td></tr>`).join('')}</tbody></table>`)}</div>`;
}

// 47차: 기준(첫 조건) 대비 효과 — 효과가 없으면 이유를 보인다. 자동 순위·추천은 없다
function ecEffects(R) {
  const ef = R.effects || {};
  const none = R.conds.filter((c) => ef[c.key] && ef[c.key].changed === false);
  if (!Object.keys(ef).length) return '';
  return `<div class="card small" id="ec-effects"><b>기준(${esc(R.conds[0] ? R.conds[0].name : '')}) 대비</b> · 결과가 달라진 조건 ${R.conds.filter((c) => ef[c.key] && ef[c.key].changed).length}개 · 같은 조건 ${none.length}개
    ${none.length ? `<ul>${none.map((c) => `<li data-cond="${esc(c.key)}"><b>${esc(c.name)}</b>: ${ef[c.key].why.map(esc).join(' / ')}</li>`).join('')}</ul>` : ''}
    <div class="muted">비교 = 같은 표본 번호(같은 시드)의 최종 재고·성장 단계 평균. 순위는 매기지 않아요.</div></div>`;
}

// 47차: 성장 정지·부족 — 부족은 오류가 아니라 실행 결과(정지 시작·품목·부족량·다음 단계) [H47-STALL]
async function ecStallTab() {
  if (!EC.stalls || EC.stalls.job !== EC.job) EC.stalls = await api('GET', `/api/econ/stalls?job=${EC.job}`);
  const S = EC.stalls;
  return `<div class="small muted">${esc(S.basis)}</div>` + Object.entries(S.rows).map(([cid, rows]) => `<div class="card ec-stall" data-cond="${esc(cid)}"><b>${esc(S.names[cid])}</b>
    ${rows.length ? tw(`<table><thead><tr><th>성장 대상</th><th class="num">평균 최종 단계</th><th class="num">최고</th><th class="num">다음 단계</th><th class="num">정지 시작(분, 중앙값)</th><th>상태</th><th>부족 품목 · 표본 비율 · 평균 부족량</th></tr></thead><tbody>
      ${rows.map((r) => `<tr data-target="${esc(r.target)}"><td>${esc(r.name || r.target)}</td><td class="num">${ecN(r.avg_stage)}</td><td class="num">${r.max_stage ?? '-'}</td><td class="num">${r.next_stage ?? '-'}</td><td class="num">${ecN(r.stall_since_median, 0)}</td>
        <td class="small">${Object.entries(r.status).map(([k, v]) => `${esc(k)} ${ecP(v)}`).join(' · ')}</td>
        <td class="small">${r.short.map((x) => `${esc(x.item_name)} ${ecP(x.share)} · ${ecN(x.mean_qty)}`).join('<br>') || '-'}</td></tr>`).join('')}</tbody></table>`) : '<div class="small muted">켠 신규 성장이 없어요.</div>'}</div>`).join('');
}

async function ecGrowthTab() {
  if (!EC.growth || EC.growth.t !== EC.res.t) EC.growth = await api('GET', `/api/econ/growth?job=${EC.job}&t=${EC.res.t}`);
  const G = EC.growth;
  return `<div class="small muted">${esc(G.basis)} · ${ecN(G.t, 0)}분 기준 1인 평균. 여러 캐릭터면 가장 높은 단계.</div>`
    + Object.entries(G.rows).map(([cid, rows]) => `<div class="card ec-grow" data-cond="${esc(cid)}"><b>${esc(G.names[cid])}</b>
      ${rows.length ? tw(`<table><thead><tr><th>성장 · 대상</th><th class="num">평균 열린 단계</th><th class="num">평균 투자 단계(현재)</th><th class="num">평균 결제 횟수</th><th>단계 분포</th><th>누적 비용</th><th class="num">미투자(열렸는데 안 산) 비율</th><th>부족 품목</th></tr></thead><tbody>
        ${rows.map((r) => r.ended ? `<tr><td>${esc(r.name)} · ${esc(r.target_name || r.target)}</td><td colspan="7" class="muted">관측 종료</td></tr>` : `<tr><td>${esc(r.name)} · ${esc(r.target_name || r.target)}</td><td class="num">${ecN(r.avg_opened)}</td><td class="num">${ecN(r.avg_stage)}</td><td class="num">${ecN(r.paid_count)}</td>
          <td><span class="ec-dist">${Object.entries(r.dist).map(([s, v]) => `<span title="${s}단계 ${ecP(v)}" style="width:${v * 100}%"><b>${s}</b></span>`).join('')}</span></td>
          <td class="small">${Object.entries(r.cost).map(([k, v]) => `${esc(ecIt(k).name)} ${ecN(v)}`).join(', ') || '-'}</td>
          <td class="num">${ecP(r.unpaid_share)}</td><td class="small">${Object.entries(r.short_items).map(([k, v]) => `${esc(ecIt(k).name)} ${ecP(v)}`).join(', ') || '-'}</td></tr>`).join('')}</tbody></table>`) : '<div class="small muted">이 조건에서 켠 신규 성장이 없어요(소비 0).</div>'}</div>`).join('');
}

async function ecRoadTab() {
  const cond = EC.sel[0];
  const key = `${cond}|${EC.cycle}`;
  if (!EC.road || EC.road._key !== key) { EC.road = await api('GET', `/api/econ/roadmap?job=${EC.job}&conds=${encodeURIComponent(cond)}&cycle=${EC.cycle}`); EC.road._key = key; }
  const D = EC.road, rows = D.rows[cond] || [];
  const tks = rows.length ? Object.keys(rows[0].targets || {}) : [];
  const sysNames = tks;
  const cyOpts = ['all'].concat(Array.from({ length: D.cycles }, (_, i) => String(i + 1)));
  return `<div class="row"><label class="f">조건<select id="ec-road-cond">${EC.res.rows.map((r) => `<option value="${esc(r.key)}" ${r.key === cond ? 'selected' : ''}>${esc(r.name)}</option>`).join('')}</select></label>
    <label class="f">회차<select id="ec-road-cycle">${cyOpts.map((c) => `<option value="${c}" ${String(EC.cycle) === c ? 'selected' : ''}>${c === 'all' ? '누적(전체)' : `${c}회차`}</option>`).join('')}</select></label>
    <span class="small muted">회차 진입 때 유지: ${esc(D.carry.keep_names.join(', ') || '-')} · 초기화: ${esc(D.carry.reset_names.join(', ') || '없음')}${D.carry.reset_growth_names.length ? ` · 성장 초기화: ${esc(D.carry.reset_growth_names.join(', '))}` : ''}</span></div>
  ${sysNames.length ? '' : '<div class="small muted" id="ec-road-nosys">이 조건에서 켠 신규 성장 시스템이 없어요(소비 0). 다른 조건을 고르면 성장 열이 보여요.</div>'}
  ${EC.cycle !== 'all' && rows.length ? `<div class="small" id="ec-road-nobs">${EC.cycle}회차에 들어간 표본 ${rows[0].n_obs} / ${rows[0].n}명${rows[0].n_obs ? '' : ' — 미진입'}</div>` : ''}
  ${tw(`<table id="ec-road"><thead><tr><th>구간(분)</th><th class="num">콘텐츠 진행(첫 성공 수)</th><th class="num">장비 제작</th>
    ${tks.map((k) => `<th>${esc(rows[0].targets[k].system)} · ${esc(rows[0].targets[k].name)}<div class="small muted">시간 허용 최대 · 선행 충족 비율 · 평균 실제 단계</div></th>`).join('')}
    ${D.items.map((i) => `<th>${esc(i.name)}<div class="small muted">구간 생산 · 소비 · 재고</div></th>`).join('')}</tr></thead><tbody>
    ${rows.map((r) => (r.n_obs === 0 ? `<tr class="ec-ended"><td>${ecN(r.from, 0)}~${ecN(r.to, 0)}</td><td colspan="${2 + tks.length + D.items.length}" class="muted">미진입(관측 표본 0)</td></tr>` : `<tr><td>${ecN(r.from, 0)}~${ecN(r.to, 0)}</td><td class="num">${ecN(r.contents, 1)}</td><td class="num">${ecN(r.gear)}</td>
      ${tks.map((k) => { const x = r.targets[k]; return `<td class="num">${x.open ? `${x.allowed} · ${ecP(x.met_share)} · ${ecN(x.avg)}` : '<span class="muted">닫힘</span>'}</td>`; }).join('')}
      ${D.items.map((i) => `<td class="num">${ecN(r.items[i.key].prod, 1)} · ${ecN(r.items[i.key].cons, 1)} · ${ecN(r.items[i.key].stock, 1)}</td>`).join('')}</tr>`)).join('')}</tbody></table>`)}
  <div class="small muted">회차·누적 시간 순서는 <a href="#/source/time">원본 시간표</a>에서 봐요.</div>`;
}

async function ecLedgerTab() {
  const cond = EC.ledCond || EC.sel[0];
  const q = `job=${EC.job}&cond=${encodeURIComponent(cond)}&sample=${EC.ledSample}${EC.ledItem ? `&item=${encodeURIComponent(EC.ledItem)}` : ''}`;
  if (!EC.ledger || EC.ledger._q !== q) { EC.ledger = await api('GET', `/api/econ/ledger?${q}`); EC.ledger._q = q; }
  const L = EC.ledger;
  const idn = Object.entries(L.identity).filter(([k]) => !EC.ledItem || k === EC.ledItem);
  return `${EC.drill && EC.drill.cond === cond ? ecDrill() : ''}<div class="row"><label class="f">조건<select id="ec-led-cond">${EC.res.rows.map((r) => `<option value="${esc(r.key)}" ${r.key === cond ? 'selected' : ''}>${esc(r.name)}</option>`).join('')}</select></label>
    <label class="f">표본<input type="number" id="ec-led-sample" value="${L.sample}" min="0" max="${L.samples - 1}"></label>
    <label class="f">품목<select id="ec-led-item"><option value="">전체</option>${EC.res.items.map((i) => `<option value="${esc(i.key)}" ${i.key === EC.ledItem ? 'selected' : ''}>${esc(i.name)}</option>`).join('')}</select></label>
    <span class="small muted">${esc(L.cohort_name)} · ${esc(L.order_name)} · ${L.idx + 1}번 · 거래 ${L.total_rows}행</span>
    <a class="small" href="/api/econ/export.csv?job=${EC.job}&kind=ledger&cond=${encodeURIComponent(cond)}${EC.ledItem ? `&item=${encodeURIComponent(EC.ledItem)}` : ''}" id="ec-led-csv">원장 CSV</a></div>
  <div class="card" id="ec-identity" data-ok="${L.identity_ok}"><b>${L.identity_ok === true ? '✓ 최종 재고 = 초기 보유량 + 콘텐츠 생산량 + 교환 유입 − 교환 지출 − 성장 소비 − 기타 소비 − 만료·소실 (엔진 기말과 같음)' : L.identity_ok === false ? '✕ 수지 불일치(엔진 기말과 다름)' : '기초 기록이 없는 이전 결과라 검증할 수 없어요'}</b>
    <div class="small muted">종료 ${ecN(L.end, 0)}분${L.cut ? ` · 종료 뒤에 끝나 정산하지 않은 활동: ${esc(L.cut.content)}(${ecN(L.cut.start, 1)}~${ecN(L.cut.end, 1)}분)` : ''}</div>
    ${tw(`<table><thead><tr><th>품목</th><th class="num">초기 보유량</th><th class="num">콘텐츠 생산량</th><th class="num">교환 유입</th><th class="num">교환 지출</th><th class="num">성장 소비</th><th class="num">기타 소비</th><th class="num">만료·소실</th><th class="num">실험 조정 환급</th><th class="num">계산 최종</th><th class="num">최종 재고(엔진)</th><th class="num">넘침(별도)</th></tr></thead><tbody>${idn.map(([k, v]) => `<tr class="${v.ok === false ? 'ec-bad' : ''}"><td>${esc(ecIt(k).name)}</td>${['opening', 'received', 'ex_in', 'ex_out', 'spent', 'other_out', 'expired', 'refund', 'calc_closing', 'closing', 'overflow'].map((f) => `<td class="num">${v[f] == null ? '-' : v[f]}</td>`).join('')}</tr>`).join('')}</tbody></table>`)}
    <div class="small" id="ec-audit">${(L.audit || []).length ? `<b>원장 감사 문제 ${L.audit.length}건</b>: ${L.audit.slice(0, 10).map((a) => esc(`${a.type} ${a.src || a.item || ''} ${a.detail}`)).join(' · ')}` : '원장 감사: 음수 잔고·부분 차감·중복·누락 결제 없음'}</div></div>
  ${tw(`<table id="ec-ledger"><thead><tr><th>#</th><th>묶음</th><th>캐릭터</th><th class="num">회차</th><th class="num">누적 분</th><th class="num">회차 분</th><th>콘텐츠·대상</th><th>품목</th><th>사유</th><th class="num">유입</th><th class="num">지출</th><th class="num">이전</th><th class="num">이후</th></tr></thead><tbody>
    ${L.rows.map((x) => `<tr><td>${x.seq}</td><td class="small">${esc(x.group)}</td><td class="small">${esc(x.char || '')}</td><td class="num">${x.cycle}</td><td class="num">${ecN(x.t, 1)}</td><td class="num">${ecN(x.tc, 1)}</td><td>${esc(x.source_name)}</td><td>${esc(ecIt(x.item).name)}</td><td>${esc(x.reason)}${x.sink ? ` · ${esc(x.sink)}` : ''}</td><td class="num">${x.in || ''}</td><td class="num">${x.out || ''}</td><td class="num">${x.before}</td><td class="num">${x.after}</td></tr>`).join('')}</tbody></table>`)}`;
}

// ------------------------------------------------------------ 바인딩
function ecBind(step) {
  ecBindFind();
  $$('[data-sys-all]').forEach((b) => { b.onclick = () => $$('.ec-sys').forEach((d) => { d.open = !!b.dataset.sysAll; }); });
  $$('[data-go]').forEach((a) => { a.onclick = null; });
  if (step === 'contents') {
    const f = $('#ec-cf'); if (f) f.onchange = () => { const v = f.value; $$('#ec-contents tbody tr, #ec-claims tbody tr, #ec-convs tbody tr').forEach((tr) => { tr.style.display = !v || tr.textContent.includes(v) ? '' : 'none'; }); };
  }
  if (step === 'exp') {
    const rer = () => { ecReadForm(); route(); };
    $$('[data-mode]').forEach((b) => { b.onclick = () => { ecReadForm(); EC.mode = b.dataset.mode; EC.plan = null; route(); }; });
    const all = $('#ec-all'); if (all) all.onclick = () => { EC.keys = EC.ov.experiments.map((c) => c.key); EC.plan = null; route(); };
    const none = $('#ec-none'); if (none) none.onclick = () => { EC.keys = []; EC.plan = null; route(); };
    $$('[data-exp]').forEach((x) => { x.onchange = () => { ecInvalidatePlan(); ecReadForm(); TP.ask = null; tpSize(); }; });
    $$('#ec-body input, #ec-body select').forEach((x) => { if (!x.onchange && x.id !== 'ec-load-cust') x.addEventListener('change', () => { ecInvalidatePlan(); ecReadForm(); }); });
    $$('[data-copy]').forEach((b) => { b.onclick = () => {
      ecReadForm(); const c = EC.ov.experiments.find((x) => x.key === b.dataset.copy);
      EC.custom.push({ key: ecNewKey(), name: `${c.name} (복사)`, base: c.key, prod: null, cons: null, growth: c.growth || 'source', systems: [...(c.systems || [])], vars: clone(c.vars).map((v) => { delete v._cell; delete v._row; return ecTagVar(v); }) });
      ecInvalidatePlan(); ecCustomSave(); route(); }; });
    const nc = $('#ec-new-cust'); if (nc) nc.onclick = () => { ecReadForm(); EC.custom.push({ key: ecNewKey(), name: '새 조건', base: null, growth: 'source', systems: [], vars: [] }); ecInvalidatePlan(); ecCustomSave(); route(); };
    $$('[data-del-cust]').forEach((b) => { b.onclick = () => { ecReadForm(); EC.custom.splice(Number(b.dataset.delCust), 1); ecInvalidatePlan(); ecCustomSave(); route(); }; });
    $$('[data-add-chg]').forEach((b) => { b.onclick = () => {
      ecReadForm(); const [ci, kind] = b.dataset.addChg.split('|');
      const v = kind === 'reward' ? { _kind: 'reward', var: '지급 수량', value: null } : kind === 'cost' ? { _kind: 'cost', var: '단계 비용', value: null } : kind === 'assume' ? { _kind: 'assume', var: '가정값', target: EC.ov.assumptions.find((a) => a.editable).key, item: null, stage: null, value: '높음' }
        : kind === 'loot' ? { _kind: 'loot', var: '전리품 가정', target: EC.ov.loot[0].content, item: EC.ov.loot[0].item, stage: null, value: null } : { var: EC.ov.vars[0].name, target: null, item: null, stage: null, value: null };
      EC.custom[Number(ci)].vars.push(v); ecInvalidatePlan(); ecCustomSave(); route(); }; });
    $$('[data-del-chg]').forEach((b) => { b.onclick = () => { ecReadForm(); const [ci, vi] = b.dataset.delChg.split('.').map(Number); EC.custom[ci].vars.splice(vi, 1); ecInvalidatePlan(); ecCustomSave(); route(); }; });
    // 콘텐츠·단계를 바꾸면 보상 품목·비용 품목과 현재 수량을 다시 채운다(값은 현재 수량에서 시작)
    $$('.ec-chg [data-c="content"], .ec-chg [data-c="stage"]').forEach((el) => { el.onchange = () => {
      const row = el.closest('.ec-chg'); const [ci, vi] = row.dataset.chg.split('.').map(Number); const v = EC.custom[ci].vars[vi];
      if (row.dataset.kind === 'reward') { v._content = el.value; v.target = null; v.item = null; v.value = null; }
      else { const [tk, st] = el.value.split('@'); v.target = tk; v.stage = Number(st); v.item = null; v.value = null; }
      ecInvalidatePlan(); ecCustomSave(); route(); }; });
    $$('.ec-chg [data-c="grant"], .ec-chg [data-c="item"]').forEach((el) => { el.onchange = () => {
      const row = el.closest('.ec-chg'); const [ci, vi] = row.dataset.chg.split('.').map(Number); const v = EC.custom[ci].vars[vi];
      if (row.dataset.kind === 'reward') { const [rule, item] = el.value.split('|'); v.target = rule; v.item = item; } else v.item = el.value;
      v.value = null; ecInvalidatePlan(); ecCustomSave(); route(); }; });
    $$('.ec-chg [data-c="assume"], .ec-chg [data-c="level"], .ec-chg [data-c="lcontent"], .ec-chg [data-c="litem"]').forEach((el) => { el.onchange = () => {
      const row = el.closest('.ec-chg'); const [ci, vi] = row.dataset.chg.split('.').map(Number); ecReadForm(); const v = EC.custom[ci].vars[vi];
      if (el.dataset.c === 'level' && el.value === '직접') v.value = String((EC.ov.assumptions.find((a) => a.key === v.target) || {}).base ?? '');
      if (el.dataset.c === 'lcontent') v.item = (EC.ov.loot.find((l) => l.content === v.target) || {}).item || null;
      ecInvalidatePlan(); ecCustomSave(); route(); }; });
    $$('[data-reset-asm]').forEach((b) => { b.onclick = () => { ecReadForm(); const [ci, vi] = b.dataset.resetAsm.split('.').map(Number); EC.custom[ci].vars[vi].value = '기준'; ecInvalidatePlan(); ecCustomSave(); route(); }; });
    $$('[data-cg]').forEach((el) => { el.onchange = () => { ecReadForm(); ecInvalidatePlan(); route(); }; });
    const sv = $('#ec-save-cust'); if (sv) sv.onclick = () => {
      ecReadForm();
      const doc = { format: 'econ-conditions/1', saved_at: new Date().toISOString(), source: { id: EC.ov.source.id, sha: EC.ov.source.sha, label: EC.ov.source.label || EC.ov.source.name },
        run: EC.run, keys: EC.keys, conditions: EC.custom };
      const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 1)], { type: 'application/json' }));
      a.download = `econ_conditions_${EC.ov.source.id}.json`; a.id = 'ec-save-link'; document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
    };
    const ld = $('#ec-load-cust'); if (ld) ld.onchange = async (e) => {
      const f = e.target.files[0]; if (!f) return;
      try {
        const d = JSON.parse(await f.text());
        if (d.format !== 'econ-conditions/1' || !Array.isArray(d.conditions)) throw new Error('조건 파일 형식이 아니에요');
        EC.custom = d.conditions.filter((c) => c && typeof c.key === 'string' && Array.isArray(c.vars)).map((c) => ({ ...c, vars: c.vars.map(ecTagVar) }));
        if (d.run) EC.run = Object.assign(clone(EC.ov.run), d.run);
        if (Array.isArray(d.keys)) EC.keys = d.keys.filter((k) => EC.ov.experiments.some((c) => c.key === k));
        EC.loadNote = d.source && d.source.sha && d.source.sha !== EC.ov.source.sha
          ? `저장할 때 원본(${d.source.label || d.source.id})과 지금 원본이 달라요. 조건과 실행 설정은 불러왔지만 결과는 지금 원본 기준이에요.`
          : `조건 ${EC.custom.length}개와 실행 설정을 불러왔어요(같은 원본).`;
        ecInvalidatePlan(); ecCustomSave(); route();
      } catch (err) { toast(`불러오지 못했어요: ${err.message}`); }
    };
    const aa = $('#ec-add-axis'); if (aa) aa.onclick = () => { ecReadForm(); EC.axes.push({ name: `축 ${EC.axes.length + 1}`, levels: [{ name: '수준 1', vars: [] }] }); route(); };
    $$('[data-del-axis]').forEach((b) => { b.onclick = () => { ecReadForm(); EC.axes.splice(Number(b.dataset.delAxis), 1); route(); }; });
    $$('[data-add-level]').forEach((b) => { b.onclick = () => { ecReadForm(); const a = EC.axes[Number(b.dataset.addLevel)]; a.levels.push({ name: `수준 ${a.levels.length + 1}`, vars: [] }); route(); }; });
    $$('[data-del-level]').forEach((b) => { b.onclick = () => { ecReadForm(); const [ai, li] = b.dataset.delLevel.split('.').map(Number); EC.axes[ai].levels.splice(li, 1); route(); }; });
    $$('[data-add-var]').forEach((b) => { b.onclick = () => { ecReadForm(); const [ai, li] = b.dataset.addVar.split('.').map(Number); EC.axes[ai].levels[li].vars.push({ var: EC.ov.vars[0].name, target: null, item: null, stage: null, value: null }); route(); }; });
    $$('[data-del-var]').forEach((b) => { b.onclick = () => { ecReadForm(); const [ai, li, vi] = b.dataset.delVar.split('.').map(Number); EC.axes[ai].levels[li].vars.splice(vi, 1); route(); }; });
    $('#ec-preview').onclick = async () => {
      ecReadForm();
      try { EC.plan = await api('POST', '/api/econ/plan', ecBody()); route(); } catch (e) { ecSetState('error', e.message); }
    };
    $('#ec-run').onclick = async () => {
      ecReadForm();
      const btn = $('#ec-run'); btn.disabled = true;
      try {
        EC.plan = await api('POST', '/api/econ/plan', ecBody());
        if (EC.plan.problems.length) { EC.jobState = 'error'; btn.disabled = false; await route(); ecSetState('error', `실험 조건 오류 ${EC.plan.problems.length}건 — 실행하지 않았어요`); return; }
        const s = await api('POST', '/api/econ/run', { ...ecBody(), request_key: `ec-${Date.now()}` });
        ecSetState(s.state === 'done' ? 'done' : 'running', s.state === 'done' ? '저장된 결과' : `0/${s.total}`);
        ecPoll(s.job);
      } catch (e) { ecSetState('error', e.message); btn.disabled = false; }
    };
    void rer;
  }
  if (step === 'result' && EC.res) {
    const it = $('#ec-item'); if (it) it.onchange = () => { EC.item = it.value; EC.res = null; EC.ledger = null; route(); };
    const t = $('#ec-t'); if (t) t.onchange = () => { EC.t = Number(t.value); EC.res = null; EC.growth = null; EC.drill = null; route(); };
    $$('[data-tab]').forEach((b) => { b.onclick = () => { EC.tab = b.dataset.tab; route(); }; });
    $$('[data-sel]').forEach((x) => { x.onchange = () => { EC.sel = $$('[data-sel]').filter((y) => y.checked).map((y) => y.dataset.sel); route(); }; });
    $$('[data-sink]').forEach((tr) => { tr.onclick = () => { EC.sinkOpen = EC.sinkOpen === tr.dataset.sink ? null : tr.dataset.sink; route(); }; });
    // 단계를 누르면: 그 조건·단계·품목·선택 시각까지 전 표본 결제(드릴) + 표본 원장
    $$('[data-led]').forEach((tr) => { tr.onclick = async () => {
      const [c, inv] = tr.dataset.led.split('|'); const job = EC.job, tok = EC.tok;
      try {
        const d = await api('GET', `/api/econ/sink?job=${job}&cond=${encodeURIComponent(c)}&inv=${encodeURIComponent(inv)}&item=${encodeURIComponent(EC.item || '')}&t=${EC.res.t}`);
        if (EC.job !== job || EC.tok !== tok) return;
        EC.drill = { cond: c, inv, data: d };
        const first = d.rows.find((x) => x.paid > 0);
        EC.ledCond = c; EC.ledItem = EC.item; EC.ledSample = first ? first.sample : 0; EC.tab = 'ledger'; route();
      } catch (e) { toast(e.message); } }; });
    const dc = $('#ec-drill-close'); if (dc) dc.onclick = () => { EC.drill = null; route(); };
    $$('[data-drill-led]').forEach((b) => { b.onclick = () => { EC.ledCond = EC.drill.cond; EC.ledSample = Number(b.dataset.drillLed); EC.ledItem = EC.item; EC.tab = 'ledger'; route(); }; });
    const rc = $('#ec-road-cond'); if (rc) rc.onchange = () => { EC.sel = [rc.value, ...EC.sel.filter((k) => k !== rc.value)]; route(); };
    const ry = $('#ec-road-cycle'); if (ry) ry.onchange = () => { EC.cycle = ry.value; route(); };
    const lc = $('#ec-led-cond'); if (lc) lc.onchange = () => { EC.ledCond = lc.value; route(); };
    const ls = $('#ec-led-sample'); if (ls) ls.onchange = () => { EC.ledSample = Number(ls.value) || 0; route(); };
    const li = $('#ec-led-item'); if (li) li.onchange = () => { EC.ledItem = li.value; route(); };
  }
}

// ============================================================ 48차 첫 회차 성장 흐름
// 화면은 서버(tempo · tempo_run)가 표본마다 실제 사건으로 잰 값만 그린다. 계획 시각은 기획 입력이고 실제 시각에 더하지 않는다.
const TP = { ov: null, ovFor: null, run: null, cond: null, cohort: null, order: null, ref: null, actor: '', need: 'required', axis: 'play', act: null,
  ch: null, crit: null, exp: {}, res: null, seg: null, led: null, ledItem: '', poll: null, plan: null, edits: {}, critOpen: false, note: null, lever: null, err: null };
const TP_COL = ['#2f6db5', '#c2571a', '#1a8a6e'];                  // 기준안 · 비교안 · 두 번째 비교안(조건에 색을 붙인다. 고른 순서로 바뀌지 않는다)
const tpColor = (h, key, other) => (key === h.conds[0].key ? TP_COL[0] : other != null && other !== h.conds[0].key && h.conds.findIndex((c) => c.key === key) > h.conds.findIndex((c) => c.key === other) ? TP_COL[2] : TP_COL[1]);
// 지급처·소비처 목록: 평균이 0으로 반올림되는 줄은 숨긴다(모두 그러면 첫 줄만 「0.1 미만」)
const tpFlows = (xs, n) => { const v = xs.filter((x) => Math.abs(x.mean) >= 0.05).slice(0, n); return v.length ? v.map((x) => `${esc(x.name)} ${tpN(x.mean)}`).join('<br>') : xs.length ? `${esc(xs[0].name)} 0.1 미만` : '-'; };
const TP_AX = { play: ['누적 플레이 분', '분'], len: ['구간 분(실제 진입부터)', '분'], clock: ['접속 분(대기 포함)', '분'], day: ['경과일', '일'] };
const TP_PACE = { fast: ['빠름', '◀', 'v-hold'], in: ['범위 안', '●', 'v-pass'], slow: ['지연', '▶', 'v-fail'], miss: ['미달', '✕', 'v-fail'], unobs: ['미관측', '?', 'v-none'], unset: ['기준 미설정', '–', 'v-none'] };
const TP_JUDGE = { ok: ['충족', 'v-pass'], miss: ['미달', 'v-fail'], hold: ['판정 유보', 'v-hold'] };
const tpN = (v, d = 1) => (v == null ? '-' : Number(Number(v).toFixed(d)).toLocaleString('ko-KR'));
const tpSign = (v, d = 1) => (v == null ? '-' : `${v > 0 ? '+' : ''}${tpN(v, d)}`);
const tpLS = (k) => `tempo48:${k}:${EC.src}`;

function tpReset() {
  clearTimeout(TP.poll);
  Object.assign(TP, { ov: null, ovFor: null, run: null, cond: null, cohort: null, order: null, ref: null, act: null, ch: null, crit: null, exp: {}, res: null, seg: null, led: null,
    ledItem: '', poll: null, plan: null, edits: {}, note: null, lever: null, err: null });
  stReset();
}
async function tpOverview(force) {
  if (!force && TP.ov && TP.ovFor === EC.src) return TP.ov;
  const src = EC.src;
  let ov = null;
  try { ov = await api('GET', `/api/tempo/overview?source=${encodeURIComponent(src)}`); } catch (e) { TP.err = e.message; }
  if (EC.src !== src) return null;
  TP.ov = ov; TP.ovFor = src;
  if (ov && !TP.cfg) TP.cfg = {};
  if (ov && !TP.cfg[src]) TP.cfg[src] = { samples: ov.run.samples, cohorts: [...ov.run.cohorts], seed: ov.run.seed };
  return ov;
}
const tpCfg = () => TP.cfg[EC.src];
function tpTabs(cur) {
  return `<div class="tabs" role="tablist" id="tp-tabs"><a href="#/result/flow" role="tab" class="${cur === 'flow' ? 'on' : ''}" data-rtab="flow">첫 회차 성장 흐름</a><a href="#/result/econ" role="tab" class="${cur === 'econ' ? 'on' : ''}" data-rtab="econ">경제 실험 비교</a></div>`;
}
// 분위 시간: 닿지 못하면 숫자 대신 「기간 내 미도달」, 중도 관측 손실로 달라질 수 있으면 「판정 유보」
function tpQ(t, k, unit = '') {
  if (!t || !t.n) return '<span class="na">미관측</span>';
  if (t[k] == null) return `<span class="na">기간 내 미도달</span>`;
  return `${tpN(t[k])}${unit}${t[`${k}_held`] ? ' <span class="badge v-hold">판정 유보</span>' : ''}`;
}
function tpMean(t, unit = '') {
  if (!t || t.mean == null) return '<span class="na">달성자 없음</span>';
  return `${tpN(t.mean)}${unit}<div class="small muted">${t.full ? `전체 평균 ${tpN(t.n, 0)}명` : `달성자 평균 ${tpN(t.achieved, 0)}/${tpN(t.n, 0)}`}</div>`;
}
const tpPace = (k) => { const [n, s, c] = TP_PACE[k] || TP_PACE.unset; return `<span class="badge ${c}" data-pace="${k}">${s} ${n}</span>`; };
const tpVal = (c, v) => (v === 'none' || v == null ? '미보유' : v === 'gone' ? '상위로 교체' : c.unit === '단계' ? `+${tpN(v)}` : c.unit === '보유' || c.unit === '충족' ? (v >= 1 ? c.unit : '아직') : `${tpN(v)}${c.unit || ''}`);
function tpCause(w, causes) {
  if (!w || !w.top.length) return '<span class="muted">-</span>';
  const t = w.top[0];
  return `${esc(t.text)}<div class="small muted">${esc(causes[t.code])} · 미달 ${tpN(w.late, 0)}명 중 ${tpN(t.n, 0)}명</div>`;
}
const tpScroll = (h) => `<div class="tw tp-scroll">${h}</div>`;
const tpTip = (s) => `data-tip="${esc(s)}"`;
function tpTicks(max, n = 7) {
  const raw = (max || 1) / n, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((k) => k >= raw) || raw;
  const st = Math.max(step, max <= 12 ? 1 : 0); const out = []; for (let x = 0; x <= max + 1e-9; x += st) out.push(Math.round(x * 100) / 100);
  return out;
}

// ------------------------------------------------------------ 실행 카드(실험 메뉴) · 기준표
function tpRunCard() {
  const o = TP.ov;
  if (!o) return '';
  if (!o.chapters.length) return `<details class="card" id="tp-run"><summary>첫 회차 성장 템포(몬테카를로) · 이 원본에는 진행 구간이 아직 없어요</summary>${tpMissing(o)}</details>`;
  const c = tpCfg(), P = TP.plan;
  const n = EC.keys.length + (EC.custom || []).length;
  return `<div class="card" id="tp-run"><h3>첫 회차 본 실행 <span class="small muted">같은 표본이 시작부터 첫 회차 끝까지 이어서 플레이해요</span></h3>
    <div class="row"><label class="f">표본(조건·유형마다)<input type="number" id="tp-samples" min="1" max="${o.limits.samples}" step="100" value="${c.samples}"></label>
      <label class="f">시드<input type="number" id="tp-seed" value="${c.seed}"></label>
      <span class="small">플레이 유형: ${o.cohorts.map((x) => `<label><input type="checkbox" data-tp-cohort="${esc(x.key)}" ${c.cohorts.includes(x.key) ? 'checked' : ''}> ${esc(x.name)}</label>`).join(' ')}</span></div>
    <div class="small muted">실험 조건은 아래 목록에서 고른 <span id="tp-ncond">${n}</span>개를 그대로 써요. 첫 번째가 기준안이고, 모든 조건이 같은 표본 번호·시드를 써요. ${c.samples < o.limits.main ? `<b class="bad">${o.limits.main.toLocaleString()}명 미만은 「미리보기」로 표시해요.</b>` : ''}</div>
    <div id="tp-size" role="status"></div>
    <div class="row"><button id="tp-plan">실행 수 확인</button><button class="primary" id="tp-go">첫 회차 실행</button><button id="tp-cancel" hidden>취소</button>
      <span class="badge v-none" id="tp-state" data-state="idle">미실행</span><span class="small" id="tp-progress"></span></div>
    <div class="ec-bar tp-prog" id="tp-bar" hidden><span class="ec-seg" style="width:0;background:${TP_COL[0]}"></span></div>
    ${P ? `<div class="small" id="tp-planbox"><b>조건·유형 ${P.cells}칸 × ${tpN(P.samples, 0)}명 = ${tpN(P.total, 0)}명</b> · 저장된 표본 ${tpN(P.stored, 0)}명은 다시 쓰고 ${tpN(P.todo, 0)}명을 새로 실행해요${P.batches > 1 ? ` · ${tpN(P.batch_max, 0)}회씩 ${P.batches}묶음으로 나눠 이어서 돌려요` : ''}.
      ${P.conds.map((x) => `<div>${esc(x.name)}: ${x.changes.length ? x.changes.map((y) => `${esc(y.desc)} ${esc(y.before_name || ecVal(y.before))} → ${esc(y.after_name || ecVal(y.after))}${JSON.stringify(y.before) === JSON.stringify(y.after) ? ' <b class="bad">수량 차이 없음(반올림 뒤 같은 값)</b>' : ''}`).join(', ') : '바꾼 값 없음'}${x.no_change ? ' <b class="bad">기준안과 완전히 같은 조건이에요</b>' : ''}</div>`).join('')}</div>` : ''}
    <details id="tp-crit" ${TP.critOpen ? 'open' : ''}><summary>성장 기준표 · 챕터 ${o.chapters.length}개 · 목표 ${o.criteria.length}개 (보기·고치기)</summary>${tpCriteria(o)}</details></div>`;
}
function tpMissing(o) {
  return `<div id="tp-missing"><div class="small">결과를 견줄 기준이 없어요. 아래 엑셀 칸을 채워 다시 올리면 바로 실행할 수 있어요.</div>
    ${o.missing.map((m) => `<div class="warnbox"><b>${esc(m.sheet)}</b> · ${esc(m.cols)}<div class="small">${esc(m.text)}</div></div>`).join('')}
    <div class="small muted">첫 회차 전체가 들어 있는 예시는 시작 화면의 「첫 회차 성장 템포」에서 열 수 있어요.</div></div>`;
}
const EC_FIELD = { plan: '목표 분', win_from: '허용 시작 분', win_to: '허용 끝 분', value: '기준 성장치', rate: '목표 달성률', p90_max: '허용 P90', p95_max: '허용 P95' };
function tpCriteria(o) {
  const inp = (t, x, f, v, attr = '', lab = '') => { const k = `${t}|${x.key}|${f}`, cur = k in TP.edits ? TP.edits[k] : v; return `<input type="number" class="tp-ed ${k in TP.edits ? 'chg' : ''}" data-ed="${esc(k)}" value="${cur ?? ''}" placeholder="미설정" aria-label="${esc(`${x.name} ${lab || EC_FIELD[f] || f}`)}" ${attr}>`; };
  const n = Object.keys(TP.edits).length;
  return `<div class="small muted">기준은 평가에만 써요. 기준을 고쳐도 플레이어 행동과 재화 흐름은 바뀌지 않아요.${o.separate ? '' : ' <b class="bad">이 원본은 행동 목표가 따로 없어 기준이 행동에도 쓰여요.</b>'} 저장하면 엑셀 칸만 고친 새 원본이 생기고 지금 원본은 그대로 남아요.</div>
    ${tw(`<table id="tp-crit-ch"><thead><tr><th>ACT</th><th>챕터</th><th>종료 이벤트</th><th>계획 누적 분</th><th>허용 시작 분</th><th>허용 끝 분</th><th>엑셀 칸</th></tr></thead><tbody>${o.chapters.map((c) => `<tr><td class="nowrap">${c.act ?? '-'} · ${esc(c.act_name || '')}</td><td>${esc(c.name)}</td><td class="small">${esc(c.exit_name || '')}</td><td>${inp('chapters', c, 'plan', c.plan)}</td><td>${inp('chapters', c, 'win_from', c.win_from)}</td><td>${inp('chapters', c, 'win_to', c.win_to)}</td><td class="small muted nowrap">${esc(c.cell || '')}</td></tr>`).join('')}</tbody></table>`)}
    ${tw(`<table id="tp-crit-goals"><thead><tr><th>챕터</th><th>목표</th><th>필수·선택</th><th>기준 성장치</th><th>목표 분</th><th>목표 달성률</th><th>허용 P90</th><th>허용 P95</th><th>엑셀 칸</th></tr></thead><tbody>${o.criteria.map((c) => { const k = `criteria|${c.key}|need`, nd = TP.edits[k] || c.need; return `<tr><td class="small">${esc((o.chapters[c.ch] || {}).name || '-')}</td><td>${esc(c.name)} <span class="small muted">${esc(c.unit || '')}${o.actors.length > 1 ? ` · ${esc(c.scope === 'account' ? '계정' : (o.actors.find((a) => a.key === c.actor) || {}).name || '-')}` : ''}</span></td>
      <td><select class="tp-ed ${k in TP.edits ? 'chg' : ''}" data-ed="${esc(k)}" aria-label="${esc(c.name)} 필수·선택"><option value="required" ${nd === 'required' ? 'selected' : ''}>필수</option><option value="optional" ${nd === 'optional' ? 'selected' : ''}>선택</option></select></td>
      <td>${inp('criteria', c, 'value', c.value)}</td><td>${inp('criteria', c, 'plan', c.plan)}</td><td>${inp('criteria', c, 'rate', c.rate, 'step="0.05" min="0" max="1"')}</td><td>${inp('criteria', c, 'p90_max', c.p90_max)}</td><td>${inp('criteria', c, 'p95_max', c.p95_max)}</td><td class="small muted nowrap">${esc(c.cell || '')}</td></tr>`; }).join('')}</tbody></table>`)}
    <div class="row"><button class="primary" id="tp-crit-save" ${n ? '' : 'disabled'}>새 원본으로 저장${n ? `(${n}칸)` : ''}</button><button id="tp-crit-reset" ${n ? '' : 'disabled'}>고친 값 되돌리기</button>
      <a class="small" id="tp-crit-xlsx" href="/api/roadmap/file/${encodeURIComponent(EC.src)}.xlsx">이 원본 엑셀 받기</a><span class="small bad" id="tp-crit-err"></span></div>`;
}
// 지금 고른 만큼의 실행 규모(조건 × 유형 × 표본). 아무것도 고르지 않았으면 누를 수 없고 이유를 적는다
function tpSize() {
  const el = $('#tp-size'); if (!el || !TP.ov) return null;
  const c = tpReadRun(), n = EC.keys.length + (EC.custom || []).length, k = c.cohorts.length, total = n * k * (c.samples || 0), go = $('#tp-go'), big = total > TP.ov.limits.main * 10;
  const why = !n ? '아래 목록에서 실험 조건을 하나 이상 고르세요.' : !k ? '플레이 유형을 하나 이상 고르세요.' : !(c.samples > 0) ? '표본 수를 1 이상으로 넣으세요.' : '';
  if ($('#tp-ncond')) $('#tp-ncond').textContent = n;
  if (go) go.disabled = !!why;
  if (why) TP.ask = null;
  el.innerHTML = why ? `<span class="bad">${why}</span>` : TP.ask === total ? `<div class="warnbox" id="tp-ask"><b>${tpN(total, 0)}명을 실행할까요?</b> 조건 ${n}개 × 유형 ${k}개 × ${tpN(c.samples, 0)}명이라 오래 걸려요. 저장된 표본은 다시 쓰고, 도중에 취소해도 끝난 묶음은 남아요.
      <div class="row"><button class="primary" id="tp-ask-go">${tpN(total, 0)}명 실행</button><button id="tp-ask-no">조건 다시 고르기</button></div></div>`
    : `<b>조건 ${n}개 × 유형 ${k}개 × ${tpN(c.samples, 0)}명 = ${tpN(total, 0)}명</b>${big ? ' <span class="small muted">많아서 실행 전에 한 번 더 물어요</span>' : ''}`;
  const yes = $('#tp-ask-go'), no = $('#tp-ask-no');
  if (yes) { yes.onclick = () => { TP.ask = null; tpGo(); }; yes.focus(); }
  if (no) no.onclick = () => { TP.ask = null; tpSize(); const x = $('#ec-explist'); if (x) x.scrollIntoView({ block: 'start' }); };
  return { total, big, why };
}
async function tpGo() {
  ecReadForm(); const b = $('#tp-go'); b.disabled = true;
  try { await tpStart(tpBody()); } catch (e) { tpState({ state: 'error', state_name: '오류', error: e.message }); }
  tpSize();
}
function tpReadRun() {
  const c = tpCfg();
  if ($('#tp-samples')) { c.samples = Number($('#tp-samples').value); c.seed = Number($('#tp-seed').value); c.cohorts = $$('[data-tp-cohort]').filter((x) => x.checked).map((x) => x.dataset.tpCohort); }
  return c;
}
function tpBody() {
  const c = tpReadRun();
  return { source: EC.src, keys: EC.keys, conditions: (EC.custom || []).map(ecStrip), cohorts: c.cohorts, samples: c.samples, seed: c.seed };
}
function tpState(s) {
  const el = $('#tp-state'); if (!el) return;
  el.textContent = s.state_name; el.dataset.state = s.state; el.className = `badge ${{ done: 'v-pass', error: 'v-fail', running: 's-running', queued: 's-queued' }[s.state] || 'v-none'}`;
  const run = s.state === 'running' || s.state === 'queued';
  const left = run && s.seconds && s.done > (s.reused || 0) ? Math.round((s.total - s.done) * s.seconds / Math.max(1, s.done - (s.reused || 0)) / 60) : null;
  const p = $('#tp-progress'); if (p) p.textContent = run ? `${tpN(s.done, 0)}/${tpN(s.total, 0)}명${s.reused ? `(저장분 ${tpN(s.reused, 0)})` : ''}${left != null ? ` · 약 ${Math.max(1, left)}분 남음` : ''}` : s.error || '';
  const b = $('#tp-bar'); if (b) { b.hidden = !run; b.firstElementChild.style.width = `${s.total ? (s.done || 0) / s.total * 100 : 0}%`; }
  const x = $('#tp-cancel'); if (x) x.hidden = !run;
}
async function tpPoll(rid) {
  clearTimeout(TP.poll);
  const src = EC.src;
  try {
    const s = await api('GET', `/api/tempo/job?run=${rid}`);
    if (EC.src !== src || TP.run !== rid) return;
    tpState(s);
    if (s.state === 'running' || s.state === 'queued') { TP.poll = setTimeout(() => tpPoll(rid), 1200); return; }
    if (s.state === 'done') {
      localStorage.setItem(tpLS('run'), rid); TP.res = null; TP.seg = null; TP.ov = null;
      if (currentPage() === 'exp' || currentPage() === 'result') { if (location.hash === `#/result/${rid}`) route(); else location.hash = `#/result/${rid}`; }
    }
  } catch (e) { if (TP.run === rid) tpState({ state: 'error', state_name: '오류', error: e.message }); }
}
async function tpStart(body, after) {
  const s = await api('POST', '/api/tempo/run', { ...body, request_key: `tp-${Date.now()}` });
  if (after) after(s);
  TP.run = s.run; TP.res = null; TP.seg = null; TP.led = null;
  tpState(s); tpPoll(s.run);
  return s;
}
function tpBindRun() {
  const o = TP.ov; if (!o || !$('#tp-run')) return;
  const d = $('#tp-crit'); if (d) d.ontoggle = () => { TP.critOpen = d.open; };
  const pl = $('#tp-plan'); if (pl) {
    $$('#tp-samples, #tp-seed, [data-tp-cohort]').forEach((x) => { x.addEventListener('change', () => { tpReadRun(); TP.plan = null; const b = $('#tp-planbox'); if (b) b.remove(); TP.ask = null; tpSize(); }); });
    pl.onclick = async () => { ecReadForm(); try { TP.plan = await api('POST', '/api/tempo/plan', tpBody()); route(); } catch (e) { tpState({ state: 'error', state_name: '오류', error: e.message }); } };
    $('#tp-go').onclick = () => { ecReadForm(); const z = tpSize(); if (z && z.big) { TP.ask = z.total; tpSize(); } else tpGo(); };
    TP.ask = null; tpSize();
    tpBindCancel();
    const live = (o.runs || []).find((r) => r.same_source && (r.state === 'running' || r.state === 'queued'));
    if (live) { TP.run = live.run; tpPoll(live.run); }
  }
  tpBindCrit();
}
function tpBindCancel() {
  const x = $('#tp-cancel'); if (x) x.onclick = async () => { try { tpState(await api('POST', '/api/tempo/cancel', { run: TP.run })); } catch (e) { toast(e.message); } };
}
function tpBindCrit() {
  $$('[data-ed]').forEach((el) => { el.addEventListener('change', () => {
    const [t, k, f] = el.dataset.ed.split('|'), row = TP.ov[t].find((x) => x.key === k);
    const v = el.tagName === 'SELECT' ? el.value : el.value === '' ? null : Number(el.value);
    if (v === (row[f] ?? null)) delete TP.edits[el.dataset.ed]; else TP.edits[el.dataset.ed] = v;
    el.classList.toggle('chg', el.dataset.ed in TP.edits);
    const n = Object.keys(TP.edits).length; const s = $('#tp-crit-save'), r = $('#tp-crit-reset');
    s.disabled = r.disabled = !n; s.textContent = `새 원본으로 저장${n ? `(${n}칸)` : ''}`; shSetDirty('성장 기준', n > 0);
  }); });
  const r = $('#tp-crit-reset'); if (r) r.onclick = () => { TP.edits = {}; shSetDirty('성장 기준', false); TP.critOpen = true; route(); };
  const s = $('#tp-crit-save'); if (s) s.onclick = async () => {
    s.disabled = true;
    const like = (TP.ov.runs || []).find((x) => x.same_source && x.state === 'done');
    const edits = Object.entries(TP.edits).map(([k, value]) => { const [table, key, field] = k.split('|'); return { table, key, field, value }; });
    let d;
    try { d = await api('POST', '/api/tempo/criteria', { source: EC.src, sha: TP.ov.source.sha, edits }); }
    catch (e) { $('#tp-crit-err').textContent = `저장하지 않았어요: ${e.message}`; s.disabled = false; shSetDirty('성장 기준', true); return; }   // 저장 실패면 실행 요청을 보내지 않는다
    TP.edits = {};
    await shSources(true);
    ecResetSource(d.source.id, true);
    TP.note = `기준 ${d.changed.length}칸을 고친 새 원본을 만들었어요. ${d.note}.`;
    if (like && d.same_behaviour) {
      try { const j = await api('POST', '/api/tempo/run', { source: d.source.id, like: like.run, request_key: `tp-${Date.now()}` }); TP.run = j.run; location.hash = `#/result/${j.run}`; return; }
      catch (e) { toast(e.message); }
    }
    TP.critOpen = true; if (currentPage() === 'exp') route(); else location.hash = '#/exp';
  };
}

// ------------------------------------------------------------ 결과 첫 화면
async function tpLoad() {
  const q = `run=${TP.run}&cond=${encodeURIComponent(TP.cond || '')}&cohort=${encodeURIComponent(TP.cohort || '')}&order=${encodeURIComponent(TP.order || '')}&ref=${encodeURIComponent(TP.ref || '')}`;
  const run = TP.run, src = EC.src;
  const r = await api('GET', `/api/tempo/result?${q}`);
  if (TP.run !== run || EC.src !== src) return;
  TP.res = r; TP.cond = r.cond; TP.cohort = r.cohort; TP.order = r.order; TP.ref = r.ref || null;
}
async function tpLoadSeg() {
  if (!TP.ch) { TP.seg = null; return; }
  const key = [TP.run, TP.ch, TP.cond, TP.cohort, TP.order, TP.ref || ''].join('|');
  if (TP.seg && TP.seg._key === key) return;
  const s = await api('GET', `/api/tempo/segment?run=${TP.run}&ch=${encodeURIComponent(TP.ch)}&cond=${encodeURIComponent(TP.cond)}&cohort=${encodeURIComponent(TP.cohort)}&order=${encodeURIComponent(TP.order)}&ref=${encodeURIComponent(TP.ref || '')}`);
  s._key = key; TP.seg = s;
  if (!s.criteria.some((c) => c.key === TP.crit)) TP.crit = (s.criteria.find((c) => c.why) || s.criteria.find((c) => c.need === 'required') || s.criteria[0] || {}).key || null;
}
async function tpResult(b) {
  const o = TP.ov;
  const head = (inner) => `${tpTabs('flow')}<h1>첫 회차 성장 흐름</h1>${TP.note ? `<div class="okbox" id="tp-note">${esc(TP.note)}</div>` : ''}${inner}`;
  if (!o) return head(`<div class="errbox">${esc(TP.err || '원본을 읽지 못했어요')}</div>`);
  if (/^t-/.test(b || '')) { if (TP.run !== b) { Object.assign(TP, { run: b, res: null, seg: null, led: null, cond: null, ref: null, cohort: null, order: null }); } }
  else if (!TP.run || !(o.runs || []).some((r) => r.run === TP.run && r.same_source)) {
    const mine = (o.runs || []).filter((r) => r.same_source);
    const pick = mine.find((r) => r.run === localStorage.getItem(tpLS('run')) && r.state === 'done') || mine.find((r) => r.state === 'done' && r.main) || mine.find((r) => r.state === 'done') || mine.find((r) => ['running', 'queued'].includes(r.state));
    TP.run = pick ? pick.run : null; TP.res = null; TP.seg = null;
  }
  if (!o.ready && !TP.run) return head(tpMissing(o));
  if (!TP.run) return head(`<div class="card" id="tp-none"><span class="badge v-none">미실행</span> 이 원본으로 실행한 첫 회차 결과가 아직 없어요. <a href="#/exp" class="btnlink primary">실험에서 실행하기</a></div>${tpPlanTable(o)}`);
  try { if (!TP.res || TP.res.head.run !== TP.run) await tpLoad(); if (TP.res) { await tpLoadSeg(); await stLoad(); } } catch (e) {
    if (e.status === 409) return head(tpWaiting());
    return head(`<div class="errbox" id="tp-err">${esc(e.message)}</div>`);
  }
  const R = TP.res;
  if (!R) return head('<p class="muted">결과를 읽는 중…</p>');
  return head(`${tpFilters(R, o)}${tpInfo(R)}${tpLead(R)}${tpJump(R)}${stTable(R)}
    <div class="card" id="tp-flow">${tpFlowChart(R)}</div>${R.ref ? tpDelta(R) : ''}
    ${tpTable(R)}${TP.seg ? tpSegment(R) : `<div class="small muted" id="tp-hint">챕터 막대나 표의 챕터 이름을 누르면 필요한 재료와 막힌 이유를 볼 수 있어요.</div>`}${tpGrowth(R)}${stMore(R)}`);
}
// 화면 안 이동: 결과가 길어서 보고 싶은 표로 바로 간다(주소는 바꾸지 않는다)
const TP_JUMP = [['#st-card', '성장 순서표'], ['#tp-flow', '챕터 흐름'], ['#tp-delta', '조건 차이'], ['#tp-table-h', '성장 기준과 실제'], ['#tp-seg', '챕터 상세'], ['#tp-growth', '끊기는 구간'], ['#st-gates', '입장 능력치'], ['#st-evidence', '규칙 근거'], ['#st-play', '플레이해 볼 구간']];
const tpJump = () => '<nav class="jump" id="tp-jump" aria-label="이 화면 안에서 이동"></nav>';
function tpBindJump() {
  const el = $('#tp-jump'); if (!el) return;
  el.innerHTML = TP_JUMP.filter(([s]) => $(s)).map(([s, n]) => `<button class="link" data-jump="${s}">${n}</button>`).join('');
  $$('[data-jump]').forEach((b) => { b.onclick = () => { const x = $(b.dataset.jump); if (x.tagName === 'DETAILS') x.open = true; x.scrollIntoView({ block: 'start' }); x.setAttribute('tabindex', '-1'); x.focus({ preventScroll: true }); }; });
}
function tpWaiting() {
  return `<div class="card"><b>실행이 아직 끝나지 않았어요</b><div class="row"><button id="tp-cancel">취소</button><span class="badge s-running" id="tp-state" data-state="running">실행 중</span><span class="small" id="tp-progress"></span></div>
    <div class="ec-bar tp-prog" id="tp-bar"><span class="ec-seg" style="width:0;background:${TP_COL[0]}"></span></div></div>`;
}
function tpPlanTable(o) {
  return `<h2>계획(기획 입력)</h2>${tw(`<table><thead><tr><th>ACT</th><th>챕터</th><th>종료 이벤트</th><th class="num">계획 누적 분</th><th class="num">허용 시간대</th></tr></thead><tbody>${o.chapters.map((c) => `<tr><td>${c.act ?? '-'} · ${esc(c.act_name || '')}</td><td>${esc(c.name)}</td><td>${esc(c.exit_name || '')}</td><td class="num">${tpN(c.plan, 0)}</td><td class="num">${tpN(c.win_from, 0)}~${tpN(c.win_to, 0)}</td></tr>`).join('')}</tbody></table>`)}`;
}
function tpFilters(R, o) {
  const h = R.head, opt = (xs, cur) => xs.map((x) => `<option value="${esc(x.key)}" ${x.key === cur ? 'selected' : ''}>${esc(x.name)}</option>`).join('');
  const runs = (o.runs || []).filter((r) => r.same_source || r.run === TP.run);
  return `<div class="row filters" id="tp-filters">
    <label class="f">실행<select id="tp-f-run">${(runs.length ? runs : [{ run: h.run, conds: h.conds, samples: h.samples, started: h.started }]).map((r) => `<option value="${esc(r.run)}" ${r.run === TP.run ? 'selected' : ''}>${esc((r.conds || []).map((c) => c.name).slice(0, 2).join(' / '))}${(r.conds || []).length > 2 ? ` 외 ${r.conds.length - 2}` : ''} · ${tpN(r.samples, 0)}명 · ${esc((r.started || '').slice(5, 16))}${r.state && r.state !== 'done' ? ` · ${esc(r.state_name)}` : ''}</option>`).join('')}</select></label>
    <label class="f">보는 조건<select id="tp-f-cond">${opt(h.conds, R.cond)}</select></label>
    <label class="f">견줄 조건<select id="tp-f-ref"><option value="">없음</option>${opt(h.conds.filter((c) => c.key !== R.cond), R.ref)}</select></label>
    <label class="f">플레이 유형<select id="tp-f-cohort">${opt(h.cohorts, R.cohort)}</select></label>
    ${h.orders.length > 1 ? `<label class="f">조작 순서<select id="tp-f-order">${opt(h.orders, R.order)}</select></label>` : ''}
    <label class="f">캐릭터<select id="tp-f-actor"><option value="">모든 캐릭터(${o.actors.length})</option>${opt(o.actors, TP.actor)}</select></label>
    <label class="f">목표<select id="tp-f-need">${opt([{ key: 'required', name: '필수만' }, { key: 'optional', name: '선택만' }, { key: 'all', name: '모두' }], TP.need)}</select></label>
    <label class="f">시간 보기<select id="tp-f-axis">${opt(Object.entries(TP_AX).map(([key, v]) => ({ key, name: v[0] })), TP.axis)}</select></label>
    <a class="btnlink" id="tp-xlsx" href="/api/tempo/export.xlsx?run=${esc(h.run)}">결과 엑셀</a></div>`;
}
function tpInfo(R) {
  const h = R.head, sm = R.summary, bad = Object.values(h.errors || {}).reduce((a, x) => a + x, 0);
  return `<div class="small tp-info" id="tp-info"><span class="badge ${h.main ? 'v-pass' : 'v-warn'}">${h.main ? '본 실행' : '미리보기(1,000명 미만)'}</span>
    <b>${esc(h.source.label || h.source.name || '')}</b> · 표본 <b id="tp-n">${tpN(sm.n, 0)}</b>명(번호 ${h.sample_ids[0]}~${h.sample_ids[1]}, 시드 ${h.seed}) · 관측 ${h.days ? `최대 ${h.days}일` : ''} · ${Object.entries(sm.ends).map(([k, v]) => `${esc(k)} ${tpN(v, 0)}명`).join(' · ')} · 기술적 중단 ${tpN(bad, 0)}명 · <a href="#/exp">기획 가정 ${h.assumptions}개</a> 포함(공식 수치 아님)
    ${h.old ? '<span class="badge v-warn">이전 계산 판의 결과예요. 다시 실행하세요</span>' : ''}</div>`;
}
function tpLead(R) {
  const cs = R.summary.chapters, by = {};
  cs.forEach((c) => { by[c.pace] = (by[c.pace] || 0) + 1; });
  const cr = R.summary.criteria.filter((c) => !c.skip && c.need === 'required');
  const worst = cr.filter((c) => c.by_plan != null).sort((a, b) => a.by_plan / a.n - b.by_plan / b.n)[0];
  const gs = R.playtest[0];
  const f = R.summary.finish.play;
  return `<div class="tp-lead" id="tp-lead"><div><span class="small muted">첫 회차 끝까지(P50 · P90)</span><b>${tpQ(f, 'p50', '분')} · ${tpQ(f, 'p90', '분')}</b><span class="small muted">계획 ${tpN(cs[cs.length - 1].plan, 0)}분 · 경과일 P50 ${tpQ(R.summary.finish.day, 'p50', '일')} · P90 ${tpQ(R.summary.finish.day, 'p90', '일')}</span></div>
    <div><span class="small muted">챕터 종료 속도(P50이 허용 시간대에 드는가)</span><b>${Object.entries(TP_PACE).filter(([k]) => by[k]).map(([k, v]) => `${v[1]} ${v[0]} ${by[k]}`).join(' · ')}</b><span class="small muted">챕터 ${cs.length}개</span></div>
    <div><span class="small muted">목표 분까지 달성률이 가장 낮은 필수 목표</span><b>${worst ? `${esc(worst.name)} ${ecP(worst.by_plan / worst.n)}` : '-'}</b><span class="small muted">${worst ? `목표 ${worst.rate == null ? '미설정' : ecP(worst.rate)} · ${esc(cs[worst.ch].name)}` : ''}</span></div>
    <div><span class="small muted">새 성장 없이 가장 오래 이어진 구간</span><b>${gs ? `${esc(gs.name)} · P90 ${tpN(gs.gap_p90, 0)}분` : '-'}</b><span class="small muted">${gs && gs.repeat != null ? `그 챕터의 반복 파밍 ${ecP(gs.repeat)}` : ''}</span></div></div>`;
}
const tpT = (c) => (TP.axis === 'len' ? c.length : c.time[TP.axis]);
function tpFlowChart(R) {
  const cs = R.summary.chapters, rs = R.ref_summary && R.ref_summary.chapters, ax = TP.axis, U = TP_AX[ax][1];
  const planOf = (i) => (ax === 'play' ? cs[i].plan : ax === 'len' && cs[i].plan != null ? cs[i].plan - (i ? cs[i - 1].plan ?? NaN : 0) : null);
  const W = 1160, L = 236, Rr = 250, H0 = 26, rh = rs ? 50 : 40, H = H0 + cs.length * rh + 34, pw = W - L - Rr;
  const vals = []; cs.forEach((c, i) => { const t = tpT(c); vals.push(t.p95 ?? t.max, t.p50, planOf(i)); if (ax === 'play') vals.push(c.win_to); if (rs) { const u = tpT(rs[i]); vals.push(u.p95 ?? u.max); } });
  const mx = Math.max(1, ...vals.filter((v) => Number.isFinite(v))) * 1.03, X = (v) => L + v / mx * pw;
  const mark = (t, y, col, nm, c) => {
    const p = ['p50', 'p90', 'p95'].filter((k) => t[k] != null);
    const tip = `${nm} · ${c.name}\n도달 ${tpN(t.achieved, 0)}/${tpN(t.n, 0)}명\n평균 ${t.mean == null ? '-' : `${tpN(t.mean)}${U}${t.full ? '' : '(달성자만)'}`}\nP50 ${t.p50 == null ? '기간 내 미도달' : tpN(t.p50) + U} · P90 ${t.p90 == null ? '기간 내 미도달' : tpN(t.p90) + U} · P95 ${t.p95 == null ? '기간 내 미도달' : tpN(t.p95) + U}`;
    return `<g ${tpTip(tip)}>${t.p50 != null ? `<line x1="${X(t.p50)}" x2="${X(t[p[p.length - 1]])}" y1="${y}" y2="${y}" stroke="${col}" stroke-width="2"/>` : ''}
      ${t.p90 != null ? `<line x1="${X(t.p90)}" x2="${X(t.p90)}" y1="${y - 6}" y2="${y + 6}" stroke="${col}" stroke-width="2"/>` : ''}${t.p95 != null ? `<line x1="${X(t.p95)}" x2="${X(t.p95)}" y1="${y - 4}" y2="${y + 4}" stroke="${col}" stroke-width="2" opacity=".55"/>` : ''}
      ${t.mean != null ? `<path d="M${X(t.mean)} ${y - 6}l5 6l-5 6l-5 -6z" fill="#fff" stroke="${col}" stroke-width="1.6"/>` : ''}${t.p50 != null ? `<circle cx="${X(t.p50)}" cy="${y}" r="4.5" fill="${col}" stroke="#fff" stroke-width="1.5"/>` : ''}
      <rect x="${L}" y="${y - 11}" width="${pw}" height="22" fill="transparent"/></g>`;
  };
  const names = Object.fromEntries(R.head.conds.map((c) => [c.key, c.name])), c1 = tpColor(R.head, R.cond, R.ref), c2 = R.ref ? tpColor(R.head, R.ref, R.cond) : null;
  let act = null;
  const rows = cs.map((c, i) => {
    const y = H0 + i * rh, t = tpT(c), pl = planOf(i), y1 = rs ? y + 17 : y + rh / 2, y2 = y + 35, na = act !== c.act; act = c.act;
    return `<g class="tp-row ${TP.ch === c.key ? 'on' : ''}" data-ch="${esc(c.key)}" tabindex="0" role="button" aria-label="${esc(c.name)} 자세히">
      <rect class="bg" x="0" y="${y}" width="${W}" height="${rh}"/>${na ? `<line x1="0" x2="${W}" y1="${y}" y2="${y}" stroke="#c9d1d9"/>` : ''}
      <text x="6" y="${y + 16}" font-size="10.5" fill="#57606a">${na ? `ACT ${esc(c.act ?? '-')} ${esc(c.act_name || '')}` : ''}</text><text x="6" y="${y + 31}" font-size="12.5" font-weight="600" fill="#1f2328">${esc(c.name.length > 19 ? `${c.name.slice(0, 18)}…` : c.name)}</text>
      ${ax === 'play' && c.win_from != null && c.win_to != null ? `<rect x="${X(c.win_from)}" y="${y + 5}" width="${Math.max(1, X(c.win_to) - X(c.win_from))}" height="${rh - 10}" rx="3" fill="#e4e9ee" ${tpTip(`허용 시간대 ${tpN(c.win_from, 0)}~${tpN(c.win_to, 0)}분 · 계획 ${tpN(c.plan, 0)}분`)}/>` : ''}
      ${Number.isFinite(pl) && pl != null ? `<line x1="${X(pl)}" x2="${X(pl)}" y1="${y + 3}" y2="${y + rh - 3}" stroke="#1f2328" stroke-width="1.6" stroke-dasharray="4 3"/>` : ''}
      ${mark(t, y1, c1, names[R.cond], c)}${rs ? mark(tpT(rs[i]), y2, c2, names[R.ref], c) : ''}
      <text x="${W - Rr + 14}" y="${y1 + 4}" font-size="12" fill="#1f2328">${t.p50 == null ? '미도달' : tpN(t.p50, 0)} / ${t.p90 == null ? '미도달' : tpN(t.p90, 0)}</text><text x="${W - Rr + 128}" y="${y1 + 4}" font-size="12" fill="#1f2328">${ecP(c.exited / c.n)}</text>
      <text x="${W - 6}" y="${y1 + 4}" text-anchor="end" font-size="12" font-weight="600" fill="${{ in: '#1a7f37', slow: '#b42318', miss: '#b42318', fast: '#9a6700' }[c.pace] || '#57606a'}">${TP_PACE[c.pace][1]} ${TP_PACE[c.pace][0]}</text>
      ${rs ? `<text x="${W - Rr + 14}" y="${y2 + 4}" font-size="11.5" fill="#57606a">${tpT(rs[i]).p50 == null ? '미도달' : tpN(tpT(rs[i]).p50, 0)} / ${tpT(rs[i]).p90 == null ? '미도달' : tpN(tpT(rs[i]).p90, 0)}</text><text x="${W - Rr + 128}" y="${y2 + 4}" font-size="11.5" fill="#57606a">${ecP(rs[i].exited / rs[i].n)}</text>` : ''}</g>`;
  }).join('');
  const ticks = tpTicks(mx);
  return `<div class="row"><h3>전체 로드맵 · 챕터를 끝낸 실제 시각</h3><span class="small muted">${TP_AX[ax][0]}${ax === 'day' || ax === 'clock' ? ' · 계획은 누적 플레이 분으로만 정해져 있어 이 보기에는 그리지 않아요' : ''}</span></div>
    <div class="ec-legend small"><span><i style="background:${c1}"></i>${esc(names[R.cond])}</span>${R.ref ? `<span><i style="background:${c2}"></i>${esc(names[R.ref])}(견줄 조건)</span>` : ''}<span>● P50</span><span>◇ 평균(미달이 있으면 달성자만)</span><span>┃ P90 · 옅은 ┃ P95</span>${ax === 'play' ? '<span><i style="background:#e4e9ee"></i>허용 시간대</span>' : ''}${ax === 'play' || ax === 'len' ? '<span>┆ 계획</span>' : ''}</div>
    <div class="tp-svg"><svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="챕터별 계획과 실제 종료 시각" id="tp-chart"><text x="${W - Rr + 14}" y="16" font-size="11" fill="#57606a">P50 / P90(${U})</text><text x="${W - Rr + 128}" y="16" font-size="11" fill="#57606a">도달률</text><text x="${W - 6}" y="16" text-anchor="end" font-size="11" fill="#57606a">속도</text>
    ${rows}${ticks.map((x) => `<line x1="${X(x)}" x2="${X(x)}" y1="${H0}" y2="${H - 32}" stroke="#d8dee4" stroke-width=".7" pointer-events="none"/><text x="${X(x)}" y="${H - 16}" text-anchor="middle" font-size="11" fill="#57606a">${tpN(x, 1)}</text>`).join('')}<text x="${L + pw / 2}" y="${H - 2}" text-anchor="middle" font-size="11" fill="#57606a">${TP_AX[ax][0]}</text></svg></div>
    ${tpTimeline(R.timeline, null)}`;
}
// 대표 표본의 성장 시점과 가장 긴 공백. 챕터를 주면 그 표본의 실제 챕터 구간만
function tpTimeline(tl, ch) {
  if (!tl || !tl.length) return '';
  const W = 1160, L = 236, Rr = 250, rh = 26, pw = W - L - Rr, H = 8 + tl.length * rh + 20;
  const rng = (s) => (ch == null ? [0, s.end] : [s.chapters[ch][0], s.chapters[ch][1] ?? s.end]);
  const span = Math.max(1, ...tl.filter((s) => ch == null || s.chapters[ch][0] != null).map((s) => { const [a, b] = rng(s); return b - a; }));
  const rows = tl.map((s, i) => {
    const y = 8 + i * rh, [a, b] = rng(s);
    if (a == null) return `<text x="6" y="${y + 16}" font-size="12" fill="#1f2328">${esc(s.name)} #${s.idx}</text><text x="${L}" y="${y + 16}" font-size="12" fill="#57606a">이 챕터에 들어가지 못함</text>`;
    const X = (v) => L + (v - a) / span * pw, ms = s.moments.filter((m) => m[0] >= a && m[0] <= b);
    let g = [0, a]; let p = a; ms.map((m) => m[0]).concat([b]).forEach((t) => { if (t - p > g[0]) g = [t - p, p]; p = t; });
    return `<g><text x="6" y="${y + 16}" font-size="12" fill="#1f2328">${esc(s.name)} <tspan fill="#57606a">#${s.idx}</tspan></text><line x1="${X(a)}" x2="${X(b)}" y1="${y + 12}" y2="${y + 12}" stroke="#c9d1d9" stroke-width="2"/>
      ${ch == null ? s.chapters.filter((c) => c[1] != null).map((c) => `<line x1="${X(c[1])}" x2="${X(c[1])}" y1="${y + 2}" y2="${y + 22}" stroke="#57606a" stroke-width=".8" stroke-dasharray="2 2"/>`).join('') : ''}
      <rect x="${X(g[1])}" y="${y + 6}" width="${Math.max(1, X(g[1] + g[0]) - X(g[1]))}" height="12" fill="#f3d9a4" ${tpTip(`가장 긴 공백 ${tpN(g[0], 0)}분(${tpN(g[1], 0)}분부터)`)}/>
      ${ms.map((m) => `<g ${tpTip(`${tpN(m[0], 0)}분 · 성장 ${m[1]}단계(성장 시점 1회)`)}><line x1="${X(m[0])}" x2="${X(m[0])}" y1="${y + 12 - Math.min(9, 3 + m[1] * 1.5)}" y2="${y + 12 + Math.min(9, 3 + m[1] * 1.5)}" stroke="${TP_COL[0]}" stroke-width="2.4"/><rect x="${X(m[0]) - 5}" y="${y}" width="10" height="24" fill="transparent"/></g>`).join('')}
      <text x="${W - Rr + 14}" y="${y + 16}" font-size="12" fill="#1f2328">공백 ${tpN(g[0], 0)}분 · 성장 ${ms.length}회</text></g>`;
  }).join('');
  return `<div class="small muted tp-tl">대표 표본의 성장 시점 <span class="ec-legend"><span><i style="background:${TP_COL[0]}"></i>새 성장(길이 = 같은 시각에 오른 단계 수)</span><span><i style="background:#f3d9a4"></i>가장 긴 공백</span>${ch == null ? '<span>┆ 챕터 종료</span>' : ''}</span></div>
    <div class="tp-svg"><svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="대표 표본의 성장 시점과 공백" class="tp-timeline">${rows}<text x="${L}" y="${H - 4}" font-size="11" fill="#57606a">${ch == null ? '0분' : '챕터 진입'}</text><text x="${L + pw}" y="${H - 4}" text-anchor="end" font-size="11" fill="#57606a">${ch == null ? '' : '+'}${tpN(span, 0)}분(누적 플레이)</text></svg></div>`;
}
function tpDelta(R) {
  const p = R.pair, cs = R.summary.chapters, rs = R.ref_summary.chapters, h = R.head, nm = Object.fromEntries(h.conds.map((c) => [c.key, c.name]));
  // 저장된 짝은 (a → b). 화면은 언제나 「보는 조건 − 견줄 조건」
  const d = (x, k) => (x[k] == null ? null : (p.a === R.ref ? 1 : -1) * x[k]);
  const same = p.same_behaviour;
  const chs = h.conds.find((c) => c.key === R.cond).changes || [], rch = h.conds.find((c) => c.key === R.ref).changes || [];
  const row = chs.map((c) => `${esc(c.desc)} ${esc(c.before_name || ecVal(c.before))} → ${esc(c.after_name || ecVal(c.after))}`).join(', ') || '바꾼 값 없음';
  const row2 = rch.map((c) => `${esc(c.desc)} ${esc(c.before_name || ecVal(c.before))} → ${esc(c.after_name || ecVal(c.after))}`).join(', ') || '바꾼 값 없음';
  const fast = (x) => (p.a === R.ref ? x.faster : x.slower), slow = (x) => (p.a === R.ref ? x.slower : x.faster);
  const cr = R.summary.criteria, rc = Object.fromEntries(R.ref_summary.criteria.map((c) => [c.key, c]));
  const need = cr.filter((c) => !c.skip && (TP.need === 'all' || c.need === TP.need) && c.by_plan != null && rc[c.key] && rc[c.key].by_plan != null);
  return `<div class="card" id="tp-delta"><h3>변경 전후 · 같은 표본끼리</h3><div class="small"><b>${esc(nm[R.ref])}</b>(${row2}) → <b>${esc(nm[R.cond])}</b>(${row})</div>
    <div class="small muted">${same ? '<b class="bad">두 조건의 행동·재화 규칙이 완전히 같아 차이가 없어요(수량 차이 없음).</b>' : `짝지은 표본 ${tpN(p.pairs, 0)}명 · ${p.diverged ? `거래가 처음 갈라진 시각 P50 ${tpN(p.diverged.p50)}분 · 끝까지 거래가 같은 표본 ${tpN(p.identical, 0)}명` : '비교안끼리는 갈라진 시각을 따로 재지 않아요'}. ${esc(p.basis || '')}`}</div>
    ${tw(`<table id="tp-delta-ch"><thead><tr><th>챕터</th><th class="num">P50 전 → 후</th><th class="num">P90 전 → 후</th><th class="num">짝 차이 평균</th><th class="num">짝 차이 중앙</th><th class="num">빨라짐 · 늦어짐 · 같음</th><th class="num">경과일 P50 전 → 후</th><th class="num">경과일 짝 차이 평균</th><th class="num">끝낸 표본 전 → 후</th></tr></thead><tbody>${cs.map((c, i) => { const x = p.chapters.find((y) => y.key === c.key) || {}, a = rs[i].time.play, z = c.time.play; return `<tr><td>${esc(c.name)}</td><td class="num">${tpQ(a, 'p50')} → <b>${tpQ(z, 'p50')}</b></td><td class="num">${tpQ(a, 'p90')} → <b>${tpQ(z, 'p90')}</b></td><td class="num" data-dmean="${esc(c.key)}">${tpSign(d(x, 'mean'))}</td><td class="num">${tpSign(d(x, 'p50'))}</td><td class="num">${tpN(fast(x), 0)} · ${tpN(slow(x), 0)} · ${tpN(x.same, 0)}</td><td class="num">${tpQ(rs[i].time.day, 'p50')} → <b>${tpQ(c.time.day, 'p50')}</b></td><td class="num" data-dday="${esc(c.key)}">${tpSign(d(x, 'day'), 2)}</td><td class="num">${tpN(rs[i].exited, 0)} → ${tpN(c.exited, 0)}</td></tr>`; }).join('')}</tbody></table>`)}
    <div class="small muted">앞쪽 차이는 누적 플레이 분이에요. 하루 한도로 기다리던 날에 할 일이 생기면 플레이 분은 늘고 경과일은 줄 수 있으니 둘을 함께 보세요.</div>
    <details><summary class="small">목표 분까지 달성률 전후 ${need.length}개</summary>${tw(`<table id="tp-delta-cr"><thead><tr><th>챕터</th><th>목표</th><th class="num">기한 내 달성률 전 → 후</th><th class="num">P90 전 → 후</th><th class="num">짝 차이 평균(둘 다 달성)</th></tr></thead><tbody>${need.map((c) => { const a = rc[c.key], x = p.criteria.find((y) => y.key === c.key) || {}; return `<tr><td class="small">${esc(cs[c.ch].name)}</td><td>${esc(c.name)}</td><td class="num">${ecP(a.by_plan / a.n)} → <b>${ecP(c.by_plan / c.n)}</b></td><td class="num">${tpQ(a.time.play, 'p90')} → <b>${tpQ(c.time.play, 'p90')}</b></td><td class="num">${tpSign(d(x, 'mean'))}</td></tr>`; }).join('')}</tbody></table>`)}</details></div>`;
}
function tpTable(R) {
  const cs = R.summary.chapters, acts = [...new Map(cs.map((c) => [c.act, c.act_name])).entries()];
  if (TP.act == null || (TP.act !== 'all' && !acts.some(([a]) => String(a) === TP.act))) TP.act = String(acts[0][0]);
  const rows = R.summary.criteria.filter((c) => (TP.need === 'all' || c.need === TP.need) && (!TP.actor || c.char == null || c.char === TP.actor) && (TP.act === 'all' || String(cs[c.ch].act) === TP.act));
  const at = (c) => { const a = c.at_plan; if (!a) return '<span class="na">기준 분 미설정</span>'; if (!a.obs) return '<span class="na">미관측</span>';
    return c.unit === '보유' || c.unit === '충족' ? `${c.unit} ${ecP(a.hold / a.obs)}` : `<span title="보유 표본 ${a.n}명 평균">평균 ${a.mean == null ? '-' : tpVal(c, a.mean)}</span><div class="small muted">P50 ${tpVal(c, a.p50)} · 기준 이상 ${ecP(a.hold / a.obs)}</div>`; };
  return `<h2 id="tp-table-h">성장 기준과 실제 <span class="small muted">분모 = 시작할 때 배정된 전체 표본</span></h2>
  <div class="tabs" id="tp-acts">${acts.map(([a, n]) => `<button data-act="${esc(a)}" class="${String(a) === TP.act ? 'on' : ''}">ACT ${esc(a ?? '-')} ${esc(n || '')}</button>`).join('')}<button data-act="all" class="${TP.act === 'all' ? 'on' : ''}">전체</button></div>
  ${tw(`<table id="tp-table"><thead><tr><th>챕터</th><th>목표</th><th class="num">기준</th><th class="num">목표 분</th><th>목표 분의 실제 성장치</th><th class="num">기한 내 달성률</th><th class="num">평균</th><th class="num">P50</th><th class="num">P90</th><th class="num">P95</th><th class="num">P50 − 목표</th><th>대표 원인(미달 표본)</th><th></th></tr></thead><tbody>${rows.map((c) => {
    const ch = cs[c.ch];
    if (c.skip) return `<tr data-crit="${esc(c.key)}"><td><button class="link" data-ch="${esc(ch.key)}">${esc(ch.name)}</button></td><td>${esc(c.name)}</td><td class="num">${c.value ?? '-'}</td><td colspan="10"><span class="na">${esc(c.skip)}</span></td></tr>`;
    const t = TP.axis === 'len' ? c.seg : c.time[TP.axis], T = c.time.play, U = TP_AX[TP.axis][1], j = (k) => (TP.axis !== 'play' || !c.judge[k] ? '' : `<div><span class="badge ${TP_JUDGE[c.judge[k]][1]}">${TP_JUDGE[c.judge[k]][0]}</span></div>`);
    const open = TP.exp[c.key], cn = TP.chain && TP.chain[c.key];
    return `<tr data-crit="${esc(c.key)}"><td><button class="link" data-ch="${esc(ch.key)}">${esc(ch.name)}</button></td><td>${esc(c.name)}${c.need === 'optional' ? ' <span class="tag">선택</span>' : ''}${c.pre ? `<div class="small muted">선달성 ${tpN(c.pre, 0)}명</div>` : ''}</td><td class="num">${tpVal(c, c.value)}</td><td class="num">${c.plan == null ? '<span class="na">미설정</span>' : tpN(c.plan, 0)}</td><td>${at(c)}</td>
      <td class="num" data-rate="${c.by_plan == null ? '' : c.by_plan / c.n}">${c.by_plan == null ? '-' : ecP(c.by_plan / c.n)}<div class="small muted">목표 ${c.rate == null ? '미설정' : ecP(c.rate)}</div>${j('rate')}</td><td class="num">${tpMean(t, U)}</td><td class="num">${tpQ(t, 'p50', U)}</td><td class="num">${tpQ(t, 'p90', U)}${j('p90')}</td><td class="num">${tpQ(t, 'p95', U)}${j('p95')}</td>
      <td class="num">${T.p50 == null || c.plan == null ? '-' : tpSign(T.p50 - c.plan, 0)}</td><td class="small">${tpCause(c.why, R.causes)}</td><td><button class="link" data-exp-crit="${esc(c.key)}" aria-expanded="${!!open}">${open ? '접기' : '품목'}</button></td></tr>
      ${open ? `<tr class="ec-sub"><td colspan="13">${cn ? tpChain(cn, c, true) : '<span class="muted">이 목표는 재료가 필요한 투자가 아니에요</span>'}</td></tr>` : ''}`; }).join('') || '<tr><td colspan="13" class="muted">이 조건에 맞는 목표가 없어요</td></tr>'}</tbody></table>`)}`;
}
// 필요 비용 → 당시 보유 → 부족 → 받은 곳 / 쓴 곳
function tpChain(ch, c, brief) {
  const part = (x, title, note) => (!x || !x.items.length ? '' : `<div class="small"><b>${title}</b> <span class="muted">${note}</span></div>${tw(`<table class="tp-chain"><thead><tr><th>품목</th><th class="num">필요</th><th class="num">보유</th><th class="num">부족</th><th class="num">부족했던 표본</th><th class="num">선택 소비</th><th>받은 곳(1인 평균)</th><th>쓴 곳(1인 평균)</th></tr></thead><tbody>${x.items.map((i) => `<tr data-short-item="${esc(i.item)}"><td>${esc(i.name)}</td><td class="num">${tpN(i.need)}</td><td class="num">${tpN(i.have)}</td><td class="num"><b>${tpN(i.short)}</b></td><td class="num">${tpN(i.short_n, 0)}/${tpN(x.n, 0)}</td><td class="num">${tpN(i.opt)}</td><td class="small">${tpFlows(i.in, brief ? 2 : 4)}</td><td class="small">${tpFlows(i.out, brief ? 2 : 4)}</td></tr>`).join('')}</tbody></table>`)}`);
  const last = ch.entry && ch.entry.last && ch.entry.last.length ? `<div class="small muted">마지막에 채워진 재료: ${ch.entry.last.map((l) => `${esc(l.name)} ← ${esc(l.source)}(${tpN(l.n, 0)}명)`).join(' · ')}</div>` : '';
  return part(ch.plan, '목표 분에 미달한 표본의 재료', `${ch.plan ? tpN(ch.plan.n, 0) : 0}명 평균 · 받은 곳·쓴 곳은 챕터 진입부터 목표 분까지`) + part(ch.entry, '챕터에 들어올 때 모자란 재료', `${ch.entry ? tpN(ch.entry.n, 0) : 0}명 평균 · 받은 곳·쓴 곳은 그 뒤 달성할 때까지`) + last
    || '<span class="small muted">재료가 모자랐던 표본이 없어요(이미 달성했거나 재료가 필요 없는 목표)</span>';
}
function tpGrowth(R) {
  const cs = R.summary.chapters, g = R.summary.growth, row = (k, n) => { const x = g[k]; if (!x) return ''; const o = R.summary.over[k] || {};
    return `<tr><td>${esc(n)}</td><td class="num">${tpN(x.first.p50, 0)}</td><td class="num">${tpN(x.gap.p50, 0)} · ${tpN(x.gap.p90, 0)} · ${tpN(x.gap.p95, 0)}</td><td class="num">${tpN(x.gap_day.p90, 0)}</td><td class="num">${tpN(x.moments.mean)}</td><td class="num">${tpN(x.steps.mean)}</td><td class="num small">${tpN(x.direct.mean)} · ${tpN(x.swap.mean)} · ${tpN(x.free.mean)} · ${tpN(x.recover.mean)}</td><td class="num">${tpN(x.fail.mean)}</td><td class="num">${ecP(x.repeat)}</td><td class="num">${tpN(x.noreward.p90, 0)}</td><td class="num">${x.zero ? `${tpN(x.zero, 0)}명` : '0'}</td><td class="num">${x.use == null ? '-' : ecP(x.use)}</td><td class="num">${o.next_n ? `${ecP(o.done / o.next_n)} · ${ecP(o.paid / o.next_n)}` : '-'}</td><td class="small">${(o.idle || []).slice(0, 3).map((i) => `${esc(i.name)} ${tpN(i.mean)}`).join('<br>') || '-'}</td></tr>`; };
  return `<details class="card" id="tp-growth" open><summary><b>성장이 끊기거나 몰리는 구간</b></summary>${tw(`<table id="tp-growth-t"><thead><tr><th>구간</th><th class="num">첫 성장까지 P50 분</th><th class="num">최장 공백 P50·P90·P95 분</th><th class="num">공백 경과일 P90</th><th class="num">성장 시점(평균 회)</th><th class="num">오른 단계</th><th class="num">투자·교체·보급·복구</th><th class="num">강화 실패</th><th class="num">반복 파밍 비중</th><th class="num">연속 무보상 P90</th><th class="num">성장 0회</th><th class="num">성장 뒤 다음 전투가 있었던 비율</th><th class="num">다음 필수 투자 선달성·비용 보유</th><th>쓸 곳 없는 재고</th></tr></thead><tbody>${cs.map((c, i) => row(String(i), c.name)).join('')}${row('all', '첫 회차 전체')}</tbody></table>`)}
    <div class="small muted">같은 시각에 여러 단계가 오르면 성장 시점은 1회예요. 보상으로 받은 장비(보급)는 성장 시점과 공백 계산에 넣지 않아요. 수치만으로 재미나 체감을 판정하지 않아요.</div></details>
    <details class="card" id="tp-playtest"><summary><b>실제 플레이 테스트에서 물어볼 것</b> <span class="small muted">공백이 긴 구간 ${R.playtest.length}곳</span></summary>${R.playtest.map((x) => `<div><b>${esc(x.name)}</b> <span class="small muted">최장 공백 P90 ${tpN(x.gap_p90, 0)}분 · 반복 파밍 ${ecP(x.repeat)}</span><ul class="small">${x.questions.map((q) => `<li>${esc(q)}</li>`).join('')}</ul></div>`).join('')}</details>`;
}

// ------------------------------------------------------------ 구간 하나
function tpStep(id, title, series, o) {
  // 계단 선 그래프. series: [{name, color, pts:[[x,y]], dash}] · o: {yMax, yFmt, refs:[[y,label]], marks:[[x,label]], unit}
  const W = 560, H = 250, L = 46, B = 34, Tt = 14, Rr = 46, xs = series.flatMap((s) => s.pts.map((p) => p[0])).concat((o.marks || []).map((m) => m[0]));
  if (!xs.length) return `<figure class="ec-chart" id="${id}"><figcaption>${esc(title)}</figcaption><div class="small muted">이 구간에서 달성한 표본이 없어요(기간 내 미도달)</div></figure>`;
  const lo = Math.max(0, Math.min(...xs) - (Math.max(...xs) - Math.min(...xs)) * 0.08), hi = Math.max(...xs) + (Math.max(...xs) - lo) * 0.06 || 1, X = (v) => L + (v - lo) / (hi - lo || 1) * (W - L - Rr), Y = (v) => H - B - v / (o.yMax || 1) * (H - B - Tt);
  const path = (s) => { let d = '', py = null; s.pts.forEach(([x, y]) => { if (y == null) { py = null; return; } d += py == null ? `M${X(x).toFixed(1)} ${Y(y).toFixed(1)}` : `H${X(x).toFixed(1)}V${Y(y).toFixed(1)}`; py = y; }); if (py != null && s.hold !== false) d += `H${X(hi).toFixed(1)}`; return d; };
  const tk = tpTicks(hi - lo, 5).map((v) => lo + v);
  return `<figure class="ec-chart" id="${id}"><figcaption>${esc(title)}</figcaption><svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${esc(title)}">
    ${(o.refs || []).map(([y, l]) => `<line x1="${L}" x2="${W - Rr}" y1="${Y(y)}" y2="${Y(y)}" stroke="#d8dee4"/><text x="${W - Rr + 4}" y="${Y(y) + 4}" font-size="10.5" fill="#57606a">${esc(l)}</text>`).join('')}
    ${[0, 0.5, 1].map((k) => `<text x="${L - 6}" y="${Y(k * o.yMax) + 4}" text-anchor="end" font-size="10.5" fill="#57606a">${esc(o.yFmt(k * o.yMax))}</text>`).join('')}<line x1="${L}" x2="${W - Rr}" y1="${H - B}" y2="${H - B}" stroke="#afb8c1"/>
    ${tk.map((x) => `<text x="${X(x)}" y="${H - B + 15}" text-anchor="middle" font-size="10.5" fill="#57606a">${tpN(x, 0)}</text>`).join('')}<text x="${(L + W - Rr) / 2}" y="${H - 4}" text-anchor="middle" font-size="10.5" fill="#57606a">${esc(o.xName)}</text>
    ${(o.marks || []).map(([x, l, soft]) => (soft ? `<line class="tp-wk" x1="${X(x)}" x2="${X(x)}" y1="${Tt}" y2="${H - B}" stroke="#8c959f" stroke-width="1" stroke-dasharray="1 3"/><text x="${X(x) + 3}" y="${H - B - 4}" font-size="10" fill="#57606a">${esc(l)}</text>` : `<line x1="${X(x)}" x2="${X(x)}" y1="${Tt}" y2="${H - B}" stroke="#1f2328" stroke-width="1.4" stroke-dasharray="4 3"/><text x="${X(x)}" y="${Tt - 4}" text-anchor="middle" font-size="10.5" fill="#1f2328">${esc(l)}</text>`)).join('')}
    ${series.map((s) => `<path d="${path(s)}" fill="none" stroke="${s.color}" stroke-width="${s.w || 2}" ${s.dash ? `stroke-dasharray="${s.dash}"` : ''}/>`).join('')}
    ${series.filter((s) => !s.quiet).map((s) => s.pts.filter((p) => p[1] != null).filter((p, i, a) => a.length <= 60 || i % Math.ceil(a.length / 60) === 0).map((p) => `<circle cx="${X(p[0]).toFixed(1)}" cy="${Y(p[1]).toFixed(1)}" r="7" fill="transparent" ${tpTip(`${s.name}\n${tpN(p[0])}${o.unit} · ${o.yFmt(p[1])}`)}/>`).join('')).join('')}</svg>
    <div class="ec-legend small">${series.map((s) => `<span><i style="background:${s.color}${s.dash ? ';opacity:.6' : ''}"></i>${esc(s.name)}</span>`).join('')}</div></figure>`;
}
function tpSegment(R) {
  const S = TP.seg, c = S.chapter, h = R.head, nm = Object.fromEntries(h.conds.map((x) => [x.key, x.name])), ax = TP.axis === 'len' ? 'play' : TP.axis, U = TP_AX[ax][1];
  const cr = S.criteria.find((x) => x.key === TP.crit) || S.criteria[0];
  const M = S.main, F = S.ref;
  const curve = (P, k, col, name, dash) => ({ name, color: col, dash, pts: [[0, 0]].slice(1).concat((((P.curves || {})[k] || {})[ax] || []).map(([t, n]) => [t, n / P.n])) });
  let graphs = '';
  if (cr && !cr.skip) {
    const all = R.summary.criteria.filter((x) => x.measure === cr.measure && x.plan != null && x.value != null).sort((a, b) => a.plan - b.plan);
    graphs = `<div class="grid2">${tpStep('tp-curve', `${cr.name} · 누적 달성률`, [curve(M, cr.key, tpColor(h, R.cond, R.ref), nm[R.cond]), ...(F ? [curve(F, cr.key, tpColor(h, R.ref, R.cond), nm[R.ref], '6 4')] : [])],
      { yMax: 1, yFmt: (v) => `${Math.round(v * 100)}%`, refs: [[0.5, '50%'], [0.9, '90%'], [0.95, '95%']], marks: ax === 'play' && cr.plan != null ? [[cr.plan, `목표 ${tpN(cr.plan, 0)}분`]] : [], unit: U, xName: TP_AX[ax][0] })}
      ${cr.kind === 'target' && cr.unit === '단계' ? (() => { const bd = M.bands[cr.key] || [], num = (v) => (typeof v === 'number' ? v : null), top = Math.max(1, ...bd.flatMap((b) => [num(b.p90) || 0]), ...all.map((x) => x.value));
        const line = (k, n, dash, w) => ({ name: n, color: tpColor(h, R.cond, R.ref), dash, w, pts: bd.map((b) => [b.t, num(b[k])]), hold: false });
        return tpStep('tp-band', `${cr.target_name} · 기준 계단과 실제 성장치`, [{ name: '기준(목표 분부터)', color: '#1f2328', w: 2, pts: all.map((x) => [x.plan, x.value]) }, line('p50', '실제 P50'), line('p10', 'P10', '2 3', 1.4), line('p90', 'P90', '7 3', 1.4)],
          { yMax: top, yFmt: (v) => `+${tpN(v)}`, refs: [], marks: [], unit: '분', xName: '누적 플레이 분' }); })()
        : `<figure class="ec-chart"><figcaption>${esc(cr.name)} · 목표 분과 챕터 종료의 보유</figcaption><table class="ec-kv"><tr><th>목표 ${cr.plan == null ? '미설정' : `${tpN(cr.plan, 0)}분`}</th><td>${cr.at_plan && cr.at_plan.obs ? `기준을 만족한 표본 ${tpN(cr.at_plan.hold, 0)}/${tpN(cr.at_plan.obs, 0)}명` : '미관측'}</td></tr><tr><th>실제 챕터 종료</th><td>${cr.at_exit && cr.at_exit.obs ? `기준을 만족한 표본 ${tpN(cr.at_exit.hold, 0)}/${tpN(cr.at_exit.obs, 0)}명` : '미관측'}</td></tr></table></figure>`}</div>`;
  }
  const w = cr && cr.why, led = M.ledger, x = R.summary.chapters.findIndex((y) => y.key === c.key);
  const flow = led ? led.rows.filter((r) => r.received || r.ex_in || r.spent || r.ex_out) : [];
  const bar = (v, mx, col) => `<span class="tp-mini"><i style="width:${mx ? Math.max(v ? 2 : 0, v / mx * 100) : 0}%;background:${col}"></i></span>`;
  const st = c.state;
  return `<div class="card" id="tp-seg" data-seg="${esc(c.key)}"><div class="row"><h2>${esc(c.name)} <span class="small muted">ACT ${esc(c.act ?? '-')} ${esc(c.act_name || '')}</span> ${tpPace(c.pace)}</h2><button class="link" id="tp-seg-close">닫기</button></div>
    <div class="small">${esc(c.enter_name || '시작')} → ${esc(c.exit_name || '')} · 주요 활동: ${esc(c.activities || '-')}</div><div class="small muted">의도: ${esc(c.intent || '-')}</div>
    <div class="small">들어온 표본 ${tpN(c.entered, 0)}/${tpN(c.n, 0)} · 끝낸 표본 ${tpN(c.exited, 0)} · 계획 분 안 ${tpN(st.in_time, 0)} · 늦게 ${tpN(st.late, 0)} · 첫 회차 종료 미달 ${tpN(st.cycle_end, 0)} · 관측 부족 ${tpN(st.window, 0)} · 기술적 중단 ${tpN(st.tech, 0)} · 실제 구간 길이 P50 ${tpQ(c.length, 'p50', '분')} · P90 ${tpQ(c.length, 'p90', '분')}</div>
    ${S.criteria.length ? `<div class="tabs" id="tp-crits">${S.criteria.map((y) => `<button data-pick-crit="${esc(y.key)}" class="${cr && y.key === cr.key ? 'on' : ''}">${esc(y.name)}${y.need === 'optional' ? '(선택)' : ''}</button>`).join('')}</div>` : '<div class="small muted">이 챕터에는 성장 기준이 없어요</div>'}
    ${cr && cr.skip ? `<div class="na">${esc(cr.skip)}</div>` : graphs}
    ${cr && !cr.skip ? `<div id="tp-why"><h3>막힌 이유 <span class="small muted">${w ? `목표 분에 미달한 ${tpN(w.late, 0)}명` : ''}</span></h3>${w ? `<ul class="tp-causes">${w.top.slice(0, 6).map((t) => `<li><span class="tag">${esc(S.causes[t.code])}</span> ${esc(t.text)} <b>${tpN(t.n, 0)}명(${ecP(t.n / w.late)})</b></li>`).join('')}</ul><div class="small muted">한 표본에 여러 이유가 겹칠 수 있어 합이 100%를 넘을 수 있어요. 이 값은 원인 후보이고, 확인은 한 값만 바꾼 비교 실행으로 해요.</div>` : '<div class="small muted">목표 분에 미달한 표본이 없어요</div>'}${cr.delay ? `<div class="small" id="tp-late-opt">선택 투자가 먼저 쓴 재료 때문에 늦어진 시간(추정): ${tpN(cr.delay.n, 0)}명 · P50 ${tpN(cr.delay.p50)}분 · P90 ${tpN(cr.delay.p90)}분 · 대표 ${esc(cr.delay.item_name)} ← ${esc(cr.delay.sink)}. 먼저 쓴 양 ÷ 그 구간의 분당 획득량이라 확인은 비교 실행으로 해요.</div>` : ''}</div>
    <div id="tp-need"><h3>필요 재료 → 당시 보유 → 부족 → 받은 곳·쓴 곳</h3>${M.chain[cr.key] ? tpChain(M.chain[cr.key], cr) : '<div class="small muted">이 목표는 재료가 필요한 투자가 아니에요</div>'}</div>${tpLever(S)}` : ''}
    ${tpTimeline(R.timeline, x)}
    <h3>이 챕터의 재화 수지 <span class="small muted">실제 진입부터 종료까지 · 들어온 표본 ${led ? tpN(led.n, 0) : 0}명 평균</span></h3>
    ${flow.length ? tw(`<table id="tp-ledger"><thead><tr><th>품목</th><th class="num">기초</th><th>직접 생산</th><th>교환·개봉 유입</th><th>성장 소비</th><th>교환·개봉 지출</th><th class="num">기말</th><th>주요 지급처</th><th>주요 소비처</th></tr></thead><tbody>${flow.map((r) => { const mx = Math.max(r.received, r.ex_in, r.spent, r.ex_out); return `<tr data-led-item="${esc(r.item)}"><td>${esc(r.name)}</td><td class="num">${tpN(r.opening)}</td><td>${bar(r.received, mx, TP_COL[0])} ${tpN(r.received)}</td><td>${bar(r.ex_in, mx, TP_COL[0])} ${tpN(r.ex_in)}</td><td>${bar(r.spent, mx, TP_COL[1])} ${tpN(r.spent)}</td><td>${bar(r.ex_out, mx, TP_COL[1])} ${tpN(r.ex_out)}</td><td class="num">${tpN(r.closing)}${r.check ? '' : ' <b class="bad">수지 불일치</b>'}</td><td class="small">${tpFlows(r.src, 2)}</td><td class="small">${tpFlows(r.sink, 2)}</td></tr>`; }).join('')}</tbody></table>`) : '<div class="small muted">거래가 없어요</div>'}
    <div class="small muted">막대 길이는 품목 안에서만 견줘요(품목끼리는 단위가 달라 견주지 않아요). 기초 + 생산 + 유입 − 소비 − 지출 = 기말.</div>
    <h3>느린 표본의 거래</h3><div class="row small" id="tp-slow">${S.slow.map((s) => `<button data-slow="${s.idx}" class="${TP.led && TP.led.idx === s.idx && TP.led.chKey === c.key ? 'primary' : ''}">#${s.idx}${s.median ? '(중앙)' : ''} · ${s.exit ? `${tpN(s.exit[0], 0)}분` : '못 끝냄'}</button>`).join('')}</div>${TP.led && TP.led.chKey === c.key ? tpLedger(TP.led) : ''}</div>`;
}
function tpLever(S) {
  const items = S.levers.filter((l) => l.rewards.length || l.costs.length || l.prices.length);
  if (!items.length) return '';
  const opts = items.flatMap((l) => l.rewards.map((r) => (r.kind === 'limit'
    ? { v: ['limit', r.target, '', '', r.qty].join('|'), n: `${l.name} · 보상 횟수: ${r.name}(${r.period === 'day' ? '하루' : '주'}) 현재 ${tpN(r.qty, 0)}회${r.mean ? ` · 이 챕터 평균 ${tpN(r.mean)}개` : ''}` }
    : { v: ['reward', r.target, r.item, '', r.qty].join('|'), n: `${l.name}${r.via ? `(${r.via})` : ''} · 지급: ${r.name}(${EC_WHEN[r.when] || r.when}) 현재 ${tpN(r.qty, 0)}${r.mean ? ` · 이 챕터 평균 ${tpN(r.mean)}` : ''}` }))
    .concat(l.costs.map((r) => ({ v: ['cost', r.target, l.item, r.stage, r.qty].join('|'), n: `${l.name} · 비용: ${r.name} 현재 ${tpN(r.qty, 0)}${r.mean ? ` · 이 챕터 평균 ${tpN(r.mean)}` : ''}` })))
    .concat(l.prices.map((r) => ({ v: ['price', r.target, r.item, '', r.qty].join('|'), n: `${l.name} · 교환 가격: ${r.name}(${r.item_name}) 현재 ${tpN(r.qty, 0)}${r.mean ? ` · 이 챕터 평균 ${tpN(r.mean)}개 받음` : ''}` }))));
  if (!opts.some((o) => o.v === (TP.lever || {}).v)) TP.lever = { v: opts[0].v, q: '' };
  const cur = TP.lever.v.split('|')[4];
  return `<div class="card tp-lever" id="tp-lever"><b>한 값만 바꿔 비교하기</b> <span class="small muted">실험 조건으로 복사해 숫자 하나만 바꾸고 같은 표본으로 다시 돌려요. 원본 엑셀은 그대로예요.</span>
    <div class="row"><select id="tp-lv" aria-label="바꿀 값">${opts.map((o) => `<option value="${esc(o.v)}" ${o.v === TP.lever.v ? 'selected' : ''}>${esc(o.n)}</option>`).join('')}</select><label class="small">현재 ${tpN(cur, 0)} → <input type="number" min="0" id="tp-lq" value="${esc(TP.lever.q)}" placeholder="새 값" size="8"></label>
    <button class="primary" id="tp-lgo">비교안 만들어 실행</button><button id="tp-lcp">실험 메뉴로 복사만</button></div><div class="row"><span class="badge v-none" id="tp-state" data-state="idle" hidden></span><span class="small" id="tp-progress"></span><button id="tp-cancel" hidden>취소</button></div><div class="ec-bar tp-prog" id="tp-bar" hidden><span class="ec-seg" style="width:0;background:${TP_COL[0]}"></span></div></div>`;
}
function tpLedger(D) {
  const ev = D.events.map((e) => ({ seq: e.seq, e })), tx = D.rows.map((r) => ({ seq: r.seq, r }));
  const all = (TP.ledItem ? tx : tx.concat(ev)).sort((a, b) => a.seq - b.seq || (a.r ? 0 : 1) - (b.r ? 0 : 1)), cap = 400;
  return `<div id="tp-led" data-idx="${D.idx}"><div class="row small"><b>표본 #${D.idx}</b> ${D.goal ? '이 구간' : '이 챕터'} ${D.enter ? `${tpN(D.enter[0], 0)}분` : '-'} → ${D.exit ? `${tpN(D.exit[0], 0)}분` : '끝내지 못함'} · 거래 ${tpN(D.total_rows, 0)}건 · 전체 수지 ${D.identity_ok ? '맞음' : '<b class="bad">틀림</b>'}
    <label>품목 <select id="tp-led-item"><option value="">모두 + 성장</option>${(D.allItems || D.items).map(([k, n]) => `<option value="${esc(k)}" ${k === TP.ledItem ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select></label></div>
    ${tpScroll(`<table id="tp-led-rows"><thead><tr><th class="num">순번</th><th class="num">플레이 분</th><th class="num">경과일</th><th>구분</th><th>내용</th><th class="num">들어옴</th><th class="num">나감</th><th class="num">잔고</th></tr></thead><tbody>${all.slice(0, cap).map(({ r, e }) => (r ? `<tr><td class="num">${r.seq}</td><td class="num">${tpN(r.play)}</td><td class="num">${r.day}</td><td>${esc(r.reason)}</td><td>${esc(r.item_name)} <span class="small muted">· ${D.goal ? `<button class="link st-src" data-row-key="${esc(r.source)}">${esc(r.source_name)}</button>` : esc(r.source_name)}</span></td><td class="num">${r.in ? `+${tpN(r.in, 0)}` : ''}</td><td class="num">${r.out ? `−${tpN(r.out, 0)}` : ''}</td><td class="num">${tpN(r.before, 0)} → ${tpN(r.after, 0)}</td></tr>`
      : `<tr class="tp-ev" data-ev="${esc(e.kind)}"><td class="num">${e.seq}</td><td class="num">${tpN(e.play)}</td><td class="num">${e.day}</td><td><b>${esc(e.kind_name)}</b></td><td colspan="4"><b>${esc(e.name)}</b></td></tr>`)).join('')}</tbody></table>`)}${all.length > cap ? `<div class="small muted">앞 ${cap}줄만 보여요. 품목을 고르면 좁혀 볼 수 있어요.</div>` : ''}</div>`;
}

// ------------------------------------------------------------ 연결
// 표본 하나의 거래. 범위는 챕터 하나(ch) 또는 성장 순서표 한 줄(goal)
async function tpLedLoad(idx, item, at) {
  const base = `/api/tempo/ledger?run=${TP.run}&cond=${encodeURIComponent(TP.cond)}&cohort=${encodeURIComponent(TP.cohort)}&order=${encodeURIComponent(TP.order)}&idx=${idx}&${at.goal ? 'goal' : 'ch'}=${encodeURIComponent(at.goal || at.ch)}`;
  try { const keep = item && TP.led ? TP.led.allItems || TP.led.items : null; const d = await api('GET', base + (item ? `&item=${encodeURIComponent(item)}` : '')); d.chKey = at.goal ? null : at.ch; d.allItems = keep || d.items; TP.led = d; TP.ledItem = item || ''; await route(); const el = $('#tp-led'); if (el) el.scrollIntoView({ block: 'nearest' }); } catch (e) { toast(e.message); }
}
function tpBind() {
  tpBindJump();
  const re = (o) => { Object.assign(TP, o); route(); };
  tpTips();
  const f = (id, fn) => { const el = $(id); if (el) el.onchange = () => fn(el.value); };
  f('#tp-f-run', (v) => { location.hash = `#/result/${v}`; });
  f('#tp-f-cond', (v) => re({ cond: v, ref: TP.ref === v ? null : TP.ref, res: null, seg: null, led: null }));
  f('#tp-f-ref', (v) => re({ ref: v || null, res: null, seg: null }));
  f('#tp-f-cohort', (v) => re({ cohort: v, res: null, seg: null, led: null }));
  f('#tp-f-order', (v) => re({ order: v, res: null, seg: null, led: null }));
  f('#tp-f-actor', (v) => re({ actor: v }));
  f('#tp-f-need', (v) => re({ need: v }));
  f('#tp-f-axis', (v) => re({ axis: v }));
  const open = (k) => { TP.ch = TP.ch === k && $('#tp-seg') ? TP.ch : k; TP.led = null; TP.lever = null; TP.crit = null; route().then(() => { const s = $('#tp-seg'); if (s) s.scrollIntoView({ block: 'start', behavior: 'instant' }); }); };
  $$('.tp-row').forEach((g) => { g.onclick = () => open(g.dataset.ch); g.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(g.dataset.ch); } }; });
  $$('#tp-table button[data-ch]').forEach((b) => { b.onclick = () => open(b.dataset.ch); });
  $$('[data-act]').forEach((b) => { b.onclick = () => re({ act: b.dataset.act }); });
  $$('[data-exp-crit]').forEach((b) => { b.onclick = async () => {
    const k = b.dataset.expCrit, c = TP.res.summary.criteria.find((x) => x.key === k), ch = TP.res.summary.chapters[c.ch].key;
    if (!TP.exp[k]) {
      try { const s = await api('GET', `/api/tempo/segment?run=${TP.run}&ch=${encodeURIComponent(ch)}&cond=${encodeURIComponent(TP.cond)}&cohort=${encodeURIComponent(TP.cohort)}&order=${encodeURIComponent(TP.order)}`);
        TP.chain = Object.assign({}, TP.chain, s.main.chain); } catch (e) { toast(e.message); return; }
    }
    TP.exp = { ...TP.exp, [k]: !TP.exp[k] }; route(); }; });
  $$('[data-pick-crit]').forEach((b) => { b.onclick = () => re({ crit: b.dataset.pickCrit, lever: null }); });
  const cl = $('#tp-seg-close'); if (cl) cl.onclick = () => re({ ch: null, seg: null, led: null });
  $$('[data-slow]').forEach((b) => { b.onclick = () => tpLedLoad(Number(b.dataset.slow), '', { ch: TP.ch }); });
  f('#tp-led-item', (v) => tpLedLoad(TP.led.idx, v, TP.led.goal ? { goal: TP.led.goal } : { ch: TP.led.chKey }));
  stBind();
  const lv = $('#tp-lv'); if (lv) {
    lv.onchange = () => re({ lever: { v: lv.value, q: '' } });
    const lq = $('#tp-lq'); lq.onchange = () => { TP.lever.q = lq.value; };
    const make = () => {
      const [kind, target, item, stage, qty] = lv.value.split('|'), q = lq.value;
      if (q === '' || Number(q) < 0 || !Number.isInteger(Number(q))) { toast('새 값은 0 이상의 정수로 적어 주세요'); return null; }
      if (Number(q) === Number(qty)) { toast('현재 값과 같아요. 다른 값을 적어 주세요'); return null; }
      ecRunDefaults();
      const v = kind === 'limit' ? { var: '기간 보상 횟수', target, item: null, stage: null, value: q } : kind === 'reward' ? { _kind: 'reward', var: '지급 수량', target, item, stage: null, value: q } : kind === 'price' ? { var: '변환 비용', target, item, stage: null, value: q } : { _kind: 'cost', var: '단계 비용', target, stage: Number(stage), item, value: q };
      const nm = lv.selectedOptions[0].textContent.split(' 현재 ')[0].replace(' · 지급: ', ' 지급 · ').replace(' · 비용: ', ' 비용 · ').replace(' · 교환 가격: ', ' 교환 가격 · ').replace(' · 보상 횟수: ', ' 보상 횟수 · ');
      const hit = EC.custom.find((c) => c.vars.length === 1 && ['var', 'target', 'item', 'stage', 'value'].every((k) => String(c.vars[0][k] ?? '') === String(v[k] ?? '')));
      const c = hit || { key: ecNewKey(), name: `${nm} ${tpN(qty, 0)}→${tpN(q, 0)}`.slice(0, 80), base: null, growth: 'source', systems: [], vars: [ecTagVar(v)] };
      if (!hit) { EC.custom.push(c); ecInvalidatePlan(); ecCustomSave(); }
      return c;
    };
    $('#tp-lcp').onclick = () => { const c = make(); if (c) { toast(`실험 메뉴의 「내 조건」에 담았어요: ${c.name}`); } };
    $('#tp-lgo').onclick = async () => {
      const h = TP.res.head;
      if (h.source.id !== EC.src || h.source.sha !== TP.ov.source.sha) { toast('지금 고른 원본과 이 결과의 원본이 달라요. 원본을 먼저 맞춰 주세요'); return; }
      const c = make(); if (!c) return;
      const base = EC.ov.experiments.find((x) => x.key === h.conds[0].key) || EC.custom.find((x) => x.key === h.conds[0].key);
      if (!base) { toast('기준안 조건을 원본에서 찾을 수 없어요. 실험 메뉴에서 실행해 주세요'); return; }
      const b = $('#tp-lgo'); b.disabled = true; $('#tp-state').hidden = false;
      try {
        await tpStart({ source: EC.src, conditions: [ecStrip(base), ecStrip(c)], cohorts: h.cohorts.map((x) => x.key), orders: h.orders.map((x) => x.key), samples: h.samples, seed: h.seed });
        Object.assign(TP, { cond: c.key, ref: base.key });
      } catch (e) { tpState({ state: 'error', state_name: '오류', error: e.message }); b.disabled = false; }
    };
  }
  tpBindCancel();
  if (!TP.res && TP.run && $('#tp-state')) tpPoll(TP.run);
  if (!$('#tp-planbox')) tpBindCrit();
}
function tpTips() {
  let box = $('#tp-tip');
  if (!box) { box = document.createElement('div'); box.id = 'tp-tip'; box.className = 'tip'; box.hidden = true; document.body.appendChild(box); }
  box.hidden = true;
  $$('[data-tip]').forEach((el) => {
    el.addEventListener('mousemove', (e) => { box.textContent = el.dataset.tip; box.hidden = false; box.style.position = 'fixed'; box.style.left = `${Math.min(e.clientX + 14, innerWidth - 260)}px`; box.style.top = `${Math.min(e.clientY + 14, innerHeight - 110)}px`; });
    el.addEventListener('mouseleave', () => { box.hidden = true; });
  });
}

// ============================================================ 51차 성장 순서표: 성장 목표 하나가 한 줄(시간순). 줄을 누르면 누적 달성 곡선·주간 수령 시점·품목별 수지·교환 양쪽 거래·막힌 표본의 원장·원본 엑셀 행까지 내려간다.
// 수치는 모두 서버(journey.py)가 표본마다 잰 값이다. 화면은 나눗셈(기한 내 달성률 = 기한 내 달성 수 ÷ 전체 N)만 한다.
const ST = { goal: null, d: null, row: null, rowKey: null, err: null };
const stReset = () => Object.assign(ST, { goal: null, d: null, row: null, rowKey: null, err: null });

async function stLoad() {
  if (!ST.goal) { ST.d = null; return; }
  const key = [TP.run, ST.goal, TP.cond, TP.cohort, TP.order, TP.ref || ''].join('|');
  if (ST.d && ST.d._key === key) return;
  ST.err = null;
  try {
    const d = await api('GET', `/api/tempo/step?run=${TP.run}&goal=${encodeURIComponent(ST.goal)}&cond=${encodeURIComponent(TP.cond)}&cohort=${encodeURIComponent(TP.cohort)}&order=${encodeURIComponent(TP.order)}&ref=${encodeURIComponent(TP.ref || '')}`);
    d._key = key; ST.d = d;
  } catch (e) { ST.d = null; ST.err = e.message; }
}
const stReason = (S, k) => (k === 'none' ? '막힌 조건 없음(다음 활동 진행 중)' : S.reasons[k].name);
function stWhy(S, r) {
  if (!r.stalled) return '<span class="muted">멈춘 구간 없음</span>';
  const [k, n] = r.rep.slice().sort((a, b) => b[1] - a[1])[0], t = r.texts.find((x) => x.code === k);
  return `<b>${esc(stReason(S, k))}</b> ${tpN(n, 0)}/${tpN(r.stalled, 0)}명${t ? `<div class="small muted">${esc(t.text)}</div>` : ''}`;
}
function stMiss(r) {
  const s = r.state, x = [];
  if (s.cycle_end) x.push(`첫 회차 종료 ${tpN(s.cycle_end, 0)}`);
  if (s.window) x.push(`기간 끝 ${tpN(s.window, 0)}`);
  if (s.tech) x.push(`<span class="bad">기술 오류 ${tpN(s.tech, 0)}</span>`);
  return `${tpN(r.miss, 0)}${x.length ? `<div class="small muted">${x.join(' · ')}</div>` : ''}`;
}
function stTable(R) {
  const S = R.summary.steps;
  if (!S) return '';
  const cs = R.summary.chapters, c = R.head.conds.find((x) => x.key === R.cond), par = c.parent && R.head.conds.find((x) => x.key === c.parent);
  const rs = R.ref_summary && R.ref_summary.steps ? Object.fromEntries(R.ref_summary.steps.rows.map((r) => [r.key, r])) : null, rn = rs && R.head.conds.find((x) => x.key === R.ref).name;
  const q = (r, k) => `${tpQ(r.time.play, k)}${rs && rs[r.key] ? `<div class="small muted">${rs[r.key].time.play[k] == null ? '미도달' : tpN(rs[r.key].time.play[k], 0)}</div>` : ''}`;
  const chg = (c.changes || []).map((x) => `${esc(x.desc)} ${esc(x.before_name || ecVal(x.before))} → ${esc(x.after_name || ecVal(x.after))}`);
  return `<div class="card" id="st-card"><div class="row"><h2>성장 순서표</h2><span class="small muted">한 줄 = 성장 목표 하나 · 목표 분 순서 · 누적 플레이 분(대기 제외) · 분모는 시작할 때 배정한 전체 표본</span></div>
    <div class="small">경로 <b>${esc(R.head.source.label || R.head.source.name || '')}</b> · 조건 <b>${esc(c.name)}</b>${par ? ` · 부모안 <b>${esc(par.name)}</b>` : ''}${rs ? ` · 옅은 숫자는 견줄 조건 「${esc(rn)}」` : ''}</div>
    ${chg.length ? `<details class="small" id="st-chg"><summary>원본에서 바꾼 값 ${chg.length}개</summary>${chg.join('<br>')}</details>` : ''}
    ${tw(`<table id="st-table"><thead><tr><th class="num">순서</th><th>챕터</th><th>성장 조건</th><th class="num">목표 분</th><th class="num">전체 N</th><th class="num">기한 내 달성률</th><th class="num">달성자 평균</th><th class="num">P50</th><th class="num">P90</th><th class="num">P95</th><th class="num">미달</th><th class="num">경과일 P50 · P90</th><th class="num">직전 목표 뒤 P50</th><th class="num">최장 무투자 P50 · P90</th><th>주요 정체 이유</th></tr></thead><tbody>${S.rows.map((r) => `<tr class="st-row ${ST.goal === r.key ? 'on' : ''}" data-goal="${esc(r.key)}" tabindex="0" role="button">
      <td class="num">${r.no}</td><td class="small">${esc(cs[r.ch].name)}</td><td><b>${esc(r.name)}</b><div class="small muted">${esc(r.cond)}${r.need === 'optional' ? ' · 선택' : ''}</div></td><td class="num">${r.plan == null ? '<span class="na">미설정</span>' : tpN(r.plan, 0)}</td><td class="num">${tpN(r.n, 0)}</td>
      <td class="num">${r.by_plan == null ? '-' : ecP(r.by_plan / r.n)}${rs && rs[r.key] && rs[r.key].by_plan != null ? `<div class="small muted">${ecP(rs[r.key].by_plan / rs[r.key].n)}</div>` : ''}</td><td class="num">${tpMean(r.time.play)}</td><td class="num">${q(r, 'p50')}</td><td class="num">${q(r, 'p90')}</td><td class="num">${q(r, 'p95')}</td><td class="num">${stMiss(r)}</td><td class="num">${tpQ(r.time.day, 'p50')} · ${tpQ(r.time.day, 'p90')}</td>
      <td class="num">${r.since.p50 == null ? '-' : tpN(r.since.p50, 0)}${r.since.rev ? `<div class="small muted">먼저 이룸 ${tpN(r.since.rev, 0)}명</div>` : ''}</td><td class="num">${tpN(r.gap.p50, 0)} · ${tpN(r.gap.p90, 0)}</td><td>${stWhy(S, r)}</td></tr>`).join('')}</tbody></table>`)}
    <div class="small muted">플레이 분은 전투한 시간만 세요. 들어갈 수 있는 전투가 적으면 하루에 쌓이는 분이 줄어 같은 날에 닿아도 분이 작아지니, 빨라졌는지는 경과일로 함께 보세요. 직전 목표 뒤 시간은 표본마다 두 시각의 차이를 구한 뒤 줄 세운 값이에요(분위수끼리 빼지 않아요). 미도달은 관측 기간 안에 그 비율이 이루지 못했다는 뜻이에요. ${esc(S.rule)}.</div>
    ${ST.err ? `<div class="errbox" id="st-err">${esc(ST.err)}</div>` : ''}${ST.d ? stDetail(R) : ''}</div>`;
}
function stFlow(F, cols) {
  if (!F) return '<div class="small muted">이 구간이 있던 표본이 없어요</div>';
  const n = cols.length, move = (r) => r.v.slice(1, n - 1).some((x) => x), spend = (r) => ['enhance', 'train', 'craft', 'paid', 'opened'].some((k) => r.v[cols.findIndex((c) => c[0] === k)]);
  const use = cols.map((c, i) => i).filter((i) => i === 0 || i === n - 1 || F.rows.some((r) => r.v[i]));
  const tb = (rows, id) => tw(`<table id="${id}"><thead><tr><th>품목</th>${use.map((i) => `<th class="num">${esc(cols[i][1])}</th>`).join('')}</tr></thead><tbody>${rows.map((r) => `<tr data-flow-item="${esc(r.item)}"><td>${esc(r.name)}</td>${use.map((i) => `<td class="num">${r.v[i] ? tpN(r.v[i]) : i === 0 || i === n - 1 ? '0' : '-'}</td>`).join('')}</tr>`).join('')}</tbody></table>`);
  const a = F.rows.filter((r) => move(r) && spend(r)), b = F.rows.filter((r) => move(r) && !spend(r));
  return `${a.length ? tb(a, 'st-flow') : '<div class="small muted">이 구간에서 쓴 재화가 없어요</div>'}${b.length ? `<details><summary class="small">쓰지 않고 모이기만 한 품목 ${b.length}개</summary>${tb(b, 'st-flow-idle')}</details>` : ''}
    <div class="small muted">표본 ${tpN(F.n, 0)}명 평균 · 시작 재고 + 들어온 것 − 나간 것 = 기말 재고${F.bad ? ` · <b class="bad">맞지 않는 줄 ${F.bad}개</b>` : '(모든 표본에서 맞음)'} · 품목마다 단위가 달라 더하지 않아요</div>`;
}
// 상자처럼 여러 품목이 드물게 나오는 교환: 한 사람 평균이 0.05개 미만인 품목은 이름만 한 줄로 묶는다(전체 값은 결과 엑셀의 「교환양쪽」)
function stGet(xs) {
  if (!xs.length) return '<span class="muted">재화 없음(상태만 바뀜)</span>';
  const big = xs.filter((x) => x.mean >= 0.05), few = xs.filter((x) => x.mean < 0.05);
  return big.map((x) => `${esc(x.name)} ${tpN(x.mean)}`).join('<br>') + (few.length ? `${big.length ? '<br>' : ''}<span class="small muted">한 사람 평균 0.05개 미만 ${few.length}종: ${few.map((x) => esc(x.name)).join(' · ')}</span>` : '');
}
const stRowBtn = (k, n) => `<button class="link st-src" data-row-key="${esc(k)}">${esc(n)}</button>`;
function stSource() {
  if (!ST.rowKey) return '';
  return `<div class="card" id="st-row"><div class="row"><b>원본 엑셀 행</b><button class="link" id="st-row-close">닫기</button></div>${ST.row.error ? `<div class="errbox">${esc(ST.row.error)}</div>` : ST.row.rows.length ? ST.row.rows.map((r) => `<div class="small"><b>${esc(r.sheet)} ${r.row}행</b> ${r.cells.map(([l, , v]) => `<span class="tag">${esc(l)}</span> ${esc(Array.isArray(v) ? v.join(', ') : typeof v === 'object' ? JSON.stringify(v) : v)}${ST.row.names[v] ? `(${esc(ST.row.names[v])})` : ''}`).join(' · ')}</div>`).join('') : '<div class="small muted">이 키로 적힌 행이 원본에 없어요(시작 상태처럼 엔진이 만든 거래)</div>'}</div>`;
}
function stDetail(R) {
  const D = ST.d, M = D.main, r = M.row, S = R.summary.steps, nm = Object.fromEntries(R.head.conds.map((x) => [x.key, x.name])), ax = TP.axis === 'len' ? 'play' : TP.axis, U = TP_AX[ax][1];
  const line = (P, k, col, dash) => ({ name: nm[k], color: col, dash, pts: ((P.curves || {})[ax] || []).map(([t, n]) => [t, n / P.n]) });
  const top = Math.max(ax === 'play' ? r.plan || 0 : 0, ...((M.curves || {})[ax] || []).map((x) => x[0]), ...(D.ref ? ((D.ref.curves || {})[ax] || []).map((x) => x[0]) : []));
  const wk = M.weekly.filter((w) => w[ax] != null && w[ax] <= top);
  const why = (xs, all) => xs.map(([k, n]) => `<li data-why="${k}"><span class="tag">${esc(stReason(S, k))}</span> <b>${tpN(n, 0)}명</b>${all ? '' : ` (${ecP(n / r.stalled)})`} <span class="muted">${k === 'none' ? '' : esc(S.reasons[k].desc)}</span></li>`).join('');
  return `<div class="card" id="st-detail" data-goal="${esc(D.goal)}"><div class="row"><h3>${r.no}. ${esc(r.name)}</h3><span class="small muted">${esc(r.cond)} · 원본 ${stRowBtn(r.key, r.cell)}</span><button class="link" id="st-close">닫기</button></div>
    ${stSource()}
    <div class="grid2">${tpStep('st-curve', `누적 달성률 · ${wk.length ? '세로 점선은 주간 보상 수령(중앙값)' : '주간 보상 수령 없음'}`, [line(M, D.cond, tpColor(R.head, D.cond, D.ref_key), null), ...(D.ref ? [line(D.ref, D.ref_key, tpColor(R.head, D.ref_key, D.cond), '6 4')] : [])],
      { yMax: 1, yFmt: (v) => `${Math.round(v * 100)}%`, refs: [[0.5, '50%'], [0.9, '90%'], [0.95, '95%']], marks: [...(ax === 'play' && r.plan != null ? [[r.plan, `목표 ${tpN(r.plan, 0)}분`]] : []), ...wk.map((w) => [w[ax], `${w.k}주`, 'soft'])], unit: U, xName: TP_AX[ax][0] })}
    <div><h3>멈춘 까닭 <span class="small muted">가장 긴 무투자 구간의 한가운데 상태 · ${tpN(r.stalled, 0)}명</span></h3><div class="small"><b>대표 원인</b>(합계 = 멈춘 표본)</div><ul class="tp-causes" id="st-rep">${why(r.rep)}</ul>
      <details><summary class="small">겹친 원인까지 모두(합계가 표본 수를 넘을 수 있어요)</summary><ul class="tp-causes" id="st-multi">${why(r.multi, true) || '<li>없음</li>'}</ul></details>
      ${r.texts.length ? `<div class="small">${r.texts.slice(0, 4).map((t) => `${esc(stReason(S, t.code))}: ${esc(t.text)} <b>${tpN(t.n, 0)}명</b>`).join('<br>')}</div>` : ''}
      <div class="small muted">무투자 구간 최장 ${tpN(r.gap.max, 0)}분 · 경과일 P90 ${tpN(r.gap.days, 0)}일 · 이 값은 원인 후보예요. 확인은 한 값만 바꾼 비교로 해요.</div></div></div>
    <h3>직전 목표부터 이 목표까지의 재화 <span class="small muted">${r.since.from_ ? `${esc(r.since.from_)} 다음부터` : '처음부터'} · 이루지 못한 표본은 관측 끝까지</span></h3>${stFlow(M.flow, D.cols)}
    ${M.flow && M.flow.conv.length ? `<h3>교환의 양쪽 거래</h3>${tw(`<table id="st-conv"><thead><tr><th>교환</th><th class="num">한 표본</th><th>낸 것(표본 평균)</th><th>받은 것(표본 평균)</th></tr></thead><tbody>${M.flow.conv.map((c) => `<tr data-conv="${esc(c.key)}"><td>${stRowBtn(c.key, c.name)}</td><td class="num">${tpN(c.n, 0)}/${tpN(M.flow.n, 0)}명</td><td>${c.pay.map((x) => `${esc(x.name)} ${tpN(x.mean)}`).join('<br>') || '-'}</td><td>${stGet(c.get)}</td></tr>`).join('')}</tbody></table>`)}` : ''}
    <h3>오래 멈춘 표본</h3><div class="row small" id="st-slow">${D.slow.map((s) => `<button data-step-slow="${s.idx}" class="${TP.led && TP.led.goal === D.goal && TP.led.idx === s.idx ? 'primary' : ''}" title="${esc(s.text || '')}">#${s.idx} · ${s.at ? `${tpN(s.at[0], 0)}분` : '못 이룸'} · 무투자 ${tpN(s.gap, 0)}분</button>`).join('')}</div>${TP.led && TP.led.goal === D.goal ? tpLedger(TP.led) : ''}</div>`;
}
// 입장 능력치 · 구매 가능 시점 · 규칙 근거와 실제 발동 · 플레이 테스트 후보
function stMore(R) {
  const S = R.summary.steps, d = (t, k, u) => (t[k] == null ? '-' : tpN(t[k], 0) + (u || ''));
  if (!S) return '';
  const gate = S.gates.length ? `<details class="card" id="st-gates" open><summary><b>입장 능력치</b> <span class="small muted">전투 ${S.gates.length}곳</span></summary>${tw(`<table><thead><tr><th>전투</th><th>필요 능력치</th><th class="num">막힌 표본</th><th class="num">부족(중앙)</th><th class="num">입장 조건을 채운 표본</th><th class="num">채운 때 P50 · P90</th><th class="num">막힌 뒤 P50</th></tr></thead><tbody>${S.gates.map((g) => `<tr data-gate="${esc(g.key)}"><td>${stRowBtn(g.key, g.name)}</td><td class="small">${g.need.map((x) => `${esc(x.stat)} ${tpN(x.min, 0)}`).join(' · ')}</td><td class="num">${tpN(g.blocked, 0)}/${tpN(g.n, 0)}명</td><td class="num">${g.short == null ? '-' : tpN(g.short, 0)}</td><td class="num">${tpN(g.opened, 0)}명</td><td class="num">${d(g.open, 'p50')} · ${d(g.open, 'p90')}</td><td class="num">${d(g.wait, 'p50', '분')}</td></tr>`).join('')}</tbody></table>`)}</details>` : '';
  const shop = S.shop.length ? `<details class="card" id="st-shop"><summary><b>교환을 처음 살 수 있게 된 때</b> <span class="small muted">${S.shop.length}개 · 살 수 있었다는 뜻이고 샀다는 뜻이 아니에요</span></summary>${tw(`<table><thead><tr><th>교환</th><th class="num">값</th><th class="num">살 수 있던 표본</th><th class="num">플레이 분 P50 · P90</th><th class="num">경과일 P50</th><th class="num">실제 거래한 표본</th></tr></thead><tbody>${S.shop.map((s) => `<tr data-shop="${esc(s.key)}"><td>${stRowBtn(s.key, s.name)}</td><td class="num">${esc(s.cur_name)} ${tpN(s.price, 0)}</td><td class="num">${tpN(s.n, 0)}/${tpN(s.of, 0)}명</td><td class="num">${d(s.play, 'p50')} · ${d(s.play, 'p90')}</td><td class="num">${d(s.day, 'p50', '일')}</td><td class="num">${tpN((R.fires[s.key] || [0])[0], 0)}명</td></tr>`).join('')}</tbody></table>`)}</details>` : '';
  const ev = (R.evidence || []).length ? `<details class="card" id="st-evidence"><summary><b>규칙 근거와 실제 발동</b> <span class="small muted">${R.evidence.length}개 · 발동 확인 ${R.evidence.filter((e) => e.fired).length}개</span></summary>${tw(`<table><thead><tr><th>규칙</th><th>적용 경로</th><th>근거 상태</th><th>근거값</th><th>출처</th><th>이 실행에서</th><th class="num">발동 표본</th><th class="num">발동한 기록 줄 수</th></tr></thead><tbody>${R.evidence.map((e) => `<tr data-ev-key="${esc(e.key)}" data-ev-status="${esc(e.status)}"><td>${esc(e.name)}<div class="small muted">${esc(e.cell)}</div></td><td class="small">${esc(e.route || '')}</td><td><span class="badge ${{ OFFICIAL: 'v-pass', UNVERIFIED: 'v-fail' }[e.status] || 'v-hold'}">${esc(e.status_name || e.status)}</span></td><td class="small">${esc(e.value || '')} ${esc(e.unit || '')}${e.why ? `<div class="muted">${esc(e.why)}</div>` : ''}</td><td class="small">${/^https:/.test(e.url || '') ? `<a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${esc(e.title || '열기')}</a>` : esc(e.title || '-')}</td><td class="small">${esc(e.stage)}</td><td class="num">${e.who == null ? '-' : `${tpN(e.who, 0)}/${tpN(e.of, 0)}`}</td><td class="num">${e.fired == null ? '-' : tpN(e.fired, 0)}</td></tr>`).join('')}</tbody></table>`)}<div class="small muted">기록 줄 수는 거래·판정 기록의 줄을 센 거예요. 여러 품목이 오간 교환 한 번은 여러 줄이에요.</div></details>` : '';
  const pt = R.candidates.length ? `<details class="card" id="st-play" open><summary><b>직접 플레이해 볼 구간</b> <span class="small muted">오래 멈추거나 재료를 남겨 두는 곳 ${R.candidates.length}개 · 재미있다·없다를 판정하지 않아요</span></summary>${tw(`<table><thead><tr><th>고른 이유</th><th>성장 목표</th><th class="num">무투자 P50 · P90</th><th class="num">시작 분 P50</th><th>대표 원인</th><th>확인할 질문</th></tr></thead><tbody>${R.candidates.map((x) => `<tr data-cand="${esc(x.kind)}"><td>${esc(x.kind_name)}${x.n ? ` ${tpN(x.n, 0)}명` : ''}</td><td>${esc(x.name)}</td><td class="num">${tpN(x.p50, 0)} · ${tpN(x.p90, 0)}</td><td class="num">${tpN(x.at, 0)}</td><td class="small">${x.why.map(([k, n]) => `${esc(stReason(S, k))} ${tpN(n, 0)}`).join(' · ')}</td><td class="small">${esc(x.ask)}</td></tr>`).join('')}</tbody></table>`)}</details>` : '';
  return gate + shop + ev + pt;
}
function stBind() {
  const go = (g) => { ST.goal = ST.goal === g ? null : g; ST.row = ST.rowKey = null; TP.led = null; route().then(() => { const s = $('#st-detail'); if (s) s.scrollIntoView({ block: 'nearest', behavior: 'instant' }); }); };
  $$('.st-row').forEach((x) => { x.onclick = () => go(x.dataset.goal); x.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(x.dataset.goal); } }; });
  const cl = $('#st-close'); if (cl) cl.onclick = () => go(ST.goal);
  const rc = $('#st-row-close'); if (rc) rc.onclick = () => { ST.row = ST.rowKey = null; route(); };
  $$('[data-row-key]').forEach((b) => { b.onclick = async (e) => {
    e.stopPropagation();
    const k = b.dataset.rowKey;
    try { ST.row = await api('GET', `/api/tempo/row?run=${TP.run}&key=${encodeURIComponent(k)}`); } catch (x) { ST.row = { error: x.message, rows: [], names: {} }; }
    ST.rowKey = k; if (!ST.goal && TP.res.summary.steps.rows.length) ST.goal = TP.res.summary.steps.rows[0].key;
    await route(); const s = $('#st-row'); if (s) s.scrollIntoView({ block: 'nearest' }); }; });
  $$('[data-step-slow]').forEach((b) => { b.onclick = () => tpLedLoad(Number(b.dataset.stepSlow), '', { goal: ST.goal }); });
}
