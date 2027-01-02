-- Durable domain GPU time reservations and per-profile transaction locks.
-- Instance request JSON is an allow-listed, non-secret provisioning manifest.
CREATE TABLE IF NOT EXISTS gpu_reservations (
    reservation_id CHAR(36) NOT NULL PRIMARY KEY,
    domain_id VARCHAR(64) NOT NULL,
    project_id VARCHAR(64) NOT NULL,
    user_id VARCHAR(64) NOT NULL,
    gpu_profile VARCHAR(128) NOT NULL,
    resource_class VARCHAR(64) NOT NULL,
    profile_fingerprint CHAR(64) NOT NULL,
    gpu_count INT NOT NULL,
    starts_at DATETIME(6) NOT NULL,
    ends_at DATETIME(6) NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'scheduled',
    instance_id VARCHAR(64) DEFAULT NULL,
    instance_request JSON NOT NULL,
    last_error_code VARCHAR(96) DEFAULT NULL,
    resource_released_at DATETIME(6) DEFAULT NULL,
    revision CHAR(32) NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    KEY idx_gpu_reservations_profile_window (domain_id, resource_class, starts_at, ends_at, status),
    KEY idx_gpu_reservations_project_start (project_id, starts_at, status),
    KEY idx_gpu_reservations_domain_start (domain_id, starts_at, reservation_id),
    KEY idx_gpu_reservations_due (status, starts_at),
    KEY idx_gpu_reservations_instance (instance_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS gpu_reservation_capacity_locks (
    domain_id VARCHAR(64) NOT NULL,
    resource_class VARCHAR(64) NOT NULL,
    touched_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (domain_id, resource_class)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
