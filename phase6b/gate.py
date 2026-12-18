"""Determine whether the existing RUN_5 item can be considered for local technical extraction."""
from phase6a.rfq import SENSITIVE,CANCEL,hit
def mode(item,authored,rfq):
    if (not item.get('attachments') or item.get('blocked') or item.get('truncated')
        or not item.get('direct') or item.get('origin') not in ('internal','external')
        or hit(r'^(?:no[-_.]?reply|postmaster|mailer-daemon)@',item.get('address',''))):
        return ''
    subject=item.get('subject') or ''
    body=authored(item.get('body') or '').strip()
    text=subject+'\n'+body
    if hit(SENSITIVE+'|'+CANCEL+r'|禁止轉寄|不得轉發|密件|sensitive|不得外傳|退信|automatic reply|薪資|薪水|薪酬|履歷|病歷|身分證|銀行帳戶|payroll|payslip|bank statement',text):return ''
    if rfq or not body or hit(r'詢價|报价|報價|圖面|圖紙|規格|料表|樣品|CAS-|RFQ|BOM|specification|drawing|datasheet|wire harness|cable',text):return 'technical'
    if hit(r'請見附[件檔]|如附件|詳附[件檔]|如附檔|please see (?:the )?attach|please find attached',body):return 'technical'
    return 'filename'

