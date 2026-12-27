// 45차 「이전 자료 열기」: 예전 실험·초안·결과·흐름·지급 비교·검토 기준·웹 정책 문서·로드맵 묶음을 읽기 전용으로 연다.
// 이 화면은 GET만 보낸다(수정·새 실행 없음). 예전 주소(#/flow/<id>, #/runs/<id>, #/new/<초안>, #/policy/<문서> …)의 ID를 그대로 받는다.
// 이 브라우저에만 남은 예전 임시 저장(localStorage)은 지우지 않고 먼저 파일로 내보내게 한다(D02).
'use strict';

const AR_KINDS = [
  { k: 'runs', label: '실행 기록', list: '/api/runs', one: (id) => `/api/runs/${id}`, ex: (id) => [[`/api/runs/${id}/report.txt`, '보고서(txt)']] },
  { k: 'results', label: '결과', list: '/api/results', one: (id) => `/api/results/${encodeURIComponent(id)}`,
    ex: (id) => [[`/api/results/${encodeURIComponent(id)}/compare.csv`, '비교표 CSV'], [`/api/results/${encodeURIComponent(id)}/bundle.json`, '묶음 JSON']] },
  { k: 'drafts', label: '실험 초안', list: '/api/drafts', one: (id) => `/api/drafts/${id}` },
  { k: 'flows', label: '흐름 편집 문서', list: '/api/flows', one: (id) => `/api/flows/${id}` },
  { k: 'payout', label: '보상 주는 방법 비교', list: '/api/payout', one: (id) => `/api/payout/${id}` },
  { k: 'criteria', label: '성장·재화 검토 기준', perStudy: true, list: (s) => `/api/review/criteria?study=${s}`, one: (id, s) => `/api/review/criteria/${id}?study=${s}` },
  { k: 'policy', label: '웹 보상 정책 문서', perStudy: true, list: (s) => `/api/content-policy/docs?study=${s}`, one: (id, s) => `/api/content-policy/doc/${id}?study=${s}` },
  { k: 'bundle', label: '로드맵 검토 묶음', list: '/api/roadmap/bundles', one: (id) => `/api/roadmap/bundle/${id}` },
];
// 예전 주소 → 이전 자료 종류
const AR_ALIAS = { flow: 'flows', new: 'drafts', design: 'drafts', review: 'criteria', payout: 'payout', runs: 'runs', results: 'results',
  policy: 'policy', bundle: 'bundle', map: 'results', players: 'players', styles: 'styles' };

function arArr(d) {
  if (Array.isArray(d)) return d;
  if (d && typeof d === 'object') { const v = Object.values(d).find((x) => Array.isArray(x)); if (v) return v; }
  return [];
}
const arId = (x) => String(x.id ?? x.key ?? x.job ?? '');
const arName = (x) => x.title || x.name || x.label || arId(x);
const arWhen = (x) => String(x.updated || x.created || x.saved || x.created_at || '').replace('T', ' ');

function arDownload(name, obj) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(obj, null, 1)], { type: 'application/json' }));
  a.download = name; document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
}

// 이 브라우저에 남은 예전 화면 임시 저장(새 화면이 쓰는 econ41:·srcpol: 키는 제외)
function arLocal() {
  const out = {};
  for (let i = 0; i < localStorage.length; i += 1) {
    const k = localStorage.key(i);
    if (!/^econ41:/.test(k)) out[k] = localStorage.getItem(k);
  }
  return out;
}

async function viewArchive(parts) {
  const [p, a, b] = parts.map((x) => (x ? decodeURIComponent(x) : x));
  const tok = ++EC.tok;
  const gone = () => tok !== EC.tok || currentPage() !== 'old';
  if (!p) return arHome(gone);
  const kind = AR_KINDS.find((x) => x.k === (AR_ALIAS[p] || p));
  if (p === 'players' || p === 'styles') return arStatic(p, gone);
  if (p === 'map' && a && !/^(run|example):/.test(a)) return arOne(AR_KINDS.find((x) => x.k === 'results'), `example:${a}`, null, gone, p);
  if (!kind) { app().innerHTML = `<div class="errbox" id="ar-err">알 수 없는 이전 자료 주소예요: ${esc(p)}</div>`; return; }
  if (p === 'payout' && a === 'list') return arList(kind, gone);
  if (p === 'review' && a) return arOne(kind, b || a, b ? a : null, gone, p);
  if (p === 'policy' && a) return arOne(kind, b || a, b ? a : null, gone, p);
  if (a) return arOne(kind, a, null, gone, p);
  return arList(kind, gone);
}

// 51차: 마영전이 아닌 가상 게임의 저장소 예시는 제품 화면에 보이지 않는다(사용자가 저장한 자료는 그대로 보인다). 예시는 회귀 시험 서버(--fixtures)에서만
async function arMine(url) { const d = arArr(await api('GET', url)); return SH.fixtures ? d : d.filter((x) => !x.example); }
async function arStudies() {
  try { return (await api('GET', '/api/studies')).map((s) => s.id); } catch (e) { return []; }
}

async function arHome(gone) {
  await shSources();
  const studies = await arStudies();
  const counts = {};
  for (const k of AR_KINDS) {
    try {
      if (k.perStudy) { let n = 0; for (const s of studies) { try { n += (await arMine(k.list(s))).length; } catch (e) { /* 그 게임은 없음 */ } } counts[k.k] = n; }
      else counts[k.k] = (await arMine(k.list)).length;
    } catch (e) { counts[k.k] = null; }
  }
  if (gone()) return;
  const loc = arLocal();
  const nloc = Object.keys(loc).length;
  app().innerHTML = `<h1>이전 자료 <span class="small muted">읽기 전용 · 보기·내보내기만</span></h1>
  ${nloc ? `<div class="warnbox" id="ar-local"><b>이 브라우저에만 남은 예전 임시 저장 ${nloc}개</b> — 다른 PC나 브라우저에서는 보이지 않아요. 먼저 파일로 내보내 두세요(지우지 않아요).
    <div class="row"><button class="primary" id="ar-local-export">임시 저장 내보내기(JSON)</button><span class="small muted">${Object.keys(loc).slice(0, 6).map(esc).join(', ')}${nloc > 6 ? ' …' : ''}</span></div></div>` : ''}
  <div class="grid3" id="ar-kinds">${AR_KINDS.map((k) => `<a class="card ar-kind" href="#/old/${k.k}" data-ar="${k.k}"><b>${esc(k.label)}</b><div class="small muted">${counts[k.k] == null ? '읽지 못함' : `${counts[k.k]}개`}</div></a>`).join('')}
    ${SH.fixtures ? `<a class="card ar-kind" href="#/old/players" data-ar="players"><b>플레이 성향 비교(저장본)</b><div class="small muted">보기만</div></a>
    <a class="card ar-kind" href="#/old/styles" data-ar="styles"><b>이전 실험 비교(저장본)</b><div class="small muted">보기만</div></a>` : ''}</div>
  <div class="small muted">새 실험은 「실험」, 정책 편집은 「원본 → 보상 정책」에서 해요. 예전 웹 보상 정책 문서는 보상 정책 화면에서 비교해 가져올 수 있어요.</div>`;
  const le = $('#ar-local-export'); if (le) le.onclick = () => arDownload(`browser_drafts_${new Date().toISOString().slice(0, 10)}.json`, { format: 'browser-local/1', exported: new Date().toISOString(), items: loc });
}

async function arList(kind, gone) {
  let rows = [];
  await shSources();
  if (kind.perStudy) {
    for (const s of await arStudies()) { try { rows = rows.concat((await arMine(kind.list(s))).map((x) => ({ ...x, _study: s }))); } catch (e) { /* 없음 */ } }
  } else rows = await arMine(kind.list);
  if (gone()) return;
  app().innerHTML = `<h1>${esc(kind.label)} <span class="small muted">${rows.length}개 · 읽기 전용</span></h1><div><a href="#/old">← 이전 자료</a></div>
  ${rows.length ? tw(`<table id="ar-list" data-kind="${kind.k}"><thead><tr><th>이름</th><th>ID</th><th>시각</th><th></th></tr></thead><tbody>${rows.map((x) => `<tr data-id="${esc(arId(x))}">
    <td>${esc(arName(x))}${x.example ? ' <span class="badge v-none">예시</span>' : ''}</td><td class="small muted">${esc(arId(x))}${x._study ? ` · ${esc(x._study)}` : ''}</td><td class="small">${esc(arWhen(x))}</td>
    <td><a href="#/old/${kind.k}/${x._study ? `${encodeURIComponent(x._study)}/` : ''}${encodeURIComponent(arId(x))}">열기</a></td></tr>`).join('')}</tbody></table>`) : '<p class="muted" id="ar-empty">저장된 자료가 없어요.</p>'}`;
}

async function arOne(kind, id, study, gone, from) {
  if (kind.perStudy && !study) {                       // 예전 주소에 게임이 없으면 게임마다 찾아본다
    for (const s of await arStudies()) { try { await api('GET', kind.one(id, s)); study = s; break; } catch (e) { /* 다음 */ } }
  }
  let d;
  try { d = await api('GET', kind.one(id, study)); }
  catch (e) { if (gone()) return; app().innerHTML = `<div><a href="#/old/${kind.k}">← ${esc(kind.label)}</a></div><div class="errbox" id="ar-err">${esc(kind.label)} 「${esc(id)}」을(를) 열지 못했어요: ${esc(e.message)}</div>`; return; }
  if (gone()) return;
  const obj = d && typeof d === 'object' ? d : { value: d };
  const top = Object.entries(obj).filter(([, v]) => v == null || ['string', 'number', 'boolean'].includes(typeof v)).slice(0, 16);
  const big = Object.entries(obj).filter(([, v]) => v && typeof v === 'object');
  const ex = kind.ex ? kind.ex(id) : [];
  app().innerHTML = `<h1>${esc(kind.label)} · ${esc(arName(obj.doc || obj) || id)} <span class="badge v-none" id="ar-ro">읽기 전용</span></h1>
  <div class="row"><a href="#/old/${kind.k}">← ${esc(kind.label)} 목록</a>${from && from !== kind.k ? `<span class="small muted">예전 주소 #/${esc(from)}에서 열었어요</span>` : ''}</div>
  <div class="card" id="ar-one" data-kind="${kind.k}" data-id="${esc(id)}">${tw(`<table class="ec-kv"><tbody>${top.map(([k, v]) => `<tr><th>${esc(k)}</th><td>${esc(String(v))}</td></tr>`).join('')}</tbody></table>`)}
    <div class="row"><button id="ar-export">JSON으로 내보내기</button>${ex.map(([u, l]) => `<a class="btnlink" href="${esc(u)}">${esc(l)}</a>`).join('')}</div></div>
  ${big.map(([k, v]) => `<details class="card"><summary>${esc(k)} <span class="small muted">${Array.isArray(v) ? `${v.length}개` : `${Object.keys(v).length}항목`}</span></summary><pre class="small ar-json">${esc(JSON.stringify(v, null, 1).slice(0, 20000))}</pre></details>`).join('')}`;
  $('#ar-export').onclick = () => arDownload(`${kind.k}_${String(id).replace(/[^\w-]/g, '_')}.json`, obj);
}

async function arStatic(p, gone) {
  let d;
  try { d = await api('GET', p === 'players' ? '/api/players' : '/api/styles'); }
  catch (e) { if (gone()) return; app().innerHTML = `<div><a href="#/old">← 이전 자료</a></div><div class="errbox" id="ar-err">저장본을 읽지 못했어요(배포본에 없을 수 있어요): ${esc(e.message)}</div>`; return; }
  if (gone()) return;
  app().innerHTML = `<h1>${p === 'players' ? '플레이 성향 비교' : '이전 실험 비교'} <span class="badge v-none" id="ar-ro">읽기 전용</span></h1><div><a href="#/old">← 이전 자료</a></div>
  <div class="card" id="ar-one" data-kind="${p}"><button id="ar-export">JSON으로 내보내기</button><pre class="small ar-json">${esc(JSON.stringify(d, null, 1).slice(0, 40000))}</pre></div>`;
  $('#ar-export').onclick = () => arDownload(`${p}.json`, d);
}
