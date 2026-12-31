#!/usr/bin/env python3
"""Assemble a separate A1 PCI observer from fixed audited sources.

No arguments prepares and tests the build only. It never schedules a reboot.
`assemble` is an offline development/CI command run from a1-darwin/.
"""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import urlopen

REV = 'oci-a1-probe'
PINS = {
    'lab.py': 'a12618ca4b4173533ed3eab996c240d0a400d51bc74b234ce6674f6951975c50',
    'trial.py': 'be3029148b202fbcce07c17877d54712ee1b549f19b67b8fc7887286c6108f40',
    'review.py': '5e78bd2c9bd1222b0bb598d4f1f4cdb10b582c87abc31b5a0a96f09146a9610a',
    'pcicheck/layout.inc': '0621ce46271052efc3fa4c1a5b10f435c8c688bf69f883b799d4997f64e36501',
    'pcicheck/firmware.inc': 'ce9558b2e26b3f6b6ece1d0cafd4bc140b08e13eeac1bac01b12eb6634c1b50b',
    'pcicheck/kernel.inc': '5cc8baa1887f906f2a8fff53c532d3b91b57aafd56d1bb5db453a0a6b3d3c576',
    'pcicheck/evidence.py': '05ef41c691ffd613433c4ef6c9385a1d8a73a98f16b098812a44a3fdca018304',
    'pcicheck/host.py': '497a4ba4e1cb6bfe28cb48ce436e443863580305809629ef2b12e3eaa34b97dc',
}

def one(s, old, new):
    if s.count(old) != 1:
        raise ValueError('Template changed around ' + old[:40])
    return s.replace(old, new)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sources(offline):
    files = {}
    for name, digest in PINS.items():
        if offline:
            raw = Path(name).read_bytes()
        else:
            url = 'https://raw.githubusercontent.com/Cd1s/reinstall/' + REV + '/a1-darwin/' + name
            with urlopen(url, timeout=45) as f:
                raw = f.read(100001)
        if len(raw) > 100000 or sha(raw) != digest:
            raise ValueError('Source digest mismatch for ' + name)
        files[Path(name).name] = raw.decode()
    return files


def make_lab(src):
    # The lab stays a single file so the existing isolated container runner
    # copies no host directory and does not need a shared filesystem.
    lab = src['lab.py'].replace('A1DARWIN', 'A1PCIRO')
    code = src['layout.inc']
    lab = one(lab, 'def build(work):', src['evidence.py'] + '\n' +
              'OBS_EFI = ' + repr(code + src['firmware.inc']) + '\n' +
              'OBS_XNU = ' + repr(code + src['kernel.inc']) + '\n\n' +
              r'''def prepare_observer(port):
    net = port/'drivers/board/virtio_net.c'
    text = net.read_text()
    require(hashlib.sha256(text.encode()).hexdigest() ==
            '17206e7f82ca221a79271ecf2878acfb0ee3b06cf2cab322a128e588984c034f',
            'Unexpected upstream net source')
    includes = text[text.index('#include <kern/thread.h>'):text.index('#define VIRTIO_NET_F_MAC')]
    net.write_text(includes + OBS_XNU)
    d = port/'arch/arm64/boot'
    loader = d/'loader.c'
    marker = '#include "src/run.c"'
    loader.write_text(replace_one(loader.read_text(), marker, OBS_EFI + '\n' + marker))
    p = d/'src/run.c'
    before = '/* one processor unless the payload asks for more'
    snippet = """{
        char args[80];
        format_into(args,sizeof(args),"a1ropage=%u a1romem=%u ",ro_page,ro_mem);
        for (const char *c=args; *c && n<BOOT_LINE_LENGTH-1; c++) ba->commandLine[n++]=*c;
    }
    """
    p.write_text(replace_one(p.read_text(), before, snippet+before))


def build(work):''')
    lab = one(lab, "        step('loader')", "        prepare_observer(port)\n        step('loader')")
    lab = one(lab, "if (!lab_record(NULL,0,0))", r'''ro_snapshot(0);
    print("A1RO watchdog=%u\n", (unsigned)(BS->set_watchdog_timer(150,0x10001,0,NULL)==0));
    if (!lab_record(NULL,0,0))''')
    lab = one(lab, r'print("A1LAB RECEIPT=%u\n",', 'ro_snapshot(1);\n    ' + r'print("A1LAB RECEIPT=%u\n",')
    lab = one(lab, "'-monitor','none','-nic','none',", """'-monitor','none',
            '-netdev','hubport,id=isolated,hubid=27',
            '-device','virtio-net-pci,netdev=isolated,disable-legacy=on,addr=0x6,vectors=6,romfile=',""")
    lab = one(lab, "        result['receipt']=rec", """        result['receipt']=rec
        observation=pci_result(out.read_bytes())
        result['pci_observation']=observation
        result['test_passed'] &= observation['xnu_config_matches'] and observation['xnu_bar_read_matches']
""")
    lab = one(lab, "if re.search(r'A1LAB |", "if re.search(r'A1RO |A1LAB |")
    # Never drop from Docker into package installation on this host.
    i = lab.index('    require(os.geteuid()==0 and is_debian13()')
    lab = lab[:i] + "    raise RuntimeError('Local Docker required')\n\n" + lab[lab.index('def main():', i):]
    return lab


def make_runner(src, lab):
    trial = src['trial.py'].replace('A1DARWIN', 'A1PCIRO').replace('a1-darwin-once', 'a1-pci-once')
    review = src['review.py']
    helpers = review[review.index('TRIAL = '):review.index('def main():')]
    trial = one(trial, 'def check(tag):', helpers + src['evidence.py'] + '\n' + src['host.py']
                + '\n\ndef check(tag):')
    trial = one(trial, '    match_acpi()', '    match_acpi()\n    pci_preflight()')
    trial = one(trial, "    return image,sha,mark", """    observation = pci_result(receipt)
    require(q.get('pci_observation') == observation and observation['xnu_config_matches']
            and observation['xnu_bar_read_matches']
            and b'A1RO %s mcfg=' in image and b'A1RO XNU cmd=' in image,
            'Not a successful read-only PCI observation build')
    return image,sha,mark""")
    trial = one(trial, "            a,b=result['loader_bytes']", """            result['pci_observation'] = pci_result(buf)
            a,b=result['loader_bytes']""")
    i = trial.index('LAB_REV=')
    trial = trial[:i] + 'LAB_SHA=' + repr(sha(lab.encode())) + '\n' + trial[trial.index('EFI=P(',i):]
    i = trial.index('    url=')
    j = trial.index("    require(len(code)",i)
    trial = trial[:i]+"""    code = P(__file__).with_name('pci_lab.py').read_bytes()
"""+trial[j:]
    trial = trial.replace('a1-build-', 'a1-pci-build-').replace('BOOT-XNU-', 'BOOT-PCI-')
    trial = trial.replace('Experimental native XNU.', 'Experimental native XNU PCI observation.')
    trial = trial.replace('from urllib.request import urlopen\n','')
    i = trial.index("    if not shutil.which('docker') or subprocess.run")
    j = trial.index("        with subprocess.Popen(cmd",i)
    k = trial.index("    check(tag)\n",j)
    trial = trial[:i] + ''.join(line[4:] for line in trial[j:k].splitlines(True)) + trial[k:]
    return trial


def main():
    offline = sys.argv[1:] == ['assemble']
    if not offline and (sys.argv[1:] or os.geteuid() or sys.platform != 'linux' or os.uname().machine != 'aarch64'):
        sys.exit('Run without arguments on the measured ARM64 Debian VM as root, or use assemble for CI')
    os.umask(0o077)
    src = sources(offline)
    lab = make_lab(src)
    trial = make_runner(src, lab)
    out = Path('out') if offline else Path(tempfile.mkdtemp(dir='/root', prefix='a1-pci-'))
    if offline:
        out.mkdir(mode=0o700)
    for name, text in [('pci_lab.py', lab), ('pci_run.py', trial)]:
        compile(text, name, 'exec')
        with (out/name).open('x') as f:
            f.write(text)
    runner = out/'pci_run.py'
    print('PCI observer', runner, flush=True)
    if not offline:
        return subprocess.call(['/usr/bin/python3', '-I', '-B', str(runner), 'prepare'],
                               stdin=subprocess.DEVNULL)
    return 0


if __name__ == '__main__':
    sys.exit(main())
