/* Read-only EFI gate. Do not touch the device registers, bind, disconnect,
 * or change PCI attributes in firmware. Only pass a permit after checking
 * the backing BAR, the open records, the ECAM table and the watchdog. */
static unsigned bar_watchdog;
static void ro_snapshot(int after)
{
    unsigned mcfg = ro_mcfg(), matches = 0, desc = 0, owners = 8, cmd = 65535;
    uint64_t n = 0, bar = 0;
    efi_handle *handles = NULL, target = NULL;
    ro_pci *io = NULL;
    if (!BS->locate_handle_buffer(ByProtocol,&ro_protocol,NULL,&n,&handles)) {
        if (handles && n<=512) for (uint64_t i=0; i<n; i++) {
            ro_pci *dev = NULL;
            uint64_t seg=0, bus=0, slot=0, fn=0;
            if (BS->handle_protocol(handles[i],&ro_protocol,(void **)&dev) ||
                !dev || !dev->location || dev->location(dev,&seg,&bus,&slot,&fn) ||
                seg || bus || slot!=6 || fn) continue;
            target = handles[i];
            io = dev;
            matches++;
        }
        if (handles) BS->free_pool(handles);
    }
    if (matches==1 && io && io->cfg_read) {
        uint32_t words[64]={0};
        const uint8_t *cfg=(const uint8_t *)words;
        owners=ro_owners(target);
        if (!io->cfg_read(io,2,0,64,words)) {
            cmd=(unsigned)ro_le(cfg+4,2);
            bar=bar_idle_address(cfg);
            if (bar) desc=ro_bar_descriptor(io,bar);
        }
    }
    unsigned ok=(mcfg && bar && desc && owners==0 && bar_watchdog);
    if (!after) {
        ro_page=ok ? (unsigned)(bar >> 14) : 0;
        /* Zero means no permission, even if the original PCI command was 0. */
        ro_mem=ok ? cmd+1 : 0;
    }
    unsigned same=ok && ro_page==(bar>>14) && ro_mem==cmd+1;
    print("A1BAR %s mcfg=%u found=%u layout=%u desc=%u opens=%u cmd=%u same=%u\n",
          after ? "POST" : "PRE",mcfg,matches,(unsigned)(bar!=0),desc,owners,cmd,same);
}
