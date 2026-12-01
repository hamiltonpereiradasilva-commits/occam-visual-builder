#include "ovcl_hostio.h"

#include <stdio.h>

enum {
    SP_WRITE = 13, SP_PUTS = 15, SP_FLUSH = 16, SP_EXIT = 35,
    SP_COMMAND = 40,
    SP_OK = 0, SP_UNIMPLEMENTED = 1, SP_ERROR = 129, SP_BADID = 135,
    SP_BADPARAS = 141
};

static unsigned u16(const uint8_t *value)
{
    return value[0] | (unsigned)value[1] << 8;
}

static uint32_t u32(const uint8_t *value)
{
    return u16(value) | (uint32_t)u16(value + 2) << 16;
}

static void reply(ovcl_hostio_t *host, uint8_t result, bool has_count, unsigned count)
{
    // The original IServer rounds each reply body up to an even length.
    host->reply[0] = has_count ? 4 : 2;
    host->reply[1] = 0;
    host->reply[2] = result;
    host->reply[3] = has_count ? (uint8_t)count : 0;
    host->reply[4] = (uint8_t)(count >> 8);
    host->reply[5] = 0;
    host->reply_offset = 0;
    host->reply_size = host->reply[0] + 2u;
}

static FILE *console_stream(uint32_t id)
{
    if (id == 1)
        return stdout;
    return id == 2 ? stderr : NULL;
}

static void dispatch(ovcl_hostio_t *host, unsigned length)
{
    const uint8_t *body = host->request + 2;
    const uint8_t tag = body[0];
    uint8_t result = SP_UNIMPLEMENTED;
    unsigned written = 0;
    if (tag == SP_WRITE || tag == SP_PUTS) {
        result = SP_BADPARAS;
        if (length >= 7) {
            const unsigned size = u16(body + 5);
            FILE *stream = console_stream(u32(body + 1));
            if (!stream)
                result = SP_BADID;
            else if (size <= length - 7) {
                written = (unsigned)fwrite(body + 7, 1, size, stream);
                result = written == size &&
                         (tag != SP_PUTS || fputc('\n', stream) != EOF) &&
                         fflush(stream) == 0 ? SP_OK : SP_ERROR;
            }
        }
    } else if ((tag == SP_EXIT || tag == SP_FLUSH) && length >= 5) {
        const uint32_t argument = u32(body + 1);
        if (tag == SP_EXIT) {
            host->exit_requested = true;
            host->exit_ok = argument == 999999999u || argument == 0u;
            result = SP_OK;
        } else {
            FILE *stream = console_stream(argument);
            result = stream ? (fflush(stream) == 0 ? SP_OK : SP_ERROR) : SP_BADID;
        }
    } else if (tag == SP_COMMAND) {
        // The virtual runner exposes an empty target command line.
        reply(host, SP_OK, true, 0);
        return;
    }
    reply(host, result, tag == SP_WRITE, written);
}

bool ovcl_hostio_poll(ovcl_hostio_t *host, t425_vm_host_adapter_t *link)
{
    if (host->reply_offset < host->reply_size) {
        if (t425_vm_host_adapter_write_ready(link)) {
            if (t425_vm_host_adapter_write(link, host->reply[host->reply_offset]) != T425_VM_HOST_ADAPTER_OK)
                return false;
            ++host->reply_offset;
        }
        return true;
    }
    if (host->exit_requested || !t425_vm_host_adapter_read_available(link))
        return true;

    uint8_t byte;
    if (t425_vm_host_adapter_read(link, &byte) != T425_VM_HOST_ADAPTER_OK ||
        host->used >= sizeof host->request)
        return false;
    host->request[host->used++] = byte;
    if (host->used < 2)
        return true;

    const unsigned length = u16(host->request);
    if (length < 2 || length % 2 || length > sizeof host->request - 2)
        return false;
    if (host->used == length + 2u) {
        dispatch(host, length);
        host->used = 0;
    }
    return true;
}

bool ovcl_hostio_finished(const ovcl_hostio_t *host, const t425_vm_host_adapter_t *link)
{
    return host->exit_requested && host->reply_offset == host->reply_size &&
           t425_vm_host_adapter_write_ready(link);
}
