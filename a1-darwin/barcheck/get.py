#!/usr/bin/env python3
"""Build and test an A1 NIC BAR4 probe. No boot variable changes in this launcher."""
import hashlib
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from urllib.request import urlopen

BASE = '7ea67e82acf04e7d97f92f1b54cd560bef334e37'
PROFILE_SHA = 'ffa57158db91f411a3e25baafd515d11c172bd6795deee2131deb600c4559308'
REV = 'oci-a1-probe'
PINS = {
    'guard.inc': '120251fc1082f2b1640c2a3e8c5f5cb2405757f39614375d1e6f3be54811f7b0',
    'firmware.inc': '21c0126b61acb5ff65686e80ec7251a24b02f34793aedc632d84ca5c65b2c195',
    'kernel.inc': 'e6f76fe8e58017fa8029d80688389bc76b49045ea4ea3ee934cfb04fb4a9f6ee',
    'evidence.py': 'f5e621d432f43f1d95e2e858d2440ce2efea894210d5e7a6147c1fc24f9d2159',
    'host.py': '56fdc870389faf0a55f13ee74bf5c96c067f82b49646813f69818554613a252b',
}


def fetch(offline, ref, name, expected):
    if offline:
        raw = Path(name).read_bytes()
    else:
        url = 'https://raw.githubusercontent.com/Cd1s/reinstall/' + ref + '/a1-darwin/' + name
        with urlopen(url, timeout=45) as stream:
            raw = stream.read(100001)
    if len(raw) > 100000 or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError('Source digest mismatch for ' + name)
    return raw


def programs(base, original, extra):
    # Reuse the exact image builder and one-shot cleanup code from the PCI
    # observer. No previous profile or saved report is edited.
    one = base['one']
    src = original.copy()
    src['layout.inc'] += '\n' + extra['guard.inc']
    fw = src['firmware.inc']
    src['firmware.inc'] = fw[:fw.index('static void ro_snapshot(int after)')] + extra['firmware.inc']
    src['kernel.inc'] = extra['kernel.inc']
    src['evidence.py'] = extra['evidence.py']
    lab = base['make_lab'](src).replace('A1PCIRO', 'A1BAR')
    lab = one(lab, r'''ro_snapshot(0);
    print("A1RO watchdog=%u\n", (unsigned)(BS->set_watchdog_timer(150,0x10001,0,NULL)==0));''',
              r'''bar_watchdog=(unsigned)(BS->set_watchdog_timer(150,0x10001,0,NULL)==0);
    print("A1RO watchdog=%u\n",bar_watchdog);
    ro_snapshot(0);''')
    lab = one(lab, 'observation=pci_result(out.read_bytes())','observation=bar_result(out.read_bytes())')
    lab = one(lab, "result['pci_observation']", "result['bar_probe']")
    lab = one(lab, "observation['pci_observation_passed']", "observation['bar_test_passed']")
    lab = one(lab, "if re.search(r'A1RO |", "if re.search(r'A1BAR |A1RO |")
    # Keep dependency setup noise out of the terminal. apt errors stay on stderr.
    lab = one(lab, "'apt-get -o Acquire::Retries=3 update -qq && apt-get",
              "'export DEBIAN_FRONTEND=noninteractive; apt-get -o Acquire::Retries=3 update -qq && apt-get")
    lab = one(lab, "python3 ca-certificates && chmod", "python3 ca-certificates >/tmp/bootstrap.log && chmod")
    lab = one(lab, "    run('apt-get','-o','Acquire::Retries=3','install','--no-install-recommends','-y','-qq',*DEPS)",
              """    print('Installing build dependencies in Docker', flush=True)
    with open('/tmp/packages.log','wb') as packages:
        subprocess.run(['apt-get','-o','Acquire::Retries=3','install','--no-install-recommends',
                        '-y','-qq',*DEPS], stdout=packages, stdin=subprocess.DEVNULL, check=True, timeout=1800)""")

    src['evidence.py'] = original['evidence.py'] + '\n' + extra['evidence.py']
    runner = base['make_runner'](src, lab)
    runner = runner.replace('A1PCIRO','A1BAR').replace('a1-pci-once','a1-bar-once')
    runner = runner.replace('pci_lab.py','bar_lab.py').replace('a1-pci-build-', 'a1-bar-build-')
    runner = one(runner, '    pci_preflight()\n', '    bar_preflight()\n')
    runner = one(runner, 'def check(tag):',extra['host.py']+'\n\ndef check(tag):')
    runner = one(runner, 'observation = pci_result(receipt)','observation = bar_result(receipt)')
    runner = one(runner, "q.get('pci_observation')", "q.get('bar_probe')")
    runner = one(runner, "observation['pci_observation_passed']", "observation['bar_test_passed']")
    runner = one(runner, "b'A1RO %s mcfg=' in image and b'A1RO XNU cmd=' in image",
                 "b'A1BAR %s mcfg=' in image and b'A1BAR XNU before=' in image")
    runner = one(runner, 'Not a successful read-only PCI observation build',
                 'Expected a successful BAR probe with verified restoration')
    runner = one(runner, "result['pci_observation'] = pci_result(buf)", "result['bar_probe'] = bar_result(buf)")
    runner = one(runner, 'BOOT-PCI-', 'BOOT-BAR-')
    runner = one(runner, 'Experimental native XNU PCI observation.',
                 'Experimental XNU boot. Temporarily toggles the NIC memory decoder. No DMA requested.')
    runner = one(runner, "    print('Recheck: python3",
                 """    print('The next check is read-only. Reboot needs a separate interactive confirmation.')
    print('Recheck: python3""")
    return lab, runner


def assemble(offline, out):
    profile = fetch(offline, BASE, 'pcicheck/get.py', PROFILE_SHA)
    with (out/'profile.py').open('xb') as f:
        f.write(profile)
    base = runpy.run_path(str(out/'profile.py'), run_name='pci_profile')
    original = base['sources'](offline)
    extra = {name:fetch(offline, REV, 'barcheck/'+name, digest).decode()
             for name,digest in PINS.items()}
    lab, runner = programs(base, original, extra)
    for name, text in [('bar_lab.py', lab), ('bar_run.py', runner)]:
        compile(text, name, 'exec')
        with (out/name).open('x') as f:
            f.write(text)
    return out/'bar_run.py'


def main():
    offline = sys.argv[1:] == ['assemble']
    if not offline and (sys.argv[1:] or os.geteuid() or sys.platform!='linux' or os.uname().machine!='aarch64'):
        sys.exit('Use no arguments on the previously measured A1 Debian VM as root, or assemble for CI')
    os.umask(0o077)
    out = Path('bar-out') if offline else Path(tempfile.mkdtemp(dir='/root', prefix='a1-bar-'))
    if offline:
        out.mkdir(mode=0o700)
    runner = assemble(offline, out)
    print('BAR probe runner',runner,flush=True)
    if not offline:
        return subprocess.call(['/usr/bin/python3','-I','-B',str(runner),'prepare'], stdin=subprocess.DEVNULL)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        sys.exit('Stopped before preparing a boot. ' + str(error))
