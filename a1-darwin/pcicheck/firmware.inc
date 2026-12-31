/* Minimal, AArch64 EFI_PCI_IO_PROTOCOL through GetBarAttributes.
 * No request for exclusive access, no DisconnectController, no writes. */
typedef struct ro_pci ro_pci;
struct ro_pci {
    void *poll_mem, *poll_io;
    efi_status (EFIAPI *mem_read)(ro_pci *, unsigned, uint8_t, uint64_t, uint64_t, void *);
    void *mem_write, *io_read, *io_write;
    efi_status (EFIAPI *cfg_read)(ro_pci *, unsigned, uint32_t, uint64_t, void *);
    void *cfg_write, *copy, *map, *unmap, *alloc, *release, *flush;
    efi_status (EFIAPI *location)(ro_pci *, uint64_t *, uint64_t *, uint64_t *, uint64_t *);
    void *attributes;
    efi_status (EFIAPI *get_bar)(ro_pci *, uint8_t, uint64_t *, void **);
};
_Static_assert(offsetof(ro_pci, location) == 112 && offsetof(ro_pci, get_bar) == 128, "EFI PCI I/O ABI");
typedef struct { efi_handle agent, controller; uint32_t attributes, count; } ro_open;
typedef efi_status (EFIAPI *ro_open_info)(efi_handle, const efi_guid *, ro_open **, uint64_t *);
static const efi_guid ro_protocol = {0x4cf5b200,0x68b8,0x4ca5,{0x9e,0xec,0xb2,0x3e,0x3f,0x50,2,0x9a}};
static unsigned ro_page, ro_mem;

static int ro_checksum(const uint8_t *t, unsigned n)
{
    unsigned char sum = 0;
    for (unsigned i = 0; i < n; i++) sum += t[i];
    return sum == 0;
}

/* The EFI firmware provides these tables. Only accept the previously
 * measured single-segment allocation, with ACPI 2.0+ and valid checksums. */
static const uint8_t *ro_table(uint64_t addr)
{
    if (addr < 0x40000000ULL || addr > 0x640000000ULL - 36) return NULL;
    return (const uint8_t *)(uintptr_t)addr;
}

static int ro_mcfg(void)
{
    static const efi_guid acpi = {0x8868e871,0xe4f1,0x11d3,{0xbc,0x22,0,0x80,0xc7,0x3c,0x88,0x81}};
    if (!ST->tables || ST->nr_tables > 512) return 0;
    const uint8_t *r = NULL;
    for (uint64_t i=0; i<ST->nr_tables; i++)
        if (!memcmp(&ST->tables[i].guid,&acpi,sizeof(acpi)))
            r = ro_table((uintptr_t)ST->tables[i].table);
    if (!r || memcmp(r,"RSD PTR ",8) || r[15] < 2 || ro_le(r+20,4) != 36 ||
        !ro_checksum(r,20) || !ro_checksum(r,36)) return 0;
    const uint8_t *x = ro_table(ro_le(r+24,8));
    if (!x || memcmp(x,"XSDT",4)) return 0;
    unsigned n = (unsigned)ro_le(x+4,4);
    if (n < 44 || n > 8192 || ((n-36) & 7) || (uintptr_t)x+n > 0x640000000ULL ||
        !ro_checksum(x,n)) return 0;
    unsigned found = 0;
    for (unsigned off=36; off<n; off+=8) {
        const uint8_t *m = ro_table(ro_le(x+off,8));
        if (!m || memcmp(m,"MCFG",4)) continue;
        if (++found != 1 || (uintptr_t)m+60 > 0x640000000ULL || ro_le(m+4,4)!=60 ||
            !ro_checksum(m,60) || ro_le(m+44,8)!=0x4010000000ULL ||
            ro_le(m+52,2)!=0 || m[54]!=0 || m[55]!=255) return 0;
    }
    return found == 1;
}

/* Return a bit mask for driver, child and exclusive opens. 8 means unknown. */
static unsigned ro_owners(efi_handle h)
{
    ro_open_info fn = (ro_open_info)BS->open_protocol_information;
    ro_open *list = NULL;
    uint64_t n = 0;
    if (!fn || fn(h,&ro_protocol,&list,&n) != 0) return 8;
    unsigned out = 0;
    if ((n && !list) || n > 512) out = 8;
    else for (uint64_t i=0; i<n; i++) {
        unsigned a = list[i].attributes;
        if (a & 16) out |= 1;
        if (a & 8) out |= 2;
        if (a & 32) out |= 4;
    }
    if (list) BS->free_pool(list);
    return out;
}

static int ro_bar_descriptor(ro_pci *io, uint64_t bar)
{
    void *descriptor = NULL;
    if (!io->get_bar || io->get_bar(io,4,NULL,&descriptor) != 0 || !descriptor) return 0;
    const uint8_t *r = descriptor;
    int ok = r[0]==0x8a && ro_le(r+1,2)==43 && r[3]==0 && ro_le(r+6,8)==64 &&
             ro_le(r+14,8)==bar && ro_le(r+30,8)==0 && ro_le(r+38,8)==16384;
    BS->free_pool(descriptor);
    return ok;
}

static void ro_snapshot(int after)
{
    unsigned mcfg = ro_mcfg(), matches = 0, layout = 0, desc = 0, owners = 8;
    unsigned cmd = 0, sample = 0, page = 0;
    uint16_t queues = 0;
    uint8_t state = 0;
    uint64_t n = 0;
    efi_handle *handles = NULL, target = NULL;
    ro_pci *io = NULL;
    if (BS->locate_handle_buffer(ByProtocol,&ro_protocol,NULL,&n,&handles) == 0) {
        if (handles && n <= 512) for (uint64_t i=0; i<n; i++) {
            ro_pci *dev = NULL;
            uint64_t seg=0, bus=0, slot=0, fn=0;
            if (BS->handle_protocol(handles[i],&ro_protocol,(void **)&dev) != 0 ||
                !dev || !dev->location || dev->location(dev,&seg,&bus,&slot,&fn) != 0 ||
                seg || bus || slot != 6 || fn) continue;
            target = handles[i];
            io = dev;
            matches++;
        }
        if (handles) BS->free_pool(handles);
    }
    if (matches==1 && io && io->cfg_read) {
        uint32_t words[64] = {0};
        const uint8_t *cfg = (const uint8_t *)words;
        owners = ro_owners(target);
        if (io->cfg_read(io,2,0,64,words) == 0) {
            uint64_t bar = ro_layout(cfg);
            cmd = cfg[4] & 6;
            if (bar) {
                layout = 1;
                page = (unsigned)(bar >> 14);
                desc = ro_bar_descriptor(io,bar);
                if (desc && (cmd & 2) && io->mem_read &&
                    !io->mem_read(io,1,4,18,1,&queues) && queues >= 2 && queues < 65535 &&
                    !io->mem_read(io,0,4,20,1,&state) && state != 255) sample = 1;
            }
        }
    }
    if (!after) {
        ro_page = mcfg && layout ? page : 0;
        ro_mem = ro_page && sample;
    }
    print("A1RO %s mcfg=%u found=%u layout=%u desc=%u opens=%u cmd=%u sample=%u queues=%u state=%u same=%u\n",
          after ? "POST" : "PRE", mcfg, matches, layout, desc, owners, cmd, sample,
          (unsigned)queues, (unsigned)state, (unsigned)(ro_page && ro_page == page));
}
