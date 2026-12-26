# admin-error-instance-recovery Specification

## Purpose
Let system administrators find every ERROR instance, see a safe recovery plan for each, recover only plans that pass server-side safety checks, and follow the recorded attempts.

## Requirements
### Requirement: Recovery is refused where an in-place restart cannot succeed
Recovery analysis SHALL require that Nova assigned the instance to a compute host, that the host has exactly one `up`, not forced-down `nova-compute` service, and, for GPU flavors, that Placement holds every GPU kind and count the flavor requests on the current compute node's provider tree only, with no other GPU kind. A confirmed failure SHALL select a manual scenario (`scheduling_failed`, `host_down`, `gpu_unavailable`) with no executable steps; an unreadable condition SHALL block execution without claiming that scenario.

#### Scenario: GPU allocation was lost or only partly retained
- **WHEN** an ERROR GPU instance requesting two GPUs holds one, holds another GPU kind, or holds its GPU on a different host
- **THEN** analysis reports `gpu_unavailable`, `auto_executable` is false, and execution sends no Nova reset or reboot

#### Scenario: Source compute service cannot be identified
- **WHEN** the instance host's `nova-compute` service cannot be read or identified uniquely
- **THEN** execution is blocked but the scenario is not reported as `host_down`

### Requirement: Administrators can review and batch-recover all ERROR instances
The system SHALL list ERROR instances across all projects (bounded, with a truncation flag) with each fresh plan and the latest recorded recovery attempt, isolating a failed analysis to its own item. Batch recovery SHALL require explicit acknowledgement, run only executable plans sequentially through the single-instance recovery endpoint (server-side re-analysis, lock, audit), and report each outcome; a changed plan or concurrent recovery SHALL be reported as skipped.

#### Scenario: Plan changed between listing and execution
- **WHEN** an executable plan no longer matches the fresh server-side analysis at execution time
- **THEN** nothing is sent to Nova for that instance and it is shown as skipped

### Requirement: Recovery attempts are traceable
The system SHALL return recorded recovery attempts for an instance, newest first, including outcome, scenario, observed Nova status and step results, and SHALL report the history as unavailable rather than empty when the activity store cannot be read.

#### Scenario: Activity store unavailable
- **WHEN** the activity store cannot be read
- **THEN** the history endpoint responds 503 and the list marks history as unavailable
