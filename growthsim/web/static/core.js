// 45차 공용 화면 도우미: 새 화면(원본·실험·결과·이전 자료)과 이전 화면 호환 모드가 같이 쓴다. 계산하지 않는다.
'use strict';

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pct = (v, d = 1) => (v == null ? '-' : (v * 100).toFixed(d) + '%');
const pp = (v, d = 1) => (v == null ? '-' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(d)}%p`);
const num = (v, d = 1) => (v == null ? '-' : Number.isInteger(v) ? String(v) : Number(v).toFixed(d));
const clone = (o) => JSON.parse(JSON.stringify(o));
const app = () => $('#app');
const tw = (html) => `<div class="tw">${html}</div>`;           // 넓은 표만 안에서 가로 스크롤
const NA = '<span class="na" title="미도입 참조에는 이 항목이 없습니다">해당 없음</span>';

// ---------- 공용 대화상자(지도·표·검토 화면이 같이 씀) ----------
function dlgOpen(html, bind, label = '대화상자') {
  const box = $('#entity');
  box.innerHTML = `<div class="dlg-in" role="dialog" aria-modal="true" aria-label="${esc(label)}">${html}</div>`;
  box.classList.add('on');
  const close = () => box.classList.remove('on');
  if (bind) bind(box, close);
  const first = box.querySelector('input,select,button'); if (first) first.focus();
  return close;
}

function toast(msg) {
  const t = $('#toast'); t.textContent = msg; t.classList.add('on');
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove('on'), 2800);
}

async function api(method, url, body) {
  const r = await fetch(url, { method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined });
  const ct = r.headers.get('Content-Type') || '';
  const data = ct.includes('json') ? await r.json() : await r.text();
  if (!r.ok) {
    let msg = (data && data.error) || r.statusText;
    // 화면(정적 파일)은 새 버전인데 서버가 업데이트 전 코드로 떠 있으면 새 API를 몰라 404가 난다
    if (r.status === 404 && msg === '없는 주소' && url.startsWith('/api/')) msg += ' — 서버가 업데이트 전 코드로 실행 중일 수 있습니다. 서버 창을 닫고 Start-EconomySimulator.cmd를 다시 실행하세요.';
    const e = new Error(msg); e.data = data; e.status = r.status; throw e;
  }
  return data;
}

async function downloadPost(url, body, filename) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok) { const d = await r.json().catch(() => ({})); throw new Error(d.error || r.statusText); }
  const blob = await r.blob();
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = filename;
  document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

function tabsHtml(id, items, cur) {
  return `<div class="tabs" role="tablist" id="${id}">${items.map(([k, l]) => `<button role="tab" data-tab="${k}" aria-selected="${k === cur}" tabindex="${k === cur ? 0 : -1}" class="${k === cur ? 'on' : ''}">${l}</button>`).join('')}</div>`;
}
function bindTabs(id, onPick) {
  const bar = $(`#${id}`); if (!bar) return;
  const btns = $$('[role=tab]', bar);
  btns.forEach((b, i) => {
    b.onclick = () => onPick(b.dataset.tab);
    b.onkeydown = (e) => {
      const d = { ArrowRight: 1, ArrowLeft: -1, Home: -i, End: btns.length - 1 - i }[e.key];
      if (d == null) return;
      e.preventDefault(); const n = btns[(i + d + btns.length) % btns.length]; n.focus(); onPick(n.dataset.tab, true);
    };
  });
}
// 목록 행: 위·아래 방향키로 이동, Enter·Space로 선택
function bindRows(sel, onPick, root = document) {
  const rows = $$(sel, root);
  rows.forEach((tr, i) => {
    tr.tabIndex = 0;
    tr.onclick = () => onPick(tr);
    tr.onkeydown = (e) => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); const n = rows[i + (e.key === 'ArrowDown' ? 1 : -1)]; if (n) n.focus(); }
      else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onPick(tr); }
    };
  });
}
