"""In-process Windows.Media.Ocr via the Windows Runtime ABI. No file or network IO."""
import ctypes as c
import time,uuid
from contextlib import contextmanager
P,I=c.c_void_p,c.c_uint32
rt=c.WinDLL('combase')
rt.WindowsGetStringRawBuffer.restype=P
rt.WindowsGetStringRawBuffer.argtypes=[P,c.POINTER(I)]
rt.WindowsCreateString.argtypes=[c.c_wchar_p,I,c.POINTER(P)]
rt.WindowsDeleteString.argtypes=[P]
rt.RoGetActivationFactory.argtypes=[P,P,c.POINTER(P)]

def ok(h):
    if h<0:raise OSError('WinRT %08X'%(h&0xffffffff))
def guid(s):return c.create_string_buffer(uuid.UUID(s).bytes_le)
def call(obj,index,*args):
    if not obj:raise OSError('null interface')
    fn=c.cast(obj,c.POINTER(c.POINTER(P))).contents[index]
    argtypes=[I if isinstance(a,int) else P for a in args]
    ok(c.WINFUNCTYPE(c.c_long,P,*argtypes)(fn)(obj,*args))
@contextmanager
def string(text):
    s=P()
    ok(rt.WindowsCreateString(text,len(text),c.byref(s)))
    try:yield s
    finally:rt.WindowsDeleteString(s)

class Resources:
    def __init__(self):self.refs=[]
    def __enter__(self):return self
    def __exit__(self,*_):
        for p in reversed(self.refs):call(p,2)
        self.refs.clear()
    def factory(self,name,iid):
        p=P()
        with string('Windows.'+name) as s:
            ok(rt.RoGetActivationFactory(s,guid(iid),c.byref(p)))
        self.refs.append(p)
        return p
    def ref(self,obj,index,*args):
        p=P()
        call(obj,index,*args,c.byref(p))
        if not p:raise OSError('unavailable WinRT component')
        self.refs.append(p)
        return p

class LocalOCR(Resources):
    def __init__(self):
        super().__init__()
        ok(rt.RoInitialize(1))
        self.engines={}
        try:
            self.buffers=self.factory('Storage.Streams.Buffer','71af914d-c10f-484b-bc50-14bc623b3a27')
            self.bitmaps=self.factory('Graphics.Imaging.SoftwareBitmap','df0385db-672f-4a9d-806e-c2442f343e86')
            self.languages=self.factory('Globalization.Language','9b0252ac-0c27-44f8-b792-9793fb66c63e')
            self.ocr=self.factory('Media.Ocr.OcrEngine','5bffa85a-3384-3540-9940-699120d428a8')
        except Exception:
            self.__exit__()
            raise
    def __exit__(self,*args):
        super().__exit__()
        rt.RoUninitialize()
    def engine(self,lang):
        if lang not in self.engines:
            with string(lang) as s:language=self.ref(self.languages,6,s)
            self.engines[lang]=self.ref(self.ocr,9,language)
        return self.engines[lang]
    def read(self,image,lang):
        raw=image.convert('L').tobytes()
        with Resources() as r:
            buf=r.ref(self.buffers,6,len(raw))
            access=r.ref(buf,0,guid('905a0fef-bc53-11df-8c49-001e4fc686da'))
            dest=P()
            call(access,3,c.byref(dest))
            if not dest:raise OSError('empty buffer')
            c.memmove(dest,raw,len(raw))
            call(buf,8,len(raw))
            bitmap=r.ref(self.bitmaps,9,buf,62,image.width,image.height)
            op=r.ref(self.engine(lang),6,bitmap)
            info=r.ref(op,0,guid('00000036-0000-0000-c000-000000000046'))
            status=I()
            until=time.monotonic()+4
            while True:
                call(info,7,c.byref(status))
                if status.value:break
                if time.monotonic()>until:
                    call(info,9)
                    raise TimeoutError()
                time.sleep(.015)
            result=r.ref(op,8)
            lines=r.ref(result,6)
            n=I()
            call(lines,7,c.byref(n))
            output=[]
            for i in range(min(n.value,500)):
                line=r.ref(lines,6,i)
                s=P()
                call(line,7,c.byref(s))
                try:
                    length=I()
                    ptr=rt.WindowsGetStringRawBuffer(s,c.byref(length))
                    if ptr:output.append(c.wstring_at(ptr,length.value))
                finally:rt.WindowsDeleteString(s)
            return output

