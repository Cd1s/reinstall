# Additional host preflight for the PCI observation image only.
def pci_preflight():
    old = inspect_trial(TRIAL, bootid())
    require(old['cleanup_done'] and old['xnu_shell_and_timed_return_in_order']
            and old['efi_el'] == 1 and old['timer_hz'] == 25000000 and old['cpu_part'] == '0xd0c'
            and old['user_cpus'] == 1 and old['page_bytes'] == 16384
            and old['ram_root_requested'] and old['apfs_root_seen'], 'Previous XNU boot not verified')
    target = linux_virtio(PCI).get('0000:00:06.0', {})
    require(target.get('netlab', {}).get('linux_layout_matches') is True, 'Linux NIC layout mismatch')
    cfg = read(P('/sys/firmware/acpi/tables/MCFG'), 4096)
    require(len(cfg) == 60 and cfg[:4] == b'MCFG' and num(cfg, 4) == 60 and sum(cfg) % 256 == 0
            and struct.unpack_from('<QHBB', cfg, 44) == (0x4010000000, 0, 0, 255),
            'Unexpected PCI ECAM mapping')
    require(not any(os.path.lexists(p) for p in (ESP/'EFI/A1DARWIN',
            P('/etc/systemd/system/a1-darwin-once.service'),
            LINK.parent/'a1-darwin-once.service')), 'Earlier trial not cleaned up')
    require(shutil.which('docker') and run('docker','context','show') == 'default' and
            run('docker','context','inspect','--format','{{.Endpoints.docker.Host}}','default')
            in ('unix:///var/run/docker.sock','unix:///run/docker.sock'), 'Local Docker required')
    run('docker', 'info', '--format', '{{.ServerVersion}}')
