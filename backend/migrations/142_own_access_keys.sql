-- S3 access keys that people issued on the web: the public half and its name, never the secret.
-- Additive, without seed rows or foreign keys. A row without access_key is an issuing that has not ended.
-- No CHARSET clause: the table takes the character set of the database, like those created from the models.
CREATE TABLE IF NOT EXISTS own_access_keys (
    id CHAR(32) NOT NULL,
    access_key VARCHAR(64) NULL,
    user_id VARCHAR(64) NOT NULL,
    project_id VARCHAR(64) NOT NULL,
    name VARCHAR(100) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_own_access_keys_access_key (access_key),
    KEY idx_own_access_keys_user (user_id)
) ENGINE=InnoDB;
