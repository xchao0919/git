// ==UserScript==
// @name         学习通课件选择下载
// @namespace    cxdl.local
// @version      1.1.0
// @description  扫描课件并由用户勾选后下载；不会自动下载
// @author       local
// @license      MIT
// @match        *://*.chaoxing.com/*
// @grant        none
// @run-at       document-idle
// @noframes
// ==/UserScript==

/* 学习通课件选择下载 v1.1.0：默认只扫描，仅下载用户勾选且允许保存的附件。 */

(() => {
  'use strict';

  // 防止重复注入（有些页面会二次加载）
  if (window.__CXDL_LOADED__) return;
  window.__CXDL_LOADED__ = true;

  // ==========================================================================
  // 0. 配置
  // ==========================================================================
  const CFG = {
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
  const falseFlag = v => v === false || v === 0 || /^(?:false|0|no)$/i.test(String(v));
  const trueFlag = v => v === true || v === 1 || /^(?:true|1|yes)$/i.test(String(v));
  function restricted(obj, depth=0) {
    if (!obj || typeof obj !== 'object' || depth>7) return false;
    for (const [name,value] of Object.entries(obj)) {
      const key=name.replace(/[_-]/g,'').toLowerCase();
      if (value!=null && (['allowdownload','candownload','downloadable','downloadallowed','permitdownload'].includes(key)&&falseFlag(value) ||
          ['nodownload','forbiddownload','downloadforbidden','downloadrestricted','previewonly','onlypreview'].includes(key)&&trueFlag(value))) return true;
      if (value && typeof value==='object' && restricted(value,depth+1)) return true;
    }
    return false;
  }
  function domRestricted(el) {
    return ['data-allow-download','data-candownload','data-can-download','data-downloadable'].some(k=>el.hasAttribute(k)&&falseFlag(el.getAttribute(k))) ||
      ['data-no-download','data-preview-only','data-download-restricted'].some(k=>el.hasAttribute(k)&&trueFlag(el.getAttribute(k)));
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
          restricted: restricted(item) || restricted(p),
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
          (String(a.href || '').match(/objectid=([a-f0-9]{32})/i) || [])[1]?.toLowerCase();
        if (!oid) continue;
        out.push({
          objectid: oid,
          name: (a.innerText || a.textContent || a.title || '').trim().slice(0, 100),
          from: 'dom',
          restricted: domRestricted(a),
        });
      }
      for (const f of doc.querySelectorAll('iframe[src*="objectid"]')) {
        const oid = (f.src.match(/objectid=([a-f0-9]{32})/i) || [])[1];
        if (oid) out.push({ objectid: oid.toLowerCase(), name: '', from: 'iframe', restricted: domRestricted(f) });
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
        map.set(f.objectid, { ...prev, ...f, restricted: !!(f.restricted || prev?.restricted), name: f.name || (prev && prev.name) || '' });
      } else if (f.restricted) {
        prev.restricted = true;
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
        if (restricted(json)) return json;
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
    if (file.restricted || file.from==='regex') throw new Error('权限限制或来源未确认');
    const json = await fetchStatus(file.objectid);
    if (restricted(json)) { file.restricted=true; throw new Error('平台限制下载（仅预览）'); }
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

    if (!current()) return false;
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
      // No fallback download from a preview or inaccessible link.
      return false;
    }
  }

  // Shared explicit selection UI: no saved selections and no implicit downloads.
  function makeSelection(key, eligible) {
    const chosen = new Set();
    return {
      reset() { chosen.clear(); },
      has(f) { return chosen.has(key(f)); },
      toggle(f, value) {
        if (!f || !eligible(f)) return;
        if (value) chosen.add(key(f)); else chosen.delete(key(f));
      },
      select(rows, indexes) {
        chosen.clear();
        for (const i of indexes) if (Number.isInteger(i) && i >= 0 && i < rows.length) this.toggle(rows[i], true);
      },
      all(rows, filter = () => true) {
        chosen.clear();
        for (const f of rows) if (filter(f)) this.toggle(f, true);
      },
      invert(rows) { for (const f of rows) if (eligible(f)) this.toggle(f, !this.has(f)); },
      todo(rows) { return rows.filter(f => eligible(f) && this.has(f)); },
    };
  }
  function makePicker(o) {
    const selection = makeSelection(o.key, o.eligible);
    let host, root, panel, list, tip, bulk, count, selectAllButton, clearButton, invertButton, docsButton, scanButton, resetButton;
    const canChange = () => !o.busy() && o.current();
    function change(fn) { if (canChange()) { fn(); render(); } }
    function node(tag, text, cls) {
      const el = document.createElement(tag);
      if (text !== undefined) el.textContent = text;
      if (cls) el.className = cls;
      return el;
    }
    function btn(label, click) { const b = node('button', label); b.type = 'button'; b.onclick = click; return b; }
    function mount() {
      if (host && document.documentElement.contains(host)) return;
      host = node('div'); host.id = o.id;
      root = host.attachShadow({mode:'open'});
      const style = node('style', `
        :host{all:initial;position:fixed;right:16px;bottom:16px;z-index:2147483647;font:13px/1.5 sans-serif;color:#24292f}
        *{box-sizing:border-box} button{font:inherit;padding:5px 8px;border:1px solid #cbd5e1;border-radius:6px;background:#fff;color:#24292f;cursor:pointer}
        button:disabled,input:disabled{opacity:.45;cursor:not-allowed}.pill,.primary{background:#0969da;color:#fff;border-color:#0969da}
        .panel{width:390px;max-width:calc(100vw - 32px);max-height:75vh;background:#fff;border:1px solid #cbd5e1;border-radius:12px;box-shadow:0 8px 28px #0003;display:flex;flex-direction:column}
        .panel[hidden]{display:none}.heading,.toolbar{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:10px;border-bottom:1px solid #e5e7eb}.heading b{flex:1}
        .tip{padding:8px 10px;color:#475569}.list{overflow:auto;min-height:48px;max-height:44vh}
        .row{display:flex;align-items:flex-start;gap:7px;padding:9px 10px;border-bottom:1px solid #eee}
        .details{flex:1;min-width:0;word-break:break-word}.sub{display:block;color:#64748b;font-size:11px}
        .footer{display:flex;align-items:center;gap:8px;padding:10px;border-top:1px solid #e5e7eb}.footer .primary{flex:1}
      `);
      const pill = btn('课件选择（0）', () => { panel.hidden = !panel.hidden; }); pill.className='pill'; count=pill;
      panel=node('section',undefined,'panel'); panel.hidden=true;
      const heading=node('div',undefined,'heading'); heading.append(node('b',o.title),btn('关闭',()=>{panel.hidden=true;}));
      tip=node('div','','tip');
      const toolbar=node('div',undefined,'toolbar');
      selectAllButton=btn('全选',()=>change(()=>selection.all(o.files())));
      clearButton=btn('取消全选',()=>change(()=>selection.reset()));
      invertButton=btn('反选',()=>change(()=>selection.invert(o.files())));
      scanButton=btn('重新扫描',()=>o.scan());
      resetButton=btn('清空下载记录',()=>o.reset());
      toolbar.append(selectAllButton,clearButton,invertButton);
      if(o.docs){docsButton=btn('选文档',()=>change(()=>selection.all(o.files(),o.docs)));toolbar.append(docsButton);}
      toolbar.append(scanButton);
      list=node('div',undefined,'list');
      const footer=node('div',undefined,'footer');bulk=btn('下载所选（0）',()=>o.download(selection.todo(o.files())));bulk.className='primary';
      footer.append(resetButton,bulk);
      panel.append(heading,tip,toolbar,list,footer);root.append(style,pill,panel);
      document.documentElement.appendChild(host);
    }
    function render() {
      mount();
      const rows=o.files(), active=canChange(), n=active?selection.todo(rows).length:0;
      count.textContent='课件选择（'+rows.length+'）';
      tip.textContent='共 '+rows.length+' 个附件，已选 '+n+' 个。仅勾选并点击后才下载；仅预览/未确认权限不可选。';
      bulk.textContent=o.busy()?'处理中…':'下载所选（'+n+'）';bulk.disabled=!active||!n;
      scanButton.disabled=o.busy();resetButton.disabled=!active;
      for(const el of [selectAllButton,clearButton,invertButton,docsButton].filter(Boolean))el.disabled=!active;
      const oldTop=list.scrollTop;
      list.replaceChildren();
      if(!rows.length)list.append(node('div','尚无附件，请扫描当前页面。','tip'));
      for(const f of rows){
        const row=node('div',undefined,'row');
        const checkbox=node('input');checkbox.type='checkbox';checkbox.checked=o.eligible(f)&&selection.has(f);
        checkbox.disabled=!active||!o.eligible(f);checkbox.setAttribute('aria-label','选择 '+f.name);
        checkbox.onchange=()=>change(()=>selection.toggle(f,checkbox.checked));
        const details=node('label',f.name,'details');details.title=f.name;details.onclick=()=>{if(!checkbox.disabled)checkbox.click();};
        details.append(node('span',o.status(f),'sub'));
        const single=btn('下载',()=>o.download([f]));single.disabled=checkbox.disabled;
        row.append(checkbox,details,single);list.append(row);
      }
      list.scrollTop=oldTop;
    }
    return {render,open(){render();panel.hidden=false;},reset(){selection.reset();},selected(){return selection.todo(o.files());},
      select(...indexes){change(()=>selection.select(o.files(),indexes));},all(filter){change(()=>selection.all(o.files(),filter));},
      clear(){change(()=>selection.reset());},invert(){change(()=>selection.invert(o.files()));}};
  }
  let files=[],page=null,scanning=false,busy=false;
  const eligible=f=>!!f&&!f.restricted&&f.from!=='regex'&&!f.submitted&&!isDone(f.objectid);
  const current=()=>page===location.href;
  const status=f=>f.restricted?'仅预览/权限限制':f.from==='regex'?'来源未确认':(f.submitted||isDone(f.objectid))?'已下载':f.progress||'待选择';
  const picker=makePicker({id:'cxdl-host',title:'学习通课件选择',key:f=>f.objectid,eligible,status,files:()=>files,
    busy:()=>scanning||busy,current,scan:()=>refresh(),reset:()=>reset(),download:todo=>download(todo)});
  async function waitForFiles() {
    const start=Date.now(), deadline=start+CFG.waitSec*1000;
    while(Date.now()<deadline){
      if(fromAttachments().length) return scan();
      if(Date.now()-start>8000){const rows=scan();if(rows.length)return rows;}
      await sleep(800);
    }
    return scan();
  }
  async function refresh() {
    if(scanning||busy) return files;
    const url=location.href; scanning=true;page=null;files=[];picker.reset();picker.render();
    try{
      const rows=await waitForFiles();
      if(location.href!==url)return [];
      files=rows;page=url;log('扫描完成：'+files.length+' 个课件；请自行勾选。');
      return files;
    }finally{
      scanning=false;picker.render();
      if(location.href!==url) refresh();
    }
  }
  async function download(todo=picker.selected()) {
    if(busy||scanning||!current())return warn('请先扫描当前页面。');
    const selected=todo.filter(f=>files.includes(f)&&eligible(f));
    if(!selected.length)return log('未选择可下载课件。');
    const url=page;busy=true;picker.render();
    let ok=0;
    try{
      for(const f of selected){
        if(location.href!==url) break;
        try{if(await downloadOne(f,s=>{f.progress=s;picker.render();})){f.submitted=true;ok++;}}
        catch(e){f.progress='失败';warn(f.name+'：'+e.message);}
        await sleep(CFG.delay);
      }
    }finally{
      busy=false;picker.render();
      if(location.href!==url)refresh();
    }
    log('完成：'+ok+'/'+selected.length+' 个文件。');
  }
  function reset(){if(busy||scanning||!current())return;saveDone({});for(const f of files){f.submitted=false;delete f.progress;}picker.reset();picker.render();}
  window.CX={
    cfg:CFG,files:()=>files.slice(),scan:refresh,
    list(){console.table(files.map(f=>({'#':f.index,文件名:f.name,状态:status(f)})));return files.slice();},
    select:(...indexes)=>picker.select(...indexes),selectAll:()=>picker.all(),all:()=>picker.all(),
    clear:()=>picker.clear(),invert:()=>picker.invert(),download:()=>download(),
    get(i){const f=files[Number(i)];return f?download([f]):warn('序号无效，请先扫描。');},
    reset,panel:()=>picker.open(),
    help(){log('CX.scan() / CX.list() / CX.select(0,2) / CX.selectAll() / CX.clear() / CX.invert() / CX.download() / CX.get(0) / CX.reset() / CX.panel()');}
  };
  refresh();
  let lastUrl=location.href;
  setInterval(()=>{if(location.href!==lastUrl){lastUrl=location.href;picker.reset();picker.render();if(!busy&&!scanning)refresh();}},1500);
})();
