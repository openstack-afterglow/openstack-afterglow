-- One Afterglow owner per organization domain. The owner is the only domain manager who may
-- grant, revoke or change other managers' grades, and ownership moves only by explicit succession.
-- Additive: an absent row means "no owner yet" (manager grade changes stay blocked until a system
-- administrator designates one); no existing grant, role or account is rewritten.
CREATE TABLE IF NOT EXISTS domain_owners (
    domain_id VARCHAR(64) NOT NULL,
    user_id VARCHAR(64) NOT NULL,
    updated_by_user_id VARCHAR(64) NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (domain_id),
    KEY ix_domain_owners_user_id (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
