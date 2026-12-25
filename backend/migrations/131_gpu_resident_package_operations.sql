-- Durable package operations of resident GPU instances. active_resident_id allows one unfinished operation each.
-- No CHARSET: like the registered model, the table takes the database default, as the foreign key requires.
CREATE TABLE IF NOT EXISTS gpu_resident_package_operations (
    id CHAR(36) NOT NULL PRIMARY KEY,
    resident_id CHAR(36) NOT NULL,
    active_resident_id CHAR(36) NULL,
    domain_id VARCHAR(64) NOT NULL,
    actor_id VARCHAR(64) NOT NULL,
    kind VARCHAR(16) NOT NULL,
    step VARCHAR(16) NOT NULL,
    phase VARCHAR(16) NULL,
    outcome VARCHAR(16) NULL,
    error_code VARCHAR(96) NULL,
    cancel_requested BOOLEAN NOT NULL DEFAULT FALSE,
    revision INT NOT NULL,
    request JSON NOT NULL,
    affected JSON NOT NULL,
    report JSON NULL,
    log MEDIUMTEXT NULL,
    created_at DATETIME(6) NOT NULL,
    started_at DATETIME(6) NULL,
    contact_at DATETIME(6) NULL,
    due_at DATETIME(6) NOT NULL,
    finished_at DATETIME(6) NULL,
    UNIQUE KEY uq_gpu_resident_package_active (active_resident_id),
    CONSTRAINT fk_gpu_resident_package_resident FOREIGN KEY (resident_id) REFERENCES gpu_resident_instances (resident_id),
    INDEX idx_gpu_resident_package_resident (resident_id, created_at),
    INDEX idx_gpu_resident_package_work (outcome, due_at)
) ENGINE=InnoDB;
