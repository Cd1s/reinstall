/* No net stack attachment or driver negotiation. The only write target
 * is the 16-bit PCI Command at ECAM + 4. Keep adjacent W1C Status untouched.
 * The receive/transmit path, ISR and device-specific registers are unused. */
extern void loader_log_line(const char *);
#define BAR_R16(a,n) (*(const volatile uint16_t *)((a)+(n)))
#define BAR_R32(a,n) (*(const volatile uint32_t *)((a)+(n)))
#define BAR_R8(a,n)  (*(const volatile uint8_t *)((a)+(n)))
#ifndef BAR_CMD_WRITE
#define BAR_CMD_WRITE(base,value) (*(volatile uint16_t *)((base)+4)=(uint16_t)(value))
#endif

void
hakios_virtio_net_init(void)
{
    uint32_t page=0, permit=0;
    if (!PE_parse_boot_argn("a1ropage",&page,sizeof(page)) || !page ||
        !PE_parse_boot_argn("a1romem",&permit,sizeof(permit)) ||
        (permit!=1 && permit!=1025)) {
        loader_log_line("A1BAR SKIP no-permit\n");
        return;
    }
    vm_offset_t ecam=ml_io_map(0x4010030000ULL,16384);
    if (!ecam) {
        loader_log_line("A1BAR SKIP no-ecam\n");
        return;
    }
    uint32_t words[64];
    for (unsigned i=0; i<64; i++) words[i]=BAR_R32(ecam,i*4);
    const uint8_t *cfg=(const uint8_t *)words;
    uint64_t bar=bar_idle_address(cfg);
    unsigned before=(unsigned)ro_le(cfg+4,2);
    if (!bar || bar!=((uint64_t)page<<14) || before+1!=permit) {
        loader_log_line("A1BAR SKIP different-config\n");
        return;
    }

    /* Establish the virtual mapping before opening the decoder. Do not log,
     * allocate, sleep or return between enabling and restoring it. */
    vm_offset_t va=ml_io_map(bar,16384);
    if (!va || BAR_R32(ecam,0)!=words[0] || BAR_R32(ecam,32)!=words[8] ||
        BAR_R32(ecam,36)!=words[9] || BAR_R16(ecam,4)!=before) {
        loader_log_line("A1BAR SKIP mapping-or-config-changed\n");
        return;
    }
    unsigned active, end, after, sample=0, queues=0, state=255, bank=0, features=0;
    unsigned selected=0, size=0, enabled=0, notify=0;
    const unsigned requested=before|2u;
    __builtin_arm_dsb(0xf);
    BAR_CMD_WRITE(ecam,requested);
    __builtin_arm_dsb(0xf);
    active=BAR_R16(ecam,4);
    __builtin_arm_dsb(0xf);
    if (active==requested) {
        state=BAR_R8(va,20);
        if (state==0) {
            queues=BAR_R16(va,18);
            bank=BAR_R32(va,0);
            features=BAR_R32(va,4);
            selected=BAR_R16(va,22);
            size=BAR_R16(va,24);
            enabled=BAR_R16(va,28);
            notify=BAR_R16(va,30);
            __builtin_arm_dsb(0xf);
            sample=(BAR_R8(va,20)==state && BAR_R16(va,18)==queues &&
                    BAR_R32(va,0)==bank && BAR_R32(va,4)==features &&
                    BAR_R16(va,22)==selected && BAR_R16(va,24)==size &&
                    BAR_R16(va,28)==enabled && BAR_R16(va,30)==notify);
        }
    }
    __builtin_arm_dsb(0xf);
    end=BAR_R16(ecam,4);
    /* Never write back a foreign value, a changed endpoint or a DMA bit. */
    if (end==requested && BAR_R32(ecam,0)==words[0] &&
        BAR_R32(ecam,32)==words[8] && BAR_R32(ecam,36)==words[9]) {
        BAR_CMD_WRITE(ecam,before);
        __builtin_arm_dsb(0xf);
    }
    after=BAR_R16(ecam,4);
    __builtin_arm_dsb(0xf);
    char line[256];
    snprintf(line,sizeof(line),"A1BAR XNU before=%u active=%u end=%u after=%u sample=%u queues=%u state=%u bank=%u features=%u selected=%u size=%u enabled=%u notify=%u\n",
             before,active,end,after,sample,queues,state,bank,features,selected,size,enabled,notify);
    loader_log_line(line);
}

void hakios_virtio_net_quiesce(void) { /* No DMA or IRQ was configured. */ }
