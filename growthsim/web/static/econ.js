// 경제 실험 화면(45차: shell.js의 원본 · 실험 · 결과 세 메뉴 안에서 그린다). 원본 탭(개요·콘텐츠·품목·성장), 실험, 결과.
// 화면은 표시·입력만 한다. 변수 적용·실행·집계는 모두 서버(경제 실험 API, growthsim/econ.py). 결과 수치는 표본 원장에서만 계산한다.
'use strict';

const EC = { src: null, ov: null, job: null, jobState: 'idle', tab: 'table', item: null, t: null,
  sel: null, res: null, growth: null, road: null, ledger: null, cycle: 'all', mode: 'list', keys: null, axes: null,
  run: null, plan: null, poll: null, ledCond: null, ledSample: 0, ledItem: '', sinkOpen: null, dstat: null, tok: 0,
  custom: null, pollJid: null, drill: null, loadNote: null };
const EC_COLORS = ['#2f6db5', '#c2571a', '#2b8a3e', '#8f3fb3', '#b8860b', '#0f8a8a', '#a23b5a', '#5b6770'];
const EC_STATE = { idle: '미실행', running: '실행 중', done: '완료', error: '오류', cancelled: '취소됨' };
const ecN = (v, d = 2) => (v == null ? '-' : Number(v).toFixed(d).replace(/\.?0+$/, (m) => (m.startsWith('.') ? '' : m)));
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
const EC_WHEN = { success: '매 성공', first_success: '계정 첫 성공', cycle_first_success: '회차 첫 성공', success_count_after: '조건부 1회' };
const EC_GROWTH = { none: '추가 성장 없음', selected: '선택한 성장만', source: '원본의 활성 설정 사용' };
// 원본 품목 → 전리품 목록(품목 표에 아직 없는 것) → 키 순서로 이름을 찾는다
const ecIt = (k) => (EC.ov && EC.ov.items.find((i) => i.key === k)) || { key: k, name: ((EC.ov && EC.ov.loot) || []).find((l) => l.item === k)?.name || k };
// 같은 이름 품목 구분: 이름 · 종류 · 지역
const ecItLabel = (k) => { const i = ecIt(k); return `${i.name}${i.cls_name ? ` · ${i.cls_name}` : ''}${i.region_name ? ` · ${i.region_name}` : ''}`; };
const ecVal = (v) => (v == null ? '-' : typeof v === 'object' ? JSON.stringify(v) : String(v));
// 42차: 원본을 바꾸면 이전 원본의 실행·진행 확인·선택 조건·표본·시각·캐시를 모두 비운다(새 원본에 섞이지 않게)
// 45차: 실험 방식(목록/조합)·조합 축·정책 판 표시도 함께 비운다(이전 원본의 축이 새 원본에 남지 않게)
function ecResetSource(id, noRoute) {
  clearTimeout(EC.poll); EC.pollJid = null; EC.tok += 1;
  Object.assign(EC, { src: id, ov: null, job: null, jobState: 'idle', res: null, growth: null, road: null, ledger: null,
    sel: null, t: null, keys: null, run: null, plan: null, custom: null, drill: null, loadNote: null, ledCond: null,
    ledSample: 0, ledItem: '', sinkOpen: null, dstat: null, cycle: 'all', axes: null, mode: 'list', item: null });
  SH.pol = null; SH.polFor = null; SH.dirty = {}; SH.saveErr = null;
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
  if (step === 'result') {
    const j = b || EC.job || localStorage.getItem(ecLS('job'));
    if (j && j !== EC.job) { EC.job = j; EC.res = null; EC.growth = null; EC.road = null; EC.ledger = null; EC.drill = null; }
  }
  const body = { home: ecHome, contents: ecContents, items: ecItems, growth: ecGrowth, exp: ecExp, result: ecResult }[step] || ecHome;
  const html = await body();
  if (gone()) return;
  app().innerHTML = `<div id="ec-body">${html}</div>`;
  ecBind(step);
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
      <div class="small muted">엑셀에 실험 조건 ${o.experiments.length}개가 들어 있어요. 원본의 시간표·지도·보상 정책은 위 원본 탭에 있어요.</div></div>
  </div>`;
}

// ------------------------------------------------------------ 1 콘텐츠
function ecContents() {
  const o = EC.ov;
  const when = EC_WHEN;
  const rows = o.contents.map((c) => `<tr><td>${esc(c.name)}</td><td>${esc(c.kind || '')}</td><td class="num">${ecN(c.minutes, 1)}</td>
    <td>${c.rewards.map((r) => `<div class="small">${esc(when[r.when] || r.when)}${r.chance < 1 ? ` · 확률 ${ecP(r.chance)}` : ''}: ${r.grant.map((g) => `${esc(g.name)} ${g.qty}`).join(', ')}${(r.draws || []).length ? `${r.grant.length ? ' + ' : ''}확률표(${r.rolls}번 뽑기) 평균 ${ecDraws(r).map((d) => `${esc(d.name)} ${ecExp2(d.exp)}`).join(', ')}` : ''}${ecLim(r.limit)}${r.items.length ? ` · ${r.items.map(esc).join(', ')}` : ''}</div>`).join('')}</td>
    <td>${c.open ? '처음부터' : '조건 후'}</td></tr>`).join('');
  return `<h1>콘텐츠 · 생산</h1>
  <div class="row"><label class="f">품목으로 거르기<select id="ec-cf"><option value="">전체</option>${o.items.filter((i) => i.cls !== 'item').map((i) => `<option value="${esc(i.name)}">${esc(i.name)}</option>`).join('')}</select></label>
  <span class="small muted">같은 원본의 <a href="#/source/policy">보상 정책</a> · <a href="#/source/map">지도(조회)</a></span></div>
  ${tw(`<table id="ec-contents"><thead><tr><th>콘텐츠</th><th>유형</th><th class="num">성공 분</th><th>지급(한 번 성공)</th><th>열림</th></tr></thead><tbody>${rows}</tbody></table>`)}
  ${(o.conversions || []).length ? `<h2>교환 · 개봉 · 분해 <span class="small muted">${o.conversions.length}개</span></h2>
  ${tw(`<table id="ec-convs"><thead><tr><th>이름</th><th>종류</th><th>넣는 것</th><th>받는 것</th><th>한도</th><th>근거</th></tr></thead><tbody>${o.conversions.map((c) => `<tr data-conv="${esc(c.key)}"><td>${esc(c.name)}</td><td>${esc(c.kind || '')}</td><td class="small">${c.inputs.map((x) => `${esc(x.name)} ${x.qty}`).join(' + ')}</td><td class="small">${c.outputs.map((x) => `${esc(x.name)} ${x.qty}`).concat(ecDraws(c).map((x) => `${esc(x.name)} 평균 ${ecExp2(x.exp)}`)).join(', ')}</td><td class="small">${esc(ecLim(c.limit).replace(' · ', '') || '없음')}</td><td class="small muted">${esc(c.basis || '')}</td></tr>`).join('')}</tbody></table>`)}` : ''}`;
}

// ------------------------------------------------------------ 2 재화·재료
function ecItems() {
  const o = EC.ov;
  const grp = {};
  o.items.forEach((i) => { (grp[i.cls_name] = grp[i.cls_name] || []).push(i); });
  return `<h1>품목 · 재화·재료</h1><div class="small muted">어디서 얻고 어디에 쓰는지 경로는 <a href="#/source/map">지도(조회)</a>에서 봐요.</div>
  ${Object.entries(grp).map(([g, its]) => `<h2>${esc(g)} <span class="small muted">${its.length}개</span></h2>
    ${tw(`<table class="ec-items"><thead><tr><th>이름</th><th class="num" title="지급 규칙 + 교환·개봉·분해">얻는 곳</th><th class="num" title="켜진 성장 항목 + 교환. 꺼 둔 성장은 따로 표시">쓰는 곳</th><th class="num">보유 한도</th></tr></thead><tbody>
    ${its.map((i) => `<tr data-item-name="${esc(i.name)}"><td>${esc(i.name)}</td><td class="num">${i.sources}</td><td class="num">${i.uses}${i.uses_off ? ` <span class="small muted">(꺼 둔 성장 ${i.uses_off})</span>` : ''}</td><td class="num">${i.cap == null ? '-' : i.cap}</td></tr>`).join('')}</tbody></table>`)}`).join('')}`;
}

// ------------------------------------------------------------ 3 성장
// 47차: 단계마다 자료 상태(공식 확인·가정 적용)와 근거를 함께 보인다(상태가 있는 원본만 칸을 더한다)
const EC_STATUS = { official: '공식 확인', assumed: '가정 적용', partial: '일부 확인', needs_input: '추가 입력 필요', no_calc: '계산 불가', out_of_scope: '적용 범위 외' };
function ecStageTable(s) {
  const st1 = s.stages.some((st) => st.status);
  return tw(`<table class="ec-stage"><thead><tr><th>단계</th><th class="num">투자 가능 분</th><th>비용</th>${st1 ? '<th>자료 상태</th><th>근거</th>' : ''}</tr></thead><tbody>
      ${s.stages.map((st) => `<tr><td>${esc(st.name || `${st.target} ${st.stage}단계`)}</td><td class="num">${st.minutes == null ? '-' : ecN(st.minutes, 0)}</td><td>${st.cost.map((c) => `${esc(c.name)} ${c.qty}`).join(' + ') || '<span class="muted">-</span>'}</td>${st1 ? `<td><span class="badge ${st.status === 'official' ? 'v-pass' : 'v-warn'}" data-status="${esc(st.status || '')}">${esc(EC_STATUS[st.status] || '-')}</span></td><td class="small">${esc(st.note || '')}</td>` : ''}</tr>`).join('')}</tbody></table>`);
}
function ecGrowth() {
  const o = EC.ov;
  const groups = {};
  o.existing_growth.forEach((g) => { groups[g.group] = (groups[g.group] || 0) + 1; });
  const sys = o.systems.map((s) => `<div class="card ec-sys" data-sys="${esc(s.key)}"><div class="row"><h3>${esc(s.name)}</h3>
      <span class="badge ${s.enabled ? 'v-pass' : 'v-none'}">${s.enabled ? '사용' : '끔(소비 0)'}</span>
      <span class="small muted">${esc(s.cls || '')} · ${s.scope === 'account' ? '계정' : '캐릭터마다'} · 회차 진입 때 ${s.carry === 'reset' ? '초기화' : '유지'} · 성능 효과 ${s.effects_on ? '적용' : '없음(경제만)'}</span></div>
    ${s.desc ? `<div class="small">${esc(s.desc)}</div>` : ''}
    ${s.targets.map((t) => `<div class="small">대상: <b>${esc(t.name)}</b> (${esc(t.slot || '')}) · 단계 ${t.start}→${t.max}${t.swap ? ` · ${esc(t.swap)}` : ''}</div>`).join('')}
    ${ecStageTable(s)}</div>`).join('');
  const gl = (o.goals_list || []), pl = (o.play_goals || []);
  const goalT = (xs, id, cap) => `<details id="${id}"><summary class="small">${cap} ${xs.length}개</summary>${tw(`<table><thead><tr><th>이름</th><th>설명</th></tr></thead><tbody>${xs.map((g) => `<tr><td>${esc(g.name || g.key)}</td><td class="small">${esc(g.desc || '')}</td></tr>`).join('')}</tbody></table>`)}</details>`;
  return `<h1>성장</h1>
  <div class="small muted">회차·누적 시간 순서는 <a href="#/source/time">시간표</a>에서 봐요.</div>
  <h2>목표 <span class="small muted">성장목표 ${gl.length} · 행동목표 ${pl.length} (관측만 해요)</span></h2>${goalT(gl, 'ec-goals', '성장목표')}${goalT(pl, 'ec-plays', '행동목표')}
  <h2>신규 성장 시스템 <span class="small muted">${o.counts.systems}개 · 대상 ${o.counts.targets} · 단계 ${o.counts.stages}</span></h2>${sys || '<p class="muted">이 원본에는 성장 시스템 표가 없어요(구버전 원본). 기존 성장만으로도 실험할 수 있어요.</p>'}
  <h2>기존 성장 <span class="small muted">${o.counts.existing_growth}개 항목</span></h2>
  <div class="row">${Object.entries(groups).map(([g, n]) => `<span class="badge v-none">${esc(g)} ${n}</span>`).join('')}</div>
  <details><summary class="small">기존 성장 항목 전체 보기</summary>${tw(`<table><thead><tr><th>이름</th><th>종류</th><th>비용</th></tr></thead><tbody>${o.existing_growth.map((g) => `<tr><td>${esc(g.name)}</td><td>${esc(g.group)}</td><td>${g.cost.map((c) => `${esc(c.name)} ${c.qty}`).join(' + ')}</td></tr>`).join('')}</tbody></table>`)}</details>`;
}

// ------------------------------------------------------------ 4 실험
function ecRunDefaults() {
  if (!EC.run) EC.run = clone(EC.ov.run);
  if (!EC.keys) EC.keys = EC.ov.experiments.map((c) => c.key);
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
      EC.loadNote = `지도에서 고른 「${ct.name} · ${ecIt(pre.item).name}」(현재 ${gi.qty})으로 새 조건을 만들었어요. 새 수량을 넣고 실행 수를 확인하세요.`;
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

// 변수 대상 키 → 화면 이름(내부 키를 이름 대신 보이지 않게). 모르는 키는 그대로
function ecTargetName(k) {
  if (!k) return '';
  const o = EC.ov;
  const hit = o.contents.find((c) => c.key === k) || o.systems.find((s) => s.key === k) || o.systems.flatMap((s) => s.targets).find((t) => t.key === k)
    || (o.conversions || []).find((c) => c.key === k) || o.items.find((i) => i.key === k);
  if (hit) return hit.name;
  const ct = o.contents.find((c) => c.rewards.some((r) => r.rule === k));
  return ct ? `${ct.name} 보상` : k;
}

function ecVarText(v) {
  if (v.var === '지급 수량') {
    const ct = EC.ov.contents.find((c) => c.rewards.some((r) => r.rule === v.target));
    return `${ct ? ct.name : v.target} 보상 ${ecIt(v.item).name} → ${v.value}`;
  }
  if (v.var === '단계 비용') {
    const st = EC.ov.systems.flatMap((s) => s.stages).find((x) => x.key === `${v.target}@${v.stage}`);
    return `${st ? st.name : `${v.target} ${v.stage}단계`} ${ecIt(v.item).name} 비용 → ${v.value}`;
  }
  if (v.var === '가정값') {
    const a = (EC.ov.assumptions || []).find((x) => x.key === v.target);
    return `가정 ${a ? a.name : v.target} → ${v.value}`;
  }
  if (v.var === '전리품 가정') {
    const l = (EC.ov.loot || []).find((x) => x.content === v.target && x.item === v.item);
    return `전리품 ${l ? `${l.content_name} · ${l.name}` : v.item} → ${v.value}`;
  }
  const nm = ecTargetName(v.target);
  return `${v.var}${v.target ? ` ${nm}` : ''}${v.item ? `/${ecIt(v.item).name}` : ''} = ${v.var === '지급 품목' ? ecIt(v.value).name : v.value}`;
}

function ecChangeRow(v, ci, vi) {
  const o = EC.ov, p = `${ci}.${vi}`;
  if (v._kind === 'reward') {
    const ct = o.contents.find((c) => c.key === v._content) || o.contents.find((c) => c.rewards.some((r) => r.rule === v.target));
    const opts = ct ? ct.rewards.flatMap((r) => r.grant.map((g) => ({ r, g }))) : [];
    const cur = opts.find((x) => x.r.rule === v.target && x.g.item === v.item);
    return `<div class="row ec-chg" data-chg="${p}" data-kind="reward"><span class="small">콘텐츠 보상</span>
      <select data-c="content">${o.contents.filter((c) => c.rewards.some((r) => r.grant.length)).map((c) => `<option value="${esc(c.key)}" ${ct && c.key === ct.key ? 'selected' : ''}>${esc(c.name)}${c.region_name ? ` · ${esc(c.region_name)}` : ''}</option>`).join('')}</select>
      <select data-c="grant">${opts.map((x) => `<option value="${esc(x.r.rule)}|${esc(x.g.item)}" ${cur && x === cur ? 'selected' : ''}>${esc(EC_WHEN[x.r.when] || x.r.when)} · ${esc(ecItLabel(x.g.item))} · 현재 ${x.g.qty}</option>`).join('')}</select>
      <label class="small">새 수량<input type="number" data-c="value" min="0" value="${esc(v.value ?? (cur ? cur.g.qty : ''))}"></label>
      <span class="small muted ec-cur">현재 ${cur ? cur.g.qty : '-'}</span><button class="link" data-del-chg="${p}">빼기</button></div>`;
  }
  if (v._kind === 'cost') {
    const sysL = o.systems.filter((s) => s.stages.some((x) => !x.disabled));
    const stages = sysL.flatMap((s) => s.stages.filter((x) => !x.disabled).map((x) => ({ s, x })));
    const cur = stages.find((y) => y.x.key === `${v.target}@${v.stage}`) || stages[0];
    const costs = cur ? cur.x.cost : [];
    const cc = costs.find((c) => c.item === v.item) || costs[0];
    return `<div class="row ec-chg" data-chg="${p}" data-kind="cost"><span class="small">성장 비용</span>
      <select data-c="stage">${stages.map((y) => `<option value="${esc(y.x.key)}" ${cur && y.x.key === cur.x.key ? 'selected' : ''}>${esc(y.s.name)} · ${esc(y.x.name)}</option>`).join('')}</select>
      <select data-c="item">${costs.map((c) => `<option value="${esc(c.item)}" ${cc && c.item === cc.item ? 'selected' : ''}>${esc(ecItLabel(c.item))} · 현재 ${c.qty}</option>`).join('')}</select>
      <label class="small">새 비용<input type="number" data-c="value" min="0" value="${esc(v.value ?? (cc ? cc.qty : ''))}"></label>
      <span class="small muted ec-cur">현재 ${cc ? cc.qty : '-'}</span><button class="link" data-del-chg="${p}">빼기</button></div>`;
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
      <td class="num">${m.base_qty ?? '-'} → <b>${x.qty ?? '-'}</b></td><td class="small">${esc(pl)}</td><td><span class="badge ${cls}" data-verdict="${esc(x.verdict)}">${esc(x.verdict)}</span></td><td class="small muted">${esc(x.why || '')}</td></tr>`);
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
  const list = o.experiments.map((c) => `<tr><td><input type="checkbox" data-exp="${esc(c.key)}" ${EC.keys.includes(c.key) ? 'checked' : ''}></td>
    <td class="ec-cname" title="${esc(c.name)}">${esc(c.name)}</td><td class="small ec-cgrow">${esc(ecGrowthLabel(c))}</td><td class="small">${esc(c.prod || '')}</td><td class="small">${esc(c.cons || '')}</td>
    <td class="small muted">${c.vars.map((v) => esc(ecVarText(v))).join('; ') || '기준 그대로'}</td>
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
  return `<h1>실험</h1>
  <div class="tabs" role="tablist"><button data-mode="list" class="${EC.mode === 'list' ? 'on' : ''}">엑셀 실험 조건</button><button data-mode="combo" class="${EC.mode === 'combo' ? 'on' : ''}">조합 만들기</button></div>
  ${EC.mode === 'list' ? `<div class="row"><button class="link" id="ec-all">모두</button><button class="link" id="ec-none">모두 해제</button><span class="small muted">엑셀 「실험조건」·「실험변수」 표에서 읽었어요.</span></div>
    ${tw(`<table id="ec-explist"><thead><tr><th></th><th>실험 조건</th><th>추가 성장</th><th>생산</th><th>소비</th><th>바뀌는 변수</th><th></th></tr></thead><tbody>${list}</tbody></table>`)}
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
  <div class="row"><button id="ec-preview">실행 수 확인</button><button class="primary" id="ec-run">실행</button>
    <span class="badge" id="ec-state" data-state="${EC.jobState}">${EC_STATE[EC.jobState]}</span><span class="small" id="ec-progress"></span></div>
  ${plan}${pv}`;
}

function ecBody() {
  const r = EC.run;
  const b = { source: EC.src, mode: EC.mode, run: { samples: r.samples, seed: r.seed, minutes: r.minutes, days: r.days ?? null, bins: r.bins, cohorts: r.cohorts, orders: r.orders } };
  if (EC.mode === 'list') {
    if (EC.custom && EC.custom.length) {
      const strip = (c) => ({ key: c.key, name: c.name, prod: c.prod || null, cons: c.cons || null, growth: c.growth || 'source',
        systems: c.systems || [], base: c.base || null,
        vars: c.vars.map((v) => ({ var: v.var, target: v.target ?? null, item: v.item ?? null, stage: v.stage ?? null, value: v.value == null ? null : String(v.value) })) });
      b.conditions = EC.ov.experiments.filter((c) => EC.keys.includes(c.key)).map(strip).concat(EC.custom.map(strip));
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
  $$('[data-go]').forEach((a) => { a.onclick = null; });
  if (step === 'contents') {
    const f = $('#ec-cf'); if (f) f.onchange = () => { const v = f.value; $$('#ec-contents tbody tr').forEach((tr) => { tr.style.display = !v || tr.textContent.includes(v) ? '' : 'none'; }); };
  }
  if (step === 'exp') {
    const rer = () => { ecReadForm(); route(); };
    $$('[data-mode]').forEach((b) => { b.onclick = () => { ecReadForm(); EC.mode = b.dataset.mode; EC.plan = null; route(); }; });
    const all = $('#ec-all'); if (all) all.onclick = () => { EC.keys = EC.ov.experiments.map((c) => c.key); EC.plan = null; route(); };
    const none = $('#ec-none'); if (none) none.onclick = () => { EC.keys = []; EC.plan = null; route(); };
    $$('[data-exp]').forEach((x) => { x.onchange = () => { ecInvalidatePlan(); ecReadForm(); }; });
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
