#include <assert.h>
#include <string.h>
#include "ovcl_topology.h"
#include "ovcl_vm_tx.h"
#include "t425_vm_transport.h"

static void request_output(t425_core_t *core, uint8_t link, uint8_t byte)
{
    const uint32_t channel = 0x80000000u + 4u * link;
    const uint32_t buffer = T425_MEM_START;
    t425_channel_admission_21_t *admission = &core->channel_admission;
    t425_channel_dma_bank_t *dma = &core->t425_channel_dma;
    assert(t425_memory_write_byte(&core->memory, buffer, byte) == 0);
    assert(t425_core_channel_admission_configure_route(core, channel, link, link));
    assert(t425_channel_dma_push_zbus(dma, channel, buffer));
    assert(t425_channel_admission_21_observe_push(admission, dma, channel, buffer));
    assert(t425_channel_dma_push_zbus(dma, channel, UINT32_MAX));
    assert(t425_channel_admission_21_observe_push(admission, dma, channel, UINT32_MAX));
    assert(t425_channel_admission_21_observe_channel_write(admission, dma, channel, core->cpu.WdescReg));
    assert(t425_channel_admission_21_observe_enable(admission, channel));
    assert(t425_core_channel_dma_service(core));
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    static t425_core_t a, b;
    t425_core_t *cores[] = {&a, &b};
    t425_vm_t vm = {0};
    t425_vm_endpoint_t host = {99, 3}, peer;
    const t425_vm_endpoint_t port = {0, 1};
    FILE *file = fopen(argv[1], "r");
    assert(file);
    t425_core_reset(&a);
    t425_core_reset(&b);
    assert(ovcl_load_topology(file, cores, 2, &vm, &host));
    assert(host.node == 0 && host.link == 0);
    assert(t425_vm_find_node(&vm, 0)->core == &a);
    assert(t425_vm_find_node(&vm, 1)->core == &b);
    assert(t425_vm_get_peer(&vm, port, &peer));
    assert(peer.node == 1 && peer.link == 2);
    t425_vm_transport_t transport = {0};
    uint32_t received;
    assert(t425_vm_transport_init(&transport, &vm));
    assert(t425_core_phy_tx(a.phy, 0, 0x5a) != 0);
    assert(t425_core_phy_tx(a.phy, 1, 0x5a) == 0);
    assert(t425_core_phy_tx(a.phy, 1, 0x00) != 0);
    assert(!t425_core_phy_rx_available(b.phy, 1));
    assert(t425_core_phy_rx_available(b.phy, 2));
    assert(t425_core_phy_rx(b.phy, 2, &received) == 0 && received == 0x5a);
    assert(!t425_core_phy_rx_available(b.phy, 2));
    assert(t425_core_phy_tx(b.phy, 2, 0xa5) == 0);
    assert(t425_core_phy_rx(a.phy, 1, &received) == 0 && received == 0xa5);
    assert(!t425_core_phy_rx_available(a.phy, 1));
    assert(t425_core_phy_tx(a.phy, 1, 0x00) == 0);
    assert(t425_core_phy_rx(b.phy, 2, &received) == 0 && received == 0x00);
    // Fill the destination slot first, then let both cores request DMA.
    assert(t425_core_phy_tx(a.phy, 1, 0x11) == 0);
    request_output(&a, 1, 0x55);
    request_output(&b, 2, 0xaa);
    assert(ovcl_vm_service_tx(&a));
    assert(a.channel_dma_shift.tx[1].active);
    assert(ovcl_vm_service_tx(&b));
    assert(!b.channel_dma_shift.tx[2].configured);
    assert(t425_core_phy_rx(a.phy, 1, &received) == 0 && received == 0xaa);
    assert(t425_core_phy_rx(b.phy, 2, &received) == 0 && received == 0x11);
    assert(ovcl_vm_service_tx(&a));
    assert(!a.channel_dma_shift.tx[1].configured);
    assert(t425_core_phy_rx(b.phy, 2, &received) == 0 && received == 0x55);
    assert(ovcl_vm_service_tx(&a));
    assert(!t425_core_phy_rx_available(b.phy, 2));
    puts("OVCL_VM_DMA_TX=PASS");
    t425_vm_transport_destroy(&transport);
    t425_vm_destroy(&vm);
    fclose(file);

    const char *invalid[] = {
        "link 0 0 1 2\n", "link 0 1 1 2\nlink 0 1 1 3\n",
        "link 0 4 1 2\n", "link 65536 1 1 2\n", "link 0 1 1 2 junk\n",
    };
    for (size_t i = 0; i < sizeof invalid / sizeof invalid[0]; ++i) {
        file = tmpfile();
        assert(file);
        fprintf(file, "OVCL-T425-VM 1\nnodes 2\n%s", invalid[i]);
        rewind(file);
        host = (t425_vm_endpoint_t){99, 3};
        assert(!ovcl_load_topology(file, cores, 2, &vm, &host));
        assert(vm.count == 0 && vm.nodes == NULL);
        assert(host.node == 99 && host.link == 3);
        fclose(file);
    }
    puts("T425_VM_CONNECTIONS=PASS");
    puts("OVCL_VM_TRANSPORT=PASS");
    return 0;
}
