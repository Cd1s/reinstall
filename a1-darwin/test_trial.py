"""A temporary directory and fake EFI variables only. No host boot changes."""
import contextlib,hashlib,io,json,os,struct,tempfile,unittest
from unittest.mock import patch,MagicMock,call
from pathlib import Path as P
import trial as a

TAG='a1-lab-abcd1234'
def bundle():
    payload=struct.pack('<4sI56x',b'XNUP',56)
    marker=hashlib.sha256(payload).hexdigest()
    image=bytearray(1024)
    image[:2]=b'MZ'
    struct.pack_into('<I',image,60,64)
    image[64:70]=b'PE\0\0\x64\xaa'
    image[156]=10
    image[256:320]=marker.encode()
    image[512:576]=payload
    digest=hashlib.sha256(image).hexdigest()
    log=b'kernel returned: log at 4b000000'
    body=b'Darwin Kernel Version 12377.121.6\nuser space: /sbin/launchd, pid 1, test\na shell on the console: help\n--- loader_return_after expired ---'
    data=bytearray(marker.encode().ljust(65536,b'\0'))
    data[64]=2
    struct.pack_into('<II',data,68,len(log),len(body))
    data[80:80+len(log+body)]=log+body
    marks={k:True for k in 'profile jump darwin board root pid1 user_board single_cpu arch shell'.split()}
    ok=dict(runner_exit=0,test_passed=True,panic=False,milestones=marks)
    result=dict(stage='finished',test_passed=True,build_host='aarch64',profile='neoverse-n1,cntfrq=25000000',
        apple_xnu='ac9718fb1af618d5ce8678d0dc6e8a58f252216f',port='af2c28996adea7dabcc63fe323a8170e1e8b9dd3',
        baseline=ok,standalone=dict(**ok,timer_return=True,embedded_and_claimed=True,receipt=a.decode_receipt(data,marker)),
        run='run-q_r54321',efi=dict(sha256=digest,bytes=len(image),payload_sha256=marker,payload_bytes=len(payload)))
    return {'latest.json':json.dumps(result).encode(),'run-q_r54321/lab-esp/EFI/BOOT/BOOTAA64.EFI':bytes(image),
            'run-q_r54321/receipt.bin':bytes(data)}

class Trial(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path=P(d.name)
        e=path/'vars';e.mkdir()
        esp=path/'esp';(esp/'EFI').mkdir(parents=True)
        dst=esp/'EFI/A1DARWIN'
        root=path/'state'
        self.boot='old'
        self.fail=False
        self.calls=[]
        self.files=bundle()
        self.st=contextlib.ExitStack()
        self.addCleanup(self.st.close)
        for ctx in (patch.multiple(a,EFI=e,ESP=esp,DIR=root,DEST=dst,DATA=dst/'A1LOG.BIN',
            IMG=dst/'trial.efi',UNIT=path/'service',LINK=path/'link',STATE=root/'state.json',
            REPORT=root/'report.json',run=self.fake,bootid=lambda:self.boot,
            source_data=lambda tag,k,n:self.files[k]),
            patch('builtins.input',side_effect=lambda msg:msg.split(' ')[1]),patch('sys.stdin.isatty',return_value=True),
            patch('os.sync'),patch('os.path.ismount',return_value=True),contextlib.redirect_stdout(io.StringIO())):
            self.st.enter_context(ctx)
        self.st.enter_context(patch.object(a,'check',side_effect=lambda tag:('disk','1',['0001'],*a.validated_build(tag))))
        self.var('BootOrder',b'\1\0')
        self.var('Boot0001',b'linux')
    def var(self,key,value):
        (a.EFI/(key+a.GUID)).write_bytes(bytes(4)+value)
    def fake(self,*cmd):
        self.calls.append(cmd)
        if cmd[1]=='-C':
            self.var('Boot0002',bytes(6)+(a.LABEL+'\0'+a.PATH+'\0').encode('utf-16le'))
        elif cmd[1]=='-n': self.var('BootNext',b'\2\0')
        elif cmd[1]=='-N': (a.EFI/('BootNext'+a.GUID)).unlink()
        elif cmd[1]=='-b':
            self.assertEqual(cmd[2],'0002')
            (a.EFI/('Boot0002'+a.GUID)).unlink()
        elif cmd==('systemctl','reboot'):
            if self.fail: raise RuntimeError('simulated failure')
        else: raise AssertionError(cmd)
    def test_return(self):
        a.launch(TAG)
        self.assertEqual(a.number('BootNext'),'0002')
        self.assertEqual(a.order(),['0001'])
        self.assertEqual(a.DATA.read_bytes()[64],0)
        self.fake('efibootmgr','-N')
        self.boot='new'
        a.DATA.write_bytes(self.files['run-q_r54321/receipt.bin'])
        a.collect()
        info=json.loads(a.REPORT.read_text())
        self.assertEqual((info['status'],info['cleanup']),('returned','done'))
        self.assertTrue(info['shell_marker'] and info['pid1_marker'])
        self.assertEqual((a.entries(),a.order()),({'0001'},['0001']))
        self.assertFalse(a.DEST.exists() or a.LINK.exists() or a.UNIT.exists())
    def test_skipped(self):
        a.launch(TAG)
        with self.assertRaises(RuntimeError):a.collect()
        self.boot='new'
        a.collect()
        self.assertEqual(json.loads(a.REPORT.read_text())['status'],'not_measured')
        self.assertIsNone(a.number('BootNext'))
    def test_reboot_failure(self):
        self.fail=True
        with self.assertRaisesRegex(RuntimeError,'simulated'):a.launch(TAG)
        self.assertFalse(a.DIR.exists() or a.DEST.exists() or a.LINK.exists() or a.UNIT.exists())
        self.assertEqual(a.entries(),{'0001'})
        self.assertIsNone(a.number('BootNext'))
    def test_foreign(self):
        a.launch(TAG)
        self.boot='new'
        self.var('Boot0002',b'other')
        a.collect()
        self.assertEqual(a.var('Boot0002'),b'other')
        self.assertIn('replaced',a.REPORT.read_text())
    def test_cancel(self):
        with patch('builtins.input',return_value='no'),self.assertRaises(RuntimeError):a.launch(TAG)
        self.assertFalse(self.calls or a.DIR.exists())
    def test_failed_build(self):
        for key in ['timer_return','embedded_and_claimed','test_passed']:
            r=json.loads(self.files['latest.json'])
            r['standalone'][key]=False
            self.files['latest.json']=json.dumps(r).encode()
            with self.assertRaises(RuntimeError):a.launch(TAG)
            self.assertFalse(self.calls or a.DIR.exists())
            self.files=bundle()
        for k in list(self.files)[1:]:
            self.files[k]=b'wrong'
            with self.assertRaises(RuntimeError):a.launch(TAG)
            self.assertFalse(self.calls or a.DIR.exists())
            self.files=bundle()
    def test_profile(self):
        sample=dict(status='measured',cleanup='done',efi_el=1,hz=25000000,granule_16k=True,gic_id_field=1,
            serial_write_ok=True,boot_args_fixture_ok=True,scratch_addr='0x48000000',free_status='0x0',
            largest_aligned_span=['0x48000000',25606569984],mpidr='0x80000000')
        a.verify_previous(sample)
        for k,v in [('efi_el',2),('hz',24000000),('mpidr','0x1'),('granule_16k',False),('cleanup','pending')]:
            with self.assertRaises(RuntimeError):a.verify_previous({**sample,k:v})

class Preparation(unittest.TestCase):
    def test_measured_acpi(self):
        def acpi(name,table):
            table[:4]=name.encode()
            struct.pack_into('<I',table,4,len(table))
            table[9]=(-sum(table))%256
            return table
        spcr=bytearray(64)
        spcr[36]=3
        struct.pack_into('<Q',spcr,44,0x9000000)
        struct.pack_into('<I',spcr,54,33)
        timer=bytearray(72)
        struct.pack_into('<III',timer,56,30,0,27)
        apic=bytearray(44)
        for i in range(4):
            apic+=struct.pack('<BB10xI52xQ4x',11,80,1,i)
        apic+=struct.pack('<BB6xQ4xB3x',12,24,0x8000000,3)
        apic+=struct.pack('<BB2xQI',14,16,0x80a0000,16121856)
        tables={'SPCR':spcr,'APIC':apic,'GTDT':timer,'FACP':bytearray(129)+bytes([3,0])}
        result={k:a.decode(k,acpi(k,v)) for k,v in tables.items()}
        with tempfile.TemporaryDirectory() as td,patch.object(a,'table',side_effect=lambda k:result[k]),patch.object(P,'glob',return_value=[P(td)]):
            (P(td)/'vendor').write_text('0x1af4')
            (P(td)/'device').write_text('0x1048')
            a.match_acpi()
            result['GTDT']['virtual_irq']=30
            with self.assertRaises(RuntimeError):a.match_acpi()
            result['GTDT']['virtual_irq']=27
            (P(td)/'device').write_text('0x1041')
            with self.assertRaises(RuntimeError):a.match_acpi()
        timer[64]=20
        with self.assertRaises(ValueError):a.decode('GTDT',timer)

    def test_preflight_never_writes_boot(self):
        with tempfile.TemporaryDirectory() as temp,contextlib.ExitStack() as st:
            root=P(temp)
            e=root/'vars'
            e.mkdir()
            esp=root/'esp'
            (esp/'EFI').mkdir(parents=True)
            app=esp/'EFI/A1DARWIN'
            num=root/'sda1/partition'
            num.parent.mkdir()
            num.write_text('1')
            prior=root/'prior'
            prior.write_text('{}')
            st.enter_context(patch.multiple(a,EFI=e,ESP=esp,DIR=root/'state',UNIT=root/'unit',LINK=root/'link',
                            DEST=app,DATA=app/'A1LOG.BIN',match_acpi=lambda:None,verify_previous=lambda x:None))
            def path(x):
                return {'/sys/class/block':num.parent.parent, '/run/systemd/system':root,
                        '/var/lib/a1-el1/report.json':prior,'/usr/bin/python3':prior}.get(x,P(x))
            st.enter_context(patch.object(a,'P',side_effect=path))
            for key,value in [('BootOrder',b'\x01\x00'),('BootCurrent',b'\x01\x00'),('Boot0001',b'\x01')]:
                (e/(key+a.GUID)).write_bytes(bytes(4)+value)
            calls=[]
            def run(*cmd):
                calls.append(cmd)
                if cmd[0]=='findmnt':
                    if cmd[-1]=='SOURCE': return '/dev/sda1'
                    return 'efivarfs' if cmd[3]==str(e) else 'vfat'
                if cmd[0]=='lsblk': return 'sda' if cmd[2]=='PKNAME' else 'c12a7328-f81f-11d2-ba4b-00a0c93ec93b'
                if cmd==('efibootmgr','--help'):return '-C'
                self.fail(str(cmd))
            st.enter_context(patch.object(a,'run',side_effect=run))
            st.enter_context(patch('trial.os.geteuid',return_value=0))
            st.enter_context(patch('trial.platform.machine',return_value='aarch64'))
            st.enter_context(patch('trial.shutil.which',return_value='yes'))
            st.enter_context(contextlib.redirect_stdout(io.StringIO()))
            a.check(None)
            self.assertFalse(app.exists())
            self.assertTrue(calls)
            (e/('BootNext'+a.GUID)).write_bytes(bytes(4)+b'\x02\x00')
            with self.assertRaisesRegex(RuntimeError,'BootNext'):a.check(None)
            (e/('SecureBoot'+a.GUID)).write_bytes(bytes(4)+b'\x01')
            with self.assertRaisesRegex(RuntimeError,'Secure Boot'):a.check(None)
    def test_preserves_terminal(self):
        with tempfile.TemporaryDirectory() as d,patch.object(a,'check') as check,patch('trial.shutil.which',return_value=None),patch('trial.tempfile.mkdtemp',return_value=d),patch('trial.subprocess.run') as run,patch('trial.urlopen',return_value=io.BytesIO(P('lab.py').read_bytes())),contextlib.redirect_stdout(io.StringIO()):
            a.prepare()
            self.assertEqual(check.call_args_list,[call(None),call('systemd')])
            run.assert_called_once_with(['/usr/bin/python3','-I',d+'/lab.py','start'],check=True)
    def test_docker(self):
        with tempfile.TemporaryDirectory() as d,patch.object(a,'check') as check,patch.object(a,'run',return_value='default'),patch('trial.shutil.which',return_value='/usr/bin/docker'),patch('trial.tempfile.mkdtemp',return_value=d),patch('trial.subprocess.run',return_value=MagicMock(returncode=0)),patch('trial.subprocess.Popen') as popen,patch('trial.urlopen',return_value=io.BytesIO(P('lab.py').read_bytes())),contextlib.redirect_stdout(io.StringIO()):
            proc=popen.return_value.__enter__.return_value
            proc.stdout=['Reconnect: docker logs --tail 25 '+TAG+'\n','Reconnect: docker logs --tail 25 a1-lab-12345678\n']
            proc.wait.return_value=0
            a.prepare()
            self.assertEqual(check.call_args_list,[call(None),call(TAG)])
            self.assertEqual(popen.call_args.args[0][-1],'start')
    def test_digest_guard(self):
        with patch.object(a,'check'),patch('trial.shutil.which',return_value=None),patch('trial.tempfile.mkdtemp') as mk,patch('trial.urlopen',return_value=io.BytesIO(b'wrong')):
            with self.assertRaisesRegex(RuntimeError,'pin'):a.prepare()
            self.assertFalse(mk.called)
    def test_docker_read(self):
        import tarfile
        def simulate(args,stdout,**kw):
            with tarfile.open(mode='w',fileobj=stdout) as archive:
                m=tarfile.TarInfo('latest.json')
                m.size=2
                archive.addfile(m,io.BytesIO(b'{}'))
        with patch.object(a,'run',return_value='exited/0'),patch('trial.subprocess.run',side_effect=simulate):
            self.assertEqual(a.source_data(TAG,'latest.json',65000),b'{}')
            for tag,path,limit in [('a1-lab-xxxx','latest.json',1000),(TAG,'../latest.json',128),(TAG,'other',128),(TAG,'latest.json',1)]:
                with self.assertRaises(RuntimeError):a.source_data(tag,path,limit)

if __name__=='__main__': unittest.main()
