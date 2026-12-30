import unittest,struct,hashlib,uuid
from pathlib import Path
import a1_once as a
import adt

class EL1(unittest.TestCase):
    def report(self,**changes):
        data=dict(el=1,hz=25000000,mpidr=0x80000000,mm=0x101125,
                  base=0x48000000,size=25606569984,ticks=25000,gic=1,
                  addr=0x48000000,alloc=0,entry=1,free=0,serial=0,count=24)
        data.update(changes)
        return a.parse(struct.pack('<I14Q',6,*data.values()))

    def test_prior(self):
        r=self.report()
        r.update(cleanup='done')
        a.verify_previous(r)
        for k,v in [('efi_el',2),('mpidr','0x1'),('cleanup','failed'),('hz',62500000),('granule_16k',False)]:
            with self.assertRaises(RuntimeError): a.verify_previous({**r,k:v})

    def test_handoff(self):
        r=self.report()
        self.assertTrue(r['boot_args_fixture_ok'] and r['serial_write_ok'])
        self.assertEqual(r['counter_us'],1000)
        self.assertFalse(r['xnu_started'])

    def test_short_write(self):
        self.assertFalse(self.report(count=23)['serial_write_ok'])
        self.assertFalse(self.report(serial=3)['serial_write_ok'])

    def test_no_alloc(self):
        r=self.report(alloc=9,entry=0,free=2**64-1)
        self.assertIsNone(r['scratch_addr'])
        self.assertFalse(r['boot_args_fixture_ok'])

    def test_bad_range(self):
        for addr in [0,0x46000000,0x48004000,0x640000000]:
            with self.assertRaises(RuntimeError): self.report(addr=addr)

    def test_bad_flags(self):
        for k,v in [('el',2),('mm',0),('hz',0),('entry',2),('alloc',9)]:
            with self.assertRaises(RuntimeError): self.report(**{k:v})

    def test_adt(self):
        buf=adt.tree()
        self.assertIn(buf,a.IMAGE)
        def unpack(i):
            n,m=struct.unpack_from('<II',buf,i)
            i+=8
            props={}
            for j in range(n):
                key,size=struct.unpack_from('<32sI',buf,i)
                i+=36
                props[key.rstrip(b'\0').decode()]=buf[i:i+size]
                i+=(size+3)&~3
            for j in range(m):
                node,i=unpack(i)
                props[node['name'][:-1].decode()]=node
            return props,i
        tree,end=unpack(0)
        self.assertEqual(end,len(buf))
        self.assertEqual(struct.unpack('<I',tree['cpus']['cpu0']['timebase-frequency'])[0],25000000)
        io=tree['arm-io']
        base=struct.unpack('<QQQ',io['ranges'])[1]
        g,_,r,size=struct.unpack('<4Q',io['intc']['reg'])
        self.assertEqual((base+g,base+r,size),(0x8000000,0x80a0000,16121856))
        self.assertEqual(base+struct.unpack('<QQ',io['uart0']['reg'])[0],0x9000000)

    def test_embedded(self):
        self.assertEqual(hashlib.sha256(a.IMAGE).hexdigest(),a.DIGEST)
        self.assertIn(uuid.UUID('bb25cf6f-f1d4-11d2-9a0c-0090273fc1fd').bytes_le,a.IMAGE)
        self.assertIn(b'A1 EL1 EFI serial test\r\n',a.IMAGE)
        self.assertEqual(len(a.IMAGE),5120)
        f=Path(__file__).with_name('A1Probe.efi')
        if f.is_file(): self.assertEqual(f.read_bytes(),a.IMAGE)
