#include "ovcl_topology.h"

#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>

static bool numbers(const char *line, size_t count, unsigned *out)
{
    for (size_t i = 0; i < count; ++i) {
        char *end;
        if (!isdigit((unsigned char)*line))
            return false;
        errno = 0;
        unsigned long value = strtoul(line, &end, 10);
        if (errno || value > UINT_MAX || !isspace((unsigned char)*end))
            return false;
        out[i] = (unsigned)value;
        while (isspace((unsigned char)*end))
            ++end;
        line = end;
    }
    return *line == '\0';
}

bool ovcl_load_topology(
    FILE *input, t425_core_t *const *cores, size_t core_count,
    t425_vm_t *vm, t425_vm_endpoint_t *host)
{
    char line[80];
    unsigned fields[4];
    t425_vm_t staged = {0};
    const t425_vm_endpoint_t host_port = {0u, 0u};

    if (!input || !cores || !vm || !host || vm->nodes || vm->count ||
        vm->capacity || vm->topology_frozen || !core_count ||
        core_count > T425_VM_NODE_MAX + 1u)
        return false;
    if (!fgets(line, sizeof line, input) || strcmp(line, "OVCL-T425-VM 1\n") ||
        !fgets(line, sizeof line, input) || !strchr(line, '\n') ||
        strncmp(line, "nodes ", 6) ||
        !numbers(line + 6, 1, fields) || fields[0] != core_count)
        return false;
    if (!t425_vm_init(&staged))
        return false;
    for (size_t i = 0; i < core_count; ++i) {
        if (!t425_vm_add_emulated_node(&staged, (t425_node_id_t)i, cores[i]))
            goto invalid;
    }

    while (fgets(line, sizeof line, input)) {
        if (!strchr(line, '\n') || strncmp(line, "link ", 5) ||
            !numbers(line + 5, 4, fields) ||
            fields[0] >= core_count || fields[2] >= core_count ||
            fields[1] > T425_VM_LINK_MAX || fields[3] > T425_VM_LINK_MAX ||
            (fields[0] == host_port.node && fields[1] == host_port.link) ||
            (fields[2] == host_port.node && fields[3] == host_port.link))
            goto invalid;
        t425_vm_endpoint_t a = {(t425_node_id_t)fields[0], (t425_link_id_t)fields[1]};
        t425_vm_endpoint_t b = {(t425_node_id_t)fields[2], (t425_link_id_t)fields[3]};
        if (!t425_vm_connect(&staged, a, b))
            goto invalid;
    }
    if (ferror(input) || !feof(input))
        goto invalid;

    *vm = staged;
    *host = host_port;
    return true;

invalid:
    t425_vm_destroy(&staged);
    return false;
}
