// ==UserScript==
// @name         一网畅学课件自动下载（上理工 1906）
// @namespace    tc-dl.local
// @version      1.0.0
// @description  自动识别上海理工大学一网畅学课程「课件」页的附件，批量下载原始 pptx/pdf/docx；已下过的自动跳过
// @author       local
// @license      MIT
// @match        https://1906.usst.edu.cn/*
// @match        http://1906.usst.edu.cn/*
// @grant        none
// @run-at       document-idle
// @noframes
// ==/UserScript==
/* ============================================================================
 * 一网畅学（上海理工大学 1906.usst.edu.cn / Tronclass）课件下载  v1.0.0
 * ----------------------------------------------------------------------------
 * 原理：
 *   1. GET /api/course/{courseId}/courseware-activities   课程「课件」页的条目列表
 *   2. GET /api/activities/{activityId}                  条目的详情，其中 uploads 是附件
 *   3. GET /api/uploads/{uploadId}/blob                  原始文件的下载流（302 到文件存储）
 *
 * 用法：
 *   - 控制台版：在课程「课件」页（.../course/<课程号>/courseware#/）按 F12，
 *     把本文件内容粘贴到 Console 回车。脚本会自动扫描并下载文档类课件。
 *   - 油猴版：安装 tronclass-download.user.js 后正常打开课程「课件」页即可。
 *
 * 常用命令（粘贴后可在 Console 直接输入）：
 *   TC.help()        查看全部命令
 *   TC.scan()        重新扫描当前课程课件
 *   TC.list()        打印课件列表
 *   TC.download()    下载未下载的文档类课件（ppt/pptx/pdf/doc/docx/xls/xlsx）
 *   TC.ppt()         只下载 ppt / pptx
 *   TC.all()         下载全部附件（含 zip 等大文件）
 *   TC.get(0)        只下载列表里第 0 个
 *   TC.reset()       清空本课程的下载记录（之后可重新下载）
 *   TC.raw()         打印接口原始返回，排查问题用
 *
 * 说明：
 *   - 只下载你本人已选课程里本来就能在线查看的课件，仅供个人离线学习。
 *   - 默认跳过 zip/rar 等压缩包；确实需要时再执行 TC.all()。
 *   - 文件名由服务器返回的 Content-Disposition 决定，无法在脚本里改名。
 * ========================================================================== */

(() => {
  'use strict';

  if (window.__TC_DL__) {
    console.warn('[一网畅学课件] 已经加载过了；要重新加载请刷新页面。');
    return;
  }

  const VERSION = '1.0.0';

  // ==========================================================================
  // 0. 配置
  // ==========================================================================
  const CFG = {
    autoDownload: true,    // 打开课件页后是否自动开始下载（首次可能需要在地址栏点“允许”）
    autoDelay: 2500,       // 自动下载前等待（毫秒）
    delay: 1600,           // 两个文件之间的间隔（毫秒）
    documentsOnly: true,   // TC.download() 默认是否只下文档（false = 连 zip 等一起下）
    panel: true,           // 是否显示右下角面板
  };

  const EXT_DOC = /\.(ppt|pptx|pdf|doc|docx|xls|xlsx|wps|dps|et|csv|txt)$/i;
  const EXT_PPT = /\.(ppt|pptx)$/i;
  const EXT_ARCHIVE = /\.(zip|rar|7z|tar|gz)$/i;

  // ==========================================================================
  // 1. 小工具
  // ==========================================================================
  const TAG = '%c[一网畅学课件]';
  const TAG_CSS = 'color:#0a8f8f;font-weight:bold';
  const log = (...a) => console.log(TAG, TAG_CSS, ...a);
  const warn = (...a) => console.warn(TAG, ...a);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const esc = (s) =>
    String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));

  function fmtSize(n) {
    n = Number(n) || 0;
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
    if (n < 1024 * 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + ' MB';
    return (n / 1024 / 1024 / 1024).toFixed(2) + ' GB';
  }

  function currentCourseId() {
    const m = location.pathname.match(/\/course\/(\d+)(?:\/|$)/);
    return m ? m[1] : null;
  }

  function isCoursewarePage() {
    return /\/course\/\d+\/courseware\/?$/.test(location.pathname);
  }

  // ==========================================================================
  // 2. 状态与接口
  // ==========================================================================
  const state = {
    courseId: null,
    files: [],
    loaded: false,
    busy: false,
    downloading: new Set(),
    panelHost: null,
    shadow: null,
    initKey: null,
    failAt: 0,
  };

  let doneMap = {};

  function doneKey() {
    return 'tc_dl_done_v1_' + (state.courseId || currentCourseId() || 'unknown');
  }

  function loadDone() {
    try {
      doneMap = JSON.parse(localStorage.getItem(doneKey()) || '{}') || {};
    } catch (e) {
      doneMap = {};
    }
  }

  function saveDone() {
    try {
      localStorage.setItem(doneKey(), JSON.stringify(doneMap));
    } catch (e) {
      /* 隐身模式 / 存储被禁时静默失败 */
    }
  }

  async function api(path) {
    const r = await fetch(path, {
      credentials: 'include',
      cache: 'no-store',
      headers: { Accept: 'application/json' },
    });
    const text = await r.text();
    let data;
    try {
      data = JSON.parse(text);
    } catch (e) {
      throw new Error('接口 ' + path + ' 返回的不是 JSON（HTTP ' + r.status + '），登录可能已过期，请刷新页面重新登录');
    }
    if (!r.ok) {
      const msg = (data && (data.message || data.error)) || ('HTTP ' + r.status);
      throw new Error(msg);
    }
    return data;
  }

  // ==========================================================================
  // 3. 扫描课程「课件」页
  // ==========================================================================
  async function scan() {
    const cid = currentCourseId();
    if (!cid) throw new Error('当前不在课程页面');
    if (!isCoursewarePage()) throw new Error('请先打开课程的「课件」页（.../course/课程号/courseware#/）');

    const acts = await api('/api/course/' + cid + '/courseware-activities');
    if (!Array.isArray(acts)) throw new Error('课件列表接口返回异常');

    // 只取「课件/资料」类条目（material）；作业、考试等不在「课件」页里
    const materials = acts
      .filter((a) => a && a.type === 'material' && a.published !== false)
      .sort((a, b) => Number(a.id) - Number(b.id));

    const files = [];
    const seen = new Set();

    for (let i = 0; i < materials.length; i++) {
      const a = materials[i];
      let detail;
      try {
        detail = await api('/api/activities/' + a.id);
      } catch (e) {
        warn('读取课件「' + (a.title || a.id) + '」失败：' + (e.message || e));
        continue;
      }
      const uploads = detail && Array.isArray(detail.uploads) ? detail.uploads : [];
      for (const u of uploads) {
        if (!u || !u.id || u.deleted) continue;
        const id = String(u.id);
        if (seen.has(id)) continue;
        seen.add(id);
        const name = u.name || ('课件_' + id);
        files.push({
          index: files.length,
          activityId: a.id,
          activityTitle: detail.title || a.title || '',
          uploadId: u.id,
          name,
          type: u.type || '',
          size: Number(u.size || 0),
          status: u.status || '',
          allowDownload: !!u.allow_download,
          isDoc: EXT_DOC.test(name) || u.type === 'document',
          isPpt: EXT_PPT.test(name),
          isArchive: EXT_ARCHIVE.test(name),
        });
      }
      if (i < materials.length - 1) await sleep(120);
    }

    state.courseId = cid;
    state.files = files;
    state.loaded = true;
    loadDone();
    return files;
  }

  // ==========================================================================
  // 4. 触发下载
  // ==========================================================================
  /**
   * /api/uploads/{id}/blob 会 302 到外部存储，跨域重定向导致 fetch 读不到内容，
   * 但它带 Content-Disposition，隐藏 iframe 直接导航就能让浏览器下载原文件，
   * 而且不会把当前课件页跳走。
   */
  function trigger(file) {
    if (!file || !file.uploadId) return false;
    if (state.downloading.has(file.uploadId)) {
      warn('「' + file.name + '」正在提交下载请求');
      return false;
    }
    state.downloading.add(file.uploadId);

    const frame = document.createElement('iframe');
    frame.style.display = 'none';
    frame.setAttribute('data-tc-dl', String(file.uploadId));
    frame.src = '/api/uploads/' + encodeURIComponent(file.uploadId) + '/blob?_t=' + Date.now();
    (document.body || document.documentElement).appendChild(frame);

    setTimeout(() => {
      state.downloading.delete(file.uploadId);
      doneMap[file.uploadId] = { name: file.name, ts: Date.now() };
      saveDone();
      renderPanel();
    }, 2500);

    // 给它足够时间开始下载，然后清理 iframe（不影响已经开始的下载）
    setTimeout(() => {
      try { frame.remove(); } catch (e) { /* ignore */ }
    }, 30000);

    return true;
  }

  function modeFilter(mode) {
    if (mode === 'all') return () => true;
    if (mode === 'ppt') return (f) => f.isPpt;
    return (f) => (CFG.documentsOnly ? f.isDoc : true);
  }

  async function download(mode) {
    mode = mode || 'docs';
    if (state.busy) {
      warn('已有下载任务在进行中，请稍等…');
      return;
    }
    try {
      if (!state.loaded || state.courseId !== currentCourseId()) await scan();
    } catch (e) {
      warn('扫描失败：' + (e.message || e));
      return;
    }

    const want = modeFilter(mode);
    const todo = state.files.filter((f) => want(f) && !doneMap[f.uploadId]);
    if (!todo.length) {
      log('没有需要下载的课件（都下过了或被过滤掉了）。要重下请先 TC.reset()。');
      return;
    }

    state.busy = true;
    log('准备下载 ' + todo.length + ' 个文件。');
    log('首次批量下载时，Chrome 地址栏右侧的下载图标会出现蓝点/提示：点开它，选择“继续允许自动下载多个文件”，再点“完成”。');
    try {
      for (let i = 0; i < todo.length; i++) {
        const f = todo[i];
        if (doneMap[f.uploadId]) continue;
        log('[' + (i + 1) + '/' + todo.length + '] ' + f.name + '  (' + fmtSize(f.size) + ')');
        trigger(f);
        await sleep(CFG.delay);
      }
    } finally {
      state.busy = false;
      renderPanel();
    }

    const rest = state.files.filter((f) => !want(f) && !doneMap[f.uploadId]).length;
    log('已提交 ' + todo.length + ' 个下载请求，请在浏览器下载栏查看进度。');
    if (mode === 'docs' && rest > 0) {
      log('另有 ' + rest + ' 个非文档附件（如 zip/rar）没有下载；需要时执行 TC.all()。');
    }
  }

  async function getOne(i) {
    try {
      if (!state.loaded || state.courseId !== currentCourseId()) await scan();
    } catch (e) {
      warn('扫描失败：' + (e.message || e));
      return;
    }
    const f = state.files[Number(i)];
    if (!f) {
      warn('没有序号为 ' + i + ' 的课件，用 TC.list() 查看列表。');
      return;
    }
    trigger(f);
    log('已提交：' + f.name);
  }

  function resetDone() {
    doneMap = {};
    try { localStorage.removeItem(doneKey()); } catch (e) { /* ignore */ }
    renderPanel();
    log('已清空本课程的下载记录，可以重新下载。');
  }

  function printList() {
    if (!state.files.length) {
      log('列表为空。请先 TC.scan()。');
      return;
    }
    const rows = state.files.map((f) => ({
      '#': f.index,
      '课件': f.name,
      '类型': f.isPpt ? 'PPT' : (f.isDoc ? '文档' : (f.isArchive ? '压缩包' : f.type)),
      '大小': fmtSize(f.size),
      '状态': doneMap[f.uploadId] ? '已提交' : '待下载',
      '所属': f.activityTitle,
    }));
    if (console.table) console.table(rows);
    else rows.forEach((r) => log(JSON.stringify(r)));
  }

  // ==========================================================================
  // 5. 右下角面板（Shadow DOM，避免与页面样式冲突）
  // ==========================================================================
  const PANEL_CSS = `
    .tc-panel { width: 390px; max-width: calc(100vw - 32px); color: #1f2328; background: #fff;
      border: 1px solid #d0d7de; border-radius: 12px; overflow: hidden;
      box-shadow: 0 10px 34px rgba(0,0,0,.18);
      font: 12px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif; }
    .tc-head { display: flex; align-items: center; justify-content: space-between; padding: 10px 12px;
      background: linear-gradient(135deg, #0f766e, #0e7490); color: #fff; }
    .tc-title { font-size: 13px; font-weight: 700; }
    .tc-version { opacity: .7; font-weight: 400; font-size: 11px; margin-left: 4px; }
    .tc-fold { border: 0; background: rgba(255,255,255,.18); color: #fff; width: 24px; height: 24px;
      border-radius: 6px; cursor: pointer; font-size: 16px; line-height: 24px; padding: 0; }
    .tc-sub { padding: 8px 12px 0; color: #57606a; }
    .tc-actions { display: flex; flex-wrap: wrap; gap: 6px; padding: 8px 12px 10px; }
    .tc-btn { border: 1px solid #c9d1d9; background: #f6f8fa; color: #1f2328; padding: 5px 10px;
      border-radius: 7px; cursor: pointer; font-size: 12px; }
    .tc-btn:hover { background: #eaeef2; }
    .tc-btn.tc-primary { background: #0f766e; border-color: #0f766e; color: #fff; }
    .tc-btn.tc-primary:hover { background: #0d6b64; }
    .tc-list { max-height: 300px; overflow-y: auto; border-top: 1px solid #eaeef2; }
    .tc-row { display: flex; gap: 8px; align-items: flex-start; padding: 8px 12px; border-bottom: 1px solid #eef1f4; }
    .tc-row:last-child { border-bottom: 0; }
    .tc-main { flex: 1; min-width: 0; }
    .tc-name { font-size: 12px; font-weight: 600; color: #1f2328; word-break: break-all; }
    .tc-meta { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 3px; color: #57606a; font-size: 11px; align-items: center; }
    .tc-from { margin-top: 2px; color: #8c959f; font-size: 11px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .tc-tag { display: inline-block; padding: 0 5px; border-radius: 4px; background: #eef6f6; color: #0f766e; font-size: 10px; line-height: 16px; }
    .tc-tag.tc-warn { background: #fff4e5; color: #9a6700; }
    .tc-side { display: flex; flex-direction: column; align-items: flex-end; gap: 4px; flex: 0 0 auto; }
    .tc-st { font-size: 11px; color: #8c959f; white-space: nowrap; }
    .tc-st.tc-done { color: #1a7f37; }
    .tc-st.tc-busy { color: #0969da; }
    .tc-one { border: 1px solid #c9d1d9; background: #fff; color: #0f766e; border-radius: 6px;
      padding: 2px 7px; cursor: pointer; font-size: 11px; }
    .tc-one:hover { background: #eef6f6; }
    .tc-empty { padding: 18px 12px; color: #8c959f; text-align: center; }
  `;

  function ensurePanel() {
    if (!CFG.panel) return;
    if (state.panelHost && document.documentElement.contains(state.panelHost)) {
      renderPanel();
      return;
    }
    const host = document.createElement('div');
    host.id = 'tc-dl-panel-host';
    host.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483647;';
    const sh = host.attachShadow({ mode: 'open' });
    sh.innerHTML = '<style>' + PANEL_CSS + '</style>'
      + '<div class="tc-panel">'
      + '  <div class="tc-head">'
      + '    <div class="tc-title">一网畅学课件下载<span class="tc-version">v' + VERSION + '</span></div>'
      + '    <button class="tc-fold" title="收起/展开">–</button>'
      + '  </div>'
      + '  <div class="tc-body">'
      + '    <div class="tc-sub"></div>'
      + '    <div class="tc-actions">'
      + '      <button class="tc-btn" data-act="scan">扫描</button>'
      + '      <button class="tc-btn tc-primary" data-act="docs">下载文档</button>'
      + '      <button class="tc-btn" data-act="all" title="包含 zip 等所有附件">全部附件</button>'
      + '      <button class="tc-btn" data-act="reset">重置</button>'
      + '    </div>'
      + '    <div class="tc-list"></div>'
      + '  </div>'
      + '</div>';
    (document.body || document.documentElement).appendChild(host);
    state.panelHost = host;
    state.shadow = sh;

    sh.querySelector('[data-act="scan"]').addEventListener('click', async () => {
      try {
        await scan();
        renderPanel();
        printList();
      } catch (e) {
        warn('扫描失败：' + (e.message || e));
      }
    });
    sh.querySelector('[data-act="docs"]').addEventListener('click', () => download('docs'));
    sh.querySelector('[data-act="all"]').addEventListener('click', () => download('all'));
    sh.querySelector('[data-act="reset"]').addEventListener('click', resetDone);
    sh.querySelector('.tc-fold').addEventListener('click', () => {
      const body = sh.querySelector('.tc-body');
      const btn = sh.querySelector('.tc-fold');
      const hidden = body.style.display === 'none';
      body.style.display = hidden ? '' : 'none';
      btn.textContent = hidden ? '–' : '+';
    });
    sh.querySelector('.tc-list').addEventListener('click', (ev) => {
      const btn = ev.target && ev.target.closest ? ev.target.closest('[data-tc-get]') : null;
      if (!btn) return;
      getOne(Number(btn.getAttribute('data-tc-get')));
    });

    renderPanel();
  }

  function renderPanel() {
    const sh = state.shadow;
    if (!sh) return;
    const cid = state.courseId || currentCourseId();
    const doneCount = state.files.filter((f) => doneMap[f.uploadId]).length;
    sh.querySelector('.tc-sub').textContent = cid
      ? ('课程 ' + cid + ' · 共 ' + state.files.length + ' 个附件，已提交 ' + doneCount + ' 个')
      : '请打开课程的「课件」页';

    const list = sh.querySelector('.tc-list');
    if (!state.files.length) {
      list.innerHTML = '<div class="tc-empty">还没有扫描到课件。打开课程「课件」页后点“扫描”。</div>';
      return;
    }
    list.innerHTML = state.files.map((f) => {
      const done = !!doneMap[f.uploadId];
      const busy = state.downloading.has(f.uploadId);
      const tag = f.isPpt ? 'PPT' : (f.isDoc ? '文档' : (f.isArchive ? '压缩包' : (f.type || '文件')));
      const tags = '<span class="tc-tag">' + esc(tag) + '</span>'
        + (f.allowDownload ? '' : '<span class="tc-tag tc-warn">仅预览</span>');
      const st = busy ? '提交中…' : (done ? '已提交' : '待下载');
      const stCls = busy ? ' tc-busy' : (done ? ' tc-done' : '');
      return '<div class="tc-row">'
        + '  <div class="tc-main">'
        + '    <div class="tc-name" title="' + esc(f.name) + '">' + esc(f.name) + '</div>'
        + '    <div class="tc-meta">' + tags + '<span>' + esc(fmtSize(f.size)) + '</span></div>'
        + '    <div class="tc-from" title="' + esc(f.activityTitle) + '">' + esc(f.activityTitle) + '</div>'
        + '  </div>'
        + '  <div class="tc-side">'
        + '    <span class="tc-st' + stCls + '">' + st + '</span>'
        + '    <button class="tc-one" data-tc-get="' + f.index + '">下载</button>'
        + '  </div>'
        + '</div>';
    }).join('');
  }

  // ==========================================================================
  // 6. 自动初始化
  // ==========================================================================
  async function maybeInit() {
    if (!isCoursewarePage()) return;
    const cid = currentCourseId();
    if (!cid) return;
    if (state.initKey === cid) return;
    if (Date.now() - state.failAt < 15000) return;

    state.initKey = cid;
    if (CFG.panel) ensurePanel();
    log('正在扫描课程 ' + cid + ' 的课件…');
    try {
      const files = await scan();
      renderPanel();
      log('扫描完成：' + files.length + ' 个附件');
      printList();
      if (CFG.autoDownload && files.length) {
        await sleep(CFG.autoDelay);
        await download('docs');
      }
    } catch (e) {
      state.initKey = null;
      state.failAt = Date.now();
      warn('扫描失败：' + (e.message || e));
    }
  }

  // ==========================================================================
  // 7. 控制台命令
  // ==========================================================================
  function help() {
    log([
      '一网畅学课件下载 v' + VERSION + '  命令表',
      '  TC.scan()        重新扫描当前课程课件',
      '  TC.list()        打印课件列表',
      '  TC.download()    下载未下载的文档类课件',
      '  TC.ppt()         只下载 ppt / pptx',
      '  TC.all()         下载全部附件（含 zip 等大文件）',
      '  TC.get(0)        只下载列表里第 0 个',
      '  TC.reset()       清空本课程的下载记录（之后可重新下载）',
      '  TC.raw()         打印接口原始返回，排查问题用',
      '  TC.panel()       显示右下角面板',
      '  TC.help()        显示本帮助',
      '',
      '配置：TC.cfg.autoDownload / TC.cfg.documentsOnly / TC.cfg.delay / TC.cfg.autoDelay',
      '当前列表在 TC.files，当前课程号在 TC.courseId。',
    ].join('\n'));
  }

  async function raw() {
    const cid = currentCourseId();
    if (!cid) throw new Error('当前不在课程页面');
    const acts = await api('/api/course/' + cid + '/courseware-activities');
    const details = [];
    for (const a of (Array.isArray(acts) ? acts : [])) {
      if (!a || a.type !== 'material') continue;
      try {
        details.push(await api('/api/activities/' + a.id));
      } catch (e) {
        details.push({ id: a.id, error: String(e.message || e) });
      }
      await sleep(100);
    }
    console.log('[一网畅学课件] 原始列表：', acts);
    console.log('[一网畅学课件] 原始详情：', details);
    return { activities: acts, details };
  }

  window.TC = {
    version: VERSION,
    cfg: CFG,
    get files() { return state.files; },
    get courseId() { return state.courseId || currentCourseId(); },
    scan: async () => {
      const files = await scan();
      renderPanel();
      printList();
      return files;
    },
    list: () => {
      if (!state.loaded || state.courseId !== currentCourseId()) return window.TC.scan();
      printList();
      return state.files;
    },
    download: () => download('docs'),
    docs: () => download('docs'),
    ppt: () => download('ppt'),
    all: () => download('all'),
    get: getOne,
    reset: resetDone,
    panel: ensurePanel,
    raw,
    help,
  };
  window.__TC_DL__ = window.TC;

  setTimeout(maybeInit, 200);
  setInterval(maybeInit, 1500);
})();
