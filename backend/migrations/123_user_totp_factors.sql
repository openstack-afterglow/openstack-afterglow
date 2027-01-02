-- TOTP second factor. Apply BEFORE starting a backend that contains it. Additive and
-- rolling-upgrade safe: one new table, no existing table or row is touched, older backends ignore it.
-- An active TOTP secret is never stored here: it lives in the Keystone totp credential named by
-- credential_id. sealed_secret is AES-GCM ciphertext of a not yet confirmed secret and is erased on
-- activation. Recovery codes are kept only as salted hashes.
CREATE TABLE IF NOT EXISTS user_totp_factors (
    user_id VARCHAR(64) NOT NULL PRIMARY KEY,
    factor_id VARCHAR(36) NOT NULL,
    state VARCHAR(16) NOT NULL,
    credential_id VARCHAR(64) NULL,
    sealed_secret TEXT NULL,
    last_step BIGINT NULL,
    recovery_code_hashes JSON NULL,
    revision INT NOT NULL DEFAULT 0,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    activated_at DATETIME(6) NULL,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
