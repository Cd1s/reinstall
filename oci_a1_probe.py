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
    if 'CPUs started in inconsistent modes' in log:
        return 'inconsistent'
    levels=set(re.findall(r'All CPU\(s\) started at (EL[12])\b',log))
    return levels.pop() if len(levels)==1 else ('inconsistent' if levels else 'unknown')

def kernel_lines():
    # Read this boot only. Restrict the journal to kernel transport and selected messages.
    pattern='All CPU|inconsistent modes|Booting Linux on physical CPU|arch_timer:|HYP mode'
    commands={'dmesg':['/usr/bin/dmesg','--kernel'],
              'journal':['/usr/bin/journalctl','-k','-b','0','--no-pager','-o','cat','--quiet',
                         '--grep='+pattern,'--case-sensitive=yes','-n','100']}
    logs={}
    status={}
    for name,cmd in commands.items():
        try:
            p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                             timeout=10,env={'LC_ALL':'C'})
            lines=p.stdout.decode(errors='replace').splitlines()
            logs[name]='\n'.join(line for line in lines if re.search(pattern,line))
            status[name]=dict(exit_code=p.returncode,el=boot_el(logs[name]))
        except (OSError,subprocess.TimeoutExpired) as err:
            status[name]=dict(error=type(err).__name__)
    return '\n'.join(logs.values()),status

def boot_facts(log):
    timer=re.search(r'arch_timer:.*?running at ([0-9.]+)MHz',log)
    cpu=re.search(r'Booting Linux on physical CPU (0x[0-9a-fA-F]+)',log)
    return dict(linux_boot_el=boot_el(log),
                timer_mhz_reported=timer.group(1) if timer else None,
                linux_boot_mpidr=cpu.group(1) if cpu else None,
                hyp_unavailable_message=bool(re.search(r'HYP mode not available',log)))

def root_drivers():
    # Walk device mapper/MD backing devices without printing disk identifiers.
    seen=set()
    drivers=set()
    def visit(path):
        path=path.resolve()
        if path in seen or not path.is_dir():
            return
        seen.add(path)
        for parent in (path,*path.parents):
            if (parent/'driver').is_symlink():
                drivers.add((parent/'driver').resolve().name)
        for child in (path/'slaves').glob('*'):
            visit(child)
    dev=os.stat('/').st_dev
    visit(Path('/sys/dev/block')/f'{os.major(dev)}:{os.minor(dev)}')
    return sorted(drivers)

def assess(r):
    if r['arch'] not in ('aarch64','arm64'):
        return ['wrong architecture']
    notes=[]
    if r['linux_boot_el']=='EL1':
        notes.append('Linux entered at EL1. Likely incompatible with EL2 stub. Confirm at EFI.')
    if r['linux_boot_el']=='unknown':
        notes.append('Linux entry EL unknown. Check log_sources or EFI inventory.')
    if r['linux_boot_el']=='inconsistent':
        notes.append('Conflicting CPU boot modes. Do not infer a single EL.')
    if 'virtio_scsi' in r.get('root_drivers',[]):
        notes.append('Linux root uses VirtIO SCSI. The Astra NVMe path cannot serve it directly.')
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


def efi_info(base=Path('/sys/firmware/efi/efivars')):
    # Return only flags. Never emit boot labels, paths, device IDs or variable contents.
    suffix='-8be4df61-93ca-11d2-aa0d-00e098032b8c'
    result={'secure_boot':None,'setup_mode':None,'shell_label_seen':None,
            'boot_entries_read':0,'boot_next_present':None}
    for name,key in [('SecureBoot','secure_boot'),('SetupMode','setup_mode')]:
        try:
            data=(base/(name+suffix)).read_bytes()
            if len(data)==5 and data[4] in (0,1):
                result[key]=bool(data[4])
        except OSError:
            pass
    try:
        files=list(base.iterdir())
    except OSError:
        return result
    if files:
        result['boot_next_present']=any(p.name=='BootNext'+suffix for p in files)
    for p in files:
        if not re.fullmatch(r'Boot[0-9A-Fa-f]{4}'+suffix,p.name):
            continue
        try:
            with p.open('rb') as f:
                label=f.read(1034)[10:].decode('utf-16-le',errors='ignore').split('\0')[0]
        except OSError:
            continue
        if label:
            result['boot_entries_read']+=1
            result['shell_label_seen']=bool(result['shell_label_seen'] or 'shell' in label.lower())
    return result

def ecam(data):
    if (len(data)<44 or data[:4]!=b'MCFG' or num(data,4)!=len(data)
            or (len(data)-44)%16 or sum(data)%256):
        raise ValueError('invalid MCFG')
    return [dict(base=hex(num(data,i,8)),segment=num(data,i+8,2),
                 buses=[data[i+10],data[i+11]]) for i in range(44,len(data),16)]

def extra():
    try:
        windows=ecam(Path('/sys/firmware/acpi/tables/MCFG').read_bytes())
    except (OSError,ValueError):
        windows=None
    devices=[]
    for dev in sorted(Path('/sys/bus/pci/devices').glob('*')):
        if read(dev/'vendor')!='0x1af4':
            continue
        types=sorted({(p/'driver').resolve().name for p in dev.glob('virtio*') if (p/'driver').is_symlink()})
        devices.append(dict(bdf=dev.name,device=read(dev/'device'),drivers=types))
    ranges=[]
    for line in read('/proc/iomem').splitlines():
        m=re.fullmatch(r'([0-9a-f]+)-([0-9a-f]+) : System RAM',line)
        if m and int(m[2],16)>int(m[1],16):
            ranges.append([hex(int(m[1],16)),hex(int(m[2],16))])
    return dict(efi=efi_info(),pci_ecam=windows,virtio_pci=devices,
                guest_ram_ranges_inclusive=ranges or None,
                granule_16k='in use' if platform.machine() in ('aarch64','arm64') and os.sysconf('SC_PAGE_SIZE')==16384 else 'unknown',
                serial_console_active=any(n.startswith(('ttyAMA','ttyS','hvc')) for n in read('/sys/class/tty/console/active').split()) or None)

def probe():
    log,status=kernel_lines()
    def drivers(bus):
        return sorted({p.resolve().name for p in Path('/sys/bus',bus,'devices').glob('*/driver') if p.is_symlink()})
    r=dict(arch=platform.machine(),linux_page_bytes=os.sysconf('SC_PAGE_SIZE'),
           **boot_facts(log),log_sources=status,root_drivers=root_drivers(),efi_visible=Path('/sys/firmware/efi').is_dir(),
           pci_drivers=drivers('pci'),virtio_drivers=drivers('virtio'),
           cpu_count=os.cpu_count(),efi_current_el='unmeasured')
    for name in ('APIC','SPCR','FACP','GTDT'):
        r[name]=table(name)
    r.update(extra())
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
    assert boot_el('All CPU(s) started at EL1\nAll CPU(s) started at EL2')=='inconsistent'
    assert boot_el('CPU: CPUs started in inconsistent modes')=='inconsistent'
    f=boot_facts('Booting Linux on physical CPU 0x0000000000 [0x1234]\narch_timer: cp15 timer(s) running at 25.00MHz (virt).\nkvm: HYP mode not available')
    assert f['linux_boot_el']=='unknown' and f['hyp_unavailable_message']
    assert f['timer_mhz_reported']=='25.00' and f['linux_boot_mpidr']=='0x0000000000'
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
    assert ecam(make('MCFG',bytearray(44)+bytes(8)+bytes([0,0,0,255])+bytes(4)))[0]['buses']==[0,255]
    print('Self-test passed (synthetic tables and logs only)')

if __name__=='__main__':
    if sys.argv[1:]==['--self-test']:
        test()
    elif len(sys.argv)==1:
        print(json.dumps(probe(),indent=2))
    else:
        sys.exit('usage: python3 oci_a1_probe.py [--self-test]')
