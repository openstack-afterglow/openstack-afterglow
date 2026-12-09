-- Short label a user attaches to a GPU reservation; the timeline shows it next to the booking.
ALTER TABLE gpu_reservations
    ADD COLUMN IF NOT EXISTS note VARCHAR(120) NULL;
