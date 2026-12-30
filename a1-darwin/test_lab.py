import os, struct, subprocess, tempfile, unittest
from unittest.mock import patch
from pathlib import Path
import lab

OK="""A1LAB EL=1 FREQ=25000000
jumping to 48004000
Darwin Kernel Version 12377.121.6: test fixture
board: qemu-virt
apfs: volume 0 "Root"
  user space: /sbin/launchd, pid 1, a program of this repository
  board      qemu-virt (QEMU virt (aarch64))
  processors 1
  machine    arm64
a shell on the console: help lists what it can do
"""
def image(sub=0,pc=0x1200):
    b=bytearray(1024)
    struct.pack_into('<8I',b,0,0xfeedfacf,0x0100000c,sub,2,2,360,0,0)
    struct.pack_into('<II16s4Q4I',b,32,25,72,b'__TEXT_EXEC',4096,4096,0,len(b),7,5,0,0)
    struct.pack_into('<4I',b,104,5,288,6,68)
    struct.pack_into('<Q',b,376,pc)
    return b

class Tests(unittest.TestCase):
    def test_success_is_only_emulated(self):
        r=lab.verdict(OK.replace('\n','\r\n'),0)
        self.assertTrue(r['test_passed'])
        self.assertFalse(r['native_oci'] or r['macos_desktop'])
    def test_missing_markers(self):
        for s in OK.splitlines():
            self.assertFalse(lab.verdict(OK.replace(s,''),0)['test_passed'])
    def test_parallel_attach(self):
        actual=OK.replace('board: qemu-virt\n','').replace('  user space:',
             '... HAPTIC Iboard: qemu-virt (QEMU virt (aarch64)): virtio\n  user space:')
        self.assertTrue(lab.verdict(actual,0)['test_passed'])
        for a,b in [('Iboard: qemu-virt','Iboard: other'),('board      qemu-virt','board      other'),
                    ('12377.121.6','12377.121.60'),('processors 1','processors 12'),('arm64\n','arm64e\n')]:
            self.assertFalse(lab.verdict(actual.replace(a,b),0)['test_passed'])
    def test_false_success(self):
        for s in ('panic(cpu 0)', 'EARLY KERNEL EXCEPTION','THE KERNEL HUNG'):
            self.assertFalse(lab.verdict(OK+s,0)['test_passed'])
        self.assertFalse(lab.verdict(OK,1)['test_passed'])
        self.assertFalse(lab.verdict(OK.replace('25000000','62500000'),0)['test_passed'])
        self.assertFalse(lab.verdict(OK.replace('pid 1,','pid 10,'),0)['test_passed'])
        self.assertFalse(lab.verdict('a shell on the console\n'+OK,0)['test_passed'])
    def test_cpu(self):
        src='uint64_t cntfrq = READ_SYSREG(CNTFRQ_EL0);'
        val=lab.patch_loader(src)
        self.assertIn('CurrentEL',val)
        self.assertIn('A1LAB EL=%u FREQ=%u',val)
        for s in ['',val,src+src]:
            with self.assertRaises(RuntimeError): lab.patch_loader(s)
    def test_mapping(self):
        d='gic-dist = <0x08000000>;\ngic-redist = <0x80A0000>;\nuart = <0x09000000>;\npsci = "hvc";'
        lab.validate_board(d)
        for wrong in ('hvc','08000000','80A0000','09000000'):
            with self.assertRaises(RuntimeError): lab.validate_board(d.replace(wrong,'bad'))
    def test_macho(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'kernel'
            p.write_bytes(image())
            self.assertEqual(lab.kernel_info(p)['entry_offset'],'0x200')
            for bad in [b'',image(2),image(pc=0x1400),image(pc=0x1201),image(pc=0x1000),image()[:128]]:
                p.write_bytes(bad)
                with self.assertRaises(RuntimeError): lab.kernel_info(p)
    def test_docker_plan(self):
        with patch('lab.run') as shell,patch('lab.shutil.which',return_value='/usr/bin/docker'),patch('lab.subprocess.run',return_value=subprocess.CompletedProcess([],0)),patch('lab.subprocess.check_output',side_effect=['/not-mounted','0']):
            self.assertEqual(lab.start(),0)
            commands=[c.args for c in shell.call_args_list]
            self.assertEqual([c[1] for c in commands],['create','cp','start','logs'])
            self.assertFalse({'--privileged','--device','--volume','-v','--mount'}.intersection(commands[0]))
    def test_build_root_rejected(self):
        with patch('lab.os.geteuid',return_value=0),self.assertRaises(RuntimeError):
            lab.build(Path.cwd())
    def test_guest_request(self):
        import sys
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ),patch('lab.os.geteuid',return_value=1000),patch('lab.shutil.which',return_value='/tool'),patch('lab.subprocess.check_output',return_value='neoverse-n1'),patch('lab.run'):
            wd=Path.cwd()
            self.addCleanup(os.chdir,wd)
            work=Path(tmp)
            def fetch(dst,*args):
                if dst.name=='sdks':return
                for path,text in [('kernel/UPSTREAM','UPSTREAM_COMMIT='+lab.XNU),('arch/arm64/boot/dts/qemu-virt/soc.dtsi','fixture'),('arch/arm64/boot/src/run.c','uint64_t cntfrq = READ_SYSREG(CNTFRQ_EL0);')]:
                    p=dst/path
                    p.parent.mkdir(exist_ok=True,parents=True)
                    p.write_text(text)
            def guest(cmd,**kwargs):
                self.assertEqual(cmd[cmd.index('--cpus')+1],'1')
                self.assertIn('rd=md0',cmd)
                self.assertEqual(os.environ['QEMU_CPU'],'neoverse-n1,cntfrq=25000000')
                self.assertEqual(os.environ['QEMU_GIC'],'3')
                self.assertIn('-nic none',cmd)
                (work/'serial.log').write_text(OK)
                return subprocess.CompletedProcess(cmd,0)
            with patch('lab.build_standalone',return_value={'payload_bytes':64}),patch('lab.boot_standalone',return_value={'test_passed':True}),patch('lab.fetch',fetch),patch('lab.validate_board'),patch('lab.kernel_info',return_value={}),patch.object(Path,'is_file',return_value=True),patch('lab.subprocess.run',guest),patch('builtins.print'):
                self.assertEqual(lab.build(work),0)
            os.chdir(wd)
    def test_embedded(self):
        s='#include "src/conventions.h"\ninstall_exception_hook();\n\treboot();'
        code=lab.embedded_source(s,3210032)
        self.assertIn('a1_xnup[3210032]',code)
        self.assertIn('.incbin',code)
        self.assertIn('pi.usb_mode || pi.forced_base',code)
        for src,size in [(s+s,64),(s,4),(s,2**27),(code,32)]:
            with self.assertRaises(RuntimeError):lab.embedded_source(src,size)
    def test_window(self):
        s='if (win_size != 0) {\nlo = (lo + BASE_ALIGN - 1) & ~(BASE_ALIGN - 1);'
        code=lab.measured_window(s)
        self.assertIn('lo > 0x48000000ULL || hi < 0xc8000000ULL',code)
        self.assertIn('if (pi->forced_base) return 0',code)
        with self.assertRaises(RuntimeError):lab.measured_window(s+s)
    def test_pe(self):
        b=bytearray(1024)
        b[:2]=b'MZ'
        struct.pack_into('<I',b,60,0x80)
        struct.pack_into('<4sHH',b,128,b'PE\0\0',0xaa64,1)
        struct.pack_into('<HHH',b,148,240,0,0x20b)
        struct.pack_into('<H',b,220,10)
        struct.pack_into('<4I',b,400,512,4096,512,512)
        struct.pack_into('<I',b,428,0x40000040)
        param=struct.pack('<4sI24x',b'XNUP',24)
        b[512:544]=param
        self.assertEqual(lab.efi_info(b,param)['payload_bytes'],32)
        for pos in (0,60,128,132,152,220,401,405,409,412,431,513,519):
            bad=b.copy()
            bad[pos]^=0xff
            if pos in [401,405,409]:bad[pos]=0
            if pos==405:bad[404]=1
            with self.assertRaises(RuntimeError,msg=str(pos)):lab.efi_info(bad,param)
        b[768:800]=param
        with self.assertRaises(RuntimeError):lab.efi_info(b,param)
    def test_disk_image(self):
        self.assertIn('/usr/sbin',lab.ENV_PATH.split(':'))
        with tempfile.TemporaryDirectory() as d,patch('lab.run') as run:
            root=Path(d)
            lab.prepare_scsi(root,'f'*64)
            img=root/'esp.fat'
            self.assertEqual(img.stat().st_size,128<<20)
            self.assertEqual((root/'seed.bin').stat().st_size,65536)
            self.assertEqual(run.call_args_list[0].args,('mkfs.fat','-F','32',img))
            self.assertTrue(all(img in c.args for c in run.call_args_list))
    def test_receipt(self):
        tag='2'*64
        a=b'kernel returned: log at 0'
        b=b'--- loader_return_after expired ---'
        raw=bytearray(tag.encode()+bytes(65536-64))
        raw[64]=2
        struct.pack_into('<II',raw,68,len(a),len(b))
        raw[80:80+len(a+b)]=a+b
        r=lab.decode_receipt(raw,tag)
        self.assertEqual(r['phase'],'returned')
        self.assertTrue(r['timer_marker'] and r['return_marker'])
        for bad in (raw[:-1],b'0'+raw[1:],raw[:64]+bytes(1)+raw[65:],raw[:72]+b'x'*4+raw[76:]):
            with self.assertRaises(RuntimeError):lab.decode_receipt(bad,tag)
        with self.assertRaises(RuntimeError):lab.make_receipt_source('',';')
    def test_standalone(self):
        with patch.dict(os.environ,QEMU_FIRMWARE='/test/code.fd'):
            args=lab.standalone_cmd(Path('/test'))
        for absent in ('loader,','-kernel','-bios','/dev/','ramfb','-initrd','kvm','-netdev'):
            self.assertNotIn(absent,' '.join(args))
        self.assertIn('if=none,format=raw,id=bootvol,file=/test/esp.fat',args)
        self.assertIn('virtio-scsi-pci,disable-legacy=on,id=labscsi',args)
        self.assertIn('scsi-hd,bus=labscsi.0,drive=bootvol,bootindex=1',args)
        log='A1LAB EMBEDDED=6400\nphys window 48000000 size 80000000, claim status 0\n'+OK+'kernel returned: log at 4567\n--- loader_return_after expired ---\nA1LAB EFI RESET\n'
        self.assertTrue(lab.standalone_verdict(log,0,6400)['test_passed'])
        for s in (log.replace('6400','6411'),log.replace('48000000','40000000'),log.replace('status 0','status 00'),log.replace('expired',''),'A1LAB EFI RESET'+log,OK):
            self.assertFalse(lab.standalone_verdict(s,0,6400)['test_passed'])
if __name__=='__main__':unittest.main()
