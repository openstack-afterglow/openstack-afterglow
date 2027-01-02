ALTER TABLE instance_usage_extension_requests
    ADD COLUMN approval VARCHAR(16) NOT NULL DEFAULT 'domain';
