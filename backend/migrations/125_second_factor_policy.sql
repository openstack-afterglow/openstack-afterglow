-- No seed row: second-factor enrolment is optional until an administrator changes the policy.
CREATE TABLE IF NOT EXISTS second_factor_policy (
    id INT NOT NULL,
    scope VARCHAR(16) NOT NULL,
    revision INT NOT NULL,
    updated_by_user_id VARCHAR(64) NOT NULL,
    updated_at DATETIME NOT NULL,
    PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
