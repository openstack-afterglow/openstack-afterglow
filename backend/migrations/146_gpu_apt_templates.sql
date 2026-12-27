CREATE TABLE IF NOT EXISTS gpu_apt_template_versions (
    template_id CHAR(36) NOT NULL,
    version INT NOT NULL,
    recipe JSON NOT NULL,
    key_data BLOB NOT NULL,
    fingerprint CHAR(40) NOT NULL,
    created_by VARCHAR(64) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    confirmed_by VARCHAR(64) NULL,
    confirmed_at DATETIME(6) NULL,
    PRIMARY KEY (template_id, version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
