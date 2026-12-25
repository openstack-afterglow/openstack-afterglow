# Borrow project volumes for resident GPU reservations

Keep a separate durable loan journal. Temporarily move only eligible volumes from the current write-authorized project, and return them to the exact original project on release or booking end. Never format, modify ownership on, resize, or delete a borrowed volume. Verify transition recovery, guest safety, scope, localization, and rollout compatibility locally; no cloud or deployment changes.
