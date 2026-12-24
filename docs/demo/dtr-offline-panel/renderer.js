(function(root){
'use strict';
const labels={SUCCESS_EMPTY:['Успешно · новых нет','good'],SUCCESS_RESULTS:['Успешно · есть результаты','good'],FAILED:['Ошибка','bad'],INCOMPLETE:['Неполный запуск','warn'],UNKNOWN:['Нет подтверждённых данных','unknown']};
const counts=[['discovered','Найдено'],['deep_analyzed','Проанализировано'],['agent_go','GO'],['needs_manager','Нужно решение'],['agent_no_go','NO GO'],['agent_needs_review','На проверке'],['duplicates','Дубли'],['screened_out','Отсеяно'],['deferred','Отложено'],['failed','Ошибки']];
const asText=x=>typeof x==='string'&&x.trim()?x:typeof x==='number'&&Number.isFinite(x)?String(x):'Не подтверждено';
function safeUrl(x){if(typeof x!=='string'||!x.length||x.length>2048||/[\x00-\x1f\x7f]/u.test(x))return null;try{const u=new URL(x);return x.startsWith('https://')&&u.protocol==='https:'&&u.hostname!==''&&!u.username&&!u.password&&u.hash===''&&u.href===x?x:null}catch{return null}}
function date(x){if(typeof x!=='string'||!x.trim())return 'Не подтверждено';if(!/T.*(?:Z|[+-]\d{2}:\d{2})$/.test(x))return x;const d=new Date(x);if(!Number.isFinite(d.getTime()))return 'Не подтверждено';const m=new Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Moscow',dateStyle:'short',timeStyle:'medium'}).format(d);return m+' МСК · '+x}
function state(latest){if(!latest||!Object.prototype.hasOwnProperty.call(labels,latest.state))return'UNKNOWN';if(latest.state.startsWith('SUCCESS_')&&(latest.error_present!==false||![0,false].includes(latest.counts?.discovery_incomplete)))return'UNKNOWN';return latest.state}
function append(doc,parent,tag,text,klass){const e=doc.createElement(tag);if(text!==undefined)e.textContent=text;if(klass)e.className=klass;parent.appendChild(e);return e}
function kv(doc,dl,key,value){append(doc,dl,'dt',key);append(doc,dl,'dd',asText(value))}
function card(doc,ul,item,manual){
 const li=append(doc,ul,'li',undefined,'card');append(doc,li,'h4',asText(item.title));
 const dl=append(doc,li,'dl');kv(doc,dl,'Номер',item.id);kv(doc,dl,'Срок',date(item.deadline));kv(doc,dl,'НМЦК, ₽',item.nmck);kv(doc,dl,'Фильтр',item.filter);if(manual){kv(doc,dl,'Заказчик',item.customer);kv(doc,dl,'Закон',item.law);kv(doc,dl,'Способ',item.method);append(doc,dl,'dt','Статус на площадке');append(doc,dl,'dd','Не проверен');}
 append(doc,dl,'dt','Источник');const dd=append(doc,dl,'dd');const u=manual?null:safeUrl(item.source_url);
 if(u){const a=append(doc,dd,'a',u);a.href=u;a.target='_blank';a.rel='noopener noreferrer'}
 else append(doc,dd,'span',manual?'Ручной кандидат · ссылка не проверена':'Ссылка не подтверждена');
}
function render(doc,target,view){
 target.replaceChildren();
 if(!view||view.schema!=='tender-dashboard-view/1'||!Array.isArray(view.profiles)){
  append(doc,target,'p','Нет подтверждённого отчёта.','notice');return;
 }
 append(doc,target,'p',view.fixture===true?'УЧЕБНЫЙ СРЕЗ · не данные работающего контура':'ЛОКАЛЬНЫЙ ИСТОРИЧЕСКИЙ СРЕЗ · актуальность не подтверждена',view.fixture===true?'notice fixture':'notice');
 append(doc,target,'p','Срез сформирован: '+date(view.generated_at)+' · время формирования не подтверждает свежесть источника.');
 const grid=append(doc,target,'div',undefined,'grid');
 for(const [id,profileId] of [['44','arvectum-it'],['223','arvectum-it-223']]){
  const candidates=view.profiles.filter(p=>p&&p.profile_id===profileId);
  const p=candidates.length===1?candidates[0]:null;
  const s=append(doc,grid,'section');append(doc,s,'h2',id+'-ФЗ');
  const latest=p?.latest;const st=state(latest),[label,cls]=labels[st];
  append(doc,s,'span',label,'pill '+cls);
  append(doc,s,'p','Последний запуск: '+date(latest?.started_at));
  append(doc,s,'p','Завершён: '+date(latest?.completed_at));append(doc,s,'p','Наблюдение источника: '+date(latest?.observed_at));
  if(latest?.error_present===true)append(doc,s,'p','Зафиксирована ошибка.','bad');
  if(st==='FAILED'||st==='INCOMPLETE'||st==='UNKNOWN')append(doc,s,'p','Количество новых закупок не подтверждено.','warn');
  append(doc,s,'p','Счётчики этой попытки, не итог полноты поиска.');const d=append(doc,s,'dl');
  for(const [k,n] of counts){const v=latest?.counts?.[k];kv(doc,d,n,Number.isSafeInteger(v)&&v>=0?v:null)}
  if(latest?.counts?.discovery_incomplete===1||latest?.counts?.discovery_incomplete===true)append(doc,s,'p','Поиск выполнен не полностью.','warn');
  append(doc,s,'h3','Последняя подтверждённая подборка');
  const last=p?.last_success;
  if(!last){append(doc,s,'p','Подтверждённая завершённая подборка не предоставлена.');continue}
  append(doc,s,'p','Дата: '+date(last.date)+(st==='SUCCESS_EMPTY'||st==='SUCCESS_RESULTS'?' · последний подтверждённый срез':' · исторический срез, не результат последней попытки.'));
  if(last.items_state!=='VERIFIED_LIST'||!Array.isArray(last.items)){append(doc,s,'p','Список закупок не подтверждён.');continue}
  if(last.items.length===0){append(doc,s,'p','В подтверждённом срезе новых закупок нет.');continue}
  const ul=append(doc,s,'ul',undefined,'cards');for(const item of last.items)if(item&&typeof item==='object')card(doc,ul,item,false);
 }
 const manual=append(doc,target,'section');append(doc,manual,'h2','Ручные кандидаты');
 append(doc,manual,'p','Отдельный список; не входит в результаты автоматического запуска.');
 if(!Array.isArray(view.manual_items)||view.manual_items.length===0){append(doc,manual,'p','Ручные кандидаты не предоставлены.');return}
 const ul=append(doc,manual,'ul',undefined,'cards');for(const item of view.manual_items)if(item?.source_kind==='USER_DOCUMENT_CANDIDATE')card(doc,ul,item,true);
}
const api={render,safeUrl,state};if(typeof module==='object'&&module.exports)module.exports=api;else root.DTRPanel=api;
})(typeof globalThis==='object'?globalThis:this);
