"""Only generated code in temporary directories, simulated boot services and receipts."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from pcicheck import get
from pcicheck.evidence import pci_result
import test_trial

ROOT = Path(__file__).resolve().parent
FIELDS = 'mcfg=1 found=1 layout=1 desc=1 opens=3 cmd=6 sample=1 queues=8 state=15 same=1'
EFI = ('A1RO PRE ' + FIELDS + '\njumping to 4b5814a8\nkernel returned: log at 0000\nA1RO POST '
       + FIELDS + '\n')
XNU = 'A1RO XNU cmd=6 sample=1 queues=8 state=15\n'
TIMER = '--- loader_return_after expired ---'
BODY = (XNU + 'user space: /sbin/launchd, pid 1, fixture\nDarwin Kernel Version 12377.121.6\n'
        'a shell on the console: help\n' + TIMER + '\n')


def receipt(efi=EFI, kernel=BODY, tag='a'*64):
    result = bytearray(65536)
    result[:64] = tag.encode()
    result[64] = 2
    struct.pack_into('<II', result, 68, len(efi), len(kernel))
    result[80:80+len(efi+kernel)] = (efi+kernel).encode()
    return bytes(result)


def load_file(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ObservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        cls.src = {Path(k).name:(ROOT/k).read_text() for k in get.PINS}
        for path, sha in get.PINS.items():
            assert hashlib.sha256((ROOT/path).read_bytes()).hexdigest() == sha
        lab = get.make_lab(cls.src)
        trial = get.make_runner(cls.src, lab)
        (folder/'pci_lab.py').write_text(lab)
        (folder/'pci_run.py').write_text(trial)
        cls.lab = load_file(folder/'pci_lab.py')
        cls.runner = load_file(folder/'pci_run.py')

    def test_only_pinned_sources(self):
        with patch.object(get, 'urlopen', return_value=io.BytesIO(b'other')):
            with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                get.sources(False)
        self.assertEqual(self.runner.LAB_SHA, get.sha(self.lab.HERE.read_bytes()))

    def test_disjoint_profile(self):
        r = self.runner
        self.assertEqual(r.DIR, Path('/var/lib/a1-pci-once'))
        self.assertEqual(r.TRIAL, Path('/var/lib/a1-darwin-once'))
        self.assertEqual(r.DEST, Path('/boot/efi/EFI/A1PCIRO'))
        self.assertIn(b'/a1-pci-once/collect.py', r.SERVICE)
        self.assertIn(r'\\EFI\\A1PCIRO\\A1LOG.BIN', self.lab.RECEIPT)
        with patch.dict(os.environ, QEMU_FIRMWARE='/dummy'):
            command = ' '.join(self.lab.standalone_cmd(Path('/dummy')))
        self.assertIn('hubport,id=isolated', command)
        for bad in ('hostfwd', 'tap,', '/dev/', 'user,', 'socket,', 'vfio'):
            self.assertNotIn(bad, command)
        with patch.object(r, 'source_data', side_effect=lambda tag,p,n:test_trial.bundle()[p]):
            with self.assertRaises(RuntimeError):
                r.validated_build(test_trial.TAG)

    def test_firmware_before_after(self):
        x = pci_result(receipt())
        self.assertTrue(x['xnu_bar_read_matches'] and x['xnu_config_matches'])
        self.assertTrue(x['firmware_driver_open'] and x['firmware_child_open'])
        self.assertFalse(x['network_traffic_tested'] or x['firmware_exclusive_open'])
        y = pci_result(receipt(EFI.replace('opens=3', 'opens=8')))
        self.assertIsNone(y['firmware_driver_open'])
        self.assertFalse(y['firmware_open_info_known'])
        for bad in ('same=1', 'cmd=6', 'found=1', 'mcfg=1', 'layout=1', 'queues=8', 'opens=3'):
            self.assertFalse(pci_result(receipt(EFI.replace(bad,bad[:-1]+'0',1)))['xnu_config_matches'])
        for bad in ('A1RO PRE ', 'A1RO POST ', 'jumping to ', 'kernel returned: log at '):
            self.assertFalse(pci_result(receipt(EFI.replace(bad, '')))['efi_snapshot_matches'])

    def test_replays_missing_and_disabled(self):
        for kernel in (BODY.replace(XNU,'')+XNU, BODY.replace(XNU,'')+'--- kernel message buffer ---'+XNU,
                       BODY.replace(TIMER,''), XNU+BODY, BODY.replace('state=15','state=1'),
                       BODY.replace('sample=1','sample=0')):
            self.assertFalse(pci_result(receipt(kernel=kernel))['xnu_bar_read_matches'])
        with self.assertRaises(ValueError):
            pci_result(receipt()[:-1])
        disabled = 'cmd=4 sample=0 queues=0 state=0'
        old = 'cmd=6 sample=1 queues=8 state=15'
        z = pci_result(receipt(EFI.replace(old, disabled), BODY.replace(old, disabled)))
        self.assertTrue(z['xnu_config_matches'])
        self.assertFalse(z['xnu_bar_read_matches'])
        self.assertTrue(z['pci_observation_passed'])
        self.assertEqual(z['bar_read_status'], 'memory_disabled')
        for violation in ('cmd=6 sample=0 queues=0 state=0', 'cmd=0 sample=1 queues=8 state=15',
                          'cmd=4 sample=0 queues=8 state=0', 'cmd=0 sample=0 queues=0 state=255'):
            bad = pci_result(receipt(EFI.replace(old, violation), BODY.replace(old, violation)))
            self.assertFalse(bad['pci_observation_passed'])
        for corrupt in (receipt(EFI.replace('desc=1','desc=0')),receipt(EFI.replace('opens=3','opens=8')),
                        receipt(kernel=BODY+'panic(cpu 0)'),receipt(kernel=BODY.replace(XNU,''))):
            self.assertFalse(pci_result(corrupt)['pci_observation_passed'])
        self.assertTrue(pci_result(receipt())['pci_observation_passed'])
        self.assertTrue(pci_result(receipt('A1RO watchdog=1\n'+EFI))['firmware_watchdog_accepted'])

    def test_previous_run_and_local_docker_required(self):
        r = self.runner
        old = dict(cleanup_done=True, xnu_shell_and_timed_return_in_order=True, efi_el=1,
                   timer_hz=25000000, cpu_part='0xd0c', user_cpus=1, page_bytes=16384,
                   ram_root_requested=True, apfs_root_seen=True)
        pci = {'0000:00:06.0': {'netlab': {'linux_layout_matches': True}}}
        table = bytearray(60)
        struct.pack_into('<4sI', table, 0, b'MCFG', 60)
        struct.pack_into('<QHBB', table, 44, 0x4010000000, 0, 0, 255)
        table[9] = (-sum(table)) % 256
        endpoint = 'unix:///var/run/docker.sock'
        def fake(*args):
            self.assertEqual(args[0], 'docker')
            return {('context','show'):'default',('context','inspect'):endpoint,
                    ('info','--format'):'local'}[args[1:3]]
        with patch.object(r,'inspect_trial', return_value=old), patch.object(r,'bootid',return_value='new'), \
             patch.object(r,'linux_virtio', return_value=pci), patch.object(r,'read',return_value=table), \
             patch.object(os.path,'lexists',return_value=False), patch.object(r,'run',side_effect=fake), \
             patch.object(shutil,'which',return_value='docker'):
            r.pci_preflight()
            table[44] ^= 1
            with self.assertRaisesRegex(RuntimeError, 'ECAM'):
                r.pci_preflight()
            table[44] ^= 1
            with patch.object(os.path,'lexists',return_value=True), self.assertRaisesRegex(RuntimeError,'cleaned'):
                r.pci_preflight()
            endpoint = 'tcp://example.invalid:2376'
            with self.assertRaisesRegex(RuntimeError, 'Docker'):
                r.pci_preflight()
            with patch.object(r,'linux_virtio', return_value={}), self.assertRaisesRegex(RuntimeError, 'NIC'):
                r.pci_preflight()
            old['cleanup_done'] = False
            with self.assertRaisesRegex(RuntimeError, 'Previous'):
                r.pci_preflight()

    def test_prepare_only(self):
        r = self.runner
        with tempfile.TemporaryDirectory() as d, patch.object(r, 'check') as checker, \
             patch.object(r, 'run', return_value='default'), patch.object(r.shutil,'which',return_value='/bin/docker'), \
             patch.object(r.tempfile, 'mkdtemp', return_value=d), patch.object(r.subprocess, 'Popen') as p, \
             patch.object(r, 'launch') as reboot, patch('builtins.print'):
            proc = p.return_value.__enter__.return_value
            proc.stdout = ['Reconnect: docker logs --tail 25 '+test_trial.TAG+'\n']
            proc.wait.return_value = 0
            r.prepare()
            reboot.assert_not_called()
            self.assertEqual([x.args[0] for x in checker.call_args_list], [None,test_trial.TAG])
            self.assertEqual(p.call_args.args[0][-1], 'start')

    def test_full_one_shot_on_mock_boot_variables(self):
        # Reuse the original trial's temporary filesystem/efibootmgr harness.
        # Add a fake, matching image and a receipt for the new profile.
        r = self.runner
        with patch.object(test_trial, 'a', r):
            fixture = test_trial.Trial('test_return')
            try:
                fixture.setUp()
                files = fixture.files
                meta = json.loads(files['latest.json'])
                key = 'run-q_r54321/lab-esp/EFI/BOOT/BOOTAA64.EFI'
                image = bytearray(files[key])
                marker = b'A1RO %s mcfg=\0A1RO XNU cmd='
                image[400:400+len(marker)] = marker
                files[key] = bytes(image)
                meta['efi']['sha256'] = get.sha(image)
                tag = meta['efi']['payload_sha256']
                shot = receipt(tag=tag)
                files['run-q_r54321/receipt.bin'] = shot
                meta['standalone'].update(receipt=r.decode_receipt(shot, tag), pci_observation=pci_result(shot))
                files['latest.json'] = json.dumps(meta).encode()
                destination = r.ESP/'EFI/A1PCIRO'
                anchor = r.ESP/'EFI/A1DARWIN'
                anchor.mkdir()
                (anchor/'sentinel').write_text('previous')
                with patch.multiple(r, DEST=destination, DATA=destination/'A1LOG.BIN', IMG=destination/'trial.efi'):
                    r.launch(test_trial.TAG)
                    self.assertEqual(r.number('BootNext'), '0002')
                    self.assertEqual(r.order(), ['0001'])
                    self.assertEqual(r.DATA.read_bytes()[64], 0)
                    self.assertTrue((r.DIR/'collect.py').read_bytes() == Path(r.__file__).read_bytes())
                    fixture.fake('efibootmgr', '-N')
                    fixture.boot = 'new'
                    r.DATA.write_bytes(shot)
                    r.collect()
                    result = json.loads(r.REPORT.read_text())
                    self.assertEqual(result['cleanup'], 'done')
                    self.assertTrue(result['pci_observation']['pci_observation_passed'])
                    self.assertEqual((anchor/'sentinel').read_text(), 'previous')
                    self.assertEqual((r.entries(),r.order()),({'0001'},['0001']))
                    self.assertFalse(destination.exists() or r.LINK.exists() or r.UNIT.exists())
            finally:
                fixture.doCleanups()

    def test_collect_and_cleanup(self):
        r = self.runner
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            data=root/'record.bin'
            data.write_bytes(receipt())
            state=root/'state.json'
            state.write_text(json.dumps(dict(tag='a'*64,digest='b'*64,boot='old')))
            with patch.multiple(r, DIR=root, DATA=data, STATE=state, REPORT=root/'report.json'), \
                 patch.object(r,'bootid',return_value='new'), patch.object(r.os.path,'ismount',return_value=True), \
                 patch.object(r,'clean') as clean, patch('builtins.print'):
                r.collect()
                clean.assert_called_once()
                report = json.loads(r.REPORT.read_text())
                self.assertEqual((report['status'],report['cleanup']),('returned','done'))
                self.assertTrue(report['pci_observation']['xnu_bar_read_matches'])
                self.assertEqual((root/'receipt.bin').read_bytes(),receipt())

    @unittest.skipUnless(sys.platform=='linux' and shutil.which('cc') and struct.calcsize('P')==8,
                         'Linux 64-bit C fixture')
    def test_mock_firmware(self):
        with tempfile.TemporaryDirectory() as t:
            target=Path(t)/'firmware'
            subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror','-std=c11',
                            ROOT/'pcicheck/test_firmware.c','-o',target],timeout=30,check=True)
            r=subprocess.run([target],timeout=5,stdout=subprocess.PIPE)
            if r.returncode==77:
                self.skipTest('No suitable address available for simulated ACPI tables')
            self.assertEqual(r.returncode,0)
            self.assertIn(b'desc=1 opens=5 cmd=6 sample=1 queues=8 state=15',r.stdout)

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_config_fixtures(self):
        with tempfile.TemporaryDirectory() as t:
            target=Path(t)/'fixture'
            subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror','-std=c11',
                            '-fno-strict-aliasing',ROOT/'pcicheck/test_read.c','-o',target],
                           timeout=30,check=True)
            subprocess.run([target],timeout=5,check=True)


if __name__ == '__main__':
    unittest.main()
