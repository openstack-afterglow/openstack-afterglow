-- Domain GPU reservation modes: on-demand (per-reservation VM) or resident (always-on pooled VMs).
-- Resident VMs are shared lanes; reservations grant a per-user SSH account through Nova metadata only.
CREATE TABLE IF NOT EXISTS gpu_reservation_domain_settings (
    domain_id VARCHAR(64) NOT NULL PRIMARY KEY,
    mode VARCHAR(16) NOT NULL DEFAULT 'on_demand',
    updated_by VARCHAR(64) DEFAULT NULL,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS gpu_resident_instances (
    resident_id CHAR(36) NOT NULL PRIMARY KEY,
    domain_id VARCHAR(64) NOT NULL,
    project_id VARCHAR(64) NOT NULL,
    created_by VARCHAR(64) NOT NULL,
    name VARCHAR(64) NOT NULL,
    gpu_profile VARCHAR(128) NOT NULL,
    resource_class VARCHAR(64) NOT NULL,
    gpu_count INT NOT NULL,
    profile_fingerprint CHAR(64) NOT NULL,
    instance_request JSON NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'pending',
    instance_id VARCHAR(64) DEFAULT NULL,
    floating_ip VARCHAR(64) DEFAULT NULL,
    last_error_code VARCHAR(96) DEFAULT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_gpu_resident_instances_name (domain_id, name),
    KEY idx_gpu_resident_instances_domain (domain_id, status),
    KEY idx_gpu_resident_instances_instance (instance_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

ALTER TABLE gpu_reservations
    ADD COLUMN IF NOT EXISTS mode VARCHAR(16) NOT NULL DEFAULT 'on_demand',
    ADD COLUMN IF NOT EXISTS resident_id CHAR(36) NULL,
    ADD COLUMN IF NOT EXISTS access_user VARCHAR(32) NULL,
    ADD COLUMN IF NOT EXISTS ssh_public_key VARCHAR(1024) NULL,
    ADD COLUMN IF NOT EXISTS floating_ip VARCHAR(64) NULL;

CREATE INDEX IF NOT EXISTS idx_gpu_reservations_resident_window
    ON gpu_reservations (resident_id, starts_at, ends_at, status);
