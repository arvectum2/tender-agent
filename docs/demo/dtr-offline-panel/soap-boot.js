'use strict';
(function(){
const soap=document.getElementById('soap-panel'),input=document.getElementById('soap-file'),status=document.getElementById('soap-load-status');
SOAPPanel.renderSoap(document,soap,null);
input.addEventListener('change',async()=>{
 const file=input.files?.[0];if(!file)return;
 if(file.size>5242880){status.textContent='Слишком большой файл. Предыдущий SOAP-срез сохранён.';return}
 try{const view=projectSoapEvidence(JSON.parse(await file.text()));SOAPPanel.renderSoap(document,soap,view);status.textContent='Локальный SOAP-срез открыт; происхождение не проверяется в браузере.'}
 catch{status.textContent='SOAP-отчёт отклонён. Предыдущий срез сохранён.'}
});
})();
