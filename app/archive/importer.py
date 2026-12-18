"""Local history import. All input over stdin. All output is structured data or counts."""
import sys,json,os
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[2])]
from archive.history import *
from rfq.rfq import analyze,REQUEST,CANCEL
from attachments.gate import mode
from habits.habits import authored
from local_ai import bench
import time

def accept(item):
    if item.get('origin')!='external' or not item.get('direct') or item.get('blocked') or item.get('truncated'):return
    s=item['subject']
    text=authored(item['body'])
    if hit(CANCEL,s+' '+text):return
    if not hit(REQUEST+'|報價需求|詢報價|询报价|quotation request',s+'\n'+text):return
    if not mode(dict(item,attachments=1),authored,True):return
    r=analyze(item,authored,technical=True)
    if not r:return
    meta=context(item['address'],s,item.get('thread'),item['time'],source='歷史詢價')
    if not meta:return
    return {'history':meta,'fields':r['fields'],'partial':bool(r['warnings'] and any('否定' in w or '較多' in w for w in r['warnings']))}

def idle_seconds():
    # Only elapsed idle time. No keys, mouse positions or active-window data.
    import ctypes as c
    state=(c.c_uint32*2)(8,0)
    if not c.windll.user32.GetLastInputInfo(state):return 0
    return ((c.windll.kernel32.GetTickCount()-state[1]) & 0xffffffff)/1000

def available():
    if bench.mem()<8 or idle_seconds()<8:return False
    a=bench.machine()
    for attempt in range(2):
        if attempt:time.sleep(.55)
        for cls in bench.windows.values():
            t=bench.latency(cls)
            if t is not None and not 0<=t<60:return False
    b=bench.machine()
    return idle_seconds()>=8 and 1-(b[0]-a[0])/max(1,b[1]-a[1])<.35
def main():
    cmd=sys.argv[1]
    if cmd=='check':print('1' if available() else '0');return
    if cmd=='filter':
        item=json.load(sys.stdin)
        print(json.dumps(accept(item),ensure_ascii=True))
        return
    if cmd=='save':
        data=json.load(sys.stdin)
        store=data['store']
        assert re.fullmatch('[a-fA-F0-9]{64}',store)
        dbpath=ROOT.parent/'work/mock6f/import.sqlite3' if '--mock' in sys.argv else DB
        dbpath.parent.mkdir(parents=True,exist_ok=True)
        x=build(data['job'])
        with closing(connect(dbpath)) as db,db:
            save(db,store,x)
        print('ok')
if __name__=='__main__':main()

