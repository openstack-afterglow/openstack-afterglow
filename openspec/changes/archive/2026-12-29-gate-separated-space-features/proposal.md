# Gate separated-space features (#206)

Refuse HPC reservations and ordinary project/domain administration in personal and account spaces using authoritative native identity. Preserve organization and legacy behavior, personal VM/storage/network use, and system recovery.

## Policy boundary

- Identify an exact domain by the operator's pinned Keystone ID or the server's native kind; look up a project's actual domain. Display labels do not classify resources. Accounts remains an identity home, not a selectable workspace.
- Refuse new access, provisioning, and extensions for stored reservation work from separated spaces. Keep revocation, resource return, and explicit operator recovery. System administrators retain global inventory and ordinary organization/legacy management; deactivation and cleanup retain their existing safeguards.
- Preserve per-user personal project display labels, account enrollment and personal provisioning, workspace selection and creation of a separate organization where the existing policy allows it. Do not apply the gate to ordinary VMs, volumes or networks, VM schedules, or K3s internal GPU capacity holds for VM admission. System-wide account and group operations are not user-facing domain IAM.
- Keep quota summary inventory and old GPU quota request records visible to system administrators. Separated targets expose no quota editors, approval, or related management links; old requests can be rejected.
