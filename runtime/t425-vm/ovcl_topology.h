#ifndef OVCL_TOPOLOGY_H
#define OVCL_TOPOLOGY_H

#include <stdio.h>
#include "t425_vm_topology.h"

/*
 * Populate an empty VM from an OVCL topology. Each core is initialized and
 * owned by the caller and corresponds to its zero-based node number.
 * Leave both outputs unchanged if validation fails.
 */
bool ovcl_load_topology(
    FILE *input, t425_core_t *const *cores, size_t core_count,
    t425_vm_t *vm, t425_vm_endpoint_t *host);

#endif
