-- Reservation VPN: per-resident settings, managed gateways and per-user profiles. No key material is stored.
CREATE TABLE IF NOT EXISTS gpu_resident_vpn (
    resident_id CHAR(36) NOT NULL PRIMARY KEY,
    domain_id VARCHAR(64) NOT NULL,
    project_id VARCHAR(64) NOT NULL,
    private_only BOOLEAN NOT NULL,
    manager_enabled BOOLEAN NOT NULL,
    ports JSON NOT NULL,
    network_id VARCHAR(64) NULL,
    subnet_id VARCHAR(64) NULL,
    address VARCHAR(64) NULL,
    updated_at DATETIME(6) NOT NULL,
    CONSTRAINT fk_gpu_resident_vpn_resident FOREIGN KEY (resident_id) REFERENCES gpu_resident_instances (resident_id) ON DELETE CASCADE,
    INDEX idx_gpu_resident_vpn_network (project_id, network_id),
    INDEX idx_gpu_resident_vpn_domain (domain_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS gpu_vpn_gateways (
    id CHAR(36) NOT NULL PRIMARY KEY,
    domain_id VARCHAR(64) NOT NULL,
    project_id VARCHAR(64) NOT NULL,
    network_id VARCHAR(64) NOT NULL,
    subnet_id VARCHAR(64) NULL,
    server_id VARCHAR(64) NULL,
    generation INT NOT NULL,
    step VARCHAR(24) NOT NULL,
    policy_supported BOOLEAN NULL,
    last_error_code VARCHAR(96) NULL,
    revision INT NOT NULL,
    created_by VARCHAR(64) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    step_at DATETIME(6) NOT NULL,
    CONSTRAINT uq_gpu_vpn_gateway_network UNIQUE (project_id, network_id),
    CONSTRAINT uq_gpu_vpn_gateway_server UNIQUE (server_id),
    INDEX idx_gpu_vpn_gateway_domain (domain_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS gpu_vpn_profiles (
    id CHAR(36) NOT NULL PRIMARY KEY,
    gateway_id CHAR(36) NOT NULL,
    user_id VARCHAR(64) NOT NULL,
    resident_ids JSON NOT NULL,
    client_id VARCHAR(64) NULL,
    generation INT NOT NULL,
    step VARCHAR(24) NOT NULL,
    applied JSON NOT NULL,
    issued_addresses JSON NULL,
    last_error_code VARCHAR(96) NULL,
    revision INT NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    step_at DATETIME(6) NOT NULL,
    CONSTRAINT fk_gpu_vpn_profile_gateway FOREIGN KEY (gateway_id) REFERENCES gpu_vpn_gateways (id),
    CONSTRAINT uq_gpu_vpn_profile_user UNIQUE (gateway_id, user_id),
    INDEX idx_gpu_vpn_profile_user (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
