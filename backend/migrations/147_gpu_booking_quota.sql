CREATE TABLE IF NOT EXISTS gpu_booking_quota (
    domain_id VARCHAR(64) NOT NULL,
    user_id VARCHAR(64) NOT NULL,
    booking_limit INT NOT NULL,
    PRIMARY KEY (domain_id, user_id),
    CONSTRAINT ck_gpu_booking_quota_nonnegative CHECK (booking_limit >= 0)
) ENGINE=InnoDB;

CREATE INDEX idx_gpu_reservations_booking_quota ON gpu_reservations (domain_id, user_id, ends_at);
