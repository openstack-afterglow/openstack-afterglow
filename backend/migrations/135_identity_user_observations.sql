-- When Afterglow first saw each Keystone account. Additive, without seed rows or foreign keys.
-- No CHARSET clause: the tables take the character set of the database, like those created from the models.
CREATE TABLE IF NOT EXISTS identity_user_observations (
    user_id VARCHAR(64) NOT NULL,
    baseline BOOL NOT NULL,
    first_observed_at DATETIME(6) NOT NULL,
    absent_at DATETIME(6) NULL,
    PRIMARY KEY (user_id)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS identity_observation_state (
    id INT NOT NULL,
    observed_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id)
) ENGINE=InnoDB;
