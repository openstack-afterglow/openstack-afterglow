ALTER TABLE gpu_resident_instances
    ADD COLUMN IF NOT EXISTS management VARCHAR(16) NOT NULL DEFAULT 'managed',
    ADD COLUMN IF NOT EXISTS ssh_user VARCHAR(32) NOT NULL DEFAULT 'ubuntu',
    ADD COLUMN IF NOT EXISTS ssh_host_key VARCHAR(1024) NULL;

UPDATE gpu_resident_instances
SET ssh_user = CONCAT('agm_', LEFT(SHA2(domain_id, 256), 10))
WHERE management = 'managed' AND ssh_user = 'ubuntu';

CREATE TABLE IF NOT EXISTS gpu_resident_management_keys (
    domain_id VARCHAR(64) NOT NULL,
    public_key VARCHAR(1024) NOT NULL,
    encrypted_private_key TEXT NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (domain_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
