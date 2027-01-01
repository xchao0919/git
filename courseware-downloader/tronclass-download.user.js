// ==UserScript==
// @name         一网畅学课件选择下载（上理工 1906）
// @namespace    tc-dl.local
// @version      1.1.0
// @description  仅扫描课件，用户勾选后下载允许保存的附件；不自动下载
// @author       local
// @license      MIT
// @match        https://1906.usst.edu.cn/*
// @match        http://1906.usst.edu.cn/*
// @grant        none
// @run-at       document-idle
// @noframes
// ==/UserScript==
/* 一网畅学课件选择下载 v1.1.0：仅扫描，勾选后下载明确允许保存的附件。 */
(() => {
  'use strict';

  if (window.__TC_DL__) {
    console.warn('[一网畅学课件] 已经加载过了；要重新加载请刷新页面。');
    return;
  }

  const VERSION = '1.1.0';

  // ==========================================================================
  // 0. 配置
  // ==========================================================================
  const CFG = {
    delay: 1600,           // 两个文件之间的间隔（毫秒）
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
    scanning:false,
    downloading: new Set(),
    panelHost: null,
    shadow: null,
    initKey: null,
    failAt: 0,
  };

  let doneMap = {};
  const permitted=x=>x===true||x===1||/^(?:true|1)$/i.test(String(x));
  const denied=x=>x===false||x===0||/^(?:false|0|no)$/i.test(String(x));
  function downloadForbidden(obj){
    if(!obj||typeof obj!=='object')return false;
    return Object.entries(obj).some(([name,v])=>{
      const key=name.replace(/[_-]/g,'').toLowerCase();
      return v!=null && (['allowdownload','candownload','downloadable','downloadallowed','permitdownload'].includes(key)&&denied(v) ||
        ['nodownload','forbiddownload','downloadforbidden','downloadrestricted','previewonly','onlypreview'].includes(key)&&permitted(v));
    });
  }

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
        const allowed=permitted(u.allow_download)&&![u,a,detail].some(downloadForbidden);
        if (seen.has(id)) {
          if(!allowed)files.find(f=>String(f.uploadId)===id).allowDownload=false;
          continue;
        }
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
          allowDownload: allowed,
          isDoc: EXT_DOC.test(name) || u.type === 'document',
          isPpt: EXT_PPT.test(name),
          isArchive: EXT_ARCHIVE.test(name),
        });
      }
      if (i < materials.length - 1) await sleep(120);
    }

    if (cid!==currentCourseId()||!isCoursewarePage()) return [];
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
    if (!current() || !state.files.includes(file) || !eligible(file)) return false;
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

    doneMap[file.uploadId] = { name: file.name, ts: Date.now() };
    saveDone();picker.render();
    setTimeout(() => { state.downloading.delete(file.uploadId);picker.render(); }, 2500);

    // 给它足够时间开始下载，然后清理 iframe（不影响已经开始的下载）
    setTimeout(() => {
      try { frame.remove(); } catch (e) { /* ignore */ }
    }, 30000);

    return true;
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
  const current=()=>state.loaded && isCoursewarePage() && state.courseId===currentCourseId();
  const eligible=f=>!!f&&f.allowDownload===true&&!doneMap[f.uploadId]&&!state.downloading.has(f.uploadId);
  const status=f=>!f.allowDownload?'仅预览/未授权':state.downloading.has(f.uploadId)?'提交中…':doneMap[f.uploadId]?'已提交':'待选择';
  const picker=makePicker({id:'tc-dl-panel-host',title:'一网畅学课件选择',key:f=>String(f.uploadId),eligible,
    status:f=>status(f)+' · '+fmtSize(f.size)+(f.activityTitle?' · '+f.activityTitle:''),files:()=>state.files,docs:f=>f.isDoc,
    busy:()=>state.scanning||state.busy,current,scan:()=>refresh(),reset:()=>resetDone(),download:todo=>download(todo)});
  async function refresh(){
    if(state.busy||state.scanning)return state.files;
    if(!isCoursewarePage()){picker.reset();state.loaded=false;state.files=[];picker.render();return [];}
    const cid=currentCourseId();state.scanning=true;state.loaded=false;state.files=[];picker.reset();picker.render();
    try{
      const rows=await scan();log('扫描完成：'+rows.length+' 个附件；请自行勾选。');return rows;
    }catch(e){warn('扫描失败：'+e.message);return [];}
    finally{state.scanning=false;picker.render();if(currentCourseId()!==cid)maybeInit();}
  }
  async function download(todo=picker.selected()){
    if(state.busy||state.scanning||!current())return warn('请先扫描当前课程。');
    const selected=todo.filter(f=>state.files.includes(f)&&eligible(f));
    if(!selected.length)return log('未选择可下载课件。');
    const cid=state.courseId;state.busy=true;picker.render();
    let sent=0;
    try{
      for(const f of selected){
        if(cid!==currentCourseId()||!isCoursewarePage())break;
        if(trigger(f))sent++;
        await sleep(CFG.delay);
      }
    }finally{state.busy=false;picker.render();if(!current())maybeInit();}
    log('已提交 '+sent+' 个下载请求，请在浏览器下载栏查看。');
  }
  function getOne(i){const f=state.files[Number(i)];return f?download([f]):warn('序号无效，请先扫描。');}
  function resetDone(){if(state.busy||state.scanning||!current())return;doneMap={};try{localStorage.removeItem(doneKey());}catch(e){} picker.reset();picker.render();}
  function printList(){console.table(state.files.map(f=>({'#':f.index,课件:f.name,大小:fmtSize(f.size),状态:status(f)})));return state.files.slice();}
  function maybeInit(){
    if(!isCoursewarePage()){if(state.initKey!==null){state.initKey=null;state.loaded=false;state.files=[];picker.reset();picker.render();}return;}
    if(state.scanning||state.busy)return;
    const cid=currentCourseId();
    if(state.initKey!==cid){state.initKey=cid;refresh();}
  }
  window.TC={version:VERSION,cfg:CFG,get files(){return state.files.slice();},get courseId(){return state.courseId;},
    scan:refresh,list:printList,select:(...indexes)=>picker.select(...indexes),selectAll:()=>picker.all(),
    all:()=>picker.all(),docs:()=>picker.all(f=>f.isDoc),ppt:()=>picker.all(f=>f.isPpt),clear:()=>picker.clear(),invert:()=>picker.invert(),
    download:()=>download(),get:getOne,reset:resetDone,panel:()=>picker.open(),
    help(){log('TC.scan() / TC.list() / TC.select(0,2) / TC.selectAll() / TC.docs() / TC.ppt() / TC.clear() / TC.invert() / TC.download() / TC.get(0) / TC.reset() / TC.panel()');}};
  window.__TC_DL__=window.TC;
  setTimeout(maybeInit,200);setInterval(maybeInit,1500);
})();
