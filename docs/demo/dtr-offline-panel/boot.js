'use strict';
const target=document.getElementById('panel'),status=document.getElementById('load-status'),file=document.getElementById('report-file');
DTRPanel.render(document,target,projectTenderDashboard(globalThis.DTR_INPUT));
file.addEventListener('change',async()=>{
 const selected=file.files?.[0];
 if(!selected)return;
 if(selected.size>262144){status.textContent='Файл слишком большой; отчёт не заменён.';return}
 try{
  const value=JSON.parse(await selected.text());
  const projected=projectTenderDashboard(value);
  DTRPanel.render(document,target,projected);status.textContent='Локальный срез открыт. Требуется проверенное происхождение; сетевой запрос не выполнялся.';
 }catch{status.textContent='Не удалось открыть отчёт; прежний срез не подтверждён заново.'}
});
