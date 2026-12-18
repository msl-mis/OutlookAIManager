"""Case-level, evidence-only comparison; no Outlook operations."""
import json,hashlib
from collections import Counter,defaultdict
from coverage.extract import ROUTE

def compare(a,branches):
    flags=set(a.get('flags',[]))
    answers=defaultdict(list)
    waiting=set()
    queried=set()
    if not branches:flags.add('無轉發證據')
    for _,oid,team,stage,topics,child,received,report in branches:
        asked=set(json.loads(topics or '[]'))
        queried.update(asked)
        if stage!='sent':
            flags.add('轉發寄出待核對')
            waiting.update(asked)
            continue
        if not child:
            flags.add('回信關聯待確認')
            waiting.update(asked)
            continue
        d=json.loads(report or '{}')
        flags.update(d.get('flags',[]))
        facts=d.get('facts7c')
        if not facts:
            flags.add('回信缺逐項證據')
            waiting.update(asked)
            continue
        flags.update(facts['flags'])
        for fact in facts['rows']:
            answers[fact['topic']].append((fact,child,oid,fact['topic'] in asked))
    counts=Counter(x['topic'] for x in a['rows'])
    items=[]
    for r in a['rows']:
        k=r['topic']
        matches=answers[k]
        states={x['state'] for x,*_ in matches}
        values={v for x,*_ in matches for v in x['values']}
        if k=='售價':status='售價待確認'
        elif k=='成本':status='限內部，待確認'
        elif k=='其他':status='需求待釐清'
        elif {'受阻','有答覆'}<=states:status='答覆衝突'
        elif '受阻' in states:status='受阻'
        elif not matches:status='無對應答覆' if k in queried else '轉發未見此項'
        elif counts[k]>1:status='同類多項待核對'
        elif len(values)>1 or len(r['values'])>1:status='數值差異待核對'
        elif r['values'] and set(r['values'])!=values:status='數值未對上'
        elif k in waiting or not all(x[3] for x in matches):status='轉發關聯待確認'
        elif states!={'有答覆'}:status='內容待確認'
        elif len({x[0]['proof'] for x in matches})>1:status='多份答覆待比對'
        else:status='有答覆待覆核'
        items.append(dict(topic=k,part=r['part'],status=status,route=ROUTE[k],
            sources=[[oid,child,x['part']] for x,child,oid,_ in matches]))
    gaps=sum(x['status']!='有答覆待覆核' for x in items)
    if not items:state='原始需求待確認'
    elif any(i['status'] in ('受阻','答覆衝突') for i in items):state='受阻或衝突，待確認'
    elif gaps or flags:state='尚有缺項或風險，待確認'
    else:state='已辨識項目均有答覆，待人工覆核'
    return dict(status=state,gaps=gaps,flags=sorted(flags),items=items)
def setup(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS input7c(case_id TEXT PRIMARY KEY REFERENCES cases(id),signature TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS needs7c(source TEXT PRIMARY KEY REFERENCES inbox(source),detail TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS coverage7c(case_id TEXT PRIMARY KEY REFERENCES cases(id),
       status TEXT NOT NULL,gaps INTEGER NOT NULL,detail TEXT NOT NULL);
    """)
def record(c,src,x):
    if x.get('needs7c') and (x.get('actions') or x.get('draftTicket')):
        c.execute('INSERT OR REPLACE INTO needs7c VALUES(?,?)',(src,json.dumps(x['needs7c'],ensure_ascii=False)))
def refresh(c):
    branches=defaultdict(list)
    for row in c.execute('SELECT * FROM current7d'):branches[row[0]].append(row)
    cached=dict(c.execute('SELECT case_id,signature FROM input7c JOIN coverage7c USING(case_id)'))
    checks=dict(c.execute('SELECT case_id,status FROM case_review'))
    for cid,raw in c.execute('SELECT id,detail FROM cases LEFT JOIN needs7c USING(source)'):
        sig=hashlib.sha256(repr((1,raw,checks.get(cid),branches[cid])).encode()).hexdigest()
        if sig==cached.get(cid):continue
        a=json.loads(raw) if raw else {'flags':['缺原信需求證據'],'rows':[]}
        review=compare(a,branches[cid])
        if checks.get(cid) and checks[cid]!='已有答覆，待覆核':
            review['flags'].append('7B '+checks[cid])
            if review['status'].startswith('已辨識'):review['status']='尚有缺項或風險，待確認'
        c.execute('INSERT OR REPLACE INTO input7c VALUES(?,?)',(cid,sig))
        c.execute("""INSERT INTO coverage7c VALUES(?,?,?,?) ON CONFLICT(case_id) DO UPDATE SET
          status=excluded.status,gaps=excluded.gaps,detail=excluded.detail WHERE coverage7c.detail<>excluded.detail""",
          (cid,review['status'],review['gaps'],json.dumps(review,ensure_ascii=False)))
    n,g,u=c.execute("""SELECT count(*),coalesce(sum(gaps),0),coalesce(sum(status='原始需求待確認'),0) FROM coverage7c""").fetchone()
    return dict(compared=n-u,gaps=g,unknown=u)
