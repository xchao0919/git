'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const flush=()=>new Promise(resolve=>setImmediate(resolve));

function fixture(platform, file) {
  const downloads=[];
  const memory=new Map();
  class Element {
    constructor(tag){this.tagName=tag;this.children=[];this.attrs={};this.style={};this.scrollTop=0;this.hidden=false;this.textContent='';}
    append(...children){for(const el of children){this.children.push(el);el.parent=this;if(el.tagName==='iframe')downloads.push(el.src);}}
    appendChild(el){this.append(el);return el;}
    replaceChildren(...children){this.children=[];this.append(...children);}
    attachShadow(){this.shadowRoot=new Element('shadow');return this.shadowRoot;}
    contains(el){return this===el||this.children.some(c=>c.contains(el));}
    setAttribute(k,v){this.attrs[k]=String(v);}
    hasAttribute(k){return Object.hasOwn(this.attrs,k);}
    getAttribute(k){return this.attrs[k]||null;}
    remove(){if(this.parent)this.parent.children=this.parent.children.filter(c=>c!==this);}
    click(){if(this.disabled)return;if(this.tagName==='a')downloads.push(this.download);else if(this.type==='checkbox'){this.checked=!this.checked;this.onchange?.();}else return this.onclick?.();}
    querySelectorAll(){return [];}
    querySelector(){return null;}
  }
  const tree=new Element('html');tree.outerHTML='';
  const doc={documentElement:tree,body:tree,cookie:'',createElement:t=>new Element(t),querySelector:()=>null,querySelectorAll:()=>[]};
  const location={href:'https://example.invalid/course/1/courseware',pathname:'/course/1/courseware',origin:'https://example.invalid'};
  const a='a'.repeat(32),b='b'.repeat(32),c='c'.repeat(32),d='d'.repeat(32);
  const attachments=[
    {property:{objectid:a,name:'A.pdf',allow_download:true}},
    {property:{objectid:b,name:'B.pdf',allow_download:false}},
    {property:{objectid:c,name:'C.pptx',allow_download:true}},
    {property:{objectid:d,name:'D.pdf',allow_download:true}},
  ];
  const win={frames:[],document:doc,attachments};
  const uploads=[
    {id:1,name:'A.pdf',allow_download:true},
    {id:2,name:'B.pdf',allow_download:false},
    {id:3,name:'C.pptx',allow_download:'true'},
    {id:4,name:'D.zip',allow_download:1},
    {id:5,name:'E.pdf'},
    {id:6,name:'F.pdf',allow_download:'false'},
    {id:7,name:'G.pdf',allow_download:true,preview_only:true},
  ];
  const requests=[];
  const fetch=async(url)=>{
    requests.push(url);
    if(platform==='cx'){
      const m=String(url).match(/\/status\/([a-f0-9]+)/);
      if(m) return {ok:true,text:async()=>JSON.stringify(m[1]===d?{allow_download:false}:{download:'https://example.invalid/'+m[1]+'.pdf'})};
      return {ok:true,headers:{get:()=> 'application/pdf'},blob:async()=>new Blob([Buffer.alloc(4096)])};
    }
    if(url.includes('courseware-activities'))return {ok:true,text:async()=>JSON.stringify([{type:'material',id:1,published:true}])};
    if(url.includes('/activities/'))return {ok:true,text:async()=>JSON.stringify({title:'mock',uploads})};
    throw Error('unexpected mock network '+url);
  };
  const ctx={window:win,document:doc,location,fetch,Blob,URL:{createObjectURL:()=> 'blob:mock',revokeObjectURL(){}},
    localStorage:{getItem:k=>memory.get(k)||null,setItem:(k,v)=>memory.set(k,v),removeItem:k=>memory.delete(k)},
    console:{log(){},warn(){},table(){}},setTimeout:fn=>queueMicrotask(fn),setInterval(){},Date};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,file),'utf8'),ctx,{filename:file});
  function walk(node){return [node,...node.children.flatMap(walk),...(node.shadowRoot?walk(node.shadowRoot):[])];}
  const buttons=()=>walk(tree).filter(e=>e.tagName==='button');
  const bulk=()=>buttons().find(b=>b.textContent.startsWith('下载所选'));
  const checkboxes=()=>walk(tree).filter(e=>e.tagName==='input');
  return {win,downloads,requests,bulk,checkboxes,location};
}

for(const [platform,files] of [
  ['cx',['chaoxing-download.user.js','chaoxing-ppt-download.js']],
  ['tc',['tronclass-download.user.js','tronclass-ppt-download.js']],
]) for(const file of files) test(file+' selection, restrictions, and no automatic download',async()=>{
  const f=fixture(platform,file);await flush();await flush();
  const api=platform==='cx'?f.win.CX:f.win.TC;
  const getFiles=()=>platform==='cx'?api.files():api.files;
  assert.equal(getFiles().length,platform==='cx'?4:7);
  assert.equal(f.downloads.length,0,'startup never starts a download');
  assert.ok(f.bulk().disabled,'empty selection disables batch download');
  await api.download();assert.equal(f.downloads.length,0,'empty selection is harmless');
  await api.get(1);assert.equal(f.downloads.length,0,'restricted single download is blocked');
  if(platform==='tc'){
    await api.get(4);await api.get(5);await api.get(6);
    assert.equal(f.downloads.length,0,'unknown, string false and preview-only permissions are rejected');
    api.ppt();assert.equal(f.downloads.length,0,'type filter selects but never downloads');
    assert.match(f.bulk().textContent,/（1）/);api.clear();
  }
  api.select(1,999,-1);assert.ok(f.bulk().disabled,'invalid and forbidden indexes never select');
  api.selectAll();assert.equal(f.downloads.length,0,'select all never downloads');
  api.clear();assert.ok(f.bulk().disabled);
  api.invert();assert.equal(f.downloads.length,0,'invert never downloads');
  api.clear();
  // Interact with actual checkbox and actual batch button.
  const cb=f.checkboxes()[0];cb.checked=true;cb.onchange();
  assert.match(f.bulk().textContent,/（1）/);await f.bulk().onclick();
  assert.equal(f.downloads.length,1,'only the checked item is submitted');
  await api.download();assert.equal(f.downloads.length,1,'completed item is not repeated');
  await api.get(2);assert.equal(f.downloads.length,2,'explicit individual download works');
  if(platform==='cx'){
    await api.get(3);
    assert.equal(f.downloads.length,2,'status-response permission denial blocks download');
  }
  api.reset();assert.ok(f.bulk().disabled,'reset clears records but not auto-selects');
  api.selectAll();await api.scan();await flush();
  assert.ok(f.bulk().disabled,'rescan clears selection');
  assert.equal(f.downloads.length,2,'rescan never downloads');
});
