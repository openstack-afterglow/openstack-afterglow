-- Packages of resident GPU instances: what the last apt update showed, analysed repositories and package requests.
-- Additive, without seed rows. No CHARSET: like the registered models, the tables take the database default, as the
-- foreign keys require.
CREATE TABLE IF NOT EXISTS gpu_resident_package_inventories (
    resident_id CHAR(36) NOT NULL PRIMARY KEY,
    domain_id VARCHAR(64) NOT NULL,
    operation_id CHAR(36) NOT NULL,
    refreshed_at DATETIME(6) NOT NULL,
    data JSON NOT NULL,
    installed MEDIUMBLOB NOT NULL,
    available MEDIUMBLOB NOT NULL,
    CONSTRAINT fk_gpu_package_inventory_resident FOREIGN KEY (resident_id) REFERENCES gpu_resident_instances (resident_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS gpu_package_repository_analyses (
    id CHAR(36) NOT NULL PRIMARY KEY,
    resident_id CHAR(36) NOT NULL,
    domain_id VARCHAR(64) NOT NULL,
    actor_id VARCHAR(64) NOT NULL,
    subject CHAR(64) NOT NULL,
    error_code VARCHAR(96) NULL,
    data JSON NULL,
    key_data MEDIUMBLOB NULL,
    created_at DATETIME(6) NOT NULL,
    CONSTRAINT fk_gpu_package_analysis_resident FOREIGN KEY (resident_id) REFERENCES gpu_resident_instances (resident_id),
    INDEX idx_gpu_package_analysis_resident (resident_id, subject, created_at),
    INDEX idx_gpu_package_analysis_actor (actor_id, created_at)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS gpu_package_requests (
    id CHAR(36) NOT NULL PRIMARY KEY,
    resident_id CHAR(36) NOT NULL,
    domain_id VARCHAR(64) NOT NULL,
    reservation_id CHAR(36) NOT NULL,
    project_id VARCHAR(64) NOT NULL,
    user_id VARCHAR(64) NOT NULL,
    user_name VARCHAR(255) NOT NULL,
    state VARCHAR(16) NOT NULL,
    packages JSON NOT NULL,
    repository JSON NULL,
    reason TEXT NOT NULL,
    approved JSON NULL,
    decided_by VARCHAR(64) NULL,
    decided_name VARCHAR(255) NULL,
    decided_at DATETIME(6) NULL,
    decision_note TEXT NULL,
    operation_id CHAR(36) NULL,
    error_code VARCHAR(96) NULL,
    revision INT NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    CONSTRAINT fk_gpu_package_request_resident FOREIGN KEY (resident_id) REFERENCES gpu_resident_instances (resident_id),
    INDEX idx_gpu_package_request_domain (domain_id, state, created_at),
    INDEX idx_gpu_package_request_user (user_id, state, created_at),
    INDEX idx_gpu_package_request_operation (operation_id)
) ENGINE=InnoDB;
