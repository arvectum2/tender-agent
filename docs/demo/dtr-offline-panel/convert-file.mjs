// Explicit local files only, no service, no automatic source discovery.
import fs from 'node:fs';
import {convertAdmittedReport} from './report-converter.mjs';
const MAX=1024*1024;
try{
 if(process.argv.length!==4)throw Error();
 const [source,destination]=process.argv.slice(2);
 const fd=fs.openSync(source,fs.constants.O_RDONLY|fs.constants.O_NOFOLLOW|(fs.constants.O_NONBLOCK??0));
 let b;
 try{const a=fs.fstatSync(fd);if(!a.isFile()||a.size>MAX)throw Error();b=Buffer.alloc(a.size+1);let n=0;while(n<b.length){const k=fs.readSync(fd,b,n,b.length-n,null);if(!k)break;n+=k}const z=fs.fstatSync(fd);if(n!==a.size||a.size!==z.size||a.mtimeMs!==z.mtimeMs||a.ino!==z.ino||a.dev!==z.dev)throw Error();b=b.subarray(0,n)}finally{fs.closeSync(fd)}
 const result=convertAdmittedReport(JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(b)));
 const out=JSON.stringify(result,null,2)+'\n';
 fs.writeFileSync(destination,out,{flag:'wx',mode:0o600});
 console.log('CONVERTED_SANITIZED_INPUT');
}catch{console.error('CONVERSION_REFUSED');process.exitCode=2}
