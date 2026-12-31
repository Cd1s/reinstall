#!/usr/bin/env python3
"""Read-only summary of a completed trial.py boot and Linux's PCI transports.

Reads the saved EFI receipt, not the QEMU console. No raw log lines, absolute
PCI addresses, host identifiers, boot IDs or device serial numbers are emitted.
"""
import json
import re
import struct
import sys
from pathlib import Path


TRIAL = Path('/var/lib/a1-darwin-once')
PCI = Path('/sys/bus/pci/devices')
VIRTIO = {0x1041: 'net', 0x1048: 'scsi'}
CAPS = {1: 'common', 2: 'notify', 3: 'isr', 4: 'device'}


def read(path, limit):
    with path.open('rb', buffering=0) as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError('oversized input')
    return data


def field(pattern, data):
    m = re.search(pattern, data)
    return int(m[1]) if m else None


def inspect_trial(folder, current_boot):
    state = json.loads(read(folder / 'state.json', 8192))
    report = json.loads(read(folder / 'report.json', 8192))
    raw = read(folder / 'receipt.bin', 65536)
    if len(raw) != 65536 or raw[64] != 2:
        raise ValueError('missing final EFI record')
    for key in ('tag', 'digest'):
        if not re.fullmatch('[0-9a-f]{64}', state[key]):
            raise ValueError('invalid digest')
    if raw[:64] != state['tag'].encode() or state['digest'] != report['efi_sha256']:
        raise ValueError('mixed builds')
    a, b = struct.unpack_from('<II', raw, 68)
    if not (0 < a <= 8192 and b > 0 and 80+a+b <= len(raw)):
        raise ValueError('invalid lengths')
    if (a, b) != (report['loader_bytes'], report['kernel_bytes']):
        raise ValueError('mismatched sizes')
    if read(folder / 'kernel.log', 65536) != raw[80:80+a+b]:
        raise ValueError('mismatched saved log')
    loader = raw[80:80+a].decode(errors='replace').replace('\r', '')
    kernel = raw[80+a:80+a+b].decode(errors='replace').replace('\r', '')
    darwin = re.search(r'\bDarwin Kernel Version (12377\.121\.6)\b', kernel)
    pid = kernel.find('user space: /sbin/launchd, pid 1,')
    shell = kernel.find('a shell on the console:')
    timer = kernel.find('--- loader_return_after expired ---')
    jump = loader.find('jumping to ')
    back = loader.find('kernel returned: log at ')
    panic = bool(re.search(r'panic\(|kernel panic|early kernel exception|the kernel hung',
                           loader + '\n' + kernel, re.I))
    changed = bool(state.get('boot') and current_boot and current_boot != state['boot'])
    # The loader and kernel have different buffers. PID 1 prints its own
    # banner, then kern.version, then the shell prompt. Early console output
    # may already contain the version. XNU appends its message buffer at
    # return, so a version found only in that later replay cannot qualify.
    checks = {
        'boot_changed': changed,
        'report_returned': report.get('status') == 'returned' and report.get('phase') == 'returned',
        'loader_jump_then_return': 0 <= jump < back,
        'pid1_then_shell_then_timer': 0 <= pid < shell < timer,
        'version_before_shell': darwin is not None and darwin.start() < shell,
        'no_panic': report.get('panic') is False and not panic,
    }
    for name in ('timer_marker', 'return_marker', 'darwin_marker', 'pid1_marker', 'shell_marker'):
        checks[name] = report.get(name) is True
    failed = [key for key, ok in checks.items() if not ok]
    midr = re.search(r'\bMIDR=(?:0x)?([0-9a-fA-F]{1,16})\b', loader)
    profile = re.search(r'A1LAB EL=([1-3]) FREQ=(\d{1,10})\b', loader)
    return {
        'receipt_matches_files': True,
        'boot_changed': changed,
        'xnu_shell_and_timed_return_in_order': not failed,
        'failed_trial_checks': failed,
        'efi_digest_prefix': state['digest'][:12],
        'cleanup_done': report.get('cleanup') == 'done',
        'efi_el': int(profile[1]) if profile else None,
        'timer_hz': int(profile[2]) if profile else None,
        'cpu_part': hex((int(midr[1], 16) >> 4) & 0xfff) if midr else None,
        'xnu_version': darwin[1] if darwin else None,
        'timer_ppi': field(r'virtual timer on PPI (\d{1,3})\b', kernel),
        'user_cpus': field(r'\bprocessors[ \t]+(\d{1,4})\b', kernel),
        'user_ram_mb': field(r'\bmemory[ \t]+(\d{1,8}) MB\b', kernel),
        'page_bytes': field(r'\bpage size (\d{1,6})\b', kernel),
        'ram_root_requested': bool(re.search(r'\brd=md0\b', loader)),
        'apfs_root_seen': 'apfs: volume 0 "Root"' in kernel,
        'panic_marker': panic,
        'macos_desktop': False,
    }


def bar_sizes(resource):
    sizes = {}
    for i, row in enumerate(resource.splitlines()[:6]):
        start, end, flags = (int(v, 16) for v in row.split())
        if 0 < start <= end and flags & 0x200:  # IORESOURCE_MEM
            sizes[i] = end - start + 1
    return sizes


def decode_pci(cfg, device, sizes):
    """PCI conventional capabilities, VirtIO 1.2 section 4.1.4. No BAR access."""
    if len(cfg) < 64 or struct.unpack_from('<HH', cfg) != (0x1af4, device):
        raise ValueError('bad PCI header')
    if (cfg[14] & 0x7f) != 0 or not cfg[6] & 0x10:
        raise ValueError('not a capability-bearing endpoint')
    n = min(len(cfg), 256)
    p = cfg[0x34]
    seen = set()
    regions = []
    msix = None
    while p:
        if p in seen or p < 0x40 or p & 3 or p + 4 > n:
            raise ValueError('invalid capability pointer')
        seen.add(p)
        kind, nxt, length, key = cfg[p:p+4]
        if kind == 0x11:
            msix = (struct.unpack_from('<H', cfg, p+2)[0] & 0x7ff) + 1
        if kind == 9 and key in CAPS:
            if length < (20 if key == 2 else 16) or p + length > n:
                raise ValueError('short VirtIO capability')
            bar = cfg[p+4]
            offset, size = struct.unpack_from('<II', cfg, p+8)
            if bar > 5 or size == 0:
                raise ValueError('bad BAR reference')
            # Several BARs may implement the same capability. Only describe
            # memory regions bounded by the Linux resource table.
            if bar in sizes:
                if offset + size > sizes[bar]:
                    raise ValueError('capability extends past BAR')
                region = [CAPS[key], bar, offset, size]
                if key == 2:
                    region.append(struct.unpack_from('<I', cfg, p+16)[0])
                regions.append(region)
        p = nxt
    return {'msix_vectors': msix, 'regions': regions,
            'four_region_types_seen': set(CAPS.values()) == {r[0] for r in regions}}


def compare_netlab(bdf, cfg, resource, entry):
    """Compare Linux's current config with the polling lab. No address output."""
    row = resource.splitlines()[4:5]
    if not row or len(cfg) < 64:
        raise ValueError('missing BAR4 information')
    start, end, flags = (int(x, 16) for x in row[0].split())
    low, high = struct.unpack_from('<II', cfg, 0x20)
    address = (high << 32) | (low & ~15)
    expected = sorted([['common', 4, 0, 4096], ['isr', 4, 4096, 4096],
                       ['device', 4, 8192, 4096], ['notify', 4, 12288, 4096, 4]])
    checks = {
        'target_slot': bdf == '0000:00:06.0',
        'bar4_64bit_mem': (low & 7) == 4 and bool(flags & 0x200),
        'bar4_16k_aligned': start > 0 and start % 16384 == 0,
        'bar4_exactly_16k': end - start + 1 == 16384,
        'pci_and_linux_address_equal': address == start and start > 0,
        'within_lab_aperture': (0x10000000 <= address < 0x3eff0000 or
                                0x8000000000 <= address < 0x10000000000),
        'regions_and_vectors': sorted(entry['regions']) == expected and entry['msix_vectors'] == 6,
    }
    return {'linux_layout_matches': all(checks.values()), 'checks': checks}


def linux_virtio(root):
    found = {}
    for node in sorted(root.iterdir()):
        if not re.fullmatch(r'[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]', node.name):
            continue
        try:
            if int(read(node / 'vendor', 32), 16) != 0x1af4:
                continue
            device = int(read(node / 'device', 32), 16)
        except (OSError, ValueError):
            continue
        if device not in VIRTIO:
            continue
        entry = found[node.name] = {'type': VIRTIO[device], 'id': hex(device)}
        try:
            resource = read(node / 'resource', 8192)
            sizes = bar_sizes(resource)
            with (node / 'config').open('rb', buffering=0) as f:
                cfg = f.read(256)
            entry.update(decode_pci(cfg, device, sizes))
            if device == 0x1041:
                entry['netlab'] = compare_netlab(node.name, cfg, resource, entry)
                entry['netlab']['iommu_group_link_seen'] = (node / 'iommu_group').is_symlink()
        except (OSError, ValueError, struct.error):
            entry['layout'] = 'unavailable'
    return found


def main():
    try:
        boot = read(Path('/proc/sys/kernel/random/boot_id'), 80).decode().strip()
        result = {'trial': inspect_trial(TRIAL, boot)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, struct.error):
        print('Cannot verify the saved trial files. Run as root after collection. Do not reboot again.',
              file=sys.stderr)
        return 1
    try:
        result['linux_pci'] = linux_virtio(PCI)
    except OSError:
        result['linux_pci'] = None
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
