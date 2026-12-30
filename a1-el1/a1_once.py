#!/usr/bin/python3
"""A1 UEFI one-shot. Run from a file, Python >=3.8. Default is check only."""
import base64, hashlib, json, os, platform, re, shutil, struct, subprocess, sys
from pathlib import Path as P

IMAGE=base64.b64decode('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cmVnAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAQAAAAAAAAAQAAAAAAEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABAAAAwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=')
DIGEST='bbaa57fd4a8cdddfd8b28e8453a8e88e141fbe369f042aa2b914a36bd0791acb'
EFI=P('/sys/firmware/efi/efivars')
GUID='-8be4df61-93ca-11d2-aa0d-00e098032b8c'
DATA=EFI/'A1Probe3-96034eca-31ab-4c91-bf5a-e8a93903b2d1'
ESP=P('/boot/efi')
DEST=ESP/'EFI/A1Probe3'
IMG=DEST/'probe.efi'
DIR=P('/var/lib/a1-el1')
REPORT=DIR/'report.json'
UNIT=P('/etc/systemd/system/a1-el1.service')
LINK=UNIT.parent/'multi-user.target.wants'/UNIT.name
STATE=DIR/'state.json'
SERVICE=b"""[Unit]
Description=Collect one A1 EFI probe
After=local-fs.target
ConditionPathExists=/var/lib/a1-el1/state.json
ConditionPathExists=!/var/lib/a1-el1/report.json

[Service]
Type=oneshot
UMask=0077
ExecStart=/usr/bin/python3 -I /var/lib/a1-el1/collect.py collect
TimeoutStartSec=60
"""
LABEL='A1Probe3'
PATH=r'\EFI\A1Probe3\probe.efi'
def require(ok,msg):
    if not ok:
        raise RuntimeError(msg)

def run(*cmd):
    return subprocess.run(cmd,check=True,stdout=subprocess.PIPE,text=True,timeout=20).stdout.strip()

def var(name):
    try:
        return (EFI/(name+GUID)).read_bytes()[4:]
    except FileNotFoundError:
        return None

def number(name):
    b=var(name)
    if b is None: return None
    require(len(b)==2,'bad '+name)
    return '%04X'%int.from_bytes(b,'little')

def order():
    b=var('BootOrder')
    require(b and len(b)%2==0,'No usable BootOrder')
    return ['%04X'%v for v in struct.unpack('<%dH'%(len(b)//2),b)]

def entries():
    return {p.name[4:8] for p in EFI.glob('Boot????'+GUID) if re.fullmatch('Boot[0-9A-F]{4}',p.name[:8])}

def owned(n):
    b=var('Boot'+n) or b''
    return b[6:].startswith((LABEL+'\0').encode('utf-16le')) and PATH.encode('utf-16le') in b

def bootid():
    return P('/proc/sys/kernel/random/boot_id').read_text().strip()

def verify_previous(r):
    require(r.get('status')=='measured' and r.get('cleanup')=='done' and r.get('efi_el')==1
            and r.get('hz')==25000000 and r.get('granule_16k') is True
            and int(r['mpidr'],16)&0xff00ffffff==0, 'Previous A1 probe does not match the EL1 single-CPU test profile')

def check():
    require(os.geteuid()==0 and platform.machine()=='aarch64' and sys.platform=='linux','Needs root on AArch64 Linux')
    require(hashlib.sha256(IMAGE).hexdigest()==DIGEST,'EFI checksum mismatch')
    require(P('/run/systemd/system').is_dir() and P('/usr/bin/python3').exists() and LINK.parent.is_dir(),'Requires systemd and /usr/bin/python3')
    for name in ('findmnt','lsblk','efibootmgr','systemctl'):
        require(shutil.which(name),'Missing '+name)
    require(not any(os.path.lexists(p) for p in (DIR,UNIT,LINK,DEST,DATA)),'Previous probe or output exists. No changes.')
    require(run('findmnt','-rn','-M',str(EFI),'-o','FSTYPE')=='efivarfs' and not os.statvfs(EFI).f_flag & os.ST_RDONLY,'Need writable efivarfs')
    require(run('findmnt','-rn','-M',str(ESP),'-o','FSTYPE')=='vfat' and (ESP/'EFI').is_dir() and not os.statvfs(ESP).f_flag & os.ST_RDONLY,'Need writable FAT ESP at /boot/efi')
    part=run('findmnt','-rn','-M',str(ESP),'-o','SOURCE')
    require(re.fullmatch('/dev/[a-zA-Z0-9._-]+',part),'Unexpected ESP device')
    parent=run('lsblk','-ndro','PKNAME',part)
    require(re.fullmatch('[a-zA-Z0-9._-]+',parent),'Ambiguous ESP parent')
    disk='/dev/'+parent
    idx=(P('/sys/class/block')/P(part).name/'partition').read_text().strip()
    require(idx.isdigit() and run('lsblk','-ndro','PARTTYPE',part).lower()=='c12a7328-f81f-11d2-ba4b-00a0c93ec93b','Not a GPT ESP')
    sb=var('SecureBoot')
    require(sb in (None,b'\0'),'Secure Boot enabled or unexpected flag. Do not disable it.')
    require(number('BootNext') is None,'BootNext already set')
    normal=order()
    current=number('BootCurrent')
    require(current and current==normal[0] and (var('Boot'+current) or bytes(1))[0]&1,'Current Linux boot is not the first active BootOrder entry')
    before=entries()
    require(not set(normal)-before,'BootOrder references missing entries')
    require(not any(owned(n) for n in before),'Old probe boot option exists')
    require('-C' in run('efibootmgr','--help'),'efibootmgr must support --create-only')
    require(shutil.disk_usage(ESP).free>=1048576,'ESP low on space')
    prior=P('/var/lib/a1-once/report.json')
    require(prior.is_file(),'Missing previous A1 EFI report')
    verify_previous(json.loads(prior.read_text()))
    print(json.dumps(dict(mode='check',esp=part,secure_boot='unknown' if sb is None else 'off',current_first=True,boot_next='unused',image_sha256=DIGEST)))
    return disk,idx,normal

def write(p,b):
    with p.open('xb') as f:
        f.write(b)
        f.flush()
        os.fsync(f.fileno())

def parse(b):
    require(len(b)==116 and b[:4]==b'\x06\0\0\0','Unexpected variable size or attributes')
    el,hz,mpidr,mm,base,size=struct.unpack('<6Q',b[4:52])
    require(el in (1,2) and 0<hz<2**32 and (base|size)%16384==0 and base+size<=2**64,'Invalid readings')
    gran=(mm>>20)&15
    ticks,gic,addr,alloc,entry,free,serial,count=struct.unpack('<8Q',b[52:])
    require(entry in (0,1),'Unexpected entry result')
    if entry or alloc==0:
        require(alloc==0 and addr!=0 and base<=addr and addr+16384<=base+size
                and addr%(32<<20)==0,'Bad allocation range')
    if entry:
        require(el==1 and hz==25000000 and gran in (1,2),'Inconsistent entry data')
    return dict(counter_ticks=ticks, counter_us=round(ticks*1000000/hz,1),
                gic_id_field=gic if el==1 else None, scratch_addr=hex(addr) if alloc==0 else None,
                allocate_status=hex(alloc), boot_args_fixture_ok=bool(entry), free_status=hex(free),
                serial_status=hex(serial), serial_write_ok=serial==0 and count==24,
                xnu_started=False,status='measured' ,efi_el=el,hz=hz,mpidr=hex(mpidr),mmfr0=hex(mm),TGran16=gran,
                granule_16k={0:False,1:True,2:True}.get(gran),largest_aligned_span=[hex(base),size] if size else None)

def remove_option(n,normal):
    require(n and re.fullmatch('[0-9A-F]{4}',n),'Bad entry')
    require(order()==normal and n not in normal,'BootOrder changed. Inspect manually.')
    if var('Boot'+n) is not None:
        require(owned(n),'Option was replaced')
        if number('BootNext')==n:
            run('efibootmgr','-N')
            require(number('BootNext') is None,'BootNext still set')
        run('efibootmgr','-b',n,'-B')
    require(number('BootNext')!=n and var('Boot'+n) is None and order()==normal,'Check boot entries')

def clean(state):
    remove_option(state['entry'],state['normal'])
    if IMG.exists():
        require(IMG.read_bytes()==IMAGE,'EFI file changed')
        IMG.unlink()
    if DEST.is_dir(): DEST.rmdir()
    if LINK.is_symlink() and os.readlink(LINK)==str(UNIT): LINK.unlink()
    if UNIT.exists() and UNIT.read_bytes()==SERVICE: UNIT.unlink()

def collect():
    state=json.loads(STATE.read_text())
    require(bootid()!=state['boot'],'Still on original boot')
    require(not REPORT.exists(),'Already collected')
    try:
        result=parse(DATA.read_bytes())
    except FileNotFoundError:
        result=dict(status='no EFI data: option skipped, variable unavailable or extra reset')
    except (OSError,RuntimeError) as e:
        result=dict(status=str(e))
    try:
        require(os.path.ismount(ESP),'ESP not mounted')
        clean(state)
        result['cleanup']='done'
    except Exception as e:
        result['cleanup']=str(e)
    write(REPORT,(json.dumps(result,indent=2)+'\n').encode())
    print(REPORT.read_text())

def launch():
    disk,idx,normal=check()
    require(sys.stdin.isatty(),'Run the saved script from an interactive terminal')
    print('Unsigned experimental UEFI probe. Secure Boot may be unknown. SSH will disconnect.')
    print('Only proceed with OCI serial console open, a recovery plan and workloads stopped.')
    require(input('Type REBOOT-EL1 to reboot once: ')=='REBOOT-EL1','Cancelled')
    require(check()==(disk,idx,normal),'Boot configuration changed')
    source=P(__file__).read_bytes()
    require(source and not (P(__file__).stat().st_mode & 0o022) and P(__file__).stat().st_uid==os.geteuid(),'Use a root-owned file without group or public write access')
    before=entries()
    require(not set(normal)-before,'BootOrder references missing entries')
    DIR.mkdir(mode=0o700)
    created=[]
    n=None
    attempted=False
    try:
        DEST.mkdir()
        for p,b in [(IMG,IMAGE),(DIR/'collect.py',source),(UNIT,SERVICE)]:
            write(p,b)
            created.append(p)
        require(IMG.read_bytes()==IMAGE,'ESP readback failed')
        LINK.symlink_to(UNIT)
        created.append(LINK)
        attempted=True
        run('efibootmgr','-C','-d',disk,'-p',idx,'-L',LABEL,'-l',PATH)
        new=entries()-before
        require(len(new)==1 and owned(next(iter(new))),'New option not verified')
        n=new.pop()
        require(order()==normal and number('BootNext') is None,'Unexpected boot change')
        write(STATE,json.dumps(dict(entry=n,normal=normal,boot=bootid())).encode())
        created.append(STATE)
        os.sync()
        print('Probe Boot'+n+', original first Boot'+normal[0]+'. Report: '+str(REPORT),flush=True)
        run('efibootmgr','-n',n)
        require(number('BootNext')==n and order()==normal,'BootNext verification failed')
        run('systemctl','reboot')
    except BaseException:
        if attempted:
            for candidate in entries()-before:
                if owned(candidate): remove_option(candidate,normal)
        for p in reversed(created): p.unlink(missing_ok=True)
        for p in (DEST,DIR):
            try: p.rmdir()
            except OSError: pass
        raise

if __name__=='__main__':
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C')
    try:
        cmd=sys.argv[1:] or ['check']
        require(len(cmd)==1 and cmd[0] in ('check','reboot','collect'),'Use check, reboot or collect')
        {'check':check,'reboot':launch,'collect':collect}[cmd[0]]()
    except Exception as e:
        sys.exit('Stopped: '+str(e))
