-- Administrator-approved OIDC signup. Apply BEFORE starting a backend that contains it: the
-- native login path reads native_mapping_rules on every callback and fails closed without it.
-- Additive and rolling-upgrade safe: every new column is nullable, older writers ignore them,
-- and no existing policy, request, account or Keystone mapping is rewritten.
-- A waiting request owns no Keystone user, project or role. Its chosen sign-in secret is kept
-- only as AES-GCM ciphertext (sealed_credential) and is erased on approval, rejection and expiry.
ALTER TABLE enrollment_policy ADD COLUMN IF NOT EXISTS allowed_signup_emails JSON NULL;

ALTER TABLE signup_requests ADD COLUMN IF NOT EXISTS username VARCHAR(255) NULL;
ALTER TABLE signup_requests ADD COLUMN IF NOT EXISTS claim_email VARCHAR(320) NULL;
ALTER TABLE signup_requests ADD COLUMN IF NOT EXISTS user_id VARCHAR(64) NULL;
ALTER TABLE signup_requests ADD COLUMN IF NOT EXISTS account_marker VARCHAR(64) NULL;
ALTER TABLE signup_requests ADD COLUMN IF NOT EXISTS account_state VARCHAR(16) NULL;
ALTER TABLE signup_requests ADD COLUMN IF NOT EXISTS mailbox_verified_at DATETIME(6) NULL;
ALTER TABLE signup_requests ADD COLUMN IF NOT EXISTS sealed_credential TEXT NULL;
ALTER TABLE signup_requests ADD COLUMN IF NOT EXISTS expires_at DATETIME(6) NULL;
ALTER TABLE signup_requests ADD COLUMN IF NOT EXISTS first_login_at DATETIME(6) NULL;

-- Exact per-account rules Afterglow added to a pinned native mapping, restored when Keystone
-- loses them (Kolla re-registers the operator document on every Keystone reconfigure).
CREATE TABLE IF NOT EXISTS native_mapping_rules (
    id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    provider_id VARCHAR(64) NOT NULL,
    mapping_id VARCHAR(64) NOT NULL,
    email VARCHAR(255) NOT NULL,
    username VARCHAR(255) NOT NULL,
    user_id VARCHAR(64) NOT NULL,
    request_id VARCHAR(36) NULL,
    rule JSON NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_native_mapping_rule_email (mapping_id, email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
