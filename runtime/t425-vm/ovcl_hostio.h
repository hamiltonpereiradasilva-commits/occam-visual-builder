#ifndef OVCL_HOSTIO_H
#define OVCL_HOSTIO_H

#include "t425_vm_host_adapter.h"

typedef struct {
    uint8_t request[1040];
    size_t used;
    uint8_t reply[6];
    size_t reply_size;
    size_t reply_offset;
    bool exit_requested;
    bool exit_ok;
} ovcl_hostio_t;

/* Process bytes on the root link once the boot stream has drained. */
bool ovcl_hostio_poll(ovcl_hostio_t *host, t425_vm_host_adapter_t *link);
bool ovcl_hostio_finished(const ovcl_hostio_t *host, const t425_vm_host_adapter_t *link);

#endif
