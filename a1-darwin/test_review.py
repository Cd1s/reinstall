"""Test the read-only review using synthetic records and PCI config space."""
import json
import struct
import tempfile
import unittest
from pathlib import Path

import review
import trial


LOADER = b'''CurrentEL=1 MIDR=414fd0c1 MMFR0=101125 CNTFRQ=25000000 image=40000000
A1LAB EL=1 FREQ=25000000
cmdline: -v cpus=1 rd=md0 loader_return_after=30
jumping to 4b000000
kernel returned: log at 4c000000, 100 bytes
'''
KERNEL = b'''Darwin Kernel Version 12377.121.6: fixture
apfs: volume 0 "Root" of container 0
apfs: pagein asks for 32768 bytes at a time (page size 16384)
  user space: /sbin/launchd, pid 1, a program of this repository
  processors 1
  memory     2048 MB
a shell on the console: help lists what it can do
--- loader_return_after expired ---
[    5.4]: gic: v3, virtual timer on PPI 27
never-echo-this-test-string
'''


def fixture(folder, kernel=KERNEL, loader=LOADER):
    state = {'digest': '1'*64, 'tag': 'f'*64, 'boot': 'before'}
    raw = bytearray(65536)
    raw[:64] = state['tag'].encode()
    raw[64] = 2
    struct.pack_into('<II', raw, 68, len(loader), len(kernel))
    body = loader + kernel
    raw[80:80+len(body)] = body
    # Reuse trial.py's decoder so a format change cannot silently go unnoticed.
    report = trial.decode_receipt(bytes(raw), state['tag'])
    report.update(efi_sha256=state['digest'], status='returned', panic=False,
                  cleanup='done', pid1_marker=True, shell_marker=True)
    for name, obj in [('report', report), ('state', state)]:
        (folder / (name+'.json')).write_text(json.dumps(obj))
    (folder / 'receipt.bin').write_bytes(raw)
    (folder / 'kernel.log').write_bytes(body)


def pci_config():
    cfg = bytearray(256)
    struct.pack_into('<HHHH', cfg, 0, 0x1af4, 0x1041, 0, 0x10)
    cfg[0x34] = 0x80
    struct.pack_into('<BBH', cfg, 0x80, 0x11, 0x90, 4)
    for i, key in enumerate((1, 3, 4, 2)):
        off = 0x90 + i*16
        struct.pack_into('<5B3xII', cfg, off, 9, 0 if key == 2 else off+16,
                         20 if key == 2 else 16, key, 4, i*4096, 4096)
    struct.pack_into('<I', cfg, 0xd0, 4)
    return cfg


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_complete_and_private(self):
        fixture(self.folder)
        before = {p:p.read_bytes() for p in self.folder.iterdir()}
        result = review.inspect_trial(self.folder, 'after')
        self.assertTrue(result['xnu_shell_and_timed_return_in_order'])
        self.assertEqual(result['failed_trial_checks'], [])
        self.assertTrue(result['ram_root_requested'] and result['apfs_root_seen'])
        self.assertFalse(result['macos_desktop'])
        self.assertEqual((result['user_ram_mb'], result['page_bytes']), (2048, 16384))
        self.assertEqual((result['timer_hz'], result['timer_ppi']), (25000000, 27))
        self.assertEqual(result['cpu_part'], '0xd0c')
        self.assertNotIn('never-echo', json.dumps(result))
        self.assertNotIn('before', json.dumps(result))
        self.assertEqual(before, {p:p.read_bytes() for p in self.folder.iterdir()})

    def test_marker_order_and_panic(self):
        for k in (KERNEL.replace(b'pid 1,', b'pid 10,'), KERNEL+b'panic(cpu 0)',
                  b'a shell on the console:\n'+KERNEL, KERNEL.replace(b'expired', b'')):
            fixture(self.folder, kernel=k)
            self.assertFalse(review.inspect_trial(self.folder, 'after')['xnu_shell_and_timed_return_in_order'])
        fixture(self.folder)
        self.assertFalse(review.inspect_trial(self.folder, 'before')['xnu_shell_and_timed_return_in_order'])

    def test_pid_banner_before_sysctl_and_msgbuf_replay(self):
        # Synthetic split record. Offsets are in the concatenated kernel.log.
        raw = bytearray(b' ' * (1286 + 19723))
        for i, marker in [
                (833, b'A1LAB EL=1 FREQ=25000000\n'),
                (1220, b'jumping to 4b5814a8\n'),
                (1240, b'kernel returned: log at 4bd75000, 19723 bytes\n'),
                (2128, b'user space: /sbin/launchd, pid 1, test'),
                (2380, b'Darwin Kernel Version 12377.121.6'),
                (2748, b'a shell on the console: help'),
                (2879, b'--- loader_return_after expired ---'),
                (3892, b'Darwin Kernel Version 12377.121.6'),
                (19068, b'apfs: volume 0 "Root"')]:
            raw[i:i+len(marker)] = marker
        def accepted():
            fixture(self.folder, bytes(raw[1286:]), bytes(raw[:1286]))
            return review.inspect_trial(self.folder, 'after')['xnu_shell_and_timed_return_in_order']
        self.assertTrue(accepted())
        raw[2380] = 0
        self.assertFalse(accepted(), 'msgbuf replay alone does not establish a live banner')
        self.assertEqual(review.inspect_trial(self.folder, 'after')['failed_trial_checks'],
                         ['version_before_shell'])
        raw[2380] = ord('D')
        raw[1240] = 0
        self.assertFalse(accepted(), 'missing EFI return')
        self.assertIn('loader_jump_then_return', review.inspect_trial(self.folder, 'after')['failed_trial_checks'])

    def test_mixed_or_damaged_files(self):
        for name, index in [('receipt.bin', 0), ('receipt.bin', 64), ('receipt.bin', 73), ('kernel.log', 123)]:
            fixture(self.folder)
            path = self.folder / name
            raw = bytearray(path.read_bytes())
            raw[index] ^= 1
            path.write_bytes(raw)
            with self.assertRaises(ValueError):
                review.inspect_trial(self.folder, 'after')

    def test_layout(self):
        cfg = pci_config()
        result = review.decode_pci(cfg, 0x1041, {4:16384})
        self.assertTrue(result['four_region_types_seen'])
        self.assertEqual(result['msix_vectors'], 5)
        self.assertIn(['notify', 4, 12288, 4096, 4], result['regions'])
        self.assertFalse(review.decode_pci(cfg, 0x1041, {})['four_region_types_seen'])
        for i, v in [(0x34, 0x11), (0x91, 0x80), (0x92, 12), (0xc2, 16), (0xa4, 6), (0x9f, 1)]:
            bad = cfg.copy()
            bad[i] = v
            with self.assertRaises(ValueError):
                review.decode_pci(bad, 0x1041, {4:16384})

    def test_lab_comparison(self):
        cfg = pci_config()
        cfg[0x82] = 5
        struct.pack_into('<II', cfg, 0x20, 0x2340000c, 0x80)
        resource = b'0 0 0\n' * 4 + b'8023400000 8023403fff 200\n'
        layout = review.decode_pci(cfg, 0x1041, review.bar_sizes(resource))
        slot = '0000:00:06.0'
        def compare(bdf=slot, data=cfg, row=resource, entry=layout):
            return review.compare_netlab(bdf, data, row, entry)['linux_layout_matches']
        self.assertTrue(compare())
        self.assertFalse(compare(bdf='0000:00:07.0'))
        self.assertFalse(compare(entry=dict(layout, msix_vectors=7)))
        self.assertFalse(compare(entry=dict(layout, regions=layout['regions'][:-1])))
        self.assertFalse(compare(row=resource.replace(b'3fff', b'7fff')))
        self.assertFalse(compare(row=resource.replace(b'80234', b'80235')))
        for byte in [0x20, 0x21, 0x24]:
            bad = cfg.copy()
            bad[byte] ^= 4
            self.assertFalse(compare(data=bad))
        for addr, valid in [(0x10000000, True), (0x10101000, False), (0x3eff0000, False),
                            (0x40000000, False), (0x8000000000, True), (0x10000000000, False)]:
            copy = cfg.copy()
            struct.pack_into('<Q', copy, 0x20, addr | 12)
            row = b'0 0 0\n' * 4 + f'{addr:x} {addr+16383:x} 200\n'.encode()
            self.assertEqual(compare(data=copy, row=row), valid, hex(addr))
        with self.assertRaises(ValueError):
            compare(row=b'0 0 0\n')

    def test_sysfs_view(self):
        target = self.folder / '0000:00:01.0'
        target.mkdir()
        (target/'vendor').write_text('0x1af4\n')
        (target/'device').write_text('0x1041\n')
        (target/'resource').write_text(4*'0 0 0\n'+'dead0000 dead3fff 200\n')
        (target/'config').write_bytes(pci_config())
        (target/'iommu_group').symlink_to('unrelated-test-group-name')
        result = review.linux_virtio(self.folder)
        self.assertTrue(result[target.name]['four_region_types_seen'])
        self.assertNotIn('dead', json.dumps(result))
        self.assertNotIn('unrelated-test-group-name', json.dumps(result))
        self.assertTrue(result[target.name]['netlab']['iommu_group_link_seen'])
        self.assertFalse(result[target.name]['netlab']['linux_layout_matches'])
        (target/'config').write_bytes(pci_config()[:64])
        self.assertEqual(review.linux_virtio(self.folder)[target.name]['layout'], 'unavailable')
        (target/'device').write_text('0x1050\n')
        self.assertEqual(review.linux_virtio(self.folder), {})


if __name__ == '__main__':
    unittest.main()
