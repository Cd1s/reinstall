/* Replace the entire MMIO NIC implementation in this test build. Only
 * read configuration and two read-only observations of common config.
 * No ISR read (it clears interrupts), select, reset, queue, or DMA. */
extern void loader_log_line(const char *);

void
hakios_virtio_net_init(void)
{
    uint32_t page = 0, allow = 0;
    uint32_t words[64];
    const uint8_t *cfg = (const uint8_t *)words;
    if (!PE_parse_boot_argn("a1ropage", &page, sizeof(page)) || !page) {
        loader_log_line("A1RO XNU skipped\n");
        return;
    }
    vm_offset_t ecam = ml_io_map(0x4010030000ULL, 16384);
    if (!ecam) {
        loader_log_line("A1RO XNU no-ecam\n");
        return;
    }
    for (unsigned i = 0; i < 64; i++)
        words[i] = *(const volatile uint32_t *)(ecam + i * 4);
    uint64_t bar = ro_layout(cfg);
    if (!bar || bar != ((uint64_t)page << 14)) {
        loader_log_line("A1RO XNU mismatch\n");
        return;
    }
    unsigned sample = 0, queues = 0, state = 0;
    if ((cfg[4] & 2) && PE_parse_boot_argn("a1romem", &allow, sizeof(allow)) && allow == 1) {
        vm_offset_t va = ml_io_map(bar, 16384);
        if (va) {
            queues = *(const volatile uint16_t *)(va + 18);
            state = *(const volatile uint8_t *)(va + 20);
            sample = 1;
        }
    }
    char line[112];
    snprintf(line, sizeof(line), "A1RO XNU cmd=%u sample=%u queues=%u state=%u\n",
             (unsigned)(cfg[4] & 6), sample, queues, state);
    loader_log_line(line);
}

void
hakios_virtio_net_quiesce(void)
{
    /* Nothing was enabled. */
}
