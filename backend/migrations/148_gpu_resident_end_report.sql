-- Latest verified (or still blocked) shutdown observation for a resident booking.
ALTER TABLE gpu_reservations ADD COLUMN session_end_report JSON NULL;
