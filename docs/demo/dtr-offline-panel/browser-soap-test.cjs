'use strict';
const {spawn}=require('node:child_process'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const chrome='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const profile=fs.mkdtempSync(path.join(process.cwd(),'chrome-'));
const p=spawn(chrome,['--headless=new','--remote-debugging-pipe','--no-first-run','--disable-background-networking','--disable-sync','--disable-component-update','--disable-default-apps','--user-data-dir='+profile],{stdio:['ignore','ignore','ignore','pipe','pipe']});
let id=0,buf='',pending=new Map(),external=0;
p.stdio[4].on('data',d=>{buf+=d;let i;while((i=buf.indexOf('\0'))>=0){let s=buf.slice(0,i);buf=buf.slice(i+1);if(!s)continue;const x=JSON.parse(s),q=pending.get(x.id);if(q){pending.delete(x.id);x.error?q.reject(x.error):q.resolve(x.result)}if(x.method==='Network.requestWillBeSent'&&/^https?:/.test(x.params.request.url))external++}});
function call(method,params={},sessionId){return new Promise((resolve,reject)=>{let n=++id;pending.set(n,{resolve,reject});p.stdio[3].write(JSON.stringify({id:n,method,params,...(sessionId?{sessionId}:{})})+'\0')})}
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{try{
const {targetId}=await call('Target.createTarget',{url:'about:blank'}),{sessionId:s}=await call('Target.attachToTarget',{targetId,flatten:true});
const rpc=(m,p)=>call(m,p,s), ev=async expression=>(await rpc('Runtime.evaluate',{expression,returnByValue:true})).result.value;
await rpc('Page.enable',{});await rpc('Network.enable',{});await rpc('Network.emulateNetworkConditions',{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});await rpc('DOM.enable',{});
await rpc('Page.navigate',{url:'file://'+path.join(process.cwd(),'DTR-SOAP-demo.html')});
for(let i=0;i<25;i++){await sleep(100);if(await ev('document.readyState==="complete"&&!!document.querySelector(".pill")'))break}
assert(await ev('document.body.innerText.includes("Ежедневная подборка")&&!!document.querySelector(".pill")'));
assert(await ev('document.body.innerText.includes("Количество новых закупок не подтверждено")'));
assert.equal(await ev('document.querySelectorAll("li.card").length'),0);
const {root}=await rpc('DOM.getDocument',{}),{nodeId}=await rpc('DOM.querySelector',{nodeId:root.nodeId,selector:'#report-file'});
await rpc('DOM.setFileInputFiles',{nodeId,files:[path.join(process.cwd(),'sample-refresh.json')]});
for(let i=0;i<25;i++){await sleep(100);if(await ev('document.querySelectorAll("li.card").length===2'))break}
assert.equal(await ev('document.querySelectorAll("li.card").length'),2);
assert(await ev('document.body.innerText.includes("исторический срез")&&document.body.innerText.includes("Ручные кандидаты")&&document.body.innerText.includes("В подтверждённом срезе новых закупок нет")'));
assert.equal(await ev('document.querySelectorAll("li.card b").length'),0);
assert.equal(await ev('document.querySelectorAll("li.card a").length'),1);
for(const width of [360,390,768,1280,1440]){
 await rpc('Emulation.setDeviceMetricsOverride',{width,height:852,deviceScaleFactor:1,mobile:false});await sleep(80);
 const g=await ev('({width:innerWidth,scroll:document.documentElement.scrollWidth,cards:document.querySelectorAll("li.card").length,links:document.querySelectorAll("li.card a").length})');
 assert.equal(g.width,width);assert.equal(g.scroll,width);assert.equal(g.cards,2);assert.equal(g.links,1);console.log(JSON.stringify(g));
}
const dtrBefore=await ev('document.querySelector("#panel").innerHTML');
assert(await ev('document.querySelector("#soap-panel").textContent.includes("статус неизвестен")'));
const {nodeId:soapId}=await rpc('DOM.querySelector',{nodeId:root.nodeId,selector:'#soap-file'});
await rpc('DOM.setFileInputFiles',{nodeId:soapId,files:[path.join(process.cwd(),'sample-soap.json')]});
for(let i=0;i<25;i++){await sleep(100);if(await ev('document.querySelector("#soap-panel").textContent.includes("УЧЕБНЫЙ SOAP")'))break}
const soapText=await ev('document.querySelector("#soap-panel").textContent');
assert(soapText.includes('Срок не наступил1')&&soapText.includes('Нет данных0')&&soapText.includes('Старше 24 часов')&&soapText.includes('Полнота рынка не подтверждена')&&!soapText.includes('synthetic-slice-not-due'));
assert.equal(await ev('document.querySelector("#panel").innerHTML'),dtrBefore);
const soapBefore=await ev('document.querySelector("#soap-panel").innerHTML');
await rpc('DOM.setFileInputFiles',{nodeId:soapId,files:[path.join(process.cwd(),'sample-soap-invalid.json')]});
for(let i=0;i<25;i++){await sleep(100);if(await ev('document.querySelector("#soap-load-status").textContent.includes("отклонён")'))break}
assert(await ev('document.querySelector("#soap-load-status").textContent.includes("отклонён")'));
assert.equal(await ev('document.querySelector("#soap-panel").innerHTML'),soapBefore);
assert.equal(await ev('document.querySelector("#panel").innerHTML'),dtrBefore);
for(const width of [360,390,768,1440]){await rpc('Emulation.setDeviceMetricsOverride',{width,height:852,deviceScaleFactor:1,mobile:false});await sleep(80);assert.equal(await ev('document.documentElement.scrollWidth'),width)}
assert.equal(external,0);console.log('PASS SOAP separate UNKNOWN/NOT_DUE/stale/invalid retention, DTR unchanged, 4 widths, network0');
}finally{try{await call('Browser.close')}catch{};p.kill();setTimeout(()=>{fs.rmSync(profile,{recursive:true,force:true});process.exit(process.exitCode||0)},500)}})().catch(e=>{console.error(String(e));process.exitCode=1});
