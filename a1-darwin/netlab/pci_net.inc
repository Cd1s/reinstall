/*
 * Adapter for HakiOS drivers/board/virtio_net.c in the isolated QEMU test.
 * This is one virtual endpoint, no bus scan, hotplug, MSI-X or IOMMU.
 * Uses modern VirtIO PCI common and notification structures (§4.1.4).
 * Never deploy to OCI. The ECAM address belongs to this test VM.
 */
#define A1_ECAM_FN 0x4010030000ULL  /* segment 0, bus 0, device 6, function 0 */
#define A1_PAGE 0x4000u
#define A1_R8(base, off)  (*(volatile uint8_t *)((base) + (off)))
#define A1_R16(base, off) (*(volatile uint16_t *)((base) + (off)))
#define A1_R32(base, off) (*(volatile uint32_t *)((base) + (off)))

static vm_offset_t a1_cfg, a1_bar;
static uint16_t a1_command, a1_selected;
static uint32_t a1_notify[2];
static bool a1_claimed;
extern void loader_log_line(const char *line);

static bool
a1_layout(vm_offset_t cfg)
{
	/* Require the four distinct 4 KiB windows of this 16 KiB BAR4. */
	static const uint32_t offsets[] = {0, 0, 12288, 4096, 8192};
	uint32_t fields = 0, vectors = 0;
	uint64_t seen = 0;
	if (A1_R32(cfg, 0) != 0x10411af4u || (A1_R8(cfg, 14) & 127u) != 0 ||
	    !(A1_R16(cfg, 6) & 16u)) {
		return false;
	}
	for (unsigned p = A1_R8(cfg, 0x34); p != 0; p = A1_R8(cfg, p + 1)) {
		if (p < 64 || (p & 3u) || p > 252 || (seen & (1ULL << (p / 4)))) {
			return false;
		}
		seen |= 1ULL << (p / 4);
		if (A1_R8(cfg, p) == 0x11) {
			vectors = (A1_R16(cfg, p + 2) & 2047u) + 1;
		}
		if (A1_R8(cfg, p) != 9) {
			continue;
		}
		unsigned type = A1_R8(cfg, p + 3);
		if (!type || type > 4) {
			continue;
		}
		unsigned len = A1_R8(cfg, p + 2);
		if (len < (type == 2 ? 20u : 16u) || p + len > 256 ||
		    (fields & (1u << type)) || A1_R8(cfg, p + 4) != 4 ||
		    A1_R32(cfg, p + 8) != offsets[type] || A1_R32(cfg, p + 12) != 4096 ||
		    (type == 2 && A1_R32(cfg, p + 16) != 4)) {
			return false;
		}
		fields |= 1u << type;
	}
	return fields == 30 && vectors == 6;
}

static bool
a1_reset(void)
{
	A1_R8(a1_bar, 20) = 0;
	__builtin_arm_dmb(0xf);
	for (unsigned i = 0; i < 100000; i++) {
		if (!A1_R8(a1_bar, 20)) {
			return true;
		}
	}
	return false;
}

static void
a1_release(void)
{
	if (a1_claimed) {
		if (a1_reset()) {
			A1_R16(a1_cfg, 4) = a1_command;
			__builtin_arm_dmb(0xf);
			if (A1_R16(a1_cfg, 4) == a1_command) {
				loader_log_line("a1pci: NIC reset and PCI command restored\n");
			} else {
				loader_log_line("a1pci: PCI command restore failed\n");
			}
		} else {
			loader_log_line("a1pci: reset timeout\n");
		}
		a1_claimed = false;
	}
}

static bool
a1_begin(void)
{
	uint32_t enable = 0;
	if (!PE_parse_boot_argn("a1net_test", &enable, sizeof(enable)) || enable != 1) {
		return false;
	}
	printf("a1pci: checking QEMU endpoint 00:06.0\n");
	a1_cfg = ml_io_map(A1_ECAM_FN, A1_PAGE);
	if (!a1_cfg || !a1_layout(a1_cfg)) {
		printf("a1pci: unexpected endpoint layout\n");
		return false;
	}
	uint32_t low = A1_R32(a1_cfg, 0x20);
	uint64_t address = ((uint64_t)A1_R32(a1_cfg, 0x24) << 32) | (low & ~15u);
	/* Only the test machine's two PCI memory apertures. */
	if ((low & 7u) != 4 || (address & (A1_PAGE - 1)) ||
	    !((address >= 0x10000000ULL && address < 0x3eff0000ULL) ||
	      (address >= 0x8000000000ULL && address < 0x10000000000ULL))) {
		printf("a1pci: invalid or unassigned 64-bit BAR4\n");
		return false;
	}
	a1_bar = ml_io_map(address, A1_PAGE);
	if (!a1_bar) {
		return false;
	}
	a1_command = A1_R16(a1_cfg, 4);
	A1_R16(a1_cfg, 4) = a1_command | 0x406u;  /* memory, bus master, no INTx */
	a1_claimed = true;
	__builtin_arm_dmb(0xf);
	if ((A1_R16(a1_cfg, 4) & 6) != 6 || !a1_reset() || A1_R16(a1_bar, 18) < 2) {
		return false;
	}
	A1_R32(a1_bar, 0) = 1;
	if (!(A1_R32(a1_bar, 4) & 1)) {
		return false;
	}
	printf("a1pci: 1af4:1041 BAR4 4x4096 notify x4 MSI-X 6 polling\n");
	return true;
}

static inline uint32_t
reg_read(uint32_t reg)
{
	switch (reg) {
	case VIRTIO_DEVICE_FEATURES: return A1_R32(a1_bar, 4);
	case VIRTIO_STATUS: return A1_R8(a1_bar, 20);
	case VIRTIO_QUEUE_NUM_MAX: return A1_R16(a1_bar, 24);
	default: return 0;
	}
}

static inline void
reg_write(uint32_t reg, uint32_t value)
{
	switch (reg) {
	case VIRTIO_DEVICE_FEATURES_SEL: A1_R32(a1_bar, 0) = value; break;
	case VIRTIO_DRIVER_FEATURES_SEL: A1_R32(a1_bar, 8) = value; break;
	case VIRTIO_DRIVER_FEATURES: A1_R32(a1_bar, 12) = value; break;
	case VIRTIO_STATUS: A1_R8(a1_bar, 20) = (uint8_t)value; break;
	case VIRTIO_QUEUE_SEL:
		a1_selected = (uint16_t)value;
		A1_R16(a1_bar, 22) = a1_selected;
		break;
	case VIRTIO_QUEUE_NUM: A1_R16(a1_bar, 24) = (uint16_t)value; break;
	case VIRTIO_QUEUE_NOTIFY:
		if (value < 2 && a1_notify[value]) {
			__builtin_arm_dmb(0xf);
			A1_R16(a1_bar, a1_notify[value]) = (uint16_t)value;
		}
		break;
	}
}

static bool
a1_enable_queue(void)
{
	unsigned slot = A1_R16(a1_bar, 30);
	if (slot >= 1024 || a1_selected >= 2 || A1_R16(a1_bar, 28) != 0) {
		return false;
	}
	a1_notify[a1_selected] = 12288u + slot * 4u;
	__builtin_arm_dmb(0xf);
	A1_R16(a1_bar, 28) = 1;
	return A1_R16(a1_bar, 28) == 1;
}

static inline void
reg_write64(uint32_t reg, uint64_t value)
{
	unsigned off;
	switch (reg) {
	case VIRTIO_QUEUE_DESC: off = 32; break;
	case VIRTIO_QUEUE_DRIVER: off = 40; break;
	case VIRTIO_QUEUE_DEVICE: off = 48; break;
	default: return;
	}
	A1_R32(a1_bar, off) = (uint32_t)value;
	A1_R32(a1_bar, off + 4) = (uint32_t)(value >> 32);
}
