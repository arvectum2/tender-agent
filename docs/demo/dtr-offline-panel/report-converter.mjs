// Operator-selected admitted/sanitized export only. No source retrieval.
// Caller assertions are not independently authenticated by this offline adapter.
import {projectTenderDashboard} from './dashboard-data.mjs';
const KEYS=['discovered','duplicates','screened_out','deep_analyzed','failed','needs_manager','deferred','human_go','human_no_go','readiness_blocked','awaiting_submission','awaiting_outcome','outcome_recorded','agent_go','agent_no_go','agent_needs_review','discovery_incomplete'];
const PROFILES={'arvectum-it':'44-FZ','arvectum-it-223':'223-FZ'};
const fail=()=>{throw new TypeError('INVALID_ADMITTED_EXPORT')};
const obj=x=>x!==null&&typeof x==='object'&&Object.getPrototypeOf(x)===Object.prototype&&Reflect.ownKeys(x).every(k=>typeof k==='string'&&Object.hasOwn(Object.getOwnPropertyDescriptor(x,k),'value'));
const text=(x,n)=>typeof x==='string'&&x.length>0&&x.length<=n&&!/[\x00-\x1f\x7f]/u.test(x);
const count=x=>Number.isSafeInteger(x)&&x>=0;
const take=(x,k)=>Object.hasOwn(x,k)?x[k]:null;
function receipt(x,profile,fixture){
 if(!obj(x)||x.profile_id!==profile||x.source_kind!==(fixture?'SYNTHETIC_FIXTURE':'ADMITTED_DTR_RECEIPT')||!obj(x.counts)||!(x.error_present===null||typeof x.error_present==='boolean'))fail();
 const counts=Object.fromEntries(KEYS.map(k=>[k,take(x.counts,k)]));
 if(counts.discovery_incomplete===true)counts.discovery_incomplete=1;
 if(counts.discovery_incomplete===false)counts.discovery_incomplete=0;
 if(!KEYS.every(k=>counts[k]===null||count(counts[k])))fail();
 return {status:x.status,profile_id:profile,started_at:take(x,'started_at'),completed_at:take(x,'completed_at'),counts,error_present:x.error_present,source_kind:x.source_kind,observed_at:take(x,'observed_at')};
}
function publicCard(x,profile,fixture){
 if(!obj(x)||x.law!==PROFILES[profile]||x.verification!==(fixture?'SYNTHETIC_PUBLIC_CARD':'CALLER_VERIFIED_PUBLIC_CARD')||x.source_scope!=='OFFICIAL_PUBLIC_CARD'||!text(x.source,100)||!text(x.registry_number,120)||!text(x.title,500)||!text(x.source_url,2048))fail();
 // No inferred currency or rounded monetary amount. R2 expects integer rubles.
 const amount=take(x,'nmck_amount'),currency=take(x,'currency');
 if(amount!==null&&(typeof amount!=='number'||!Number.isFinite(amount)||amount<0))fail();
 if(currency!==null&&!text(currency,8))fail();
 const nmck=currency==='RUB'&&count(amount)?amount:null;
 return {id:x.registry_number,title:x.title,source_url:x.source_url,deadline:take(x,'deadline_at'),nmck,filter:null};
}
function manual(x){
 if(!obj(x))fail();
 const fields=['id','title','customer','law','method','currency','nmck','deadline','filter','source_kind','source_url','url_status','observed_at'];
 return Object.fromEntries(fields.map(k=>[k,take(x,k)]));
}
export function convertAdmittedReport(x){
 if(!obj(x)||x.schema!=='tender-dashboard-admitted-export/1'||typeof x.fixture!=='boolean'||!Array.isArray(x.profiles)||x.profiles.length!==2||!Array.isArray(x.manual_items))fail();
 const input={schema:'tender-dashboard-sanitized-input/1',generated_at:x.generated_at,fixture:x.fixture,profiles:[],manual_items:x.manual_items.map(manual)};
 for(const p of x.profiles){
  if(!obj(p)||!Object.hasOwn(PROFILES,p.profile_id))fail();
  const profile=p.profile_id,latest=p.latest===null?null:receipt(p.latest,profile,x.fixture);
  let last=null;
  // List is supplied separately by operator/approved exporter; never use raw items.
  if(p.last_success!==null){
   const s=p.last_success;
   if(!obj(s))fail();
   const r=receipt(s.receipt,profile,x.fixture);
   // Never promote a failed/incomplete receipt to successful list.
   if(r.status!=='COMPLETED'||r.error_present!==false||r.counts.discovery_incomplete!==0||r.counts.failed!==0)fail();
   let items=null,n=null;
   if(s.public_cards!==null){
    if(!Array.isArray(s.public_cards)||s.public_cards.length>1000||!count(s.verified_list_count)||s.public_cards.length!==s.verified_list_count)fail();
    items=s.public_cards.map(c=>publicCard(c,profile,x.fixture));n=s.verified_list_count;
   }else if(s.verified_list_count!==null)fail();
   last={receipt:r,items,verified_list_count:n};
  }
  input.profiles.push({profile_id:profile,latest,last_success:last});
 }
 // Validate the same schema accepted by the offline panel picker.
 projectTenderDashboard(input);
 return input;
}
