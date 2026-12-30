import os, struct, subprocess, tempfile, unittest
from unittest.mock import patch
from pathlib import Path
import lab

OK="""A1LAB EL=1 FREQ=25000000
jumping to 48004000
Darwin Kernel Version 25.5.0: test fixture
board: qemu-virt
apfs: volume 0 "Root"
  user space: /sbin/launchd, pid 1, a program of this repository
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
            with patch('lab.fetch',fetch),patch('lab.validate_board'),patch('lab.kernel_info',return_value={}),patch.object(Path,'is_file',return_value=True),patch('lab.subprocess.run',guest),patch('builtins.print'):
                self.assertEqual(lab.build(work),0)
            os.chdir(wd)
if __name__=='__main__':unittest.main()
