-- Notices written by a service: the values behind the text, rendered per language, and one row per event and person.
-- user_locales is the console language a person last chose, for text the server sends without a browser. Additive.
ALTER TABLE announcements ADD COLUMN message_data JSON NULL, ADD COLUMN dedupe_key VARCHAR(190) NULL, ADD UNIQUE INDEX uq_announcement_dedupe (dedupe_key);
CREATE TABLE IF NOT EXISTS user_locales (
    user_id VARCHAR(64) NOT NULL PRIMARY KEY,
    locale VARCHAR(16) NOT NULL,
    updated_at DATETIME(6) NOT NULL
) ENGINE=InnoDB;
