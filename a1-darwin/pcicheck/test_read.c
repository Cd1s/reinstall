/* Native host, only synthetic registers. No UEFI protocols or hardware. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uintptr_t vm_offset_t;
static _Alignas(16384) uint32_t config_words[4096], bar_words[4096];
static uint32_t page, allow;
static unsigned maps;
static char recorded[120];

static int PE_parse_boot_argn(const char *name, uint32_t *out, size_t size)
{
    assert(size == 4);
    assert(!strcmp(name,"a1ropage") || !strcmp(name,"a1romem"));
    *out = !strcmp(name,"a1ropage") ? page : allow;
    return 1;
}
static vm_offset_t ml_io_map(uint64_t addr, size_t size)
{
    assert(size == 16384);
    if (++maps == 1) {
        assert(addr == 0x4010030000ULL);
        return (uintptr_t)config_words;
    }
    assert(maps == 2 && addr == 0x8000040000ULL);
    return (uintptr_t)bar_words;
}
void loader_log_line(const char *s)
{
    assert(!recorded[0] && strlen(s) < sizeof(recorded));
    strcpy(recorded,s);
}
#include "layout.inc"
#include "kernel.inc"

static void run_once(unsigned expect_maps, const char *marker)
{
    uint32_t before_cfg[4096], before_bar[4096];
    memcpy(before_cfg, config_words, sizeof(config_words));
    memcpy(before_bar, bar_words, sizeof(bar_words));
    recorded[0]=0;
    maps=0;
    hakios_virtio_net_init();
    hakios_virtio_net_quiesce();
    assert(maps==expect_maps && strstr(recorded,marker));
    assert(!memcmp(before_cfg, config_words, sizeof(before_cfg)));
    assert(!memcmp(before_bar, bar_words, sizeof(before_bar)));
}

int main(void)
{
    uint8_t *c=(uint8_t *)config_words;
    c[0]=0xf4; c[1]=0x1a; c[2]=0x41; c[3]=0x10;
    c[4]=6; c[6]=16; c[11]=2;
    c[32]=12; c[34]=4; c[36]=128;
    c[52]=128; c[128]=17; c[129]=144; c[130]=5;
    unsigned types[] = {1,3,4,2};
    for (unsigned i=0; i<4; i++) {
        unsigned p=144+16*i;
        c[p]=9; c[p+1]=i<3 ? p+16 : 0;
        c[p+2]=i<3 ? 16 : 20; c[p+3]=types[i]; c[p+4]=4;
        c[p+9]=i*16; c[p+13]=16;
    }
    c[208]=4;
    memset(bar_words,0xa5,sizeof(bar_words));
    bar_words[4]=8u<<16;
    bar_words[5]=15;
    run_once(0,"skipped");
    page=1;
    run_once(1,"mismatch");
    page=0x8000040000ULL >> 14;
    run_once(1,"cmd=6 sample=0");
    allow=1;
    run_once(2,"cmd=6 sample=1 queues=8 state=15");
    c[4]=4;
    run_once(1,"cmd=4 sample=0");
    c[4]=6;
    const unsigned bad[][2] = {{2,72},{6,0},{10,1},{11,4},{14,1},{32,8},{33,1},
        {36,0},{52,63},{52,254},{129,128},{130,6},{145,176},{146,18+100},
        {147,0},{148,3},{157,8},{163,1},{169,99},{194,16},{208,0}};
    for (unsigned i=0; i<sizeof(bad)/sizeof(*bad); i++) {
        unsigned p=bad[i][0];
        uint8_t saved=c[p];
        c[p]=bad[i][1];
        run_once(1,"mismatch");
        c[p]=saved;
    }
    return 0;
}
