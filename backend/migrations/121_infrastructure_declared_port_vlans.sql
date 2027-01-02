-- Operator-declared VLAN configuration of one physical switch port.
-- Additive and evidence-separated: a declaration never overwrites or impersonates SNMP
-- (Q-BRIDGE-MIB) or LLDP evidence; the physical-path API labels it "declared" and flags a
-- conflict when measured evidence disagrees. One declaration per switch port.
CREATE TABLE IF NOT EXISTS infrastructure_declared_port_vlans (
    id VARCHAR(36) NOT NULL,
    switch_id VARCHAR(160) NOT NULL,
    switch_port VARCHAR(128) NOT NULL,
    mode VARCHAR(16) NOT NULL,
    access_vlan INT NULL,
    native_vlan INT NULL,
    tagged_vlans VARCHAR(2048) NULL,
    note VARCHAR(255) NULL,
    created_by_user_id VARCHAR(64) NOT NULL,
    updated_by_user_id VARCHAR(64) NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (id),
    UNIQUE KEY uq_infrastructure_declared_port_vlans_port (switch_id, switch_port)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
