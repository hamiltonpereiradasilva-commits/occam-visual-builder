#include "ovcl_topology.h"
#include "ovcl_vm_tx.h"
#include "t425_vm_exec.h"
#include "t425_vm_host_adapter.h"
#include "t425_process.h"
#include "t425_channel_compat_rx_adapter_07.h"

#include <errno.h>
#include <inttypes.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    t425_channel_compat_input_t input;
    t425_channel_compat_rx_adapter_07_t adapter;
} ovcl_vm_rx_t;

static bool initialize_rx(t425_core_t *core, ovcl_vm_rx_t *rx)
{
    static const uint8_t lanes[] = {0, 1, 2, 3};
    t425_channel_compat_input_init(&rx->input);
    return t425_channel_compat_rx_adapter_07_init(
               &rx->adapter, core->phy, &rx->input, &core->channel_dma_memory) &&
           t425_core_channel_compat_profile_08_enable(core, &rx->adapter, lanes);
}

static bool initialize_links(t425_core_t *core)
{
    for (uint8_t link = 0; link <= T425_VM_LINK_MAX; ++link) {
        if (!t425_core_channel_admission_configure_route(core, 0x80000000u + 4u * link, link, link) ||
            !t425_core_channel_admission_configure_route(core, 0x80000010u + 4u * link, link, link))
            return false;
    }
    return true;
}

static bool boot_root(
    t425_vm_t *vm, t425_vm_transport_t *transport, t425_vm_endpoint_t endpoint,
    t425_core_t *core, const char *path)
{
    uint8_t stream[257];
    FILE *input = fopen(path, "rb");
    if (!input)
        return false;
    const size_t bytes = fread(stream, 1, sizeof stream, input);
    const bool valid = !ferror(input) && bytes >= 3u &&
                       stream[0] >= 2u && bytes == (size_t)stream[0] + 1u;
    fclose(input);
    if (!valid)
        return false;

    t425_vm_host_adapter_t adapter = {0};
    if (!t425_vm_host_adapter_init(&adapter, vm, transport, endpoint))
        return false;
    // Consume the boot-selection cycle, then clock the hardware bootstrap
    // through its normal link receive path without running unrelated nodes.
    bool ready = t425_core_system_step(core) && core->boot_state == T425_BOOT_WAIT_CONTROL;
    for (size_t i = 0; ready && i < bytes; ++i)
        ready = t425_vm_host_adapter_write(&adapter, stream[i]) == T425_VM_HOST_ADAPTER_OK &&
                t425_core_system_step(core) && t425_vm_host_adapter_write_ready(&adapter);
    t425_vm_host_adapter_destroy(&adapter);
    return ready && core->boot_state == T425_BOOT_RUNNING && !core->cpu.error;
}

static bool load_core(t425_core_t *core, const char *path)
{
    FILE *file = fopen(path, "rb");
    if (!file)
        return false;
    // Keep the initial workspace clear of the image and bootstrap area.
    const uint32_t workspace = T425_INTERNAL_RAM_END - 16u;
    const size_t max_image = workspace - 256u - T425_MEM_START;
    uint8_t image[T425_INTERNAL_RAM_BYTES];
    size_t bytes = fread(image, 1, sizeof image, file);
    bool valid = !ferror(file) && bytes > 0 && bytes <= max_image;
    fclose(file);
    if (!valid)
        return false;

    core->cpu.IptrReg = T425_MEM_START;
    core->cpu.WdescReg = workspace | T425_PRIORITY_LOW;
    core->boot_state = T425_BOOT_RUNNING;
    core->scheduler.running = 1u;
    core->scheduler.current_wdesc = core->cpu.WdescReg;
    for (size_t i = 0; i < bytes; ++i)
        if (t425_memory_write_byte(&core->memory, T425_MEM_START + (uint32_t)i, image[i]))
            return false;
    return true;
}

int main(int argc, char **argv)
{
    const bool root_bootstrap = argc > 1 && strcmp(argv[1], "--root-bootstrap") == 0;
    if (root_bootstrap) {
        ++argv;
        --argc;
    }
    if (argc < 4 || argc - 3 > (int)T425_VM_NODE_MAX + 1) {
        fputs("usage: ovcl-t425-vm [--root-bootstrap] topology.t425vm rounds node0 [node1.bin ...]\n", stderr);
        return 2;
    }
    char *end;
    errno = 0;
    const uintmax_t rounds = strtoumax(argv[2], &end, 10);
    if (errno || end == argv[2] || *end || rounds == 0 || rounds > 1000000) {
        fputs("rounds must be between 1 and 1000000\n", stderr);
        return 2;
    }

    const size_t count = (size_t)(argc - 3);
    t425_core_t **cores = calloc(count, sizeof(*cores));
    t425_vm_t vm = {0};
    t425_vm_endpoint_t host;
    t425_vm_transport_t transport = {0};
    t425_vm_exec_t exec = {0};
    bool transport_ready = false;
    int status = 1;
    ovcl_vm_rx_t *receivers = calloc(count, sizeof(*receivers));
    if (!cores || !receivers) {
        fputs("cannot allocate VM cores\n", stderr);
        free(cores);
        free(receivers);
        return 1;
    }

    for (size_t i = 0; i < count; ++i) {
        cores[i] = calloc(1, sizeof(*cores[i]));
        if (!cores[i]) {
            fprintf(stderr, "cannot allocate core for node %zu\n", i);
            goto cleanup;
        }
        t425_core_reset(cores[i]);
    }

    FILE *topology = fopen(argv[1], "r");
    if (!topology) {
        perror(argv[1]);
        goto cleanup;
    }
    bool loaded = ovcl_load_topology(topology, cores, count, &vm, &host);
    fclose(topology);
    if (!loaded) {
        fputs("invalid topology or number of RAM images\n", stderr);
        goto cleanup;
    }
    transport_ready = t425_vm_transport_init(&transport, &vm);
    if (!transport_ready || !t425_vm_exec_init(&exec, &vm, &transport, NULL, NULL)) {
        fputs("cannot start VM scheduler\n", stderr);
        goto cleanup;
    }

    // The native VM transport presents reset and release on its first rounds.
    for (unsigned i = 0; i < 2; ++i) {
        if (t425_vm_exec_round(&exec) != T425_VM_EXEC_OK) {
            fputs("VM reset failed\n", stderr);
            goto cleanup;
        }
    }
    exec.rounds = 0;
    for (size_t i = 0; i < count; ++i) {
        const bool boot = root_bootstrap && i == 0;
        bool loaded_image = boot
            ? boot_root(&vm, &transport, host, cores[i], argv[i + 3])
            : load_core(cores[i], argv[i + 3]);
        if (!loaded_image) {
            fprintf(stderr, "invalid or unreadable %s image for node %zu: %s\n",
                    boot ? "link bootstrap" : "RAM", i, argv[i + 3]);
            goto cleanup;
        }
        if (!initialize_links(cores[i])) {
            fprintf(stderr, "cannot configure links for node %zu\n", i);
            goto cleanup;
        }
        if (!initialize_rx(cores[i], &receivers[i])) {
            fprintf(stderr, "cannot configure RX for node %zu\n", i);
            goto cleanup;
        }
    }

    status = 0;
    for (uintmax_t i = 0; i < rounds && status == 0; ++i) {
        if (t425_vm_exec_round(&exec) != T425_VM_EXEC_OK) {
            status = 1;
            break;
        }
        for (size_t node = 0; node < count; ++node) {
            if (!ovcl_vm_service_tx(cores[node])) {
                fprintf(stderr, "invalid TX state on node %zu\n", node);
                status = 1;
                break;
            }
        }
    }
    for (size_t i = 0; i < count; ++i) {
        const t425_core_t *core = cores[i];
        printf("node=%zu IPtr=0x%08" PRIx32 " Wdesc=0x%08" PRIx32
               " Areg=0x%08" PRIx32 " Breg=0x%08" PRIx32 " Creg=0x%08" PRIx32
               " instructions=%" PRIu64 " cpu_error=%u\n",
               i, core->cpu.IptrReg, core->cpu.WdescReg,
               core->cpu.A, core->cpu.B, core->cpu.C, core->instructions, (unsigned)core->cpu.error);
        if (core->cpu.error)
            status = 1;
    }
    printf("OVCL_T425_VM=%s rounds=%" PRIu64 "\n", status ? "FAIL" : "PASS", exec.rounds);

cleanup:
    t425_vm_exec_destroy(&exec);
    if (transport_ready)
        t425_vm_transport_destroy(&transport);
    t425_vm_destroy(&vm);
    for (size_t i = 0; i < count; ++i)
        free(cores[i]);
    free(cores);
    free(receivers);
    return status;
}
