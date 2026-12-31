/* Synthetic EFI tables and methods. Do not access firmware or PCI devices. */
#define _GNU_SOURCE
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <stddef.h>
#include <sys/mman.h>
#define EFIAPI
#define ByProtocol 2
#define print printf
typedef void *efi_handle;
typedef uint64_t efi_status;
typedef struct { uint32_t a; uint16_t b,c; uint8_t d[8]; } efi_guid;
static struct { efi_guid guid; void *table; } entry = {
    {0x8868e871,0xe4f1,0x11d3,{0xbc,0x22,0,0x80,0xc7,0x3c,0x88,0x81}}, NULL
};
static struct {
    uint64_t nr_tables;
    __typeof__(entry) *tables;
} system_table = {1, &entry}, *ST = &system_table;
static struct {
    efi_status (*locate_handle_buffer)(int,const efi_guid *,void *,uint64_t *,efi_handle **);
    efi_status (*handle_protocol)(efi_handle,const efi_guid *,void **);
    void (*free_pool)(void *);
    void *open_protocol_information;
} services, *BS = &services;
#include "layout.inc"
#include "firmware.inc"

static uint8_t bar[48], cfg[256];
static unsigned reads, slot = 6;
static ro_open opens[2] = {{.attributes=16},{.attributes=8}};
static void release(void *p) { assert(p); }

static efi_status info(efi_handle h, const efi_guid *g, ro_open **p, uint64_t *n)
{
    assert(h && g==&ro_protocol);
    *p=opens;
    *n=2;
    return 0;
}

static efi_status mem(ro_pci *s, unsigned w, uint8_t b, uint64_t off, uint64_t n, void *p)
{
    assert(s && b==4 && n==1);
    if (off==18 && w==1) *(uint16_t *)p=8;
    else {
        assert(off==20 && w==0);
        *(uint8_t *)p=15;
    }
    reads++;
    return 0;
}

static efi_status config(ro_pci *s, unsigned w, uint32_t off, uint64_t n, void *p)
{
    assert(s && w==2 && off==0 && n==64);
    memcpy(p,cfg,256);
    return 0;
}

static efi_status loc(ro_pci *s, uint64_t *seg, uint64_t *bus, uint64_t *dev, uint64_t *fn)
{
    assert(s);
    *seg=*bus=*fn=0;
    *dev=slot;
    return 0;
}

static efi_status attr(ro_pci *s, uint8_t b, uint64_t *sup, void **p)
{
    assert(s && !sup && b==4);
    *p=bar;
    return 0;
}

static ro_pci device={.location=loc,.cfg_read=config,.mem_read=mem,.get_bar=attr};
static efi_status handle(efi_handle h, const efi_guid *g, void **p)
{
    assert(g==&ro_protocol && h==&device);
    *p=&device;
    return 0;
}

static efi_status locate(int t, const efi_guid *g, void *k, uint64_t *n, efi_handle **h)
{
    static efi_handle one=&device;
    assert(t==ByProtocol && g==&ro_protocol && !k);
    *n=1;
    *h=&one;
    return 0;
}

static void sum(uint8_t *buf, unsigned n, unsigned pos)
{
    buf[pos]=0;
    uint8_t v=0;
    for (unsigned i=0;i<n;i++) v-=buf[i];
    buf[pos]=v;
}
static void wr(uint8_t *p, uint64_t x) { memcpy(p,&x,8); }

int main(void)
{
    /* Hint only, never replace an existing mapping. */
    uint8_t *rsdp=mmap((void *)(uintptr_t)0x50000000,16384,PROT_READ|PROT_WRITE,
                       MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
    if (rsdp==MAP_FAILED || (uintptr_t)rsdp < 0x40000000 || (uintptr_t)rsdp > 0x63fffc000ULL)
        return 77;
    entry.table=rsdp;
    uint8_t *xsdt=rsdp+64, *mcfg=rsdp+128;
    BS->locate_handle_buffer=locate;
    BS->handle_protocol=handle;
    BS->free_pool=release;
    BS->open_protocol_information=info;
    assert(ro_owners(&device)==3);
    opens[1].attributes=32;
    assert(ro_owners(&device)==5);
    BS->open_protocol_information=NULL;
    assert(ro_owners(&device)==8);
    BS->open_protocol_information=info;
    memcpy(rsdp,"RSD PTR ",8);
    rsdp[15]=2; rsdp[20]=36;
    wr(rsdp+24,(uintptr_t)xsdt);
    sum(rsdp,20,8); sum(rsdp,36,32);
    memcpy(xsdt,"XSDT",4);
    xsdt[4]=44;
    wr(xsdt+36,(uintptr_t)mcfg);
    sum(xsdt,44,9);
    memcpy(mcfg,"MCFG",4);
    mcfg[4]=60;
    wr(mcfg+44,0x4010000000ULL);
    mcfg[55]=255;
    sum(mcfg,60,9);
    assert(ro_mcfg());
    mcfg[45]++;
    assert(!ro_mcfg());
    sum(mcfg,60,9);
    assert(!ro_mcfg());
    mcfg[45]--;
    sum(mcfg,60,9);
    cfg[0]=244; cfg[1]=26; cfg[2]=65; cfg[3]=16;
    cfg[4]=6; cfg[6]=16; cfg[11]=2;
    cfg[52]=128; cfg[128]=17; cfg[129]=144; cfg[130]=5;
    const uint8_t types[]={1,3,4,2};
    for (int j=0;j<4;j++) {
        uint8_t *p=cfg+144+j*16;
        p[0]=9; p[1]=j==3 ? 0 : 160+j*16;
        p[2]=j==3 ? 20 : 16; p[3]=types[j]; p[4]=4;
        p[9]=16*j; p[13]=16;
    }
    cfg[208]=4;
    wr(cfg+32,0x800004000cULL);
    bar[0]=138; bar[1]=43; bar[6]=64;
    wr(bar+14,0x8000040000ULL);
    wr(bar+38,16384);
    ro_snapshot(0);
    assert(ro_page==0x2000010 && ro_mem==1 && reads==2);
    ro_snapshot(1);
    assert(reads==4);
    bar[30]=1;
    ro_snapshot(0);
    assert(!ro_mem && reads==4);
    bar[30]=0;
    cfg[4]=0;
    ro_snapshot(0);
    assert(!ro_mem && reads==4);
    cfg[4]=6;
    slot=7;
    ro_snapshot(0);
    assert(!ro_page && !ro_mem && reads==4);
    slot=6;
    cfg[0]++;
    ro_snapshot(0);
    assert(!ro_page && !ro_mem && reads==4);
    assert(munmap(rsdp,16384)==0);
    return 0;
}
