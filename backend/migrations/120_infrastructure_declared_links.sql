-- Operator-declared physical cables between an observed host NIC and a switch port.
-- Additive and evidence-separated: a declaration never overwrites or impersonates LLDP/SNMP
-- evidence; the physical-path API labels it "operator_declared". One declaration per host NIC.
CREATE TABLE IF NOT EXISTS infrastructure_declared_links (
    id VARCHAR(36) NOT NULL,
    host_id VARCHAR(260) NOT NULL,
    host_interface VARCHAR(32) NOT NULL,
    switch_id VARCHAR(128) NULL,
    switch_name VARCHAR(128) NULL,
    switch_port VARCHAR(128) NOT NULL,
    physical_network VARCHAR(64) NULL,
    vlans VARCHAR(255) NULL,
    note VARCHAR(255) NULL,
    created_by_user_id VARCHAR(64) NOT NULL,
    updated_by_user_id VARCHAR(64) NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (id),
    UNIQUE KEY uq_infrastructure_declared_links_nic (host_id, host_interface),
    KEY ix_infrastructure_declared_links_switch (switch_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
