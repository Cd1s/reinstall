#!/usr/bin/env python3
"""Build plain ARM64 XNU and boot a RAM-only test root under QEMU TCG.
No EFI installation, no host block devices, no kernel modules. Run from a saved file.
"""
import hashlib, json, os, re, secrets, shutil, struct, subprocess, sys, tempfile, time
from pathlib import Path

PORT='af2c28996adea7dabcc63fe323a8170e1e8b9dd3'
XNU='ac9718fb1af618d5ce8678d0dc6e8a58f252216f'
SDK='87295f1333980f7d0d6f69a0c6ba57fa11fe5c6d'
DEPS=('build-essential ca-certificates git curl python3 perl xz-utils flex bison m4 autoconf automake '
      'gawk clang-19 lld-19 llvm-19 libncurses-dev zlib1g-dev libssl-dev pkg-config '
      'qemu-system-arm qemu-efi-aarch64 qemu-system-data qemu-utils dosfstools mtools file '
      'uuid-dev rsync bc xxd bzip2 patch procps unzip cpio hostname').split()
BIN=Path('/usr/lib/llvm-19/bin')
ROOT=Path('/var/lib/a1-darwin')
HERE=Path(__file__).resolve()
CPU='neoverse-n1,cntfrq=25000000'
ENV_PATH='/usr/lib/llvm-19/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin'
def require(condition,message):
    if not condition:
        raise RuntimeError(message)

def patch_loader(src):
    needle='uint64_t cntfrq = READ_SYSREG(CNTFRQ_EL0);'
    require(src.count(needle)==1 and 'A1LAB EL=' not in src,'Unrecognized loader')
    return src.replace(needle,needle+r'''
    uint64_t lab_el;
    __asm__ volatile ("mrs %0, CurrentEL" : "=r" (lab_el));
    print("A1LAB EL=%u FREQ=%u\n", (unsigned)((lab_el >> 2) & 3), (unsigned)cntfrq);''')

def validate_board(dts):
    for key,value in [('gic-dist',0x8000000),('gic-redist',0x80a0000),('uart',0x9000000)]:
        m=re.search(r'^\s*'+key+r'\s*=\s*<(0x[0-9a-fA-F]+)>;',dts,re.M)
        require(m and int(m[1],16)==value,'Mismatched '+key)
    require('psci = "hvc";' in dts,'Expected HVC')

def kernel_info(file):
    data=file.read_bytes()
    require(len(data)>=32,'Truncated Mach-O')
    magic,cpu,sub,kind,n,total,_,_=struct.unpack_from('<8I',data)
    require((magic,cpu,kind)==(0xfeedfacf,0x100000c,2) and (sub&0xffffff) in (0,1),'Expected plain ARM64 MH_EXECUTE')
    require(0<n<=65536 and 8*n<=total<=min(16<<20,len(data)-32),'Invalid command area')
    pc=None
    ranges=[]
    pos=32
    for _ in range(n):
        require(pos+8<=32+total,'Truncated command')
        cmd,sz=struct.unpack_from('<II',data,pos)
        require(sz>=8 and sz%8==0 and pos+sz<=32+total,'Invalid command')
        if cmd==0x19:
            require(sz>=72,'Short segment')
            va,vs,off,fs,_,prot,ns=struct.unpack_from('<4Q3I',data,pos+24)
            require(sz==72+80*ns and fs<=vs and off+fs<=len(data) and va+vs<=1<<64,'Invalid segment')
            if prot&4: ranges.append((va,fs,off))
        elif cmd==5:
            require(sz>=288 and pc is None and struct.unpack_from('<II',data,pos+8)==(6,68),'Bad ARM thread command')
            pc=struct.unpack_from('<Q',data,pos+272)[0]
        pos+=sz
    require(pos==32+total and pc and pc%4==0,'Missing or unaligned kernel entry')
    offsets=[pc-va+off for va,fs,off in ranges if va<=pc and pc+4<=va+fs]
    require(len(offsets)==1 and offsets[0]>=32+total,'Entry not in unique executable content')
    return dict(sha256=hashlib.sha256(data).hexdigest(),bytes=len(data),entry_va=hex(pc),entry_offset=hex(offsets[0]))

def verdict(log,rc):
    lines=re.sub(r'\x1b\[[0-9;?]*[a-zA-Z]','',log.replace('\r','')).splitlines()
    signals=[('profile',r'A1LAB EL=1 FREQ=25000000\b'),('jump',r'jumping to [0-9a-fA-F]+'),
             ('darwin',r'^Darwin Kernel Version 12377\.121\.6\b'),
             ('board',r'(?:^board: qemu-virt(?: |$)|board: qemu-virt \(QEMU virt \(aarch64\)\): virtio\b|^backlight: board qemu-virt, backend )'),
             ('root',r'apfs: volume 0 "Root"'),('pid1',r'user space: /sbin/launchd, pid 1\b'),
             ('user_board',r'^\s+board\s+qemu-virt \(QEMU virt \(aarch64\)\)$'),
             ('single_cpu',r'^\s+processors\s+1$'),('arch',r'^\s+machine\s+arm64$'),
             ('shell',r'a shell on the console')]
    seen={}
    for k,pattern in signals:
        seen[k]=next((i for i,s in enumerate(lines) if re.search(pattern,s)),None)
    panic=any(re.search(r'panic\(|EARLY KERNEL EXCEPTION|THE KERNEL HUNG|Kernel panic',s,re.I) for s in lines)
    # Board discovery and APFS attachment are independent. The kernel can
    # concatenate a long config line with the following board record.
    order=[i for k,i in seen.items() if k!='board']
    passed=(rc==0 and not panic and None not in seen.values() and
            seen['darwin']<seen['board']<seen['pid1'] and all(a<b for a,b in zip(order,order[1:])))
    return dict(mode='QEMU TCG, 1 vCPU, 6 GiB, APFS RAM disk',native_oci=False,macos_desktop=False,
                milestones={k:i is not None for k,i in seen.items()},panic=panic,runner_exit=rc,
                darwin_version=lines[seen['darwin']][:180] if seen['darwin'] is not None else None,
                test_passed=passed)

def replace_one(s,old,new):
    require(s.count(old)==1,'Unexpected upstream code around '+old[:45])
    return s.replace(old,new)

def embedded_source(source,size):
    require("a1_xnup" not in source,"Already embedded")
    require(32<=size<=64*1024**2,'Bad XNUP length')
    marker='#include "src/conventions.h"'
    # The EFI image owns its read-only section. No QEMU generic loader, USB
    # transfer, fixed payload address, or unclaimed RAM to copy a payload to.
    decl=r'''
extern const unsigned char a1_xnup[@SIZE@];
__asm__(".section .rdata,\"dr\"\n"
        ".balign 16\n.globl a1_xnup\na1_xnup:\n.incbin \"a1.xnup\"\n.text\n");
#define PAYLOAD_BASE ((uint64_t)(uintptr_t)a1_xnup)
#define PAYLOAD_MAX_SIZE ((uint64_t)sizeof(a1_xnup))
'''.replace('@SIZE@',str(size))
    source=replace_one(source,marker,decl+marker)
    source=replace_one(source,'install_exception_hook();',r'''print("A1LAB EMBEDDED=%u\n", (unsigned)sizeof(a1_xnup));
    if (!parse_payload(&pi, 0) || pi.kernel == NULL || pi.usb_mode || pi.forced_base)
        return 0x8000000000000001ULL;
    install_exception_hook();''')
    source=replace_one(source,'\n\treboot();','\n    print("A1LAB EFI RESET\\n");\n    reboot();')
    return source

def measured_window(source):
    # Use only the first 2 GiB at the measured A1 base, and only when the
    # entire range belongs to one free descriptor AND AllocatePages succeeds.
    anchor='lo = (lo + BASE_ALIGN - 1) & ~(BASE_ALIGN - 1);'
    source=replace_one(source,anchor,'''if (lo > 0x48000000ULL || hi < 0xc8000000ULL) continue;
        lo = 0x48000000ULL;
        hi = 0xc8000000ULL;
        '''+anchor)
    return replace_one(source,'if (win_size != 0) {','if (pi->forced_base) return 0;\n    if (win_size != 0) {')

def efi_info(image,payload):
    require(32<=len(payload)<=64*1024**2 and payload[:4]==b'XNUP' and
            struct.unpack_from('<I',payload,4)[0]==len(payload)-8,'Invalid XNUP')
    require(image[:2]==b'MZ' and len(image)>=64,'Missing EFI image')
    pe=struct.unpack_from('<I',image,60)[0]
    require(64<=pe<=len(image)-96 and image[pe:pe+4]==b'PE\0\0','Bad PE header')
    cpu,n=struct.unpack_from('<HH',image,pe+4)
    length=struct.unpack_from('<H',image,pe+20)[0]
    table=pe+24+length
    require(cpu==0xaa64 and 1<=n<=96 and length>=70 and table+40*n<=len(image) and
            struct.unpack_from('<H',image,pe+24)[0]==0x20b and
            struct.unpack_from('<H',image,pe+24+68)[0]==10,'Expected AArch64 EFI application')
    i=image.find(payload)
    require(i>=0 and i%16==0 and image.find(payload,i+1)<0,'Missing or duplicate XNUP')
    for k in range(n):
        p=table+40*k
        vs,va,fs,off=struct.unpack_from('<4I',image,p+8)
        perms=struct.unpack_from('<I',image,p+36)[0]
        if off<=i and i+len(payload)<=off+min(vs,fs) and off+fs<=len(image):
            require(perms&0xe0000000==0x40000000 and (i-off+va)%16==0,'Expected aligned read-only XNUP')
            return dict(bytes=len(image),sha256=hashlib.sha256(image).hexdigest(),payload_bytes=len(payload))
    raise RuntimeError('XNUP not in a mapped PE section')

# Save a bounded log to ONE seeded file on the firmware volume. With no seed
# or with a different build, EFI reports failure and never starts XNU.
RECEIPT = r'''
typedef struct {
    uint32_t rev;
    efi_handle parent;
    efi_system_table *system;
    efi_handle device;
} lab_loaded;
typedef struct lab_file lab_file;
struct lab_file {
    uint64_t rev;
    efi_status (EFIAPI *open)(lab_file *,lab_file **,char16 *,uint64_t,uint64_t);
    efi_status (EFIAPI *close)(lab_file *);
    void *remove;
    efi_status (EFIAPI *read)(lab_file *,uint64_t *,void *);
    efi_status (EFIAPI *write)(lab_file *,uint64_t *,const void *);
    void *get_position;
    efi_status (EFIAPI *seek)(lab_file *,uint64_t);
    void *get_info,*set_info;
    efi_status (EFIAPI *flush)(lab_file *);
};
typedef struct lab_fs {
    uint64_t rev;
    efi_status (EFIAPI *open_volume)(struct lab_fs *,lab_file **);
} lab_fs;
static const char lab_tag[] = "@SHA@";
static unsigned char lab_result[65536];
static int lab_record(const char *msg,uint64_t n,int complete)
{
    static const efi_guid li={0x5b1b31a1,0x9562,0x11d2,{0x8e,0x3f,0,0xa0,0xc9,0x69,0x72,0x3b}};
    static const efi_guid sf={0x964e5b22,0x6459,0x11d2,{0x8e,0x39,0,0xa0,0xc9,0x69,0x72,0x3b}};
    lab_loaded *img=NULL;
    lab_fs *fs=NULL;
    lab_file *dir=NULL,*out=NULL;
    if (EFI_ERROR(BS->handle_protocol(IMAGE,&li,(void **)&img)) || !img ||
        EFI_ERROR(BS->handle_protocol(img->device,&sf,(void **)&fs)) || !fs ||
        EFI_ERROR(fs->open_volume(fs,&dir)) || !dir) return 0;
    efi_status status=dir->open(dir,&out,(char16 *)L"\\EFI\\A1DARWIN\\A1LOG.BIN",3,0);
    dir->close(dir);
    if (EFI_ERROR(status) || !out) return 0;
    int ok=0;
    uint64_t bytes=sizeof(lab_result);
    char extra;
    uint64_t end=1;
    if (out->read(out,&bytes,lab_result) || bytes!=sizeof(lab_result) ||
        out->read(out,&end,&extra) || end!=0 ||
        memcmp(lab_result,lab_tag,64)!=0 || lab_result[64]!=(complete ? 1 : 0) ||
        out->seek(out,0)) goto done;
    memset(lab_result+64,0,sizeof(lab_result)-64);
    lab_result[64]=complete ? 2 : 1;
    uint32_t loader_len=log_len>8192 ? 8192 : log_len;
    uint32_t count=msg==NULL ? 0 : n>sizeof(lab_result)-80-loader_len ? sizeof(lab_result)-80-loader_len : n;
    memcpy(lab_result+68,&loader_len,4);
    memcpy(lab_result+72,&count,4);
    memcpy(lab_result+80,log_buf+log_len-loader_len,loader_len);
    if (count) memcpy(lab_result+80+loader_len,msg+n-count,count);
    if (out->write(out,&bytes,lab_result) || bytes!=sizeof(lab_result) || out->flush(out)) goto done;
    ok=1;
done:
    if (out->close(out)) ok=0;
    return ok;
}
'''
def make_receipt_source(src,tag):
    require(re.fullmatch('[a-f0-9]{64}',tag),'Invalid receipt tag')
    marker='#include "src/run.c"'
    src=replace_one(src,marker,RECEIPT.replace('@SHA@',tag)+marker)
    return replace_one(src,'install_exception_hook();',r'''if (!lab_record(NULL,0,0)) {
        print("A1LAB NO RECEIPT FILE\n");
        return EFI_ERROR_BIT | 21;
    }
    install_exception_hook();''')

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

def prepare_scsi(work,tag):
    image=work/'esp.fat'
    with image.open('xb') as f: f.truncate(128*1024**2)
    run('mkfs.fat','-F','32',image)
    for folder in ['::/EFI','::/EFI/BOOT','::/EFI/A1DARWIN']:
        run('mmd','-i',image,folder)
    run('mcopy','-i',image,work/'lab-esp/EFI/BOOT/BOOTAA64.EFI','::/EFI/BOOT/BOOTAA64.EFI')
    seed=work/'seed.bin'
    seed.write_bytes(tag.encode().ljust(65536,b'\0'))
    run('mcopy','-i',image,seed,'::/EFI/A1DARWIN/A1LOG.BIN')

def build_standalone(port,work,kernel):
    d=port/'arch/arm64/boot'
    payload=d/'a1.xnup'
    run('python3',d/'mkpayload.py','-o',payload,'kernel='+str(kernel),'ramdisk='+str(work/'root.img'),
        '--cmdline=-v cpus=1 rd=md0 loader_return_after=30',cwd=port)
    src=d/'loader.c'
    tag=hashlib.sha256(payload.read_bytes()).hexdigest()
    src.write_text(make_receipt_source(embedded_source(src.read_text(),payload.stat().st_size),tag))
    handoff=d/'src/run.c'
    handoff.write_text(replace_one(handoff.read_text(),'write_logs(klog, klog_len);',
                   r'''print("A1LAB RECEIPT=%u\n", (unsigned)lab_record(klog,klog_len,1));
    write_logs(klog, klog_len);'''))
    logs=d/'src/logstore.c'
    logs.write_text(replace_one(logs.read_text(),'efi_block_io *bio = find_log_partition();',
                                'efi_block_io *bio = NULL; /* only the console */'))
    win=d/'src/window.c'
    win.write_text(measured_window(win.read_text()))
    os.environ['LOADER_BASE']='0x150000000'
    run('arch/arm64/boot/build.sh',cwd=port)
    target=work/'lab-esp/EFI/BOOT/BOOTAA64.EFI'
    target.parent.mkdir(parents=True)
    shutil.copyfile(d/'loader.efi',target)
    result=efi_info(target.read_bytes(),payload.read_bytes())
    prepare_scsi(work,tag)
    result['payload_sha256']=tag
    return result

def standalone_cmd(work):
    return ['qemu-system-aarch64','-machine','virt,gic-version=3','-cpu',CPU,'-accel','tcg,tb-size=256',
            '-m','6G','-smp','1','-no-reboot','-display','none','-monitor','none','-nic','none',
            '-drive','if=pflash,format=raw,readonly=on,file='+os.environ['QEMU_FIRMWARE'],
            '-drive','if=pflash,format=raw,file='+str(work/'lab-vars.fd'),
            '-device','virtio-scsi-pci,disable-legacy=on,id=labscsi',
            '-drive','if=none,format=raw,id=bootvol,file='+str(work/'esp.fat'),
            '-device','scsi-hd,bus=labscsi.0,drive=bootvol,bootindex=1',
            '-device','virtio-rng-pci','-serial','file:'+str(work/'efi-serial.log')]

def standalone_verdict(log,rc,size):
    log=log.replace('\r','')
    result=verdict(log,rc)
    a=log.find('A1LAB EMBEDDED='+str(size)+'\n')
    b=log.find('phys window 48000000 size 80000000, claim status 0\n')
    c=log.find('A1LAB EL=1 FREQ=25000000')
    result['embedded_and_claimed']=0<=a<b<c
    shell=log.find('a shell on the console')
    back=log.find('kernel returned: log at ')
    timeout=log.find('--- loader_return_after expired ---')
    reset=log.find('A1LAB EFI RESET')
    result['timer_return']=0<=shell<back<timeout<reset and rc==0
    result['test_passed'] &= result['embedded_and_claimed'] and result['timer_return']
    return result

def boot_standalone(work,efi):
    var=Path(os.environ['QEMU_FIRMWARE']).with_name('AAVMF_VARS.fd')
    shutil.copyfile(var,work/'lab-vars.fd')
    serial=work/'efi-serial.log'
    deadline=time.monotonic()+180
    cmd=standalone_cmd(work)
    with subprocess.Popen(cmd,stdin=subprocess.DEVNULL) as proc:
        try:
            rc=1
            while proc.poll() is None and time.monotonic()<deadline:
                log=serial.read_text(errors='replace') if serial.exists() else ''
                if re.search(r'panic\(|EARLY KERNEL EXCEPTION|THE KERNEL HUNG|no free range of 32 MB|A1LAB NO RECEIPT FILE|No bootable option',log):
                    break
                time.sleep(1)
            if proc.poll() is not None: rc=proc.returncode
        finally:
            if proc.poll() is None:
                proc.terminate()
                try: proc.wait(10)
                except subprocess.TimeoutExpired: proc.kill()
    log=serial.read_text(errors='replace') if serial.exists() else ''
    result=standalone_verdict(log,rc,efi['payload_bytes'])
    result['transport']='UEFI PCI VirtIO SCSI, APFS RAM root'
    try:
        out=work/'receipt.bin'
        run('mcopy','-i',work/'esp.fat','::/EFI/A1DARWIN/A1LOG.BIN',out)
        rec=decode_receipt(out.read_bytes(),efi['payload_sha256'])
        result['receipt']=rec
        result['test_passed'] &= (rec['phase']=='returned' and rec['return_marker'] and rec['timer_marker']
                                  and 'A1LAB RECEIPT=1' in log)
    except (OSError,RuntimeError,subprocess.SubprocessError) as exc:
        result.update(test_passed=False,receipt_error=str(exc)[:140])
    return result

def run(*args,cwd=None,timeout=1800):
    subprocess.run([str(a) for a in args],check=True,cwd=cwd,timeout=timeout,stdin=subprocess.DEVNULL)

def fetch(dst,repo,commit,sparse=None):
    run('git','init','-q',dst)
    def git(*args):
        run('git','-C',dst,*args)
    git('remote','add','origin','https://github.com/'+repo+'.git')
    if sparse:
        git('config','remote.origin.promisor','true')
        git('config','remote.origin.partialclonefilter','blob:none')
        git('sparse-checkout','set','--cone',sparse)
    git('fetch','-q','--no-tags','--depth=1',*(['--filter=blob:none'] if sparse else []),'origin',commit)
    git('checkout','-q','--detach',commit)
    require(subprocess.check_output(['git','-C',dst,'rev-parse','HEAD'],text=True).strip()==commit,'Unexpected revision')

def build(work):
    require(os.geteuid()!=0,'Build worker must be unprivileged')
    os.chdir(work)
    os.environ.clear()
    os.environ.update(HOME=str(work),PATH=ENV_PATH,LANG='C.UTF-8',LC_ALL='C.UTF-8',
        USER='builder',LOGNAME='builder',SHELL='/bin/bash',TERM='dumb',
        GIT_TERMINAL_PROMPT='0',GIT_CONFIG_NOSYSTEM='1',GIT_AUTHOR_NAME='A1 local build',
        GIT_AUTHOR_EMAIL='a1@localhost',GIT_COMMITTER_NAME='A1 local build',GIT_COMMITTER_EMAIL='a1@localhost',
        JOBS='3',XNU_CLANG_DIR=str(BIN),DARWIN_SDK=str(work/'sdks/iPhoneOS16.5.sdk'),
        XNU_SRC=str(work/'xnu'),XNUDEPS=str(work/'deps'),BUILD_CONFIG='build.config.arm64.llvm',
        TOOLCHAIN='llvm',XNU_ARCH='arm64',KCONFIG_FRAGMENTS='qemu',QEMU_CPU=CPU,QEMU_MEMORY='6G',
        QEMU_ACCEL='tcg,tb-size=256',QEMU_GIC='3',QEMU_FIRMWARE='/usr/share/AAVMF/AAVMF_CODE.fd')
    port=work/'port'
    kernel=work/'xnu/BUILD/obj/mach.development.bcm2837'
    serial=work/'serial.log'
    report=dict(build_host=os.uname().machine,port=PORT,apple_xnu=XNU,sdk=SDK,profile=CPU,test_passed=False,native_oci=False,macos_desktop=False)
    def step(name):
        report.update(stage=name)
        (work/'result.new').write_text(json.dumps(report,indent=2)+'\n')
        (work/'result.new').replace(work/'result.json')
        print('A1LAB',name,flush=True)
    try:
        step('dependencies')
        for tool in ['git','clang','lld-link','ld64.lld','llvm-libtool-darwin','gawk','qemu-system-aarch64','mkfs.fat','mmd','mcopy']:
            require(shutil.which(tool),'Missing '+tool)
        require(Path(os.environ['QEMU_FIRMWARE']).is_file(),'Missing AAVMF')
        require('neoverse-n1' in subprocess.check_output(['qemu-system-aarch64','-cpu','help'],text=True),'Missing N1 model')
        step('sources')
        fetch(port,'oosexgang/hakios-xnu-kernel',PORT)
        require('UPSTREAM_COMMIT='+XNU in (port/'kernel/UPSTREAM').read_text(),'Wrong XNU pin')
        validate_board((port/'arch/arm64/boot/dts/qemu-virt/soc.dtsi').read_text())
        src=port/'arch/arm64/boot/src/run.c'
        src.write_text(patch_loader(src.read_text()))
        step('loader')
        run('arch/arm64/boot/build.sh',cwd=port)
        step('test-root')
        run('tools/qemu-root.sh',work/'root.img',cwd=port)
        step('sdk-headers')
        fetch(work/'sdks','theos/sdks',SDK,'iPhoneOS16.5.sdk')
        step('kernel')
        run('kernel/build.sh','-j3',cwd=port,timeout=6600)
        step('entry')
        report['kernel']=kernel_info(kernel)
        step('boot')
        cmd=['tools/qemu-kernel.sh','--cpus','1','--no-devices','--qemu','-nic none',
             '--ramdisk',str(work/'root.img'),'--boot-args','rd=md0','--seconds','480',
             '--until',r'a shell on the console|panic\(|EARLY KERNEL EXCEPTION',
             '--log',str(serial),str(kernel)]
        rc=subprocess.run(cmd,cwd=port,timeout=560,stdin=subprocess.DEVNULL).returncode
        log=serial.read_text(errors='replace') if serial.exists() else ''
        baseline=verdict(log,rc)
        report['baseline']=baseline
        step('standalone-build')
        report['efi']=build_standalone(port,work,kernel)
        step('standalone-boot')
        report['standalone']=boot_standalone(work,report['efi'])
        report['test_passed']=baseline['test_passed'] and report['standalone']['test_passed']
        step('finished')
    except Exception as exc:
        report['error']=str(exc)[:500]
    (work/'result.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2),flush=True)
    return 0 if report['test_passed'] else 1

def status_dir():
    return ROOT/'latest.json'

def worker():
    work=Path(tempfile.mkdtemp(prefix='run-',dir=ROOT))
    print('Local build directory:',work,flush=True)
    status_dir().write_text(json.dumps(dict(run=work.name,stage='starting'))+'\n')
    with (work/'build.log').open('w') as out:
        child=subprocess.Popen([sys.executable,'-I',HERE,'_build',work],stdout=out,stderr=subprocess.STDOUT)
        last=''
        while child.poll() is None:
            try:
                stage=json.loads((work/'result.json').read_text())['stage']
                if stage!=last:
                    print('A1LAB',stage,flush=True)
                    last=stage
            except (OSError,ValueError,KeyError):
                pass
            time.sleep(3)
        proc=child
    result=work/'result.json'
    if result.is_file():
        data=json.loads(result.read_text())
        data['run']=work.name
        status_dir().write_text(json.dumps(data,indent=2)+'\n')
        print(status_dir().read_text(),flush=True)
    if not result.exists():
        status_dir().write_text(json.dumps(dict(run=work.name,error='Worker exited before generating a report',code=proc.returncode))+'\n')
    for log in (work/'serial.log',work/'efi-serial.log'):
        if log.is_file():
            print('Selected serial lines from',log.name)
            for line in log.read_text(errors='replace').splitlines():
                if re.search(r'A1LAB |phys window|jumping to |^Darwin Kernel Version|board: qemu-virt|backlight: board |apfs: volume 0|page size 16384|user space: /sbin/launchd|a shell on the console|kernel returned:|loader_return_after expired|gic: v3,|^\s+(board|processors|machine)\s+',line):
                    print(ascii(line[-220:]),flush=True)
    if proc.returncode:
        for p in (work/'deps/exporthdrs.log',work/'build.log',work/'serial.log',work/'efi-serial.log'):
            if p.is_file():
                with p.open('rb') as f:
                    size=p.stat().st_size
                    print('Diagnostic:',p.name,size,flush=True)
                    f.seek(max(0,size-(8<<20)))
                    chunk=f.read(8<<20).decode(errors='replace')
                    issues=re.compile(r'error:|not found|No such file|[Ff]ailed|denied|\*\*\*|Error [0-9]|Traceback',re.I)
                    for line in [s for s in chunk.splitlines() if issues.search(s)][:8]:
                        print(ascii(line[-500:]),flush=True)
                    if p.name.endswith('serial.log'):
                        print(ascii(chunk[:3500]),flush=True)
                    print(ascii(chunk[-4200:]),flush=True)
    return proc.returncode

def container():
    require(Path('/.dockerenv').exists() and os.geteuid()==0,'Requires a disposable Docker container')
    os.environ.update(DEBIAN_FRONTEND='noninteractive')
    run('apt-get','-o','Acquire::Retries=3','update','-qq')
    run('apt-get','-o','Acquire::Retries=3','install','--no-install-recommends','-y','-qq',*DEPS)
    ROOT.mkdir(mode=0o700,exist_ok=False)
    os.chown(ROOT,65534,65534)
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)
    return worker()

def start():
    require(sys.platform=='linux','Use a Linux lab host')
    tag='a1-lab-'+secrets.token_hex(4)
    if shutil.which('docker') and subprocess.run(['docker','info'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0:
        data_dir=Path(subprocess.check_output(['docker','info','--format','{{.DockerRootDir}}'],text=True).strip())
        if data_dir.is_dir():
            require(shutil.disk_usage(data_dir).free>=12*1024**3,'Allow at least 12 GiB for this lab')
        print('Isolated Docker build. No host volumes or devices. Keep the container for logs.',flush=True)
        run('docker','create','--name',tag,'--cpus=3','--memory=10g','--pids-limit=1024',
            '--security-opt=no-new-privileges','debian:13-slim','/bin/sh','-ec',
            'apt-get -o Acquire::Retries=3 update -qq && apt-get -o Acquire::Retries=3 install -y -qq --no-install-recommends python3 ca-certificates && chmod 644 /lab.py && exec python3 -I /lab.py _container')
        run('docker','cp',HERE,tag+':/lab.py')
        run('docker','start',tag)
        print('Reconnect: docker logs --tail 25 '+tag,flush=True)
        print('Report: docker cp '+tag+':/var/lib/a1-darwin/latest.json ./'+tag+'.json',flush=True)
        run('docker','logs','-f','--tail','10',tag,timeout=10800)
        return int(subprocess.check_output(['docker','wait',tag],text=True))
    require(os.geteuid()==0 and is_debian13() and Path('/run/systemd/system').is_dir(),
            'Use Docker or a Debian 13 host with systemd as root')
    require(shutil.disk_usage('/var/lib').free>=12*1024**3,'Allow at least 12 GiB for this lab')
    missing=[p for p in DEPS if subprocess.run(['dpkg-query','-W','-f=${db:Status-Status}',p],
                         stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True).stdout!='installed']
    if missing:
        print('Docker unavailable. Host packages required:',*missing,flush=True)
        print('Only continue if you want apt to install dependencies on this host.')
        require(sys.stdin.isatty() and input('Type INSTALL to open apt for review: ')=='INSTALL','No packages installed')
        run('apt-get','update')
        subprocess.run(['apt-get','--no-remove','install','--no-install-recommends',*missing],check=True)
    require(shutil.disk_usage('/var/lib').free>=12*1024**3,'Need about 12 GiB free for this build')
    name='a1-darwin'
    require(subprocess.run(['systemctl','is-active','--quiet',name]).returncode!=0,'Build already running')
    launcher=Path('/run')/(tag+'.py')
    with launcher.open('xb') as f: f.write(HERE.read_bytes())
    launcher.chmod(0o644)
    options=['DynamicUser=yes','StateDirectory=a1-darwin','StateDirectoryMode=0700','ProtectSystem=strict',
        'ProtectHome=yes','PrivateTmp=yes','PrivateDevices=yes','ProtectKernelTunables=yes',
        'ProtectControlGroups=yes','ProtectKernelModules=yes','NoNewPrivileges=yes','CapabilityBoundingSet=',
        'IPAddressDeny=link-local','UMask=0077','CPUQuota=280%','MemoryMax=10G','TasksMax=1024',
        'RuntimeMaxSec=10800','Nice=10']
    job=subprocess.Popen(['systemd-run','--unit='+name,'--collect','--wait',*['--property='+v for v in options],
        '/usr/bin/python3','-I',str(launcher),'_worker'],stdin=subprocess.DEVNULL)
    print('Background build started. After reconnecting run: journalctl -u a1-darwin -n 25 --no-pager',flush=True)
    print('Report: cat /var/lib/a1-darwin/latest.json',flush=True)
    while job.poll() is None:
        try:
            job.wait(timeout=45)
        except subprocess.TimeoutExpired:
            subprocess.run(['journalctl','-u',name,'-n','1','--no-pager','-o','cat'])
    subprocess.run(['journalctl','-u',name,'-n','40','--no-pager','-o','cat'])
    return job.returncode

def is_debian13():
    return Path('/etc/debian_version').is_file() and Path('/etc/debian_version').read_text().strip().split('.')[0]=='13'

def main():
    args=sys.argv[1:]
    if args==['start']: return start()
    if args==['status']:
        if shutil.which('docker'):
            d=subprocess.run(['docker','ps','-a','--filter','name=^/a1-lab-','--format','{{.Names}}'],stdout=subprocess.PIPE,text=True)
            tags=[x for x in d.stdout.splitlines() if re.fullmatch(r'a1-lab-[a-f0-9]{8}',x)]
            if tags:
                print(tags[0],flush=True)
                run('docker','logs','--tail','35',tags[0])
                return 0
        run('journalctl','-u','a1-darwin','-n','35','--no-pager','-o','cat')
        return 0
    if args==['_container']: return container()
    if args==['_worker'] and os.geteuid()!=0: return worker()
    if len(args)==2 and args[0]=='_build': return build(Path(args[1]).resolve())
    if len(args)==2 and args[0]=='analyze':
        print(json.dumps(verdict(Path(args[1]).read_text(errors='replace'),0),indent=2))
        return 0
    print('Usage: python3 -I lab.py start | status | analyze SERIAL_LOG')
    return 2

if __name__=='__main__':
    try: sys.exit(main())
    except (OSError,RuntimeError,subprocess.SubprocessError) as e: sys.exit(str(e))
