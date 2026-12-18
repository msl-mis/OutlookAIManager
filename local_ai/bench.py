"""Offline, synthetic-only Windows workload. No mailbox or workbook APIs."""
import ctypes as c,subprocess as sp,sys,time,os,statistics as stats,re,json,math,hashlib
from pathlib import Path
root=Path(__file__).resolve().parent
model=root/'Qwen3-4B-Q4_K_M.gguf'
exe=root/'runtime/llama-completion.exe'
K=c.WinDLL('kernel32')
U=c.WinDLL('user32')
P=c.c_void_p
Q=c.c_ulonglong
U.FindWindowW.argtypes=[c.c_wchar_p,c.c_wchar_p]
U.FindWindowW.restype=P
U.SendMessageTimeoutW.argtypes=[P,c.c_uint,P,P,c.c_uint,c.c_uint,P]
U.SendMessageTimeoutW.restype=P
windows={'Outlook':'rctrl_renwnd32','Excel':'XLMAIN'}
def latency(cls):
    hwnd=U.FindWindowW(cls,None)
    if not hwnd:return None
    t=time.perf_counter()
    # WM_NULL only. Never obtain window titles, selections, cell values or mail.
    ok=U.SendMessageTimeoutW(hwnd,0,None,None,2,250,None)
    return round(1000*(time.perf_counter()-t),2) if ok else -1
def mem():
    m=(Q*8)()
    m[0]=64
    if not K.GlobalMemoryStatusEx(m):raise OSError()
    return round(m[2]/2**30,2)
def machine():
    a,b,d=Q(),Q(),Q()
    if not K.GetSystemTimes(c.byref(a),c.byref(b),c.byref(d)):raise OSError()
    return a.value,b.value+d.value
def process(p):
    tm=(Q*4)()
    h=P(int(p._handle))
    if not K.GetProcessTimes(h,*[c.byref(tm,j*8) for j in range(4)]):raise OSError()
    m=(Q*10)()
    m[0]=80
    if not K.K32GetProcessMemoryInfo(h,m,80):raise OSError()
    return (tm[2]+tm[3])/1e7, m[1]/2**30
def p95(a):
    return sorted(a)[math.ceil(len(a)*.95)-1] if a else None
def heartbeat():
    try:return (root.parent/'app/core/health.json').stat().st_mtime
    except OSError:return 0
def observe(p=None,seconds=12):
    start=time.monotonic()
    cpu=machine()
    available=[]
    apps={k:[] for k in windows}
    delay=[]
    peak=0
    beats=[]
    last=heartbeat()
    stop=''
    while time.monotonic()-start<seconds:
        if p and p.poll() is not None:break
        a=mem()
        available.append(a)
        for k,cls in windows.items():
            elapsed=latency(cls)
            if elapsed is not None:
                apps[k].append(elapsed)
                if apps[k][-2:]==[-1,-1]:stop=k+' 連續沒有及時回應'
        if a<6:stop='可用記憶體低於 6 GiB'
        if stop:break
        stamp=heartbeat()
        if stamp>last:
            if last:beats.append(round(stamp-last,2))
            last=stamp
        if p:peak=max(peak,process(p)[1])
        t=time.perf_counter()
        time.sleep(.25)
        delay.append(round((time.perf_counter()-t-.25)*1000,2))
    duration=time.monotonic()-start
    i,total=machine()
    if p and p.poll() is None:
        p.kill()
        p.wait()
        stop=stop or '超過推論時間限制'
    if stop:raise RuntimeError(stop)
    result=dict(seconds=round(duration,2),cpu_pct=round(100*(1-(i-cpu[0])/max(total-cpu[1],1)),1),
        min_free_gib=min(available),timer_delay_p95_ms=p95(delay),scan_intervals=beats)
    if p:
        sec,finalpeak=process(p)
        result.update(model_cpu_pct=round(100*sec/duration/os.cpu_count(),1),peak_working_set_gib=round(max(peak,finalpeak),2))
    for k,arr in apps.items():
        good=[a for a in arr if a>=0]
        result[k]=dict(n=len(arr),timeouts=len(arr)-len(good),p95_ms=p95(good))
    return result

def trial(threads,prompt):
    args=[str(exe),'-m',str(model),'--offline','-ngl','0','--no-warmup','--no-repack','--prio','-1','-t',str(threads),'-tb',str(threads),'-c','2048','-b','128','-ub','128','-n','96','--temp','0','-no-cnv','--no-display-prompt','--no-escape','-f',str(root/prompt)]
    env={k:v for k,v in os.environ.items() if not k.startswith('LLAMA_')}
    env.update(OMP_NUM_THREADS=str(threads),HF_HUB_OFFLINE='1',TMP=str(root),TEMP=str(root))
    if mem()<8:raise RuntimeError('可用記憶體低於 8 GiB，略過本次測試')
    with (root/'benchmark.log').open('wb') as err:
        p=sp.Popen(args,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=err,env=env,cwd=root,
                   creationflags=sp.CREATE_NO_WINDOW|sp.BELOW_NORMAL_PRIORITY_CLASS)
        try:
            r=observe(p,65)
            answer=p.stdout.read().decode('utf8','replace').split('[end of text]')[0].strip()
            if p.returncode!=0:raise RuntimeError('模型未完成，請檢查 benchmark.log')
        finally:
            if p.poll() is None:p.kill();p.wait()
    log=(root/'benchmark.log').read_text('utf8','replace')
    rates=re.findall(r'([\d.]+) tokens per second',log)
    r.update(threads=threads,answer=answer,tokens_per_s=float(rates[-1]) if rates else None)
    return r

def main():
    desktop='--desktop' in sys.argv
    target=root/('office_result.json' if desktop else 'benchmark.json')
    print('僅測試模擬詢價。請保持 Outlook 和 Excel 開啟，可照常使用。',flush=True)
    if desktop and any(latency(v) is None for v in windows.values()):
        print('請在同一桌面開啟傳統 Outlook 主視窗及 Excel 空白活頁簿，再執行測試。')
        return 2
    print('記錄未執行模型時的基準值…',flush=True)
    data={'date':time.strftime('%Y-%m-%d %H:%M:%S'),'baseline':observe(),'trials':[]}
    for threads,prompt in ([(2,'sample.txt'),(2,'second.txt')] if desktop else [(2,'sample.txt'),(3,'sample.txt'),(2,'second.txt')]):
        print(f'測試 {threads} 執行緒…',flush=True)
        r=trial(threads,prompt)
        data['trials'].append(r)
        print(r['seconds'],'秒，模型 CPU',r['model_cpu_pct'],'%，峰值',r['peak_working_set_gib'],'GiB',flush=True)
    for app in windows:
        rows=[r[app] for r in [data['baseline']]+data['trials']]
        base=rows[0]['p95_ms']
        status='資料不足'
        if any(x['timeouts'] for x in rows):status='發生逾時，需核對'
        elif all(x['n']>=15 for x in rows):
            after=max(x['p95_ms'] for x in rows[1:])
            status='主視窗回應未見明顯下降' if after<100 and after-base<50 else '回應變慢，需核對'
            print(app,'基準與負載 P95',base,after,'ms')
        print(app,status)
        data[app]=status
    target.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    print('報告已存至',target)
    return 0
if __name__=='__main__':
    import msvcrt
    with (root/'benchmark.lock').open('a+b') as guard:
        try:msvcrt.locking(guard.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:sys.exit('已有模型測試執行中，請稍後再試。')
        sys.exit(main())

