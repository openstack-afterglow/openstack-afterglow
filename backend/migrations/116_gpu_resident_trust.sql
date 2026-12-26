-- Keystone trust that delegates the creating manager's project roles to the Afterglow service account.
-- The resident worker acts in the tenant project through this trust; the service account is never made a member.
ALTER TABLE gpu_resident_instances
    ADD COLUMN IF NOT EXISTS trust_id VARCHAR(64) NULL;
