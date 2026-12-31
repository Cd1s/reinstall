"""Read only the two firmware snapshots and one live XNU observation."""
import re
import struct


def pci_result(raw):
    if len(raw) != 65536 or raw[64] not in (1, 2):
        raise ValueError('Missing PCI observation record')
    a, b = struct.unpack_from('<II', raw, 68)
    if not (0 < a <= 8192 and 80+a+b <= len(raw)):
        raise ValueError('Invalid observation lengths')
    loader = raw[80:80+a].replace(b'\r', b'').decode(errors='replace')
    kernel = raw[80+a:80+a+b].replace(b'\r', b'').decode(errors='replace')
    timer = '--- loader_return_after expired ---'
    live = kernel.split('--- kernel message buffer ---')[0].split(timer)[0]
    sample = 'cmd sample queues state'.split()
    fields = 'mcfg found layout desc opens'.split() + sample + ['same']

    def observation(text, stage, names):
        pattern = 'A1RO ' + stage + ''.join(' ' + k + r'=([0-9]{1,5})' for k in names) + r'(?=\n|$)'
        rows = re.findall(pattern, text)
        return dict(zip(names, map(int, rows[0]))) if len(rows) == 1 else {}

    pre = observation(loader, 'PRE', fields)
    post = observation(loader, 'POST', fields)
    xnu = observation(live, 'XNU', sample)
    owner = pre.get('opens', 8)
    order = (raw[64] == 2 and
             0 <= loader.find('A1RO PRE ') < loader.find('jumping to ') <
             loader.find('kernel returned: log at ') < loader.find('A1RO POST ') and
             timer in kernel and 'user space: /sbin/launchd, pid 1,' in live and
             'a shell on the console:' in live and 'Darwin Kernel Version 12377.121.6' in live)
    stable = bool(order and pre and pre == post and pre['found'] == pre['layout'] ==
                  pre['mcfg'] == pre['same'] == 1 and pre['cmd'] in (0, 2, 4, 6))
    config = bool(stable and xnu and xnu['cmd'] == pre['cmd'])
    sampled = bool(config and pre['desc'] == 1 and pre['cmd'] & 2 and
                   pre['sample'] == 1 and 2 <= pre['queues'] < 65535 and
                   0 <= pre['state'] < 255 and all(pre[k] == xnu[k] for k in sample))
    # With PCI_COMMAND_MEMORY clear an MMIO read is not permitted. Require
    # the precise 'no read' result in all three snapshots in that case.
    disabled = bool(config and pre['desc'] == 1 and not (pre['cmd'] & 2) and
                    all(xnu[k] == pre[k] == 0 for k in ('sample', 'queues', 'state')))
    no_panic = not re.search(r'panic\(|kernel panic|early kernel exception|the kernel hung',
                             loader + '\n' + kernel, re.I)
    observed = (owner < 8 and no_panic and (sampled or disabled))
    why = 'consistent' if sampled else ('memory_disabled' if disabled else 'unverified')
    return dict(efi_before=pre, xnu=xnu, efi_after=post, firmware_open_info_known=owner < 8,
                firmware_driver_open=bool(owner & 1) if owner < 8 else None,
                firmware_child_open=bool(owner & 2) if owner < 8 else None,
                firmware_exclusive_open=bool(owner & 4) if owner < 8 else None,
                efi_snapshot_matches=stable, xnu_config_matches=config, xnu_bar_read_matches=sampled,
                bar_read_status=why, pci_observation_passed=observed,
                firmware_watchdog_accepted='A1RO watchdog=1\n' in loader,
                network_traffic_tested=False)
