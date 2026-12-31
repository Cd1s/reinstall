# Executed only on the host in prepare, check and the confirmed one-shot launch.
PCI_TRIAL = P('/var/lib/a1-pci-once')


def bar_preflight():
    pci_preflight()
    old = inspect_trial(PCI_TRIAL, bootid())
    require(old['cleanup_done'] and old['xnu_shell_and_timed_return_in_order'] and
            old['efi_el'] == 1 and old['timer_hz'] == 25000000 and old['cpu_part'] == '0xd0c'
            and old['user_cpus'] == 1 and old['page_bytes'] == 16384 and old['ram_root_requested']
            and old['apfs_root_seen'], 'Previous PCI observer did not complete on the A1 profile')
    previous = json.loads(read(PCI_TRIAL/'report.json', 8192))
    snapshot = pci_result(read(PCI_TRIAL/'receipt.bin', 65536))
    require(previous.get('pci_observation') == snapshot and snapshot['pci_observation_passed']
            and snapshot['bar_read_status'] == 'memory_disabled' and snapshot['firmware_watchdog_accepted']
            and snapshot['efi_before']['opens'] == 0 and snapshot['efi_before']['cmd'] == 0,
            'Need a verified prior observation with no driver open and memory and bus master off')
    require(not any(os.path.lexists(p) for p in (ESP/'EFI/A1PCIRO',
            P('/etc/systemd/system/a1-pci-once.service'), LINK.parent/'a1-pci-once.service')),
            'Earlier PCI observer not cleaned up')
