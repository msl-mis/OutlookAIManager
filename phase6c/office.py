"""Only read referenced local raster assets in ordinary Office drawing parts."""
from io import BytesIO
import posixpath as pp
from phase6c.scan import IMAGE_TYPES,FORMATS

def links(z,xml,part,kind):
    name=pp.join(pp.dirname(part),'_rels',pp.basename(part)+'.rels')
    result={}
    if name not in z.namelist():return result
    for ref in xml(z,name):
        if ref.get('TargetMode','Internal')!='Internal' or not ref.get('Type','').endswith('/'+kind):continue
        target=ref.get('Target','')
        if not target or ':' in target or '\\' in target:continue
        dest=pp.normpath(pp.join(pp.dirname(part),target)).lstrip('/')
        if dest in z.namelist():result[ref.get('Id')]=dest
    return result

def rid(node,key='id'):
    return next((v for k,v in node.attrib.items() if k.endswith('}'+key)),None)

def refs(z,xml,notes):
    if 'word/document.xml' in z.namelist():
        part='word/document.xml'
        body=xml(z,part).find('{*}body')
        targets=links(z,xml,part,'image')
        for n,run in enumerate(body.iterfind('.//{*}r'),1):
            if run.find('{*}rPr/{*}vanish') is not None or run.find('{*}rPr/{*}webHidden') is not None:continue
            for drawing in run.findall('{*}drawing'):
                yield drawing,targets,'Word'
    else:
        book='xl/workbook.xml'
        sheets=links(z,xml,book,'worksheet')
        for sheet in xml(z,book).findall('.//{*}sheet')[:20]:
            if sheet.get('state','visible')!='visible':continue
            part=sheets.get(rid(sheet))
            if not part or not part.startswith('xl/worksheets/'):continue
            drawings=links(z,xml,part,'drawing')
            title=' '.join(sheet.get('name','').split())[:40]
            for ref in xml(z,part).findall('{*}drawing'):
                drawing=drawings.get(rid(ref))
                if not drawing or not drawing.startswith('xl/drawings/'):continue
                targets=links(z,xml,drawing,'image')
                for frame in xml(z,drawing):
                    yield frame,targets,f'Excel「{title}」'

def pictures(z,xml,scan,notes):
    from PIL import Image
    seen=set()
    for frame,targets,location in refs(z,xml,notes):
        if any(node.get('hidden') in ('true','1') for node in frame.iter()):continue
        if any(any(int(v) for v in rect.attrib.values()) for rect in frame.iterfind('.//{*}srcRect')):
            notes.add('略過經裁切的圖片，請核對可見區域')
            continue
        for ref in frame.iterfind('.//{*}blip'):
            dest=targets.get(rid(ref,'embed'))
            if not dest or dest in seen or not dest.startswith(('xl/media/','word/media/')):continue
            if not scan.allowed():return
            seen.add(dest)
            loc=f'{location} 內嵌圖 {len(seen)}'
            if not dest.lower().endswith(IMAGE_TYPES) or z.getinfo(dest).file_size>20*1024*1024:
                notes.add(loc+' 格式或大小需人工查看')
                continue
            try:
                with Image.open(BytesIO(z.read(dest)),formats=FORMATS) as im:
                    yield from scan.read(im,loc)
            except Exception:notes.add(loc+' 無法完成 OCR')

