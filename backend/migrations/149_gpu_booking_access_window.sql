CREATE TABLE IF NOT EXISTS gpu_booking_access_window (
    domain_id VARCHAR(64) NOT NULL,
    pre_enabled BOOLEAN NOT NULL,
    pre_minutes INT NOT NULL,
    post_enabled BOOLEAN NOT NULL,
    post_minutes INT NOT NULL,
    PRIMARY KEY (domain_id),
    CONSTRAINT ck_gpu_booking_pre_minutes CHECK (pre_minutes BETWEEN 0 AND 120),
    CONSTRAINT ck_gpu_booking_post_minutes CHECK (post_minutes BETWEEN 0 AND 120)
) ENGINE=InnoDB;
