-- Per-user SSH public keys for GPU reservations. Only the public half is stored; a reservation copies the key it uses.
CREATE TABLE IF NOT EXISTS gpu_user_ssh_keys (
    user_id VARCHAR(64) NOT NULL,
    key_id CHAR(64) NOT NULL,
    key_type VARCHAR(48) NOT NULL,
    public_key VARCHAR(1024) NOT NULL,
    fingerprint VARCHAR(64) NOT NULL,
    comment VARCHAR(128) DEFAULT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (user_id, key_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
