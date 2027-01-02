-- Which organization domain provided a compute host. Record only: no quota, scheduling or billing reads it yet.
-- Additive: an absent row, or a NULL provider_domain_id, means the host is owned by the platform.
CREATE TABLE IF NOT EXISTS host_providers (
    host_id VARCHAR(64) NOT NULL PRIMARY KEY,
    host_name VARCHAR(255) NOT NULL,
    provider_domain_id VARCHAR(64) NULL,
    updated_by_user_id VARCHAR(64) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    INDEX idx_host_providers_domain (provider_domain_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
-- Append-only history, written in the same transaction as the change.
CREATE TABLE IF NOT EXISTS host_provider_changes (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    host_id VARCHAR(64) NOT NULL,
    host_name VARCHAR(255) NOT NULL,
    previous_domain_id VARCHAR(64) NULL,
    provider_domain_id VARCHAR(64) NULL,
    actor_user_id VARCHAR(64) NOT NULL,
    reason VARCHAR(255) NULL,
    created_at DATETIME(6) NOT NULL,
    INDEX idx_host_provider_changes_host (host_id, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
