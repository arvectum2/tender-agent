// Pure projection; caller supplies independently admitted sanitized receipts.
// No authentication, network, source retrieval, or action grants.
const KEYS=['discovered','duplicates','screened_out','deep_analyzed','failed','needs_manager','deferred','human_go','human_no_go','readiness_blocked','awaiting_submission','awaiting_outcome','outcome_recorded','agent_go','agent_no_go','agent_needs_review','discovery_incomplete'];
const PROFILES=['arvectum-it','arvectum-it-223'];
const exact=(x,k)=>x!==null&&typeof x==='object'&&Object.getPrototypeOf(x)===Object.prototype&&Reflect.ownKeys(x).length===k.length&&k.every(y=>Object.hasOwn(x,y)&&Object.hasOwn(Object.getOwnPropertyDescriptor(x,y),'value'));
const bounded=(x,n)=>typeof x==='string'&&x.length>0&&x.length<=n&&!/[\x00-\x1f\x7f]/u.test(x);
const int=x=>Number.isSafeInteger(x)&&x>=0;
const check=x=>{if(!x)throw new TypeError('INVALID_DASHBOARD_INPUT')};
function ts(x){
 check(typeof x==='string'&&/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$/.test(x));
 const d=new Date(x);check(Number.isFinite(+d)&&d.toISOString().slice(0,19)===x.slice(0,19));
 const [base,fraction='']=x.slice(0,-1).split('.');return base+'.'+fraction.padEnd(6,'0')+'Z';
}
function id(x){check(bounded(x,120));return x}
function counts(c){check(exact(c,KEYS)&&KEYS.every(k=>c[k]===null||int(c[k]))&&(c.discovery_incomplete===null||c.discovery_incomplete<=1));return Object.fromEntries(KEYS.map(k=>[k,c[k]]))}
function url(x){if(x===null)return null;check(bounded(x,2048));const u=new URL(x);check(x.startsWith('https://')&&u.protocol==='https:'&&u.hostname!==''&&!u.username&&!u.password&&u.hash===''&&u.href===x);return x}
function card(x){
 check(exact(x,['id','title','source_url','deadline','nmck','filter']));
 check(bounded(x.title,500)&&(x.nmck===null||int(x.nmck))&&(x.filter===null||bounded(x.filter,100)));
 return {id:id(x.id),title:x.title,source_url:url(x.source_url),deadline:x.deadline===null?null:ts(x.deadline),nmck:x.nmck,filter:x.filter};
}
function list(items){check(Array.isArray(items)&&items.length<=1000);const a=items.map(card);check(new Set(a.map(x=>x.id)).size===a.length);return a}
function receipt(x,now,fixture){
 check(exact(x,['status','profile_id','started_at','completed_at','counts','error_present','source_kind','observed_at']));
 check(PROFILES.includes(x.profile_id)&&(x.error_present===null||typeof x.error_present==='boolean')&&bounded(x.status,80)&&x.source_kind===(fixture?'SYNTHETIC_FIXTURE':'ADMITTED_DTR_RECEIPT'));
 const started=x.started_at===null?null:ts(x.started_at),completed=x.completed_at===null?null:ts(x.completed_at);
 check((!started||started<=now)&&(!completed||completed<=now)&&(!completed||started&&started<=completed));
 const observed=x.observed_at===null?null:ts(x.observed_at);check(!observed||observed<=now&&(!started||started<=observed)&&(!completed||completed<=observed));
 const c=counts(x.counts);let state='UNKNOWN';
 if(x.status==='COMPLETED_WITH_ERRORS')state='FAILED';
 else if(x.status==='COMPLETED'){
   if(!completed||x.error_present!==false||c.discovery_incomplete!==0||c.failed!==0||c.discovered===null)state='INCOMPLETE';
   else if(c.discovered===0)state=KEYS.every(k=>c[k]===0)?'SUCCESS_EMPTY':'INCOMPLETE';
   else state='SUCCESS_RESULTS';
 } else if(['PENDING','RUNNING','WAITING_HUMAN','WAITING_READINESS','WAITING_SUBMISSION','WAITING_OUTCOME'].includes(x.status))state='INCOMPLETE';
 return {state,started_at:started,completed_at:completed,error_present:x.error_present,counts:c,observed_at:observed};
}
function manual(x){
 check(exact(x,['id','title','source_kind','source_url','url_status','deadline','nmck','filter','observed_at','customer','law','method','currency']));
 check(x.source_kind==='USER_DOCUMENT_CANDIDATE'&&x.url_status==='NOT_VERIFIED'&&x.source_url===null);
 const c=card({id:x.id,title:x.title,source_url:null,deadline:x.deadline,nmck:x.nmck,filter:x.filter});
 check(bounded(x.customer,500)&&x.law==='44-FZ'&&bounded(x.method,100)&&x.currency==='RUB');
 return {...c,source_kind:x.source_kind,url_status:x.url_status,observed_at:ts(x.observed_at),customer:x.customer,law:x.law,method:x.method,currency:x.currency,live_status:'LIVE_STATUS_UNKNOWN'};
}
function projectTenderDashboard(input){
 check(exact(input,['schema','generated_at','fixture','profiles','manual_items']));
 check(input.schema==='tender-dashboard-sanitized-input/1'&&typeof input.fixture==='boolean');
 const now=ts(input.generated_at);check(Array.isArray(input.profiles)&&input.profiles.length===2);
 const ids=new Set();
 const profiles=input.profiles.map(x=>{
  check(exact(x,['profile_id','latest','last_success'])&&PROFILES.includes(x.profile_id)&&!ids.has(x.profile_id));ids.add(x.profile_id);
  check(x.latest===null||x.latest.profile_id===x.profile_id);
  const latest=x.latest===null?null:receipt(x.latest,now,input.fixture);let last=null;
  if(x.last_success!==null){
   check(exact(x.last_success,['receipt','items','verified_list_count'])&&x.last_success.receipt.profile_id===x.profile_id);
   const s=receipt(x.last_success.receipt,now,input.fixture);
   check(s.state==='SUCCESS_EMPTY'||s.state==='SUCCESS_RESULTS');
   check(latest!==null&&latest.started_at!==null&&(!latest.observed_at||s.completed_at<=latest.observed_at));
   const sameRun=s.started_at===latest.started_at&&s.completed_at===latest.completed_at;
   if(sameRun)check(s.state===latest.state&&s.error_present===latest.error_present&&JSON.stringify(s.counts)===JSON.stringify(latest.counts));
   else check(s.completed_at<=latest.started_at);
   const items=x.last_success.items===null?null:list(x.last_success.items);
   if(items===null)check(x.last_success.verified_list_count===null);
   else{check(int(x.last_success.verified_list_count)&&items.length===x.last_success.verified_list_count&&items.length<=s.counts.discovered);check(s.state!=='SUCCESS_EMPTY'||items.length===0);}
   last={date:s.completed_at,items,items_state:items===null?'NOT_AVAILABLE':'VERIFIED_LIST'};
  }
  return {profile_id:x.profile_id,latest,last_success:last};
 });
 check(Array.isArray(input.manual_items)&&input.manual_items.length<=1000);
 const manual_items=input.manual_items.map(manual).map(x=>({...x,document_status:x.deadline===null?'DOCUMENT_DEADLINE_UNKNOWN':x.deadline>now?'DOCUMENT_DEADLINE_FUTURE':'DOCUMENT_DEADLINE_PASSED'}));check(new Set(manual_items.map(x=>x.id)).size===manual_items.length&&manual_items.every(x=>x.observed_at<=now));
 return {schema:'tender-dashboard-view/1',generated_at:now,fixture:input.fixture,profiles,manual_items};
}

globalThis.projectTenderDashboard=projectTenderDashboard;
