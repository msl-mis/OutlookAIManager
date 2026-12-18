"""Local draft text only. Mailbox writes are confined to the Outlook adapter."""
from pathlib import Path
import json,re,sys
base=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(base/'decide'),str(base)]
from decide import decide,authored
def compose(item,style):
    r=decide(item,style)
    result={'tag':'待確認','drafts':[]}
    if r.get('personalRule'):
        # 依個人回覆規則略過：不擬草稿、不貼標籤、不算進待確認
        return {'tag':'依規則略過','drafts':[],'personalRule':True,'ruleReason':r['reason']}
    if r.get('skipForward'):result['skipForward']=True
    if r.get('responsibilityHold'):
        result['responsibilityHold']=True
        return result
    if r['action']=='建議歸檔':
        result['tag']='待歸檔'
        return result
    if not r['plans'] or not item['subject'].strip():return result
    text=authored(item['body'])
    en=not bool(re.search(r'[\u3400-\u9fff]',text))
    for plan in r['plans']:
        if plan['subject']!=item['subject']:raise ValueError('subject')
        if plan['kind']=='轉發':
            team=plan['to'].split('（')[0]
            message={'工程':'麻煩協助核對下方來信中的圖面與規格，確認製作可行性、需補充的資料及樣品安排。如需報價，也請提供成本及交期評估。',
                     '生管':'麻煩協助確認下方來信所提的生產進度、目前可出貨日期，以及是否有機會提前。再請提供可回覆的交期，謝謝。',
                     '品保':'麻煩協助確認下方來信反映的品質問題，評估影響範圍及處理方式。如需補充批號、照片或樣品，再請告知。'}[team]
            work=re.search(r'工單\s*[:：#]?\s*([A-Za-z0-9][A-Za-z0-9./-]{2,30})',text)
            if team=='生管' and work and work[1] in item['subject']:
                message=f'麻煩協助確認工單 {work[1]} 的生產進度及目前可出貨日期。如果交期可以提前，再請告知最早能安排的日期，謝謝。'
            body=('品保同仁好，' if team=='品保' else f'{team}同仁好，')+'\n\n'+message
            if not message.endswith('謝謝。'):body+='\n\n謝謝。'
            result['drafts'].append({'kind':'forward','team':team,'text':body})
        else:
            hint=' '.join(r['types'])+' '+text
            if re.search('品質異常|客訴|不良|defect|complaint',hint,re.I):
                zh,eng='已收到您反映的品質問題。請問是否方便提供相關批號及異常數量，以便核對？','Thank you for reporting this issue. Could you confirm the affected lot number and quantity so we can review it?'
            elif re.search('詢價|RFQ|報價需求|please quote|request for quotation',hint,re.I):
                zh,eng='謝謝您的詢價。待規格、價格和交期確認後，再向您回覆。','Thank you for your inquiry. I’ll get back to you once I’ve confirmed the specifications, pricing and lead time.'
            elif re.search('交期|出貨日|delivery date|lead time',hint,re.I):
                zh,eng='已收到您的交期需求。我會先核對生產與出貨安排，確認後再向您回覆。','Thank you for checking on delivery. I’ll review the production and shipping schedule and get back to you with a confirmed date.'
            else:
                zh,eng='已收到您的來信。相關事項待確認後，再向您回覆。','Thank you for your message. I’ll check the details and get back to you.'
            close='Thank you.' if en else '謝謝。'
            if en and '結尾 Thanks' in plan['style']:close='Thanks.'
            body=('Hello,\n\n'+eng if en else '您好，\n\n'+zh)+'\n\n'+close
            result['drafts'].append({'kind':'reply','team':'','text':body})
    if __name__=='__main__':
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from daily import adjust
        for draft in result['drafts']:
            draft['text']=adjust(draft['text'],item.get('address',''),draft['kind'],draft['team'])
    result['tag']={'回覆':'待回覆','轉發':'待轉發','回覆＋轉發':'待回覆及轉發'}[r['action']]
    return result
if __name__=='__main__':
    style=json.loads((base/'habits/local.json').read_text('utf8')).get('style',{})
    item=json.load(sys.stdin)
    plan=compose(item,style)
    if '--rfq' in sys.argv and not plan.get('responsibilityHold') and not plan.get('personalRule'):
        try:
            from rfq.rfq import analyze,render
            rfq=analyze(item,authored)
            photo=None
            if '--smart' in sys.argv and item.get('photos'):
                from drafts.draft import photo_request
                candidate=rfq or analyze(item,authored,technical=True)
                photo=photo_request(item,plan,authored,candidate)
                if photo:rfq=candidate
            if rfq:
                plan['rfqSummary']=render(rfq)
                if '--risk' in sys.argv:
                    plan['riskFields']=rfq['fields']
                    plan['riskRfq']=True
                    plan['riskPartial']=any('上限' in w or '較多' in w or '否定' in w for w in rfq['warnings'])
            if '--smart' in sys.argv and rfq:
                from drafts.draft import eligible
                plan['smart']=photo or eligible(item,plan,rfq,authored)
            if '--tech' in sys.argv:
                from attachments.gate import mode
                plan['techMode']=mode(item,authored,rfq)
                if '--risk' in sys.argv and plan['techMode'] and not rfq:
                    technical=analyze(item,authored,technical=True)
                    if technical:plan['riskFields']=technical['fields']
        except Exception:
            plan['rfqError']=True
    if '--history' in sys.argv and not plan.get('personalRule') and item.get('origin')=='external' and item.get('direct') and not item.get('blocked') and not item.get('truncated') and (plan.get('riskRfq') or plan.get('techMode')):
        try:
            from archive.history import context
            plan['history']=context(item['address'],item['subject'],item.get('thread'),item['time'])
        except Exception:plan['historyError']=True
    if '--needs7c' in sys.argv and (plan.get('drafts') or plan.get('smart')):
        try:
            from coverage.extract import extract
            plan['needs7c']=extract(item)
        except Exception:
            plan['needs7c']={'flags':['需求解析待確認'],'rows':[]}
    print(json.dumps(plan,ensure_ascii=True))
