from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, IPvAnyAddress, field_validator, model_validator


class ExportLocation(BaseModel):
    path: str
    preferred: bool = False
    share_instance_id: str | None = None


class FileStorageInfo(BaseModel):
    id: str
    name: str
    status: str
    size: int  # GB
    share_proto: str
    export_locations: list[str] = []
    metadata: dict = {}
    project_id: str | None = None
    created_at: str | None = None
    nfs_export_location: str | None = None
    is_public: bool = False
    # Union 전용 메타데이터
    library_name: str | None = None
    library_version: str | None = None
    built_at: str | None = None
    # 확장 필드 (Manila 상세 정보)
    progress: str | None = None
    user_id: str | None = None
    user_name: str | None = None  # Keystone 이름 해석(best-effort), 실패 시 None
    access_rules_status: str | None = None
    host: str | None = None  # admin 전용 — 비-admin 응답 시 None으로 마스킹
    availability_zone: str | None = None
    share_type_name: str | None = None
    share_network_id: str | None = None
    export_location_details: list[ExportLocation] = []  # path + preferred + instance


class FileStorageDeleteDiagnostic(BaseModel):
    file_storage_id: str
    status: str | None = None
    share_proto: str | None = None
    share_type_name: str | None = None
    share_network_id: str | None = None
    share_instance_ids: list[str] = []
    root_cause_code: Literal[
        "dhss_false_share_network_mismatch",
        "backend_missing_after_failed_create_or_delete",
        "normal_delete_possible",
        "unknown",
    ]
    confidence: Literal["high", "medium", "low"]
    summary: str
    evidence: list[str] = []
    recommended_action: str
    force_delete_available: bool


class FileStorageForceDeleteResult(BaseModel):
    file_storage_id: str
    status: Literal["force_delete_submitted", "already_deleted"]
    diagnostic: FileStorageDeleteDiagnostic | None = None


class LibraryConfig(BaseModel):
    id: str  # e.g. "python311"
    name: str  # e.g. "Python 3.11"
    version: str  # e.g. "3.11"
    packages: list[str]  # pip packages to install
    depends_on: list[str] = []  # library ids this depends on
    file_storage_id: str | None = None  # prebuilt file storage id (Strategy A)
    available_prebuilt: bool = False
    share_proto: str = "CEPHFS"  # CEPHFS | NFS
    ubuntu_versions: list[str] = ["22.04", "24.04"]  # 지원 Ubuntu 버전
    visibility: str = "public"  # "public" | "private"
    license_type: str | None = None  # e.g. "MIT", "commercial"
    max_concurrent_mounts: int | None = None  # None = unlimited


class VolumeInfo(BaseModel):
    id: str
    name: str
    status: str
    size: int  # GB
    volume_type: str | None = None
    attachments: list[dict] = []
    bootable: bool = False
    # Whether several instances may attach it at once; decided by its type. None when Cinder does not say.
    multiattach: bool | None = None
    volume_image_metadata: dict | None = None
    created_at: str | None = None


VolumeDeleteRootCause = Literal[
    "already_deleted",
    "api_absent_backend_present",
    "attached_volume_delete_blocked",
    "dependent_resource_present",
    "authentication_scope_failed",
    "authorization_denied",
    "dependency_unknown",
    "deleting_in_progress",
    "creation_in_progress",
    "creation_stalled",
    "creation_active_watcher",
    "backend_lookup_unknown",
    "backend_inconsistent",
    "backend_present_consistent",
    "backend_absent_record_only",
    "rbd_name_mapping_missing",
    "recoverable_backend_unverified",
    "normal_delete_possible",
    "not_recoverable_status",
]

VolumeDeleteRecoveryStatus = Literal[
    "deleted",
    "already_deleted",
    "delete_submitted",
    "backend_residue",
    "backend_unverified",
    "blocked",
    "state_reset",
    "failed",
]

VolumeDeleteRecoveryAction = Literal[
    "diagnose",
    "restore_name_mapping",
    "verify_name_mapping",
    "recheck_state",
    "reset_state",
    "force_delete",
    "reset_attach_status",
    "verify_after_force_delete",
    "backend_verify",
    "cleanup_stale_name_mapping",
    "quota_verify",
]

VolumeDeleteRecoveryStepStatus = Literal["success", "skipped", "failed"]
VolumeDeleteCheckState = Literal["present", "absent", "unknown"]
VolumeDeleteCheckName = Literal[
    "auth_preflight",
    "volume_attachments",
    "cinder_attachments",
    "nova_attachments",
    "snapshots",
    "backups",
    "clone_volumes",
    "group_or_migration",
    "backend_fsid",
    "rbd_name_mapping",
    "rbd_directory_entry",
    "rbd_image_by_name",
    "rbd_image_by_id",
    "rbd_header",
    "rbd_object_map",
    "rbd_watchers",
    "rbd_snapshots",
    "rbd_parent_child_link",
    "rbd_trash",
    "rbd_data_objects",
]


class VolumeDeleteMessage(BaseModel):
    id: str | None = None
    event_id: str | None = None
    request_id: str | None = None
    message_level: str | None = None
    resource_uuid: str | None = None
    resource_type: str | None = None
    user_message: str | None = None
    created_at: str | None = None


class VolumeDeleteDependency(BaseModel):
    id: str
    status: str | None = None
    name: str | None = None
    kind: Literal["snapshot", "backup"]


class VolumeDeleteCheck(BaseModel):
    name: VolumeDeleteCheckName
    state: VolumeDeleteCheckState
    detail: str | None = None


class VolumeDeleteBackendInspection(BaseModel):
    mode: Literal["unavailable", "inspected", "unknown"] = "unavailable"
    classification: Literal[
        "not_inspected",
        "consistent",
        "name_mapping_missing",
        "absent",
        "stale_name_mapping_only",
        "inconsistent",
        "unknown",
    ] = "not_inspected"
    pool: str | None = None
    image_name: str | None = None
    image_id: str | None = None
    size_bytes: int | None = None
    order: int | None = None
    parent_spec: str | None = None


class VolumeDeleteDiagnostic(BaseModel):
    volume_id: str
    status: str | None = None
    project_id: str | None = None
    name: str | None = None
    size_gb: int | None = None
    backend_host: str | None = None
    updated_at: str | None = None
    creation_age_seconds: float | None = None
    owner_service_hint: str | None = None
    attachments: list[dict] = []
    dependencies: list[VolumeDeleteDependency] = []
    messages: list[VolumeDeleteMessage] = []
    checks: list[VolumeDeleteCheck] = []
    backend: VolumeDeleteBackendInspection = VolumeDeleteBackendInspection()
    root_cause_code: VolumeDeleteRootCause
    confidence: Literal["high", "medium", "low"]
    summary: str
    evidence: list[str] = []
    recommended_action: str
    recovery_available: bool


class VolumeDeleteRecoveryStep(BaseModel):
    action: VolumeDeleteRecoveryAction
    status: VolumeDeleteRecoveryStepStatus
    detail: str | None = None


class VolumeDeleteRecoveryResult(BaseModel):
    volume_id: str
    status: VolumeDeleteRecoveryStatus
    verified_deleted: bool
    final_status: str | None = None
    previous_status: str | None = None
    backend_verification: Literal["verified", "unavailable", "residue", "unknown"] = "unavailable"
    quota_verification: Literal["verified", "mismatch", "unavailable"] = "unavailable"
    diagnostic: VolumeDeleteDiagnostic
    steps: list[VolumeDeleteRecoveryStep] = []


class NetworkInfo(BaseModel):
    id: str
    name: str
    status: str
    subnets: list[str] = []
    cidrs: list[str] = []
    is_external: bool = False
    is_shared: bool = False
    project_id: str | None = None


class SubnetDetail(BaseModel):
    id: str
    name: str
    cidr: str
    gateway_ip: str | None = None
    ip_version: int = 4
    dhcp_enabled: bool = True


class RouterInfo(BaseModel):
    id: str
    name: str
    status: str = ""
    project_id: str | None = None
    external_gateway_network_id: str | None = None
    connected_subnet_ids: list[str] = []


class RouterInterface(BaseModel):
    id: str  # port id
    subnet_id: str
    subnet_name: str
    network_id: str
    ip_address: str


class RouterDetail(BaseModel):
    id: str
    name: str
    status: str
    project_id: str | None = None
    external_gateway_network_id: str | None = None
    external_gateway_network_name: str | None = None
    interfaces: list[RouterInterface] = []


class CreateRouterRequest(BaseModel):
    name: str
    external_network_id: str | None = None


class RouterInterfaceRequest(BaseModel):
    subnet_id: str
    auto_gateway: bool = False


class RouterGatewayRequest(BaseModel):
    external_network_id: str


class NetworkDetail(BaseModel):
    id: str
    name: str
    status: str
    subnets: list[str] = []
    is_external: bool = False
    is_shared: bool = False
    subnet_details: list[SubnetDetail] = []
    routers: list[RouterInfo] = []
    project_id: str | None = None


class AdminNetworkDetail(NetworkDetail):
    provider_network_type: str | None = None
    provider_segmentation_id: int | None = None
    provider_physical_network: str | None = None


class AllocationPool(BaseModel):
    start: str
    end: str


class AdminSubnetPort(BaseModel):
    id: str
    name: str
    status: str
    mac_address: str
    device_owner: str
    device_id: str
    device_name: str | None = None
    project_id: str | None = None
    ip_addresses: list[str] = []
    binding_host_id: str | None = None


class SubnetIpAllocation(BaseModel):
    ip_address: str
    port_id: str
    port_name: str
    device_owner: str
    device_id: str
    device_name: str | None = None
    project_id: str | None = None
    binding_host_id: str | None = None


class DhcpBindingInfo(BaseModel):
    agent_id: str | None = None
    host: str | None = None
    binary: str | None = None
    availability_zone: str | None = None
    alive: bool | None = None
    admin_state_up: bool | None = None
    source: Literal["agent", "port"]
    ip_addresses: list[str] = []
    port_ids: list[str] = []


class SubnetIpUsage(BaseModel):
    total_pool_ips: str = Field(pattern=r"^(0|[1-9][0-9]*)$", strict=True)
    allocated_ips: str = Field(pattern=r"^(0|[1-9][0-9]*)$", strict=True)
    allocated_pool_ips: str = Field(pattern=r"^(0|[1-9][0-9]*)$", strict=True)
    reserved_pool_ips: str = Field(pattern=r"^(0|[1-9][0-9]*)$", strict=True)
    available_pool_ips: str | None = Field(pattern=r"^(0|[1-9][0-9]*)$", strict=True)
    outside_pool_ips: str = Field(pattern=r"^(0|[1-9][0-9]*)$", strict=True)
    allocation_mode: Literal["pool", "slaac", "dhcpv6-stateless"]


class AdminSubnetDetail(BaseModel):
    id: str
    name: str
    network_id: str
    network_name: str
    project_id: str | None = None
    cidr: str
    gateway_ip: str | None = None
    ip_version: int
    dhcp_enabled: bool
    ip_usage: SubnetIpUsage
    allocation_pools: list[AllocationPool] = []
    dns_nameservers: list[str] = []
    revision_number: int | None = None
    ports: list[AdminSubnetPort] = []
    allocations: list[SubnetIpAllocation] = []
    dhcp_bindings: list[DhcpBindingInfo] = []
    dhcp_agent_data_available: bool = True
    device_names_available: bool = True


class CreateVolumeRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    size_gb: int = Field(..., ge=1, le=16384)
    availability_zone: str | None = None
    # Use the volume type that several instances can attach at once. Afterglow never formats such a volume.
    multiattach: bool = False


class CloneVolumeRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    size_gb: int | None = Field(None, strict=True, ge=1, le=16384)
    # A volume in use is copied as after a power cut, so the caller has to accept that.
    allow_in_use: bool = Field(False, strict=True)

    @field_validator("name")
    @classmethod
    def nonblank_name(cls, name: str) -> str:
        if not name.strip():
            raise ValueError("volume_clone_name")
        return name.strip()


class ExtendVolumeRequest(BaseModel):
    new_size: int = Field(..., gt=0, description="새 용량 (GB), 현재 크기보다 커야 함")


class CreateFileStorageRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    size_gb: int = Field(..., ge=1, le=16384)
    share_type: str = Field("", max_length=255)
    share_network_id: str | None = None
    metadata: dict[str, Any] | None = None
    share_proto: Literal["CEPHFS", "NFS"] = "CEPHFS"


class ShareNetworkInfo(BaseModel):
    id: str
    name: str
    description: str = ""
    neutron_net_id: str | None = None
    neutron_subnet_id: str | None = None
    network_type: str | None = None
    status: str = ""
    created_at: str | None = None
    security_service_ids: list[str] = []


class CreateShareNetworkRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str = ""
    neutron_net_id: str
    neutron_subnet_id: str


class ShareSnapshotInfo(BaseModel):
    id: str
    name: str
    status: str
    share_id: str
    size: int = 0
    description: str | None = None
    created_at: str | None = None


class CreateShareSnapshotRequest(BaseModel):
    share_id: str
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = None


class ShareSnapshotRevertRequest(BaseModel):
    share_id: str


class SecurityServiceInfo(BaseModel):
    id: str
    name: str
    description: str = ""
    type: str  # ldap | kerberos | active_directory
    dns_ip: str | None = None
    server: str | None = None
    domain: str | None = None
    status: str = ""
    created_at: str | None = None


class CreateSecurityServiceRequest(BaseModel):
    type: Literal["ldap", "kerberos", "active_directory"]
    name: str = Field(..., min_length=1, max_length=255)
    description: str = ""
    dns_ip: str = ""
    server: str = ""
    domain: str = ""
    user: str = ""
    password: str = ""


class CreateAccessRuleRequest(BaseModel):
    access_to: str = Field(..., min_length=1, max_length=255)  # CephX ID 또는 IP/CIDR
    access_level: Literal["ro", "rw"] = "ro"
    access_type: Literal["cephx", "ip"] = "cephx"
    # ip 타입 전용 NFS 보안 옵션 (기본값이 보안 권장 설정)
    root_squash: bool = True
    sec_flavor: Literal["sys", "krb5", "krb5i", "krb5p"] = "sys"


class UpdateSubnetRequest(BaseModel):
    name: str | None = None
    gateway_ip: str | None = None
    enable_dhcp: bool | None = None


class SubnetPoolRange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: IPvAnyAddress
    end: IPvAnyAddress


class AdminUpdateSubnetRequest(BaseModel):
    """Only fields present in the request change; ``gateway_ip: null`` removes the gateway."""

    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=255)
    gateway_ip: IPvAnyAddress | None = None
    enable_dhcp: bool | None = None
    allocation_pools: list[SubnetPoolRange] | None = Field(default=None, max_length=64)
    dns_nameservers: list[IPvAnyAddress] | None = Field(default=None, max_length=16)
    expected_revision: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _has_change(self):
        changed = self.model_fields_set - {"expected_revision"}
        if not changed:
            raise ValueError("At least one subnet field is required")
        if any(getattr(self, field) is None for field in changed - {"gateway_ip"}):
            raise ValueError("Only gateway_ip may be null")
        return self


class CreateNetworkSubnetSpec(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    cidr: str
    gateway_ip: str | None = None
    enable_dhcp: bool = True


class CreateNetworkRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    subnet: CreateNetworkSubnetSpec | None = None


class CreateSubnetRequest(BaseModel):
    name: str
    cidr: str
    gateway_ip: str | None = None
    enable_dhcp: bool = True


class FloatingIpInfo(BaseModel):
    id: str
    floating_ip_address: str
    fixed_ip_address: str | None = None
    status: str = ""
    port_id: str | None = None
    floating_network_id: str
    project_id: str | None = None
    instance_id: str | None = None
    instance_name: str | None = None
    # Used only for Afterglow's own SSH to a private-only GPU instance; never offer it as an address to connect to.
    management_only: bool = False


class AssociateFipRequest(BaseModel):
    instance_id: str


class CreateFipRequest(BaseModel):
    floating_network_id: str


# ---------------------------------------------------------------------------
# 글로벌 토폴로지
# ---------------------------------------------------------------------------


class TopologyInstance(BaseModel):
    id: str
    name: str
    status: str
    project_id: str | None = None
    network_names: list[str] = []
    ip_addresses: list[dict] = []  # [{addr, type, network_name, network_id, port_id, mac_addr}]
    flavor_name: str | None = None
    image_id: str | None = None
    is_database: bool = False  # Trove DB 인스턴스를 구성하는 Nova 인스턴스 여부


class TopologyRouter(BaseModel):
    id: str
    name: str
    status: str
    external_gateway_network_id: str | None = None
    external_gateway_ips: list[str] = []  # GW 외부 고정 IP 목록 (SNAT IP 포함)
    interface_ips: list[dict] = []  # [{ip_address, subnet_id}] 내부 인터페이스 IP
    is_distributed: bool = False  # DVR 여부
    is_ha: bool = False  # HA 여부
    connected_subnet_ids: list[str] = []
    dvr_subnet_ids: list[str] = []
    project_id: str | None = None
    enable_snat: bool | None = None  # 외부 게이트웨이 SNAT 여부 (게이트웨이 없으면 None)
    routes: list[dict] = []  # [{destination, nexthop}] 정적 경로


class TopologyNetwork(BaseModel):
    id: str
    name: str
    status: str
    is_external: bool = False
    is_shared: bool = False
    project_id: str | None = None
    subnet_details: list[SubnetDetail] = []
    mtu: int | None = None


class AdminTopologyNetwork(TopologyNetwork):
    """관리자 토폴로지 전용 네트워크 — provider 세그먼트 메타데이터 포함."""

    provider_network_type: str | None = None
    provider_segmentation_id: int | None = None
    provider_physical_network: str | None = None
    project_name: str | None = None
    domain_id: str | None = None
    domain_name: str | None = None
    owner_status: str = "unknown_owner"


class TopologyLBMember(BaseModel):
    id: str
    address: str
    protocol_port: int = 0
    status: str = ""
    subnet_id: str | None = None
    pool_id: str
    server_id: str | None = None


class TopologyLBListener(BaseModel):
    id: str
    name: str = ""
    protocol: str = ""
    protocol_port: int = 0
    default_pool_id: str | None = None


class TopologyLoadBalancer(BaseModel):
    id: str
    name: str = ""
    vip_address: str | None = None
    vip_port_id: str | None = None
    vip_subnet_id: str | None = None
    vip_network_id: str | None = None
    provisioning_status: str = ""
    operating_status: str = ""
    project_id: str | None = None
    listeners: list[TopologyLBListener] = []
    members: list[TopologyLBMember] = []


class TopologyData(BaseModel):
    networks: list[TopologyNetwork] = []
    routers: list[TopologyRouter] = []
    instances: list[TopologyInstance] = []
    floating_ips: list[FloatingIpInfo] = []
    load_balancers: list[TopologyLoadBalancer] = []


class AdminTopologyOwner(BaseModel):
    """응답에 나온 프로젝트의 현재 이름과 소속 도메인."""

    project_id: str
    project_name: str | None = None
    domain_id: str | None = None
    domain_name: str | None = None
    owner_status: str = "unknown_owner"


class AdminTopologyData(TopologyData):
    """관리자 토폴로지 응답 — 네트워크에 provider 메타데이터가 추가된다."""

    networks: list[AdminTopologyNetwork] = []
    # Every project that owns a returned resource, including projects without a network of their own.
    owners: list[AdminTopologyOwner] = []


# ---------------------------------------------------------------------------
# Object Storage (Swift)
# ---------------------------------------------------------------------------


class CreateContainerRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)


class ObjectInfo(BaseModel):
    name: str
    bytes: int = 0
    content_type: str = ""
    last_modified: str = ""
    etag: str = ""


class CreateDirectoryRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=1024)


class CopyObjectRequest(BaseModel):
    source: str = Field(..., min_length=1)
    destination: str = Field(..., min_length=1)
    dest_container: str | None = None


class MoveObjectRequest(BaseModel):
    source: str = Field(..., min_length=1)
    destination: str = Field(..., min_length=1)
    dest_container: str | None = None


class RenameObjectRequest(BaseModel):
    source: str = Field(..., min_length=1)
    new_name: str = Field(..., min_length=1)


class BulkDeleteRequest(BaseModel):
    objects: list[str] = Field(..., min_length=1, max_length=1000)
    recursive: bool = False
