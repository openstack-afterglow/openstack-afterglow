CREATE TABLE IF NOT EXISTS gpu_admission_lock (
    id INT NOT NULL PRIMARY KEY,
    generation BIGINT NOT NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS gpu_admission_reservations (
    source VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    provisioning_key VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    domain_id VARCHAR(64) NOT NULL,
    project_id VARCHAR(64) NOT NULL,
    flavor_id VARCHAR(64) NOT NULL,
    demand JSON NOT NULL,
    state VARCHAR(16) NOT NULL,
    server_id VARCHAR(64) NULL,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (source, provisioning_key),
    KEY ix_gpu_admission_domain_state (domain_id, state),
    KEY ix_gpu_admission_project_state (project_id, state),
    KEY ix_gpu_admission_server (server_id)
) ENGINE=InnoDB;
