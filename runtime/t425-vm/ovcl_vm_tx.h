#ifndef OVCL_VM_TX_H
#define OVCL_VM_TX_H

#include "t425_core.h"

/* Service pending TX DMA for one core on a synchronous virtual link. */
bool ovcl_vm_service_tx(t425_core_t *core);

#endif
