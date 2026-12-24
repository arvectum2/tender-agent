(function(){
// Offline diagnostic view of the existing full_screen REPORT.json.
// Provenance is supplied by a separately admitted exporter/operator; no
// source access, raw screened rows, market-completeness or DTR run inference.
const COMMITS=new Set(['47dcd3e6b982ee46cfc6081de4a62cc6ca2445fe','3946c3cc829de4f8760ea66a190b0163e0e0277a']);
const BLOB='423a1b8e7d8ac0955bb25f34d2f0a08b341284ba';
const PROFILES=['arvectum-it','arvectum-it-223'];
const STATES=['VERIFIED','PENDING','REVIEW','MISSING','READY','NOT_DUE'];
const fail=()=>{throw new TypeError('INVALID_SOAP_REPORT')};
const obj=x=>x!==null&&typeof x==='object'&&Object.getPrototypeOf(x)===Object.prototype&&Reflect.ownKeys(x).every(k=>typeof k==='string'&&Object.hasOwn(Object.getOwnPropertyDescriptor(x,k),'value'));
const exact=(x,keys)=>obj(x)&&Object.keys(x).length===keys.length&&keys.every(k=>Object.hasOwn(x,k));
const count=x=>Number.isSafeInteger(x)&&x>=0;
const sha=x=>typeof x==='string'&&/^[a-f0-9]{64}$/.test(x)&&x!=='0'.repeat(64);
function timestamp(x){if(typeof x!=='string'||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$/.test(x))fail();const d=new Date(x);if(!Number.isFinite(+d)||d.toISOString().slice(0,19)!==x.slice(0,19))fail();return x.slice(0,-1).split('.')[0]+'.'+(x.slice(0,-1).split('.')[1]??'').padEnd(6,'0')+'Z'}
function cell(x){
 if(!obj(x)||typeof x.slice!=='string'||x.slice.length<1||x.slice.length>512||/[\x00-\x1f\x7f]/u.test(x.slice)||!STATES.includes(x.status)||!(x.listed===null||count(x.listed))||!['verified','pending','review','documents'].every(k=>count(x[k])))fail();
 if(x.status==='VERIFIED'&&(!count(x.distinct)||!count(x.listed)||x.distinct>x.listed||x.verified!==x.distinct||x.pending!==0||x.review!==0))fail();
 if(['MISSING','NOT_DUE'].includes(x.status)&&(x.listed!==0||x.verified!==0||x.pending!==0||x.review!==0||x.documents!==0))fail();
 if(x.status==='PENDING'&&x.pending===0)fail();
 return {id:x.slice,status:x.status};
}
function profile(x){if(!exact(x,['screened','in','out'])||!['screened','in','out'].every(k=>count(x[k]))||!count(x.in+x.out)||x.screened!==x.in+x.out)fail();return {screened:x.screened,in:x.in,out:x.out}}
function projectSoapEvidence(input){
 if(!exact(input,['schema','fixture','source_kind','source_commit','exporter_blob','report_sha256','generated_at','observed_at','report'])||input.schema!=='tender-soap-report-input/1'||typeof input.fixture!=='boolean'||input.source_kind!==(input.fixture?'SYNTHETIC_SOAP_REPORT':'ADMITTED_SOAP_REPORT')||!COMMITS.has(input.source_commit)||input.exporter_blob!==BLOB||!sha(input.report_sha256))fail();
 const generated=timestamp(input.generated_at),observed=input.observed_at===null?null:timestamp(input.observed_at);if(observed!==null&&observed>generated)fail();
 const r=input.report;
 if(!exact(r,['status','current_market_complete','cancellation_scope_verified','cells','documents','selected','revision_holds','rejected_members','profiles','screened_sha256'])||!['OBSERVED_SCOPE_SCREENED','PARTIAL_OR_REVIEW'].includes(r.status)||r.current_market_complete!==false||r.cancellation_scope_verified!==false||!Array.isArray(r.cells)||!r.cells.length||r.cells.length>100000||!['documents','selected','revision_holds','rejected_members'].every(k=>count(r[k]))||r.selected>r.documents||!obj(r.profiles)||!Object.keys(r.profiles).length||Object.keys(r.profiles).some(k=>!PROFILES.includes(k))||!sha(r.screened_sha256))fail();
 const coverage={total:r.cells.length,verified:0,pending:0,review:0,missing:0,ready:0,not_due:0}, ids=new Set();
 for(const c of r.cells.map(cell)){if(ids.has(c.id))fail();ids.add(c.id);coverage[c.status.toLowerCase()]++}
 const completeObserved=coverage.verified===coverage.total&&r.revision_holds===0;
 if((r.status==='OBSERVED_SCOPE_SCREENED')!==completeObserved)fail();
 const profiles=Object.fromEntries(PROFILES.map(k=>[k,Object.hasOwn(r.profiles,k)?profile(r.profiles[k]):null]));
 if(Object.values(profiles).some(p=>p!==null&&p.screened>r.selected))fail();
 const totalScreened=Object.values(profiles).reduce((sum,p)=>sum+(p?.screened??0),0);if(!count(totalScreened)||totalScreened>r.selected)fail();
 const micros=x=>{const [whole,frac]=x.slice(0,-1).split('.');return BigInt(Date.parse(whole+'Z'))*1000n+BigInt(frac)};
 const ageUs=observed===null?null:micros(generated)-micros(observed);
 const age=ageUs===null?null:Number(ageUs)/1000;
 return {schema:'tender-soap-evidence-view/1',fixture:input.fixture,generated_at:generated,observed_at:observed,age_ms:age,freshness:age===null?'UNKNOWN':ageUs>86400000000n?'STALE':'TIMESTAMP_RECORDED',source_status:r.status,scope:'OBSERVED_SOAP_SCOPE_ONLY',report_sha256:input.report_sha256,screened_sha256:r.screened_sha256,cells:coverage,documents:r.documents,selected:r.selected,revision_holds:r.revision_holds,rejected_members:r.rejected_members,profiles,current_market_complete:false,cancellation_scope_verified:false,dtr_run_status:'NOT_DTR_RECEIPT',public_cards:null};
}

globalThis.projectSoapEvidence=projectSoapEvidence;
})();
