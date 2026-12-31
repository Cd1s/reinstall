/* 00:06.0, modern VirtIO network. All input is a copy in RAM. */
static uint64_t ro_le(const uint8_t *p, unsigned n)
{
    uint64_t v = 0;
    for (unsigned i = 0; i < n; i++) v |= (uint64_t)p[i] << (i * 8);
    return v;
}

static uint64_t ro_layout(const uint8_t *cfg)
{
    static const uint32_t offsets[] = {0, 0, 12288, 4096, 8192};
    uint64_t seen = 0;
    unsigned mask = 0, vectors = 0;
    if (ro_le(cfg, 4) != 0x10411af4 || !(cfg[6] & 16) ||
        (cfg[14] & 127) || cfg[11] != 2 || cfg[10] != 0) return 0;
    for (unsigned p = cfg[52]; p; p = cfg[p+1]) {
        if (p < 64 || (p & 3) || p > 252 || (seen & (1ULL << (p / 4)))) return 0;
        seen |= 1ULL << (p / 4);
        if (cfg[p] == 0x11) {
            if (vectors || p > 244) return 0;
            vectors = (ro_le(cfg + p + 2, 2) & 2047) + 1;
        }
        unsigned type = cfg[p+3];
        if (cfg[p] != 9 || type < 1 || type > 4) continue;
        unsigned len = cfg[p+2];
        if (len < (type == 2 ? 20u : 16u) || p + len > 256 ||
            cfg[p+4] != 4 || (mask & (1u << type)) ||
            ro_le(cfg+p+8,4) != offsets[type] || ro_le(cfg+p+12,4) != 4096 ||
            (type == 2 && ro_le(cfg+p+16,4) != 4)) return 0;
        mask |= 1u << type;
    }
    uint64_t bar = ro_le(cfg+32,8);
    if (vectors != 6 || mask != 30 || (bar & 7) != 4) return 0;
    bar &= ~15ULL;
    if ((bar & 16383) || !((bar >= 0x10000000 && bar < 0x3eff0000) ||
                            (bar >= 0x8000000000ULL && bar < 0x10000000000ULL))) return 0;
    return bar;
}
