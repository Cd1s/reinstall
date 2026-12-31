/* Shared by firmware and kernel, on a copy of the endpoint configuration.
 * Require the exact modern network layout and an idle command register.
 * Only the optional INTx Disable bit may already be set. */
static uint64_t
bar_idle_address(const uint8_t *cfg)
{
    uint64_t address = ro_layout(cfg);
    if (!address || (ro_le(cfg+4,2) & ~0x400ULL) || (cfg[14] & 128)) return 0;
    /* ro_layout has already checked the linked list for cycles and bounds. */
    for (unsigned p=cfg[52]; p; p=cfg[p+1]) {
        if ((cfg[p] == 0x11 && (cfg[p+3] & 0x80)) ||
            (cfg[p] == 0x05 && (cfg[p+2] & 1))) return 0;
    }
    return address;
}
