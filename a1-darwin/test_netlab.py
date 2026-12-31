"""No network connections or system configuration changes in these tests."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from netlab import run as net
from test_lab import OK


NIC = """a1pci: 1af4:1041 BAR4 4x4096 notify x4 MSI-X 6 polling
net: en0 attached on A1 test PCI NIC, address 52:54:00:12:34:56, link up
    inet 10.0.2.15
"""
BODY = bytes((7 * i) % 251 for i in range(262144))


class NetLabTests(unittest.TestCase):
    def test_content(self):
        self.assertTrue(net.verify_body(BODY))
        for bad in (b'', BODY[1:], BODY + b'!', BODY[:-1] + bytes([BODY[-1] ^ 1])):
            self.assertFalse(net.verify_body(bad))

    def test_require_both_boot_and_tcp(self):
        result = net.verdict(OK + NIC, 0, BODY)
        self.assertTrue(result['test_passed'])
        self.assertEqual(result['tcp_reply_bytes'], 262144)
        self.assertFalse(result['native_oci'] or result['macos_desktop'])
        for bad in (OK, NIC, OK + NIC + 'panic(cpu 0)', *[
                OK + NIC.replace(s, '') for s in NIC.splitlines()]):
            self.assertFalse(net.verdict(bad, 0, BODY)['test_passed'])
        self.assertFalse(net.verdict(OK + NIC, 1, BODY)['test_passed'])
        self.assertFalse(net.verdict(OK + NIC, 0, BODY[:-1])['test_passed'])

    def test_restricted_target_and_pinned_source(self):
        self.assertIn('restrict=on,hostfwd=tcp:127.0.0.1:18080-10.0.2.15:80 ', net.PCI)
        self.assertNotIn('tap,', net.PCI)
        with patch.object(net, 'HERE', Path('/unrelated')), self.assertRaises(RuntimeError):
            net.main()
        with self.assertRaisesRegex(RuntimeError, 'Unexpected network source'):
            net.adapt('changed driver')

    def test_efi_command(self):
        with patch.dict(net.os.environ, QEMU_FIRMWARE='/lab/fw.fd'):
            cmd = net.efi_command(Path('/lab'))
        self.assertIn('user,id=localnet,restrict=on,hostfwd=tcp:127.0.0.1:18081-10.0.2.15:80', cmd)
        self.assertIn('virtio-net-pci,netdev=localnet,disable-legacy=on,addr=0x6,vectors=6,romfile=', cmd)
        self.assertIn('-no-reboot', cmd)
        for bad in ('/dev/', '-kernel', 'loader,', 'tap,', 'kvm'):
            self.assertNotIn(bad, ' '.join(cmd))

    def test_reset_must_be_saved_after_timer(self):
        efi = {'payload_bytes': 1024, 'payload_sha256': '2' * 64}
        back = b'kernel returned: log at 1234'
        timer = b'--- loader_return_after expired ---'
        release = b'a1pci: NIC reset and PCI command restored'
        serial = ('A1LAB EMBEDDED=1024\nphys window 48000000 size 80000000, claim status 0\n'
                  + OK + NIC + 'A1NET auto\n' + back.decode() + '\nA1LAB RECEIPT=1\n'
                  + timer.decode() + '\n' + release.decode() + '\nA1LAB EFI RESET\n')
        def check(suffix, log=serial, phase=2):
            kernel = OK.encode() + suffix
            r = bytearray(65536)
            r[:64] = efi['payload_sha256'].encode()
            r[64] = phase
            struct.pack_into('<II', r, 68, len(back), len(kernel))
            r[80:80+len(back+kernel)] = back + kernel
            return net.embedded_verdict(log, 0, efi, r, BODY)['test_passed']
        self.assertTrue(check(timer + release))
        for bad in (timer, release, release + timer, timer + b'--- kernel message buffer ---' + release,
                    timer + release + b'a1pci: reset timeout', timer + release + b'a1pci: PCI command restore failed'):
            self.assertFalse(check(bad))
        self.assertFalse(check(timer + release, phase=1))
        for missing in ('A1NET auto', 'A1LAB RECEIPT=1', 'A1LAB EFI RESET', 'claim status 0'):
            self.assertFalse(check(timer + release, serial.replace(missing, '')))

    @unittest.skipUnless(shutil.which('cc'), 'Host C compiler needed')
    def test_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / 'test_transport'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-fno-strict-aliasing', '-O2', net.HERE/'test_transport.c',
                            '-o', executable], check=True, timeout=30)
            subprocess.run([executable], stdout=subprocess.PIPE, check=True, timeout=5)


if __name__ == '__main__':
    unittest.main()
