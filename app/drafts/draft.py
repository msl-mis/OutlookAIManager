"""6E: separate, evidence-bound customer and engineering introductions."""
import re
from rfq.rfq import REQUEST,CANCEL,SENSITIVE,hit


def assigned_quote(item,text):
    if item.get('origin')!='internal' or not item.get('assignmentRouting') or not item.get('toCount'):return False
    if hit(r'客訴|不良|品質|品保|生管|僅供|勿轉|無需|不必|不用|不要|禁止|取消|暫緩|轉交|確認報價|核准報價|報價是否|報價單是否|已報價|代轉|do not|no need|for reference only',text):return False
    return bool(hit(r'(?:請|麻煩|煩請)(?:你|您)?(?:協助|幫忙|提供|直接|負責|儘快|盡快|先行|代為|重新|評估|\s)*(?:報價|报价|估價|提供單價)|(?:please|kindly|could you|can you)\s+(?:provide\s+(?:a\s+)?)?(?:quote|quotation)\b',text))

def photo_request(item,plan,authored,rfq):
    from attachments.gate import mode
    if not item.get('photos') or not rfq or not mode(item,authored,rfq):return
    subject=item['subject'].strip()
    body=authored(item['body']).strip()
    full=subject+'\n'+item['body']
    if not hit(r'詢價|询价|報價需求|报价需求|\b(?:inquiry|enquiry|RFQ|request for quotation)\b',subject):return
    if hit(CANCEL+'|'+SENSITIVE+r'|不必|不需|無需|不用|不要|毋須|無須|免回|勿|禁止|不得|不可|暫停|知會|僅供|保密|敏感|轉給|轉交|轉請|客訴|品保|品質|不良|異常|生管|催交|退貨|訂單|付款|退信|自動回|自動答覆|維修|交期查詢|\b(?:fyi|po|order|complaint|quality|rma|defect|payment|automatic reply|auto[- ]?reply|no need|do not|ignore|hold|for reference only|not for|wire transfer)\b',full):return
    if hit(r'^(?:re|回覆|答覆)\s*[:：]',subject) or any('否定' in w for w in rfq['warnings']):return
    internal=item['origin']=='internal'
    forwarded=hit(r'^(fw|fwd|轉寄|轉發)\s*[:：]',subject)
    if internal and not forwarded and not hit(REQUEST,body):return
    ds=plan.get('drafts',[])
    if ds and (ds[0]['kind']!='reply' or any(d['team'] not in ('','工程') for d in ds)):return
    if not ds and (body or item['body'].strip() or not re.fullmatch(r'(?i)(?:(?:fw|fwd|轉寄|轉發)\s*[:：]\s*)?(?:詢價|询价|inquiry|enquiry|rfq)(?:[\s:#-]+[a-z0-9./_-]{1,35})?',subject)):return
    if hit(r'請.{0,10}轉[發寄]|please forward|線長|線規|接線|公差|接頭型號|\d\s*(?:mm|cm|m\b|awg)|\bpinout\b',body):return
    if any(rfq['fields'].get(k) for k in ('線長候選','線規','接頭或介面','圖號')):return
    return dict(photos=item['photos'],photoInternal=internal,attached=True,assigned=assigned_quote(item,body),
                en=not internal and not hit(r'[\u3400-\u9fff]',body or subject))

def photo_reply(job):
    m=job['smart']
    n=m['photos']
    qty=not values(job,'詢價數量')
    if m['en']:
        return (f"Hello,\n\nThank you for the {n} attached image(s). Could you share a drawing or original part number? If unavailable, a sample or close-ups of both mating faces and markings next to a ruler would help.\n\nPlease also confirm the cable length and tolerance, wire gauge, conductor count and pinout."
                +(" What quantities should we quote?" if qty else "")+"\n\nThank you.")
    if m.get('assigned'):
        return f'您好，\n\n已收到 {n} 張圖片。我會先請工程辨識接頭及線材規格，整理需要補充的資料，再向您回報評估結果及報價進度。\n\n謝謝。'
    ask='麻煩協助向客戶確認以下資料' if m['photoInternal'] else '想再向您確認以下資料'
    return (f'您好，\n\n已收到 {n} 張圖片。為避免認錯接頭或接線方式，{ask}：\n'
            '1. 是否有原廠料號、圖面或規格書？若沒有，能否提供樣品，或補拍兩端接頭的插合面、側面及標示，並放尺作比例？\n'
            '2. 成品線長及公差、芯數、線規與兩端接線定義為何？'
            + ('\n3. 這次希望按哪些數量分別報價？' if qty else '')+'\n\n謝謝。')

def complete_tiers(fields,text):
    # A terminal unit can apply to the whole series. Exclude MOQ, annual and sample contexts.
    number=r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?[kK萬]?'
    unit=r'(?:pcs?|pieces?|sets?|條|件|套|組)'
    series=number+r'(?:\s*(?:and|or|及|或|和|、|/|,\s+|與)\s*'+number+r'){1,7}'
    pat=r'(?:\bquote\b|\bpricing for\b|詢價數量|報價數量|請報價|詢價|數量級距|qty)\s*(?:for\s+|[:：] *)?('+series+r')\s*('+unit+r')(?![a-z])'
    updated={}
    for n,line in enumerate(text.splitlines(),1):
        for m in re.finditer(pat,line,re.I):
            if hit(r'^\s*(?:/|per\b|annual|yearly|samples?|每|年)',line[m.end():]):continue
            for value in re.findall(number,m[1]):
                updated[value+' '+m[2]]=f'本次內文第 {n} 行'
    if updated:
        old=fields.get('詢價數量',{})
        for v,src in old.items():
            if not any(re.sub(r'\s','',x).lower() in re.sub(r'\s','',v).lower() for x in updated):updated[v]=src
        fields['詢價數量']=updated

def eligible(item,plan,rfq,authored):
    internal=item.get('origin')=='internal'
    if not rfq or item.get('origin') not in ('internal','external') or not item.get('direct') or item.get('blocked') or item.get('truncated'):return
    ds=plan.get('drafts',[])
    if not ds or ds[0]['kind']!='reply' or any(d['team'] not in ('','工程') for d in ds):return
    text=authored(item['body']).strip()
    assigned=assigned_quote(item,text)
    if internal:
        from attachments.gate import mode
        subject=item.get('subject','')
        if assigned and item.get('attachments') and not mode(item,authored,rfq):return
        if not assigned and not (item.get('hasPdf') and item.get('toCount') and mode(item,authored,rfq)
                and hit(r'詢價|询价|報價需求|报价需求|\bRFQ\b|request for quotation',subject)
                and hit(REQUEST,text)):return
        if hit(CANCEL+'|'+SENSITIVE+r'|不要|不必|不用|不需|無需|無須|勿|禁止|不得|不可|暫停|僅供|知會|免回|客訴|品保|品質|不良|異常|生管|訂單|退貨|付款|薪資|密件|不轉|不報價|\b(?:fyi|quality|complaint|rma|defect|order|ignore|hold|no need|do not|not for|for reference only)\b',subject+'\n'+item['body']):return
    if not hit(REQUEST,text) and not (hit(r'詢價|报价需求|報價需求|\bRFQ\b|request for quotation',item['subject']) and
        hit(r'請見附[檔件]|請.{0,10}(?:報價|估價|評估價格)|please (?:see|find) (?:the )?attached|please provide (?:your )?(?:pricing|prices?)',text)):return
    if hit(CANCEL+'|'+SENSITIVE+r'|禁止轉寄|禁止轉發|不得轉發|勿轉[寄發]|不用轉|無需轉|不要轉|不要報價|不需處理|僅供參考|no need to (?:quote|forward)|not for quotation|do not (?:share|distribute)|please ignore|薪資|密件|不得外傳',text+'\n'+item['subject']):return
    if any('否定' in w for w in rfq['warnings']):return
    if len(ds)==1 and hit(r'請.{0,8}轉[發交給寄]|please forward',text):return
    en=not bool(re.search(r'[\u3400-\u9fff]',text))
    complete_tiers(rfq['fields'],text)
    return dict(internalPdf=internal and bool(item.get('hasPdf')),assigned=assigned,en=en,thanks=ds[0]['text'].endswith('Thanks.'),gratitude=ds[0]['text'].endswith('感謝。'),
                engineeringThanks=any(d['team']=='工程' and d['text'].endswith('感謝。') for d in ds),
                attached=bool(item.get('attachments')))

QUESTION={
'L':('本次報價應採用的線長、量測起訖與公差','the required cable length, measurement points and tolerance'),
'T':('線長公差及其適用尺寸','the applicable length tolerance'),
'G':('各芯線應採用的線規與芯數','the wire gauge and conductor count for each group'),
'U':('所需 USB 版本及傳輸速率','the required USB version and data rate'),
'R':('本次適用的圖面版本','the drawing revision to use'),
'I':('要求的防護等級與測試條件','the required ingress protection rating and test conditions'),
'Y':('預估年用量','the estimated annual demand'),
'B':('每批採購數量','the expected quantity per order'),
'Q':('希望採用的報價數量級距','the quantities to quote separately')}
TECH=('HDMI 版本','DP 版本','LAN 等級','產品線索','品號','圖號','版本','USB 版本','接頭或介面','線長候選','尺寸候選','線規','材料','顏色線索','電氣規格線索','屏蔽','認證或環境規格','包裝線索','端子或接頭')
BUS=('詢價數量','數量（用途待確認）','每批數量','年用量','月用量','最低訂購量','樣品需求','樣品數量','要求交期','回覆期限線索')
def clean(s):
    return re.sub(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]',' ',str(s))[:90].strip()
def values(job,k):
    return list((job.get('fields') or {}).get(k,{}))
def quantities(job,k):
    out=[]
    for v in values(job,k):
        m=re.search(r'(?<![.\d])\d[\d,]*(?:\.\d+)?\s*[K萬万]?\s*(?:pcs?\.?|pieces?|sets?|條|条|組|套|個|件|支)',v,re.I)
        if m:out.append(m[0].strip().rstrip('.'))
    return list(dict.fromkeys(out))

def customer(job,candidates,alerts,priority):
    meta=job['smart']
    en=bool(meta['en'])
    def tr(zh,eng):return eng if en else zh
    if meta.get('assigned'):
        received='已收到詢價及 PDF 附件。' if meta.get('internalPdf') else '已收到報價需求。'
        return tr('您好，\n\n'+received+'我會先向工程確認規格、製作可行性及交期，確認報價條件後再向您提供報價。如需補充資料，我會整理後一併回報。\n\n謝謝。',
                  'Hello,\n\nI will check the specifications, feasibility and lead time with Engineering and get back to you with a quotation once the requirements are confirmed. I will flag any missing information.\n\nThank you.')
    items=values(job,'產品線索')
    product=items[0] if len(items)==1 and items[0] in ('Power Cord','USB Cable','HDMI / DP Cable','LAN Cable','Fiber Optic Cable','Wire Harness') else ''
    # No internal messages, attachment excerpts, OCR, model prose or cost figures in the reply.
    product={'USB Cable':'USB cable','Power Cord':'power cord','LAN Cable':'LAN cable','Fiber Optic Cable':'fiber optic cable','Wire Harness':'wire harness'}.get(product,product)
    intro=tr('謝謝您詢問 '+product+' 的價格。' if product else '感謝您的詢價。',
             'Thank you for your inquiry'+(' about the '+product if product else '')+'.')
    if meta['attached']:intro+=tr('已收到您提供的附件。',' We received the material you attached.')
    if meta.get('internalPdf'):
        intro=tr('已收到詢價及 PDF 附件，我會先核對圖面與報價條件。','I received the RFQ and PDF and will review the specifications and pricing requirements.')
    quotes=quantities(job,'詢價數量')
    annual=quantities(job,'年用量')
    order=quantities(job,'每批數量')
    many=any(a.startswith('品項對應') for a in alerts)
    details=[]
    if en:
        quotes,annual,order=([x for x in arr if x.isascii()] for arr in (quotes,annual,order))
    if not many and len(quotes) in (1,2,3,4) and len(quotes)==len(values(job,'詢價數量')):
        details.append(tr('詢價數量為 '+'、'.join(quotes),'requested pricing for '+' and '.join(quotes)))
    if len(annual)==1 and 'Y' not in candidates and not many:
        details.append(tr('預估年用量為 '+annual[0],'estimated annual demand of '+annual[0]))
    if len(order)==1 and 'B' not in candidates and not many:
        details.append(tr('每批預計採購 '+order[0],'expected order size of '+order[0]))
    if details:intro+=tr('我們已記下您提供的資訊，'+'，'.join(details)+'。',' We noted your '+', '.join(details)+'.')
    questions=[]
    for k in sorted(candidates,key=lambda code:code not in priority):
        if k not in QUESTION or (k=='T' and 'L' in candidates):continue
        ask=tr(*QUESTION[k])
        if k=='L':
            # Mention only the customer's own unambiguous text, never an inferred alternative.
            own=values(job,'線長候選')
            if len(own)==1 and re.fullmatch(r'\d+(?:\.\d+)?\s*(?:mm|cm|m|ft)',own[0],re.I):
                ask=tr(f'來信提到的 {own[0]} 是否為最終線長，以及適用的量測起訖與公差',
                       f'whether the {own[0]} length in your email is final, and which measurement points and tolerance apply')
        questions.append(ask)
    if many:questions.append(tr('各品號對應的圖面版本及詢價數量','the drawing revision and quote quantity for each part number'))
    if not many and not any(values(job,k) for k in ('詢價數量','每批數量','數量（用途待確認）')):
        questions.append(tr('本次希望報價的數量或級距','the quantities you would like us to quote'))
    elif annual and not order and not many and 'B' not in candidates:
        questions.append(tr('預計每批採購數量','the expected quantity per order'))
    if not meta['attached'] and not any(values(job,k) for k in ('品號','圖號','線長候選','線規','接頭或介面')):
        questions.append(tr('適用的品號、圖面或主要規格','the part number, drawing or key specifications'))
    if questions:
        lead=tr('為了按正確的規格及數量估價，想請您協助確認以下事項。','To prepare the quotation, could you confirm the following?')
        if en:
            def ask(q):
                if q.startswith('whether the '):
                    length=q.split(' ')[2]
                    return f'Is {length} the final cable length? Which measurement points and tolerance should we use?'
                if q.startswith('the quantities'):return 'Which quantities would you like us to quote?'
                if q=='the expected quantity per order':return 'How many units do you expect to order per shipment?'
                return 'Could you confirm '+q+'?'
            lead='To prepare an accurate quotation, we have a few questions.' if len(questions)>1 else ''
            numbered=[ask(q) for q in questions]
            middle=lead+'\n'+'\n'.join(f'{i}. {q}' for i,q in enumerate(numbered,1)) if lead else numbered[0]
        else:
            middle=lead+'\n'+'\n'.join(f'{i}. {q}。' for i,q in enumerate(questions,1))
    else:middle=tr('我們會先核對規格與數量，再向您回覆報價。','We will review the specifications and quantities before quoting.')
    if values(job,'樣品需求'):middle+=tr('\n\n樣品安排與所需時間也會一併評估。','\n\nWe will also check sample availability and lead time.')
    return '\n\n'.join([tr('您好，','Hello,'),intro,middle,tr('感謝。' if meta.get('gratitude') else '謝謝。','Thanks.' if meta.get('thanks') else 'Thank you.')])

PDF_PAGE=re.compile(r'^(6C OCR )?PDF 第 (\d+) 頁')
PDF_LABELS={'HDMI 版本':'HDMI 版本','DP 版本':'DP 版本','LAN 等級':'LAN 等級',
    '圖號':'圖號','版本':'版本','品號':'料號','產品線索':'產品類別','USB 版本':'USB 版本',
    '接頭或介面':'接頭／介面','端子或接頭':'端子／接頭','線規':'線規','材料':'材料','屏蔽':'屏蔽',
    '線長候選':'線長候選（請核對量測起訖）','尺寸候選':'尺寸（位置待確認，勿直接當成線長）',
    '電氣規格線索':'電氣標示','認證或環境規格':'認證／環境標示','顏色線索':'顏色',
    '包裝線索':'包裝','表列數量（用途待確認）':'表列數量（用途待確認）'}
def pdf_brief(job):
    pages={}
    for e in job.get('evidence') or []:
        m=PDF_PAGE.match(e['loc'])
        if not m or e['key'] not in PDF_LABELS:continue
        v=clean(e['value'])
        if not v:continue
        fields=pages.setdefault((int(e['index']),int(m[2])),{})
        sources=fields.setdefault(e['key'],{})
        norm=re.sub(r'\s+','',v).casefold()
        if norm not in sources or not m[1]:sources[norm]=(v,bool(m[1]))
    if not pages:
        return 'PDF 圖面待確認。尚無可列出的規格，請直接核對原件。' if job['smart'].get('internalPdf') else ''
    lines=['PDF 圖面初步整理（待確認）','以下按頁列出文字線索。標有 * 的項目來自 OCR，請依原圖核實。']
    omitted=False
    for (idx,page),fields in sorted(pages.items()):
        section=[f'附件 {idx}　PDF 第 {page} 頁']
        for key,label in PDF_LABELS.items():
            if key not in fields:continue
            vals=list(fields[key].values())
            shown='、'.join(v+('*' if ocr else '') for v,ocr in vals[:4])
            if len(vals)>4:shown+=f'（另有 {len(vals)-4} 項，請見原圖）'
            section.append('・'+label+'　'+shown)
        if len('\n'.join(lines+section))>3600:
            omitted=True
            break
        lines.extend(section)
    if omitted:lines.append('其餘頁面或項目未列出，請逐頁核對附件。')
    if job.get('partial'):lines.append('部分資料未完整辨識，未列出的項目仍待確認。')
    lines.append('請核對圖號及版次、各尺寸與公差所指位置、兩端接頭及接腳對應。不同頁的數值可能分屬不同零件。')
    return '\n'.join(lines)

def engineering(job,candidates,alerts,priority):
    meta=job['smart']
    if meta.get('engineering6i'):
        return meta['engineering6i']
    body=['工程同仁好，','客戶詢價，麻煩協助評估製作可行性及報價所需資料。']
    if meta.get('assigned'):
        body[1]='本案需要報價，請協助核對下方需求，評估製作可行性。資料不足時請先列出待補項目。'
    if meta.get('internalPdf'):
        body[1]='請依附件 PDF 核對料號、版本、尺寸及材料要求，協助評估製作可行性。圖面無法確認之處請列出待補資料。'
    lines=[]
    for key in TECH+BUS:
        vals=values(job,key)
        if vals:
            label={'產品線索':'產品','線長候選':'線長（待核對）','回覆期限線索':'客戶回覆期限（待核對）'}.get(key,key)
            numbers=quantities(job,key) if key in ('年用量','每批數量','詢價數量','最低訂購量','樣品數量','月用量') else []
            display=numbers if len(numbers)==len(vals) else vals
            lines.append('・'+label+'　'+'、'.join(clean(v) for v in display))
    if lines:body.append(('交辦內容重點\n' if meta.get('assigned') else '客戶來信重點\n')+'\n'.join(lines))
    if meta.get('review6h'):body.append(meta['review6h'])
    if meta.get('cadBrief'):body.append(meta['cadBrief'])
    brief=pdf_brief(job)
    if brief:body.append(brief)
    docs={}
    for e in job.get('evidence') or []:
        if PDF_PAGE.match(e['loc']) and e['key'] in PDF_LABELS:continue
        if e['key'] not in TECH+BUS+('表列數量（用途待確認）',):continue
        loc='附件 '+str(int(e['index']))+' '+clean(e['loc'])
        value=clean(e['value'])
        if not value:continue
        facts=docs.setdefault(loc,[])
        if value not in facts:facts.append(value)
    if docs:
        entries=['・'+loc+'　'+'、'.join(v[:10])+(' 等，請核對原件' if len(v)>10 else '') for loc,v in list(docs.items())[:8]]
        if len(docs)>8:entries.append('其餘項目請逐項對照附件。')
        body.append('附件規格摘錄（待確認）\n'+'\n'.join(entries))
    elif not brief and not meta.get('cadBrief') and meta['attached']:body.append('附件規格尚待確認，請核對原始檔案。')
    checks=[candidates[k] for k in sorted(candidates,key=lambda code:code not in priority)]
    for note in alerts:
        if note.startswith('資料不完整'):note='部分附件資訊待確認，請核對原圖、公式及版本。'
        if note.startswith('辨識待確認'):note='圖片辨識值待確認，請以原始圖面核對尺寸、公差及接線。'
        if note.startswith('線長數值相符'):continue
        if '目標價格' in note:note='價格條件由業務另行確認。'
        if note not in checks:checks.append(note)
    if checks:
        body.append('請優先核對\n'+'\n'.join(f'{i}. {clean_long(t)}' for i,t in enumerate(checks[:10],1))+
                  ('\n另有其他項目，請一併核對原信及附件。' if len(checks)>10 else ''))
    task='請提供材料及加工成本、是否需新增模具、量產交期，以及評估前還需客戶補充的資料。'
    if values(job,'樣品需求'):task+='另請評估樣品費用及可安排的樣品交期。'
    if len(values(job,'詢價數量'))>1:task+='請依各報價級距分開估算。'
    if job.get('internalHistory'):
        body.append('歷史案件參考（僅供內部核對）\n'+'\n'.join(job['internalHistory']))
    if meta.get('photos'):
        body[1]=f"本案有 {meta['photos']} 張圖片，請先依附件初判兩端接頭系列、可辨識的標示及可能對應的現有料件。"
        task='請分列照片可確認與仍待確認的項目，並說明是否需實物量測或導通測試、還需補哪些角度或尺寸。接線及材料未確認前，先不估成本或交期。'
    body.extend([task,'感謝。' if meta.get('engineeringThanks') else '謝謝。'])
    if meta.get('review6h') and sum(map(len,body))>14300:
        # Preserve the request and the closing. Keep complete sections only.
        keep=body[:2]
        for section in body[2:-2]:
            if sum(map(len,keep))+len(section)<13800:keep.append(section)
        body=keep+['部分附件摘錄超出篇幅，請核對原圖及本機摘要。']+body[-2:]
    return '\n\n'.join(body)

def clean_long(s):
    return re.sub(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]',' ',s)[:450]

def prepare(job,candidates,alerts,answer):
    priority=set()
    if re.fullmatch(r'[A-Z](?:\s*[,，]\s*[A-Z])*',answer):
        priority=set(re.split(r'\s*[,，]\s*',answer)).intersection(candidates)
    return {'reply':photo_reply(job) if job['smart'].get('photos') else customer(job,candidates,alerts,priority),
            'engineering':engineering(job,candidates,alerts,priority)}

