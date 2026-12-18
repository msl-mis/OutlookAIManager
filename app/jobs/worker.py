"""One low-priority job per invocation. No mailbox access. No network or persistent service."""
from pathlib import Path
import sys,os,re,time,json,ctypes as c,subprocess as sp,msvcrt,tempfile
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path[:0]=[str(ROOT),str(ROOT.parent)]  # app 與安裝資料夾（local_ai）
from jobs.risk import assess,prompt,verify,render
from local_ai import bench as monitor
from contextlib import contextmanager
AI=ROOT.parent/'local_ai'

class Busy(Exception):pass
class Stopped(Exception):pass
@contextmanager
def exclusive():
    with (AI/'benchmark.lock').open('a+b') as f:
        try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise Busy()
        yield

def responsive():
    return all(t is None or 0<=t<100 for t in (monitor.latency(cls) for cls in monitor.windows.values()))
def load(a,b):return 1-(b[0]-a[0])/max(b[1]-a[1],1)
def admission(alive):
    if not alive():raise Stopped()
    if monitor.mem()<8 or not responsive():raise Busy()
    start=monitor.machine()
    time.sleep(.65)
    if load(start,monitor.machine())>.45 or not responsive():raise Busy()
    if not alive():raise Stopped()

def infer(text,alive,scratch):
    if not monitor.exe.is_file() or not monitor.model.is_file():raise FileNotFoundError()
    with exclusive():
        admission(alive)
        # The prompt contains normalized tokens only. No subject, sender, file names or free prose.
        with tempfile.TemporaryDirectory(dir=scratch,prefix='risk-') as tmp:
            path=Path(tmp)/'comparison.txt'
            path.write_text(text,encoding='utf8')
            args=[str(monitor.exe),'-m',str(monitor.model),'--offline','-ngl','0','--no-warmup','--no-repack','--prio','-1',
                  '-t','2','-tb','2','-c','2048','-b','128','-ub','128','-n','24','--temp','0','-no-cnv','--no-display-prompt','--no-escape','-f',str(path)]
            env={k:v for k,v in os.environ.items() if not k.startswith('LLAMA_')}
            env.update(TEMP=tmp,TMP=tmp,OMP_NUM_THREADS='2',HF_HUB_OFFLINE='1')
            if not alive():raise Stopped()
            p=sp.Popen(args,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.DEVNULL,cwd=AI,env=env,
                       creationflags=sp.CREATE_NO_WINDOW|sp.BELOW_NORMAL_PRIORITY_CLASS)
            try:
                t=time.monotonic()
                start=monitor.machine()
                slow=hot=0
                while p.poll() is None:
                    if not alive():raise Stopped()
                    if time.monotonic()-t>35:raise TimeoutError()
                    if monitor.mem()<6:raise Busy()
                    slow=0 if responsive() else slow+1
                    sample=monitor.machine()
                    if sample[1]-start[1]>1000000:
                        hot=hot+1 if load(start,sample)>.78 else 0
                        start=sample
                    if slow>=2 or hot>=3:raise Busy()
                    time.sleep(.4)
                if p.returncode:raise RuntimeError('inference')
                return p.stdout.read(2048).decode('utf8','replace').split('[end of text]')[0].strip()
            finally:
                if p.poll() is None:p.kill();p.wait()
                p.stdout.close()

def atomic(path,text):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(text,encoding='utf-8-sig')
    temp.replace(path)
def run(queue,out,alive):
    jobs=sorted(queue.glob('*.json'),key=lambda x:x.stat().st_mtime)
    processed=0
    for path in jobs:
        if not re.fullmatch(r'\d{4}-\d\d-\d\d_\d{6}-[0-9A-Fa-f]{16}\.json',path.name):continue
        day,stem=path.stem.split('_')
        dest=out/day/(stem+'-6D.txt')
        try:
            job=json.loads(path.read_text('utf-8-sig'))
            if job.get('next',0)>time.time():continue
            candidates,alerts,signals=assess(job)
            query=None  # Standalone distribution uses offline rules only.
        except Exception:
            atomic(dest,'6D 待確認｜證據格式無法核對，請查看原信和附件。')
            path.replace(path.with_suffix('.review'))
            return 3
        if not alive():return 0
        pending=False
        answer=''
        if not query:
            status='沒有足夠的同項可比數值，或品項對應不明。僅作規則核對，未啟動模型。'
        else:
            try:
                answer=infer(query,alive,queue)
                status=verify(answer,candidates)
            except Stopped:return 0
            except Busy:
                retries=job.get('retries',0)+1
                pending=retries<5
                if pending:
                    job.update(retries=retries,next=time.time()+90)
                    atomic(path,json.dumps(job,ensure_ascii=False))
                    status='資源忙碌，模型延後重試。先列規則核對結果。'
                else:status='多次資源忙碌，本次僅列規則結果，請人工確認。'
            except TimeoutError:status='模型超過 35 秒已停止，僅列規則結果。'
            except Exception:status='模型未能完成，僅列規則結果。'
        atomic(dest,render(job,candidates,alerts,status))
        if job.get('history') and job.get('historyStore'):
            try:
                from archive.history import handle,DB
                dbpath=DB if queue==HERE/'queue' else queue/'history-test.sqlite3'
                report,internal=handle(job,dbpath)
                job['internalHistory']=internal
            except Exception:
                report='6F 索引暫時無法核對，請查原始資料。'
            try:atomic(out/day/(stem+'-6F.txt'),report)
            except OSError:pass
        if job.get('smart') and re.fullmatch('[a-f0-9]{32}',job.get('ticket','')):
            ticket=job['ticket']
            try:
                from drafts.draft import prepare
                result=prepare(job,candidates,alerts,answer)
            except Exception:
                result={'error':'review'}
            atomic(queue/(ticket+'.ready'),json.dumps(dict(result,ticket=ticket),ensure_ascii=False))
            if pending:
                del job['smart'],job['ticket']
                atomic(path,json.dumps(job,ensure_ascii=False))
        if not pending:path.unlink()
        processed+=1
        if query or processed>=20:return 2 if pending else 0
    return 0

def main():
    kernel=monitor.K
    kernel.OpenProcess.restype=c.c_void_p
    parent=kernel.OpenProcess(0x100000,False,os.getppid())
    if not parent:return 4
    handle=c.c_void_p(parent)
    def alive():return kernel.WaitForSingleObject(handle,0)==258
    try:
        test=sys.argv[1:] == ['--mock']
        queue=ROOT.parent/'work/mock6d' if test else HERE/'queue'
        out=ROOT.parent/'work/mock6a' if test else ROOT/'rfq/摘要'
        with (queue/'worker.lock').open('a+b') as guard:
            try:msvcrt.locking(guard.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:return 0
            return run(queue,out,alive)
    finally:kernel.CloseHandle(handle)
if __name__=='__main__':sys.exit(main())

