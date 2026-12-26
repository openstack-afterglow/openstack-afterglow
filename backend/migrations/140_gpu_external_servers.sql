-- The endpoint and identity of a resident server that OpenStack does not know.
-- No CHARSET: like the registered models, the table takes the database default.
CREATE TABLE IF NOT EXISTS gpu_external_servers (
    resident_id CHAR(36) NOT NULL PRIMARY KEY,
    domain_id VARCHAR(64) NOT NULL,
    address VARCHAR(45) NOT NULL,
    ssh_port INT NOT NULL,
    host_key_fingerprint VARCHAR(64) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    CONSTRAINT uq_gpu_external_server_address UNIQUE (address, ssh_port),
    CONSTRAINT uq_gpu_external_server_host_key UNIQUE (host_key_fingerprint),
    CONSTRAINT fk_gpu_external_server_resident FOREIGN KEY (resident_id)
        REFERENCES gpu_resident_instances (resident_id) ON DELETE CASCADE
) ENGINE=InnoDB;
