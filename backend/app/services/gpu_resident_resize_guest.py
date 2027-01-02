"""Guest preparation for a resident server replacement, over the existing pinned management SSH.

The replacement server has a new instance ID. cloud-init would therefore treat its first boot as a new machine:
delete and regenerate the SSH host keys, run the user, password, mount and network modules again. Everything those
modules once configured is already on the boot disk, so the guest is told to skip cloud-init entirely *before* it is
stopped. No configuration is sent through the replacement server, and a changed host key remains an error.
"""

import shlex

from app.services import gpu_resident_ssh

# 71: the pinned key is not a persistent file on the boot disk. 73: this cloud-init would ignore the marker.
# 74: an fstab entry pulls cloud-init into the boot. Nothing has been changed in the guest in any of these cases.
PREPARE = r"""set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 022
root=${AFTERGLOW_TEST_ROOT:-}
read -r type blob _ <<<"$1"
found=
for public in "$root"/etc/ssh/ssh_host_*_key.pub; do
    [[ -f $public && -s ${public%.pub} ]] || continue
    read -r have_type have_blob _ <"$public"
    if [[ $have_type == "$type" && $have_blob == "$blob" ]]; then found=1; fi
done
[[ $found && $(stat -c %d "$root/etc/ssh") == $(stat -c %d "$root/") ]] || exit 71
if [[ ! -d $root/etc/cloud ]] && ! command -v cloud-init >/dev/null; then exit 0; fi
[[ -d $root/etc/cloud && ! -L $root/etc/cloud ]] || exit 73
[[ $(stat -c %d "$root/etc/cloud") == $(stat -c %d "$root/") ]] || exit 73
[[ -d $root/run/systemd/system && ! -e $root/etc/cloud/cloud-init.enabled ]] || exit 73
if grep -Eq '(^| )cloud-init=enabled( |$)' "$root/proc/cmdline"; then exit 73; fi
honoured=
for unit in "$root"/{usr/,}lib/systemd/system-generators/cloud-init-generator \
    "$root"/{usr/,}lib/systemd/system/cloud-init*.service; do
    if [[ -f $unit ]] && grep -q '/etc/cloud/cloud-init\.' "$unit"; then honoured=1; fi
done
[[ $honoured ]] || exit 73
if grep -Eq '^[^#]*cloud-init' "$root/etc/fstab"; then exit 74; fi
mkdir -p -- "$root/etc/cloud/cloud.cfg.d"
# Second line of defence if an administrator later removes the marker: keep the existing host keys.
keep=$root/etc/cloud/cloud.cfg.d/99-afterglow-resident-resize.cfg
printf 'ssh_deletekeys: false\npreserve_hostname: true\n' >"$keep.new"
mv -fT -- "$keep.new" "$keep"
marker=$root/etc/cloud/cloud-init.disabled
printf 'Disabled by Afterglow: this disk moved to a new instance and is already configured.\n' >"$marker.new"
mv -fT -- "$marker.new" "$marker"
sync "$keep" "$marker" "$root/etc/cloud" "$root/etc/cloud/cloud.cfg.d"
"""

# Mounts only what the guest's own fstab already describes; it never creates or repairs a file system.
VERIFY = r"""set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
for path in "$@"; do
    mountpoint -q -- "$path" || mount -- "$path"
done
"""


def _command(script: str, *arguments: str) -> str:
    return shlex.join(["sudo", "-n", "/bin/bash", "-c", script, "bash", *arguments])


async def prepare(resident) -> int:
    return await gpu_resident_ssh.run_status(resident, resident.floating_ip, _command(PREPARE, resident.ssh_host_key))


async def verify(resident, mounts: list[str]) -> int:
    return await gpu_resident_ssh.run_status(resident, resident.floating_ip, _command(VERIFY, *mounts))
