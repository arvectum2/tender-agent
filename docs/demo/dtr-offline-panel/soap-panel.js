(function(root){'use strict';
function add(doc,parent,tag,txt,klass){const e=doc.createElement(tag);if(txt!==undefined)e.textContent=String(txt);if(klass)e.className=klass;parent.appendChild(e);return e}
function kv(doc,dl,key,val){add(doc,dl,'dt',key);add(doc,dl,'dd',val===null||val===undefined?'Не подтверждено':val)}
function renderSoap(doc,target,view){
 target.replaceChildren();
 if(!view||view.schema!=='tender-soap-evidence-view/1'){add(doc,target,'p','Нет предоставленного подтверждённого SOAP-отчёта · статус неизвестен.','notice');return}
 add(doc,target,'p',view.fixture?'УЧЕБНЫЙ SOAP-СРЕЗ · синтетические данные':'ЛОКАЛЬНЫЙ SOAP-СРЕЗ · происхождение проверяется отдельно',view.fixture?'notice fixture':'notice');
 add(doc,target,'p',view.source_status==='OBSERVED_SCOPE_SCREENED'?'Проверен только наблюдавшийся объём SOAP.':'Неполный объём или требуется проверка.','warn');
 add(doc,target,'p','Полнота рынка не подтверждена. Контроль отмен не подтверждён. Это не квитанция запуска DTR и не список закупок.','notice');
 const d=add(doc,target,'dl');kv(doc,d,'Дата формирования',view.generated_at);kv(doc,d,'Время наблюдения',view.observed_at);kv(doc,d,'Свежесть',view.freshness==='STALE'?'Старше 24 часов':view.freshness==='TIMESTAMP_RECORDED'?'Время записано; актуальность не доказана':'Не подтверждена');
 const scope=add(doc,target,'dl');for(const [k,l] of [['total','Всего частей'],['verified','Проверено'],['pending','Ожидают'],['review','На проверке'],['missing','Нет данных'],['not_due','Срок не наступил'],['ready','Готовы']])kv(doc,scope,l,view.cells?.[k]);
 const counts=add(doc,target,'dl');kv(doc,counts,'Документы',view.documents);kv(doc,counts,'Выбрано',view.selected);kv(doc,counts,'Конфликты редакций',view.revision_holds);kv(doc,counts,'Отклонённые элементы',view.rejected_members);
 for(const [id,label] of [['arvectum-it','44-ФЗ'],['arvectum-it-223','223-ФЗ']]){add(doc,target,'h3',label+' · только наблюдавшийся объём');const p=view.profiles?.[id],d=add(doc,target,'dl');kv(doc,d,'Проверено',p?.screened);kv(doc,d,'В фильтре',p?.in);kv(doc,d,'Вне фильтра',p?.out)}
 const pins=add(doc,target,'dl');kv(doc,pins,'Заявленный SHA отчёта',view.report_sha256);kv(doc,pins,'SHA результата отбора',view.screened_sha256);
}
if(typeof module==='object'&&module.exports)module.exports={renderSoap};else root.SOAPPanel={renderSoap};
})(typeof globalThis==='object'?globalThis:this);
