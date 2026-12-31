/* Host-only register fixture. No hardware access or actual DMA. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uintptr_t vm_offset_t;
#define __builtin_arm_dmb(t) ((void)(t))
enum {
	VIRTIO_DEVICE_FEATURES, VIRTIO_DEVICE_FEATURES_SEL,
	VIRTIO_DRIVER_FEATURES, VIRTIO_DRIVER_FEATURES_SEL, VIRTIO_STATUS,
	VIRTIO_QUEUE_NUM, VIRTIO_QUEUE_NUM_MAX, VIRTIO_QUEUE_SEL,
	VIRTIO_QUEUE_DESC, VIRTIO_QUEUE_DRIVER, VIRTIO_QUEUE_DEVICE, VIRTIO_QUEUE_NOTIFY
};

static _Alignas(16384) unsigned char cfg[16384], bar[16384];
static unsigned maps;
static uint32_t enabled;

static bool PE_parse_boot_argn(const char *key, void *out, size_t len)
{
	assert(!strcmp(key, "a1net_test") && len == sizeof(enabled));
	memcpy(out, &enabled, len);
	return true;
}

static vm_offset_t ml_io_map(uint64_t pa, unsigned size)
{
	assert(size == 16384);
	maps++;
	if (pa == 0x4010030000ULL) {
		return (uintptr_t)cfg;
	}
	assert(pa == 0x10000000);
	return (uintptr_t)bar;
}

#include "pci_net.inc"

void loader_log_line(const char *line)
{
	assert(!strcmp(line, "a1pci: NIC reset and PCI command restored\n"));
}

int main(void)
{
	const uint8_t types[] = {1, 3, 4, 2};
	uintptr_t c = (uintptr_t)cfg;
	A1_R32(c, 0) = 0x10411af4;
	A1_R16(c, 4) = 2;
	A1_R16(c, 6) = 16;
	A1_R32(c, 0x20) = 0x1000000c;
	cfg[0x34] = 0x80;
	cfg[0x80] = 0x11;
	cfg[0x81] = 0x90;
	cfg[0x82] = 5;
	for (unsigned i = 0; i < 4; i++) {
		unsigned p = 0x90 + 16 * i;
		cfg[p] = 9;
		cfg[p+1] = i == 3 ? 0 : p + 16;
		cfg[p+2] = i == 3 ? 20 : 16;
		cfg[p+3] = types[i];
		cfg[p+4] = 4;
		A1_R32(c, p + 8) = 4096 * i;
		A1_R32(c, p + 12) = 4096;
	}
	A1_R32(c, 0xd0) = 4;
	assert(a1_layout(c));
	assert(!a1_begin() && !maps);
	enabled = 1;
	const uint8_t bad[][2] = {
		{2, 0x48}, {0x34, 0x81}, {0x81, 0x80}, {0x82, 6},
		{0x91, 0xb0}, {0x92, 12}, {0xa3, 1}, {0xa4, 5}, {0xb8, 1},
		{0xc2, 16}, {0xcc, 1}, {0xd0, 8}, {0x20, 0}, {0x21, 1}, {0x23, 0}
	};
	for (unsigned i = 0; i < sizeof(bad) / sizeof(*bad); i++) {
		uint8_t *p = cfg + bad[i][0], old = *p;
		*p = bad[i][1];
		assert(!a1_begin() && !a1_claimed && A1_R16(c, 4) == 2);
		*p = old;
	}
	assert(!a1_begin()); /* zero queues */
	a1_release();
	assert(A1_R16(c, 4) == 2);
	bar[18] = 2;
	assert(!a1_begin()); /* missing VIRTIO_F_VERSION_1 */
	a1_release();
	bar[4] = 1;
	assert(a1_begin() && a1_claimed && A1_R16(c, 4) == 0x406);
	reg_write(VIRTIO_STATUS, 15);
	assert(reg_read(VIRTIO_STATUS) == 15 && !bar[21]);
	reg_write(VIRTIO_QUEUE_SEL, 2);
	assert(!a1_enable_queue());
	reg_write(VIRTIO_QUEUE_SEL, 1);
	reg_write(VIRTIO_QUEUE_NUM, 64);
	assert(reg_read(VIRTIO_QUEUE_NUM_MAX) == 64);
	reg_write64(VIRTIO_QUEUE_DESC, 0x1234567887654321ULL);
	assert(A1_R32(a1_bar, 32) == 0x87654321 && A1_R32(a1_bar, 36) == 0x12345678);
	A1_R16(a1_bar, 30) = 1024;
	assert(!a1_enable_queue());
	A1_R16(a1_bar, 30) = 1023;
	assert(a1_enable_queue() && !a1_enable_queue());
	reg_write(VIRTIO_QUEUE_NOTIFY, 1);
	assert(A1_R16(a1_bar, 16380) == 1 && A1_R16(a1_bar, 16382) == 0);
	a1_release();
	assert(!a1_claimed && A1_R16(c, 4) == 2 && !reg_read(VIRTIO_STATUS));
	return 0;
}
