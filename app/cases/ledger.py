"""Phase 7A. Incremental, local SQLite ledger; no Outlook API and no mail text."""
from pathlib import Path
import json, re, hashlib, sys, sqlite3
from datetime import datetime
from contextlib import closing
ROOT=Path(__file__).resolve().parent
DB=ROOT/'cases.sqlite3'
progress=None
if (ROOT.parent/'analysis/progress.py').is_file():
    sys.path.insert(0,str(ROOT.parent/'analysis'))
    import progress
def digest(value):
    return hashlib.sha256(value.encode('utf8')).hexdigest().upper()
def hashed(s):
    return s.upper() if isinstance(s,str) and re.fullmatch('[a-fA-F0-9]{64}',s) else None
def date(s):
    if isinstance(s,str) and re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d',s):
        try:return datetime.fromisoformat(s).isoformat()
        except ValueError:pass
def ident(s):
    if not hashed(s):raise ValueError('missing identifier')
    return hashed(s)
def bind(conn,store):
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("PRAGMA cache_size=-1024")
    if conn.execute('pragma user_version').fetchone()[0] not in (0,1):raise ValueError('schema')
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS account(id INTEGER PRIMARY KEY CHECK(id=1),store TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS inbox(
      source TEXT PRIMARY KEY,stable TEXT,subject_hash TEXT,received TEXT,sender TEXT,mid TEXT,
      reply_to TEXT,conversation TEXT,internal INTEGER,explicit_to INTEGER,attachments TEXT);
    CREATE INDEX IF NOT EXISTS reply_parent ON inbox(reply_to);
    CREATE TABLE IF NOT EXISTS cases(
      id TEXT PRIMARY KEY,source TEXT UNIQUE NOT NULL REFERENCES inbox(source),opened TEXT,kind TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS outgoing(
      id TEXT PRIMARY KEY,case_id TEXT NOT NULL REFERENCES cases(id),
      role TEXT CHECK(role in ('B','C','E')),team TEXT,stage TEXT,created TEXT,
      draft TEXT,sent TEXT,mid TEXT,conversation TEXT);
    CREATE INDEX IF NOT EXISTS outgoing_mid ON outgoing(mid);
    CREATE INDEX IF NOT EXISTS outgoing_case ON outgoing(case_id);
    CREATE TABLE IF NOT EXISTS recipients(item TEXT REFERENCES outgoing(id),address TEXT,PRIMARY KEY(item,address));
    CREATE TABLE IF NOT EXISTS events(item TEXT REFERENCES outgoing(id),stage TEXT,at TEXT,PRIMARY KEY(item,stage));
    CREATE VIEW IF NOT EXISTS links_d AS
      SELECT o.case_id,o.id parent,i.source child,i.received,
         'In-Reply-To + recipient + time' evidence
      FROM inbox i JOIN outgoing o ON i.reply_to=o.mid
      JOIN recipients r ON r.item=o.id AND r.address=i.sender
      WHERE o.role='C' AND o.stage='sent' AND i.internal=1 AND i.explicit_to=1
        AND o.sent IS NOT NULL AND i.received>=o.sent
        AND (SELECT count(*) FROM outgoing x WHERE x.mid=o.mid)=1
        AND NOT EXISTS(SELECT 1 FROM cases x WHERE x.id=o.case_id AND x.source=i.source);
    CREATE VIEW IF NOT EXISTS timeline AS
      SELECT c.id case_id,'A' role,c.source item,NULL parent,c.opened at,'received' stage FROM cases c
      UNION ALL SELECT o.case_id,o.role,o.id,c.source,coalesce(o.sent,o.created),o.stage
        FROM outgoing o JOIN cases c ON c.id=o.case_id
      UNION ALL SELECT case_id,'D',child,parent,received,'待確認' FROM links_d;
    CREATE VIEW IF NOT EXISTS tracking AS
      SELECT c.id,c.kind,c.opened,
      CASE
       WHEN EXISTS(SELECT 1 FROM outgoing WHERE case_id=c.id AND role='E' AND stage='sent') THEN '正式回覆已寄，結果待確認'
       WHEN EXISTS(SELECT 1 FROM outgoing WHERE case_id=c.id AND role='E' AND stage='verified') THEN '正式回覆待審'
       WHEN EXISTS(SELECT 1 FROM links_d WHERE case_id=c.id) THEN '有內部回信，內容待確認'
       WHEN EXISTS(SELECT 1 FROM outgoing WHERE case_id=c.id AND role='C' AND stage='sent' AND mid IS NULL) THEN '已轉發，回信關聯待確認'
       WHEN EXISTS(SELECT 1 FROM outgoing WHERE case_id=c.id AND role='C' AND stage='sent') THEN '已轉發，回覆待確認'
       WHEN EXISTS(SELECT 1 FROM outgoing WHERE case_id=c.id AND role='B' AND stage='sent') THEN '已回覆，後續待確認'
       ELSE '待確認' END status
      FROM cases c;
    PRAGMA user_version=1;
    """)
    conn.execute('INSERT OR IGNORE INTO account VALUES(1,?)',(ident(store),))
    if conn.execute('SELECT store FROM account').fetchone()[0]!=ident(store):raise ValueError('mailbox mismatch')
def add(conn,store,k,x):
    src=ident(k)
    meta=x.get('caseEvidence') or {}
    stamp=date(meta.get('received'))
    conn.execute("""INSERT INTO inbox VALUES(?,?,?,?,?,?,?,?,?,?,?)
      ON CONFLICT(source) DO UPDATE SET
      received=coalesce(inbox.received,excluded.received),sender=coalesce(inbox.sender,excluded.sender),
      mid=coalesce(inbox.mid,excluded.mid),reply_to=coalesce(inbox.reply_to,excluded.reply_to),
      conversation=coalesce(inbox.conversation,excluded.conversation),internal=coalesce(inbox.internal,excluded.internal),
      explicit_to=coalesce(inbox.explicit_to,excluded.explicit_to),attachments=coalesce(inbox.attachments,excluded.attachments)""",
      (src,hashed(x.get('stable')),hashed(x.get('subjectHash')),stamp,hashed(meta.get('sender')),
       hashed(meta.get('mid')),hashed(meta.get('parent')),hashed(meta.get('conversation')),
       int(meta.get('internal') is True) if meta else None,int(meta.get('direct') is True) if meta else None,hashed(x.get('smartFiles'))))
    actions=x.get('actions') or []
    if not actions and not x.get('draftTicket'):return
    cid=digest('case|'+store+'|'+src)
    kind='詢價' if x.get('rfqStatus') else '其他待核對'
    conn.execute("INSERT OR IGNORE INTO cases VALUES(?,?,?,?)",(cid,src,stamp,kind))
    for op in actions:
        role={'reply':'B','forward':'C','final':'E'}.get(op.get('kind'))
        if not role or not op.get('token'):continue
        oid=digest('op|'+op['token'])
        prev=conn.execute('SELECT case_id,role,stage FROM outgoing WHERE id=?',(oid,)).fetchone()
        if prev and prev[:2]!=(cid,role):raise ValueError('duplicate tracking token')
        stage=op.get('phase')
        if stage not in ('preparing','saved','moved','verified','sent'):stage='unknown'
        team=op.get('team') if op.get('team') in ('工程','品保','生管') else None
        info=op.get('sentEvidence') or {}
        created=date(op.get('started'))
        sent=(date(info.get('time')) or date(op.get('sentTime')) or date(f"{op.get('sentDay')}T{op.get('sentTime')}")) if stage=='sent' else None
        if stage=='sent' and (not sent or (created and sent<created)):stage='unknown';sent=None
        if prev and prev[2]=='sent' and stage!='sent':continue
        conn.execute("""INSERT INTO outgoing VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
          stage=excluded.stage,draft=coalesce(excluded.draft,outgoing.draft),sent=coalesce(outgoing.sent,excluded.sent),
          mid=coalesce(outgoing.mid,excluded.mid),conversation=coalesce(outgoing.conversation,excluded.conversation)""",
          (oid,cid,role,team,stage,created,hashed(op.get('draftId')),sent,hashed(info.get('mid')) if sent else None,hashed(info.get('conversation'))))
        if sent:
            for person in info.get('people') or []:
                if hashed(person):conn.execute('INSERT OR IGNORE INTO recipients VALUES(?,?)',(oid,hashed(person)))
        conn.execute('INSERT OR IGNORE INTO events VALUES(?,?,?)',(oid,'created',created))
        conn.execute('INSERT OR IGNORE INTO events VALUES(?,?,?)',(oid,stage,sent or date(op.get('verifiedAt'))))
coverage7=None
if progress and (ROOT.parent/'coverage/compare.py').is_file():
    sys.path.insert(0,str(ROOT.parent))
    from coverage import compare as coverage7
def sync(data,path=DB):
    store=ident(data['store'])
    with closing(sqlite3.connect(path,timeout=0.4)) as conn,conn:
        if progress:progress.setup(conn)
        if coverage7:coverage7.setup(conn)
        bind(conn,store)
        for k,x in data['records'].items():
            add(conn,store,k,x)
            if progress:progress.record(conn,ident(k),x,digest)
            if coverage7:coverage7.record(conn,ident(k),x)
        extra=progress.totals(conn) if progress else {}
        if coverage7:extra.update(coverage7.refresh(conn))
        if not data.get('with7b'):extra={}
        counts=dict(conn.execute('SELECT role,count(*) FROM timeline GROUP BY role'))
        return dict(rows=conn.execute('SELECT count(*) FROM inbox').fetchone()[0],
                    **extra,**{k:counts.get(k,0) for k in 'ABCDE'})
if __name__=='__main__':
    if sys.platform=='win32':
        import ctypes
        kernel=ctypes.WinDLL('kernel32')
        kernel.GetCurrentProcess.restype=ctypes.c_void_p
        kernel.SetPriorityClass.argtypes=(ctypes.c_void_p,ctypes.c_uint32)
        kernel.SetPriorityClass(kernel.GetCurrentProcess(),0x4000)
    try:
        data=json.load(sys.stdin) if sys.argv[1:]==['--pipe'] else json.loads((ROOT.parent/'core/progress.json').read_text('utf-8-sig'))
        print(json.dumps(sync(data)))
    except Exception as e:
        print(type(e).__name__,file=sys.stderr)
        sys.exit(1)
