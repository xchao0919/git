// ==UserScript==
// @name         学习通课件自动下载
// @namespace    cxdl.local
// @version      1.0.1
// @description  自动识别学习通章节页的课件附件，下载老师上传的原始 pptx/pdf/docx；已下过的自动跳过，不重复下载
// @author       local
// @license      MIT
// @match        *://*.chaoxing.com/*
// @grant        none
// @run-at       document-idle
// @noframes
// ==/UserScript==

/* ============================================================================
 * 学习通 / 超星 课件自动下载（油猴脚本版）
 * ----------------------------------------------------------------------------
 * 装好之后正常翻章节就行：脚本在每个页面自动扫描附件，下载没下过的原始文件。
 * 右下角会出现一个小胶囊，点开能看到本页所有课件和状态。
 *
 * 控制台命令（F12 → Console，输入 CX 开头）：
 *   CX.scan()      重新扫描本页
 *   CX.download()  下载本页未下载的课件
 *   CX.pdf()       PPT 被锁死时的兜底：幻灯片图片合成 PDF
 *   CX.list()      打印已下载记录
 *   CX.reset()     清空"已下载"记录（之后会重新下载）
 *   CX.cfg         查看/修改配置
 * ========================================================================== */

(() => {
  'use strict';

  // 防止重复注入（有些页面会二次加载）
  if (window.__CXDL_LOADED__) return;
  window.__CXDL_LOADED__ = true;

  // ==========================================================================
  // 0. 配置
  // ==========================================================================
  const CFG = {
    autoDownload: true,   // 打开页面就自动下载本页未下过的课件
    chapterPrefix: true,  // 文件名前加章节名，方便整理
    delay: 900,           // 每个文件间隔（毫秒）
    waitSec: 25,          // 等待课件 iframe 加载的最长秒数
  };

  const K_DONE = 'cxdl_done_v1'; // 已下载记录 { objectid: {name, ts} }

  // ==========================================================================
  // 1. 小工具
  // ==========================================================================
  const TAG = '%c[课件]';
  const CSS = 'color:#0969da;font-weight:bold';
  const log = (...a) => console.log(TAG, CSS, ...a);
  const warn = (...a) => console.warn(TAG, ...a);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const safeName = (s) =>
    String(s || '')
      .replace(/[\\/:*?"<>|\r\n\t]/g, '_')
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, 110) || '课件';

  function absUrl(u) {
    if (!u || typeof u !== 'string') return '';
    let s = u.trim().replace(/\\\//g, '/');
    if (s.startsWith('//')) s = 'https:' + s;
    else if (/^http:\/\//i.test(s)) s = s.replace(/^http:/i, 'https:');
    else if (s.startsWith('/')) s = location.origin + s;
    return s;
  }

  function collectUrls(obj) {
    const out = [];
    const seen = new Set();
    (function walk(v, key, depth) {
      if (depth > 6) return;
      if (typeof v === 'string') {
        if (!/^(https?:)?\/\/|^\/[a-z]/i.test(v)) return;
        const u = absUrl(v);
        if (!u || seen.has(u + key)) return;
        seen.add(u + key);
        out.push({ key: String(key || '').toLowerCase(), url: u });
      } else if (v && typeof v === 'object') {
        for (const k in v) walk(v[k], k, depth + 1);
      }
    })(obj, '', 0);
    return out;
  }

  function pickBest(cands, filename) {
    if (!cands.length) return null;
    const wantExt = (String(filename).match(/\.([a-z0-9]{2,5})$/i) || [])[1];
    const want = wantExt ? wantExt.toLowerCase() : '';
    const score = (c) => {
      const u = c.url.toLowerCase();
      let s = 0;
      if (want && u.includes('.' + want)) s += 100;
      if (/\.(pptx|ppt|docx|doc|xlsx|xls|zip|rar|7z)$/.test(u)) s += 60;
      if (/\.pdf($|\?)/.test(u)) s += 25;
      if (c.key === 'download') s += 45;
      if (c.key === 'downpath') s += 40;
      if (c.key === 'pdf') s += 8;
      if (c.key === 'http') s += 5;
      if (/star3\/origin/i.test(u)) s += 12;
      if (/\.(png|jpe?g|gif|webp)($|\?)/.test(u)) s -= 80;
      return s;
    };
    return cands.slice().sort((a, b) => score(b) - score(a))[0];
  }

  function saveBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.style.display = 'none';
    (document.body || document.documentElement).appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }

  // ==========================================================================
  // 2. 已下载记录（避免每次刷新重复下载）
  // ==========================================================================
  function loadDone() {
    try {
      return JSON.parse(localStorage.getItem(K_DONE) || '{}');
    } catch (e) {
      return {};
    }
  }
  function saveDone(obj) {
    try {
      // 只保留最近 2000 条，防止无限增长
      const keys = Object.keys(obj);
      if (keys.length > 2000) {
        keys.sort((a, b) => (obj[a].ts || 0) - (obj[b].ts || 0));
        for (const k of keys.slice(0, keys.length - 2000)) delete obj[k];
      }
      localStorage.setItem(K_DONE, JSON.stringify(obj));
    } catch (e) {
      /* 隐私模式下可能写不了，忽略 */
    }
  }
  function isDone(oid) {
    return !!loadDone()[oid];
  }
  function markDone(oid, name) {
    const d = loadDone();
    d[oid] = { name, ts: Date.now() };
    saveDone(d);
  }

  // ==========================================================================
  // 3. 找课件
  // ==========================================================================
  function collectWindows(root) {
    const list = [];
    const seen = new Set();
    const queue = [root];
    while (queue.length) {
      const w = queue.shift();
      if (!w || seen.has(w)) continue;
      seen.add(w);
      list.push(w);
      let n = 0;
      try {
        n = w.frames.length;
      } catch (e) {
        continue;
      }
      for (let i = 0; i < n; i++) {
        try {
          queue.push(w.frames[i]);
        } catch (e) {
          /* 跨域 */
        }
      }
    }
    return list;
  }

  function fromAttachments() {
    const out = [];
    for (const w of collectWindows(window)) {
      let arr;
      try {
        arr = w.attachments;
      } catch (e) {
        continue;
      }
      if (!Array.isArray(arr)) continue;
      for (const item of arr) {
        const p = (item && item.property) || item;
        if (!p) continue;
        const oid = p.objectid || p.objectId || p.objectID;
        if (!oid) continue;
        out.push({
          objectid: String(oid).toLowerCase(),
          name: p.name || p.filename || p.title || '',
          from: 'attachments',
        });
      }
    }
    return out;
  }

  function fromDom() {
    const out = [];
    for (const w of collectWindows(window)) {
      let doc;
      try {
        doc = w.document;
      } catch (e) {
        continue;
      }
      if (!doc) continue;
      for (const a of doc.querySelectorAll('a[href*="objectid"], a[data-objectid], [data-objectid]')) {
        const oid =
          (a.getAttribute('data-objectid') || '').toLowerCase() ||
          (a.href.match(/objectid=([a-f0-9]{32})/i) || [])[1]?.toLowerCase();
        if (!oid) continue;
        out.push({
          objectid: oid,
          name: (a.innerText || a.textContent || a.title || '').trim().slice(0, 100),
          from: 'dom',
        });
      }
      for (const f of doc.querySelectorAll('iframe[src*="objectid"]')) {
        const oid = (f.src.match(/objectid=([a-f0-9]{32})/i) || [])[1];
        if (oid) out.push({ objectid: oid.toLowerCase(), name: '', from: 'iframe' });
      }
    }
    try {
      const html = document.documentElement.outerHTML;
      for (const m of html.matchAll(/objectid.{0,4}?([a-f0-9]{32})/gi)) {
        out.push({ objectid: m[1].toLowerCase(), name: '', from: 'regex' });
      }
    } catch (e) {
      /* ignore */
    }
    return out;
  }

  function dedupe(list) {
    const map = new Map();
    for (const f of list) {
      const prev = map.get(f.objectid);
      if (!prev || (!prev.name && f.name)) {
        map.set(f.objectid, { ...prev, ...f, name: f.name || (prev && prev.name) || '' });
      }
    }
    return [...map.values()];
  }

  function finalize(list) {
    const files = dedupe(list);
    files.forEach((f, i) => {
      f.index = i;
      if (!f.name) f.name = '课件_' + f.objectid.slice(0, 8);
    });
    return files;
  }

  function scan() {
    const attach = fromAttachments();
    const dom = fromDom();
    const pool = attach.length ? [...attach, ...dom.filter((f) => f.from !== 'regex')] : [...attach, ...dom];
    return finalize(pool);
  }

  // ==========================================================================
  // 4. 接口 -> 真实地址
  // ==========================================================================
  function getFid() {
    const m = document.cookie.match(/(?:^|;\s*)fid=([^;]+)/);
    return m ? m[1] : '';
  }

  async function fetchStatus(objectid) {
    const urls = [
      `/ananas/status/${objectid}?flag=normal&_dc=${Date.now()}`,
      `https://mooc1.chaoxing.com/ananas/status/${objectid}?k=${getFid()}&flag=normal&_dc=${Date.now()}`,
    ];
    let fallback = null;
    for (const u of urls) {
      try {
        const r = await fetch(u, { credentials: 'include' });
        if (!r.ok) continue;
        const text = await r.text();
        if (!text.trim()) continue;
        const json = JSON.parse(text);
        if (!json || !Object.keys(json).length) continue;
        const usable = collectUrls(json).some((c) => !/\/ananas\/status\//i.test(c.url));
        if (usable) return json;
        if (!fallback) fallback = json;
      } catch (e) {
        /* next */
      }
    }
    return fallback;
  }

  async function resolve(file) {
    const json = await fetchStatus(file.objectid);
    if (!json) throw new Error('接口无返回（可能需要重新登录）');
    const cands = collectUrls(json).filter((c) => !/\/ananas\/status\//i.test(c.url));
    const best = pickBest(cands, file.name);
    if (!best) throw new Error('没有可用文件地址');
    let name = file.name;
    if (!/\.[a-z0-9]{2,5}$/i.test(name)) {
      const ext = (best.url.match(/\.([a-z0-9]{2,5})(?:\?|$)/i) || [])[1];
      if (ext) name = name + '.' + ext;
    }
    return { ...file, name, url: best.url, key: best.key };
  }

  function chapterTitle() {
    const sel = ['#chapterName', '.chapterName', '.currentChapter', '.posCatalog_name', 'h1'];
    for (const s of sel) {
      const el = document.querySelector(s);
      const t = el && (el.getAttribute('title') || el.textContent || '').trim();
      if (t) return safeName(t).slice(0, 40);
    }
    return '';
  }

  // ==========================================================================
  // 5. 下载
  // ==========================================================================
  async function downloadOne(file, onStatus) {
    const set = (s) => onStatus && onStatus(s);
    set('解析中…');
    let info;
    try {
      info = await resolve(file);
    } catch (e) {
      set('失败');
      throw e;
    }

    const prefix = CFG.chapterPrefix && chapterTitle() ? chapterTitle() + '_' : '';
    const filename = safeName(prefix + info.name);

    try {
      set('下载中…');
      const r = await fetch(info.url, { credentials: 'omit' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const type = r.headers.get('content-type') || '';
      if (/text\/html/i.test(type)) throw new Error('返回网页而非文件（链接可能过期）');
      const blob = await r.blob();
      if (blob.size < 2048) throw new Error('文件只有 ' + blob.size + ' 字节');
      saveBlob(blob, filename);
      markDone(info.objectid, filename);
      set('✓');
      log(`✅ ${filename}  (${(blob.size / 1024 / 1024).toFixed(2)} MB)`);
      return true;
    } catch (e) {
      set('失败');
      warn(`⚠️ ${filename}：${e.message}`);
      if (info && info.url) window.open(info.url, '_blank');
      return false;
    }
  }

  // ==========================================================================
  // 6. 兜底：幻灯片图片 -> PDF
  // ==========================================================================
  function collectSlideImages() {
    const order = [];
    const best = new Map();
    const keyOf = (src) =>
      src
        .split('?')[0]
        .replace(/_\d+x\d+(?=\.)/i, '')
        .replace(/_(s|m|l|sm|thumb)(?=\.)/i, '')
        .toLowerCase();

    for (const w of collectWindows(window)) {
      let imgs;
      try {
        imgs = w.document.images;
      } catch (e) {
        continue;
      }
      if (!imgs) continue;
      for (const im of imgs) {
        const src = im.currentSrc || im.src || '';
        if (!src) continue;
        if (!/star3\/origin|ananas/i.test(src)) continue;
        if (!/\.(png|jpe?g|webp|gif)(\?|$)/i.test(src)) continue;
        const key = keyOf(src);
        const prev = best.get(key);
        if (!prev) {
          order.push(key);
          best.set(key, { url: src, w: im.naturalWidth || 0 });
        } else if ((im.naturalWidth || 0) > prev.w) {
          best.set(key, { url: src, w: im.naturalWidth || 0 });
        }
      }
    }
    return order.map((k) => best.get(k).url);
  }

  async function imageToJpeg(url, maxWidth = 2400) {
    const r = await fetch(url, { credentials: 'omit' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const blob = await r.blob();
    const objUrl = URL.createObjectURL(blob);
    const img = new Image();
    try {
      await new Promise((res, rej) => {
        img.onload = res;
        img.onerror = () => rej(new Error('图片解码失败'));
        img.src = objUrl;
      });
      const scale = Math.min(1, maxWidth / img.naturalWidth);
      const c = document.createElement('canvas');
      c.width = Math.round(img.naturalWidth * scale);
      c.height = Math.round(img.naturalHeight * scale);
      const ctx = c.getContext('2d');
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, 0, c.width, c.height);
      ctx.drawImage(img, 0, 0, c.width, c.height);
      const b64 = c.toDataURL('image/jpeg', 0.88).split(',')[1];
      const bin = atob(b64);
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      return { bytes, w: c.width, h: c.height };
    } finally {
      URL.revokeObjectURL(objUrl);
    }
  }

  function buildPdf(images) {
    const enc = new TextEncoder();
    const parts = [];
    let pos = 0;
    const put = (x) => {
      const b = typeof x === 'string' ? enc.encode(x) : x;
      parts.push(b);
      pos += b.length;
      return pos;
    };
    const offsets = {};

    put('%PDF-1.4\n');
    offsets[1] = pos;
    put('1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n');

    const n = images.length;
    const kids = images.map((_, i) => `${3 + i * 3} 0 R`).join(' ');
    offsets[2] = pos;
    put(`2 0 obj\n<< /Type /Pages /Kids [${kids}] /Count ${n} >>\nendobj\n`);

    images.forEach((im, i) => {
      const pageNo = 3 + i * 3;
      const contentNo = pageNo + 1;
      const imageNo = pageNo + 2;
      const PW = 960;
      const PH = Math.round((960 * im.h) / im.w);

      offsets[pageNo] = pos;
      put(
        `${pageNo} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${PW} ${PH}] ` +
          `/Resources << /XObject << /Im0 ${imageNo} 0 R >> >> /Contents ${contentNo} 0 R >>\nendobj\n`
      );

      const content = `q\n${PW} 0 0 ${PH} 0 0 cm\n/Im0 Do\nQ\n`;
      offsets[contentNo] = pos;
      put(`${contentNo} 0 obj\n<< /Length ${content.length} >>\nstream\n${content}endstream\nendobj\n`);

      offsets[imageNo] = pos;
      put(
        `${imageNo} 0 obj\n<< /Type /XObject /Subtype /Image /Width ${im.w} /Height ${im.h} ` +
          `/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${im.bytes.length} >>\nstream\n`
      );
      put(im.bytes);
      put('\nendstream\nendobj\n');
    });

    const xrefPos = pos;
    const total = 2 + n * 3 + 1;
    let xref = `xref\n0 ${total}\n0000000000 65535 f \n`;
    for (let i = 1; i <= 2 + n * 3; i++) {
      xref += String(offsets[i] || 0).padStart(10, '0') + ' 00000 n \n';
    }
    put(xref);
    put(`trailer\n<< /Size ${total} /Root 1 0 R >>\nstartxref\n${xrefPos}\n%%EOF\n`);

    return new Blob(parts, { type: 'application/pdf' });
  }

  async function slidesToPdf() {
    const urls = collectSlideImages();
    if (!urls.length) {
      warn('没找到幻灯片图片。先把 PPT 翻到最后一页让所有页都加载，再试一次。');
      return;
    }
    log(`找到 ${urls.length} 张图片，开始合成 PDF…`);
    const pages = [];
    for (let i = 0; i < urls.length; i++) {
      try {
        pages.push(await imageToJpeg(urls[i]));
        log(`  处理中 ${i + 1}/${urls.length}`);
      } catch (e) {
        warn(`  第 ${i + 1} 张跳过：${e.message}`);
      }
    }
    if (!pages.length) return warn('图片全部取不到（多为跨域限制）。');
    const name = safeName((chapterTitle() || '课件') + '.pdf');
    saveBlob(buildPdf(pages), name);
    log(`✅ 已生成 ${name}（${pages.length} 页）`);
  }

  // ==========================================================================
  // 7. 界面（用 Shadow DOM，避免和学习通自身样式打架）
  // ==========================================================================
  const UI = { host: null, root: null, rows: new Map(), files: [] };

  const UICSS = `
    :host { all: initial; }
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif; }
    .pill {
      position: fixed; right: 18px; bottom: 18px; z-index: 2147483646;
      display: flex; align-items: center; gap: 6px;
      padding: 8px 14px; border: none; border-radius: 999px; cursor: pointer;
      background: #0969da; color: #fff; font-size: 13px; font-weight: 600;
      box-shadow: 0 4px 14px rgba(9,105,218,.35);
    }
    .pill:hover { background: #0860ca; }
    .pill .n { background: rgba(255,255,255,.25); border-radius: 999px; padding: 1px 7px; font-size: 12px; }
    .panel {
      position: fixed; right: 18px; bottom: 18px; z-index: 2147483647;
      width: 330px; max-height: 62vh; display: flex; flex-direction: column;
      background: #fff; border: 1px solid #d0d7de; border-radius: 10px;
      box-shadow: 0 8px 28px rgba(0,0,0,.16); color: #24292f; font-size: 13px;
      overflow: hidden;
    }
    .hd { display: flex; justify-content: space-between; align-items: center;
          padding: 10px 12px; background: #f6f8fa; border-bottom: 1px solid #d0d7de; font-weight: 600; }
    .hd .x { cursor: pointer; color: #656d76; padding: 0 4px; font-weight: 400; font-size: 16px; line-height: 1; }
    .hd .x:hover { color: #24292f; }
    .tip { padding: 8px 12px; color: #656d76; font-size: 12px; background: #fbfcfd; border-bottom: 1px solid #eaeef2; }
    .list { overflow: auto; flex: 1; padding: 2px 0; }
    .row { display: flex; align-items: center; gap: 8px; padding: 7px 12px; border-bottom: 1px solid #f2f4f6; }
    .row:last-child { border-bottom: none; }
    .row .nm { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .row .st { flex: none; font-size: 11px; color: #656d76; min-width: 46px; text-align: right; }
    .row .st.ok { color: #1a7f37; }
    .row .st.err { color: #cf222e; }
    .row .st.skip { color: #8c959f; }
    .ft { display: flex; gap: 8px; padding: 10px 12px; border-top: 1px solid #d0d7de; background: #f6f8fa; }
    .ft button {
      flex: 1; padding: 6px 10px; border: 1px solid #d0d7de; border-radius: 6px;
      background: #fff; cursor: pointer; font-size: 12.5px; color: #24292f;
    }
    .ft button:hover:not(:disabled) { background: #eaeef2; }
    .ft button:disabled { opacity: .5; cursor: not-allowed; }
    .ft button.primary { background: #0969da; border-color: #0969da; color: #fff; }
    .ft button.primary:hover:not(:disabled) { background: #0860ca; }
    .hidden { display: none !important; }
  `;

  function mountUI(files, skipped) {
    if (!UI.host) {
      const host = document.createElement('div');
      host.id = 'cxdl-host';
      const root = host.attachShadow({ mode: 'open' });
      root.innerHTML =
        `<style>${UICSS}</style>` +
        `<button class="pill">课件下载 <span class="n">0</span></button>` +
        `<div class="panel hidden">` +
        `  <div class="hd"><span>本页课件</span><span class="x">×</span></div>` +
        `  <div class="tip"></div>` +
        `  <div class="list"></div>` +
        `  <div class="ft">` +
        `    <button class="dl primary">下载新增</button>` +
        `    <button class="re">重新扫描</button>` +
        `  </div>` +
        `</div>`;
      document.documentElement.appendChild(host);

      UI.host = host;
      UI.root = root;
      root.querySelector('.pill').onclick = () => root.querySelector('.panel').classList.toggle('hidden');
      root.querySelector('.x').onclick = () => root.querySelector('.panel').classList.add('hidden');
      root.querySelector('.re').onclick = () => run(true);
      root.querySelector('.dl').onclick = () => downloadAll(root.querySelector('.dl'));
    }

    const { root } = UI;
    root.querySelector('.pill .n').textContent = String(files.length);
    const tip = root.querySelector('.tip');
    tip.textContent = skipped
      ? `共 ${files.length} 个，其中 ${skipped} 个之前已下载过`
      : `共 ${files.length} 个课件`;

    const list = root.querySelector('.list');
    list.innerHTML = '';
    UI.rows.clear();
    for (const f of files) {
      const row = document.createElement('div');
      row.className = 'row';
      const nm = document.createElement('span');
      nm.className = 'nm';
      nm.textContent = f.name;
      nm.title = f.name;
      const st = document.createElement('span');
      st.className = 'st';
      if (isDone(f.objectid)) {
        st.textContent = '已下过';
        st.classList.add('skip');
        f._skip = true;
      } else {
        st.textContent = '待下载';
      }
      row.append(nm, st);
      list.appendChild(row);
      UI.rows.set(f.objectid, st);
    }
  }

  function setStatus(oid, text, cls) {
    const el = UI.rows.get(oid);
    if (!el) return;
    el.textContent = text;
    el.className = 'st' + (cls ? ' ' + cls : '');
  }

  // ==========================================================================
  // 8. 主流程
  // ==========================================================================
  async function downloadAll(btn) {
    const todo = UI.files.filter((f) => !isDone(f.objectid));
    if (!todo.length) {
      log('本页课件都已经下载过了。想重新下请先执行 CX.reset()。');
      return;
    }
    if (btn) {
      btn.disabled = true;
      btn.textContent = '下载中…';
    }
    let ok = 0;
    for (const f of todo) {
      try {
        if (await downloadOne(f, (s) => setStatus(f.objectid, s, s === '✓' ? 'ok' : s === '失败' ? 'err' : ''))) ok++;
      } catch (e) {
        setStatus(f.objectid, '失败', 'err');
      }
      await sleep(CFG.delay);
    }
    if (btn) {
      btn.disabled = false;
      btn.textContent = `下载新增（${ok}/${todo.length}）`;
    }
    log(`完成：成功 ${ok}/${todo.length}`);
  }

  /** 等课件的 iframe 把 attachments 铺好，再扫描 */
  async function waitForFiles() {
    const deadline = Date.now() + CFG.waitSec * 1000;
    const domAfter = Date.now() + 8000; // 前 8 秒只等 attachments，避免整页正则扫到无关 id
    while (Date.now() < deadline) {
      const attach = fromAttachments();
      if (attach.length) return finalize(attach);
      if (Date.now() > domAfter) {
        const files = scan();
        if (files.length) return files;
      }
      await sleep(800);
    }
    return scan();
  }

  let running = false;
  async function run(manual) {
    if (running) return;
    running = true;
    try {
      const files = await waitForFiles();
      if (!files.length) {
        if (manual) {
          log('本页没找到课件。若这页确实有 PPT，试试 CX.pdf() 用图片兜底，或 CX.raw() 看接口返回。');
        }
        return;
      }
      UI.files = files;
      const skipped = files.filter((f) => isDone(f.objectid)).length;
      mountUI(files, skipped);
      log(`本页 ${files.length} 个课件${skipped ? `，${skipped} 个已下载过` : ''}。`);

      if (CFG.autoDownload && !manual) {
        const fresh = files.filter((f) => !isDone(f.objectid));
        // 只有整页正则猜出来的结果最不可靠，这种不自动下，交给用户确认
        const onlyGuess = files.every((f) => f.from === 'regex');
        if (onlyGuess) {
          log('只靠页面正则猜到了 objectid，已列在面板里但没有自动下载。确认无误后点"下载新增"或执行 CX.download()。');
        } else if (fresh.length) {
          await sleep(1200);
          downloadAll(UI.root.querySelector('.dl'));
        }
      }
    } finally {
      running = false;
    }
  }

  // ==========================================================================
  // 9. 对外命令
  // ==========================================================================
  window.CX = {
    cfg: CFG,
    files: () => UI.files,

    async scan(manual = true) {
      const files = await waitForFiles();
      if (!files.length) return warn('没找到课件。');
      UI.files = files;
      mountUI(files, files.filter((f) => isDone(f.objectid)).length);
      console.table(files.map((f) => ({ '#': f.index, 文件名: f.name, objectid: f.objectid, 来源: f.from })));
      return files;
    },

    download() {
      return downloadAll(UI.root && UI.root.querySelector('.dl'));
    },

    /** 只解析某个课件的直链，不下载（排查用） */
    async url(i = 0) {
      const f = UI.files[i] || (await waitForFiles())[i];
      if (!f) return warn('序号无效。');
      try {
        const info = await resolve(f);
        log(`${info.name}\n  → ${info.url}\n  （字段 ${info.key}）`);
        return info.url;
      } catch (e) {
        warn('解析失败：' + e.message);
      }
    },

    /** 打印接口原始返回 */
    async raw(i = 0) {
      const f = UI.files[i] || (await waitForFiles())[i];
      if (!f) return warn('序号无效。');
      const json = await fetchStatus(f.objectid);
      log('objectid =', f.objectid);
      console.log(json);
      return json;
    },

    urls: () => console.table(collectSlideImages().map((u, i) => ({ '#': i, url: u }))),

    pdf: slidesToPdf,

    /** 查看已下载记录 */
    list() {
      const d = loadDone();
      const rows = Object.entries(d).map(([oid, v]) => ({
        文件名: v.name,
        objectid: oid,
        时间: new Date(v.ts).toLocaleString(),
      }));
      if (!rows.length) return log('还没有下载记录。');
      console.table(rows);
      return rows;
    },

    /** 清空已下载记录，之后同一批课件会重新下载 */
    reset() {
      saveDone({});
      log('已清空下载记录。刷新页面后会把本页课件重新下载一遍。');
    },

    /** 打开面板 */
    panel() {
      if (!UI.root) return warn('本页还没扫到课件。');
      UI.root.querySelector('.panel').classList.remove('hidden');
    },
  };

  // ==========================================================================
  // 10. 启动
  // ==========================================================================
  run(false);

  // 学习通切章节有时不刷新页面，这里监听地址变化后重扫
  let lastUrl = location.href;
  setInterval(() => {
    if (location.href !== lastUrl) {
      lastUrl = location.href;
      UI.files = [];
      run(false);
    }
  }, 1500);
})();
