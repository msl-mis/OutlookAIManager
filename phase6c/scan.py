"""On-device image OCR. The only disk input is the locally staged attachment."""
from pathlib import Path
import time,re,unicodedata
from contextlib import ExitStack

IMAGE_TYPES=('.jpg','.jpeg','.png','.bmp','.tif','.tiff','.webp')
FORMATS=['JPEG','PNG','BMP','TIFF','WEBP']
def normalize(line):
    line=unicodedata.normalize('NFKC',line)
    line=' '.join(line.split())
    line=re.sub(r'(?<=[一-鿿]) +(?=[一-鿿])','',line)
    line=re.sub(r'\+\s*/\s*-','+/-',line)
    line=re.sub(r'(?<=[A-Za-z0-9])\s*-\s*(?=[A-Za-z0-9])','-',line)
    return line

class Scan(ExitStack):
    def __init__(self,notes):
        super().__init__()
        self.notes=notes
        self.engine=self.pdf=None
        self.start=time.monotonic()
        self.used=self.recognized=0
        self.disabled=False

    def allowed(self):
        if self.disabled:return False
        if self.used>=6 or time.monotonic()-self.start>8:
            self.notes.add('6C OCR 達單檔頁數或時間限制，後續圖片待確認')
            return False
        return True

    def read(self,im,loc):
        from PIL import Image,ImageOps
        if not self.allowed():return
        self.used+=1
        if self.engine is None:
            try:
                from phase6c.winocr import LocalOCR
                self.engine=self.enter_context(LocalOCR())
            except Exception:
                self.disabled=True
                self.notes.add('Windows OCR 引擎無法啟用')
                return
        self.notes.add('6C OCR 為候選文字，數字、正負號、料號與尺寸歸屬請對照原圖')
        if im.width*im.height>25000000 or max(im.size)>16000:
            self.notes.add(loc+' 圖片超出安全尺寸上限')
            return
        if max(im.size)>3000:im.thumbnail((3000,3000))
        im=ImageOps.exif_transpose(im)
        if 'A' in im.getbands() or 'transparency' in im.info:
            rgba=im.convert('RGBA')
            im=Image.new('RGB',im.size,'white')
            im.paste(rgba,mask=rgba.getchannel('A'))
        im=ImageOps.autocontrast(im.convert('L'))
        if im.getextrema()[0]==im.getextrema()[1]:
            self.notes.add(loc+' 無文字對比，OCR 略過')
            return
        if max(im.size)<1100:
            im=im.resize((im.width*2,im.height*2),Image.Resampling.LANCZOS)
        seen=set()
        for code,name in [('zh-Hant-TW','繁中'),('en-US','英文'),('zh-Hans-CN','簡中')]:
            if time.monotonic()-self.start>8:
                self.notes.add(loc+' OCR 語言比對未完成')
                break
            try:raw=self.engine.read(im,code)
            except Exception:
                self.notes.add(loc+' '+name+' OCR 無法完成')
                continue
            for s in raw:
                line=normalize(s)
                key=line.casefold()
                if not key or key in seen:continue
                seen.add(key)
                yield '6C OCR '+loc+'〔'+name+'〕',line
        if not seen:self.notes.add(loc+' OCR 未讀到文字')
        else:self.recognized+=1

    def images(self,path):
        from PIL import Image
        with Image.open(path,formats=FORMATS) as im:
            for i in range(7):
                try:im.seek(i)
                except EOFError:break
                if not self.allowed():break
                yield from self.read(im,f'圖片第 {i+1} 張')

    def page(self,path,i):
        if not self.allowed():return
        try:
            import pypdfium2 as pdfium
            if self.pdf is None:
                self.pdf=pdfium.PdfDocument(str(path))
                self.callback(self.pdf.close)
            page=self.pdf[i]
            try:
                w,h=page.get_size()
                if not (1<=min(w,h) and max(w,h)<=30000):raise ValueError()
                bitmap=page.render(scale=min(3,2800/max(w,h)),grayscale=True,draw_annots=False)
                try:im=bitmap.to_pil().copy()
                finally:bitmap.close()
            finally:page.close()
            yield from self.read(im,f'PDF 第 {i+1} 頁')
        except Exception:self.notes.add(f'PDF 第 {i+1} 頁 OCR 無法完成')

