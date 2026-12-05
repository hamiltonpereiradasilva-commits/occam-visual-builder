#include "ovcl_topology.h"
#include "ovcl_hostio.h"
#include "ovcl_vm_tx.h"
#include "t425_vm_exec.h"
#include "t425_vm_host_adapter.h"
#include "t425_vm_memory_manager.h"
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

static void release_disabled_rx_owner(uint16_t node, t425_core_t *core, void *context)
{
    (void)core;
    ovcl_vm_rx_t *receivers = context;
    t425_channel_compat_input_t *input = &receivers[node].input;
    if (!input->selected_owner_valid)
        return;

    /* The wakeup can disable its input without clearing the saved owner.
     * Release that completed dispatch before another link requests IF Next. */
    const t425_channel_compat_input_route_t *route = &input->selected_owner.route;
    if (t425_channel_compat_input_route_valid(route) &&
        !input->subsystem_enable_latch[route->shared_index])
        (void)t425_channel_compat_input_clear_selected(input, route->architectural_channel, 0x002u);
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

typedef struct {
    FILE *input;
    t425_vm_host_adapter_t adapter;
    int next_byte;
    size_t sent;
} ovcl_root_boot_t;

typedef struct {
    t425_vm_memory_manager_t memory;
    uint8_t *backing;
} ovcl_external_ram_t;

static int masked_external_write(void *context, uint32_t address, uint32_t value, uint32_t mask)
{
    uint8_t word[4];
    if ((address & 3u) || !mask || mask > 15u ||
        t425_vm_memory_manager_read(context, address, word, sizeof word))
        return -1;
    for (unsigned i = 0; i < sizeof word; ++i)
        if (mask & (1u << i))
            word[i] = (uint8_t)(value >> (8u * i));
    return t425_vm_memory_manager_write(context, address, word, sizeof word);
}

static bool initialize_external_ram(t425_core_t *core, ovcl_external_ram_t *ram)
{
    // Match the standalone T425-SIM layout for nodes that boot through a link.
    const uint32_t external_bytes = 0x400000u - T425_INTERNAL_RAM_BYTES;
    ram->backing = calloc(external_bytes, 1);
    if (!ram->backing || t425_vm_memory_manager_init(&ram->memory) ||
        t425_vm_memory_add_region(&ram->memory, T425_INTERNAL_RAM_BASE + T425_INTERNAL_RAM_BYTES,
                                  external_bytes, ram->backing,
                                  T425_VM_MEMORY_READ | T425_VM_MEMORY_WRITE))
        return false;
    t425_memory_set_external_backend(&core->memory, t425_vm_memory_manager_external_read,
                                     t425_vm_memory_manager_external_write, &ram->memory);
    t425_memory_set_external_masked_write_backend(&core->memory, masked_external_write);
    return true;
}

static bool boot_root(
    ovcl_root_boot_t *boot, t425_vm_t *vm, t425_vm_transport_t *transport,
    t425_vm_endpoint_t endpoint, t425_core_t *core, const char *path)
{
    uint8_t code[UINT8_MAX];
    boot->input = fopen(path, "rb");
    if (!boot->input)
        return false;
    const int length = fgetc(boot->input);
    if (length < 2 || fread(code, 1, (size_t)length, boot->input) != (size_t)length)
        return false;
    boot->next_byte = fgetc(boot->input);
    if (ferror(boot->input))
        return false;

    if (!t425_vm_host_adapter_init(&boot->adapter, vm, transport, endpoint) ||
        !t425_core_system_step(core) || core->boot_state != T425_BOOT_WAIT_CONTROL)
        return false;
    for (int index = -1; index < length; ++index) {
        uint8_t byte = index < 0 ? (uint8_t)length : code[index];
        if (t425_vm_host_adapter_write(&boot->adapter, byte) != T425_VM_HOST_ADAPTER_OK ||
            !t425_core_system_step(core) || !t425_vm_host_adapter_write_ready(&boot->adapter))
            return false;
    }
    return core->boot_state == T425_BOOT_RUNNING && !core->cpu.error;
}

static bool stream_boot_byte(ovcl_root_boot_t *boot)
{
    if (boot->next_byte != EOF && t425_vm_host_adapter_write_ready(&boot->adapter)) {
        if (t425_vm_host_adapter_write(&boot->adapter, (uint8_t)boot->next_byte) != T425_VM_HOST_ADAPTER_OK)
            return false;
        boot->next_byte = fgetc(boot->input);
        ++boot->sent;
    }
    return !ferror(boot->input);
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

typedef struct {
    uint64_t received;
    uint64_t accepted;
    bool pending;
} ovcl_link_totals_t;

static void sample_link_slots(
    const t425_vm_t *vm, ovcl_link_totals_t totals[][T425_VM_LINK_MAX + 1u],
    bool after_transmit)
{
    // The scheduler consumes bytes before the runner services TX DMA.
    for (size_t node = 0; node < vm->count; ++node) {
        for (size_t port = 0; port <= T425_VM_LINK_MAX; ++port) {
            const t425_vm_link_slot_t *slot = &vm->nodes[node].links[port];
            ovcl_link_totals_t *total = &totals[node][port];
            if (!slot->connected)
                continue;
            if (after_transmit && slot->pending_valid && !total->pending)
                ++total->accepted;
            if (!after_transmit && !slot->pending_valid && total->pending)
                ++total->received;
            total->pending = slot->pending_valid;
        }
    }
}

static void print_link_totals(
    const t425_vm_t *vm, ovcl_link_totals_t totals[][T425_VM_LINK_MAX + 1u])
{
    for (size_t node = 0; node < vm->count; ++node) {
        for (size_t port = 0; port <= T425_VM_LINK_MAX; ++port) {
            const t425_vm_link_slot_t *slot = &vm->nodes[node].links[port];
            if (!slot->connected)
                continue;
            // The virtual transport acknowledges successful placement in the peer slot.
            const uint64_t sent = totals[slot->peer.node][slot->peer.link].accepted;
            printf("link node=%zu port=%zu tx=%" PRIu64 " rx=%" PRIu64 " ack=%" PRIu64 "\n",
                   node, port, sent, totals[node][port].received, sent);
        }
    }
}

static void print_snapshot(
    const t425_vm_t *vm, ovcl_link_totals_t totals[][T425_VM_LINK_MAX + 1u])
{
    for (size_t i = 0; i < vm->count; ++i) {
        const t425_core_t *core = vm->nodes[i].core;
        printf("node=%zu IPtr=0x%08" PRIx32 " Wdesc=0x%08" PRIx32
               " Areg=0x%08" PRIx32 " Breg=0x%08" PRIx32 " Creg=0x%08" PRIx32
               " MPC=0x%03x MIR=",
               i, core->cpu.IptrReg, core->cpu.WdescReg,
               core->cpu.A, core->cpu.B, core->cpu.C, (unsigned)core->microsequencer.mpc);
        for (size_t bit = 0; bit < T425_CROM_BITS; ++bit)
            putchar(core->microsequencer.mir.bit[bit] ? '1' : '0');
        printf(" instructions=%" PRIu64 " cpu_error=%u\n",
               core->instructions, (unsigned)core->cpu.error);

    }
    print_link_totals(vm, totals);
}

typedef struct {
    bool enabled;
    uint32_t address;
} ovcl_breakpoint_t;

static void debug_read(t425_vm_t *vm, unsigned node, uint32_t address, unsigned count)
{
    uint8_t bytes[256];
    if (node >= vm->count || count == 0 || count > sizeof bytes ||
        UINT32_MAX - address < count - 1u) {
        puts("OVCL_DEBUG_ERROR invalid memory range");
        return;
    }
    for (unsigned i = 0; i < count; ++i) {
        if (t425_memory_read_byte(&vm->nodes[node].core->memory, address + i, &bytes[i])) {
            puts("OVCL_DEBUG_ERROR memory unavailable");
            return;
        }
    }
    printf("OVCL_DEBUG_MEMORY node=%u address=0x%08" PRIx32 " data=", node, address);
    for (unsigned i = 0; i < count; ++i)
        printf("%s%02x", i ? " " : "", (unsigned)bytes[i]);
    putchar('\n');
}

static unsigned debug_batch(
    t425_vm_t *vm, ovcl_breakpoint_t *breakpoints, uint64_t rounds)
{
    char line[64];
    for (;;) {
        printf("OVCL_DEBUG_PAUSED round=%" PRIu64 "\n", rounds);
        fflush(stdout);
        if (!fgets(line, sizeof line, stdin))
            return 0;
        if (strcmp(line, "step\n") == 0)
            return 1;
        if (strcmp(line, "continue\n") == 0)
            return 128;

        unsigned node, count;
        uint32_t address;
        char extra;
        if (sscanf(line, "read %3u %8" SCNx32 " %3u %c",
                   &node, &address, &count, &extra) == 3) {
            debug_read(vm, node, address, count);
        } else if (sscanf(line, "break %3u %8" SCNx32 " %c",
                          &node, &address, &extra) == 2 && node < vm->count) {
            breakpoints[node] = (ovcl_breakpoint_t){true, address};
            printf("OVCL_DEBUG_BREAK_SET node=%u address=0x%08" PRIx32 "\n", node, address);
        } else if (sscanf(line, "clear %3u %c", &node, &extra) == 1 && node < vm->count) {
            breakpoints[node].enabled = false;
            printf("OVCL_DEBUG_BREAK_CLEAR node=%u\n", node);
        } else {
            puts("OVCL_DEBUG_ERROR invalid command");
        }
    }
}

static bool debug_breakpoint(const t425_vm_t *vm, const ovcl_breakpoint_t *breakpoints)
{
    for (size_t node = 0; node < vm->count; ++node) {
        const t425_core_t *core = vm->nodes[node].core;
        if (breakpoints[node].enabled && core->step_instruction == 0 &&
            !core->cpu.halted && core->cpu.IptrReg == breakpoints[node].address) {
            printf("OVCL_DEBUG_BREAK_HIT node=%zu address=0x%08" PRIx32 "\n",
                   node, core->cpu.IptrReg);
            return true;
        }
    }
    return false;
}

int main(int argc, char **argv)
{
    const bool debug = argc > 1 && strcmp(argv[1], "--debug") == 0;
    if (debug) {
        ++argv;
        --argc;
    }
    const bool hostio = argc > 1 && strcmp(argv[1], "--hostio") == 0;
    const bool root_bootstrap = hostio || (argc > 1 && strcmp(argv[1], "--root-bootstrap") == 0);
    if (root_bootstrap) {
        ++argv;
        --argc;
    }
    if (argc < 4 || argc - 3 > (int)T425_VM_NODE_MAX + 1) {
        fputs("usage: ovcl-t425-vm [--debug] [--root-bootstrap|--hostio] topology.t425vm rounds node0 [node1.bin|--boot-from-link ...]\n", stderr);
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
    ovcl_root_boot_t root = {0};
    ovcl_hostio_t service = {0};
    bool transport_ready = false;
    int status = 1;
    ovcl_vm_rx_t *receivers = calloc(count, sizeof(*receivers));
    ovcl_external_ram_t *ram = calloc(count, sizeof(*ram));
    if (!cores || !receivers || !ram) {
        fputs("cannot allocate VM cores\n", stderr);
        free(cores);
        free(receivers);
        free(ram);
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
    if (!transport_ready || !t425_vm_exec_init(&exec, &vm, &transport,
                                              release_disabled_rx_owner, receivers)) {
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
        const bool wait_on_link = strcmp(argv[i + 3], "--boot-from-link") == 0;
        if (wait_on_link) {
            bool connected = false;
            for (size_t port = 0; port <= T425_VM_LINK_MAX; ++port)
                connected |= vm.nodes[i].links[port].connected;
            if (i == 0 || !connected) {
                fprintf(stderr, "node %zu cannot boot as a remote node without a connected link\n", i);
                goto cleanup;
            }
        }
        const bool boot = root_bootstrap && i == 0;
        if ((boot || wait_on_link) && !initialize_external_ram(cores[i], &ram[i])) {
            fprintf(stderr, "cannot allocate external RAM for node %zu\n", i);
            goto cleanup;
        }
        bool loaded_image = wait_on_link || (boot
            ? boot_root(&root, &vm, &transport, host, cores[i], argv[i + 3])
            : load_core(cores[i], argv[i + 3]));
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

    ovcl_link_totals_t totals[T425_VM_NODE_MAX + 1u][T425_VM_LINK_MAX + 1u] = {0};
    status = 0;
    unsigned remaining = 0;
    ovcl_breakpoint_t breakpoints[T425_VM_NODE_MAX + 1u] = {0};
    for (uintmax_t i = 0; i < rounds && status == 0; ++i) {
        if (debug && remaining == 0) {
            print_snapshot(&vm, totals);
            remaining = debug_batch(&vm, breakpoints, exec.rounds);
            if (!remaining) {
                fputs("debug session ended before the requested rounds\n", stderr);
                status = 1;
                break;
            }
        }
        if (debug)
            --remaining;
        if (root_bootstrap && !stream_boot_byte(&root)) {
            fputs("cannot stream boot input after the first block\n", stderr);
            status = 1;
            break;
        }
        if (hostio && root.next_byte == EOF &&
            t425_vm_host_adapter_write_ready(&root.adapter) &&
            !ovcl_hostio_poll(&service, &root.adapter)) {
            fputs("invalid HOSTIO packet on the root link\n", stderr);
            status = 1;
            break;
        }
        if (t425_vm_exec_round(&exec) != T425_VM_EXEC_OK) {
            status = 1;
            break;
        }
        sample_link_slots(&vm, totals, false);
        for (size_t node = 0; node < count; ++node) {
            if (!ovcl_vm_service_tx(cores[node])) {
                fprintf(stderr, "invalid TX state on node %zu\n", node);
                status = 1;
                break;
            }
        }
        sample_link_slots(&vm, totals, true);
        if (hostio && ovcl_hostio_finished(&service, &root.adapter))
            break;
        if (debug && !status && i + 1 < rounds && debug_breakpoint(&vm, breakpoints))
            remaining = 0;
    }
    print_snapshot(&vm, totals);
    for (size_t i = 0; i < count; ++i) {
        if (cores[i]->cpu.error)
            status = 1;
        if (strcmp(argv[i + 3], "--boot-from-link") == 0) {
            if (cores[i]->boot_state != T425_BOOT_RUNNING) {
                fprintf(stderr, "node %zu did not boot from a link within the round limit\n", i);
                status = 1;
            } else {
                printf("OVCL_VM_LINK_BOOT node=%zu port=%u\n", i, (unsigned)cores[i]->bootstrap_link);
            }
        }
    }
    if (root_bootstrap) {
        if (root.next_byte != EOF || !t425_vm_host_adapter_write_ready(&root.adapter)) {
            fputs("root left unread boot input at the end of the run\n", stderr);
            status = 1;
        } else if (!status) {
            printf("OVCL_BOOT_STREAM=PASS bytes=%zu\n", root.sent);
        }
    }
    if (hostio) {
        if (!ovcl_hostio_finished(&service, &root.adapter)) {
            fputs(exec.rounds >= rounds
                      ? "HOSTIO did not complete SP.EXIT within the round limit\n"
                      : "VM stopped before HOSTIO completed SP.EXIT\n", stderr);
            status = 1;
        } else if (!service.exit_ok) {
            fputs("HOSTIO program reported unsuccessful exit\n", stderr);
            status = 1;
        } else if (!status) {
            puts("OVCL_HOSTIO=PASS exit=0");
        }
    }
    printf("OVCL_T425_VM=%s rounds=%" PRIu64 "\n", status ? "FAIL" : "PASS", exec.rounds);

cleanup:
    if (root.input)
        fclose(root.input);
    t425_vm_host_adapter_destroy(&root.adapter);
    t425_vm_exec_destroy(&exec);
    if (transport_ready)
        t425_vm_transport_destroy(&transport);
    t425_vm_destroy(&vm);
    for (size_t i = 0; i < count; ++i) {
        free(cores[i]);
        free(ram[i].backing);
    }
    free(cores);
    free(receivers);
    free(ram);
    return status;
}
