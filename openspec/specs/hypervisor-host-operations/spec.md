# hypervisor-host-operations Specification

## Purpose
TBD - created by archiving change hypervisor-host-scheduling-relocation. Update Purpose after archive.
## Requirements
### Requirement: Admin can change compute scheduling state without changing host liveness
The system SHALL let a system administrator enable or disable only the `nova-compute` service associated with a selected hypervisor. Disabling SHALL require a reason; changing service status SHALL NOT change the host's `up/down` state or automatically move workloads. The list and detail views SHALL distinguish liveness from scheduling.

#### Scenario: Disable a live compute host
- **WHEN** a system administrator confirms disabling an `up/enabled` hypervisor and provides a nonblank reason
- **THEN** the matching `nova-compute` service becomes disabled, the reason is retained, the view refreshes, and workloads remain in place until a separate operation is requested

#### Scenario: Unauthorized or mismatched service
- **WHEN** a non-admin requests service control or a selected hypervisor has no matching `nova-compute` service
- **THEN** no Nova service state is changed and the operation reports the appropriate denial or missing-service error

### Requirement: Admin can request migration of all instances on a live disabled host
The system SHALL expose a separate confirmed whole-host migration action only for `up/disabled` source hosts. It SHALL enumerate all current source instances, request live migration for eligible active instances and cold migration for eligible stopped instances, and report each requested, skipped, or failed operation without claiming completion.

#### Scenario: Host contains more than one API page of instances
- **WHEN** a system administrator confirms a whole-host migration on an `up/disabled` hypervisor whose instances span multiple Nova pages
- **THEN** every page is processed and each current source instance has a visible per-instance outcome

#### Scenario: Source is not eligible
- **WHEN** a migration request targets an enabled or down host
- **THEN** the server rejects the whole-host operation without dispatching instance migrations

### Requirement: Evacuating a down host requires fencing acknowledgement
The system SHALL expose whole-host evacuation for `down` source hosts only after the administrator confirms that the source is fenced. It SHALL NOT infer fencing from Nova heartbeat state, force Nova `forced_down`, or imply an accepted evacuation request has completed.

#### Scenario: Down host is not confirmed fenced
- **WHEN** a system administrator attempts whole-host evacuation without explicitly acknowledging source fencing
- **THEN** no evacuation is submitted and the risk is explained

#### Scenario: Fenced down host has eligible and ineligible instances
- **WHEN** an administrator confirms fencing and evacuation for a down hypervisor with mixed instance states
- **THEN** eligible instances receive individual evacuation requests, unsupported or stale instances are skipped, failures are shown per instance, and accepted requests are labeled as pending relocation rather than completion

### Requirement: Whole-host relocation reserves verified target capacity before dispatch
Before dispatching any evacuation or drain request, the system SHALL plan every source instance against fresh capacity of healthy, enabled target hosts and reserve each planned placement before planning the next. Capacity SHALL include vCPU and RAM from Placement (allocation ratio and reserved applied), local disk only where the target reports `DISK_GB` inventory, and exact compatible free GPU devices. Volume-backed instances SHALL NOT count root-disk demand, while the flavor's local ephemeral disk SHALL always count. Planning order SHALL be deterministic: GPU workloads, then ACTIVE workloads, then smaller normalized footprint, then server ID. An instance without a fitting target SHALL be skipped with a reason and SHALL NOT receive a Nova request.

#### Scenario: GPU instance has no compatible free device
- **WHEN** a fenced evacuation or drain includes a GPU instance and no healthy enabled target has a free device of the same type
- **THEN** that instance is reported as skipped with `gpu_unavailable` and no Nova evacuate or migrate request is sent for it

#### Scenario: Remaining capacity cannot hold every instance
- **WHEN** the summed demand of source instances exceeds the remaining capacity of healthy targets
- **THEN** instances are placed in priority order until capacity is exhausted, the rest are skipped with `insufficient_capacity`, and each planned request names its reserved target host

#### Scenario: Healthy-host drain
- **WHEN** an administrator drains an `up/disabled` host
- **THEN** non-GPU ACTIVE instances request live migration and GPU or SHUTOFF instances request cold migration to their planned target host

### Requirement: Live migration only targets hosts with the same CPU model
The system SHALL request live migration only when the source and target hypervisors report the same libvirt CPU model. When the models differ or either is unknown, the system SHALL request cold migration to the chosen target instead and report that change. A single-instance live migration without an explicit target SHALL be planned by the system against verified capacity, GPU and CPU model rather than delegated to the scheduler, and SHALL send no Nova request when no target fits.

#### Scenario: Explicit target with a different CPU generation
- **WHEN** an administrator requests live migration of an instance to a host whose CPU model differs from the source host
- **THEN** a cold migration to that host is requested and the response reports `mode: cold` with reason `cpu_model_mismatch`

#### Scenario: Drain with mixed CPU generations
- **WHEN** a host drain plans a running non-GPU instance and both same-model and other-model targets have capacity
- **THEN** the same-model target is chosen for live migration; only when no same-model target fits is a cold migration to another model planned

### Requirement: Relocation results distinguish acceptance from completion
After a drain or evacuation, the system SHALL re-read each requested instance from Nova and report it as pending, moved, moved with resize confirmation needed (`VERIFY_RESIZE`), failed (`ERROR`) or unknown, and SHALL NOT present an accepted request as a completed move.

#### Scenario: Cold-migrated instance awaits confirmation
- **WHEN** a requested instance reaches `VERIFY_RESIZE` on another host
- **THEN** its result shows that it moved and needs resize confirmation, and polling stops for it

#### Scenario: Nova rolls a failed migration back to the source host
- **WHEN** a requested instance is ACTIVE on the source host with no task and its newest migration record created after the request is `error`, `failed` or `cancelled`
- **THEN** its result shows the move failed instead of moving
