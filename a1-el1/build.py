import os
os.chdir(os.path.dirname(os.path.abspath(__file__)))
import ctypes as c,struct as s,pathlib as p
l=c.CDLL('libLLVM-19.so')
P,S,I=c.c_void_p,c.c_char_p,c.c_int
def call(name,res,*a):
 f=getattr(l,'LLVM'+name); f.restype=res;f.argtypes=[typ for typ,v in a];return f(*[v for typ,v in a])
for name in ['TargetInfo','Target','TargetMC','AsmParser','AsmPrinter','Disassembler']:
 call('InitializeAArch64'+name,None)
t=b'aarch64-linux-gnu'
from adt import tree
dt=tree()
assert 0<len(dt)<4096 and len(dt)%4==0
src=p.Path("probe.s").read_text().replace("ADT_LEN",str(len(dt))).replace("SER_LEN",str(len(b"A1 EL1 EFI serial test\r\n")))
src=(src+".byte "+",".join(map(str,dt))+"\n").encode()
m=call('ModuleCreateWithName',P,(S,b'a1'))
call('SetModuleInlineAsm2',None,(P,m),(S,src),(c.c_size_t,len(src)))
target=P();err=S()
assert not call('GetTargetFromTriple',I,(S,t),(P,c.byref(target)),(P,c.byref(err)))
tm=call('CreateTargetMachine',P,(P,target),(S,t),(S,b'generic'),(S,b''),(I,0),(I,0),(I,0))
assert not call('TargetMachineEmitToFile',I,(P,tm),(P,m),(S,b'probe.o'),(I,1),(P,c.byref(err))),err.value
obj=p.Path('probe.o').read_bytes()
get=lambda f,o:s.unpack_from('<'+f,obj,o)
sections=[get('IIQQQQIIQQ',get('Q',40)[0]+64*i) for i in range(get('H',60)[0])]
assert not any(h[1] in (4,9) for h in sections)
code,=[obj[h[4]:h[4]+h[5]] for h in sections if h[2]&4]
assert len(code)<4096 and code.count(b'%')>=5
pe=bytearray(5120)
put=lambda off,f,*args:s.pack_into('<'+f,pe,off,*args)
put(0,'2s',b'MZ');put(60,'I',64)
put(64,'4sHHIIIHH',b'PE',0xaa64,2,0,0,0,240,0x22)
put(88,'HBBIIIIIQII',0x20b,1,0,4096,512,0,4096,4096,0x400000,4096,512)
put(88+56,'IIIHHQQQQII',12288,512,0,10,0x140,1048576,4096,1048576,4096,0,16)
put(88+112+40,'II',8192,12)
for i,(name,size,flags) in enumerate([(b'.text',len(code),0x60000020),(b'.reloc',12,0x42000040)]):
 put(328+i*40,'8sIIIIIIHHI',name,size,4096*(i+1),4096 if i==0 else 512,512+4096*i,0,0,0,0,flags)
pe[512:512+len(code)]=code
put(4608,'IIHH',4096,12,0,0) # position independent, two ABSOLUTE padding entries
p.Path('A1Probe.efi').write_bytes(pe)
dc=call('CreateDisasm',P,(S,t),(P,None),(I,0),(P,None),(P,None))
for i in range(0,code.index(b'A1 EFI probe'),4):
 buf=c.create_string_buffer(128)
 assert call('DisasmInstruction',c.c_size_t,(P,dc),(S,code[i:]),(c.c_uint64,4),(c.c_uint64,i),(P,buf),(c.c_size_t,128))==4
 print(i,buf.value.decode().strip())
import hashlib,base64,re
launcher=p.Path('a1_once.py')
body=launcher.read_text()
body=re.sub("^IMAGE=.*$", "IMAGE=base64.b64decode('"+base64.b64encode(pe).decode()+"')",body,flags=re.M)
body=re.sub("^DIGEST=.*$", "DIGEST='"+hashlib.sha256(pe).hexdigest()+"'",body,flags=re.M)
launcher.write_text(body)
