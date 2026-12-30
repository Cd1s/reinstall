"""No privileges or real firmware access. Test the full host path with a fake ESP."""
import contextlib,io,json,struct,tempfile,unittest,uuid
from unittest.mock import patch
from pathlib import Path as P
import a1_once as a

class Test(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d=P(self.tmp.name)
        e=d/'efi';e.mkdir()
        esp=d/'esp';(esp/'EFI').mkdir(parents=True)
        root=d/'state'
        unit=d/'service'
        self.boot='old'
        self.fail=False
        self.calls=[]
        for ctx in (patch.multiple(a,EFI=e,DATA=e/'data',ESP=esp,DIR=root,DEST=esp/'EFI/A1Probe3',
            IMG=esp/'EFI/A1Probe3/probe.efi',UNIT=unit,LINK=d/'link',STATE=root/'state.json',
            REPORT=root/'report.json',run=self.fake,bootid=lambda:self.boot,
            check=lambda:('disk','1',['0001'])),
            patch('builtins.input',return_value='REBOOT-EL1'),patch('sys.stdin.isatty',return_value=True),
            patch('os.sync'),patch('os.path.ismount',return_value=True),contextlib.redirect_stdout(io.StringIO())):
            ctx.__enter__();self.addCleanup(ctx.__exit__,None,None,None)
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
            assert cmd[2]=='0002'
            (a.EFI/('Boot0002'+a.GUID)).unlink()
        elif cmd==('systemctl','reboot'):
            if self.fail: raise RuntimeError('simulated reboot failure')
        else: raise AssertionError(cmd)
    def test_success(self):
        a.launch()
        self.assertEqual(a.number('BootNext'),'0002')
        self.assertEqual(a.order(),['0001'])
        self.fake('efibootmgr','-N')
        self.boot='new'
        a.DATA.write_bytes(struct.pack('<I14Q',6,1,25000000,0,0x101125,0x40000000,0x80000,25000,1,0x40000000,0,1,0,0,24))
        a.collect()
        r=json.loads(a.REPORT.read_text())
        self.assertEqual((r['efi_el'],r['granule_16k'],r['cleanup']),(1,True,'done'))
        self.assertFalse(a.LINK.exists() or a.IMG.exists() or a.UNIT.exists())
        self.assertEqual(a.entries(),{'0001'})
    def test_missing(self):
        a.launch()
        with self.assertRaises(RuntimeError): a.collect()
        self.boot='new'
        a.collect()
        self.assertIn('no EFI data',a.REPORT.read_text())
        self.assertIsNone(a.number('BootNext'))
    def test_rollback(self):
        self.fail=True
        with self.assertRaisesRegex(RuntimeError,'simulated'): a.launch()
        self.assertFalse(a.DIR.exists() or a.LINK.exists() or a.IMG.exists())
        self.assertEqual(a.entries(),{'0001'})
        self.assertIsNone(a.number('BootNext'))
    def test_foreign(self):
        a.launch()
        self.boot='new'
        self.var('Boot0002',b'other')
        a.collect()
        self.assertEqual(a.var('Boot0002'),b'other')
        self.assertIn('replaced',a.REPORT.read_text())
    def test_cancel(self):
        with patch('builtins.input',return_value='no'), self.assertRaises(RuntimeError): a.launch()
        self.assertFalse(self.calls or a.DIR.exists())
    def test_invalid(self):
        for b in (b'',bytes(52),struct.pack('<I6Q',6,5,25,0,0,0,0)):
            with self.assertRaises(RuntimeError): a.parse(b)
    def test_image(self):
        b=a.IMAGE
        self.assertEqual(b[64:70],b'PE\0\0\x64\xaa')
        self.assertEqual(struct.unpack_from('<H',b,156)[0],10)
        self.assertEqual(b[4608:4620],struct.pack('<III',4096,12,0))
        self.assertIn(uuid.UUID('96034eca-31ab-4c91-bf5a-e8a93903b2d1').bytes_le,b)
        self.assertIn('A1Probe3\0'.encode('utf-16le'),b)
        msg=b[512:].split(b'A1 EFI probe')[1].split(b'\0')[0]
        self.assertEqual(msg.count(b'%'),6)
        self.assertLess(len(msg.replace(b'%',b'0'*16))+16,256)
if __name__=='__main__': unittest.main()
