"""Source-bound archive pilot. Never unpack paths to the filesystem or write DB."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import resource
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

MAX_MEMBER=25*1024**2
MAX_TOTAL=100*1024**2
MAX_ENTRIES=512
SEVEN='/opt/homebrew/bin/7z'
ALLOWED={'.docx','.xlsx','.pptx','.pdf','.doc','.xls','.xlsm','.xlsb','.ppt','.txt','.xml','.jpg','.png','.tif','.jpeg','.zip','.7z','.rar'}

class Review(ValueError): pass

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def safe_name(name):
    parts=name.replace('\\','/').split('/')
    if not name or name.startswith(('/','\\','-','@')) or any(ord(c)<32 for c in name) or re.match(r'^[A-Za-z]:',name) or '..' in parts:
        raise Review('unsafe member name')
    return name

def validate(rows):
    if len(rows)>MAX_ENTRIES:raise Review('member count cap')
    names=set(); total=0
    for name,size in rows:
        safe_name(name)
        if name in names:raise Review('duplicate member name')
        names.add(name)
        if not 0<=size<=MAX_MEMBER:raise Review('member size cap')
        total+=size
    if total>MAX_TOTAL:raise Review('expanded size cap')
    return rows

def zip_rows(z):
    rows=[]
    if len(z.infolist())>MAX_ENTRIES:raise Review("member count cap")
    for i in z.infolist():
        safe_name(i.filename)
        if i.flag_bits&1 or stat.S_ISLNK(i.external_attr>>16):raise Review('encrypted or symlink member')
        if not i.is_dir():rows.append((i.filename,i.file_size))
    return validate(rows)

def seven_rows(path):
    # Bounded metadata listing. No member is ever written by 7z to a path.
    with tempfile.TemporaryFile() as f:
        limited_run([SEVEN,'l','-slt','-sccUTF-8','-p__NO_PASSWORD__','--',str(path)], f, 2*1024**2)
        f.seek(0); text=f.read().decode('utf-8','strict')
    if '\n----------\n' not in text:raise Review('unrecognized listing')
    rows=[]
    blocks=text.split("\n----------\n",1)[1].strip().split("\n\n")
    if len(blocks)>MAX_ENTRIES:raise Review("member count cap")
    for block in text.split('\n----------\n',1)[1].strip().split('\n\n'):
        fields={}
        for line in block.splitlines():
            if ' = ' not in line:raise Review('ambiguous listing')
            k,v=line.split(' = ',1)
            if k in fields:raise Review('duplicate listing field')
            fields[k]=v
        if not fields:continue
        name=safe_name(fields['Path']); attr=fields.get('Attributes','')
        if fields.get('Encrypted')!='-' or any('Link' in k for k in fields) or 'l' in attr.split(' ')[-1][:1]:raise Review('encrypted or link member')
        if fields.get('Folder')=='+' or attr.startswith('D'):continue
        if not fields.get('Size','').isdigit():raise Review('unknown size')
        rows.append((name,int(fields['Size'])))
    return validate(rows)

def limited_run(args, output, cap):
    def limits():
        resource.setrlimit(resource.RLIMIT_FSIZE,(cap,cap))
        resource.setrlimit(resource.RLIMIT_CPU,(20,20))
    try:
        p=subprocess.run(args,stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.DEVNULL,timeout=25,preexec_fn=limits,check=False)
    except subprocess.TimeoutExpired as e:raise Review('archive tool timeout') from e
    if p.returncode:raise Review('archive tool failed')

def read_seven(p,name,size):
    with tempfile.TemporaryFile() as f:
        limited_run([SEVEN,'x','-so','-spd','-y','-p__NO_PASSWORD__','--',str(p),name],f,MAX_MEMBER+1)
        f.seek(0);raw=f.read(MAX_MEMBER+1)
    if len(raw)!=size:raise Review('member size mismatch')
    return raw

def verify_membership(parent, parent_sha, parent_size, child, child_sha, child_size, name):
    """Prove the exact member exists in the pinned archive, not just a JSON claim."""
    from src.modules.tender_connectors.sibur.archive_parser import _read_original

    def pinned(path, digest, size, error):
        if (type(size) is not int or not 0 < size <= MAX_MEMBER
                or not isinstance(digest, str) or not re.fullmatch('[a-f0-9]{64}',digest)
                or path.stem != digest or path.parent.is_symlink()):
            raise ValueError(error)
        raw = _read_original(path, MAX_MEMBER, error)
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(error)
        return raw

    raw = pinned(parent,parent_sha,parent_size,'root archive integrity or nested archive identity mismatch')
    expected = pinned(child,child_sha,child_size,'chain member identity mismatch')
    if not isinstance(name,str):
        raise Review('invalid member name')
    safe_name(name)
    if parent.suffix == '.zip':
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if (name,child_size) not in zip_rows(z):
                raise Review('archive membership mismatch')
            with z.open(name) as stream:
                extracted = stream.read(MAX_MEMBER+1)
    elif parent.suffix in {'.7z','.rar'}:
        # The extractor only sees a private byte-pinned copy, never a mutable source path.
        with tempfile.TemporaryDirectory(prefix='sibur-member-') as tmp:
            snapshot=Path(tmp)/parent.name
            with snapshot.open('xb') as f:
                f.write(raw)
            snapshot.chmod(0o400)
            if (name,child_size) not in seven_rows(snapshot):
                raise Review('archive membership mismatch')
            extracted=read_seven(snapshot,name,child_size)
            if pinned(snapshot,parent_sha,parent_size,'archive snapshot changed') != raw:
                raise Review('archive snapshot changed')
    else:
        raise Review('unsupported parent archive')
    if extracted != expected:
        raise Review('archive membership bytes mismatch')


def inspect(receipt, root, dest):
    p=root/receipt['file']
    if p.parent!=root or p.is_symlink() or p.stem!=receipt['sha256'] or p.stat().st_size!=receipt['bytes'] or sha(p)!=receipt['sha256']:raise ValueError('original integrity mismatch')
    if p.suffix not in {'.zip','.7z','.rar'}:raise Review('unsupported archive')
    z=zipfile.ZipFile(p) if p.suffix=='.zip' else None
    try:
        rows=zip_rows(z) if z else seven_rows(p); result=[]
        for name,size in rows:
            ext=PurePosixPath(name.replace('\\','/')).suffix.lower()
            if ext not in ALLOWED:result.append({'name':name,'bytes':size,'status':'format_review'});continue
            if z:
                with z.open(name) as f:raw=f.read(MAX_MEMBER+1)
            else:raw=read_seven(p,name,size)
            if len(raw)!=size:raise Review('member size mismatch')
            h=hashlib.sha256(raw).hexdigest(); target=dest/(h+ext)
            if target.is_symlink():raise ValueError('member symlink')
            if not target.exists():
                with target.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
            if sha(target)!=h:raise ValueError('member integrity mismatch')
            result.append({'name':name,'bytes':size,'sha256':h,'file':target.name,'status':'captured_member'})
        return {'archive_sha256':receipt['sha256'],'url':receipt['url'],'references':receipt['references'],'status':'inspected','members':result}
    finally:
        if z:z.close()

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);a=p.parse_args();os.umask(0o077);root=a.root.resolve();dest=root/'members';dest.mkdir(exist_ok=True,mode=0o700)
    for f in sorted(root.glob('*.json')):
        if not re.fullmatch('[a-f0-9]{64}',f.stem):continue
        rc=json.loads(f.read_text()); out=dest/(f.stem+'.inspection.json')
        if rc.get('status')!='captured' or out.exists():continue
        try:result=inspect(rc,root,dest)
        except (Review,zipfile.BadZipFile) as e:result={'archive_sha256':rc['sha256'],'url':rc['url'],'references':rc['references'],'status':'review','reason':str(e)}
        with out.open('x') as stream:json.dump(result,stream,ensure_ascii=False,indent=2);stream.flush();os.fsync(stream.fileno())
        print(rc['format'],result['status'],len(result.get('members',[])),result.get('reason',''),flush=True)
if __name__=='__main__':main()
