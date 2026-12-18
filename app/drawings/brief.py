"""Only typed values from the local parser may enter engineering drafts."""
def summarize(evidence):
    labels={'圖號':'圖號','版本':'版本','品號':'料號','產品線索':'產品','接頭或介面':'介面','端子或接頭':'接頭',
            '線規':'線規','材料':'材料','屏蔽':'屏蔽','線長候選':'線長候選','尺寸候選':'尺寸（位置待確認）',
            '公差文字':'公差','顏色線索':'顏色','電氣規格線索':'電氣標示','認證或環境規格':'認證／環境標示',
            '接腳文字':'接腳標示','加工註記':'加工／測試','表列數量（用途待確認）':'表列數量（用途待確認）'}
    lines=['DWG 圖面文字初整（待確認，# 為圖元代碼）']
    for key,label in labels.items():
        unique={}
        for e in evidence:
            if e['key']==key and e['value']:
                unique.setdefault(e['value'],e['loc'].split()[-1])
        if not unique:continue
        shown='、'.join(v+' '+h for v,h in list(unique.items())[:3])
        line='・'+label+'　'+shown+('（另有其他標示）' if len(unique)>3 else '')
        if len('\n'.join(lines))+len(line)>1050:
            lines.append('其餘項目請見原圖。')
            break
        lines.append(line)
    if len(lines)==1:lines.append('未擷取到明確規格，請核對原圖。')
    lines.append('請依原圖核對版次、尺寸起訖、公差、各零件用量與接線對應。文字標示無法單獨確認組裝關係。')
    return '\n'.join(lines)
