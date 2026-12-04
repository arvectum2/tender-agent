"""Read-only parity of pinned planners using bounded read-once inputs.
External admission and leases required. Not an OS sandbox or atomic filesystem snapshot.
"""
import argparse,hashlib,io,json,os,stat,subprocess,sys
from pathlib import Path
from time import perf_counter
from scripts.research import prepare_sibur_member_queue as queue

BASE='2af672dcdc3970ff78634aa4c8326422e3385aad'
CANDIDATE='e179fc6cec280b44ecbc2081661785fded52194d'
MODULES=('run_sibur_archive_members','prepare_sibur_member_index')
MAX_BYTES=128*1024**2
MAX_ITEMS=150000

def digest(raw):return hashlib.sha256(raw).hexdigest()
def encoded(value):return json.dumps(value,ensure_ascii=False,indent=2).encode('utf-8')
def identity(s):return (s.st_dev,s.st_ino,s.st_mode,s.st_size,s.st_mtime_ns,s.st_ctime_ns)

class Snapshot:
    def __init__(self,root,max_bytes=MAX_BYTES):
        self.root=Path(root).resolve();self.max_bytes=max_bytes;self.bytes=0
        self.data={};self.metadata={};self.inventory={};self.replay=False
        store=self
        class FrozenPath(type(Path())):
            def glob(self,pattern,**kw):
                if kw:raise ValueError('unexpected glob options')
                return iter(type(self)(p) for p in store.glob(Path(self),pattern))
            def lstat(self):return store.stat(Path(self))
            def stat(self,*,follow_symlinks=True):
                s=store.stat(Path(self))
                if follow_symlinks and stat.S_ISLNK(s.st_mode):raise ValueError('symlink outside comparison contract')
                return s
            def is_symlink(self):return stat.S_ISLNK(self.lstat().st_mode)
            def read_bytes(self):return store.read(Path(self))
            def read_text(self,encoding=None,errors=None,newline=None):
                with io.TextIOWrapper(io.BytesIO(self.read_bytes()),encoding=encoding or 'utf-8',errors=errors,newline=newline) as f:return f.read()
            def open(self,mode='r',*args,**kw):
                if mode!='rb' or args or kw:raise ValueError('only binary read is admitted')
                return io.BytesIO(self.read_bytes())
        self.path=FrozenPath

    def key(self,p):
        if not p.is_relative_to(self.root) or '..' in p.parts:raise ValueError('snapshot scope')
        return str(p.relative_to(self.root))
    def require_new(self):
        if self.replay:raise ValueError('baseline requested uncaptured input')
        if len(self.data)+len(self.metadata)+len(self.inventory)>=MAX_ITEMS:raise ValueError('snapshot item bound')
    def glob(self,p,pattern):
        key=(self.key(p),pattern)
        if key not in self.inventory:
            self.require_new();self.inventory[key]=tuple(str(x) for x in sorted(p.glob(pattern)))
        return self.inventory[key]
    def stat(self,p):
        key=self.key(p)
        if key not in self.metadata:
            self.require_new();self.metadata[key]=p.lstat()
        return self.metadata[key]
    def read(self,p):
        key=self.key(p)
        if key not in self.data:
            self.require_new();s=self.stat(p)
            if not stat.S_ISREG(s.st_mode) or s.st_size>self.max_bytes-self.bytes:raise ValueError('snapshot byte/regular-file bound')
            fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,'rb') as f:
                if identity(os.fstat(f.fileno()))!=identity(s):raise ValueError('input changed before read')
                raw=f.read(s.st_size+1)
                if len(raw)!=s.st_size or identity(os.fstat(f.fileno()))!=identity(s):raise ValueError('input changed during read')
            self.data[key]=raw;self.bytes+=len(raw)
        return self.data[key]
    def manifest(self):
        return {'files':{k:{'bytes':len(v),'sha256':digest(v)} for k,v in sorted(self.data.items())},'metadata':{k:identity(s) for k,s in sorted(self.metadata.items())},'inventories':[[list(k),[self.key(Path(p)) for p in v]] for k,v in sorted(self.inventory.items())]}


def load_build(repo,pin):
    if pin not in (BASE,CANDIDATE):raise ValueError('unsupported pin')
    namespaces={}
    for name in MODULES:
        path=f'scripts/research/{name}.py';source=subprocess.check_output(['git','show',f'{pin}:{path}'],cwd=repo)
        ns={'__name__':f'_parity_{name}','__file__':str(repo/path)}
        exec(compile(source,str(repo/path),'exec'),ns)
        namespaces[name]=ns
    ns=namespaces[MODULES[1]];ns['eligible']=namespaces[MODULES[0]]['eligible']
    return ns['build']


def finish(plan,priority,old,index,registry,pending,review):
    plan['priority_source']=priority
    known={h:r for h,r in old.items() if h not in index};merged={**known,**{x['sha256']:x for x in plan['review']}}
    plan['queue']={'structural_review_total':len(merged),'dp_review_total':len(review),'already_registered':len(registry),'pending_preflight_receipts':len(pending),'dp_reviews':list(review.values())}
    return plan


def trace(event):
    print(json.dumps(event),file=sys.stderr,flush=True)


def phase(name,operation):
    trace({'event':'phase_start','phase':name});t=perf_counter()
    result=operation()
    trace({'event':'phase_end','phase':name,'seconds':round(perf_counter()-t,6)})
    return result


def compare(root,repo,db,index,registry,old,pending,review,priorities,priority):
    snapshot=Snapshot(root);base=snapshot.path(snapshot.root/'sibur-archive-expansion-v86');source=snapshot.path(snapshot.root/'sibur-archive-discovery/categories/documents')
    excluded={h for h in old if h not in index}|set(review)
    shared=(db,index,10,excluded,pending,registry,priorities)
    def args_digest():return digest(encoded([db,index,registry,old,sorted(pending),review,priorities,priority,sorted(excluded),10]))
    input_sha=phase('shared_inputs_digest',args_digest);plans={};times={}
    for label,pin in [('candidate',CANDIDATE),('baseline',BASE)]:
        fn=load_build(repo,pin);t=perf_counter()
        p=phase(label+'_build',lambda:fn(base,source,*shared,**({'trace':trace} if label=='candidate' else {})))
        plans[label]=encoded(finish(p,priority,old,index,registry,pending,review));times[label]=round(perf_counter()-t,6)
        if phase(label+'_input_recheck',args_digest)!=input_sha:raise ValueError('planner mutated common inputs')
        snapshot.replay=True
        print(json.dumps({'arm':label,'seconds':times[label],'plan_sha256':digest(plans[label]),'plan_bytes':len(plans[label])}),flush=True)
    return {'schema':'sibur_full_plan_snapshot_parity_v1','baseline':BASE,'candidate':CANDIDATE,'input_sha256':input_sha,'snapshot_manifest_sha256':digest(encoded(snapshot.manifest())),'snapshot_file_count':len(snapshot.data),'snapshot_metadata_count':len(snapshot.metadata),'snapshot_bytes':snapshot.bytes,'plan_sha256':{k:digest(v) for k,v in plans.items()},'plan_bytes':{k:len(v) for k,v in plans.items()},'exact_ordered_bytes_equal':plans['baseline']==plans['candidate'],'counts':json.loads(plans['candidate'])['counts'],'seconds':times,'timing_comparable':False,'published':False,'index_authorized':False,'production_authorized':False}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True,type=Path);a=p.parse_args();root=a.root.resolve();repo=Path(__file__).resolve().parents[2]
    if queue.collector_waiting(root):raise ValueError('collector waiting')
    docs=root/'documents';base=root/'sibur-archive-expansion-v86';folder=root/'sibur-sales-map-20261115'
    index=phase('local_index',lambda:queue.local_index(docs));registry=phase('registry',lambda:json.loads((base/'member-index-registry-v1.json').read_text())['rows']);old=json.loads((base/'member-index-queue-reviews-v1.json').read_text())['rows'];pending,review=phase('preflight_receipts',lambda:queue.classify(queue.load_extraction_receipts(docs,queue_indexed=index),index))
    priority_file,priority_sha=queue.approved_queue(repo/'.agent/checkpoints/TA-SIBUR-SIONIKA-SALES-MAP-20261115.yaml',folder)
    priorities={x['external_id']:x for x in json.loads(priority_file.read_text())['rows']}
    db=phase('db_readonly',lambda:json.loads(subprocess.check_output(['docker','exec','arvectum-local-e2e-api-1','python','-c',queue.QUERY],timeout=8)))
    result=compare(root,repo,db,index,registry,old,pending,review,priorities,{'file':priority_file.name,'sha256':priority_sha});print(json.dumps(result,sort_keys=True),flush=True);return 0 if result['exact_ordered_bytes_equal'] else 2


if __name__=='__main__':raise SystemExit(main())
