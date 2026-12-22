"""Outlook executive edition. Keep technical identifiers in local audit reports only."""
from collections import defaultdict
from datetime import timedelta
from html import escape
import re

def customer(label):
    s=label.split(' · ')[0].strip()
    if s.startswith('來源') or re.search(r'(?i)[0-9a-f]{8,}|@|待確認|未知',s):return ''
    return s[:36]

def subject_line(source,opened):
    """一封信一行。這裡只留原信代碼，主旨由 morning.ps1 建立早報時才從 Outlook 讀入，不存進本機檔案。"""
    when=f'{opened[5:7]}/{opened[8:10]}　' if opened else ''
    return f'‧ {when}<!--mail:{source}-->（主旨讀不到，原信可能已移動或刪除）<!--/mail-->'

def agenda(todo):
    groups=defaultdict(list)
    for _,label,line,source,opened in todo:
        who=customer(label)
        body=line.split('　',1)[-1]
        teams=[x for x in ('工程','生管','品保') if x in body]
        targets='、'.join(teams) or '相關部門'
        names=[x for x in ('售價','交期','技術規格','製作可行性','品質原因','改善措施','起訂量','樣品','包裝','認證') if x in body]
        ask='、'.join(names[:3])
        if '衝突' in body or '數值' in body or '受阻' in body:
            task=(0,'需決策',f'請與{targets}核實{ask or "答覆差異"}，再決定對客說法。')
        elif '到期未配對' in body:
            task=(1,'優先跟進',f'轉發已滿一個工作日。請確認{targets}是否另有回覆，再決定是否催辦。')
        elif 'E 正式回覆 尚無寄出證據' in body:
            task=(2,'正式回覆','請核對正式回覆內容及寄送狀態。')
        elif '售價' in body:
            task=(3,'報價審核','請確認對客售價及報價條件。')
        elif '尚無寄出證據' in body:
            a=[]
            if 'B 收悉／回覆 尚無寄出證據' in body:a.append('回覆')
            if re.search('C 內部追問[^；]*尚無寄出證據',body):a.append('內部追問')
            if re.search('C 內部轉發[^；]*尚無寄出證據',body):a.append('內部轉發')
            what='及'.join(a) or '郵件'
            task=(4,what,{'回覆':'請核對寄件備份，確認是否已回覆來信。','內部轉發':'請確認是否已轉交承辦部門，再安排後續跟進。','內部追問':'請確認是否已向承辦部門補問缺少的資料。'}.get(what,'請核對寄件備份與草稿。'))
        elif '關聯待確認' in body:
            task=(5,'往來核對',f'請核對{targets}的寄件與回信紀錄。')
        elif '附件待核對' in body:
            task=(5,'附件審閱','請核對附件是否已涵蓋客戶要求。')
        elif ask:
            task=(5,'需求確認',f'請向{targets}確認{ask}。')
        elif '計時中' in body:task=(6,'等待回覆',f'已轉交{targets}，尚在回覆期限內。')
        else:task=(6,'進度核對','請核對原始需求與最新進度。')
        groups[task+(who,)].append((opened or '',source))
    return sorted(((k,sorted(v)) for k,v in groups.items()),key=lambda r:(r[0][0],-len(r[1]),r[0][1:]))

def render(day,metrics,history):
    cnt,todo,changes,rates=metrics
    departments,miss,observations=history
    morning=day+timedelta(days=1)
    rows=agenda(todo)
    urgent=sum(len(mails) for (priority,*_),mails in rows if priority<2)
    total=len(todo)
    lead=f'尚有 {total} 件業務待追蹤' if total else '目前沒有待追蹤案件'
    if urgent:lead+=f'，其中 {urgent} 件需優先處理'
    lead+='。'
    if total and all(x[0][0]==4 for x in rows):
        lead=f'今日請確認 {total} 件草稿的寄送狀態。'
    flow=[f'{name} {v} {unit}' for key,name,unit in [('新收原信','新案','件'),('B','回覆','封'),('C','內部轉發與追問','封'),('D','內部回信','封'),('E','正式回覆','封')] if (v:=cnt[key])]
    out=['<html><head><meta charset="utf-8"></head><body style="margin:0;background:#f1f4f5;font-family:Microsoft JhengHei UI,Microsoft JhengHei,Arial,sans-serif;color:#213b49">',
         '<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:20px 8px"><table role="presentation" align="center" width="660" cellpadding="0" cellspacing="0" bgcolor="#ffffff" style="width:100%;max-width:660px;text-align:left">',
         f'<tr><td bgcolor="#12364a" style="padding:24px 28px;border-top:5px solid #148678;color:#ffffff;font-size:19pt;font-weight:bold">業務早報<span style="font-size:11pt;font-weight:normal;color:#d6e5ed">　{morning:%Y 年 %m 月 %d 日}</span></td></tr>',
         f'<tr><td style="padding:24px 28px 4px;font-size:15pt;font-weight:bold;color:#10384e">{lead}</td></tr>']
    def text(s):
        out.append('<tr><td style="padding:6px 28px;font-size:11pt;line-height:19pt">'+escape(s)+'</td></tr>')
    def heading(s):
        out.append('<tr><td style="padding:21px 28px 9px;color:#006c61;font-size:13pt;font-weight:bold">'+escape(s)+'</td></tr>')
    if flow:text('昨日業務往來　'+'　·　'.join(flow))
    if rows:
        heading('今日跟進事項')
        for (priority,topic,action,who),mails in rows[:8]:
            shade='#9a421b' if priority<2 else '#12364a'
            subjects=''.join('<br>'+subject_line(s,t) for t,s in mails)
            name=escape((who+'　' if who else '')+topic)
            out.append(f'<tr><td style="padding:0 28px 9px"><table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#f1f6f7"><tr><td style="padding:12px 15px;font-size:11pt;line-height:18pt;color:{shade}"><b>{name}　{len(mails)} 件</b><span style="color:#213b49">{subjects}</span><br><span style="color:#58707d">{escape(action)}</span></td></tr></table></td></tr>')
        if len(rows)>8:
            text(f'另有 {sum(len(mails) for _,mails in rows[8:])} 件')
            for (_,topic,_,who),mails in rows[8:]:
                subjects=''.join('<br>'+subject_line(s,t) for t,s in mails)
                name=escape((who+'　' if who else '')+topic)
                out.append(f'<tr><td style="padding:2px 28px 6px;font-size:10pt;line-height:17pt"><b>{name}</b>{subjects}</td></tr>')
    insights=[]
    if changes:
        top='、'.join(f'{k}（{v} 封）' for k,v in changes.most_common(3))
        insights.append(f'昨日比對 {len(rates)} 封實寄郵件，主要修改為{top}。')
    for t,c in sorted(departments.items()):
        if t not in ('工程','生管','品保'):continue
        parts=[f'{c[k]} 封{v}' for k,v in [('期限內','於期限內回覆'),('逾時才配對','於期限後收到回覆'),('到期未配對','已到期，仍需核對回覆')] if c[k]]
        if parts:insights.append(t+'部門近 90 天　'+'，'.join(parts)+'。')
    often=[f'{k}（{v} 件）' for k,v in miss.most_common(3) if v>=2]
    if often:insights.append('近 90 天，首次轉發時較常未提及的需求為'+'、'.join(often)+'。建議轉發前逐項核對。')
    habits=[f'{k}（{n} 封）' for k,n in observations.most_common(3) if n>=3 and k not in ('首行變更','結尾變更')]
    if habits:insights.append('近 90 天的個人寫信樣本中，較常見的調整為'+'、'.join(habits)+'。')
    if insights:
        heading('業務觀察與建議')
        for note in insights:text(note)
    out.append(f'<tr><td style="padding:22px 28px 18px;font-size:10pt;color:#58707d">統計截至 {day:%Y 年 %m 月 %d 日}　｜　內部閱覽</td></tr></table></td></tr></table></body></html>')
    return ''.join(out)
