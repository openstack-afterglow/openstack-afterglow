-- NULL preserves the original whole-instance booking semantics.
ALTER TABLE gpu_reservations ADD COLUMN gpu_indices JSON NULL;
