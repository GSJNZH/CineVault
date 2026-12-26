'use strict';
/* ==========================================================================
   影匣 CineVault · 前端逻辑
   ========================================================================== */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const enc = encodeURIComponent;

const ICON = {
  file: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5Z"/><path d="M14 3v5h5"/></svg>',
  folder: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"/></svg>',
  eye: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="3"/></svg>',
  eyeOff: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4l16 16M9.9 5.9A9.6 9.6 0 0 1 12 5.5c6 0 9.5 6.5 9.5 6.5a17 17 0 0 1-3.2 4M6.2 7.7A16.6 16.6 0 0 0 2.5 12S6 18.5 12 18.5c1.2 0 2.3-.25 3.3-.65"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>',
  copy: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/></svg>',
  check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>',
  x: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6 6l12 12M18 6 6 18"/></svg>',
  alert: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4 3 19h18L12 4Z"/><path d="M12 10v4m0 3v.2"/></svg>',
  info: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8v.2"/></svg>',
  lock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>',
  unlock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 7.5-2"/></svg>',
  key: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="15" r="4"/><path d="m11 12 8-8m-3 3 3 3m-6 0 2 2"/></svg>',
  play: '<svg viewBox="0 0 24 24"><path d="M8 5.5v13l11-6.5-11-6.5Z" fill="currentColor"/></svg>',
  arrow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14m0 0-5-5m5 5-5 5"/></svg>',
};

const STATE = {
  view: 'seal',
  identity: null,
  recent: [],
  contextMenu: null,
  openWith: null,
  keyPlain: null,
  keyShown: false,
  // 封装
  shell: null,
  defaultShell: '',
  items: [],
  output: '',
  outTouched: false,
  autoOut: '',
  compress: 'fast',
  splitGb: '3.8',
  format: 'mp4',
  busy: false,
  uploadingItems: false,
  // 提取
  videoPath: null,
  analysis: null,
  manual: {},
  pwShown: {},
  outDir: '',
  revealResult: null,
  analyzing: false,
  modalLocked: false,
};

class AppError extends Error {
  constructor(message, code) {
    super(message);
    this.code = code || 'error';
  }
}

/* ---------------------------------------------------------------- 基础工具 */

async function api(path, body) {
  const init = { method: body === undefined || body === null ? 'GET' : 'POST', headers: { 'X-CineVault': '1' } };
  if (body !== undefined && body !== null) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, init);
  } catch (e) {
    throw new AppError('无法连接本地服务，请确认影匣仍在运行');
  }
  let data = null;
  try {
    data = await res.json();
  } catch (e) {
    throw new AppError(`本地服务返回异常（${res.status}）`);
  }
  if (!res.ok || !data || data.ok === false) {
    throw new AppError((data && data.error) || `请求失败（${res.status}）`, data && data.code);
  }
  return data;
}

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function fmtBytes(n) {
  n = Number(n) || 0;
  if (n < 1024) return `${n} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let v = n;
  let i = -1;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  const s = v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1) : v.toFixed(2);
  return `${s} ${units[i]}`;
}
function fmtDur(sec) {
  sec = Math.round(Number(sec) || 0);
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  const p = (x) => String(x).padStart(2, '0');
  return h > 0 ? `${h}:${p(m)}:${p(s)}` : `${p(m)}:${p(s)}`;
}
function fmtTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return String(iso);
  const p = (x) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
function maskPw(pw) {
  return String(pw || '').split('-').map((g, i) => (i === 0 ? g : '••••')).join('-');
}
function normPath(p) {
  return String(p || '').replace(/\\/g, '/').toLowerCase();
}
function dirname(p) {
  const s = String(p || '');
  const i = Math.max(s.lastIndexOf('/'), s.lastIndexOf('\\'));
  return i > 0 ? s.slice(0, i) : '';
}
function basename(p) {
  const s = String(p || '');
  const i = Math.max(s.lastIndexOf('/'), s.lastIndexOf('\\'));
  return i >= 0 ? s.slice(i + 1) : s;
}
function extOf(p) {
  const b = basename(p);
  const i = b.lastIndexOf('.');
  return i > 0 ? b.slice(i).toLowerCase() : '';
}
function rndToken(n) {
  const a = new Uint8Array(n);
  crypto.getRandomValues(a);
  return Array.from(a, (b) => b.toString(16).padStart(2, '0')).join('').slice(0, n);
}

function toast(msg, type = 'info', ms = 3400) {
  const wrap = $('#toasts');
  const el = document.createElement('div');
  el.className = `toast${type === 'ok' ? ' ok' : type === 'err' ? ' err' : ''}`;
  el.innerHTML = `${type === 'ok' ? ICON.check : type === 'err' ? ICON.alert : ICON.info}<div>${esc(msg)}</div>`;
  wrap.appendChild(el);
  while (wrap.children.length > 4) wrap.firstElementChild.remove();
  setTimeout(() => {
    el.classList.add('out');
    setTimeout(() => el.remove(), 380);
  }, ms);
}

async function copyText(text, okMsg = '已复制') {
  let ok = false;
  try {
    await navigator.clipboard.writeText(text);
    ok = true;
  } catch (e) {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      ok = document.execCommand('copy');
      ta.remove();
    } catch (e2) { ok = false; }
  }
  if (ok) toast(okMsg, 'ok', 1700);
  else toast('复制失败，请手动选择文本复制', 'err');
}

/* ---------------------------------------------------------------- 模态框 */

function closeModal() {
  $('#modalRoot').innerHTML = '';
  STATE.modalLocked = false;
}
function openModal(html) {
  STATE.modalLocked = false;
  $('#modalRoot').innerHTML = `<div class="overlay">${html}</div>`;
}

function openProgress({ eyebrow, title, steps, taskId }) {
  STATE.modalLocked = true;
  $('#modalRoot').innerHTML = `<div class="overlay"><div class="modal develop" id="progressModal">
    <div class="eyebrow" style="justify-content:center">${esc(eyebrow)}</div>
    <h3 class="modal-h">${esc(title)}</h3>
    <div class="pct"><span id="pgPct">0</span><small>%</small></div>
    <div class="film-bar"><div class="film-bar-fill" id="pgFill"></div></div>
    <div class="pg-text" id="pgText">准备中…</div>
    <ol class="phases" id="pgPhases">${steps.map((s, i) => `<li data-i="${i}"><i>${String(i + 1).padStart(2, '0')}</i><span>${esc(s)}</span></li>`).join('')}</ol>
    <div class="modal-foot"><button class="btn ghost sm" type="button" id="pgCancel">取消</button></div>
  </div></div>`;
  const btn = $('#pgCancel');
  if (btn) {
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      btn.textContent = '正在取消…';
      try { await api('/api/task/cancel', { id: taskId }); } catch (e) { /* ignore */ }
    });
  }
}

function updateProgress(t) {
  const pct = Math.max(0, Math.min(100, Math.floor((t.overall || 0) * 100)));
  const p = $('#pgPct');
  if (p) p.textContent = String(pct);
  const f = $('#pgFill');
  if (f) f.style.width = `${Math.max(0, Math.min(100, (t.overall || 0) * 100)).toFixed(1)}%`;
  const tx = $('#pgText');
  if (tx) tx.textContent = t.text || '';
  $$('#pgPhases li').forEach((li) => {
    const i = Number(li.dataset.i);
    li.classList.toggle('done', t.status === 'done' || i < t.step);
    li.classList.toggle('active', t.status === 'running' && i === t.step);
  });
}

async function followTask(taskId, onDone, onFail) {
  const tick = async () => {
    let t;
    try {
      t = (await api(`/api/task?id=${taskId}`)).task;
    } catch (e) {
      closeModal();
      toast(e.message, 'err', 4600);
      if (onFail) onFail(e);
      return;
    }
    updateProgress(t);
    if (t.status === 'running') {
      setTimeout(tick, 200);
      return;
    }
    if (t.status === 'done') {
      onDone(t.result);
      return;
    }
    closeModal();
    const canceled = t.status === 'canceled';
    toast(canceled ? '已取消' : (t.error || '操作失败'), canceled ? 'info' : 'err', 4800);
    if (onFail) onFail(t);
  };
  tick();
}

/* ---------------------------------------------------------------- 视图切换 */

function showView(name) {
  if (!['seal', 'extract', 'keys'].includes(name)) name = 'seal';
  STATE.view = name;
  $$('.view').forEach((v) => { v.hidden = v.dataset.view !== name; });
  $$('.nav-item').forEach((b) => b.classList.toggle('is-active', b.dataset.view === name));
  $('#stage').scrollTop = 0;
  if (name === 'keys') renderKeys();
  if (name === 'extract') { renderRecent(); renderDossier(); renderRevealSide(); }
}

/* ---------------------------------------------------------------- 身份与密钥 */

function keyMask() {
  return 'SGK1-' + Array(14).fill('••••').join('-');
}

function applyIdentity(ident) {
  STATE.identity = ident;
  STATE.keyPlain = null;
  STATE.keyShown = false;
  $('#sideFp').textContent = ident.fp;
  $('#sealFp').textContent = ident.fp;
  const tl = $('#tlFp');
  if (tl) tl.textContent = ident.fp;
  renderKeys();
}

function updateKeySecretView() {
  const el = $('#keyPlain');
  if (!el) return;
  el.textContent = STATE.keyShown && STATE.keyPlain ? STATE.keyPlain : keyMask();
  const eye = $('#btnKeyEye');
  if (eye) {
    eye.innerHTML = STATE.keyShown && STATE.keyPlain ? ICON.eyeOff : ICON.eye;
    eye.classList.toggle('on', !!(STATE.keyShown && STATE.keyPlain));
  }
}

async function ensureKeyPlain() {
  if (STATE.keyPlain) return STATE.keyPlain;
  try {
    const r = await api('/api/identity/reveal', {});
    STATE.keyPlain = r.key;
    return r.key;
  } catch (e) {
    toast(e.message, 'err', 4200);
    return null;
  }
}

function renderKeys() {
  const id = STATE.identity;
  if (!id) return;
  const fp = $('#keyFp');
  if (!fp) return;
  fp.textContent = id.fp;
  $('#keyEd').textContent = id.ed_pub;
  $('#keyX').textContent = id.x_pub;
  $('#keyCreated').textContent = `生成于 ${fmtTime(id.created)}`;
  updateKeySecretView();
}

/* ---------------------------------------------------------------- 封装页 */

function setShellBusy(frac, text) {
  const b = $('#shellBusy');
  if (!b) return;
  b.hidden = false;
  $('#shellBusyFill').style.width = `${Math.round(Math.max(0, Math.min(1, frac)) * 100)}%`;
  if (text) $('#shellBusyText').textContent = text;
}
function hideShellBusy() {
  const b = $('#shellBusy');
  if (b) b.hidden = true;
}

function shellCardHtml(s) {
  const res = s.width && s.height ? `${s.width}×${s.height}` : null;
  const dur = typeof s.duration === 'number' && isFinite(s.duration) && s.duration > 0 ? fmtDur(s.duration) : null;
  return `<div class="shell-poster">
      <span class="seat">SHELL · 外壳</span>
      <span class="play">${ICON.play}</span>
      ${dur ? `<span class="dur">${dur}</span>` : ''}
    </div>
    <div class="shell-info">
      <div class="shell-name"><b title="${esc(s.name)}">${esc(s.name)}</b><span class="tag amber">外壳胶片</span></div>
      <div class="chips">
        <span class="chip">${esc(s.container || '视频')}</span>
        ${res ? `<span class="chip">${res}</span>` : ''}
        ${dur ? `<span class="chip">${dur}</span>` : ''}
        <span class="chip">${fmtBytes(s.size)}</span>
        <span class="chip">原画无损</span>
      </div>
      <div class="shell-actions">
        <button class="link" type="button" data-shell="change">换一段视频</button>
        <button class="link" type="button" data-shell="clear">移除</button>
        <span class="frame-note shell-note">只在片尾追加，不改画面与音轨</span>
      </div>
    </div>`;
}

function renderSealSide() {
  const est = $('#sealEstimate');
  if (!est) return;
  const isDl = STATE.format === 'dl';
  const itemsSize = STATE.items.reduce((s, i) => s + i.size, 0);
  if (isDl) {
    if (STATE.items.length) {
      est.innerHTML = `<span>条目 <b>${fmtBytes(itemsSize)}</b> · 透明加密容器</span><span class="est-total">≈ ${fmtBytes(itemsSize + 4096)}</span>`;
    } else {
      est.innerHTML = '<span>等待加入条目…</span>';
    }
  } else if (STATE.shell && STATE.items.length) {
    const total = STATE.shell.size + itemsSize + 4096;
    est.innerHTML = `<span>外壳 <b>${fmtBytes(STATE.shell.size)}</b> ＋ 条目 <b>${fmtBytes(itemsSize)}</b></span><span class="est-total">≈ ${fmtBytes(total)}</span>`;
  } else if (STATE.shell) {
    est.innerHTML = `<span>外壳 <b>${fmtBytes(STATE.shell.size)}</b> · 等待加入条目</span>`;
  } else if (STATE.items.length) {
    est.innerHTML = `<span>条目 <b>${fmtBytes(itemsSize)}</b> · 等待选择外壳</span>`;
  } else {
    est.innerHTML = '<span>等待外壳与条目…</span>';
  }
  const btn = $('#sealBtn');
  btn.disabled = STATE.busy || !STATE.items.length || !(STATE.output || '').trim() || (!isDl && !STATE.shell);
  btn.querySelector('span').textContent = STATE.busy ? '正在封装…' : '封装并签名';
  const outEl = $('#outPath');
  const outName = $('#outName');
  if (outEl && outName) {
    const v = (outEl.value || STATE.output || '').trim();
    outEl.title = v;
    outName.textContent = v ? basename(v) : '';
    outName.title = v;
  }
}

function renderSeal() {
  const isDl = STATE.format === 'dl';
  const sf = $('#shellFrame');
  if (sf) sf.hidden = isDl;
  $$('#formatSeg button').forEach((b) => b.classList.toggle('on', b.dataset.fmt === STATE.format));
  const fmtHint = $('#fmtHint');
  if (fmtHint) fmtHint.innerHTML = isDl
    ? '加密容器 .dll：不依附外壳视频、不伪装、不夹带，直接生成透明的加密文件；只有影匣或持对应签名密钥的人能还原。'
    : 'MP4 胶片：把数据追加进普通视频片尾，画面无损、可照常播放。';
  const outLabel = $('#outLabel');
  if (outLabel) outLabel.textContent = isDl ? '输出加密容器' : '输出胶片';
  const splitNote = $('#splitNote');
  if (splitNote) splitNote.textContent = isDl ? '每卷都是完整 .dll 容器' : '每卷都是可播放 MP4';
  const splitHint = $('#splitHint');
  if (splitHint) splitHint.innerHTML = isDl
    ? '超出即自动拆成 <span class="mono">名称-01.dll、名称-02.dll…</span>；每卷都是独立完整的加密容器，提取任意一卷会在同目录及上级目录里找齐其余分卷再一起还原。'
    : '超出即自动拆成 <span class="mono">名称-01.mp4、名称-02.mp4…</span>；提取任意一卷会在同目录及上级目录里找齐其余分卷再一起还原。';

  const hasShell = !!STATE.shell;
  $('#shellEmpty').hidden = hasShell;
  $('#shellFilled').hidden = !hasShell;
  if (hasShell) $('#shellFilled').innerHTML = shellCardHtml(STATE.shell);

  const totalItems = STATE.items.reduce((s, i) => s + i.size, 0);
  $('#itemsDrop').classList.toggle('has-items', STATE.items.length > 0);
  $('#itemsEmpty').hidden = STATE.items.length > 0;
  $('#itemsNote').textContent = STATE.items.length ? `${STATE.items.length} 个条目 · 共 ${fmtBytes(totalItems)}` : '每个条目 = 一把独立密码';
  $('#itemList').innerHTML = STATE.items.map((it, i) => `<li class="item-row">
      <span class="idx mono">${String(i + 1).padStart(2, '0')}</span>
      <span class="item-ico">${it.kind === 'folder' ? ICON.folder : ICON.file}</span>
      <span class="item-main"><b title="${esc(it.name)}">${esc(it.name)}</b><em>${it.kind === 'folder' ? `文件夹 · ${it.count} 项 · ${fmtBytes(it.size)}` : `文件 · ${fmtBytes(it.size)}`}</em></span>
      <span class="pw-tag">独立密码</span>
      <button class="icon-btn danger" type="button" data-remove="${i}" title="移除">${ICON.x}</button>
    </li>`).join('');

  const outEl = $('#outPath');
  if (document.activeElement !== outEl) outEl.value = STATE.output || '';
  const spEl = $('#splitGb');
  if (spEl && document.activeElement !== spEl && spEl.value !== STATE.splitGb) spEl.value = STATE.splitGb;
  $$('#compressSeg button').forEach((b) => b.classList.toggle('on', b.dataset.v === STATE.compress));
  renderSealSide();
}

async function openDialog(kind, opts = {}) {
  try {
    const r = await api('/api/dialog', Object.assign({ kind }, opts));
    if (r.unsupported) {
      toast(r.error || '当前环境无法打开系统对话框，可直接把文件拖进窗口，或手动输入路径', 'err', 5000);
      return [];
    }
    return r.paths || [];
  } catch (e) {
    toast(e.message, 'err', 4200);
    return [];
  }
}

let _outSeq = 0;

/** 默认输出胶片位置：放在「封存条目」第一个条目所在目录；还没有条目时放外壳同目录（上传/内置回退下载/桌面）。
 *  用户手动改过路径（outTouched）后不再自动覆盖；同目录连续加条目时保留已生成的哈希文件名不跳动。 */
async function recomputeOutput() {
  if (STATE.outTouched) return;
  if (STATE.format !== 'dl' && !STATE.shell) return;
  const seq = ++_outSeq;
  const fmt = STATE.format;
  let r;
  try {
    r = await api('/api/suggest_output', {
      item: STATE.items[0] ? STATE.items[0].path : '',
      shell: STATE.shell ? STATE.shell.path : '',
      format: fmt,
    });
  } catch (e) { return; }
  if (seq !== _outSeq || STATE.outTouched || STATE.format !== fmt) return;
  if (fmt !== 'dl' && !STATE.shell) return;
  const want = (r && r.output) || '';
  if (!want) return;
  const cur = STATE.output || '';
  if (cur && normPath(dirname(cur)) === normPath(dirname(want)) && extOf(cur) === extOf(want)) {
    STATE.autoOut = cur;
    return;
  }
  STATE.output = want;
  STATE.autoOut = want;
  renderSeal();
}

async function adoptShellPath(path, opts = {}) {
  setShellBusy(0.55, '正在检查外壳胶片…');
  try {
    const r = await api('/api/inspect_shell', { path });
    hideShellBusy();
    if (r.shell.has_trailer) {
      toast('这段视频本身已经是影匣胶片，请换一段干净的外壳', 'err', 4600);
      return false;
    }
    STATE.shell = r.shell;
    await recomputeOutput();
    renderSeal();
    if (!opts.silent) toast(opts.toast || '外壳已就位 · 原画无损', 'ok', 1700);
    return true;
  } catch (e) {
    hideShellBusy();
    if (!opts.silent) toast(e.message, 'err', 4600);
    return false;
  }
}

// 没有选外壳时，自动放入内置的默认胶片（首次打开、刷新页面、或上一次封装完成清空之后）
async function adoptDefaultShell(opts = {}) {
  if (STATE.shell || !STATE.defaultShell) return false;
  const ok = await adoptShellPath(STATE.defaultShell, { silent: true });
  if (ok && !opts.quiet) toast('已放入内置默认胶片，可直接拖入文件；也可以换一段自己的视频', 'ok', 3200);
  return ok;
}

async function pickShell() {
  const paths = await openDialog('file', {
    title: '选择外壳视频',
    filetypes: [['视频文件', '*.mp4 *.mov *.m4v *.mkv *.webm'], ['所有文件', '*.*']],
  });
  if (paths[0]) adoptShellPath(paths[0]);
}

function mergeItems(items) {
  for (const it of items) {
    if (!STATE.items.some((x) => normPath(x.path) === normPath(it.path))) STATE.items.push(it);
  }
  renderSeal();
  recomputeOutput();
}

async function addItemPaths(paths) {
  if (!paths || !paths.length) return;
  try {
    const r = await api('/api/inspect_items', { paths });
    mergeItems(r.items);
    if (r.items.length) toast(`已加入 ${r.items.length} 个条目`, 'ok', 1500);
  } catch (e) {
    toast(e.message, 'err', 4200);
  }
}

function setItemsBusy(frac, text) {
  const b = $('#itemsBusy');
  if (!b) return;
  b.hidden = false;
  $('#itemsBusyFill').style.width = `${Math.round(Math.max(0, Math.min(1, frac)) * 100)}%`;
  if (text) $('#itemsBusyText').textContent = text;
}

async function startSeal() {
  if (STATE.busy) return;
  const fmt = STATE.format === 'dl' ? 'dl' : 'mp4';
  const shell = STATE.shell;
  const items = STATE.items.slice();
  const output = ($('#outPath').value || '').trim();
  if (fmt === 'mp4' && !shell) return toast('请先选择一段外壳视频', 'err');
  if (!items.length) return toast('请至少添加一个要封存的文件或文件夹', 'err');
  if (!output) return toast(fmt === 'dl' ? '请填写输出加密容器的位置' : '请填写输出胶片的位置', 'err');
  const splitRaw = (($('#splitGb') || {}).value ?? STATE.splitGb ?? '3.8').toString().trim();
  const splitGb = splitRaw === '' ? 3.8 : Number(splitRaw);
  if (!Number.isFinite(splitGb) || splitGb < 0) return toast('分卷上限请填写不小于 0 的数字（GB）；0 表示不分卷', 'err');
  STATE.splitGb = splitRaw === '' ? '3.8' : splitRaw;
  STATE.output = output;
  STATE.busy = true;
  renderSeal();
  try {
    const body = {
      format: fmt,
      items: items.map((i) => i.path),
      output,
      compress: STATE.compress === 'compact',
      split_gb: splitGb,
    };
    if (fmt === 'mp4' && shell) body.shell = shell.path;
    const r = await api('/api/seal', body);
    openProgress({
      eyebrow: 'DARKROOM · 暗房显影',
      title: '正在封装并签名',
      steps: fmt === 'dl' ? ['准备容器', '打包并加密', '签名入帧', '收尾落盘'] : ['复制外壳', '打包并加密', '签名入帧', '收尾落盘'],
      taskId: r.task.id,
    });
    followTask(r.task.id, (result) => {
      STATE.busy = false;
      STATE.shell = null;
      STATE.items = [];
      STATE.output = '';
      STATE.outTouched = false;
      STATE.autoOut = '';
      renderSeal();
      // 清空上一轮后立刻把默认胶片放回外壳位：关掉票根弹层即可直接开始下一次封装
      refreshState().then(() => adoptDefaultShell({ quiet: true }));
      showSealResult(result);
    }, () => {
      STATE.busy = false;
      renderSeal();
    });
  } catch (e) {
    STATE.busy = false;
    renderSeal();
    toast(e.message, 'err', 4600);
  }
}

function showSealResult(res) {
  STATE.modalLocked = true;
  const isDl = res.format === 'dl' || res.container === 'dl';
  const kindLabel = isDl ? '输出文件' : '输出胶片';
  const isSplit = !!(res.split && Array.isArray(res.parts) && res.parts.length > 1);
  const partNames = isSplit ? res.parts.map((p) => basename(p.path)) : [];
  const splitDesc = isDl
    ? '每卷都是独立完整的 .dll 加密容器；提取时拖入任意一卷，会自动在所在目录与上级目录里找齐其余分卷并合并还原。'
    : '每卷都是独立可播放的 MP4；提取时拖入任意一卷，会自动在所在目录与上级目录里找齐其余分卷并合并还原。';
  const pathBlock = isSplit
    ? `<div class="result-path">
        <span class="k">${kindLabel} · ${res.part_count} 卷</span><span class="path mono">${esc(res.output)}</span>
        <span class="tag amber-tag">分卷 ×${res.part_count}</span><span class="tag">共 ${fmtBytes(res.output_size)}</span>
        <button class="btn ghost sm" type="button" data-act="open-folder">打开位置</button>
      </div>
      <div class="result-parts">
        <span class="k">分卷文件</span>
        <div class="part-chips">${partNames.slice(0, 5).map((n) => `<code class="mono">${esc(n)}</code>`).join('')}${partNames.length > 5 ? `<span class="more">… 共 ${partNames.length} 卷</span>` : ''}</div>
        <p>${splitDesc}</p>
      </div>`
    : `<div class="result-path">
        <span class="k">${kindLabel}</span><span class="path mono">${esc(res.output)}</span>
        <span class="tag">${fmtBytes(res.output_size)}</span>
        <button class="btn ghost sm" type="button" data-act="open-folder">打开位置</button>
      </div>`;
  const tickets = res.items.map((it, i) => `
    <div class="ticket">
      <div class="ticket-idx">${String(i + 1).padStart(2, '0')}</div>
      <div class="ticket-main">
        <div class="ticket-name">${it.kind === 'folder' ? ICON.folder : ICON.file}<b>${esc(it.name)}</b>
          <span class="tag">${it.kind === 'folder' ? `文件夹 · ${it.count} 项` : '文件'}</span>
          <span class="tag amber">独立密码</span></div>
        <div class="ticket-pw">
          <span class="pw" data-shown="0">${esc(maskPw(it.password))}</span>
          <button class="icon-btn" type="button" data-act="toggle-pw" title="显示 / 隐藏">${ICON.eye}</button>
          <button class="icon-btn" type="button" data-act="copy-pw" title="复制密码">${ICON.copy}</button>
        </div>
      </div>
    </div>`).join('');
  openModal(`<div class="modal result" id="resultModal">
    <div class="result-top">
      <div>
        <div class="eyebrow">SEALED · 封装完成</div>
        <h3 class="modal-h">${isDl ? '加密容器已生成并签名' : '胶片已封装并签名'}</h3>
        <div class="result-sub">档案 <b class="mono amber">${esc(res.archive)}</b> · 签名身份 <span class="mono">${esc(res.signer_fp)}</span></div>
      </div>
      <div class="stamp small"><span>已签</span><small>SIGNED</small></div>
    </div>
    ${pathBlock}
    <div class="ticket-head"><span>条目密码票根</span><em>按封存条目分配：每个文件/文件夹一把独立密码（分卷共享同一套密码，与卷数无关）· 仅本次显示；不保存密码本，请连同签名密钥保管</em></div>
    <div class="tickets" id="sealTickets">${tickets}</div>
    <div class="note warn">${ICON.alert}<span>以后把${isDl ? '这个加密容器' : '这段胶片'}拖回影匣时，需要用你的签名密钥解出这些密码；密钥一旦丢失就无法还原。请前往「密钥」页导出备份。</span></div>
    <div class="modal-foot">
      <button class="btn ghost" type="button" data-act="copy-all-pw">${ICON.copy} 复制全部密码</button>
      <button class="btn primary" type="button" data-act="done">完成</button>
    </div>
  </div>`);
  STATE.modalLocked = true;
  const root = $('#resultModal');
  const ticketEls = $$('.ticket', root);
  root.addEventListener('click', async (e) => {
    const btn = e.target.closest('button');
    if (!btn) return;
    const act = btn.dataset.act;
    if (act === 'toggle-pw' || act === 'copy-pw') {
      const row = btn.closest('.ticket');
      const idx = ticketEls.indexOf(row);
      const pw = res.items[idx].password;
      const pwEl = row.querySelector('.pw');
      if (act === 'toggle-pw') {
        const shown = pwEl.dataset.shown === '1';
        pwEl.dataset.shown = shown ? '0' : '1';
        pwEl.textContent = shown ? maskPw(pw) : pw;
        btn.innerHTML = shown ? ICON.eye : ICON.eyeOff;
        btn.classList.toggle('on', !shown);
      } else {
        copyText(pw, '密码已复制');
      }
    } else if (act === 'copy-all-pw') {
      copyText(res.items.map((x) => `${x.name}\t${x.password}`).join('\n'), '全部密码已复制');
    } else if (act === 'open-folder') {
      try { await api('/api/open', { path: res.output, select: true }); } catch (err) { toast(err.message, 'err'); }
    } else if (act === 'done') {
      closeModal();
    }
  });
}

/* ---------------------------------------------------------------- 拖拽 */

function hasFiles(e) {
  const dt = e.dataTransfer;
  if (!dt) return false;
  if (dt.types) {
    for (const t of Array.from(dt.types)) { if (t === 'Files') return true; }
  }
  return false;
}

function collectDropped(dt) {
  const out = [];
  if (dt.items && dt.items.length) {
    for (const it of Array.from(dt.items)) {
      if (it.kind !== 'file') continue;
      let entry = null;
      let file = null;
      try { entry = it.webkitGetAsEntry ? it.webkitGetAsEntry() : null; } catch (e) { entry = null; }
      try { file = it.getAsFile ? it.getAsFile() : null; } catch (e) { file = null; }
      if (entry) out.push({ entry, file });
      else if (file) out.push({ entry: null, file });
    }
  }
  if (!out.length && dt.files) {
    for (const f of Array.from(dt.files)) out.push({ entry: null, file: f });
  }
  return out;
}

/* 原生窗口拖入：WebView2 会把真实磁盘路径（CoreWebView2File.Path）交给 Python 放进队列
   （见 app.py `_install_native_drop_bridge`）；这里 drop 后轮询 `/api/native_drop` 取回路径。
   好处：直接用原文件（不复制副本），默认输出/还原目录自然落在原文件同目录。
   浏览器拖入只有 File 副本、拿不到原路径，仍走上传兜底；原生桥未响应也会回退上传。 */
const NATIVE_DROP = { queue: [] };

function requestNativeDrop(dt, el, dropped, fallback) {
  const wv = window.chrome && window.chrome.webview;
  if (!wv || typeof wv.postMessageWithAdditionalObjects !== 'function') return false;
  if (!dt || !dt.files || !dt.files.length) return false;
  const entry = { el, dropped, fallback };
  NATIVE_DROP.queue.push(entry);
  try {
    wv.postMessageWithAdditionalObjects('FilesDropped', dt.files);
  } catch (err) {
    NATIVE_DROP.queue.pop();
    return false;
  }
  pollNativePaths(entry);
  return true;
}

async function pollNativePaths(entry) {
  const deadline = Date.now() + 2500;
  while (Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, 50));
    try {
      const r = await api('/api/native_drop');
      const items = (r && r.items) || [];
      if (items.length) {
        const i = NATIVE_DROP.queue.indexOf(entry);
        if (i >= 0) NATIVE_DROP.queue.splice(i, 1);
        routeNativePaths(entry.el, items);
        return;
      }
    } catch (err) { /* 继续等到超时再回退 */ }
  }
  const i = NATIVE_DROP.queue.indexOf(entry);
  if (i >= 0) NATIVE_DROP.queue.splice(i, 1);
  // 宿主桥没响应（例如很旧的 WebView2）：退回原来的上传流程
  if (entry.dropped && entry.dropped.length) entry.fallback(entry.dropped);
}

function routeNativePaths(zone, list) {
  if (!zone || !list.length) return;
  if (zone === $('#shellDrop')) {
    if (list[0].d) { toast('外壳需要是一个视频文件，不是文件夹', 'err'); return; }
    adoptShellPath(list[0].p);
  } else if (zone === $('#itemsDrop')) {
    addItemPaths(list.map((x) => x.p));
  } else if (zone === $('#videoDrop')) {
    if (list[0].d) { toast('请拖入影匣胶片（视频文件），不是文件夹', 'err'); return; }
    analyzePath(list[0].p);
  }
}

function bindDropZone(el, onDrop, nativePaths) {
  let depth = 0;
  el.addEventListener('dragenter', (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    depth++;
    el.classList.add('dragover');
  });
  el.addEventListener('dragover', (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    try { e.dataTransfer.dropEffect = 'copy'; } catch (err) { /* ignore */ }
  });
  el.addEventListener('dragleave', () => {
    depth = Math.max(0, depth - 1);
    if (depth === 0) el.classList.remove('dragover');
  });
  el.addEventListener('drop', (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    e.stopPropagation();
    depth = 0;
    el.classList.remove('dragover');
    const dropped = collectDropped(e.dataTransfer);
    // 原生窗口：优先向宿主取真实路径（不复制副本、默认目录取原文件所在文件夹）
    if (nativePaths && requestNativeDrop(e.dataTransfer, el, dropped, onDrop)) return;
    if (dropped.length) onDrop(dropped);
  });
}

function entryFile(entry) {
  return new Promise((resolve, reject) => entry.file(resolve, reject));
}
function readAllEntries(reader) {
  return new Promise((resolve, reject) => {
    const out = [];
    const step = () => reader.readEntries((ents) => {
      if (!ents.length) return resolve(out);
      out.push(...ents);
      step();
    }, reject);
    step();
  });
}
async function walkDir(dirEntry, prefix, out) {
  const ents = await readAllEntries(dirEntry.createReader());
  for (const e of ents) {
    if (e.isDirectory) {
      await walkDir(e, `${prefix}${e.name}/`, out);
    } else if (e.isFile) {
      try {
        const f = await entryFile(e);
        out.push({ rel: `${prefix}${e.name}`, file: f });
      } catch (err) { /* 跳过无法读取的条目 */ }
    }
  }
}

function xhrUpload(url, file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', url);
    xhr.setRequestHeader('X-CineVault', '1');
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(e.loaded, e.total);
    };
    xhr.onload = () => {
      let j = null;
      try { j = JSON.parse(xhr.responseText); } catch (e) { j = null; }
      if (xhr.status === 200 && j && j.ok) resolve(j);
      else reject(new AppError((j && j.error) || '文件送入暗房失败', j && j.code));
    };
    xhr.onerror = () => reject(new AppError('网络连接中断，文件未能送入暗房'));
    xhr.onabort = () => reject(new AppError('上传已中断'));
    xhr.send(file);
  });
}

async function uploadDroppedShell(d) {
  try {
    if (d.entry && d.entry.isDirectory) {
      toast('外壳需要是一个视频文件，不是文件夹', 'err');
      return;
    }
    const f = d.entry ? await entryFile(d.entry) : d.file;
    if (!f) { toast('无法读取拖入的文件', 'err'); return; }
    const name = d.entry ? d.entry.name : f.name;
    const token = rndToken(16);
    setShellBusy(0.02, `正在送入暗房 · ${name}`);
    await xhrUpload(`/api/upload?token=${token}&kind=file&name=${enc(name)}`, f, (loaded) => {
      setShellBusy(0.03 + 0.82 * (loaded / (f.size || 1)), `正在送入暗房 · ${fmtBytes(loaded)} / ${fmtBytes(f.size)}`);
    });
    const fin = await api('/api/upload/finish', { token, kind: 'file', name });
    await adoptShellPath(fin.item.path);
  } catch (e) {
    hideShellBusy();
    toast(e.message || '读取外壳视频失败', 'err', 4600);
  }
}

async function uploadDroppedItems(dropped) {
  if (STATE.uploadingItems) {
    toast('上一批还在送入暗房，请稍候', 'info', 1800);
    return;
  }
  STATE.uploadingItems = true;
  let doneBytes = 0;
  let totalBytes = 0;
  let added = 0;
  let skipped = 0;
  try {
    // 先把目录展开、算总大小
    for (const d of dropped) {
      try {
        if (d.entry && d.entry.isDirectory) {
          const list = [];
          await walkDir(d.entry, '', list);
          d._files = list;
          totalBytes += list.reduce((a, x) => a + x.file.size, 0);
        } else {
          const f = d.entry ? await entryFile(d.entry) : d.file;
          d._file = f;
          totalBytes += f ? f.size : 0;
        }
      } catch (e) {
        d._files = [];
        d._file = null;
      }
    }
    totalBytes = totalBytes || 1;
    for (const d of dropped) {
      try {
        const token = rndToken(16);
        if (d.entry && d.entry.isDirectory) {
          const name = d.entry.name;
          for (const x of d._files) {
            await xhrUpload(`/api/upload?token=${token}&kind=folder&name=${enc(name)}&rel=${enc(x.rel)}`, x.file, (loaded) => {
              setItemsBusy((doneBytes + loaded) / totalBytes, `正在送入暗房 · ${name} · ${fmtBytes(doneBytes + loaded)} / ${fmtBytes(totalBytes)}`);
            });
            doneBytes += x.file.size;
          }
          const fin = await api('/api/upload/finish', { token, kind: 'folder', name });
          mergeItems([fin.item]);
          added++;
        } else {
          const f = d._file;
          if (!f) throw new AppError('无法读取拖入的文件');
          const name = d.entry ? d.entry.name : f.name;
          await xhrUpload(`/api/upload?token=${token}&kind=file&name=${enc(name)}`, f, (loaded) => {
            setItemsBusy((doneBytes + loaded) / totalBytes, `正在送入暗房 · ${name} · ${fmtBytes(doneBytes + loaded)} / ${fmtBytes(totalBytes)}`);
          });
          doneBytes += f.size;
          const fin = await api('/api/upload/finish', { token, kind: 'file', name });
          mergeItems([fin.item]);
          added++;
        }
      } catch (e) {
        skipped++;
        toast(e.message || '有一个条目未能送入暗房', 'err', 4200);
      }
    }
  } finally {
    STATE.uploadingItems = false;
    const b = $('#itemsBusy');
    if (b) b.hidden = true;
    if (added) toast(`已加入 ${added} 个条目${skipped ? `，${skipped} 个未成功` : ''}`, skipped ? 'info' : 'ok', 1900);
  }
}

/* ---------------------------------------------------------------- 提取页 */

function setVideoScanning(on, title, sub, frac) {
  const scanning = $('#videoScanning');
  const empty = $('#videoEmpty');
  scanning.hidden = !on;
  if (on) {
    empty.style.display = 'none';
    $('#scanTitle').textContent = title || '';
    $('#scanSub').textContent = sub || '';
    $('#scanFill').style.width = `${Math.round(Math.max(0, Math.min(1, frac || 0)) * 100)}%`;
  } else {
    empty.style.display = '';
  }
}

function renderRecent() {
  const wrap = $('#recentWrap');
  const chips = $('#recentChips');
  const list = STATE.recent || [];
  if (!list.length) { wrap.hidden = true; return; }
  wrap.hidden = false;
  chips.innerHTML = list.map((r, i) => `<button class="chip-btn" type="button" data-recent="${i}" title="${esc(r.video_path)}（点击读取）"><i>${esc(r.archive || 'CV')}</i>${esc(r.video_name || basename(r.video_path))}</button>`).join('');
}

function renderExtractError(e) {
  const notStego = e && e.code === 'not_stego';
  $('#dossierSlot').innerHTML = `<article class="frame error-card">
    <div class="err-head">${ICON.alert}<span>${notStego ? '这不是影匣胶片或加密容器' : '无法读取这个文件'}</span></div>
    <p>${esc((e && e.message) || '解析失败')}</p>
    <div class="err-tip">${notStego ? '请确认拖入的是用影匣「封装并签名」生成的 MP4 胶片或 .dll 加密容器，并且文件在传输途中没有被转码、截断或改动。普通视频和其他文件不会带有影匣签名帧。' : '请检查文件是否完整、路径是否仍然存在，然后再试一次。'}</div>
  </article>`;
}

async function analyzePath(path, opts = {}) {
  if (STATE.analyzing) return;
  STATE.analyzing = true;
  STATE.revealResult = null;
  setVideoScanning(true, '正在读取签名帧…', '从片尾定位 · 校验清单签名', 0.35);
  try {
    let localPath = path;
    if (opts.file) {
      const token = rndToken(16);
      const f = opts.file;
      await xhrUpload(`/api/upload?token=${token}&kind=file&name=${enc(f.name)}`, f, (loaded) => {
        setVideoScanning(true, '正在送入放映机…', `${fmtBytes(loaded)} / ${fmtBytes(f.size)}`, 0.05 + 0.85 * (loaded / (f.size || 1)));
      });
      const fin = await api('/api/upload/finish', { token, kind: 'file', name: f.name });
      localPath = fin.item.path;
    }
    setVideoScanning(true, '正在读取签名帧…', '校验清单签名 · 匹配签名身份', 0.93);
    const r = await api('/api/analyze', { path: localPath });
    STATE.videoPath = r.analysis.video_path;
    STATE.analysis = r.analysis;
    STATE.manual = {};
    STATE.pwShown = {};
    STATE.outDir = r.analysis.suggested_out_dir;
    STATE.revealResult = null;
    STATE.analyzing = false;
    setVideoScanning(false);
    renderExtract();
    const an = r.analysis;
    if (an.volume && !an.volume.complete) {
      toast(`已读取分卷 ${an.volume.index}/${an.volume.count} · 还缺 ${an.volume.missing.length} 卷，补齐后才能合并还原`, 'err', 4800);
    } else if (an.meta_locked) {
      toast('已读取隐私胶片 · 签名有效 · 清单已加密，需对应签名密钥查看', 'ok', 3200);
    } else if (an.volume && an.volume.count > 1) {
      toast(`已读取胶片 ${an.archive} · 分卷 ${an.volume.index}/${an.volume.count} 已找齐 · 签名有效`, 'ok', 3000);
    } else {
      toast(`已读取胶片 ${an.archive} · 签名有效`, 'ok', 2600);
    }
    setTimeout(() => {
      const el = $('.frame.dossier');
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }, 80);
  } catch (e) {
    STATE.analyzing = false;
    setVideoScanning(false);
    STATE.videoPath = null;
    STATE.analysis = null;
    STATE.revealResult = null;
    renderExtract();
    renderExtractError(e);
  }
}

function renderExtract() {
  renderRecent();
  if (STATE.analysis) renderDossier();
  else $('#dossierSlot').innerHTML = '';
  renderRevealSide();
}

function renderDossier() {
  const a = STATE.analysis;
  if (!a) { $('#dossierSlot').innerHTML = ''; return; }
  const isDl = a.container === 'dl';
  const rr = STATE.revealResult;
  const resById = {};
  if (rr) rr.items.forEach((it) => { resById[it.id] = it; });

  const rows = a.items.map((it) => {
    const res = resById[it.id];
    const idx = it.id;
    let nameCell;
    let pwCell;
    let stateCell = '';
    let noteRow = '';
    const dispName = res && res.ok ? res.name : it.name;
    const dispKind = res && res.ok ? res.kind : it.kind;

    if (it.unlocked) {
      const subParts = [];
      if (dispKind === 'folder') subParts.push(`文件夹 · ${it.count} 项`);
      const sub = subParts.join(' · ');
      nameCell = `<div class="name-cell"><span class="mini-ico">${dispKind === 'folder' ? ICON.folder : ICON.file}</span><div><b>${esc(dispName)}</b>${sub ? `<span class="sub">${sub}</span>` : ''}</div></div>`;
      const shown = !!STATE.pwShown[idx];
      pwCell = `<div class="pw-cell"><span class="pw-text" data-pw-id="${esc(idx)}" data-shown="${shown ? '1' : '0'}">${shown ? esc(it.password) : esc(maskPw(it.password))}</span>
        <button class="icon-btn" type="button" data-td="toggle" data-id="${esc(idx)}" title="显示 / 隐藏">${shown ? ICON.eyeOff : ICON.eye}</button>
        <button class="icon-btn" type="button" data-td="copy" data-id="${esc(idx)}" title="复制密码">${ICON.copy}</button></div>`;
      stateCell = `<span class="st-ok">${ICON.unlock}</span>`;
    } else if (res && res.ok) {
      nameCell = `<div class="name-cell"><span class="mini-ico">${dispKind === 'folder' ? ICON.folder : ICON.file}</span><div><b>${esc(dispName)}</b><span class="sub">${dispKind === 'folder' ? '文件夹 · 已用密码解锁' : '文件 · 已用密码解锁'}</span></div></div>`;
      pwCell = `<span class="frame-note">密码来自手动输入</span>`;
      stateCell = `<span class="st-ok">${ICON.check}</span>`;
    } else {
      const val = STATE.manual[idx] || '';
      nameCell = `<div class="name-cell"><span class="mini-ico locked">${ICON.lock}</span><div><b>加密条目 ${esc(idx)}</b><span class="sub">由另一把签名密钥封存</span></div></div>`;
      pwCell = `<input class="pw-input" type="text" spellcheck="false" autocomplete="off" data-manual="${esc(idx)}" value="${esc(val)}" placeholder="填入此条目的 24 位密码…">`;
      stateCell = `<span class="${val.trim() ? 'st-pend' : 'st-none'}">${val.trim() ? ICON.unlock : ICON.lock}</span>`;
    }

    if (res) {
      if (res.ok) {
        if (it.unlocked) stateCell = `<span class="st-ok">${ICON.check}</span>`;
        const sub = res.kind === 'folder' ? `（${res.files} 个文件 · ${fmtBytes(res.bytes)}）` : '';
        noteRow = `<tr class="row-note"><td></td><td colspan="4"><div class="row-msg ok">${ICON.check}<span>已还原${sub} · <span class="mono">${esc(res.path)}</span></span></div></td></tr>`;
      } else {
        stateCell = `<span class="st-fail">${ICON.x}</span>`;
        noteRow = `<tr class="row-note"><td></td><td colspan="4"><div class="row-msg">${ICON.alert}<span>${esc(res.error || '还原失败')}</span></div></td></tr>`;
      }
    }

    const sizeLabel = it.unlocked ? fmtBytes(it.size) : fmtBytes(it.ct_size);
    return `<tr data-row="${esc(idx)}"><td class="td-idx">${esc(idx)}</td><td class="td-name">${nameCell}</td><td class="td-pw">${pwCell}</td><td class="td-size">${sizeLabel}</td><td class="td-state">${stateCell}</td></tr>${noteRow}`;
  }).join('');

  let meta;
  let cvBody;
  let bodyHtml;
  const volBits = a.volume
    ? [a.volume.complete
        ? `分卷 <b>${a.volume.index}/${a.volume.count}</b> · 已找齐`
        : `分卷 <b>${a.volume.index}/${a.volume.count}</b> · 找到 ${a.volume.found} 卷`]
    : [];
  if (a.meta_locked) {
    meta = [
      '封装时间 <b>已加密</b>',
      '条目数量 <b>已加密</b>',
      '每条大小 <b>已加密</b>',
      ...volBits,
      `${isDl ? '容器' : '视频'} <b>${fmtBytes(a.video_size)}</b>`,
    ].join('<span class="sep">·</span>');
    cvBody = '••••-••••';
    bodyHtml = `<div class="meta-locked">
      <span class="ml-ico">${ICON.lock}</span>
      <div>
        <b>清单已加密，只对签名密钥可见</b>
        <p>${esc(a.meta_error || '这个文件是 v3 隐私格式：条目数量、每条大小、封装时间都锁在密文里。导入封装它的签名密钥后，才能看到条目清单并还原文件；v3 胶片不支持手动填密码兜底。')}</p>
      </div>
    </div>`;
  } else {
    meta = [
      `封装于 ${esc(fmtTime(a.created))}`,
      `<b>${a.items.length}</b> 个条目`,
      `密文 <b>${fmtBytes(a.payload_size)}</b>`,
      ...volBits,
      `${isDl ? '容器' : '视频'} <b>${fmtBytes(a.video_size)}</b>`,
    ].join('<span class="sep">·</span>');
    cvBody = String(a.archive || '').replace(/^CV/, '');
    bodyHtml = `<div class="table-wrap"><table class="item-table">
      <thead><tr><th>编号</th><th>条目</th><th>${a.key_match ? '独立密码' : '密码'}</th><th style="text-align:right">大小</th><th></th></tr></thead>
      <tbody>${rows}</tbody>
    </table></div>`;
  }
  const keyBadge = a.key_match
    ? `<span class="badge ok">${ICON.key} 本机签名密钥匹配</span>`
    : `<span class="badge warn">${ICON.key} 由另一把签名密钥封装</span>`;
  const stampTip = (a.manifest_v || 1) >= 2 ? '清单 Ed25519 + ML-DSA-65 双签名校验通过' : '清单 Ed25519 签名校验通过';
  const volWarn = a.volume && !a.volume.complete
    ? `<div class="note warn vol-missing">${ICON.alert}<span>分卷不完整：已找到 <b>${a.volume.found}/${a.volume.count}</b> 卷，还缺 <b class="mono">${esc(a.volume.missing.join('、'))}</b>。请把其余分卷放到同一目录或其上级目录（如 <span class="mono">431960</span>）后再试；也可重新拖入任意一卷自动找齐。</span></div>`
    : '';
  $('#dossierSlot').innerHTML = `<article class="frame dossier">
    <div class="dossier-top">
      <div>
        <div class="eyebrow">ARCHIVE · 胶片档案</div>
        <div class="archive-id mono"><span class="cv">CV</span>${esc(cvBody)}</div>
        <div class="dossier-meta">${meta}</div>
      </div>
      <div class="stamp" title="${stampTip}"><span>签名有效</span><small>VERIFIED</small></div>
    </div>
    <div class="signer-line">${ICON.key}<span>签名身份</span><span class="mono">${esc(a.signer_fp)}</span>${keyBadge}<span>文件 <span class="mono">${esc(a.video_name)}</span></span></div>
    ${volWarn}
    ${bodyHtml}
  </article>`;
}

function renderRevealSide() {
  const slot = $('#revealSide');
  if (!slot) return;
  const a = STATE.analysis;
  if (!a) {
    slot.innerHTML = `<div class="side-empty">
      <p>还没有投片。把封装好的 MP4 胶片或 .dll 加密容器拖进左边，或直接点「最近封装」里的胶片。</p>
      <ul class="side-steps">
        <li><i>01</i><span>从片尾读出签名帧与清单，验证签名</span></li>
        <li><i>02</i><span>用本机签名密钥解封每个条目的独立密码</span></li>
        <li><i>03</i><span>逐条 AES-256-GCM 解密，并还原文件、文件夹</span></li>
      </ul>
    </div>`;
    return;
  }
  if (a.meta_locked) {
    slot.innerHTML = `<div class="key-state warn"><span class="ks-ico">${ICON.lock}</span><div class="ks-body"><b>清单已加密 · 需要签名密钥</b><p>${esc(a.meta_error || `这个 v3 隐私文件由身份 ${a.signer_fp} 封装。条目数量、每条大小和封装时间都已用签名密钥加密，本机看不到清单，也无法手动填密码。`)}</p>
      <div class="ks-actions"><button class="btn soft sm" type="button" data-side="goto-import">导入对应签名密钥</button></div></div></div>
      <div class="estimate"><span>清单已加密${a.volume ? ` · 分卷 ${a.volume.found}/${a.volume.count}` : ''} · 等待对应签名密钥</span></div>
      <button class="btn primary big" id="revealBtn" type="button" disabled><span>提取并还原</span>${ICON.arrow}</button>
      <div class="cta-note"><i class="dot"></i>签名已校验 · 导入签名密钥后即可查看并还原</div>`;
    return;
  }
  const unlocked = a.items.filter((i) => i.unlocked).length;
  const manualCount = a.items.filter((i) => !i.unlocked && (STATE.manual[i.id] || '').trim()).length;
  const volIncomplete = !!(a.volume && !a.volume.complete);
  const volNote = a.volume
    ? `<div class="note ${a.volume.complete ? '' : 'warn'}">${a.volume.complete ? ICON.check : ICON.alert}<span>分卷 <b>${a.volume.index}/${a.volume.count}</b> · ${a.volume.complete ? `已找齐全部 ${a.volume.count} 卷，将按卷序合并还原` : `还缺 ${a.volume.missing.length} 卷，补齐后才能还原`}</span></div>`
    : '';
  let ks = '';
  if (a.key_match) {
    ks = `<div class="key-state ok"><span class="ks-ico">${ICON.unlock}</span><div class="ks-body"><b>签名密钥匹配</b><p>已从片尾解出 <span class="mono">${unlocked}/${a.items.length}</span> 把条目密码，可直接还原。</p></div></div>`;
  } else if (manualCount > 0) {
    ks = `<div class="key-state warn"><span class="ks-ico">${ICON.key}</span><div class="ks-body"><b>另一把签名密钥 · 手动解锁</b><p>本片由身份 <span class="mono">${esc(a.signer_fp)}</span> 封装。你已为 <span class="mono">${manualCount}</span> 个条目填入密码，未填的条目会被跳过。</p>
      <div class="ks-actions"><button class="btn soft sm" type="button" data-side="goto-import">导入对应签名密钥</button></div></div></div>`;
  } else {
    ks = `<div class="key-state warn"><span class="ks-ico">${ICON.key}</span><div class="ks-body"><b>需要另一把签名密钥</b><p>本片由身份 <span class="mono">${esc(a.signer_fp)}</span> 封装，本机当前密钥解不出这些密码。导入对应密钥，或在左侧逐条填入密码。</p>
      <div class="ks-actions"><button class="btn soft sm" type="button" data-side="goto-import">导入签名密钥</button></div></div></div>`;
  }
  const rr = STATE.revealResult;
  let extra = '';
  if (rr) {
    const failN = rr.items.filter((x) => !x.ok).length;
    extra = `<div class="note ${failN ? 'warn' : ''}">${failN ? ICON.alert : ICON.check}<span>上次还原：成功 <b>${rr.ok_count}</b> 条${failN ? `，失败 <b>${failN}</b> 条（原因见左侧）` : '，全部取回'}。</span></div>`;
  }
  const canReveal = !volIncomplete && (unlocked > 0 || manualCount > 0);
  slot.innerHTML = `${ks}
    <div class="field"><span class="field-label">还原到</span>
      <div class="path-row"><input id="outDir" class="input mono" spellcheck="false" value="${esc(STATE.outDir)}" placeholder="选择输出文件夹…"><button class="btn ghost sm" type="button" id="btnPickOutDir">更改</button></div>
    </div>
    ${volNote}
    <div class="estimate"><span>将还原 <b>${a.items.length}</b> 个条目 · 密文 <b>${fmtBytes(a.payload_size)}</b></span></div>
    <button class="btn primary big" id="revealBtn" type="button" ${canReveal && !STATE.busy ? '' : 'disabled'}><span>${STATE.busy ? '正在还原…' : '提取并还原'}</span>${ICON.arrow}</button>
    <div class="cta-note"><i class="dot"></i>签名已校验 · 解密只在本机进行</div>
    ${extra}`;
}

async function pickOutDir() {
  const paths = await openDialog('folder', { title: '选择还原到的文件夹' });
  if (paths[0]) {
    STATE.outDir = paths[0];
    const el = $('#outDir');
    if (el) el.value = STATE.outDir;
  }
}

async function startReveal() {
  if (STATE.busy || !STATE.analysis) return;
  const outDir = (STATE.outDir || '').trim();
  if (!outDir) return toast('请填写还原到的文件夹', 'err');
  const manual = {};
  for (const it of STATE.analysis.items) {
    if (!it.unlocked && (STATE.manual[it.id] || '').trim()) manual[it.id] = STATE.manual[it.id].trim();
  }
  STATE.busy = true;
  renderRevealSide();
  try {
    const r = await api('/api/reveal', { path: STATE.videoPath, output_dir: outDir, manual });
    openProgress({ eyebrow: 'PROJECTION · 放映还原', title: '正在提取并还原', steps: ['校验签名', '逐条解密', '解包落盘'], taskId: r.task.id });
    followTask(r.task.id, (result) => {
      STATE.busy = false;
      STATE.revealResult = result;
      renderDossier();
      renderRevealSide();
      showRevealResult(result);
    }, () => {
      STATE.busy = false;
      renderRevealSide();
    });
  } catch (e) {
    STATE.busy = false;
    renderRevealSide();
    toast(e.message, 'err', 4600);
  }
}

function showRevealResult(res) {
  const failN = res.fail_count;
  const rows = res.items.map((it) => (it.ok
    ? `<div class="res-row"><span class="res-mark ok">${ICON.check}</span><div class="res-main"><b>${esc(it.name)}</b><span>${it.kind === 'folder' ? `文件夹 · ${it.files} 个文件 · ${fmtBytes(it.bytes)}` : `文件 · ${fmtBytes(it.bytes)}`} · 已还原到 <span class="mono">${esc(it.path)}</span></span></div></div>`
    : `<div class="res-row fail"><span class="res-mark fail">${ICON.x}</span><div class="res-main"><b>${esc(it.name || `条目 ${it.id}`)}</b><span>${esc(it.error || '还原失败')}</span></div></div>`)).join('');
  openModal(`<div class="modal result" id="revealModal">
    <div class="result-top">
      <div>
        <div class="eyebrow">${failN ? 'PARTIAL · 部分还原' : 'DEVELOPED · 还原完成'}</div>
        <h3 class="modal-h">${failN ? '已取回部分条目' : '胶片已还原'}</h3>
        <div class="result-sub">档案 <b class="mono amber">${esc(res.archive)}</b> · 成功 <b class="amber">${res.ok_count}</b> 条${failN ? ` · 失败 <b style="color:var(--danger)">${failN}</b> 条` : ' · 全部取回'}</div>
      </div>
      <div class="stamp${failN ? ' amber' : ''} small"><span>${failN ? '部分' : '还原'}</span><small>${failN ? 'PARTIAL' : 'REVEALED'}</small></div>
    </div>
    <div class="result-path">
      <span class="k">输出位置</span><span class="path mono">${esc(res.output_dir)}</span>
      <button class="btn ghost sm" type="button" data-act="open-dir">打开文件夹</button>
    </div>
    <div class="ticket-head"><span>还原清单</span><em>${failN ? '未成功的条目保留原因说明' : '文件与文件夹结构已原样落盘，重名已自动改名'}</em></div>
    <div class="result-list">${rows}</div>
    <div class="modal-foot">
      <button class="btn primary" type="button" data-act="reveal-done">完成</button>
    </div>
  </div>`);
  STATE.modalLocked = true;
  const root = $('#revealModal');
  root.addEventListener('click', async (e) => {
    const btn = e.target.closest('button');
    if (!btn) return;
    if (btn.dataset.act === 'open-dir') {
      try { await api('/api/open', { path: res.output_dir }); } catch (err) { toast(err.message, 'err'); }
    } else if (btn.dataset.act === 'reveal-done') {
      closeModal();
    }
  });
}

function reanalyze() {
  if (STATE.videoPath) analyzePath(STATE.videoPath);
}

/* ---------------------------------------------------------------- 密钥页交互 */

function openImportModal() {
  openModal(`<div class="modal narrow" id="importModal">
    <div class="eyebrow">IMPORT · 导入签名密钥</div>
    <h3 class="modal-h">换回你的签名身份</h3>
    <p>粘贴 <b class="mono">SGK1-</b> 开头的签名密钥，或读取之前导出的 <b class="mono">.sgkey</b> 密钥文件。导入后立即切换本机身份，用于解封由它封装的胶片。</p>
    <textarea id="importText" spellcheck="false" autocomplete="off" placeholder="SGK1-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX"></textarea>
    <div class="import-tools">
      <button class="btn ghost sm" type="button" id="btnImportFile">${ICON.file} 从 .sgkey 文件读取</button>
      <span>密钥只在本机校验，不会外传</span>
    </div>
    <div class="modal-foot">
      <button class="btn ghost" type="button" data-act="close-modal">取消</button>
      <button class="btn primary" type="button" id="btnDoImport">导入并切换</button>
    </div>
  </div>`);
  $('#btnImportFile').addEventListener('click', () => $('#keyFileInput').click());
  $('#btnDoImport').addEventListener('click', doImport);
  setTimeout(() => { const ta = $('#importText'); if (ta) ta.focus(); }, 60);
}

async function doImport() {
  const raw = (($('#importText') || {}).value || '').trim();
  if (!raw) return toast('请先粘贴签名密钥', 'err');
  const btn = $('#btnDoImport');
  if (btn) btn.disabled = true;
  try {
    const r = await api('/api/identity/import', { key: raw });
    applyIdentity(r.identity);
    closeModal();
    if (r.unchanged) {
      toast('这已经是当前的签名身份', 'info', 2400);
    } else {
      toast(`签名密钥已切换 · 指纹 ${r.identity.fp}`, 'ok', 3600);
      if (STATE.videoPath) reanalyze();
    }
  } catch (e) {
    if (btn) btn.disabled = false;
    toast(e.message, 'err', 4800);
  }
}

function confirmRegen() {
  openModal(`<div class="modal narrow" id="confirmModal">
    <div class="eyebrow">NEW IDENTITY · 重新生成</div>
    <h3 class="modal-h">换一把签名密钥？</h3>
    <p>重新生成后，本机将启用全新的签名身份。此前封装的所有胶片都只能用<b>旧密钥</b>（或它的导出备份）解封；若没有备份旧密钥，那些胶片里的密码将再也取不出来。</p>
    <p>建议先在「密钥」页导出并保存当前密钥，再执行这一步。</p>
    <div class="modal-foot">
      <button class="btn ghost" type="button" data-act="close-modal">先不换</button>
      <button class="btn primary" type="button" id="btnDoRegen" style="background:linear-gradient(180deg,#e57a62,#c14e39);color:#1c0905;">我已备份，重新生成</button>
    </div>
  </div>`);
  $('#btnDoRegen').addEventListener('click', async () => {
    try {
      const r = await api('/api/identity/regenerate', { confirm: true });
      applyIdentity(r.identity);
      closeModal();
      toast(`已生成新的签名身份 · ${r.identity.fp}`, 'ok', 3600);
      if (STATE.analysis) reanalyze();
    } catch (e) {
      toast(e.message, 'err', 4200);
    }
  });
}

/* ---------------------------------------------------------------- 状态刷新 */

/* ---------------------------------------------------------------- 右键直接提取菜单 */

function renderContextMenu() {
  const btn = $('#ctxToggle');
  if (!btn) return;
  const cm = STATE.contextMenu;
  const title = $('#ctxTitle');
  const sub = $('#ctxSub');
  const label = $('#ctxLabel');
  if (label && cm && cm.label) label.textContent = cm.label;
  if (!cm || !cm.supported) {
    btn.disabled = true;
    btn.classList.remove('on');
    btn.setAttribute('aria-checked', 'false');
    title.textContent = '仅 Windows 可用';
    sub.textContent = '在 Windows 上运行时会出现在资源管理器的右键菜单里';
    return;
  }
  btn.disabled = false;
  btn.classList.toggle('on', !!cm.enabled);
  btn.setAttribute('aria-checked', cm.enabled ? 'true' : 'false');
  if (cm.enabled) {
    title.textContent = '已开启 · 右键 MP4 直接提取';
    sub.textContent = cm.up_to_date
      ? '右键 MP4 → 显示更多选项 → 用影匣提取隐藏文件'
      : '菜单仍指向之前的位置，点一下开关重新关联当前程序';
  } else {
    title.textContent = '未开启';
    sub.textContent = '开启后，右键 MP4 即可直接还原到视频所在文件夹';
  }
}

function renderOpenWith() {
  const btn = $('#owToggle');
  if (!btn) return;
  const ow = STATE.openWith;
  const title = $('#owTitle');
  const sub = $('#owSub');
  if (!ow || !ow.supported) {
    btn.disabled = true;
    btn.classList.remove('on');
    btn.setAttribute('aria-checked', 'false');
    title.textContent = '仅 Windows 可用';
    sub.textContent = '在 Windows 上可把影匣加入 MP4 的「打开方式」';
    return;
  }
  btn.disabled = false;
  btn.classList.toggle('on', !!ow.enabled);
  btn.setAttribute('aria-checked', ow.enabled ? 'true' : 'false');
  if (ow.enabled) {
    title.textContent = ow.up_to_date ? '已加入 MP4「打开方式」' : '打开方式仍指向旧位置';
    sub.textContent = ow.up_to_date
      ? '右键 MP4 → 打开方式 → 影匣 CineVault；勾选「始终使用」后双击即可直接提取'
      : '点一下开关重新关联当前程序位置';
  } else {
    title.textContent = '未加入 MP4「打开方式」';
    sub.textContent = '加入后：右键 MP4 → 打开方式 → 影匣 CineVault；勾选「始终使用」后双击直接提取';
  }
}

async function refreshState() {
  try {
    const r = await api('/api/state');
    STATE.recent = r.recent || [];
    STATE.defaultShell = r.default_shell || '';
    STATE.contextMenu = r.context_menu || null;
    STATE.openWith = r.open_with || null;
    applyIdentity(r.identity);
    renderRecent();
    renderContextMenu();
    renderOpenWith();
  } catch (e) {
    toast(e.message, 'err', 5000);
  }
}

/* ---------------------------------------------------------------- 事件绑定 */

function bindEvents() {
  // 侧栏导航
  $('#nav').addEventListener('click', (e) => {
    const b = e.target.closest('.nav-item');
    if (b) showView(b.dataset.view);
  });

  // 封装：外壳
  bindDropZone($('#shellDrop'), (dropped) => uploadDroppedShell(dropped[0]), true);
  $('#btnPickShell').addEventListener('click', pickShell);
  $('#shellDrop').addEventListener('click', (e) => {
    const b = e.target.closest('[data-shell]');
    if (!b) return;
    if (b.dataset.shell === 'change') pickShell();
    else {
      STATE.shell = null;
      if (!STATE.outTouched) STATE.output = '';
      STATE.autoOut = '';
      renderSeal();
    }
  });

  // 封装：条目
  bindDropZone($('#itemsDrop'), (dropped) => uploadDroppedItems(dropped), true);
  $('#itemsEmpty').addEventListener('click', (e) => {
    if (e.target.closest('button')) return;
    $('#btnPickFiles').click();
  });
  $('#itemsEmpty').style.cursor = 'pointer';
  $('#btnPickFiles').addEventListener('click', async () => {
    const paths = await openDialog('file', { title: '选择要封存的文件（可多选）', filetypes: [['所有文件', '*.*']] });
    addItemPaths(paths);
  });
  $('#btnPickFolder').addEventListener('click', async () => {
    const paths = await openDialog('folder', { title: '选择要封存的文件夹' });
    addItemPaths(paths);
  });
  $('#itemList').addEventListener('click', (e) => {
    const b = e.target.closest('[data-remove]');
    if (!b) return;
    STATE.items.splice(Number(b.dataset.remove), 1);
    renderSeal();
    recomputeOutput();
  });

  // 封装：输出与提交
  const outEl = $('#outPath');
  outEl.addEventListener('input', () => {
    STATE.output = outEl.value;
    STATE.outTouched = true;
    renderSealSide();
  });
  const splitEl = $('#splitGb');
  if (splitEl) splitEl.addEventListener('input', () => {
    STATE.splitGb = splitEl.value;
    renderSealSide();
  });
  $('#btnPickOut').addEventListener('click', async () => {
    const cur = (outEl.value || STATE.output || '').trim();
    const shellExt = STATE.shell ? STATE.shell.ext : '.mp4';
    const paths = await openDialog('save', {
      title: '输出胶片保存为',
      initialdir: dirname(cur),
      initialfile: basename(cur) || `${rndToken(32)}${shellExt}`,
      defaultextension: shellExt,
      filetypes: [['视频文件', '*.mp4 *.mov *.m4v *.mkv'], ['所有文件', '*.*']],
    });
    if (paths[0]) {
      STATE.output = paths[0];
      STATE.outTouched = true;
      outEl.value = STATE.output;
      renderSealSide();
    }
  });
  $('#compressSeg').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-v]');
    if (!b) return;
    STATE.compress = b.dataset.v;
    renderSeal();
  });
  $('#formatSeg').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-fmt]');
    if (!b || STATE.busy) return;
    const fmt = b.dataset.fmt === 'dl' ? 'dl' : 'mp4';
    if (fmt === STATE.format) return;
    STATE.format = fmt;
    renderSeal();
    recomputeOutput();
    if (fmt === 'mp4' && !STATE.shell) adoptDefaultShell({ quiet: true });
  });
  $('#sealBtn').addEventListener('click', startSeal);

  // 提取：投片
  bindDropZone($('#videoDrop'), (dropped) => {
    const d = dropped[0];
    if (d.entry && d.entry.isDirectory) {
      toast('请拖入影匣胶片（视频文件），不是文件夹', 'err');
      return;
    }
    (async () => {
      try {
        const f = d.entry ? await entryFile(d.entry) : d.file;
        if (!f) { toast('无法读取拖入的文件', 'err'); return; }
        analyzePath(null, { file: f });
      } catch (e) { toast('无法读取拖入的文件', 'err'); }
    })();
  }, true);
  $('#btnPickVideo').addEventListener('click', async () => {
    const paths = await openDialog('file', {
      title: '选择影匣胶片或 .dll 容器',
      filetypes: [['影匣文件（胶片 / .dll 容器）', '*.mp4 *.mov *.m4v *.mkv *.webm *.dll'], ['视频文件', '*.mp4 *.mov *.m4v *.mkv *.webm'], ['所有文件', '*.*']],
    });
    if (paths[0]) analyzePath(paths[0]);
  });
  $('#recentChips').addEventListener('click', (e) => {
    const b = e.target.closest('[data-recent]');
    if (!b) return;
    const r = STATE.recent[Number(b.dataset.recent)];
    if (r) analyzePath(r.video_path);
  });

  // 提取：档案表交互
  $('#dossierSlot').addEventListener('click', (e) => {
    const b = e.target.closest('[data-td]');
    if (!b || !STATE.analysis) return;
    const id = b.dataset.id;
    const item = STATE.analysis.items.find((x) => x.id === id);
    if (!item || !item.unlocked) return;
    if (b.dataset.td === 'toggle') {
      const shown = !STATE.pwShown[id];
      STATE.pwShown[id] = shown;
      const cell = b.closest('.pw-cell');
      const pwEl = cell.querySelector('.pw-text');
      pwEl.dataset.shown = shown ? '1' : '0';
      pwEl.textContent = shown ? item.password : maskPw(item.password);
      b.innerHTML = shown ? ICON.eyeOff : ICON.eye;
      b.classList.toggle('on', shown);
    } else if (b.dataset.td === 'copy') {
      copyText(item.password, '密码已复制');
    }
  });
  $('#dossierSlot').addEventListener('input', (e) => {
    const inp = e.target.closest('[data-manual]');
    if (!inp) return;
    const id = inp.dataset.manual;
    STATE.manual[id] = inp.value;
    const tr = inp.closest('tr');
    const cell = tr ? tr.querySelector('.td-state') : null;
    if (cell) cell.innerHTML = `<span class="${inp.value.trim() ? 'st-pend' : 'st-none'}">${inp.value.trim() ? ICON.unlock : ICON.lock}</span>`;
    // 只刷新右栏，避免打断输入
    const active = document.activeElement;
    renderRevealSide();
    if (active && document.activeElement !== active) active.focus();
  });

  // 提取：右栏交互
  $('#revealSide').addEventListener('click', (e) => {
    if (e.target.closest('#btnPickOutDir')) { pickOutDir(); return; }
    if (e.target.closest('[data-side="goto-import"]')) { showView('keys'); openImportModal(); return; }
    if (e.target.closest('#revealBtn')) { startReveal(); }
  });
  $('#revealSide').addEventListener('input', (e) => {
    const el = e.target.closest('#outDir');
    if (el) STATE.outDir = el.value;
  });

  // 密钥页
  $('#btnKeyEye').innerHTML = ICON.eye;
  $('#btnKeyCopy').innerHTML = ICON.copy;
  $$('.kv .icon-btn[data-copy]').forEach((b) => { b.innerHTML = ICON.copy; });
  $('#btnKeyEye').addEventListener('click', async () => {
    if (!STATE.keyShown) {
      const k = await ensureKeyPlain();
      if (!k) return;
      STATE.keyShown = true;
    } else {
      STATE.keyShown = false;
    }
    updateKeySecretView();
  });
  $('#btnKeyCopy').addEventListener('click', async () => {
    const k = await ensureKeyPlain();
    if (k) copyText(k, '签名密钥已复制');
  });
  $('#btnKeyExport').addEventListener('click', async () => {
    try {
      const r = await api('/api/identity/export', {});
      if (r.unsupported) { toast(r.error || '无法打开保存对话框', 'err', 4600); return; }
      if (r.canceled) return;
      toast(`密钥文件已导出 · ${r.path}`, 'ok', 4200);
    } catch (e) { toast(e.message, 'err', 4600); }
  });
  $('#btnKeyImport').addEventListener('click', openImportModal);
  $('#btnKeyRegen').addEventListener('click', confirmRegen);

  // 提取：右键直接提取开关
  $('#ctxToggle').addEventListener('click', async () => {
    const btn = $('#ctxToggle');
    if (btn.disabled || btn.dataset.busy) return;
    const want = !(STATE.contextMenu && STATE.contextMenu.enabled);
    btn.dataset.busy = '1';
    try {
      const r = await api('/api/context_menu', { enabled: want });
      STATE.contextMenu = r.context_menu || null;
      renderContextMenu();
      if (want) {
        const label = (STATE.contextMenu && STATE.contextMenu.label) || '用影匣提取隐藏文件';
        toast(`已开启：右键 MP4 → 显示更多选项 → ${label}`, 'ok', 4600);
      } else {
        toast('已关闭右键提取菜单', 'ok', 2600);
      }
    } catch (e) {
      toast(e.message, 'err', 4200);
    } finally {
      delete btn.dataset.busy;
    }
  });

  // 提取：MP4「打开方式」开关
  $('#owToggle').addEventListener('click', async () => {
    const btn = $('#owToggle');
    if (btn.disabled || btn.dataset.busy) return;
    const want = !(STATE.openWith && STATE.openWith.enabled);
    btn.dataset.busy = '1';
    try {
      const r = await api('/api/open_with', { enabled: want });
      STATE.openWith = r.open_with || null;
      renderOpenWith();
      if (want) {
        const name = (STATE.openWith && STATE.openWith.name) || '影匣 CineVault';
        toast(`已加入 MP4「打开方式」：右键 MP4 → 打开方式 → ${name}`, 'ok', 5000);
      } else {
        toast('已从 MP4「打开方式」移除', 'ok', 2600);
      }
    } catch (e) {
      toast(e.message, 'err', 4200);
    } finally {
      delete btn.dataset.busy;
    }
  });

  $('#keyFileInput').addEventListener('change', async (e) => {
    const f = e.target.files && e.target.files[0];
    if (!f) return;
    try {
      let text = (await f.text()).trim();
      if (text.startsWith('{')) {
        try { const j = JSON.parse(text); if (j.key) text = String(j.key); } catch (err) { /* 保留原文 */ }
      }
      const ta = $('#importText');
      if (ta) { ta.value = text; ta.focus(); }
      else toast('请先点「导入密钥」打开输入框', 'info');
    } catch (err) {
      toast('读取密钥文件失败', 'err', 3600);
    }
    e.target.value = '';
  });

  // 全局：复制按钮、Esc 关闭、遮罩点击
  document.addEventListener('click', (e) => {
    const c = e.target.closest('[data-copy]');
    if (!c) return;
    const target = $(c.dataset.copy);
    if (target) copyText((target.textContent || '').trim());
  });
  $('#modalRoot').addEventListener('click', (e) => {
    if (e.target.classList && e.target.classList.contains('overlay') && !STATE.modalLocked) closeModal();
    const b = e.target.closest('[data-act="close-modal"]');
    if (b) closeModal();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !STATE.modalLocked && $('#modalRoot').innerHTML) closeModal();
  });

  // 防止把文件拖到页面空白处时浏览器直接打开
  window.addEventListener('dragover', (e) => { if (hasFiles(e)) e.preventDefault(); });
  window.addEventListener('drop', (e) => { if (hasFiles(e)) e.preventDefault(); });
}

/* ---------------------------------------------------------------- 启动 */

async function init() {
  bindEvents();
  renderSeal();
  renderExtract();
  await refreshState();
  await adoptDefaultShell();
}

init();
