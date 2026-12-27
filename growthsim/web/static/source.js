// 45차 원본 탭: 시간표 · 지도(조회 전용) · 보상 정책(웹 편집 ↔ 엑셀 받기/올리기, 3자 비교).
// 화면은 표시·입력만 한다. 시간표·지도는 경제 실험 개요(/api/econ/overview, 지금 고른 엑셀)만 읽고 쓰기 요청을 보내지 않는다.
// 정책 판정·판 관리·엑셀 쓰기는 모두 서버(서버 정책 API, growthsim/source_policy.py · reward_policy.py).
'use strict';

const SP = { view: null, viewFor: null, ver: null, edits: {}, preview: null, choices: {}, conflict: null, msg: null,
  open: {}, filter: '', hist: null, stud: null };
const SP_SHOWN = { pol_plans: ['goal', 'min', 'max', 'forbid', 'note'] };
const SP_KIND = { same: '같음', excel: '엑셀만 바뀜', web: '웹만 바뀜', conflict: '양쪽이 다르게 바뀜', row_add: '엑셀에 새 행',
  web_add: '웹에만 있는 새 행', both_deleted: '양쪽에서 지움', delete_vs_modify: '한쪽은 지우고 한쪽은 고침',
  web_delete: '웹에서 지움', row_delete: '엑셀에서 지움', unknown_base: '기준 판을 몰라 고를 것' };
const SP_NEED = ['conflict', 'delete_vs_modify', 'unknown_base'];

async function viewSource(sub, rest) {
  const tok = ++EC.tok;
  const gone = () => tok !== EC.tok || currentPage() !== 'source';
  if (!EC.ov || EC.ov.source.id !== EC.src) {
    app().innerHTML = '<p class="muted">원본을 읽는 중…</p>';
    let ov;
    try { ov = await api('GET', `/api/econ/overview?source=${encodeURIComponent(EC.src)}`); }
    catch (e) { if (gone()) return; EC.ov = null; app().innerHTML = `<div class="errbox" id="ec-err"><b>${esc(e.message)}</b><div class="small">위 상태 줄에서 다른 파일을 고르거나, 엑셀의 오류 칸을 고쳐 다시 올리세요.</div></div>`; return; }
    if (gone()) return;
    EC.ov = ov; EC.keys = null; EC.run = null; EC.plan = null;
  }
  if (sub === 'time') { app().innerHTML = srcTime(); srcBindTime(); return; }
  if (sub === 'map') { app().innerHTML = srcMap(rest || []); srcBindMap(); return; }
  if (sub === 'policy') { await srcPolicy(rest || [], gone); }
  if (sub === 'status') {
    if (!EC.dstat || EC.dstat.for !== EC.src) {
      app().innerHTML = '<p class="muted">자료 상태를 읽는 중…</p>';
      const d = await api('GET', `/api/econ/status?source=${encodeURIComponent(EC.src)}`);
      if (gone()) return;
      EC.dstat = { for: EC.src, d, q: '', area: '', st: '', run: '' };
    }
    app().innerHTML = srcStatus(); srcBindStatus();
  }
}

// ------------------------------------------------------------ 47차 자료 상태(조회 전용): 공식 DB 전체 행 · 상태 · 실행 여부 · 제외 사유
const DS_MAX = 300;
function srcStatus() {
  const S = EC.dstat, d = S.d;
  if (!d.available) return `<h1>자료 상태</h1><p class="muted" id="ds-none">${esc(d.reason || '자료 상태 목록이 없어요')}</p>`;
  const L = d.labels, keys = Object.keys(L);
  const sum = Object.entries(d.summary).map(([a, x]) => `<tr data-area="${esc(a)}"><td>${esc(a)}</td><td class="num">${x.total}</td><td class="num">${x.runnable}</td>${keys.map((k) => `<td class="num">${x[k]}</td>`).join('')}</tr>`).join('');
  return `<h1>자료 상태 <span class="small muted">공식 DB 전체 · 조회 전용</span></h1>
  <div class="small muted">공식 확인 = 공식 공개 자료 값 그대로 · 가정 적용 = 공식 값이 없어 실험 가정으로 채움 · 일부 확인 = 일부 공식 + 일부 가정. 공식 값은 덮어쓰지 않아요.</div>
  ${tw(`<table id="ds-sum"><thead><tr><th>영역</th><th class="num">전체</th><th class="num">실행 가능</th>${keys.map((k) => `<th class="num">${esc(L[k])}</th>`).join('')}</tr></thead><tbody>${sum}</tbody></table>`)}
  <div class="row">
    <label class="f">찾기<input type="search" id="ds-q" placeholder="이름·사유 일부" value="${esc(S.q)}"></label>
    <label class="f">영역<select id="ds-area"><option value="">전체</option>${Object.keys(d.summary).map((a) => `<option ${a === S.area ? 'selected' : ''}>${esc(a)}</option>`).join('')}</select></label>
    <label class="f">상태<select id="ds-st"><option value="">전체</option>${keys.map((k) => `<option value="${k}" ${k === S.st ? 'selected' : ''}>${esc(L[k])}</option>`).join('')}</select></label>
    <label class="f">실행<select id="ds-run"><option value="">전체</option><option value="y" ${S.run === 'y' ? 'selected' : ''}>실행 가능만</option><option value="n" ${S.run === 'n' ? 'selected' : ''}>실행에 안 쓰는 행만</option></select></label>
  </div>
  <div id="ds-rows">${srcStatusRows()}</div>
  <h2>정규화 전후 <span class="small muted">${d.normalize.length}건 · 별칭·지급 단위·변환을 강제로 합치지 않고 전후를 남겨요</span></h2>
  ${tw(`<table id="ds-norm"><thead><tr><th>종류</th><th>전</th><th>후</th><th>근거</th></tr></thead><tbody>${d.normalize.map((x) => `<tr><td>${esc(x.kind)}</td><td>${esc(x.before)}</td><td>${esc(x.after)}</td><td class="small">${esc(x.basis)}</td></tr>`).join('')}</tbody></table>`)}
  <h2>실험 가정값 <span class="small muted">${d.assumptions.length}개 · 공식 값이 아님</span></h2>
  ${tw(`<table id="ds-asm"><thead><tr><th>가정</th><th>낮음</th><th>기준</th><th>높음</th><th>근거</th><th>적용 범위</th><th></th></tr></thead><tbody>${d.assumptions.map((a) => `<tr><td>${esc(a.what)}</td><td>${esc(String(a.low))}</td><td><b>${esc(String(a.base))}</b></td><td>${esc(String(a.high))}</td><td class="small">${esc(a.why)}</td><td class="small">${esc(a.scope || '')}</td><td>${a.editable ? `<button class="link" data-asm-exp="${esc(a.key)}">이 가정을 바꿔 실험</button>` : '<span class="small muted">표시용</span>'}</td></tr>`).join('')}</tbody></table>`)}
  <div class="small muted">엑셀에서 바꾸려면 원본 엑셀의 「가정값」 시트 「적용값」에 적어 올리세요. 비우면 기준값으로 되돌아가요.</div>
  ${srcReview(d)}
  <h2>원본에 넣지 않은 묶음 <span class="small muted">${d.excluded.length}건</span></h2>
  ${tw(`<table id="ds-excl"><thead><tr><th>영역</th><th>대상</th><th>상태</th><th>사유</th><th>필요한 입력</th></tr></thead><tbody>${d.excluded.map((e) => `<tr><td>${esc(e.area)}</td><td>${esc(e.subject)}</td><td>${esc(L[e.status] || e.status)}</td><td class="small">${esc(e.reason)}</td><td class="small">${esc(e.need || '-')}</td></tr>`).join('')}</tbody></table>`)}`;
}
// 성장 시스템 검토 · 공식 검산(가정 없음). 둘 다 생성기가 만든 결과를 그대로 보인다
const srcQty = (m) => Object.entries(m || {}).map(([k, v]) => `${k} ${v >= 1 ? ecN(v, 1) : ecExp2(v)}`).join(', ');
function srcReview(d) {
  const L = d.labels, G = d.growth_review || [], O = d.official;
  return `${G.length ? `<h2>성장 시스템 검토 <span class="small muted">${G.length}개</span></h2>
  ${tw(`<table id="ds-growth"><thead><tr><th>성장 시스템</th><th>상태</th><th>실행</th><th>계산하는 범위와 이유</th><th>더 필요한 입력</th></tr></thead><tbody>${G.map((g) => `<tr data-st="${esc(g.status)}"><td>${esc(g.name)}</td><td><span class="badge ${g.status === 'official' ? 'v-pass' : g.status === 'needs_input' || g.status === 'out_of_scope' ? 'v-none' : 'v-warn'}">${esc(L[g.status])}</span></td><td class="small">${esc(g.mode)}</td><td class="small">${esc(g.reason)}</td><td class="small">${esc(g.need || '-')}</td></tr>`).join('')}</tbody></table>`)}` : ''}
  ${O ? `<h2>공식 검산 <span class="small muted">공식 확인값만 · 실험 가정을 쓰지 않아요 · 같은 내용의 엑셀: packs/workbook/heroes_kr_official_47.xlsx</span></h2>
  <div class="small">${Object.entries(O.scope).map(([k, [a, n]]) => `${esc(k)} ${a}/${n}`).join(' · ')}</div>
  <details id="ds-official"><summary class="small">단계별 기대 비용 ${O.stages.length}개 보기</summary>${tw(`<table><thead><tr><th>단계</th><th class="num">성공 확률</th><th class="num">기대 시도</th><th>기대 비용(한 단계)</th><th>+0부터 누적 기대 비용</th></tr></thead><tbody>${O.stages.map((s) => `<tr><td>${esc(s.name)}</td><td class="num">${s.rate == null ? '-' : ecP(s.rate)}</td><td class="num">${s.tries == null ? '-' : ecN(s.tries, 2)}</td><td class="small">${s.expected ? esc(srcQty(s.expected)) : `<span class="muted">보류: ${esc(s.hold)}</span>`}</td><td class="small">${s.total ? esc(srcQty(s.total)) : s.total_hold ? `<span class="muted">보류: ${esc(s.total_hold)}</span>` : '-'}</td></tr>`).join('')}</tbody></table>`)}</details>
  ${tw(`<table id="ds-held"><thead><tr><th>계산을 보류한 것</th><th>이유</th><th>필요한 입력</th></tr></thead><tbody>${O.held.map((h) => `<tr><td>${esc(h.what)}</td><td class="small">${esc(h.reason)}</td><td class="small">${esc(h.need)}</td></tr>`).join('')}</tbody></table>`)}` : ''}`;
}
function srcStatusRows() {
  const S = EC.dstat, d = S.d, L = d.labels;
  const rows = d.rows.filter((r) => (!S.area || r.area === S.area) && (!S.st || r.status === S.st)
    && (!S.run || (S.run === 'y') === !!r.runnable) && (!S.q || `${r.name} ${r.reason} ${r.need} ${r.group}`.includes(S.q)));
  const shown = rows.slice(0, DS_MAX);
  return `<div class="small" id="ds-count" data-n="${rows.length}">${rows.length}행${rows.length > DS_MAX ? ` · 앞 ${DS_MAX}행만 표시(찾기·필터로 좁히세요)` : ''}</div>
  ${tw(`<table id="ds-table"><thead><tr><th>영역</th><th>이름</th><th>구분</th><th>상태</th><th>실행</th><th>사유</th><th>필요한 입력</th></tr></thead><tbody>
  ${shown.map((r) => `<tr data-st="${esc(r.status)}" data-run="${r.runnable ? 1 : 0}"><td class="nowrap">${esc(r.area)}</td><td>${esc(r.name)}</td><td class="small">${esc(r.group || '')}</td><td><span class="badge ${r.status === 'official' ? 'v-pass' : r.runnable ? 'v-warn' : 'v-none'}">${esc(L[r.status])}</span></td><td class="nowrap">${r.runnable ? '예' : '아니오'}</td><td class="small">${esc(r.reason)}</td><td class="small">${esc(r.need || '-')}</td></tr>`).join('')}</tbody></table>`)}`;
}
function srcBindStatus() {
  const S = EC.dstat;
  if (!S.d.available) return;
  const upd = () => { $('#ds-rows').innerHTML = srcStatusRows(); };
  $('#ds-q').oninput = (e) => { S.q = e.target.value.trim(); upd(); };
  $('#ds-area').onchange = (e) => { S.area = e.target.value; upd(); };
  $('#ds-st').onchange = (e) => { S.st = e.target.value; upd(); };
  $$('[data-asm-exp]').forEach((b) => { b.onclick = () => { sessionStorage.setItem('ec:prefill', JSON.stringify({ src: EC.src, assume: b.dataset.asmExp })); location.hash = '#/exp'; }; });
  $('#ds-run').onchange = (e) => { S.run = e.target.value; upd(); };
}

// ------------------------------------------------------------ 시간표(회차 · 누적 시간)
function srcTime() {
  const rows = EC.ov.timetable || [];
  if (!rows.length) return '<h1>시간표</h1><p class="muted" id="src-time-empty">이 원본에는 로드맵(시간표) 시트가 없어요.</p>';
  const cyc = {};
  rows.forEach((r) => { (cyc[r.cycle] = cyc[r.cycle] || []).push(r); });
  return `<h1>시간표 <span class="small muted">${rows.length}단계 · 회차 ${Object.keys(cyc).length}개 · 조회 전용</span></h1>
  <div class="row"><label class="f">콘텐츠·단계 찾기<input type="search" id="src-time-q" placeholder="이름 일부"></label></div>
  ${Object.entries(cyc).map(([c, rs]) => `<h2>${esc(c)}회차 <span class="small muted">${rs.length}단계 · 누적 ${ecN(rs[0].minutes, 0)}~${ecN(rs[rs.length - 1].minutes, 0)}분</span></h2>
    ${tw(`<table class="src-time" data-cycle="${esc(c)}"><thead><tr><th class="num">누적 분</th><th>단계</th><th>이름</th><th>지역</th><th>의도</th><th>선택</th><th>열리는 콘텐츠</th>${rs.some((r) => r.supply) ? '<th class="num">예상 일수(가정)</th><th>반복 콘텐츠</th><th>신규 성장 · 투자 가능</th><th>주요 공급</th><th>주요 소비</th><th>보상 정책</th>' : ''}<th>칸</th></tr></thead><tbody>
    ${rs.map((r) => `<tr data-step="${esc(r.key)}"><td class="num">${ecN(r.minutes, 0)}</td><td class="small">${esc(r.level || '')}</td><td>${esc(r.name || '')}</td><td class="small">${esc(r.region_name || '')}</td>
      <td class="small">${esc(r.intent || '')}</td><td class="small">${esc(r.choice || '')}</td>
      <td class="small">${(r.contents || []).map((c2) => `<a href="#/source/map/${encodeURIComponent(c2.key)}">${esc(c2.name)}</a>`).join(', ') || '-'}</td>${rs.some((x) => x.supply) ? `<td class="num">${r.days ?? '-'}</td><td class="small">${esc(r.repeat || '')}</td><td class="small">${esc([r.systems, r.invest].filter(Boolean).join(' · '))}</td><td class="small">${esc(r.supply || '')}</td><td class="small">${esc(r.sink || '')}</td><td class="small">${esc(r.policy || '')}</td>` : ''}<td class="small muted">${esc(r.cell || '')}</td></tr>`).join('')}</tbody></table>`)}`).join('')}`;
}
function srcBindTime() {
  const q = $('#src-time-q'); if (q) q.oninput = () => { const v = q.value.trim(); $$('.src-time tbody tr').forEach((tr) => { tr.style.display = !v || tr.textContent.includes(v) ? '' : 'none'; }); };
}

// ------------------------------------------------------------ 지도(조회 전용): 종류 → 지역 → 콘텐츠 → 보상 → 품목 → 쓰는 곳
function srcConsumers(item) {
  const o = EC.ov, out = [];
  o.existing_growth.forEach((g) => g.cost.forEach((c) => { if (c.item === item) out.push({ kind: '기존 성장', group: g.group, name: g.name, qty: c.qty }); }));
  o.systems.forEach((s) => s.stages.forEach((st) => st.cost.forEach((c) => { if (c.item === item) out.push({ kind: '성장 시스템', group: s.name, name: st.name || `${st.target} ${st.stage}단계`, qty: c.qty, minutes: st.minutes }); })));
  (o.conversions || []).forEach((c) => c.inputs.forEach((x) => { if (x.item === item) out.push({ kind: c.kind || '교환', group: '교환 · 개봉', name: c.name, qty: x.qty }); }));
  return out;
}
function srcSources(item) {
  const out = [];
  EC.ov.contents.forEach((c) => c.rewards.forEach((r) => r.grant.forEach((g) => { if (g.item === item) out.push({ content: c, r, g }); })));
  // 확률표(채광 등)와 교환·상자 개봉·분해도 얻는 곳이다. 확률표는 한 번 실행의 평균 수량
  EC.ov.contents.forEach((c) => c.rewards.forEach((r) => ecDraws(r).forEach((d) => { if (d.item === item) out.push({ content: c, r, avg: d.exp }); })));
  (EC.ov.claims || []).forEach((c) => c.grant.concat(...c.choose).forEach((x) => { if (x.item === item) out.push({ claim: c, qty: x.qty }); }));    // 52차: 임무·미션·달성 보상
  (EC.ov.conversions || []).forEach((c) => {
    c.outputs.forEach((x) => { if (x.item === item) out.push({ conv: c, qty: x.qty }); });
    ecDraws(c).forEach((d) => { if (d.item === item) out.push({ conv: c, avg: d.exp }); });
  });
  return out;
}
const srcConvIn = (c) => c.inputs.map((x) => `${x.name} ${ecQ(x.qty)}`).join(' + ');
const SRC_WHEN = EC_WHEN;

function srcMap(rest) {
  const o = EC.ov;
  const [ck, ik] = rest.map((x) => (x ? decodeURIComponent(x) : x));
  const sel = o.contents.find((c) => c.key === ck) || null;
  const kinds = {};
  o.contents.forEach((c) => { const k = c.kind || '기타', r = c.region_name || '지역 없음'; ((kinds[k] = kinds[k] || {})[r] = kinds[k][r] || []).push(c); });
  const tree = Object.entries(kinds).map(([k, regs]) => {
    const openK = sel && (sel.kind || '기타') === k;
    return `<details class="src-kind" data-kind="${esc(k)}" ${openK ? 'open' : ''}><summary>${esc(k)} <span class="small muted">${Object.values(regs).reduce((a, x) => a + x.length, 0)}개</span></summary>
      ${Object.entries(regs).map(([r, cs]) => { const openR = openK && (sel.region_name || '지역 없음') === r;
        return `<details class="src-region" data-region="${esc(r)}" ${openR ? 'open' : ''}><summary>${esc(r)} <span class="small muted">${cs.length}</span></summary>
        ${cs.map((c) => `<div><a href="#/source/map/${encodeURIComponent(c.key)}" data-map-content="${esc(c.key)}" class="${sel && sel.key === c.key ? 'on' : ''}">${esc(c.name)}</a></div>`).join('')}</details>`; }).join('')}</details>`;
  }).join('');
  let path = '<p class="muted" id="src-map-hint">왼쪽에서 종류 → 지역 → 콘텐츠를 고르면 그 경로만 펼쳐요.</p>';
  if (sel) {
    const rws = sel.rewards.filter((r) => r.grant.length || r.items.length || (r.draws || []).length);
    path = `<div class="card" id="src-map-path" data-content="${esc(sel.key)}"><h3>${esc(sel.name)} <span class="small muted">${esc(sel.kind || '')} · ${esc(sel.region_name || '')} · 성공 ${ecN(sel.minutes, 1)}분</span></h3>
      ${rws.map((r) => `<div class="src-rule" data-rule="${esc(r.rule)}"><div class="small"><b>${esc(SRC_WHEN[r.when] || r.when)}</b>${r.chance < 1 ? ` · 확률 ${ecP(r.chance)}` : ''}</div>
        ${r.grant.map((g) => `<div class="row src-grant ${ik === g.item ? 'on' : ''}" data-grant="${esc(r.rule)}|${esc(g.item)}"><a href="#/source/map/${encodeURIComponent(sel.key)}/${encodeURIComponent(g.item)}">${esc(ecItLabel(g.item))}</a> <b>${ecQ(g.qty)}</b></div>`).join('')}
        ${ecDraws(r).map((d) => `<div class="row src-grant ${ik === d.item ? 'on' : ''}" data-draw="${esc(r.rule)}|${esc(d.item)}"><a href="#/source/map/${encodeURIComponent(sel.key)}/${encodeURIComponent(d.item)}">${esc(ecItLabel(d.item))}</a> <b>평균 ${ecExp2(d.exp)}</b> <span class="small muted">확률표 ${r.rolls}번</span></div>`).join('')}
        ${r.items.length ? `<div class="small muted">보유품: ${r.items.map(esc).join(', ')}</div>` : ''}</div>`).join('') || '<div class="muted">지급 없음</div>'}</div>`;
    if (ik) {
      const it = ecIt(ik);
      const uses = srcConsumers(ik), srcs = srcSources(ik);
      const g = sel.rewards.flatMap((r) => r.grant.map((x) => ({ r, x }))).find((y) => y.x.item === ik);
      path += `<div class="card" id="src-map-item" data-item="${esc(ik)}"><h3>${esc(ecItLabel(ik))}</h3>
        <div class="small">이 콘텐츠: ${g ? `${esc(SRC_WHEN[g.r.when] || g.r.when)} <b id="src-map-qty">${ecQ(g.x.qty)}</b>` : srcs.some((s) => s.content === sel) ? `확률표 평균 <b>${ecExp2(srcs.find((s) => s.content === sel).avg)}</b>` : '-'} · 얻는 곳 ${srcs.length} · 쓰는 곳 ${uses.length}${it.cap != null ? ` · 보유 한도 ${ecQ(it.cap)}` : ''}</div>
        <h4>쓰는 곳</h4>${uses.length ? tw(`<table id="src-map-uses"><thead><tr><th>종류</th><th>묶음</th><th>이름</th><th class="num">개수</th></tr></thead><tbody>${uses.map((u) => `<tr><td class="small">${esc(u.kind)}</td><td class="small">${esc(u.group)}</td><td>${esc(u.name)}</td><td class="num">${ecQ(u.qty)}</td></tr>`).join('')}</tbody></table>`) : '<div class="muted">쓰는 곳 없음</div>'}
        <details><summary class="small">얻는 곳 ${srcs.length}개</summary>${tw(`<table><tbody>${srcs.map((s) => (s.claim ? `<tr data-src-claim="${esc(s.claim.key)}"><td>${esc(s.claim.name)}</td><td class="small">${esc(s.claim.every)}</td><td class="num">${ecQ(s.qty)}</td></tr>` : s.conv ? `<tr data-src-conv="${esc(s.conv.key)}"><td>${esc(s.conv.name)}</td><td class="small">${esc(s.conv.kind || '교환')} · ${esc(srcConvIn(s.conv))}</td><td class="num">${s.avg != null ? `평균 ${ecExp2(s.avg)}` : ecQ(s.qty)}</td></tr>` : `<tr><td><a href="#/source/map/${encodeURIComponent(s.content.key)}/${encodeURIComponent(ik)}">${esc(s.content.name)}</a></td><td class="small">${esc(SRC_WHEN[s.r.when] || s.r.when)}</td><td class="num">${s.avg != null ? `평균 ${ecExp2(s.avg)}` : ecQ(s.g.qty)}</td></tr>`)).join('')}</tbody></table>`)}</details>
        ${g ? `<div class="row"><button class="primary" id="src-map-exp" data-pre="${esc(sel.key)}|${esc(g.r.rule)}|${esc(ik)}">이 보상으로 실험 조건 만들기</button>
          <a class="btnlink" id="src-map-pol" href="#/source/policy/rule/${encodeURIComponent(g.r.rule)}/${encodeURIComponent(ik)}">보상 정책에서 보기</a></div>
          <div class="small muted">지도에서는 바꾸지 않아요. 수량은 실험 조건에서 가상으로 바꾸고, 정책 범위는 보상 정책에서 고쳐요.</div>` : ''}</div>`;
    }
  }
  return `<h1>지도 <span class="small muted">조회 전용 · ${esc(o.source.label || o.source.name || '')}</span></h1>
  <div class="grid2 src-map"><div class="card" id="src-map-tree">${tree}</div><div>${path}</div></div>`;
}
function srcBindMap() {
  // 다른 종류·지역을 펼치면 나머지는 접는다(한 경로만)
  $$('details.src-kind').forEach((d) => { d.addEventListener('toggle', () => { if (d.open) $$('details.src-kind').forEach((x) => { if (x !== d) x.open = false; }); }); });
  $$('details.src-region').forEach((d) => { d.addEventListener('toggle', () => { if (d.open) $$('details.src-region').forEach((x) => { if (x !== d) x.open = false; }); }); });
  const b = $('#src-map-exp'); if (b) b.onclick = () => {
    const [content, rule, item] = b.dataset.pre.split('|');
    sessionStorage.setItem('ec:prefill', JSON.stringify({ src: EC.src, content, rule, item }));
    location.hash = '#/exp';
  };
}

// ------------------------------------------------------------ 보상 정책(웹 편집 · 엑셀 받기/올리기)
const spKey = () => `srcpol:${EC.src}:${SP.view ? SP.view.version : ''}`;
function spLoadEdits() { try { SP.edits = JSON.parse(sessionStorage.getItem(spKey()) || '{}'); } catch (e) { SP.edits = {}; } }
function spSaveEdits() {
  const n = Object.keys(SP.edits).length;
  if (n) sessionStorage.setItem(spKey(), JSON.stringify(SP.edits)); else sessionStorage.removeItem(spKey());
  shSetDirty('보상 정책', n > 0);
}

async function srcPolicy(rest, gone) {
  const ver = rest[0] === 'v' ? rest[1] : null;
  const focus = rest[0] === 'rule' ? { rule: decodeURIComponent(rest[1] || ''), item: decodeURIComponent(rest[2] || '') } : null;
  const want = `${EC.src}|${ver || ''}`;
  if (!SP.view || SP.viewFor !== want) {
    app().innerHTML = '<p class="muted">보상 정책을 읽는 중…</p>';
    let v;
    try { v = await api('GET', `/api/srcpolicy/view?source=${encodeURIComponent(EC.src)}${ver ? `&version=${ver}` : ''}`); }
    catch (e) { if (gone()) return; app().innerHTML = `<div class="errbox" id="sp-err"><b>${esc(e.message)}</b></div>`; return; }
    if (gone()) return;
    SP.view = v; SP.viewFor = want; SP.preview = null; SP.choices = {}; spLoadEdits();
    if (!SP.conflict || SP.conflict.src !== EC.src) SP.conflict = null;
  }
  try { SP.hist = await api('GET', `/api/srcpolicy/history?source=${encodeURIComponent(EC.src)}`); } catch (e) { SP.hist = null; }
  if (gone()) return;
  SH.pol = SP.hist; SH.polFor = EC.src; shStatus();
  app().innerHTML = spHtml(focus);
  spBind();
  if (focus) { const r = $('[data-sp-focus]'); if (r) r.scrollIntoView({ block: 'center' }); }
}

function spVal(v) { return v == null || v === '' ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v); }
function spCell(tid, k, col, val, ro) {
  const id = `${tid}|${k}|${col.key}`;
  const ed = Object.prototype.hasOwnProperty.call(SP.edits, id);
  const cur = ed ? SP.edits[id] : spVal(val);
  if (ro) return `<td class="small">${col.enum ? esc((col.enum.find((e) => e.key === val) || { label: spVal(val) }).label) : esc(spVal(val))}</td>`;
  if (col.enum) return `<td><select data-sp="${esc(id)}" class="${ed ? 'sp-ed' : ''}"><option value=""></option>${col.enum.map((e) => `<option value="${esc(e.key)}" ${e.key === cur ? 'selected' : ''}>${esc(e.label)}</option>`).join('')}</select></td>`;
  const num = ['int', 'float', 'num'].includes(col.type);
  return `<td><input ${num ? 'type="number" step="any" class="sp-num' : 'type="text" class="sp-txt'}${ed ? ' sp-ed' : ''}" data-sp="${esc(id)}" value="${esc(cur)}"></td>`;
}

function spHtml(focus) {
  const V = SP.view, H = SP.hist || { versions: [], latest: V.latest, approved: null };
  const rec = V.record, ro = V.readonly;
  const n = Object.keys(SP.edits).length;
  const state = `<span class="badge ${rec.state === 'approved' ? 'v-pass' : rec.state === 'review' ? 'v-warn' : 'v-none'}" id="sp-state" data-state="${esc(rec.state)}">${esc(rec.state_name)}</span>`;
  const head = `<div class="card" id="sp-head"><div class="row"><b>보상 정책 판 ${V.version}</b> ${state}
      <span class="small muted">${esc(rec.origin_name || '')}${rec.author ? ` · ${esc(rec.author)}` : ''} · ${esc((rec.created || '').replace('T', ' '))}${rec.reason ? ` · ${esc(rec.reason)}` : ''}</span>
      ${(rec.labels || []).map((l) => `<span class="badge v-warn">${esc(l)}</span>`).join('')}
      ${V.version !== V.latest ? `<span class="badge v-none" id="sp-old">이전 판 보기(읽기 전용)</span> <a href="#/source/policy">최신 판 ${V.latest}로</a>` : ''}</div>
    <div class="row">
      <a class="btnlink" id="sp-export" download="${esc(V.export_name || '')}" href="/api/srcpolicy/export.xlsx?source=${encodeURIComponent(EC.src)}&version=${V.version}">정책 엑셀 받기(편집용 · 판 ${V.version} ${esc(rec.state_name)})</a>
      <label class="f">고친 정책 엑셀 올리기<input type="file" id="sp-up" accept=".xlsx"></label>
      ${V.version === V.latest && (rec.state === 'draft' || rec.state === 'source') ? '<button id="sp-review">검토 요청</button>' : ''}
      ${rec.state === 'review' ? '<button id="sp-withdraw">요청 거두기</button><label class="f">승인자<input type="text" id="sp-reviewer" size="10"></label><button class="primary" id="sp-approve">승인</button>' : ''}
    </div>
    <div class="small muted">정책 엑셀은 원본 파일을 바꾸지 않고 내려받아요(다른 시트·서식·수식 보존). 실험 결과 엑셀(결과 화면)과는 다른 파일이에요. 판정은 원본·실험과 같은 함수예요:
      실행 차단 ${V.judge.run_block} · 확인 필요 ${V.judge.confirm_block} · 승인된 예외 ${V.judge.approved}</div>
    ${V.errors.length ? `<div class="errbox" id="sp-errors">${V.errors.map((e) => `<div>${esc(e.message || JSON.stringify(e))}${e.cell ? ` <span class="small">(${esc(e.cell)})</span>` : ''}</div>`).join('')}</div>` : ''}</div>`;
  const conflict = SP.conflict ? `<div class="warnbox" id="sp-conflict" data-conflict="${esc(SP.conflict.kind || '')}"><b>${esc(SP.conflict.message)}</b>
      ${(SP.conflict.changed || []).length ? `<div class="small">그 사이 바뀐 칸: ${SP.conflict.changed.map((c) => `${esc(c.key)} ${esc(c.field || '행')} → ${esc(spVal(c.web))}`).join(', ')}</div>` : ''}
      <div class="row"><button id="sp-rebase">최신 판에 내 입력 옮겨 다시 보기</button><button class="link" id="sp-discard">내 입력 버리기</button></div></div>` : '';
  const savebar = ro ? `<div class="small muted" id="sp-ro">${rec.state === 'review' ? '검토 요청 중인 판은 고칠 수 없어요. 승인하거나 요청을 거두세요.' : '이전 판은 읽기 전용이에요.'}</div>`
    : `<div class="row" id="sp-savebar"><span id="sp-count" data-n="${n}">바꾼 칸 ${n}개</span><label class="f">이유<input type="text" id="sp-reason" size="24"></label>
      <label class="f">작성자<input type="text" id="sp-author" size="10"></label><button class="primary" id="sp-save" ${n ? '' : 'disabled'}>새 판으로 저장</button><button class="link" id="sp-reset" ${n ? '' : 'disabled'}>입력 취소</button>
      <button id="sp-addplan">+ 정책 계획 행</button></div>`;
  const msg = SP.msg ? `<div class="card small" id="sp-msg">${SP.msg}</div>` : '';
  const q = SP.filter;
  const plans = V.plans.filter((p) => !q || JSON.stringify([p.key, p.goal, p.note, p.kind_name, p.focus_name, p.content_names, (p.linked || []).map((l) => l.content_name)]).includes(q));
  const cols = V.columns.pol_plans.filter((c) => SP_SHOWN.pol_plans.includes(c.key));
  const byKind = {};
  plans.forEach((p) => { (byKind[p.kind_name || p.kind || '기타'] = byKind[p.kind_name || p.kind || '기타'] || []).push(p); });
  const isFocus = (p) => focus && (p.linked || []).some((l) => l.rule === focus.rule && l.item === focus.item);
  const planHtml = Object.entries(byKind).map(([k, ps]) => {
    const open = SP.open[k] || !!q || ps.some(isFocus) || ps.some((p) => cols.some((c) => SP.edits[`pol_plans|${p.key}|${c.key}`] != null));
    return `<details class="sp-kind" data-kind="${esc(k)}" ${open ? 'open' : ''}><summary>${esc(k)} <span class="small muted">${ps.length}개</span></summary>
    ${tw(`<table class="sp-plans"><thead><tr><th>계획</th><th>대상 콘텐츠 · 품목 · 시점</th>${cols.map((c) => `<th>${esc(c.label)}</th>`).join('')}<th>연결된 지급(현재 수량 · 판정)</th><th></th></tr></thead><tbody>
    ${ps.map((p) => `<tr data-plan="${esc(p.key)}" ${isFocus(p) ? 'data-sp-focus="1" class="sp-focus"' : ''}><td class="small muted">${esc(p.key)}</td>
      <td class="small">${esc((p.content_names || []).join(', '))}<div>${esc(p.focus_name || '')} · ${esc(p.when_name || '')}</div></td>
      ${cols.map((c) => spCell('pol_plans', p.key, c, p[c.key], ro)).join('')}
      <td class="small">${(p.linked || []).map((l) => { const bad = (l.verdict || []).length; return `<div data-linked="${esc(l.rule)}|${esc(l.item)}">${esc(l.content_name)} · ${esc(l.item_name)} <b>${l.qty ?? '-'}</b> ${bad ? l.verdict.map((f) => `<span class="badge ${f.level === 'run' ? 'v-fail' : 'v-warn'}" title="${esc(f.message)}">${esc(f.message)}</span>`).join('') : '<span class="badge v-pass">정상</span>'}</div>`; }).join('') || '<span class="muted">연결 없음</span>'}</td>
      <td>${ro ? '' : `<button class="link small" data-sp-del="pol_plans|${esc(p.key)}">지우기</button>`}</td></tr>`).join('')}</tbody></table>`)}</details>`;
  }).join('');
  const other = ['pol_types', 'pol_stages', 'exceptions'].map((tid) => {
    const T = V.tables[tid] || {}, cs = V.columns[tid].filter((c) => c.key !== 'key');
    return `<details class="sp-table" data-table="${tid}" ${SP.open[tid] ? 'open' : ''}><summary>${esc(V.table_names[tid])} <span class="small muted">${Object.keys(T).length}행</span></summary>
      ${tw(`<table><thead><tr><th>키</th>${cs.map((c) => `<th>${esc(c.label)}</th>`).join('')}</tr></thead><tbody>${Object.entries(T).map(([k, r]) => `<tr data-row="${esc(tid)}|${esc(k)}"><td class="small muted">${esc(k)}</td>${cs.map((c) => spCell(tid, k, c, r[c.key], ro)).join('')}</tr>`).join('')}</tbody></table>`)}</details>`;
  }).join('');
  const hist = `<details class="card" id="sp-hist"><summary>판 이력 ${H.versions.length}개${H.approved ? ` · 승인본 판 ${H.approved}` : ''}</summary>
    ${tw(`<table><thead><tr><th>판</th><th>상태</th><th>출처</th><th>작성·승인</th><th>바뀐 칸</th><th>시각</th><th>이유</th></tr></thead><tbody>${H.versions.map((x) => `<tr data-ver="${x.version}"><td><a href="#/source/policy/v/${x.version}">판 ${x.version}</a></td><td>${esc(x.state_name)}</td><td class="small">${esc(x.origin_name || '')}</td>
      <td class="small">${esc(x.author || '')}${x.approved_by ? ` · 승인 ${esc(x.approved_by)}` : ''}</td><td class="num">${x.changes ?? 0}</td><td class="small">${esc((x.created || '').replace('T', ' '))}</td><td class="small">${esc(x.reason || '')}</td></tr>`).join('')}</tbody></table>`)}</details>`;
  return `<h1>보상 정책 <span class="small muted">${esc(EC.ov ? (EC.ov.source.label || EC.ov.source.name) : EC.src)}</span></h1>${head}${conflict}${msg}${spPreviewHtml()}
  <div class="row"><label class="f">찾기(콘텐츠·품목·목표)<input type="search" id="sp-q" value="${esc(q)}"></label>${savebar}</div>
  <h2>정책 계획 <span class="small muted">${V.plans.length}개</span></h2>${V.plans.length ? planHtml : '<p class="card" id="sp-empty">이 원본에는 품목별 수량을 승인받는 정책 계획이 없어요. 콘텐츠마다 정한 재화의 역할·범위와 지키는지 여부는 <a href="#/source/flow/policy">재화 흐름의 콘텐츠별 정책</a>에서 봐요. 여기서 새로 만들려면 위 「+ 정책 계획 행」을 누르세요.</p>'}
  <h2>유형·단계·예외</h2>${other}${hist}${spWebdocHtml()}`;
}

// ---- 엑셀(또는 예전 웹 정책 문서)을 올렸을 때: 기준 · 웹 · 엑셀 3자 비교, 고른 변경만 반영
function spPreviewHtml() {
  const P = SP.preview; if (!P) return '';
  const items = P.items.filter((it) => it.kind !== 'same');
  const need = items.filter((it) => SP_NEED.includes(it.kind));
  const radio = (it, side, label, val) => `<label class="nowrap"><input type="radio" name="spc-${esc(it.id)}" value="${side}" data-spc="${esc(it.id)}" ${(SP.choices[it.id] ?? it.default) === side ? 'checked' : ''}> ${label} <b>${esc(val)}</b></label>`;
  return `<div class="card" id="sp-preview" data-preview="${esc(P.preview)}"><h3>올린 파일 비교 · ${esc(P.name)}</h3>
    <div class="small">${P.base_known ? `기준 판 ${P.base_version} → 지금 판 ${P.current_version}` : `<span class="badge v-warn" id="sp-base-unknown">기준 판 불명</span> ${P.reasons.map(esc).join(' · ')} — 자동으로 덮어쓰지 않아요. 칸마다 고르세요.`}
      ${P.file_state ? ` · 파일 상태: ${esc(P.file_state)}` : ''}</div>
    ${P.problems.length ? `<div class="errbox" id="sp-problems">${P.problems.map((p) => `<div>${esc(p.message || p.reason)}${p.cell ? ` (${esc(p.cell)})` : p.sheet ? ` (${esc(p.sheet)})` : ''}</div>`).join('')}</div>` : ''}
    ${P.formula_cells.length ? `<div class="warnbox small" id="sp-formulas">수식 칸 ${P.formula_cells.length}개는 값을 바꾸지 않아요: ${P.formula_cells.slice(0, 10).map((p) => esc(p.cell || '')).join(', ')}</div>` : ''}
    ${P.nonpolicy.length ? `<div class="warnbox small" id="sp-nonpolicy">${P.nonpolicy.map((x) => esc(x.message)).join('<br>')}</div>` : ''}
    ${Object.entries(P.unchanged_keys || {}).some(([, v]) => v) ? `<div class="small muted" id="sp-missing">파일에 없는 행은 그대로 둬요(지우지 않음): ${Object.entries(P.unchanged_keys).filter(([, v]) => v).map(([t, v]) => `${esc(SP.view.table_names[t] || t)} ${v}행`).join(', ')}</div>` : ''}
    <div class="small">바뀐 항목 ${items.length}개 · 고를 것 ${need.length}개 · 같은 칸 ${(P.counts.same || 0)}개</div>
    ${items.length ? tw(`<table id="sp-diff"><thead><tr><th>표 · 행 · 칸</th><th>구분</th><th>고르기(기준 / 웹 / 엑셀)</th></tr></thead><tbody>${items.map((it) => `<tr data-item="${esc(it.id)}" data-kind="${esc(it.kind)}" class="${SP_NEED.includes(it.kind) ? 'sp-need' : ''}">
      <td class="small">${esc(it.table_name)} · ${esc(it.key)} · ${esc(it.field_name)}</td><td class="small">${esc(SP_KIND[it.kind] || it.kind)}${it.note ? ` · ${esc(it.note)}` : ''}</td>
      <td class="small">${P.base_known && it.kind !== 'row_add' ? radio(it, 'base', '기준', spVal(it.base) || '(없음)') : ''} ${radio(it, 'web', '웹', spVal(it.web) || '(없음)')} ${radio(it, 'excel', '엑셀', spVal(it.excel) || '(없음)')}</td></tr>`).join('')}</tbody></table>`) : '<div class="muted">바꿀 것이 없어요</div>'}
    <div class="row"><button class="primary" id="sp-apply" ${items.length ? '' : 'disabled'}>고른 변경을 새 판으로 반영</button><button class="link" id="sp-cancel-prev">비교 닫기</button></div>
    <div class="small muted">반영하지 않으면 아무것도 바뀌지 않아요. 지급표 수량은 이 반영에 들어가지 않아요(정책 표만).</div></div>`;
}

function spWebdocHtml() {
  const docs = SP.stud;
  return `<details class="card" id="sp-webdoc"><summary>예전 웹 보상 정책 문서 가져오기(비교 후 고른 것만)</summary>
    ${docs == null ? '<button id="sp-webdoc-load">문서 목록 보기</button>' : docs.length ? docs.map((d) => `<div class="row small"><span>${esc(d.study_name)} · ${esc(d.title || d.id)}${d.example ? ' (예시)' : ''}</span><button class="link" data-webdoc="${esc(d.study)}|${esc(d.id)}">비교하기</button></div>`).join('') : '<div class="muted small">문서가 없어요</div>'}
    <div class="small muted">다른 게임의 문서는 기준 판을 알 수 없어 칸마다 직접 골라야 해요.</div></details>`;
}

function spErr(e) {
  const d = e.data || {};
  if (e.status === 409 && d.conflict === 'stale') {
    SP.conflict = { src: EC.src, kind: 'stale', message: e.message, changed: d.changed_since || [], latest: d.latest };
  } else if (e.status === 409) SP.conflict = { src: EC.src, kind: d.conflict || 'conflict', message: e.message + ((d.references || []).length ? ` — ${(d.references || []).slice(0, 5).map((r) => r.cell || r.rule || '').join(', ')}` : ''), changed: [] };
  else SP.conflict = { src: EC.src, kind: 'error', message: e.message, changed: [] };
  SH.saveErr = e.message; shStatus();
}

function spBind() {
  $$('[data-sp]').forEach((el) => {
    el.onchange = () => {
      const id = el.dataset.sp; const [tid, k, f] = id.split('|');
      const orig = spVal(((SP.view.tables[tid] || {})[k] || {})[f]);
      if (el.value === orig) delete SP.edits[id]; else SP.edits[id] = el.value;
      el.classList.toggle('sp-ed', el.value !== orig);
      spSaveEdits();
      const c = $('#sp-count'); if (c) { const n = Object.keys(SP.edits).length; c.textContent = `바꾼 칸 ${n}개`; c.dataset.n = n; }
      const s = $('#sp-save'); if (s) s.disabled = !Object.keys(SP.edits).length;
      const r = $('#sp-reset'); if (r) r.disabled = !Object.keys(SP.edits).length;
    };
  });
  $$('details.sp-kind, details.sp-table').forEach((d) => { d.addEventListener('toggle', () => { SP.open[d.dataset.kind || d.dataset.table] = d.open; }); });
  const q = $('#sp-q'); if (q) q.onchange = () => { SP.filter = q.value.trim(); route(); };
  const sv = $('#sp-save'); if (sv) sv.onclick = async () => {
    const edits = Object.entries(SP.edits).map(([id, value]) => { const [table, key, field] = id.split('|'); return { table, key, field, value: value === '' ? null : value }; });
    sv.disabled = true;
    try {
      const d = await api('POST', '/api/srcpolicy/save', { source: EC.src, base_version: SP.view.version, edits, reason: $('#sp-reason').value, author: $('#sp-author').value });
      sessionStorage.removeItem(spKey()); SP.edits = {}; SP.conflict = null; SH.saveErr = null; shSetDirty('보상 정책', false);
      SP.msg = `판 ${d.version}으로 저장했어요(바뀐 칸 ${d.changes.length}개).`; SP.viewFor = null; route();
    } catch (e) { spErr(e); route(); }
  };
  const rs = $('#sp-reset'); if (rs) rs.onclick = () => { SP.edits = {}; spSaveEdits(); route(); };
  const ad = $('#sp-addplan'); if (ad) ad.onclick = async () => {
    const used = new Set(Object.keys(SP.view.tables.pol_plans || {}));
    let i = 1; while (used.has(`W${i}`)) i += 1;
    try {
      const d = await api('POST', '/api/srcpolicy/save', { source: EC.src, base_version: SP.view.version, add: [{ table: 'pol_plans', row: { key: `W${i}`, order: used.size + 1 } }], reason: '새 정책 계획 행' });
      SP.msg = `새 계획 행 W${i}을(를) 판 ${d.version}에 추가했어요. 내용을 채워 저장하세요.`; SP.viewFor = null; SP.open = {}; SP.filter = `W${i}`; route();
    } catch (e) { spErr(e); route(); }
  };
  $$('[data-sp-del]').forEach((b) => { b.onclick = async () => {
    const [table, key] = b.dataset.spDel.split('|');
    if (!confirm(`${key} 행을 지울까요? 새 판이 생겨요(이전 판은 남아요).`)) return;
    try { const d = await api('POST', '/api/srcpolicy/save', { source: EC.src, base_version: SP.view.version, delete: [{ table, key }], reason: `${key} 삭제` }); SP.msg = `판 ${d.version}: ${esc(key)} 삭제`; SP.viewFor = null; route(); }
    catch (e) { spErr(e); route(); }
  }; });
  const rb = $('#sp-rebase'); if (rb) rb.onclick = () => {
    // 사용자가 고를 때만 옮긴다(자동으로 넣지 않음). 최신 판 값과 같아진 칸은 빠진다.
    const old = SP.edits; SP.conflict = null; SH.saveErr = null; SP.viewFor = null;
    sessionStorage.removeItem(spKey());
    SP.pendingRebase = old; route();
  };
  const dc = $('#sp-discard'); if (dc) dc.onclick = () => { sessionStorage.removeItem(spKey()); SP.edits = {}; SP.conflict = null; SH.saveErr = null; shSetDirty('보상 정책', false); SP.viewFor = null; route(); };
  if (SP.pendingRebase) {
    const old = SP.pendingRebase; SP.pendingRebase = null;
    Object.entries(old).forEach(([id, v]) => { const [t, k, f] = id.split('|'); if (((SP.view.tables[t] || {})[k]) && spVal(SP.view.tables[t][k][f]) !== v) SP.edits[id] = v; });
    spSaveEdits(); SP.msg = `최신 판 ${SP.view.version}에 내 입력 ${Object.keys(SP.edits).length}칸을 옮겼어요. 확인 후 저장하세요.`; route(); return;
  }
  const st = (action, extra) => async () => {
    try { await api('POST', '/api/srcpolicy/state', { source: EC.src, version: SP.view.version, action, ...extra() }); SP.msg = null; SP.viewFor = null; route(); }
    catch (e) { spErr(e); route(); }
  };
  const rv = $('#sp-review'); if (rv) rv.onclick = st('request_review', () => ({}));
  const wd = $('#sp-withdraw'); if (wd) wd.onclick = st('withdraw', () => ({}));
  const ap = $('#sp-approve'); if (ap) ap.onclick = st('approve', () => ({ reviewer: $('#sp-reviewer').value }));
  const up = $('#sp-up'); if (up) up.onchange = async (e) => {
    const f = e.target.files[0]; if (!f) return;
    if (f.size > 2_500_000) { toast('파일이 너무 커요(최대 2.5MB)'); return; }
    try { SP.preview = await api('POST', '/api/srcpolicy/import/preview', { source: EC.src, kind: 'excel', name: f.name, data: await shB64(f) }); SP.choices = {}; route(); }
    catch (err) { spErr(err); route(); }
  };
  $$('[data-spc]').forEach((r) => { r.onchange = () => { SP.choices[r.dataset.spc] = r.value; }; });
  const cp = $('#sp-cancel-prev'); if (cp) cp.onclick = () => { SP.preview = null; SP.choices = {}; route(); };
  const aply = $('#sp-apply'); if (aply) aply.onclick = async () => {
    const P = SP.preview;
    const choices = {};
    P.items.filter((it) => it.kind !== 'same').forEach((it) => { const c = SP.choices[it.id] ?? it.default; if (c) choices[it.id] = c; });
    try {
      const d = await api('POST', '/api/srcpolicy/import/apply', { source: EC.src, preview: P.preview, current_version: P.current_version, choices });
      SP.preview = null; SP.choices = {}; SP.conflict = null; SH.saveErr = null;
      SP.msg = `고른 변경 ${d.changes.length}개를 판 ${d.version}으로 반영했어요.`; SP.viewFor = null; route();
    } catch (err) { spErr(err); route(); }
  };
  const wl = $('#sp-webdoc-load'); if (wl) wl.onclick = async () => {
    try {
      const st2 = await api('GET', '/api/studies');
      const out = [];
      for (const s of (st2.studies || st2 || [])) {
        const sid = s.id || s; let ds = [];
        try { ds = await api('GET', `/api/content-policy/docs?study=${encodeURIComponent(sid)}`); } catch (e2) { ds = []; }
        (ds.docs || ds || []).forEach((d) => out.push({ ...d, study: sid, study_name: s.name || sid }));
      }
      SP.stud = out; SP.open.webdoc = true; route();
    } catch (e) { toast(e.message); }
  };
  $$('[data-webdoc]').forEach((b) => { b.onclick = async () => {
    const [study, doc] = b.dataset.webdoc.split('|');
    try { SP.preview = await api('POST', '/api/srcpolicy/import/preview', { source: EC.src, kind: 'webdoc', study, doc }); SP.choices = {}; route(); }
    catch (e) { spErr(e); route(); }
  }; });
  const wdd = $('#sp-webdoc'); if (wdd && SP.open.webdoc) wdd.open = true;
}

// ------------------------------------------------------------ 52차 재화 흐름(조회 전용): 콘텐츠별 재화 정책 · 재화마다 나오는 곳 → 드는 곳
// 수량·판정은 서버(growthsim/flowplan.py의 view 하나)가 낸다. 화면은 고르고 보이기만 한다. 단위가 다른 재화는 한 막대에 섞지 않는다.
const MF = { d: null, key: null, src: null, cond: '', min: '', tab: 'policy', item: '', f: '', q: '', unused: false };
const MF_TABS = [['policy', '콘텐츠별 정책'], ['items', '재화별 흐름'], ['contents', '콘텐츠별 지급']];
const MF_BADGE = { ok: 'v-pass', off: 'v-fail', na: 'v-hold', text: 'v-none' };
const mfN = (v, d = 1) => (v == null ? '-' : Number(v).toLocaleString('ko-KR', { maximumFractionDigits: Math.abs(v) >= 100 ? 0 : Math.abs(v) >= 1 ? d : 3 }));
const mfDays = (x) => (!x.need ? '-' : x.days == null ? '반복해서 나오지 않음' : x.days === 0 ? '받는 것만으로 충분' : `${ecN(x.days, 1)}일`);
// 원본의 성장이 관측 목표보다 멀리까지 있으면(예: 목표는 +13, 원본은 +15) 두 값을 함께 보인다
const mfAimed = (x) => x.aim > 0 && Math.abs(x.aim - x.need) > 1e-9;

async function viewMoney(rest) {
  const tok = ++EC.tok;
  const gone = () => tok !== EC.tok || currentPage() !== 'source';
  if (MF.src !== EC.src) Object.assign(MF, { src: EC.src, cond: '', min: '', day: '', item: '', f: '', q: '', d: null, key: null });
  const [tab, item] = rest;
  MF.tab = MF_TABS.some(([k]) => k === tab) ? tab : (MF.d && !MF.d.has_policy ? 'items' : 'policy');
  if (item) MF.item = decodeURIComponent(item);
  const key = [EC.src, MF.cond, MF.min, MF.day].join('|');
  if (MF.key !== key) {
    if (!MF.d) app().innerHTML = '<p class="muted" role="status">재화 흐름을 계산하는 중…</p>';
    try {
      const d = await api('GET', `/api/econ/flow?source=${encodeURIComponent(EC.src)}&cond=${encodeURIComponent(MF.cond)}&minutes=${encodeURIComponent(MF.min)}&day=${encodeURIComponent(MF.day)}`);
      if (gone()) return;
      MF.d = d; MF.key = key;
    } catch (e) {
      if (gone()) return;
      MF.d = null; MF.key = null;
      app().innerHTML = `<div class="errbox" id="mf-err"><b>${esc(e.message)}</b><div class="small">위 「현재 파일」에서 다른 파일을 고르거나 <button class="link" id="mf-reset">조건 없이 다시 보기</button></div></div>`;
      $('#mf-reset').onclick = () => { MF.cond = ''; MF.min = ''; MF.day = ''; route(); };
      return;
    }
  }
  if (!MF.d.has_policy && MF.tab === 'policy' && !tab) MF.tab = 'items';
  mfDraw();
}

// 날짜가 정해진 규칙 변경: 언제 무엇이 끝나고 새로 생기는가
function mfTurns(d) {
  if (!d.turns.length) return '';
  const say = (t) => [['끝남', t.ends], ['새로 생김', t.starts]].filter(([, l]) => l.length).map(([k, l]) => `<div>${k}</div><ul>${l.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`).join('');
  return `<details class="small" id="mf-turns"><summary>날짜가 정해진 규칙 변경 ${d.turns.length}번(${d.turns.map((t) => esc(t.day)).join(', ')})</summary>${d.turns.map((t) => `<div class="mf-turn"><b>${esc(t.day)}</b>${say(t)}</div>`).join('')}</details>`;
}

function mfDraw() {
  const d = MF.d;
  const body = { policy: mfPolicy, items: mfItems, contents: mfContents }[MF.tab]();
  app().innerHTML = `<h1>재화 흐름</h1>
  <div class="row mf-bar">
    <label class="f">실험 조건<select id="mf-cond"><option value="">원본 그대로</option>${d.conds.map((c) => `<option value="${esc(c.key)}" ${c.key === d.cond ? 'selected' : ''}>${esc(c.name)}</option>`).join('')}</select></label>
    <label class="f">하루 접속 시간<select id="mf-min">${(d.kinds.some((k) => k.minutes === d.minutes) ? d.kinds : [{ minutes: d.minutes, label: `${d.minutes}분` }, ...d.kinds]).map((k) => `<option value="${k.minutes}" ${k.minutes === d.minutes ? 'selected' : ''}>${esc(k.label)}</option>`).join('')}</select></label>
    ${d.turns.length ? `<label class="f">규칙 기준일<select id="mf-day">${[{ day: d.start_day }, ...d.turns].map((t, i) => `<option value="${i ? esc(t.day) : ''}" ${t.day === d.day ? 'selected' : ''}>${esc(t.day)}${i ? ' 규칙 변경 뒤' : ' 시작하는 날'}</option>`).join('')}</select></label>` : ''}
    <p class="small muted mf-note" id="mf-note">모든 콘텐츠가 열렸다고 보고, 그 재화만 모을 때의 <b>최대치</b>예요. 임무처럼 한 번 받는 보상은 이미 받은 것으로 셈해요. 실제로 번 양은 <a href="#/result">결과</a>의 재화별 수지에서 봐요.</p>
  </div>
  ${mfTurns(d)}
  <div class="tabs" role="tablist" id="mf-tabs">${MF_TABS.map(([k, l]) => `<a role="tab" href="#/source/flow/${k}" data-mf="${k}" aria-selected="${k === MF.tab}" class="${k === MF.tab ? 'on' : ''}">${l}</a>`).join('')}</div>
  <div id="mf-body">${body}</div>`;
  $('#mf-cond').onchange = (e) => { MF.cond = e.target.value; MF.day = ''; viewMoney([MF.tab]); };
  const dy = $('#mf-day'); if (dy) dy.onchange = () => { MF.day = dy.value; viewMoney([MF.tab]); };
  $('#mf-min').onchange = (e) => { MF.min = e.target.value; viewMoney([MF.tab]); };
  $$('[data-mf-f]').forEach((b) => { b.onclick = () => { MF.f = MF.f === b.dataset.mfF ? '' : b.dataset.mfF; mfDraw(); }; });
  $$('[data-mf-item]').forEach((b) => { b.onclick = () => { MF.item = b.dataset.mfItem; const to = `#/source/flow/items/${encodeURIComponent(MF.item)}`; if (location.hash === to) mfDraw(); else location.hash = to; }; });
  const q = $('#mf-q'); if (q) q.oninput = () => { MF.q = q.value; mfRows(); };
  const u = $('#mf-unused'); if (u) u.onchange = () => { MF.unused = u.checked; mfRows(); };
  if (MF.tab === 'items') mfRows();
}

function mfPolicy() {
  const d = MF.d;
  if (!d.has_policy) return '<p class="muted" id="mf-nopol">이 원본에는 「재화정책」 표가 없어요. 엑셀에 「재화정책」 시트를 더하면 콘텐츠마다 재화를 얼마나 줄지 적고 지키는지 볼 수 있어요. 지금은 「재화별 흐름」에서 나오는 곳과 드는 곳을 볼 수 있어요.</p>';
  const rows = d.policies.filter((p) => !MF.f || p.verdict === MF.f);
  const groups = [];
  rows.forEach((p) => { const g = groups.find((x) => x[0] === p.group); if (g) g[1].push(p); else groups.push([p.group, [p]]); });
  const off = d.policies.filter((p) => p.verdict === 'off');
  return `<div class="row" id="mf-count" role="group" aria-label="판정으로 거르기">${Object.entries(d.verdicts).filter(([k]) => d.count[k]).map(([k, l]) => `<button class="mf-chip ${MF.f === k ? 'on' : ''}" data-mf-f="${k}" aria-pressed="${MF.f === k}"><span class="badge ${MF_BADGE[k]}">${esc(l)}</span> <b>${d.count[k]}</b></button>`).join('')}
    <span class="small muted">「판정 없음」 행은 계산할 값이 없어 문장으로만 남긴 정책이에요. 어긋나도 지급·비용을 자동으로 고치지 않아요.</span></div>
  <p class="small" id="mf-edit"><b>정책 고치기</b>: <a download href="/api/srcpolicy/export.xlsx?source=${encodeURIComponent(EC.src)}">이 원본 엑셀 받기</a> → 「재화정책」 시트의 최소·최대·문장 고치기 → <a href="#/start">시작 화면</a>에서 올리기. 새 파일로 열려서 지금 원본은 그대로예요.</p>
  ${off.length && !MF.f ? `<div class="card mf-off" id="mf-off"><b>어긋난 정책 ${off.length}개</b><ul>${off.map((p) => `<li><b>${esc(p.group)}${p.item_names.length ? ` · ${esc(p.item_names.join(', '))}` : ''}</b>: ${esc(p.check_name)} ${esc(p.said)} (정한 범위 ${esc(p.want)})${p.aim_said ? ` <span class="muted">· ${esc(p.aim_said)}</span>` : ''}</li>`).join('')}</ul></div>` : ''}
  ${tw(`<table id="mf-pol"><thead><tr><th scope="col">콘텐츠</th><th scope="col">재화</th><th scope="col">역할</th><th scope="col" class="mf-wide">정책</th><th scope="col">판정 기준</th><th scope="col" class="num">정한 범위</th><th scope="col" class="num">지금 원본</th><th scope="col">판정</th></tr></thead>
    <tbody>${groups.map(([g, ps]) => ps.map((p, i) => `<tr data-pol="${esc(p.key)}" data-verdict="${p.verdict}">${i ? '' : `<th scope="rowgroup" rowspan="${ps.length}" class="mf-group">${esc(g)}</th>`}
      <td class="mf-res">${p.items.length ? p.items.map((k, j) => `<button class="link mf-it" data-mf-item="${esc(k)}">${esc(p.item_names[j])}</button>`).join('') : '<span class="muted">횟수</span>'}</td>
      <td>${esc(p.role_name)}</td><td>${esc(p.text)}<div class="small muted">${esc(p.nature_name)} · ${esc(p.basis || '')}</div></td><td class="small">${p.verdict === 'text' ? '-' : esc(p.check_name)}</td><td class="num">${esc(p.want)}</td><td class="num mf-said">${esc(p.said)}${p.aim_said ? `<div class="small muted">${esc(p.aim_said)}</div>` : ''}</td>
      <td><span class="badge ${MF_BADGE[p.verdict]}">${esc(p.verdict_name)}</span></td></tr>`).join('')).join('')}</tbody></table>`)}`;
}

function mfItems() {
  const d = MF.d;
  if (!d.items.some((x) => x.item === MF.item)) MF.item = (d.items.find((x) => x.need) || d.items[0] || {}).item;
  const x = d.items.find((i) => i.item === MF.item);
  if (!x) return '<p class="muted">이 원본에는 주고받는 재화가 없어요.</p>';
  return `${mfFlow(x)}
  <h2>재화 전체 <span class="small muted">이름을 누르면 위 그림이 바뀌어요</span></h2>
  <div class="row"><label class="f">찾기<input type="search" id="mf-q" placeholder="재화 이름" value="${esc(MF.q)}"></label>
    <label class="mf-check"><input type="checkbox" id="mf-unused" ${MF.unused ? 'checked' : ''}> 쓰는 곳 없는 재화도 보기 (${d.items.filter((i) => i.use === 'none').length}개)</label></div>
  ${tw(`<table id="mf-items"><thead><tr><th scope="col">재화</th><th scope="col" class="num">필요한 양</th><th scope="col" class="num">한 번 받는 양</th><th scope="col" class="num">한 주(횟수 다 채움)</th><th scope="col" class="num">한 주(접속 시간 안)</th><th scope="col" class="num">한 주(교환·상자)</th><th scope="col" class="num">채우는 날</th><th scope="col">쓰는 곳</th></tr></thead><tbody id="mf-itembody"></tbody></table>`)}`;
}

/* 성장 비용 말고 드는 곳: 강화 시도·입장에 바로 쓰는 것과 다른 것으로 바꾸는 교환을 나눈다 */
function mfTo(x) {
  const now = x.to.filter((c) => c.key === 'tries' || c.key === 'permit'), swap = x.to.filter((c) => !now.includes(c));
  return [['바로 씀', now], ['교환', swap]].filter(([, xs]) => xs.length);
}
function mfRows() {
  const q = MF.q.trim();
  const xs = MF.d.items.filter((x) => (MF.unused || x.use !== 'none') && (!q || x.name.includes(q)));
  $('#mf-itembody').innerHTML = xs.map((x) => `<tr data-row="${esc(x.item)}" class="${x.item === MF.item ? 'sel' : ''}"><td><button class="link mf-it" data-pick="${esc(x.item)}">${esc(x.name)}</button>${x.dead ? ' <span class="badge v-fail">나오는 곳 없음</span>' : ''}</td>
    <td class="num">${x.need ? mfN(x.need) : '-'}</td><td class="num">${mfN(x.once + x.via.once)}</td><td class="num">${mfN(x.week)}</td><td class="num">${mfN(x.reach)}</td><td class="num">${x.via.reach ? mfN(x.via.reach) : '-'}</td><td class="num">${mfDays(x)}${mfAimed(x) ? `<div class="small muted">목표까지 ${mfDays({ need: x.aim, days: x.aim_days })}</div>` : ''}</td>
    <td>${x.use === 'none' ? '<span class="badge v-hold">쓰는 곳 없음</span>' : `${x.sinks.length ? `성장 ${x.sinks.length}` : ''}${mfTo(x).map(([n, xs]) => `${x.sinks.length || n !== mfTo(x)[0][0] ? ' · ' : ''}${n} ${xs.length}`).join('')}`}</td></tr>`).join('') || '<tr><td colspan="8" class="muted">맞는 재화가 없어요. 찾는 말을 지우거나 「쓰는 곳 없는 재화도 보기」를 켜세요.</td></tr>';
  $$('[data-pick]').forEach((b) => { b.onclick = () => { location.hash = `#/source/flow/items/${encodeURIComponent(b.dataset.pick)}`; window.scrollTo({ top: 0 }); }; });
}

function mfBars(rows, max, unit) {
  return rows.map((r) => `<li title="${esc(r.tip || r.name)}"${r.week == null ? '' : ` data-week="${r.week}"`}><div class="mf-lab"><span>${esc(r.name)}</span><b>${mfN(r.v)}${unit}</b></div><div class="mf-track"><div class="mf-fill" style="width:${max ? Math.max(1, 100 * r.v / max) : 0}%"></div></div>${r.sub ? `<div class="small muted">${esc(r.sub)}</div>` : ''}</li>`).join('');
}
function mfFlow(x) {
  const names = (s) => (s.names.length > 3 ? `${s.names.slice(0, 3).join(', ')} 외 ${s.names.length - 3}곳` : s.names.join(', '));
  const week = x.sources.filter((s) => s.week).map((s) => ({ name: s.group, v: s.week, week: s.week, sub: names(s), tip: s.names.join('\n') }));
  const swap = x.from.filter((c) => c.week).map((c) => ({ name: c.name, v: c.week, week: c.week, sub: `한 번에 ${mfN(c.qty)}개` })), swap1 = x.from.filter((c) => !c.week);
  const once = x.sources.filter((s) => s.once).map((s) => ({ name: s.group, v: s.once, sub: names(s), tip: s.names.join('\n') }));
  const sinks = [...x.sinks].sort((a, b) => b.qty - a.qty).map((s) => ({ name: s.name, v: s.qty }));
  const top = (rows) => Math.max(0, ...rows.map((r) => r.v));
  const wmax = Math.max(top(week), top(swap));
  const more = (rows, max, unit) => (rows.length > 5 ? `${mfBars(rows.slice(0, 5), max, unit)}<li><details><summary class="small">나머지 ${rows.length - 5}곳</summary><ul class="mf-list">${mfBars(rows.slice(5), max, unit)}</ul></details></li>` : mfBars(rows, max, unit));
  return `<div class="card mf-flow" id="mf-flow" data-item="${esc(x.item)}">
    <section aria-label="나오는 곳"><h3>나오는 곳</h3>
      ${week.length ? `<div class="small muted">반복 · 한 주에 횟수를 다 채울 때${x.note ? ` · ${esc(x.note)}` : ''}</div><ul class="mf-list">${more(week, wmax, '')}</ul>` : ''}
      ${swap.length ? `<div class="small muted">교환·상자 · 한 주에 재료를 모두 여기에 쓸 때</div><ul class="mf-list mf-swap">${more(swap, wmax, '')}</ul>` : ''}
      ${once.length ? `<div class="small muted">한 번만 · 전부 받을 때</div><ul class="mf-list">${more(once, top(once), '')}</ul>` : ''}
      ${swap1.length ? `<div class="small muted">교환·상자 · 되풀이해서 얻지 못함</div><ul class="mf-conv">${swap1.map((c) => `<li>${esc(c.name)} <span class="muted">→ ${mfN(c.once || c.qty)}개</span></li>`).join('')}</ul>` : ''}
      ${!week.length && !once.length && !x.from.length ? '<p class="muted">이 조건에서는 나오는 곳이 없어요.</p>' : ''}</section>
    <div class="mf-mid"><span class="mf-arrow" aria-hidden="true">→</span><div class="mf-core"><h2>${esc(x.name)}</h2>
      <dl><dt>필요한 양</dt><dd>${x.need ? mfN(x.need) : '없음'}</dd><dt>한 번 받는 양</dt><dd>${mfN(x.once + x.via.once)}</dd><dt>한 주에 버는 최대</dt><dd>${mfN(x.reach + x.via.reach)}</dd><dt>채우는 날</dt><dd>${mfDays(x)}</dd>${mfAimed(x) ? `<dt>관측 목표까지 필요한 양</dt><dd>${mfN(x.aim)}</dd><dt>관측 목표까지 채우는 날</dt><dd>${mfDays({ need: x.aim, days: x.aim_days })}</dd>` : ''}</dl></div><span class="mf-arrow" aria-hidden="true">→</span></div>
    <section aria-label="드는 곳"><h3>드는 곳</h3>
      ${sinks.length ? `<div class="small muted">성장 · 정한 단계까지 전부(강화는 기대 시도 횟수를 곱함)</div><ul class="mf-list">${more(sinks, top(sinks), '')}</ul>` : ''}
      ${mfTo(x).map(([n, xs]) => `<div class="small muted">${n === '교환' ? '바꿀 수 있는 것' : '바로 쓰는 것'}</div><ul class="mf-conv">${xs.map((c) => `<li>${esc(c.name)} <span class="muted">${mfN(c.qty)}개</span></li>`).join('')}</ul>`).join('')}
      ${!sinks.length && !x.to.length ? '<p class="muted">이 원본의 성장·교환에는 쓰는 곳이 없어요. 나오기만 하고 쌓여요.</p>' : ''}</section></div>`;
}

function mfContents() {
  const d = MF.d;
  const per = (r) => `${r.period === 'day' ? '하루' : '주'} ${r.count}회`;
  const cap = (c) => (c.runs ? `${per(c.runs)}${c.runs.permit ? ' + 허가증' : ''}` : c.pay ? `${per(c.pay)} <span class="muted">(보상 기준)</span>` : c.gives.some((g) => g.win && !g.limits.length) || !c.gives.some((g) => g.win || g.once) ? '제한 없음' : c.gives.some((g) => g.win) ? '<span class="muted">재화마다 다름</span>' : '처음 한 번만');
  const lims = (g) => g.limits.map((l) => ` <span class="muted">${l.period === 'none' ? `모두 ${l.count}회까지` : `${per(l)}까지`}</span>`).join('');
  return tw(`<table id="mf-cont"><thead><tr><th scope="col">묶음</th><th scope="col">콘텐츠</th><th scope="col" class="num">한 판</th><th scope="col">횟수 제한</th><th scope="col">한 번 이길 때(기대 수량)</th><th scope="col">처음·횟수 보상</th></tr></thead><tbody>${d.contents.map((c) => `<tr data-cont="${esc(c.key)}"><td class="small">${esc(c.group || '-')}</td><td>${esc(c.name)}</td><td class="num">${mfN(c.minutes)}분</td><td>${cap(c)}</td>
    <td>${c.gives.filter((g) => g.win).map((g) => `<div class="small"><button class="link mf-it" data-mf-item="${esc(g.item)}">${esc(g.name)}</button> ${mfN(g.win)}${g.chance ? ' <span class="muted">(확률)</span>' : ''}${g.bound != null ? ` <span class="muted">귀속 ${g.bound}%</span>` : ''}${c.pay || c.runs ? '' : lims(g)}</div>`).join('') || '<span class="muted">-</span>'}</td>
    <td>${c.gives.filter((g) => g.once).map((g) => `<div class="small"><button class="link mf-it" data-mf-item="${esc(g.item)}">${esc(g.name)}</button> ${mfN(g.once)}</div>`).join('') || '<span class="muted">-</span>'}</td></tr>`).join('')}</tbody></table>`);
}
