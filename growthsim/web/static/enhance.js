// 본편의 강화 설계: 공용 화면(enhance_ui.js)에 서버 계산·저장·성장 경로 실행을 잇는다. 여기서 셈하지 않는다.
'use strict';

const EH = { view: null, runs: [], saved: [], timer: null, progress: {} };
const ehKey = (sha, saved) => `enh:${sha}:${saved ? `${saved.id}:${saved.version}` : 'new'}`;

async function viewEnhance() {
  const src = EC.src, el = app();
  el.innerHTML = '<p class="muted">불러오는 중…</p>';
  const base = await api('GET', `/api/enhance/base?source=${encodeURIComponent(src)}`);
  if (currentPage() !== 'enhance' || EC.src !== src) return;
  if (!base.design) {
    const rep = (SH.sources || []).find((s) => s.representative) || {};
    el.innerHTML = `<div class="card" id="enh-none"><b>이 원본에는 확률 강화가 있는 장비가 없어요.</b><p>성장단계 표에 성공 확률을 적은 원본을 고르거나 대표 예시를 여세요.</p>${rep.id && rep.id !== src ? `<button class="primary" id="enh-rep">${esc(rep.label || rep.name)} 열기</button>` : ''}</div>`;
    const b = $('#enh-rep'); if (b) b.onclick = () => { ecResetSource(rep.id, true); route(); };
    return;
  }
  EH.runs = base.runs; EH.saved = base.saved;
  const sha = base.source.sha, at = `enh:last:${sha}`;
  let start = null;
  try { start = JSON.parse(sessionStorage.getItem(sessionStorage.getItem(at) || '') || 'null'); } catch (e) { start = null; }
  let notice = '';
  const id = shParts()[1];
  if (id) {
    const x = await api('GET', `/api/enhance/open?id=${encodeURIComponent(id)}`);
    start = { design: x.design, saved: { id: x.id, version: x.version }, dirty: false };
    notice = x.source_changed ? '저장한 뒤 원본이 바뀌었습니다. 저장할 때의 확률과 비용으로 열었습니다' : '';
  }
  el.innerHTML = '<div id="enh-root"></div>';
  const { mount } = await import('/static/enhance_ui.js');
  if (currentPage() !== 'enhance' || !$('#enh-root')) return;
  clearTimeout(EH.timer);
  EH.view = mount($('#enh-root'), {
    base, start, notice, anyone: true,
    compute: (design) => api('POST', '/api/enhance/calc', { design }),
    dirty: (on) => shSetDirty('강화 설계', on),
    keep: (design, saved, clean) => { const k = ehKey(sha, saved); try { sessionStorage.setItem(k, JSON.stringify({ design, saved, dirty: !clean && !!(EH.view && EH.view.state.dirty) })); sessionStorage.setItem(at, k); } catch (e) { toast('이 탭의 임시 보관 공간이 가득 찼어요'); } },
    saved: () => EH.saved, runs: () => EH.runs, confirm: (t) => window.confirm(t), ask: (t, v) => window.prompt(t, v),
    open: async (sid) => { const x = await api('GET', `/api/enhance/open?id=${encodeURIComponent(sid)}`); return { ...x, note: x.source_changed ? '저장한 뒤 원본이 바뀌었습니다. 저장할 때의 확률과 비용으로 열었습니다' : '' }; },
    save: async (design, saved) => {
      // 끊긴 뒤 같은 내용을 다시 누르면 같은 요청 키를 써서 한 번만 저장된다
      const body = JSON.stringify([design, saved]); if (EH.reqFor !== body) { EH.reqFor = body; EH.req = `s${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`; }
      const r = await api('POST', '/api/enhance/save', { design, id: saved ? saved.id : undefined, base_version: saved ? saved.version : undefined, request_key: EH.req });
      EH.saved = [{ id: r.id, name: design.name, version: r.version, saved: r.saved }, ...EH.saved.filter((x) => x.id !== r.id)];
      return r;
    },
    run: async (design, samples) => {
      const r = await api('POST', '/api/enhance/apply', { design, samples, request_key: `r${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}` });
      SH.sources = null; await shSources(); shStatus();
      await ehRuns(src); ehWatch(src);
      const skip = Object.entries(r.skip || {});
      return `${r.plans.length}개 안을 같은 원본·시작일·시드·표본으로 실행합니다${skip.length ? `. 실행하지 않은 안: ${skip.map(([k, v]) => `${design.plans.find((p) => p.id === k).name}(${v[0]})`).join(', ')}` : ''}`;
    },
    progress: (x) => { const j = EH.progress[x.run]; return j ? `${j.state_name} ${Number(j.done || 0).toLocaleString()}/${Number(j.total || 0).toLocaleString()}명` : ''; },
    path: (run) => api('GET', `/api/enhance/path?run=${encodeURIComponent(run)}`),
    person: (run, cond, idx) => api('GET', `/api/enhance/attempts?run=${encodeURIComponent(run)}&cond=${encodeURIComponent(cond)}&idx=${idx}`),
    exportXlsx: (design, names, run) => downloadPost('/api/enhance/export.xlsx', { design, names, run }, '강화_설계.xlsx'),
    footer: '',
  });
  ehWatch(src);
}
async function ehRuns(src) { EH.runs = (await api('GET', `/api/enhance/runs?source=${encodeURIComponent(src)}`)).runs; }
function ehWatch(src) {
  clearTimeout(EH.timer);
  const live = EH.runs.filter((r) => ['queued', 'running'].includes(r.state));
  if (!live.length) return;
  EH.timer = setTimeout(async () => {
    if (currentPage() !== 'enhance' || EC.src !== src) return;
    try { for (const r of live) EH.progress[r.run] = await api('GET', `/api/tempo/job?run=${encodeURIComponent(r.run)}`); await ehRuns(src); } catch (e) { toast(e.message); }
    if (EH.view && $('#enh-root')) EH.view.redraw();
    ehWatch(src);
  }, 2000);
}
