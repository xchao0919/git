/* ============================================================================
 * 学习通 / 超星 课件（PPT）下载脚本  —— 浏览器控制台版 v1.0
 * ----------------------------------------------------------------------------
 * 原理：学习通每个课件附件都有一个 32 位 objectid。页面虽然没有"下载"按钮，
 *       但 /ananas/status/{objectid} 这个接口会返回该附件的原始文件（pptx/pdf/
 *       docx）直链，脚本就是把这个过程自动化。
 *
 * 用法：
 *   1. 在浏览器里正常打开学习通的「章节学习」页面（能看到 PPT 的那一页）。
 *   2. 按 F12 → 选中 Console（控制台）标签。
 *   3. 把本文件全部内容粘贴进去，回车。
 *   4. 脚本会自动找到本页所有课件并列出来，然后逐个下载。
 *
 * 常用命令（粘贴之后可直接在控制台输入）：
 *   CX.help()            查看所有命令
 *   CX.list()            重新扫描并列出本页课件（不下载）
 *   CX.get(0)            只下载列表里的第 0 个
 *   CX.all()             下载列表里的全部（默认已自动执行）
 *   CX.raw(0)            打印第 0 个课件的接口原始返回，排查问题用
 *   CX.pdf()             PPT 被锁死时的兜底：把当前页幻灯片图片合成一个 PDF
 *   CX.auto()            整门课逐章自动下载（会连续跳转页面，见下方说明）
 *   CX.autoStop()        停止整门课自动下载
 *
 * 说明：
 *   - 只下载你本人已选课程的资料，用于个人学习备份，请勿二次传播。
 *   - 若浏览器提示"是否允许下载多个文件"，选择允许。
 * ========================================================================== */

(() => {
  'use strict';

  // ==========================================================================
  // 0. 配置
  // ==========================================================================
  const CFG = {
    delay: 900,          // 每个文件之间的间隔（毫秒），太快容易被限流
    chapterPrefix: true, // 文件名前是否加上章节名，方便整理
  };

  const LS_QUEUE = 'cxdl_queue_v1'; // 整门课自动下载的进度

  // ==========================================================================
  // 1. 小工具
  // ==========================================================================
  const TAG = '%c[课件下载]';
  const CSS = 'color:#0969da;font-weight:bold';
  const log = (...a) => console.log(TAG, CSS, ...a);
  const warn = (...a) => console.warn(TAG, ...a);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  /** 文件名净化：去掉 Windows / macOS 不允许的字符 */
  const safeName = (s) =>
    String(s || '')
      .replace(/[\\/:*?"<>|\r\n\t]/g, '_')
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, 110) || '课件';

  /** 补全成绝对地址，并尽量升级到 https */
  function absUrl(u) {
    if (!u || typeof u !== 'string') return '';
    let s = u.trim().replace(/\\\//g, '/');
    if (s.startsWith('//')) s = 'https:' + s;
    else if (/^http:\/\//i.test(s)) s = s.replace(/^http:/i, 'https:');
    else if (s.startsWith('/')) s = location.origin + s;
    return s;
  }

  /** 把 JSON 里所有像 URL 的字符串都抠出来（带上它的字段名，便于打分） */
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

  /** 给候选地址打分，挑最可能是"原始课件"的那个 */
  function pickBest(cands, filename) {
    if (!cands.length) return null;
    const wantExt = (String(filename).match(/\.([a-z0-9]{2,5})$/i) || [])[1];
    const want = wantExt ? wantExt.toLowerCase() : '';
    const score = (c) => {
      const u = c.url.toLowerCase();
      let s = 0;
      if (want && u.includes('.' + want)) s += 100;      // 扩展名和文件名一致
      if (/\.(pptx|ppt|docx|doc|xlsx|xls|zip|rar|7z)$/.test(u)) s += 60; // 办公文档原件
      if (/\.pdf($|\?)/.test(u)) s += 25;                // 转码版 PDF
      if (c.key === 'download') s += 45;
      if (c.key === 'downpath') s += 40;
      if (c.key === 'pdf') s += 8;                       // 优先级低于原件
      if (c.key === 'http') s += 5;
      if (/star3\/origin/i.test(u)) s += 12;
      if (/\.(png|jpe?g|gif|webp)($|\?)/.test(u)) s -= 80; // 单张切片图，最次
      return s;
    };
    return cands.slice().sort((a, b) => score(b) - score(a))[0];
  }

  /** 触发浏览器下载一个 Blob */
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
  // 2. 找出页面里所有的 iframe 窗口（课件通常在两层 iframe 里）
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
        n = w.frames.length; // 跨域时会直接抛错
      } catch (e) {
        continue;
      }
      for (let i = 0; i < n; i++) {
        try {
          queue.push(w.frames[i]);
        } catch (e) {
          /* 忽略跨域 iframe */
        }
      }
    }
    return list;
  }

  // ==========================================================================
  // 3. 发现课件
  // ==========================================================================

  /** 3.1 首选：课件播放器 iframe 上的 attachments 数组（含 objectid 和真实文件名） */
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
          pagenum: p.pagenum || p.page || '',
          from: 'attachments',
        });
      }
    }
    return out;
  }

  /** 3.2 兜底：从 DOM / iframe 地址里正则扒 objectid（资料列表页常用） */
  function fromDom() {
    const out = [];

    // 带 objectid 的链接，顺便拿到标题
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
        const name = (a.innerText || a.textContent || a.title || '').trim().slice(0, 100);
        out.push({ objectid: oid, name, from: 'dom' });
      }

      // iframe 地址里带的 objectid
      for (const f of doc.querySelectorAll('iframe[src*="objectid"]')) {
        const oid = (f.src.match(/objectid=([a-f0-9]{32})/i) || [])[1];
        if (oid) out.push({ objectid: oid.toLowerCase(), name: '', from: 'iframe' });
      }
    }

    // 最后再来一遍整页 HTML 正则，覆盖挂在 JS 变量 / 属性里的情况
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
      if (!prev || (!prev.name && f.name)) map.set(f.objectid, { ...prev, ...f, name: f.name || prev.name });
    }
    return [...map.values()];
  }

  /** 扫描本页所有课件 */
  function scan() {
    const attach = fromAttachments();
    const dom = fromDom();
    // iframe 的 attachments 是精确清单；已有它时，丢掉最不可靠的"整页正则"结果，
    // 免得列表里混进一堆无关的 objectid，下载时一个个失败。
    const pool = attach.length ? [...attach, ...dom.filter((f) => f.from !== 'regex')] : [...attach, ...dom];
    const files = dedupe(pool);
    files.forEach((f, i) => {
      f.index = i;
      if (!f.name) f.name = '课件_' + f.objectid.slice(0, 8);
    });
    return files;
  }

  // ==========================================================================
  // 4. objectid -> 真实下载地址
  // ==========================================================================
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
        // 已经有可用文件地址就直接用；否则先存着，再试下一个地址
        const usable = collectUrls(json).some((c) => !/\/ananas\/status\//i.test(c.url));
        if (usable) return json;
        if (!fallback) fallback = json;
      } catch (e) {
        /* 换下一个 */
      }
    }
    return fallback;
  }

  /** 从 cookie / 页面里找 fid（部分账号需要），找不到就算了 */
  function getFid() {
    const m = document.cookie.match(/(?:^|;\s*)fid=([^;]+)/);
    return m ? m[1] : '';
  }

  /** 解析出 { url, name, objectid } */
  async function resolve(file) {
    const json = await fetchStatus(file.objectid);
    if (!json) throw new Error('接口无返回（objectid 可能不属于本页，或需要重新登录）');

    const cands = collectUrls(json).filter(
      (c) => !/\/ananas\/status\//i.test(c.url) // 别把接口自己当成文件
    );
    const best = pickBest(cands, file.name);
    if (!best) throw new Error('接口返回里没有找到可用文件地址：' + JSON.stringify(json).slice(0, 200));

    // 文件名没扩展名就用地址里的补上
    let name = file.name;
    if (!/\.[a-z0-9]{2,5}$/i.test(name)) {
      const ext = (best.url.match(/\.([a-z0-9]{2,5})(?:\?|$)/i) || [])[1];
      if (ext) name = name + '.' + ext;
    }
    return { ...file, name, url: best.url, key: best.key, status: json };
  }

  // ==========================================================================
  // 5. 下载
  // ==========================================================================
  async function downloadOne(file) {
    const info = await resolve(file);
    const prefix = CFG.chapterPrefix && chapterTitle() ? chapterTitle() + '_' : '';
    const filename = safeName(prefix + info.name);

    try {
      const r = await fetch(info.url, { credentials: 'omit' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const type = r.headers.get('content-type') || '';
      if (/text\/html/i.test(type)) throw new Error('返回的是网页而不是文件（多半是链接过期）');
      const blob = await r.blob();
      if (blob.size < 2048) throw new Error('文件只有 ' + blob.size + ' 字节，不像是课件');
      saveBlob(blob, filename);
      log(`✅ ${filename}  (${(blob.size / 1024 / 1024).toFixed(2)} MB, 来自 ${info.key})`);
      return true;
    } catch (e) {
      // 跨域被拦时退而求其次：新标签页打开，自己 Ctrl+S
      warn(`⚠️ 直接抓取失败，改在新标签页打开：${filename}\n    原因：${e.message}\n    请在打开的页面里按 Ctrl+S 另存。`);
      window.open(info.url, '_blank');
      return false;
    }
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

  function currentChapterId() {
    return new URLSearchParams(location.search).get('chapterId') || '';
  }

  // ==========================================================================
  // 6. 兜底：幻灯片图片 -> PDF
  //    有些老师的 PPT 被"锁住"，接口只给转码图片。这里把图片读进 canvas，
  //    重新压成 JPEG，再手工拼一个 PDF（不依赖任何第三方库）。
  // ==========================================================================
  function collectSlideImages() {
    const order = [];            // 按页面先后来记录，顺序不能乱
    const best = new Map();      // 同一张图的不同尺寸，只留最大的那份
    const keyOf = (src) =>
      src
        .split('?')[0]
        .replace(/_\d+x\d+(?=\.)/i, '')   // 去掉 xxx_300x200.png 这种缩略图尺寸后缀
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
    if (!r.ok) throw new Error('HTTP ' + r.status + ' ' + url);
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

  /** 极简 PDF 生成器：一页一张 JPEG，页面按图片比例 */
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
    const total = 2 + n * 3 + 1; // 对象总数 + 1（含 0 号空闲对象）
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
      warn('当前页没找到幻灯片图片。请先把 PPT 翻到最后一页再试（让所有页都加载过），或用 CX.raw() 看接口返回。');
      return;
    }
    log(`找到 ${urls.length} 张幻灯片图片，开始合成 PDF（页数多时请耐心等待）…`);
    const pages = [];
    for (let i = 0; i < urls.length; i++) {
      try {
        pages.push(await imageToJpeg(urls[i]));
        log(`  已处理 ${i + 1}/${urls.length}`);
      } catch (e) {
        warn(`  第 ${i + 1} 张失败，跳过：${e.message}`);
      }
    }
    if (!pages.length) {
      warn('没有一张图片能取到，多半是跨域限制。可改用截图工具或 CX.urls() 手动保存。');
      return;
    }
    const name = safeName((chapterTitle() || '课件') + '.pdf');
    saveBlob(buildPdf(pages), name);
    log(`✅ 已生成 ${name}（${pages.length} 页）`);
  }

  // ==========================================================================
  // 7. 整门课自动下载
  // ==========================================================================
  function harvestChapters() {
    const tree = document.querySelector('#coursetree');
    if (!tree) return [];
    const out = [];
    const seen = new Set();
    for (const node of tree.querySelectorAll('[id^="cur"]')) {
      const m = node.id.match(/^cur(\d+)$/);
      if (!m) continue;
      if (seen.has(m[1])) continue;
      seen.add(m[1]);
      const el = node.querySelector('.articlename,.chapterText,.chapterName,span[title]') || node;
      const title = (el.getAttribute('title') || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 50);
      out.push({ id: m[1], title });
    }
    return out;
  }

  function chapterUrl(id) {
    const q = new URLSearchParams(location.search);
    const p = new URLSearchParams();
    p.set('chapterId', id);
    ['courseId', 'clazzid', 'cpi', 'enc'].forEach((k) => {
      if (q.get(k)) p.set(k, q.get(k));
    });
    p.set('mooc2', '1');
    p.set('hidetype', '0');
    return location.origin + '/mycourse/studentstudy?' + p.toString();
  }

  function getQueue() {
    try {
      return JSON.parse(localStorage.getItem(LS_QUEUE) || 'null');
    } catch (e) {
      return null;
    }
  }
  function setQueue(q) {
    if (q) localStorage.setItem(LS_QUEUE, JSON.stringify(q));
    else localStorage.removeItem(LS_QUEUE);
  }

  async function autoRun() {
    const q = getQueue();
    const cid = currentChapterId();
    if (!q || !q.queue) return false;
    if (q.queue[0] !== cid) return false; // 还没跳到目标章节
    q.queue.shift();
    setQueue(q);
    log(`整门课自动下载：处理当前章节（剩余 ${q.queue.length} 个）…`);
    await sleep(1500);
    const files = scan();
    for (const f of files) {
      await downloadOne(f).catch((e) => warn('失败：' + e.message));
      await sleep(CFG.delay);
    }
    if (!q.queue.length) {
      setQueue(null);
      log('🎉 整门课下载完毕。');
      return true;
    }
    await sleep(2500);
    location.replace(chapterUrl(q.queue[0]));
    return true;
  }

  function startAuto() {
    if (getQueue()) {
      warn('已有进行中的任务，可先执行 CX.autoStop() 取消。');
      return;
    }
    const chapters = harvestChapters();
    if (!chapters.length) {
      warn('没在页面上找到章节目录（#coursetree）。请在"章节"学习页的目录栏可见时执行。');
      return;
    }
    const cid = currentChapterId();
    const queue = chapters.map((c) => c.id).filter((id) => id !== cid);
    setQueue({ queue, startedAt: Date.now() });
    log(`共 ${chapters.length} 个章节，开始自动跳转下载。中途想停请执行 CX.autoStop()。`);
    log('⚠️ 浏览器若提示"允许下载多个文件"请选择允许。');
    autoRun();
  }

  // ==========================================================================
  // 8. 对外接口
  // ==========================================================================
  let cache = [];

  const CX = {
    /** 重新扫描本页课件 */
    list() {
      cache = scan();
      if (!cache.length) {
        warn('本页没找到课件。确认：① 已登录 ② 打开的是能显示 PPT 的章节页 ③ 等页面完全加载后重试。');
        return [];
      }
      console.table(
        cache.map((f) => ({ '#': f.index, 文件名: f.name, objectid: f.objectid, 来源: f.from }))
      );
      return cache;
    },

    /** 下载第 i 个 */
    async get(i) {
      if (!cache.length) CX.list();
      const f = cache[i];
      if (!f) {
        warn('序号无效，先执行 CX.list() 看看有哪些。');
        return;
      }
      return downloadOne(f);
    },

    /** 下载全部 */
    async all() {
      if (!cache.length) CX.list();
      if (!cache.length) return;
      log(`开始下载 ${cache.length} 个文件…`);
      let ok = 0;
      for (const f of cache) {
        try {
          if (await downloadOne(f)) ok++;
        } catch (e) {
          warn(`❌ ${f.name}：${e.message}`);
        }
        await sleep(CFG.delay);
      }
      log(`完成：成功 ${ok}/${cache.length}。若有失败，看上面黄色提示。`);
    },

    /** 查看某个课件的接口原始返回 */
    async raw(i = 0) {
      if (!cache.length) CX.list();
      const f = cache[i];
      if (!f) return warn('序号无效。');
      const json = await fetchStatus(f.objectid);
      log('objectid =', f.objectid);
      console.log(json);
      return json;
    },

    /** 只解析地址不下载，用来检查链接对不对 */
    async url(i = 0) {
      if (!cache.length) CX.list();
      const f = cache[i];
      if (!f) return warn('序号无效。');
      try {
        const info = await resolve(f);
        log(`${info.name}\n  → ${info.url}\n  （字段 ${info.key}）`);
        return info.url;
      } catch (e) {
        warn('解析失败：' + e.message);
      }
    },

    /** 幻灯片图片地址列表 */
    urls() {
      const u = collectSlideImages();
      console.table(u.map((x, i) => ({ '#': i, url: x })));
      return u;
    },

    /** 图片合成 PDF（PPT 被锁死时用） */
    pdf: slidesToPdf,

    /** 整门课自动下载 */
    auto: startAuto,

    autoStop() {
      setQueue(null);
      log('已取消整门课自动下载。');
    },

    /** 手动指定 objectid，例如 CX.fromIds([{objectid:'abc...', name:'第1章.pptx'}]) */
    async fromIds(list) {
      const files = (list || []).map((x, i) => ({
        objectid: String(x.objectid).toLowerCase(),
        name: x.name || '课件_' + (i + 1),
        index: i,
        from: 'manual',
      }));
      cache = files;
      log(`已载入 ${files.length} 个手动任务。`);
      for (const f of files) {
        try {
          await downloadOne(f);
        } catch (e) {
          warn(`❌ ${f.name}：${e.message}`);
        }
        await sleep(CFG.delay);
      }
    },

    help() {
      console.log(
        `%c学习通课件下载器 命令表${' '.repeat(20)}
  CX.list()        扫描并列出本页课件
  CX.get(0)        下载第 0 个
  CX.all()         下载本页全部
  CX.url(0)        只解析直链，检查是否可用
  CX.raw(0)        打印接口原始 JSON（排查用）
  CX.urls()        列出幻灯片图片地址
  CX.pdf()         图片合成 PDF（PPT 被锁住时兜底）
  CX.auto()        整门课逐章自动下载
  CX.autoStop()    停止自动下载
  CX.fromIds([{objectid:'...',name:'...'}])  手动指定

  配置：CFG.delay 下载间隔；CFG.chapterPrefix 是否给文件名加章节前缀`,
        'color:#0969da;font-weight:bold;font-family:monospace'
      );
      return '↑ 命令表';
    },
  };

  window.CX = CX;

  // ==========================================================================
  // 9. 启动
  // ==========================================================================
  (async () => {
    log('脚本已加载，正在扫描本页课件…');
    if (await autoRun()) return;
    const files = CX.list();
    if (files.length) {
      log(`共 ${files.length} 个，3 秒后自动开始下载。不想全下就趁现在刷新页面中断，再用 CX.get(i) 挑着下。`);
      await sleep(3000);
      CX.all();
    } else {
      log('如果这页确实有 PPT，试试：CX.raw() 看接口返回，或 CX.pdf() 用图片兜底。输入 CX.help() 查看命令。');
    }
  })();
})();
