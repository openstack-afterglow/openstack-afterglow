-- The Ceph client of every member of a shared volume, and the heartbeats of members that can never write again.
-- No CHARSET: like the registered models, the tables take the database default.
CREATE TABLE IF NOT EXISTS gpu_shared_volume_clients (
    member_id CHAR(36) NOT NULL PRIMARY KEY,
    shared_id CHAR(36) NOT NULL,
    address VARCHAR(80) NULL,
    candidate VARCHAR(80) NULL,
    generation CHAR(16) NULL,
    host_id VARCHAR(64) NULL,
    seen_at DATETIME(6) NULL,
    blocked_at DATETIME(6) NULL,
    checked_at DATETIME(6) NOT NULL,
    INDEX idx_gpu_shared_client_volume (shared_id)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS gpu_shared_volume_fences (
    shared_id CHAR(36) NOT NULL,
    number INT NOT NULL,
    generation CHAR(16) NOT NULL,
    reason VARCHAR(16) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (shared_id, number)
) ENGINE=InnoDB;
