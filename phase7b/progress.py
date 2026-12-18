"""Derived progress is always anchored to the current 7A links."""
import json
def setup(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS case_review(case_id TEXT PRIMARY KEY REFERENCES cases(id),status TEXT NOT NULL,detail TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS reply_notes(
      source TEXT PRIMARY KEY REFERENCES inbox(source), report TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS follow7d(item TEXT PRIMARY KEY REFERENCES outgoing(id),trigger TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS resolved7d(earlier TEXT PRIMARY KEY,later TEXT NOT NULL);
    CREATE VIEW IF NOT EXISTS current7d AS SELECT p.* FROM progress7b p WHERE NOT EXISTS
      (SELECT 1 FROM resolved7d z WHERE z.earlier=p.child);
    CREATE TABLE IF NOT EXISTS requests(
      item TEXT PRIMARY KEY REFERENCES outgoing(id), topics TEXT NOT NULL);
    CREATE VIEW IF NOT EXISTS reply_evidence AS
      SELECT d.case_id,d.parent,d.child,d.received,n.report
      FROM links_d d LEFT JOIN reply_notes n ON d.child=n.source;
    CREATE VIEW IF NOT EXISTS progress7b AS
      SELECT o.case_id,o.id,o.team,o.stage,q.topics,d.child,d.received,d.report
      FROM outgoing o LEFT JOIN requests q ON q.item=o.id
      LEFT JOIN reply_evidence d ON d.parent=o.id AND d.case_id=o.case_id
      WHERE o.role='C';
    """)
def record(c,src,x,digest):
    if x.get('reply7b'):
        c.execute('INSERT OR REPLACE INTO reply_notes VALUES(?,?)',(src,json.dumps(x['reply7b'],ensure_ascii=False)))
    for op in x.get('actions') or []:
        if op.get('kind')=='forward' and op.get('phase')=='sent' and op.get('asked7b') and op.get('token'):
            if op.get('trigger7d'):
                c.execute("INSERT OR IGNORE INTO follow7d VALUES(?,?)",(digest('op|'+op['token']),op['trigger7d']))
            topics=sorted(set(e[0] for e in op['asked7b']['items']))
            c.execute('INSERT OR REPLACE INTO requests VALUES(?,?)',(digest('op|'+op['token']),json.dumps(topics,ensure_ascii=False)))
def summarize(rows):
    from collections import defaultdict
    states=defaultdict(set)
    asked=set()
    flags=set()
    verdicts=defaultdict(set)
    pending=0
    answered=0
    for cid,oid,team,stage,topics,child,received,report in rows:
        if stage!='sent':
            flags.add('轉發寄出待核對')
            continue
        if not child:
            pending+=1
            continue
        answered+=1
        if not report:
            flags.add('回信待判讀')
            continue
        info=json.loads(report)
        flags.update(info['flags'])
        if not topics or topics=='[]':flags.add('原問題待核對')
        for k in json.loads(topics or '[]'):asked.add((oid,k))
        for k,state,line,proof in info['items']:
            states[oid,k].add(state)
            if state=='有明確答覆':verdicts[k].add(proof)
    missing=sorted({k for oid,k in asked if (oid,k) not in states})
    combined=defaultdict(set)
    for (_,k),values in states.items():combined[k].update(values)
    conflict=any({'受阻','有明確答覆'}<=s for s in combined.values())
    if any(len(v)>1 for v in verdicts.values()):flags.add('同項多個答覆待比對')
    seen={s for group in states.values() for s in group}
    if conflict:status='答覆衝突，待確認'
    elif '受阻' in seen:status='有受阻項目，待確認'
    elif not answered and not pending:status='轉發寄出待確認'
    elif not answered:status='回信關聯待確認'
    elif not seen:status='已收回信，答覆待確認'
    elif pending or missing or flags or seen!={'有明確答覆'}:status='部分回覆，待確認'
    else:status='已有答覆，待覆核'
    return dict(status=status,unmatched=pending,replies=answered,missing=missing,flags=sorted(flags),
        evidence=sorted({k+'／'+s for (_,k),values in states.items() for s in values}))
def reconcile(c):
    # Only an explicit response to our tracked chase can supersede the
    # same sender's earlier noncommittal answer. Keep all original evidence.
    c.execute("DELETE FROM resolved7d")
    rows=c.execute("""SELECT old.child,new.child,old.report,new.report,old.topics,new.topics
        FROM follow7d f JOIN progress7b new ON new.id=f.item
        JOIN progress7b old ON old.child=f.trigger AND old.case_id=new.case_id
        JOIN inbox a ON a.source=old.child JOIN inbox b ON b.source=new.child
        WHERE a.sender=b.sender AND old.received<new.received
        AND old.report IS NOT NULL AND new.report IS NOT NULL""")
    for before,after,raw1,raw2,asked1,asked2 in rows:
        x,y=json.loads(raw1),json.loads(raw2)
        old=x.get('facts7c',{});new=y.get('facts7c',{})
        if not old or not new or y.get('flags') or new.get('flags'):continue
        if (set(x.get('flags',[]))|set(old.get('flags',[])))-{'有保留條件或問題','無明確項目','無可識別項目','僅收悉或未辨識答覆'}:continue
        if any(r['state'] not in ('待確認','待釐清') or r['values'] for r in old['rows']):continue
        if any(r[1] not in ('待確認','待釐清') for r in x['items']):continue
        need=set(json.loads(asked1 or '[]'))|{r['topic'] for r in old['rows']}
        confirmed={r['topic'] for r in new['rows'] if r['state']=='有答覆'}
        if need and need<=confirmed and need<=set(json.loads(asked2 or '[]')):
            c.execute('INSERT OR IGNORE INTO resolved7d VALUES(?,?)',(before,after))

def totals(c):
    reconcile(c)
    cases={}
    for row in c.execute('SELECT * FROM current7d'):
        cases.setdefault(row[0],[]).append(row)
    results=[]
    for cid,rows in cases.items():
        review=summarize(rows)
        results.append(review)
        detail=json.dumps(review,ensure_ascii=False)
        c.execute("""INSERT INTO case_review VALUES(?,?,?) ON CONFLICT(case_id)
           DO UPDATE SET status=excluded.status,detail=excluded.detail WHERE case_review.detail<>excluded.detail""",
           (cid,review['status'],detail))
    return dict(review=sum(r['replies']>0 for r in results),
                blocked=sum(r['status'].startswith(('有受阻','答覆衝突')) for r in results))
