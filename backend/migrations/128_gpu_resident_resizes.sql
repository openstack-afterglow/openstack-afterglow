-- Durable resident VM replacement intent. The foreign key protects in-flight legacy removals.
CREATE TABLE IF NOT EXISTS gpu_resident_resizes (
    resident_id CHAR(36) NOT NULL PRIMARY KEY,
    id CHAR(36) NOT NULL,
    actor_id VARCHAR(64) NOT NULL,
    step VARCHAR(32) NOT NULL,
    result VARCHAR(16) NULL,
    error_code VARCHAR(96) NULL,
    revision INT NOT NULL,
    facts JSON NOT NULL,
    step_at DATETIME(6) NOT NULL,
    due_at DATETIME(6) NOT NULL,
    CONSTRAINT fk_gpu_resident_resize_resident FOREIGN KEY (resident_id) REFERENCES gpu_resident_instances (resident_id),
    INDEX idx_gpu_resident_resize_work (result, due_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
