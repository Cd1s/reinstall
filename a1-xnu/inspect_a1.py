"""Read-only Linux AArch64 PAC screen and optional plain Mach-O entry inspection."""
import json, os, platform, struct, sys
from pathlib import Path

def need(ok,msg):
    if not ok:
        raise ValueError(msg)

def pac(hw):
    if hw is None:
        return dict(PACA=None,PACG=None,screen='unknown')
    a,g=bool(hw & 1<<30),bool(hw & 1<<31)
    return dict(PACA=a,PACG=g,screen='both visible, EL1 untested' if a and g else 'native PAC requirements not demonstrated')

def host():
    arch=platform.machine()
    need(sys.platform=='linux' and arch=='aarch64' and struct.calcsize('P')==8,'run on 64-bit AArch64 Linux')
    hw=None
    try:
        for tag,val in struct.iter_unpack('=QQ',Path('/proc/self/auxv').read_bytes()):
            if tag==16:
                hw=val
                break
    except (OSError,struct.error):
        pass
    models=set()
    for p in Path('/sys/devices/system/cpu').glob('cpu[0-9]*/regs/identification/midr_el1'):
        try:
            v=int(p.read_text(),0)
            models.add('%02x:%03x'%((v>>24)&255,(v>>4)&4095))
        except (OSError,ValueError):
            pass
    return dict(arch=arch,cpu_models=sorted(models),neoverse_n1_seen='41:d0c' in models,
                linux_hwcap=pac(hw),efi_el_retested=False)

def macho(f):
    # Only inspect the bounded command area. Never map or execute image code.
    length=f.seek(0,2)
    f.seek(0)
    header=f.read(32)
    need(len(header)==32,'truncated header')
    magic,cpu,sub,kind,n,total,_,_=struct.unpack('<8I',header)
    need(magic==0xfeedfacf and cpu==0x0100000c,'expected thin uncompressed ARM64 Mach-O')
    need(kind in (2,12),'expected MH_EXECUTE or MH_FILESET')
    need(0<n<=65536 and n*8<=total<=min(16<<20,length-32),'invalid command table')
    b=f.read(total)
    need(len(b)==total,'truncated commands')
    off=0
    segs=[]
    entry=None
    for i in range(n):
        need(off+8<=total,'missing command')
        cmd,size=struct.unpack_from('<II',b,off)
        need(size>=8 and size%8==0 and off+size<=total,'invalid command size')
        if cmd==0x19:
            need(size>=72,'short segment')
            va,vs,fo,fs,_,prot,ns=struct.unpack_from('<4Q3I',b,off+24)
            need(size==72+80*ns and fs<=vs and fo+fs<=length and va+vs<=1<<64,'invalid segment')
            if vs and prot:
                segs.append((va,vs,fo,fs,prot))
        elif cmd==5:
            need(size>=288 and struct.unpack_from('<II',b,off+8)==(6,68),'unsupported thread state')
            need(entry is None,'duplicate entry')
            entry=struct.unpack_from('<Q',b,off+16+256)[0]
        off+=size
    need(off==total and segs,'invalid table or no mapped segments')
    result=dict(kind='fileset' if kind==12 else 'executable',cpu_subtype=sub&0xffffff,
                arm64e_header=(sub&0xffffff)==2,segments=len(segs),entry_va=None,
                bootable='not assessed')
    if entry is not None:
        candidates=[fo+entry-va for va,vs,fo,fs,prot in segs if prot&4 and va<=entry and entry+4<=va+fs]
        need(len(candidates)==1 and entry%4==0,'entry outside unique executable file range')
        result.update(entry_va=hex(entry),entry_file_offset=hex(candidates[0]))
    return result

if __name__=='__main__':
    try:
        need(len(sys.argv)<=2,'usage: python3 inspect_a1.py [thin-kernel.macho]')
        result=host()
        if len(sys.argv)==2:
            need(os.path.isfile(sys.argv[1]),'expected regular file')
            with open(sys.argv[1],'rb') as f:
                result['image']=macho(f)
        print(json.dumps(result,indent=2))
    except (ValueError,OSError,struct.error) as exc:
        sys.exit(str(exc))
