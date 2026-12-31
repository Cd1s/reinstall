"""Isolated QEMU-only, ARM64 PCI network test. No host deployment."""
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import lab

UPSTREAM_NET = '17206e7f82ca221a79271ecf2878acfb0ee3b06cf2cab322a128e588984c034f'
LENGTH = 262144
PCI = ('-netdev user,id=localnet,restrict=on,hostfwd=tcp:127.0.0.1:18080-10.0.2.15:80 '
       '-device virtio-net-pci,netdev=localnet,disable-legacy=on,addr=0x6,vectors=6,romfile=')
TYPED = 'ifconfig en0 10.0.2.15\nifconfig\nspawn /sbin/launchd serve 1\n'


def adapt(s):
    lab.require(hashlib.sha256(s.encode()).hexdigest() == UPSTREAM_NET, 'Unexpected network source')
    reg = s.index('static inline uint32_t\nreg_read')
    end = s.index('static bool\nqueue_make', reg)
    s = s[:reg] + (HERE / 'pci_net.inc').read_text() + '\n' + s[end:]
    s = lab.replace_one(s, 'static vm_offset_t virtio;', '/* QEMU PCI */')
    s = lab.replace_one(s, 'reg_write(VIRTIO_QUEUE_READY, 1);\n\treturn true;', 'return a1_enable_queue();')
    begin = s.index('vm_offset_t bus = ml_io_map(VIRTIO_BUS')
    end = s.index('reg_write(VIRTIO_STATUS, STATUS_ACKNOWLEDGE);', begin)
    s = s[:begin] + '''uint32_t features;
	int slot = 6;
	if (!a1_begin()) {
		return false;
	}
	''' + s[end:]
    s = lab.replace_one(s, '(virtio + VIRTIO_CONFIG + i)', '(a1_bar + 8192 + i)')
    s = s.replace("QEMU's virtio network device", "A1 test PCI NIC")
    s = lab.replace_one(s, 'printf("net: no network interface', 'a1_release();\n\t\tprintf("net: no network interface')
    s = lab.replace_one(s, 'reg_write(VIRTIO_STATUS, 0);', 'a1_release();')
    lab.require('VIRTIO_BUS' not in s and 'VIRTIO_SLOT_SIZE' not in s, 'Unexpected MMIO fallback')
    return s


def verify_body(body):
    return len(body) == LENGTH and all(v == i*7 % 251 for i, v in enumerate(body))


def local_client(port, tries=45):
    # Only inside the test container. SLIRP forwards this one local socket.
    for _ in range(tries):
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
        try:
            conn.request('GET', '/bytes/' + str(LENGTH), headers={'Connection': 'close'})
            response = conn.getresponse()
            if response.status == 200:
                data = response.read(LENGTH+1)
                if not verify_body(data):
                    raise RuntimeError('Unexpected response content')
                return data
        except (OSError, http.client.HTTPException):
            pass
        finally:
            conn.close()
        if tries > 1:
            time.sleep(1)
    return None


def verdict(log, rc, data):
    results = lab.verdict(log, rc)
    results['pci_id_and_layout'] = 'a1pci: 1af4:1041 BAR4 4x4096 notify x4 MSI-X 6 polling' in log
    results['attached'] = bool(re.search(r'en0 attached on A1 test PCI NIC.*link up', log))
    results['ip_assigned'] = bool(re.search(r'inet 10\.0\.2\.15\b', log))
    results['tcp_reply_bytes'] = len(data)
    results['tcp_pattern_matches'] = verify_body(data)
    results['test_passed'] &= all(results[k] for k in
                                  ('pci_id_and_layout', 'attached', 'ip_assigned', 'tcp_pattern_matches'))
    return results


def efi_command(work):
    cmd = lab.standalone_cmd(work)
    off = cmd.index('-nic')
    lab.require(cmd[off:off+2] == ['-nic', 'none'], 'Unexpected default NIC')
    cmd[off:off+2] = PCI.replace(':18080-', ':18081-').split()
    return cmd


def embedded_verdict(log, rc, efi, receipt, data):
    result = verdict(log, rc, data)
    checks = lab.standalone_verdict(log, rc, efi['payload_bytes'])
    result['embedded_and_claimed'] = checks['embedded_and_claimed']
    result['timer_return'] = checks['timer_return']
    record = lab.decode_receipt(receipt, efi['payload_sha256'])
    begin = 80 + record['loader_bytes']
    # Require reset evidence in the actual saved kernel section, after timeout,
    # not just an arbitrary line on the serial port or in the message replay.
    saved = receipt[begin:begin+record['kernel_bytes']].split(b'--- kernel message buffer ---')[0]
    timer = saved.find(b'--- loader_return_after expired ---')
    reset = saved.find(b'a1pci: NIC reset and PCI command restored')
    record['nic_released_after_timeout'] = (0 <= timer < reset and
        b'a1pci: reset timeout' not in saved and b'a1pci: PCI command restore failed' not in saved)
    result['receipt'] = record
    result['test_passed'] &= (checks['test_passed'] and record['phase'] == 'returned'
                              and record['return_marker'] and record['timer_marker']
                              and record['darwin_marker'] and record['nic_released_after_timeout']
                              and 'A1LAB RECEIPT=1' in log and 'A1NET auto' in log)
    return result


def embedded(port, work, kernel):
    # Rebuild only the test root in this disposable port tree. No terminal input.
    pid = port/'tools/qemu-init/main.c'
    banner = r'say("a shell on the console: help lists what it can do\n");'
    pid.write_text(lab.replace_one(pid.read_text(), banner, banner + r'''
    char ip[] = "ifconfig en0 10.0.2.15";
    char server[] = "serve 1";
    say("A1NET auto\n");
    run(ip);
    run(server);
    say("A1NET server finished\n");'''))
    lab.run('tools/qemu-root.sh', work/'root.img', cwd=port)
    # Only this temporary packager accepts the additional NIC arguments.
    pack = port/'arch/arm64/boot/mkpayload.py'
    pack.write_text(lab.replace_one(pack.read_text(), 'args = ap.parse_args()', '''
args = ap.parse_args()
if args.cmdline != '-v cpus=1 rd=md0 loader_return_after=30':
    raise SystemExit('Unexpected boot profile')
args.cmdline += ' virtio_net=1 a1net_test=1'
'''))
    efi = lab.build_standalone(port, work, kernel)
    serial = work/'efi-serial.log'
    var = Path(os.environ['QEMU_FIRMWARE']).with_name('AAVMF_VARS.fd')
    shutil.copyfile(var, work/'lab-vars.fd')
    data = b''
    rc = 1
    deadline = time.monotonic() + 160
    with subprocess.Popen(efi_command(work), stdin=subprocess.DEVNULL) as guest:
        try:
            while guest.poll() is None and time.monotonic() < deadline:
                log = serial.read_text(errors='replace') if serial.exists() else ''
                if re.search(r'panic\(|EARLY KERNEL EXCEPTION|THE KERNEL HUNG|A1LAB NO RECEIPT FILE', log):
                    break
                if 'A1NET auto' in log and not data and 'kernel returned: log at ' not in log:
                    data = local_client(18081, tries=1) or b''
                time.sleep(0.25)
            if guest.poll() is not None:
                rc = guest.returncode
        finally:
            if guest.poll() is None:
                guest.kill()
    log = serial.read_text(errors='replace') if serial.exists() else ''
    for line in log.splitlines():
        if re.search(r'a1pci:|net: |inet 10|A1NET|A1LAB|kernel returned|phys window|loader_return_after expired', line):
            print(ascii(line[:200]))
    out = work/'embedded-receipt.bin'
    lab.run('mcopy', '-i', work/'esp.fat', '::/EFI/A1DARWIN/A1LOG.BIN', out)
    result = embedded_verdict(log, rc, efi, out.read_bytes(), data)
    if not result['test_passed']:
        print(ascii(log[-2600:]))
    print(json.dumps({'embedded': result}, indent=2))
    return 0 if result['test_passed'] else 1


def build(work):
    os.chdir(work)
    os.environ.clear()
    os.environ.update(HOME=str(work), PATH=lab.ENV_PATH, LANG='C.UTF-8', LC_ALL='C.UTF-8',
                      USER='builder', LOGNAME='builder', SHELL='/bin/bash', TERM='dumb',
                      GIT_TERMINAL_PROMPT='0', GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='A1 network lab',
                      GIT_AUTHOR_EMAIL='a1@localhost', GIT_COMMITTER_NAME='A1 network lab',
                      GIT_COMMITTER_EMAIL='a1@localhost', JOBS='3', XNU_CLANG_DIR=str(lab.BIN),
                      DARWIN_SDK=str(work/'sdks/iPhoneOS16.5.sdk'), XNU_SRC=str(work/'xnu'),
                      XNUDEPS=str(work/'deps'), BUILD_CONFIG='build.config.arm64.llvm', TOOLCHAIN='llvm',
                      XNU_ARCH='arm64', KCONFIG_FRAGMENTS='qemu', QEMU_CPU=lab.CPU, QEMU_MEMORY='6G',
                      QEMU_ACCEL='tcg,tb-size=256', QEMU_GIC='3', QEMU_FIRMWARE='/usr/share/AAVMF/AAVMF_CODE.fd')
    lab.require(os.geteuid() != 0, 'Non-root build required')
    p = work / 'port'
    lab.fetch(p, 'oosexgang/hakios-xnu-kernel', lab.PORT)
    lab.require('UPSTREAM_COMMIT='+lab.XNU in (p/'kernel/UPSTREAM').read_text(), 'XNU mismatch')
    lab.validate_board((p/'arch/arm64/boot/dts/qemu-virt/soc.dtsi').read_text())
    src = p/'arch/arm64/boot/src/run.c'
    src.write_text(lab.patch_loader(src.read_text()))
    nic = p/'drivers/board/virtio_net.c'
    nic.write_text(adapt(nic.read_text()))
    lab.run('arch/arm64/boot/build.sh', cwd=p)
    lab.run('tools/qemu-root.sh', work/'root.img', cwd=p)
    lab.fetch(work/'sdks','theos/sdks',lab.SDK,'iPhoneOS16.5.sdk')
    print('Building XNU for isolated PCI test', flush=True)
    out = work/'compile.log'
    with out.open('wb') as f:
        built = subprocess.run(['kernel/build.sh','-j3'], cwd=p, timeout=1800, stdout=f,
                               stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL)
    if built.returncode:
        for file in [work/'deps/exporthdrs.log', out]:
            if file.is_file():
                content = file.read_text(errors='replace')
                issues = [l for l in content.splitlines() if re.search(r'error:|not found|No such|\*\*\*', l)]
                print(ascii('\n'.join(issues[:8])[-2200:]), ascii(content[-2200:]))
        return 1
    kernel = work/'xnu/BUILD/obj/mach.development.bcm2837'
    print(lab.kernel_info(kernel), flush=True)
    serial = work/'console.log'
    rc = subprocess.run(['tools/qemu-kernel.sh','--cpus','1','--no-devices','--qemu',PCI,
                         '--boot-args','rd=md0 virtio_net=1 a1net_test=1','--ramdisk',str(work/'root.img'),
                         '--until','a shell on the console','--type',TYPED,'--after','1','--seconds','105',
                         '--then','python3 -I -B /netlab/run.py client','--log',str(serial),str(kernel)],
                        cwd=p,stdin=subprocess.DEVNULL,timeout=290).returncode
    log = serial.read_text(errors='replace') if serial.exists() else ''
    reply = Path('/tmp/netlab-reply')
    results = verdict(log, rc, reply.read_bytes() if reply.is_file() else b'')
    for line in log.splitlines():
        if re.search(r'a1pci:|net: |ifconfig|inet 10|serve|Darwin Kernel Version|a shell on the console|A1LAB', line):
            print(ascii(line[:200]))
    if not results['test_passed']:
        print(ascii(log[-3400:]))
    print(json.dumps(results, indent=2))
    if not results['test_passed']:
        return 1
    print('Embedded 2 GiB window with PCI network and timed reset', flush=True)
    return embedded(p, work, kernel)


def main():
    lab.require(HERE == Path('/netlab') and Path('/.dockerenv').exists(), 'Disposable netlab container only')
    if sys.argv[1:] == ['client'] and os.geteuid() == 65534:
        data = local_client(18080)
        lab.require(data is not None, 'No reply from the guest over the isolated PCI network')
        with Path('/tmp/netlab-reply').open('xb') as out:
            out.write(data)
        return 0
    lab.require(sys.argv[1:] == ['run'] and os.geteuid() == 0, 'Use the isolated workflow')
    os.environ['DEBIAN_FRONTEND']='noninteractive'
    lab.run('apt-get','-o','Acquire::Retries=3','install','--no-install-recommends','-y','-qq',*lab.DEPS,'libslirp0')
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)
    with tempfile.TemporaryDirectory(dir='/tmp',prefix='xnupci-') as temp:
        return build(Path(temp))


if __name__ == '__main__':
    sys.exit(main())
