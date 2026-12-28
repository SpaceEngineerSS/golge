import sys,os,tempfile,time,threading,types,pathlib,json,zipfile,hashlib,random
os.environ["GOLGE_DATA_DIR"]=tempfile.mkdtemp()+"/d"
sys.path.insert(0,"/home/claude/colab"); import aws_first as A
from astropy.table import Table
from golge.data import cache,mast; from golge.campaign import fetch; from golge.net import EndpointError
import golge.net as N
A.KEEP=pathlib.Path(tempfile.mkdtemp())/"ahead"
RS=time.sleep; A.time=types.SimpleNamespace(sleep=lambda s:RS(min(s,.02)),monotonic=lambda:time.monotonic()*200,strftime=time.strftime,gmtime=time.gmtime)
n={};L=threading.Lock();direct=[]
def body(u): return ("B"+u.rsplit("/",1)[-1]).encode()
def fake(url,params=None,**k):
    if threading.current_thread() is threading.main_thread(): direct.append((url,params))
    if params:
        s=params["prefix"].split("tglc/s")
        if "/tglc/" in params["prefix"] and s[1][:4]>="0053": return b'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"/>'
        name=[x for x in ALL if x[0]==params["prefix"]][0][1]
        return f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><Contents><Key>{params["prefix"]}{name}</Key><ETag>"{hashlib.md5(body(name)).hexdigest()}"</ETag></Contents></ListBucketResult>'.encode()
    with L: n[url]=c=n.get(url,0)+1
    RS(.01)
    if "archive.stsci" in url and ("_1_" in url and c<12 or c<3): raise EndpointError(url,503,"busy")
    return body(url)
A.get=fake; cache.check_fits_bytes=cache.check_fits_file=lambda *a:None
q={}
class C:
    _session=__import__("requests").Session()
    def query_criteria(self,**k):
        t=k["target_name"]; q[t]=q.get(t,0)+1
        if q[t]<2: raise __import__("requests").ReadTimeout("silent")
        if t=="6": return Table({"target_name":["6"],"obsid":["o6"]})[:0]
        return Table({"target_name":[t],"obsid":["o"+t]})
    def get_product_list(self,o):
        t=str(o["target_name"][0]); return Table({"parent_obsid":["o"+t],"dataURI":[f"mast:HLSP/qlp/s0040/{t}/hlsp_qlp_{t}_llc.fits"],"productFilename":[f"hlsp_qlp_{t}_llc.fits"]})
A.ObservationsClass=C
u={t:[("TGLC",f"{A.SRC}s{s:04d}/{t}/hlsp_tglc_{t}_{s}.fits") for s in (40,53,55)] for t in range(8)}
P="mast/hlsp/"
ALL=[(f"{P}tglc/s0040/{t}/",f"hlsp_tglc_{t}_40.fits") for t in range(8)]+[(f"{P}qlp/s0040/{t}/",f"hlsp_qlp_{t}_llc.fits") for t in range(8)]
A.patch(); S=A.load("/tmp/g/repo/scripts/p4_fold2_colab_fetch.py")
fetch.write_tables=lambda t,d,o:(types.SimpleNamespace(num_rows=1),types.SimpleNamespace(num_rows=1),[])
out=pathlib.Path(tempfile.mkdtemp()); (out/"stars").mkdir()
order=[]
class St(dict):
    def __setitem__(s,k,v): order.append(k); super().__setitem__(k,v)
todo=[(t,4) for t in range(8)]
ses=types.SimpleNamespace(plan=types.SimpleNamespace(todo=todo),stars=St({0:{}}),check=lambda:None,lock=threading.Lock(),out=out)
S.scratch_cache(); S.download(ses,u); assert ses.plan.todo is todo
for t in range(1,8):
    z=zipfile.ZipFile(out/"stars"/f"tic{t}.zip"); f=[x for x in z.namelist() if x.endswith(".fits")]
    assert len(f)==(3 if t==6 else 4),f
    rec=json.loads(z.read("record.json")); exp=([] if t==6 else [["QLP",f"hlsp_qlp_{t}_llc.fits"]])+[["TGLC",x.rsplit("/",1)[1]] for _,x in u[t]]
    assert rec["order"]==exp,rec["order"]
    for x in f:
        s=json.loads(z.read(x+".provenance.json")); assert z.read(x)==body(x)
        assert ("amazonaws" in s["source_url"])==(not("_53" in x or "_55" in x)) and ("mirror_of" in s)==("amazonaws" in s["source_url"])
assert not any("tglc_0_" in x for x in n); print("ok order",order,"requests from the main thread",len(direct),"left",len(A.BODY))
