#include "ovcl_vm_tx.h"

/* VM delivery is synchronous. Advance the native DMA ticket only after
 * the peer's transport slot accepts the byte. */
bool ovcl_vm_service_tx(t425_core_t *core)
{
    for (size_t index = 0; index < T425_CHANNEL_ADMISSION_21_CHANNELS; ++index) {
        const t425_channel_admission_entry_21_t *entry = &core->channel_admission.channel[index];
        if (entry->state != T425_CHANNEL_ADMISSION_21_ACTIVE ||
            entry->direction != T425_CHANNEL_DMA_TX || !entry->owner_is_f05)
            continue;

        t425_channel_dma_shift_05_t *shift = &core->channel_dma_shift;
        const uint8_t lane = entry->lane;
        if (!t425_channel_dma_shift_05_tx_complete(shift, lane)) {
            uint8_t byte;
            uint64_t ticket;
            t425_channel_dma_05_status_t prepared =
                t425_channel_dma_shift_05_tx_prepare(shift, lane, &byte, &ticket);
            if (prepared == T425_CHANNEL_DMA_05_RETRY || prepared == T425_CHANNEL_DMA_05_BUSY)
                continue;
            t425_channel_dma_05_tx_reservation_t reservation = {0};
            if (prepared != T425_CHANNEL_DMA_05_OK ||
                !t425_channel_dma_shift_05_tx_submission_reserve(shift, lane, ticket, byte, &reservation))
                return false;
            if (t425_core_phy_tx(core->phy, entry->endpoint, byte) != 0) {
                t425_channel_dma_shift_05_tx_submission_cancel(&reservation);
                continue;
            }
            t425_channel_dma_shift_05_tx_submission_commit(&reservation);
            if (!t425_channel_dma_shift_05_tx_physical_complete(shift, lane, ticket) ||
                !t425_channel_dma_shift_05_tx_ack(shift, lane, ticket))
                return false;
        }
        if (t425_channel_dma_shift_05_tx_complete(shift, lane)) {
            if (!channel_vbc_output_terminal_ack(&core->channel_vbc_state, lane,
                                                 core->t425_channel_dma.tx[lane].count_reg))
                return false;
            uint32_t channel = entry->architectural_channel;
            uint32_t generation = entry->operation_generation;
            if (t425_channel_dma_shift_05_try_abort(shift, T425_CHANNEL_DMA_TX, lane) !=
                    T425_CHANNEL_DMA_05_OK ||
                !t425_core_channel_admission_report_complete(core, channel, generation) ||
                !t425_core_channel_admission_retire(core, channel, generation))
                return false;
        }
    }
    return true;
}
