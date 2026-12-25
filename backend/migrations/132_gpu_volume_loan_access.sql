-- How each volume loan reaches its source project; removed again after the return.
-- No CHARSET: like the registered model, the table takes the database default.
CREATE TABLE IF NOT EXISTS gpu_volume_loan_access (
    loan_id CHAR(36) NOT NULL PRIMARY KEY,
    source_project_id VARCHAR(64) NOT NULL,
    trust_id VARCHAR(64) NULL,
    role_id VARCHAR(64) NULL,
    next_at DATETIME(6) NOT NULL,
    INDEX idx_gpu_volume_loan_access_project (source_project_id),
    INDEX idx_gpu_volume_loan_access_work (next_at)
) ENGINE=InnoDB;
