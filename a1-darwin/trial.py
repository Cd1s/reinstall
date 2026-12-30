#!/usr/bin/env python3
"""One optional, interactive XNU experiment for the previously measured A1 host.
Never run on a production VM. A cloud console reset may be required.
"""
import hashlib, json, os, platform, re, shutil, struct, subprocess, sys, tarfile, tempfile
from pathlib import Path as P, Path
import shlex
from urllib.request import urlopen

LAB_REV='59111bfa8fae2878875df44a2258b4bd914164a4'
LAB_SHA='a12618ca4b4173533ed3eab996c240d0a400d51bc74b234ce6674f6951975c50'
EFI=P('/sys/firmware/efi/efivars')
GUID='-8be4df61-93ca-11d2-aa0d-00e098032b8c'
ESP=P('/boot/efi')
DEST=ESP/'EFI/A1DARWIN'
DATA=DEST/'A1LOG.BIN'
IMG=DEST/'trial.efi'
DIR=P('/var/lib/a1-darwin-once')
REPORT=DIR/'report.json'
UNIT=P('/etc/systemd/system/a1-darwin-once.service')
LINK=UNIT.parent/'multi-user.target.wants'/UNIT.name
STATE=DIR/'state.json'
SERVICE=b"""[Unit]
Description=Read A1 XNU trial and remove its temporary boot entry
After=local-fs.target
ConditionPathExists=/var/lib/a1-darwin-once/state.json
ConditionPathExists=!/var/lib/a1-darwin-once/report.json

[Service]
Type=oneshot
UMask=0077
ExecStart=/usr/bin/python3 -I /var/lib/a1-darwin-once/collect.py collect
TimeoutStartSec=60
"""
LABEL='A1DARWIN'
PATH=r'\EFI\A1DARWIN\trial.efi'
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

def decode_receipt(data,tag):
    require(len(data)==65536 and data[:64]==tag.encode() and data[64] in (1,2),'Bad receipt or wrong build')
    a,b=struct.unpack_from('<II',data,68)
    require(0<a<=8192 and 80+a+b<=len(data),'Out of range log')
    loader=data[80:80+a].decode(errors='replace')
    kernel=data[80+a:80+a+b].decode(errors='replace')
    return dict(phase='returned' if data[64]==2 else 'entered',loader_bytes=a,kernel_bytes=b,
                timer_marker='--- loader_return_after expired ---' in kernel,
                return_marker='kernel returned: log at ' in loader,
                darwin_marker='Darwin Kernel Version 12377.121.6' in kernel)

def source_data(tag,path,maxbytes):
    require('..' not in path and not path.startswith('/'),'Unexpected build path')
    root='/var/lib/a1-darwin/'
    if tag=='systemd':
        with P(root+path).open('rb') as f: data=f.read(maxbytes+1)
    else:
        require(re.fullmatch('a1-lab-[0-9a-f]{8}',tag),'Use the name of your completed a1-lab Docker build')
        require(run('docker','inspect','--format','{{.State.Status}}/{{.State.ExitCode}}',tag)=='exited/0','Container has not passed')
        with tempfile.TemporaryFile() as f:
            subprocess.run(['docker','cp',tag+':'+root+path,'-'],stdout=f,timeout=90,check=True)
            f.seek(0)
            with tarfile.open(fileobj=f,mode='r:') as archive:
                m=archive.next()
                require(m and m.isreg() and 0<m.size<=maxbytes and m.name==P(path).name,'Unexpected container output')
                data=archive.extractfile(m).read(maxbytes+1)
    require(0<len(data)<=maxbytes,'Invalid build file length')
    return data

def validated_build(tag):
    r=json.loads(source_data(tag,'latest.json',32768))
    require(r['stage']=='finished' and r['test_passed'] is True and r['build_host']=='aarch64'
            and r['port']=='af2c28996adea7dabcc63fe323a8170e1e8b9dd3'
            and r['apple_xnu']=='ac9718fb1af618d5ce8678d0dc6e8a58f252216f'
            and r['profile']=='neoverse-n1,cntfrq=25000000','Wrong lab build or test failed')
    for path in ['baseline','standalone']:
        q=r[path]
        require(q['test_passed'] is True and q['runner_exit']==0 and q['panic'] is False
                and all(q['milestones'].get(k) is True for k in
                    'profile jump darwin board root pid1 user_board single_cpu arch shell'.split()),'Missing evidence from '+path)
    rec=q['receipt']
    require(q['timer_return'] is True and q['embedded_and_claimed'] is True
            and rec['phase']=='returned' and rec['timer_marker'] is True and rec['return_marker'] is True,
            'Missing timed return or disk log')
    require(re.fullmatch('run-[a-z0-9_]{8}',r['run']),'Invalid work directory')
    prefix=r['run']+'/'
    image=source_data(tag,prefix+'lab-esp/EFI/BOOT/BOOTAA64.EFI',70<<20)
    meta=r['efi']
    sha=hashlib.sha256(image).hexdigest()
    require(sha==meta['sha256'] and len(image)==meta['bytes'] and image[:2]==b'MZ','EFI digest mismatch')
    pe=struct.unpack_from('<I',image,60)[0]
    require(64<=pe<=len(image)-96 and image[pe:pe+6]==b'PE\0\0\x64\xaa' and
            struct.unpack_from('<H',image,pe+92)[0]==10,'Expected an EFI ARM64 application')
    mark=meta['payload_sha256']
    require(re.fullmatch('[0-9a-f]{64}',mark) and mark.encode() in image,'Missing build marker')
    n=meta['payload_bytes']
    require(0<n<=64<<20 and n<len(image),'Invalid payload size')
    start=image.find(struct.pack('<4sI',b'XNUP',n-8))
    require(start>=0 and start%16==0 and hashlib.sha256(image[start:start+n]).hexdigest()==mark,'Bad embedded payload')
    receipt=source_data(tag,prefix+'receipt.bin',65536)
    require(decode_receipt(receipt,mark)==rec,'Disk readback did not match report')
    return image,sha,mark

def verify_previous(r):
    require(r.get('status')=='measured' and r.get('cleanup')=='done' and r.get('efi_el')==1
            and r.get('hz')==25000000 and r.get('granule_16k') is True and r.get('gic_id_field')==1
            and r.get('serial_write_ok') is True and r.get('boot_args_fixture_ok') is True
            and r.get('scratch_addr')=='0x48000000' and r.get('free_status')=='0x0'
            and r.get('largest_aligned_span',[0,0])[1]>=2<<30 and int(r['mpidr'],16)&0xff00ffffff==0,
            'Need a matching successful a1-el1 report')

def match_acpi():
    expect={'SPCR':dict(uart='0x9000000',interface=3,irq=33),'FACP':dict(psci='HVC'),
            'GTDT':dict(physical_irq=30,virtual_irq=27),
            'APIC':dict(gicd=[['0x8000000',3]],gicr=[['0x80a0000',16121856]],
                        enabled_mpidr=['0x0','0x1','0x2','0x3'])}
    for name,value in expect.items():
        require(table(name)==value,'Unexpected '+name+' layout')
    require(any((p/'vendor').read_text().strip()=='0x1af4' and (p/'device').read_text().strip()=='0x1048'
                for p in P('/sys/bus/pci/devices').glob('*')),'Missing PCI VirtIO SCSI')

def check(tag):
    require(os.geteuid()==0 and platform.machine()=='aarch64' and sys.platform=='linux','Needs root on AArch64 Linux')
    match_acpi()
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
    prior=P('/var/lib/a1-el1/report.json')
    require(prior.is_file(),'Missing previous A1 EFI report')
    verify_previous(json.loads(prior.read_text()))
    if tag is None:
        require(shutil.disk_usage(ESP).free>=32<<20,'ESP low on space')
        print('A1 preflight passed. No boot changes. Building and testing in Linux.',flush=True)
        return
    image,digest,mark=validated_build(tag)
    require(shutil.disk_usage(ESP).free>=len(image)+(8<<20),'ESP low on space')
    print(json.dumps(dict(mode='check',esp=part,secure_boot='unknown' if sb is None else 'off',current_first=True,boot_next='unused',image_sha256=digest)))
    return disk,idx,normal,image,digest,mark

def prepare():
    check(None)
    if shutil.which('docker'):
        require(run('docker','context','show')=='default','Use the local default Docker context')
    url='https://raw.githubusercontent.com/Cd1s/reinstall/'+LAB_REV+'/a1-darwin/lab.py'
    with urlopen(url,timeout=50) as response:
        code=response.read(100001)
    require(len(code)<=100000 and hashlib.sha256(code).hexdigest()==LAB_SHA,'Lab download did not match pin')
    d=P(tempfile.mkdtemp(prefix='a1-build-',dir='/root'))
    launcher=d/'lab.py'
    write(launcher,code)
    print('Build folder:',d,flush=True)
    print('After disconnect: python3 -I '+str(launcher)+' status',flush=True)
    cmd=['/usr/bin/python3','-I',str(launcher),'start']
    tag=None
    if not shutil.which('docker') or subprocess.run(['docker','info'],stdout=subprocess.DEVNULL,
                                                     stderr=subprocess.DEVNULL).returncode!=0:
        # Keep the terminal attached for the package review and apt prompt.
        subprocess.run(cmd,check=True)
        tag='systemd'
    else:
        with subprocess.Popen(cmd,stdout=subprocess.PIPE,text=True,errors='replace') as proc:
            for line in proc.stdout:
                print(line,end='',flush=True)
                m=re.fullmatch(r'Reconnect: docker logs --tail 25 (a1-lab-[a-f0-9]{8})',line.strip())
                if tag is None and m: tag=m[1]
            require(proc.wait()==0 and tag,'Build or boot test failed. No boot changes.')
    check(tag)
    print('READY FOR REVIEW. Boot settings unchanged. No reboot requested.')
    print('Build:',tag)
    print('Recheck: python3 -I '+shlex.quote(str(P(__file__).resolve()))+' check '+tag)

def write(p,b):
    f=p.open('xb')
    try:
        with f:
            require(f.write(b)==len(b),'Short write')
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        p.unlink(missing_ok=True)
        raise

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
        require(hashlib.sha256(IMG.read_bytes()).hexdigest()==state['digest'],'EFI file changed')
        IMG.unlink()
    if DATA.exists():
        require(DATA.stat().st_size==65536 and DATA.read_bytes()[:64]==state['tag'].encode(),'Receipt replaced')
        DATA.unlink()
    if DEST.is_dir(): DEST.rmdir()
    if LINK.is_symlink() and os.readlink(LINK)==str(UNIT): LINK.unlink()
    if UNIT.exists() and UNIT.read_bytes()==SERVICE: UNIT.unlink()

def collect():
    state=json.loads(STATE.read_text())
    require(bootid()!=state['boot'],'Still on original boot')
    require(not REPORT.exists(),'Already collected')
    require(os.path.ismount(ESP),'ESP not mounted')
    result=dict(status='not_measured',macos_desktop=False,efi_sha256=state['digest'])
    try:
        with DATA.open('rb') as f: buf=f.read(65537)
        require(len(buf)==65536 and buf[:64]==state['tag'].encode(),'Wrong EFI receipt')
        write(DIR/'receipt.bin',buf)
        if buf[64]!=0:
            result.update(decode_receipt(buf,state['tag']))
            a,b=result['loader_bytes'],result['kernel_bytes']
            log=buf[80:80+a+b]
            write(DIR/'kernel.log',log)
            panic=any(w in log for w in (b'panic(',b'EARLY KERNEL EXCEPTION',b'THE KERNEL HUNG'))
            result.update(panic=panic,
                          pid1_marker=b'user space: /sbin/launchd, pid 1,' in log,
                          shell_marker=b'a shell on the console:' in log)
            result['status']='returned' if (result['phase']=='returned' and result['timer_marker']
                    and result['return_marker'] and not panic) else 'incomplete'
    except (OSError,RuntimeError,ValueError) as exc:
        result.update(status='no valid receipt',error=str(exc)[:240])
    try:
        clean(state)
        result['cleanup']='done'
    except Exception as exc:
        result['cleanup']=str(exc)
    write(REPORT,(json.dumps(result,indent=2)+'\n').encode())
    print(REPORT.read_text())

def launch(tag):
    disk,idx,normal,image,digest,mark=check(tag)
    seed=mark.encode().ljust(65536,b'\0')
    require(sys.stdin.isatty(),'Run the saved script from an interactive terminal')
    print('Experimental native XNU. SSH will disconnect. A serial test shell may be active. If the VM hangs, reset it from OCI.')
    print('Only use a disposable backed-up VM with workloads stopped and working OCI console and reset access.')
    phrase='BOOT-XNU-'+digest[:8]
    require(input('Type '+phrase+' to schedule one boot: ')==phrase,'Cancelled')
    require(check(tag)==(disk,idx,normal,image,digest,mark),'Boot configuration changed')
    source=P(__file__).read_bytes()
    require(source and not (P(__file__).stat().st_mode & 0o022) and P(__file__).stat().st_uid==os.geteuid(),'Use a root-owned file without group or public write access')
    before=entries()
    require(not set(normal)-before,'BootOrder references missing entries')
    DIR.mkdir(mode=0o700)
    created=[]
    n=None
    attempted=False
    made_dest=False
    try:
        DEST.mkdir()
        made_dest=True
        for p,b in [(IMG,image),(DATA,seed),(DIR/'collect.py',source),(UNIT,SERVICE)]:
            write(p,b)
            created.append(p)
        require(IMG.read_bytes()==image and DATA.read_bytes()==seed,'ESP readback failed')
        LINK.symlink_to(UNIT)
        created.append(LINK)
        attempted=True
        run('efibootmgr','-C','-d',disk,'-p',idx,'-L',LABEL,'-l',PATH)
        new=entries()-before
        require(len(new)==1 and owned(next(iter(new))),'New option not verified')
        n=new.pop()
        require(order()==normal and number('BootNext') is None,'Unexpected boot change')
        state_bytes=json.dumps(dict(entry=n,normal=normal,boot=bootid(),tag=mark,digest=digest)).encode()
        write(STATE,state_bytes)
        created.append(STATE)
        os.sync()
        print('Trial Boot'+n+', original first Boot'+normal[0]+'. Report: '+str(REPORT),flush=True)
        run('efibootmgr','-n',n)
        require(number('BootNext')==n and order()==normal,'BootNext verification failed')
        run('systemctl','reboot')
    except BaseException:
        if attempted:
            for candidate in entries()-before:
                if owned(candidate): remove_option(candidate,normal)
        for p in reversed(created):
            if p==LINK:
                if LINK.is_symlink() and os.readlink(LINK)==str(UNIT): p.unlink()
            elif p.exists() and p!=STATE:
                expected={IMG:image,DATA:seed,DIR/'collect.py':source,UNIT:SERVICE}
                if p.read_bytes()==expected[p]: p.unlink()
            elif p==STATE and p.exists() and p.read_bytes()==state_bytes:
                p.unlink()
        for p in ([DEST] if made_dest else [])+[DIR]:
            try: p.rmdir()
            except OSError: pass
        raise


if __name__=='__main__':
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C',HOME='/root')
    try:
        args=sys.argv[1:]
        if args==['prepare']:
            prepare()
        elif args==['collect']:
            collect()
        else:
            require(len(args)==2 and args[0] in ('check','reboot'),'Use prepare, or check/reboot with a specific a1-lab container name or systemd')
            (check if args[0]=='check' else launch)(args[1])
    except Exception as e:
        sys.exit('Stopped: '+str(e))
