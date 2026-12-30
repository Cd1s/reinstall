import io,struct,unittest
from inspect_a1 import pac,macho

def sample(pc=0x1200,prot=5):
    b=bytearray(1024)
    struct.pack_into('<8I',b,0,0xfeedfacf,0x0100000c,2,2,2,360,0,0)
    struct.pack_into('<II16s4Q4I',b,32,25,72,b'__TEXT',4096,4096,0,len(b),7,prot,0,0)
    struct.pack_into('<4I',b,104,5,288,6,68)
    struct.pack_into('<Q',b,376,pc)
    return b

class Cases(unittest.TestCase):
    def test_pac(self):
        for i in range(4):
            r=pac(i<<30)
            self.assertEqual((r['PACA'],r['PACG']),(bool(i&1),bool(i&2)))
        self.assertIsNone(pac(None)['PACA'])
    def test_entry(self):
        r=macho(io.BytesIO(sample()))
        self.assertTrue(r['arm64e_header'])
        self.assertEqual(r['entry_file_offset'],'0x200')
    def test_refusals(self):
        for b in (sample(0x1400),sample(0x1201),sample(prot=3),sample()[:120],bytes(60)):
            with self.assertRaises(ValueError): macho(io.BytesIO(b))
    def test_bad_size(self):
        for v in (0,7,73,0xffffffff):
            b=sample()
            struct.pack_into('<I',b,36,v)
            with self.assertRaises(ValueError): macho(io.BytesIO(b))
