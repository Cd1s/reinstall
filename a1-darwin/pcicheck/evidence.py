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
    return dict(efi_before=pre, xnu=xnu, efi_after=post, firmware_open_info_known=owner < 8,
                firmware_driver_open=bool(owner & 1) if owner < 8 else None,
                firmware_child_open=bool(owner & 2) if owner < 8 else None,
                firmware_exclusive_open=bool(owner & 4) if owner < 8 else None,
                efi_snapshot_matches=stable, xnu_config_matches=config, xnu_bar_read_matches=sampled,
                network_traffic_tested=False)
