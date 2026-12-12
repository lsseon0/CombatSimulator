// 보상 주는 방법 비교: 재화 하나를 누가·어디서·어떤 조건으로·몇 개 받는지 바꾼 후보를 기준안(고정)과 나란히 보고,
// 같은 비교 엔진(growth compare)으로 실행한 결과를 판정·기록한다. 계산·판정은 서버(엔진)가 하고 여기서는 보여 주기만 한다.
'use strict';

const P = { e: null, sel: null, res: null, rid: null, busy: false, timer: null };
const DECISION = { adopt: '채택', reject: '기각', more: '추가 실험' };
const P_VERDICT = { pass: ['통과', 'v-pass'], fail: ['불통과', 'v-fail'], hold: ['보류', 'v-hold'] };
const STATE = { ok: '충족', fail: '미달', straddle: '범위가 기준을 가로지름', unmeasurable: '측정 불가', mismatch: '재생 불일치' };
const vbadge = (v) => { const [t, c] = P_VERDICT[v] || [v || '-', 'v-none']; return `<span class="badge ${c}" data-verdict="${esc(v || '')}">${t}</span>`; };
const rng = (r, f = pct) => (r ? (Math.abs(r[1] - r[0]) < 1e-9 ? f(r[0]) : `${f(r[0])}~${f(r[1])}`) : '-');

async function viewPayout(a, b, c) {
  clearTimeout(P.timer);
  if (!a || a === 'list') return payoutList(b, c);
  const eid = a;
  if (!P.e || P.e.id !== eid) { P.res = null; P.rid = null; P.sel = null; }
  P.e = await api('GET', `/api/payout/${eid}`);
  if (!M.studies) M.studies = await studies();
  if (!P.sel || (P.sel !== P.e.base.key && !P.e.cands.some((x) => x.key === P.sel))) P.sel = P.e.cands[0]?.key || P.e.base.key;
  const rid = b ? decodeURIComponent(b) : P.rid || lastDone()?.rid || null;
  if (rid && (rid !== P.rid || !P.res)) await loadPayoutResult(rid);
  renderPayout();
  if (P.e.runs.some((r) => ['queued', 'running'].includes(r.status))) pollPayout();
}
const lastDone = () => [...P.e.runs].reverse().find((r) => r.status === 'done');

async function payoutList(sid, cur) {
  const ss = await studies();
  const list = await api('GET', `/api/payout${sid ? `?study=${encodeURIComponent(sid)}` : ''}`);
  const rows = list.filter((x) => !cur || x.currency === cur);
  app().innerHTML = `<h1>보상 주는 방법 비교 기록</h1>
    <p class="small muted">맵에서 재화를 누르고 「보상 주는 방법 비교」를 누르면 새 비교가 만들어집니다.${sid ? ` <a href="#/map/${esc(sid)}">맵으로</a>` : ''}</p>
    <div class="row"><button id="pl-example">예제 열기: 2회차 훈련 인장을 어디서 지급할까?(A·B·C)</button></div>
    ${tw(`<table id="pl-table"><thead><tr><th>이름</th><th>비교 기준</th><th>재화</th><th>후보</th><th class="num">결정</th><th>수정</th></tr></thead><tbody>${rows.map((x) => `<tr class="click" data-open="${esc(x.id)}"><td><a href="#/payout/${esc(x.id)}">${esc(x.name)}</a></td><td class="small">${esc((ss.find((s) => s.id === x.study) || {}).label || x.study)}</td><td>${esc(x.currency)}</td><td class="small">${esc(x.cands.join(' · ') || '-')}</td><td class="num">${x.decisions}</td><td class="small">${esc(x.updated)}</td></tr>`).join('') || '<tr><td colspan="6" class="muted">기록 없음</td></tr>'}</tbody></table>`)}`;
  $('#pl-example').onclick = async () => { const e = await api('POST', '/api/payout/example', { study: 'campaign_seal' }); location.hash = `#/payout/${e.id}`; };
}

async function loadPayoutResult(rid) {
  P.rid = rid;
  try { P.res = await api('GET', `/api/payout-result?rid=${encodeURIComponent(rid)}&currency=${encodeURIComponent(P.e.currency)}&exp=${P.e.id}`); }
  catch (err) { P.res = null; toast(err.message); }
}

function pollPayout() {
  clearTimeout(P.timer);
  P.timer = setTimeout(async () => {
    if (currentPage() !== 'payout' || !location.hash.startsWith('#/payout/')) return;
    const before = P.e.runs.map((r) => r.status).join();
    P.e = await api('GET', `/api/payout/${P.e.id}`);
    const now = P.e.runs.map((r) => r.status).join();
    const running = P.e.runs.some((r) => ['queued', 'running'].includes(r.status));
    if (before !== now) {
      const done = lastDone();
      if (done && done.rid !== P.rid && !running) { await loadPayoutResult(done.rid); toast('실행 완료: 결과를 갱신했습니다(선택한 후보·플레이어 유지)'); }
      renderPayout();
    } else { const el = $('#p-runs'); if (el) el.innerHTML = runsHtml(); bindRuns(); }
    if (running) pollPayout();
  }, 1500);
}

// ------------------------------------------------------------------ 그리기
function renderPayout() {
  const e = P.e, t = e.table;
  const keys = [e.base.key, ...e.cands.map((c) => c.key)];
  const label = (k) => (k === e.base.key ? e.base.label : e.cands.find((c) => c.key === k)?.label || k);
  const chips = keys.map((k) => `<button class="chip ${k === P.sel ? 'on' : ''}" data-csel="${esc(k)}">${k === e.base.key ? '기준안 ' : ''}${esc(k)} · ${esc(trunc(label(k), 28))}${k === e.base.key ? ' (고정)' : ''}</button>`).join('');
  const sel = e.cands.find((c) => c.key === P.sel);
  app().innerHTML = `
  <div class="maphead"><h1>보상 주는 방법 비교: ${esc(t.name)}</h1>
    <span class="small muted">${esc(e.name)} · 기준안은 비교를 시작한 순간의 설정으로 고정됩니다 · <a href="#/map/${esc(e.study)}${e.base.draft ? '/' + esc(e.base.draft) : ''}">맵으로</a> · <a href="#/payout/list/${esc(e.study)}/${esc(e.currency)}">비교 기록</a></span></div>
  <div class="row" id="p-chips">${chips}<button id="p-clone" title="선택한 안(기준안이면 기준안)을 복제해 새 후보를 만듭니다">+ 후보 복제</button>${e.cands.length ? '' : '<button id="p-example" class="link">예제 후보 B·C 불러오기</button>'}</div>
  ${sel ? `<div class="card" id="p-edit"><div class="row"><label class="f grow">후보 이름<input type="text" id="p-label" value="${esc(sel.label)}" maxlength="80"></label><button id="p-del">후보 삭제</button></div>
    ${opsHtml(sel)}</div>` : '<div class="card small muted" id="p-edit">기준안은 고정입니다. 「+ 후보 복제」로 후보를 만든 뒤 지급처를 옮기거나 첫 성공·반복 지급을 나누세요.</div>'}
  <h2>지급 규칙 나란히 (${esc(t.name)})</h2>
  ${tableHtml(keys, label)}
  <h2>실행</h2>
  <div class="card" id="p-runbox">${runBoxHtml()}</div>
  <div id="p-runs">${runsHtml()}</div>
  <section id="p-result">${P.res ? resultHtml() : '<div class="card muted">아직 결과가 없습니다. 「변경 전후 비교」를 누르거나 대표 결과를 여세요.</div>'}</section>
  <h2>결정 기록</h2>
  <div class="card" id="p-decide">${decideHtml()}</div>
  <div id="p-decisions">${decisionsHtml()}</div>`;
  bindPayout();
}

function opsHtml(c) {
  const p = c.pack, cur = P.e.currency;
  const rows = P.e.table.rows.flatMap((r) => (r.by[c.key] || []).filter((s) => s.kind === 'rule' && s.amount != null && !s.sequence).map((s) => s));
  const contents = Object.entries(p.contents).sort((a, b) => String(a[1].region).localeCompare(String(b[1].region)) || a[1].name.localeCompare(b[1].name));
  const cOpts = (selv) => contents.map(([k, d]) => `<option value="${esc(k)}" ${k === selv ? 'selected' : ''}>${esc(d.name)}${d.region && p.regions?.[d.region] ? ` · ${esc(p.regions[d.region].name)}` : ''}</option>`).join('');
  const firstContent = rows[0]?.content || contents[0]?.[0];
  return `<div class="grid2">
    <div><b>지급처 이동</b> <span class="small muted">원래 활동은 그대로 두고 그 활동의 ${esc(P.e.table.name)} 지급만 옮깁니다(같은 발동 조건).</span>
      <div class="row"><label class="f">옮길 지급<select id="op-rule">${rows.map((s) => `<option value="${esc(s.id)}" data-amt="${s.amount}">${esc(s.name)} · ${esc(s.when_text)} ${s.amount}</option>`).join('') || '<option value="">이 후보에는 옮길 지급 규칙이 없음</option>'}</select></label>
      <label class="f">새 지급처(활동)<select id="op-to">${cOpts('f_return')}</select></label><label class="f">수량<input type="number" id="op-amt" min="0" value="${rows[0]?.amount ?? 1}"></label><button id="op-move" ${rows.length ? '' : 'disabled'}>이동</button></div></div>
    <div><b>첫 성공·반복 지급 분리</b> <span class="small muted">성공마다 n개 + ${p.pack?.schema === 'growth-pack/3' ? '해당 회차 첫 성공' : '최초 성공'}에 m개 추가</span>
      <div class="row"><label class="f">활동<select id="op-content">${cOpts(firstContent)}</select></label><label class="f">성공마다<input type="number" id="op-rep" min="0" value="1"></label><label class="f">첫 성공 추가<input type="number" id="op-first" min="0" value="4"></label><button id="op-split">적용</button></div></div>
  </div><div class="small muted">다른 재화도 같은 방식으로 편집합니다. 직접 수치를 바꾸려면 맵에서 이 후보 설정을 편집하세요.</div>`;
}

function pRuleText(s) {
  if (s.sequence) return `${s.when_text}: 순서별 ${s.sequence.join('·')}${s.then ? ` 이후 ${s.then}` : ''}`;
  return `${s.when_text} ${s.amount}${s.limit ? ` (상한 ${esc(JSON.stringify(s.limit))})` : ''}${s.requires.length ? ` · 조건 ${s.requires.join(', ')}` : ''}`;
}
function tableHtml(keys, label) {
  const t = P.e.table;
  const head = keys.map((k) => `<th>${esc(k)}${k === P.e.base.key ? ' 기준안' : ''}<div class="small muted">${esc(trunc(label(k), 26))}</div></th>`).join('');
  const rows = t.rows.map((r) => `<tr data-row="${esc(r.key)}"><td><b>${esc(r.name)}</b><div class="small muted">${esc(r.region_name || '수령 보상')}${r.unlock.length ? ` · 선택 조건: ${esc(r.unlock.join(', '))}` : ''}</div></td>
      ${keys.map((k) => { const x = r.by[k] || []; const cu = r.cumulative[k]; return `<td class="${r.changed[k] ? 'chg' : ''}" data-cell="${esc(k)}">${x.length ? x.map((s) => `<div>${pRuleText(s)}</div>`).join('') : '<span class="muted">지급 없음</span>'}
        ${cu ? `<div class="small cum" data-cum="${esc(k)}">1·2·3번째 성공 누적: <b>${cu.cumulative.join(' → ')}</b>${cu.notes.length ? ` <span class="muted">(${esc(cu.notes.join(', '))})</span>` : ''}</div>` : ''}</td>`; }).join('')}</tr>`).join('');
  const costs = `<tr class="small"><td>사용처(비용)</td>${keys.map((k) => `<td>${Object.entries(t.costs[k] || {}).map(([i, n]) => `${esc(i)} ${n}`).join('<br>') || '-'}</td>`).join('')}</tr>`;
  return tw(`<table id="p-table"><thead><tr><th>지급처(누가·어디서·조건)</th>${head}</tr></thead><tbody>${rows || `<tr><td colspan="${keys.length + 1}" class="muted">이 재화를 주는 곳이 없습니다</td></tr>`}${costs}</tbody></table>`) +
    '<p class="small muted">누적은 같은 회차에서 그 활동을 처음 1·2·3번 성공했을 때의 지급량입니다(실패는 지급·첫 성공 자격을 쓰지 않음). 노란 칸 = 기준안과 다른 규칙.</p>';
}

function runBoxHtml() {
  const c = M.chart;
  const all = (P.res && P.res.cohorts) || ['novice_25', 'expert_25', 'novice_50', 'expert_50'];
  const chosen = c.pCohorts || all;
  const ex = (M.studies || []).find((s) => s.id === P.e.study);
  return `<div class="row"><span class="small">실험할 플레이어</span>${['novice_25', 'expert_25', 'novice_50', 'expert_50'].map((co) => `<label class="small"><input type="checkbox" data-pco="${co}" ${chosen.includes(co) ? 'checked' : ''}> ${esc(co)}</label>`).join('')}
    <label class="f">변경 전후 비교 인원(시드당)<input type="number" id="p-qruns" min="10" max="2000" value="${c.pRuns || 60}"></label>
    <button class="primary" id="p-quick" ${P.busy ? 'disabled' : ''}>변경 전후 비교</button>
    <button id="p-formal" ${P.busy ? 'disabled' : ''} title="후보별 1,000명 × 시드 3개 × 네 플레이어 묶음(오래 걸림)">정식 실험(1,000명 × 시드 3)</button>
    ${ex && ex.example && P.e.study === 'campaign_seal' ? `<button class="link" id="p-rep">대표 결과 열기(1,000명 × 시드 3)</button>` : ''}</div>
    <div class="small muted">기준안·후보·미도입 참조를 같은 시드·플레이어·관측 범위로 실행합니다. 동일 활동 재생(기준안 활동 기록에 각 지급 규칙 적용)과 경로 선택 허용(판정)을 함께 돌립니다.</div>`;
}
function runsHtml() {
  const rs = [...P.e.runs].reverse();
  if (!rs.length) return '';
  return tw(`<table id="p-runlist" class="small"><thead><tr><th>실행</th><th>종류</th><th>상태</th><th>표본</th><th>생성</th><th></th></tr></thead><tbody>${rs.map((r) => `<tr class="${r.rid === P.rid ? 'sel' : ''}"><td><code>${esc(r.rid)}</code></td><td>${r.kind === 'formal' ? '정식' : '빠른'}</td><td>${statusBadge(r.status)}${r.stale ? ' <span class="badge v-none">수정 전 설정</span>' : ''}</td><td>${r.runs}명 × 시드 ${(r.seeds || []).join(',')} · ${r.cohorts.length}결과를 볼 플레이어</td><td>${esc(r.created)}</td><td>${r.status === 'done' ? `<a href="#/payout/${esc(P.e.id)}/${esc(r.rid)}" data-openrun="${esc(r.rid)}">결과 보기</a>` : r.error ? esc(trunc(r.error, 60)) : ''}</td></tr>`).join('')}</tbody></table>`);
}

function resultHtml() {
  const r = P.res, e = P.e;
  const co = r.cohorts.includes(M.chart.cohort) ? M.chart.cohort : r.cohorts[0];
  const lab = (k) => r.labels[k] || k;
  const heads = r.candidates.map((k) => {
    const v = r.verdicts[k]; if (!v) return '';
    const w = v.weakest;
    return `<li data-head="${esc(k)}">${vbadge(v.verdict)} <b>${esc(lab(k))}</b> — ${w ? `가장 취약: <b>${esc(w.cohort_label)}</b> · ${esc(w.goal || '')} ${w.deadline_text ? `(${esc(w.deadline_text)})` : ''} · 관측 ${rng(w.range, w.metric.startsWith('achievement_delta') ? pp : pct)} vs 기준 ${w.metric.startsWith('achievement_delta') ? `하락 ≤ ${pct(-w.threshold, 0).replace('%', '%p')}` : `≥ ${pct(w.threshold, 0)}`} → <b class="${w.margin < 0 ? 'err' : ''}">${pp(w.margin)}</b>
      <button class="link" data-flow="${esc(k)}" data-co="${esc(w.cohort)}" data-goal="${esc(w.goal || '')}">맵에서 재화 흐름 보기</button>` : '평가할 검사 없음'}${v.missing.length ? ` <span class="small muted">(검사 누락 ${v.missing.length}건: 실행하지 않은 플레이어·모드)</span>` : ''}</li>`;
  }).join('');
  const cos = r.cohorts.map((x) => `<option value="${esc(x)}" ${x === co ? 'selected' : ''}>${esc(r.cohort_labels[x] || x)}</option>`).join('');
  return `<h2>결과 <code class="small">${esc(r.rid)}</code> <span class="small muted">${esc(r.title || '')} · 후보당 ${r.runs_per_seed}명 × 시드 ${r.seeds.join(', ')} · 판정 기준 ${esc(r.acceptance_version?.id || r.acceptance.id || '')}${r.acceptance_version?.version ? `/${esc(r.acceptance_version.version)}` : ''}</span></h2>
    ${r.stale ? '<div class="stale" id="p-stale">수정 전 결과: 이 실행 뒤에 후보(지급 규칙)를 바꿨습니다. 아래 판정은 실행 당시 설정 기준입니다. 다시 실행하면 갱신됩니다.</div>' : ''}
    ${r.runs_per_seed < 1000 || r.seeds.length < 3 ? '<div class="small muted">변경 전후 비교 표본입니다. 채택 판단은 정식 실험(1,000명 × 시드 3)으로 하세요.</div>' : ''}
    <ul class="headline" id="p-head">${heads}</ul>
    <div class="row"><label class="f">결과를 볼 플레이어(표 기준)<select id="p-co">${cos}</select></label><span class="small muted">모든 표는 같은 결과를 볼 플레이어 기준입니다. 판정 표는 네 플레이어 묶음를 모두 보여 줍니다.</span></div>
    ${fixedHtml(r, co)}${linkedHtml(r, co)}${verdictHtml(r)}${followHtml(r, co)}`;
}

function fixedHtml(r, co) {
  if (!Object.keys(r.fixed).length) return '';
  const rows = r.candidates.map((k) => {
    const f = r.fixed[k]?.[co]; if (!f) return '';
    return r.contents.map((c, i) => { const x = f.contents[c] || {}; const rules = Object.entries(x.rules || {});
      return `<tr>${i ? '' : `<td rowspan="${r.contents.length}"><b>${esc(k)}</b> <span class="small">${esc(trunc(r.labels[k], 30))}</span></td>`}<td>${esc(r.content_names[c])}</td><td class="num">${num(x.attempts, 2)}</td><td class="num">${num(x.successes, 2)}</td>
        <td class="small">${rules.map(([rid, y]) => `${esc(y.when_text)} ${y.amount}: 발동 ${num(y.fired, 2)}회 → ${num(y.granted, 2)}`).join('<br>') || '<span class="muted">지급 없음</span>'}</td><td class="num"><b>${num(x.granted, 2)}</b></td>
        ${i ? '' : `<td class="num" rowspan="${r.contents.length}">${num(f.inflow, 2)}</td><td class="num" rowspan="${r.contents.length}"><b>${f.per100 == null ? '-' : num(f.per100, 3)}</b></td>`}</tr>`; }).join('');
  }).join('');
  return `<h3>동일 활동 재생: 같은 활동 기록에 각 지급 규칙 적용 (${esc(r.cohort_labels[co])})</h3>
    ${tw(`<table id="p-fixed"><thead><tr><th>후보</th><th>지급처</th><th class="num">시도(1인)</th><th class="num">성공 = 지급 기회(1인)</th><th>규칙별 발동·지급</th><th class="num">실제 지급량</th><th class="num">${esc(r.currency_name)} 유입 합계</th><th class="num">관측 플레이 100분당 유입</th></tr></thead><tbody>${rows}</tbody></table>`)}
    <p class="small muted">활동 기록은 기준안(${esc(r.baseline)})의 실제 선택을 그대로 씁니다. 지급 수량이 같아도 그 활동을 하는 빈도가 다르면 공급량이 달라집니다(예: 옛 야영지 복귀를 덜 하던 기록에서는 B의 공급이 줄어듭니다).</p>`;
}

function linkedHtml(r, co) {
  const keys = r.keys;
  const gnew = r.new_goals, gcom = r.common_goals;
  const row = (k) => {
    const L = r.linked[k]?.[co]; if (!L) return '';
    const isRef = k === '@reference';
    const cell = (g) => { const x = L.goals[g]; if (!x) return '<td class="num na">해당 없음</td><td class="num na">해당 없음</td>';
      return `<td class="num">${rng(x.range_entrants)} <span class="small muted">(${x.entrants ?? '-'}명)</span>${x.seed_range_entrants ? `<div class="small muted">시드별 ${rng(x.seed_range_entrants)}</div>` : ''}</td><td class="num">${rng(x.range)}</td>`; };
    const dcell = (g) => { const x = L.goals[g]; if (!x) return '<td class="num na">해당 없음</td>'; if (isRef) return `<td class="num">${pct(x.rate)}</td>`;
      return `<td class="num ${x.delta_ref != null && x.delta_ref < -0.05 ? 'neg' : ''}">${x.delta_ref == null ? pct(x.rate) : `${pp(x.delta_ref)}${x.delta_ref_range && Math.abs(x.delta_ref_range[1] - x.delta_ref_range[0]) > 1e-9 ? `<div class="small muted">범위 ${rng(x.delta_ref_range, pp)}</div>` : ''}`}</td>`; };
    const mcell = (c) => { const m = L.minutes[c]; return m ? `<td class="num">${num(m.minutes, 1)}분<div class="small muted">실패 ${num(m.fail_minutes, 1)}분 · 시도 ${num(m.attempts, 2)}</div></td>` : '<td class="num na">해당 없음</td>'; };
    return `<tr data-lk="${esc(k)}"><td><b>${esc(isRef ? '미도입 참조' : k)}</b> <span class="small">${esc(trunc(r.labels[k] || '', 28))}</span></td>${gnew.map(cell).join('')}${gcom.map(dcell).join('')}${r.contents.map(mcell).join('')}
      <td class="num">${L.defined ? gnew.map((g) => pct(L.shortage[g] ?? 0)).join(' / ') : '<span class="na">해당 없음</span>'}</td><td class="num">${L.end ? `${num(L.end.p50, 0)} / ${num(L.end.p90, 0)}` : '<span class="na">해당 없음</span>'}</td></tr>`;
  };
  return `<h3>경로 선택 허용(판정 모드): 실제 플레이 결과 (${esc(r.cohort_labels[co])})</h3>
    ${tw(`<table id="p-linked"><thead><tr><th>안</th>${gnew.map((g) => `<th class="num">${esc(g)} 진입자 달성률<div class="small muted">${esc(r.goal_defs[g].deadline_text)} · 관측 중단 범위</div></th><th class="num">${esc(g)} 전체 시작자</th>`).join('')}
      ${gcom.map((g) => `<th class="num">${esc(g)} 참조 대비<div class="small muted">${esc(r.goal_defs[g].deadline_text)}</div></th>`).join('')}${r.contents.map((c) => `<th class="num">${esc(r.content_names[c])} 시간(1인)</th>`).join('')}
      <th class="num">${gnew.map(esc).join('/')} 기한 시점 ${esc(r.currency_name)} 부족률</th><th class="num">기말 잔고 P50 / P90</th></tr></thead><tbody>${keys.map(row).join('')}</tbody></table>`)}
    <p class="small muted">공통 목표 변화는 미도입 참조 대비(전체 시작자 기준). 범위 = 관측 중단 표본을 달성·미달로 볼 때의 가능한 범위, 시드별 = 시드마다 따로 낸 값의 최소~최대(표본 편차). 활동 시간에는 실패 시도가 포함됩니다.</p>`;
}

function verdictHtml(r) {
  const rules = r.acceptance.rules || [];
  const rows = r.candidates.map((k) => {
    const v = r.verdicts[k]; if (!v) return '';
    const items = [...v.fails, ...v.holds];
    const checks = (v.fails || []).concat(v.holds || []);
    const cells = rules.map((rl) => `<td>${r.cohorts.map((co) => {
      const it = items.find((x) => x.rule === rl.id && x.cohort === co);
      const state = it ? it.state : (v.missing.some((x) => x.rule === rl.id && x.cohort === co) ? 'missing' : 'ok');
      const cls = state === 'ok' ? 'ok' : state === 'fail' ? 'bad' : 'hold';
      const metricDelta = rl.metric.startsWith('achievement_delta');
      return `<div class="vc ${cls}">${esc(r.cohort_labels[co] || co)}: ${state === 'missing' ? '미실행' : it ? `<button class="link" data-flow="${esc(k)}" data-co="${esc(co)}" data-goal="${esc(rl.goal || worstGoal(r, k, co, rl.goals || []) || '')}">${esc(STATE[state] || state)} ${rng(it.range, metricDelta ? pp : pct)}</button>` : '충족'}</div>`;
    }).join('')}</td>`).join('');
    return `<tr><td>${vbadge(v.verdict)} <b>${esc(k)}</b></td>${cells}</tr>`;
  }).join('');
  return `<h3>판정(기존 통과·불통과·보류 규칙, ${esc(r.acceptance.id || '')})</h3>
    ${tw(`<table id="p-verdict"><thead><tr><th>후보</th>${rules.map((rl) => `<th>${esc(rl.label || rl.id)}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table>`)}
    <p class="small muted">미달·보류 항목을 누르면 같은 후보·결과를 볼 플레이어·목표 기한 구간이 선택된 맵에서 ${esc(r.currency_name)} 흐름을 봅니다.</p>`;
}

function worstGoal(r, k, co, goals) {                 // 여러 목표 규칙: 그 결과를 볼 플레이어에서 가장 크게 떨어진 목표
  const L = r.linked[k]?.[co]; if (!L) return goals[0];
  return goals.filter((g) => L.goals[g] && L.goals[g].delta_ref != null).sort((a, b) => L.goals[a].delta_ref - L.goals[b].delta_ref)[0] || goals[0];
}
function followHtml(r, co) {
  if (!r.followup_goals.length) return '';
  const rows = r.keys.map((k) => { const f = r.followups[k]?.[co]; if (!f) return '';
    return `<tr><td>${esc(k === '@reference' ? '미도입 참조' : k)}</td>${r.followup_goals.map((g) => { const x = f[g]; return x ? `<td class="num">진입 ${x.entrants ?? '-'}명 · 전체 ${pct(x.rate)}<div class="small muted">관측 중단 ${x.censored}명 → 가능 범위 ${rng(x.range)}${x.range_entrants ? ` (진입자 ${rng(x.range_entrants)})` : ''}</div></td>` : '<td class="na">해당 없음</td>'; }).join('')}</tr>`; }).join('');
  return `<h3>후속 영향(판정 밖): ${r.followup_goals.map(esc).join('·')} (${esc(r.cohort_labels[co])})</h3>
    ${tw(`<table id="p-follow"><thead><tr><th>안</th>${r.followup_goals.map((g) => `<th>${esc(g)} ${esc(r.goal_defs[g].name)}<div class="small muted">${esc(r.goal_defs[g].deadline_text)}</div></th>`).join('')}</tr></thead><tbody>${rows}</tbody></table>`)}
    <p class="small muted">관측 중단 범위는 관측 시간이 끝나 결과를 모르는 표본 때문에 생기는 범위이고, 위 표의 시드별 값은 시드 간 편차입니다. 둘은 다른 불확실성입니다.</p>`;
}

function decideHtml() {
  const r = P.res;
  if (!r) return '<span class="small muted">결과를 연 뒤 결정을 기록합니다.</span>';
  return `<div class="row"><label class="f">후보<select id="d-cand">${r.candidates.map((k) => `<option value="${esc(k)}">${esc(k)} ${esc(trunc(r.labels[k], 30))} · ${P_VERDICT[r.verdicts[k]?.verdict]?.[0] || '-'}</option>`).join('')}</select></label>
    ${Object.entries(DECISION).map(([k, l]) => `<label class="small"><input type="radio" name="d-dec" value="${k}" ${k === 'more' ? 'checked' : ''}> ${l}</label>`).join('')}
    <label class="f grow">이유<textarea id="d-reason" rows="2" maxlength="2000" placeholder="예: 초보·25분에서 N1이 기준에 못 미침. 지급량 조정안을 추가로 실험"></textarea></label>
    <button class="primary" id="d-save">결정 저장</button></div>
    <div class="small muted">후보 스냅숏(팩 해시)·실행 ID(${esc(r.rid)})·시드·엔진·판정 기준 버전·가장 취약한 플레이어 묶음이 함께 저장됩니다.</div>`;
}
function decisionsHtml() {
  const ds = [...(P.e.decisions || [])].reverse();
  if (!ds.length) return '';
  return tw(`<table id="p-declist" class="small"><thead><tr><th>시각</th><th>결정</th><th>후보</th><th>판정</th><th>가장 취약한 결과를 볼 플레이어</th><th>이유</th><th>근거</th><th></th></tr></thead><tbody>${ds.map((d) => `<tr data-dec="${esc(d.id)}"><td>${esc(d.at)}</td><td><b>${esc(DECISION[d.decision])}</b></td><td>${esc(d.cand)} ${esc(trunc(d.cand_label || '', 24))}</td><td>${vbadge(d.verdict)}${d.stale ? ' <span class="badge v-none">수정 전 결과</span>' : ''}</td>
    <td>${d.weakest ? `${esc(d.weakest.cohort_label)} · ${esc(d.weakest.goal || '')} ${rng(d.weakest.range, d.weakest.metric.startsWith('achievement_delta') ? pp : pct)}` : '-'}</td><td>${esc(d.reason)}</td>
    <td>실행 <code>${esc(d.rid)}</code> · 시드 ${esc((d.seeds || []).join(','))} × ${d.runs_per_seed}명 · 스냅숏 <code>${esc((d.snapshot_sha256 || '').slice(0, 12))}</code> · 엔진 ${esc((d.engine?.commit || '').slice(0, 7))}${d.engine?.dirty ? '+' : ''} · 기준 ${esc(d.acceptance?.id || '')}/${esc(d.acceptance?.version || '')}</td>
    <td><a href="#/payout/${esc(P.e.id)}/${esc(d.rid)}" data-reopen="${esc(d.rid)}">다시 열기</a> · <a href="#/map/run/${esc(d.rid)}/${esc(d.cand)}">당시 설정</a></td></tr>`).join('')}</tbody></table>`);
}

// ------------------------------------------------------------------ 동작
async function savePayout(cands) {
  P.e = await api('POST', '/api/payout', { id: P.e.id, study: P.e.study, currency: P.e.currency, cands: cands.map((c) => ({ key: c.key, label: c.label, pack: c.pack })) });
  if (P.res) P.res.stale = P.e.runs.find((x) => x.rid === P.res.rid)?.stale ?? P.res.stale;
  renderPayout();
}
function nextKey() { const used = new Set([P.e.base.key, ...P.e.cands.map((c) => c.key)]); for (const ch of 'ABCDEFGHIJKLMNOPQRSTUVWXYZ') if (!used.has(ch)) return ch; return `K${used.size}`; }
async function runPayout(kind) {
  const c = M.chart;
  const cohorts = $$('[data-pco]').filter((x) => x.checked).map((x) => x.dataset.pco);
  if (!cohorts.length) { toast('실험할 플레이어를 하나 이상 고르세요'); return; }
  c.pCohorts = cohorts; saveChart();
  if (kind === 'formal' && !confirm('후보별 1,000명 × 시드 3개 × 선택한 플레이어 × 두 모드로 실행합니다. 오래 걸립니다(수십 분 이상). 실행할까요?')) return;
  P.busy = true; renderPayout();
  try {
    await api('POST', `/api/payout/${P.e.id}/run`, { kind, cohorts, ...(kind === 'quick' ? { runs: c.pRuns || 60, seeds: [1] } : {}) });
    P.busy = false;
    P.e = await api('GET', `/api/payout/${P.e.id}`); renderPayout(); pollPayout();
    toast(kind === 'formal' ? '정식 실험을 대기열에 넣었습니다' : '변경 전후 비교를 실행합니다');
  } catch (err) { P.busy = false; toast(err.message); renderPayout(); }
}
function openPayoutFlowMap(k, co, goal) {
  // 같은 후보·결과를 볼 플레이어·목표 기한 구간을 고른 채로 맵(실행 당시 설정, 읽기 전용)에서 재화 흐름을 본다
  const r = P.res; const gd = r.goal_defs[goal];
  Object.assign(M.chart, { cur: r.currency, cohort: co, cand: k, modeUser: 'linked' });
  if (gd && gd.deadline?.unit === 'cycle_minutes') Object.assign(M.chart, { cycle: String(gd.cycle), lo: 0, hi: gd.deadline.value });
  else if (gd && gd.deadline?.unit === 'play_minutes') Object.assign(M.chart, { cycle: '', lo: 0, hi: gd.deadline.value });
  saveChart();
  location.hash = `#/map/run/${r.rid}/${k}`;
}
function bindRuns() { $$('[data-openrun]').forEach((a) => a.onclick = async (ev) => { ev.preventDefault(); await loadPayoutResult(a.dataset.openrun); if (currentPage() !== 'payout') return; history.replaceState(null, '', `#/payout/${P.e.id}/${a.dataset.openrun}`); renderPayout(); }); }  // 불러오는 사이 다른 화면으로 갔으면 주소를 되돌리지 않는다
function bindPayout() {
  const e = P.e;
  $$('[data-csel]').forEach((b) => b.onclick = () => { P.sel = b.dataset.csel; renderPayout(); });
  $('#p-clone').onclick = async () => {
    const src = P.sel === e.base.key ? e.base : e.cands.find((c) => c.key === P.sel);
    const k = nextKey();
    const cands = [...e.cands, { key: k, label: `${k} (${src.key} 복제)`, pack: clone(src.pack) }];
    P.sel = k; await savePayout(cands).catch((err) => toast(err.message));
  };
  const exb = $('#p-example'); if (exb) exb.onclick = async () => {
    const ex = await api('POST', '/api/payout/example', { study: e.study }).catch((err) => { toast(err.message); return null; });
    if (ex) location.hash = `#/payout/${ex.id}`;
  };
  const sel = e.cands.find((c) => c.key === P.sel);
  if (sel) {
    $('#p-label').onchange = (ev) => { sel.label = ev.target.value.trim() || sel.key; savePayout(e.cands).catch((err) => toast(err.message)); };
    $('#p-del').onclick = () => { if (!confirm(`후보 ${sel.key}를 삭제할까요?`)) return; P.sel = e.base.key; savePayout(e.cands.filter((c) => c !== sel)).catch((err) => toast(err.message)); };
    const rsel = $('#op-rule'); if (rsel) rsel.onchange = () => { const o = rsel.selectedOptions[0]; if (o) $('#op-amt').value = o.dataset.amt; };
    $('#op-move').onclick = async () => {
      try {
        const r = await api('POST', '/api/payout/op', { study: e.study, pack: sel.pack, currency: e.currency, op: 'move', rule: $('#op-rule').value, to: $('#op-to').value, amount: Number($('#op-amt').value) });
        sel.pack = r.pack; await savePayout(e.cands); toast('지급처를 옮겼습니다');
      } catch (err) { toast(err.message); }
    };
    $('#op-split').onclick = async () => {
      try {
        const r = await api('POST', '/api/payout/op', { study: e.study, pack: sel.pack, currency: e.currency, op: 'split', content: $('#op-content').value, repeat: Number($('#op-rep').value), first: Number($('#op-first').value) });
        sel.pack = r.pack; await savePayout(e.cands); toast('첫 성공·반복 지급을 나눴습니다');
      } catch (err) { toast(err.message); }
    };
  }
  $('#p-quick').onclick = () => runPayout('quick');
  $('#p-formal').onclick = () => runPayout('formal');
  $('#p-qruns').onchange = (ev) => { M.chart.pRuns = Math.max(10, Math.min(2000, Number(ev.target.value) || 60)); saveChart(); };
  const rep = $('#p-rep'); if (rep) rep.onclick = async () => { await loadPayoutResult(`example:${e.study}`); if (currentPage() !== 'payout') return; history.replaceState(null, '', `#/payout/${e.id}/example:${e.study}`); renderPayout(); };
  bindRuns();
  const co = $('#p-co'); if (co) co.onchange = () => { M.chart.cohort = co.value; saveChart(); renderPayout(); };
  $$('[data-flow]').forEach((b) => b.onclick = () => openPayoutFlowMap(b.dataset.flow, b.dataset.co, b.dataset.goal));
  const ds = $('#d-save'); if (ds) ds.onclick = async () => {
    const reason = $('#d-reason').value.trim();
    if (!reason) { toast('이유를 적어 주세요'); return; }
    try {
      await api('POST', `/api/payout/${e.id}/decision`, { rid: P.res.rid, cand: $('#d-cand').value, decision: $$('[name=d-dec]').find((x) => x.checked).value, reason });
      P.e = await api('GET', `/api/payout/${e.id}`); renderPayout(); toast('결정을 기록했습니다');
    } catch (err) { toast(err.message); }
  };
}
