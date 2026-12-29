"""Read-only Linux preflight for geerlingguy/macos-on-ampere (loader/boot.c).
Python 3.8+. No network or disk writes. Optional --self-test.
Linux boot EL is indirect evidence only. Never treats KVM availability as firmware EL.
"""
import json, os, platform, re, subprocess, sys
from pathlib import Path

def read(path):
    try:
        return Path(path).read_text(errors='replace').strip()
    except OSError:
        return ''

def num(b, offset, size=4):
    if len(b)<offset+size:
        raise ValueError('short field')
    return int.from_bytes(b[offset:offset+size], 'little')

def decode(name,b):
    if len(b)<36 or b[:4]!=name.encode() or num(b,4)!=len(b) or sum(b)%256:
        raise ValueError('invalid ACPI header, length or checksum')
    if name=='SPCR':
        return dict(uart=hex(num(b,44,8)), interface=b[36], irq=num(b,54))
    if name=='FACP':
        f=num(b,129,2)
        return dict(psci=('HVC' if f&2 else 'SMC') if f&1 else 'absent')
    if name=='GTDT':
        return dict(physical_irq=num(b,56), virtual_irq=num(b,64))
    if name!='APIC' or len(b)<44:
        raise ValueError('missing MADT header')
    d=dict(gicd=[],gicr=[],enabled_mpidr=[])
    i=44
    while i<len(b):
        n=num(b,i+1,1)
        if n<2 or i+n>len(b):
            raise ValueError('invalid MADT entry')
        e=b[i:i+n]
        if e[0]==11 and num(e,12)&1:
            d['enabled_mpidr'].append(hex(num(e,68,8)))
        if e[0]==12:
            d['gicd'].append([hex(num(e,8,8)),num(e,20,1)])
        if e[0]==14:
            d['gicr'].append([hex(num(e,4,8)),num(e,12)])
        i+=n
    return d

def table(name):
    try:
        return decode(name,Path('/sys/firmware/acpi/tables',name).read_bytes())
    except (OSError,ValueError) as err:
        return dict(unavailable=type(err).__name__)

def boot_el(log):
    levels=set(re.findall(r'All CPU\(s\) started at (EL[12])\b',log))
    return levels.pop() if len(levels)==1 else 'unknown'

def assess(r):
    if r['arch'] not in ('aarch64','arm64'):
        return ['wrong architecture']
    notes=[]
    if r['linux_boot_el']=='EL1':
        notes.append('Linux entered at EL1. Likely incompatible with EL2 stub. Confirm at EFI.')
    if r['linux_boot_el']=='unknown':
        notes.append('Linux entry EL unknown. Check kernel log access or EFI inventory.')
    for name,key,val in [('SPCR','uart','0x100002600000'),('APIC','gicd',[['0x100100000000',3]]),
                         ('APIC','gicr',[['0x100100140000',16777216]])]:
        actual=r[name].get(key)
        if actual is None:
            notes.append(key+' unknown')
        elif actual!=val:
            notes.append(key+' differs from documented Thelio Astra layout')
    if 'nvme' not in r['pci_drivers']:
        notes.append('No PCI NVMe driver observed. Verify root storage path.')
    notes.append('EFI CurrentEL, timer, boot MPIDR and GICR affinity still need firmware verification.')
    return notes

def probe():
    try:
        log=subprocess.run(['/usr/bin/dmesg'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                           timeout=5,env={'LC_ALL':'C'}).stdout.decode(errors='replace')
    except (OSError,subprocess.TimeoutExpired):
        log=''
    def drivers(bus):
        return sorted({p.resolve().name for p in Path('/sys/bus',bus,'devices').glob('*/driver') if p.is_symlink()})
    r=dict(arch=platform.machine(),linux_page_bytes=os.sysconf('SC_PAGE_SIZE'),
           linux_boot_el=boot_el(log),efi_visible=Path('/sys/firmware/efi').is_dir(),
           pci_drivers=drivers('pci'),virtio_drivers=drivers('virtio'),
           cpu_count=os.cpu_count(),efi_current_el='unmeasured')
    for name in ('APIC','SPCR','FACP','GTDT'):
        r[name]=table(name)
    r['assessment']=assess(r)
    return r

def test():
    def make(name,b):
        b[:4]=name.encode()
        b[4:8]=len(b).to_bytes(4,'little')
        b[9]=0
        b[9]=(-sum(b))%256
        return b
    assert boot_el('CPU: All CPU(s) started at EL1')=='EL1'
    assert boot_el('All CPU(s) started at EL2')=='EL2'
    assert boot_el('EL2 unavailable')=='unknown'
    b=bytearray(44)+bytes([12,24])+bytes(6)+(0x8000000).to_bytes(8,'little')+bytes(4)+bytes([3,0,0,0])
    assert decode('APIC',make('APIC',b))['gicd']==[['0x8000000',3]]
    for bad in [b[:-1],make('APIC',bytearray(44)+bytes([11,0])),make('APIC',bytearray(44)+bytes([14,2]))]:
        try:
            decode('APIC',bad)
        except ValueError:
            continue
        raise AssertionError('bad MADT accepted')
    assert decode('FACP',make('FACP',bytearray(129)+bytes([3,0])))['psci']=='HVC'
    assert decode('SPCR',make('SPCR',bytearray(58)))['uart']=='0x0'
    assert decode('GTDT',make('GTDT',bytearray(68)))['virtual_irq']==0
    print('Self-test passed (synthetic tables and logs only)')

if __name__=='__main__':
    if sys.argv[1:]==['--self-test']:
        test()
    elif len(sys.argv)==1:
        print(json.dumps(probe(),indent=2))
    else:
        sys.exit('usage: python3 oci_a1_probe.py [--self-test]')
