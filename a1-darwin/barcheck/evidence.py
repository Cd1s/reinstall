"""Verify the fresh XNU sample and both EFI snapshots from the saved disk record."""
import re
import struct


def bar_result(raw):
    if len(raw) != 65536 or raw[64] not in (1, 2):
        raise ValueError('Missing BAR test record')
    a, b = struct.unpack_from('<II', raw, 68)
    if not (0 < a <= 8192 and 80+a+b <= len(raw)):
        raise ValueError('Invalid BAR record lengths')
    loader = raw[80:80+a].replace(b'\r', b'').decode(errors='replace')
    kernel = raw[80+a:80+a+b].replace(b'\r', b'').decode(errors='replace')
    timer = '--- loader_return_after expired ---'
    early = kernel.split('--- kernel message buffer ---')[0]
    live = early.split(timer)[0]
    cfg = 'mcfg found layout desc opens cmd same'.split()
    keys = 'before active end after sample queues state bank features selected size enabled notify'.split()

    def row(body, stage, names):
        prefix = 'A1BAR ' + stage + ' '
        pattern = prefix + ' '.join(k + r'=([0-9]{1,10})' for k in names) + r'(?=\n|$)'
        match = re.search(pattern, body)
        if not match or body.count(prefix) != 1:
            return {}
        return dict(zip(names, map(int, match.groups())))

    pre = row(loader, 'PRE', cfg)
    post = row(loader, 'POST', cfg)
    x = row(live, 'XNU', keys)
    skip = re.search(r'A1BAR SKIP ([a-z-]{1,32})\n', live)
    wd = loader.count('A1RO watchdog=1\n') == 1
    order = (raw[64] == 2 and wd and early.count(timer) == 1 and
             0 <= loader.find('A1BAR PRE ') < loader.find('jumping to ') <
             loader.find('kernel returned: log at ') < loader.find('A1BAR POST ') and
             0 <= live.find('A1BAR XNU ') < live.find('user space: /sbin/launchd, pid 1,') <
             live.find('a shell on the console:') and
             0 <= live.find('Darwin Kernel Version 12377.121.6') < live.find('a shell on the console:'))
    idle = bool(pre and pre == post and pre['cmd'] in (0, 1024) and pre['opens'] == 0 and
                all(pre[k] == 1 for k in ('mcfg', 'found', 'layout', 'desc', 'same')))
    memory = bool(x and x['before'] in (0, 1024) and
                  x['active'] == x['end'] == x['before'] | 2)
    restored = bool(idle and x and x['before'] == x['after'] == pre['cmd'])
    sampled = bool(memory and x['sample'] == 1 and 2 <= x['queues'] < 65535 and x['state'] == 0 and
                   x['bank'] in (0, 1) and 0 < x['features'] < 0xffffffff and
                   x['selected'] < x['queues'] and 0 < x['size'] <= 32768 and x['enabled'] == 0 and
                   x['notify'] < 1024)
    panic = bool(re.search(r'panic\(|kernel panic|early kernel exception|the kernel hung', loader+'\n'+kernel, re.I))
    return dict(efi_before=pre, xnu=x, efi_after=post, watchdog_accepted=wd,
                skip_reason=skip[1] if skip else None, ordered=order, efi_idle_match=idle,
                memory_only_observed=memory, command_restored=restored, stable_bar_sample=sampled,
                bar_test_passed=bool(order and restored and sampled and not panic and 'A1BAR SKIP ' not in live),
                network_traffic_tested=False)
