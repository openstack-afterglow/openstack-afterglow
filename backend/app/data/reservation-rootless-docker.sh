# Sourced in a subshell by the reservation guest tools installer; uses its safe apt transaction.
rootless_install() {
    local arch code docker_preexisting=0 distro version package
    docker_reason=docker_unsupported
    [[ -r /etc/os-release ]] || return 0
    # shellcheck disable=SC1091
    . /etc/os-release
    distro=$ID; version=$VERSION_ID; code=${VERSION_CODENAME-}
    [[ $distro == ubuntu && ( $version == 22.04 || $version == 24.04 ) ]] || return 0
    arch=$(dpkg --print-architecture)
    [[ $arch == amd64 || $arch == arm64 ]] || return 0
    docker_reason=docker_packages
    if command -v docker >/dev/null || command -v dockerd >/dev/null || [[ -e /run/docker.sock ]] ||
        systemctl cat docker.service docker.socket 2>/dev/null | grep '^# /' >/dev/null; then
        docker_preexisting=1
    fi
    if (( ! docker_preexisting )); then
        docker_reason=docker_repo
        add_repo docker https://download.docker.com/linux/ubuntu/gpg '1500c1f56fa9e26b9b8f42452a553675796ade0807cdce11975eb98170b3a570' \
            "deb [arch=$arch signed-by=/etc/apt/keyrings/afterglow-docker.asc] https://download.docker.com/linux/ubuntu $code stable" \
            download.docker.com/linux/ubuntu || return 1
        docker_reason=docker_packages
        packages=(docker-ce docker-ce-cli containerd.io docker-ce-rootless-extras uidmap dbus-user-session slirp4netns iproute2 procps)
    else
        # A package promising a different engine is not a remediation for an existing install.
        # The engine, its service and its containers stay as they are; only the rootless tools are added.
        docker_reason=docker_preserved
        command -v docker >/dev/null && command -v dockerd >/dev/null || return 0
        packages=(uidmap dbus-user-session slirp4netns iproute2 procps)
        if ! command -v dockerd-rootless.sh >/dev/null || ! command -v rootlesskit >/dev/null; then
            # Ubuntu's docker.io ships no dockerd-rootless.sh. Docker's extras package contains only the rootless
            # components (no daemon, no engine dependency) and can sit next to either engine.
            docker_reason=docker_repo
            add_repo docker https://download.docker.com/linux/ubuntu/gpg '1500c1f56fa9e26b9b8f42452a553675796ade0807cdce11975eb98170b3a570' \
                "deb [arch=$arch signed-by=/etc/apt/keyrings/afterglow-docker.asc] https://download.docker.com/linux/ubuntu $code stable" \
                download.docker.com/linux/ubuntu || return 1
            docker_reason=docker_packages
            timeout 120 apt-get update -o DPkg::Lock::Timeout=0 -o Acquire::Retries=0 -o Acquire::http::Timeout=15 \
                -o Acquire::https::Timeout=15 || :
            local extras
            extras=$(rootless_extras_version) || return 1
            packages+=("docker-ce-rootless-extras=$extras")
        fi
        docker_reason=docker_packages
    fi
    apt_install_missing || return 1
    docker_reason=docker_config
    local tool
    for tool in docker dockerd-rootless.sh rootlesskit newuidmap newgidmap; do command -v "$tool" >/dev/null || return 1; done
    if [[ $version == 24.04 && $(cat /proc/sys/kernel/apparmor_restrict_unprivileged_userns 2>/dev/null) == 1 ]]; then
        local kit profile=/etc/apparmor.d/afterglow-rootlesskit
        kit=$(readlink -f "$(command -v rootlesskit)") || return 1
        [[ $kit == /usr/bin/rootlesskit ]] || return 1
        # Two profiles attached to one path cancel each other, so ours exists only when nobody else has one
        # (the file name differs: usr.bin.rootlesskit on some releases, rootlesskit on DGX OS).
        local other
        other=$(grep -rlsE '^[^#]*/usr/bin/rootlesskit([[:space:]][^#]*)?\{' /etc/apparmor.d |
            grep -v '/afterglow-rootlesskit$' | head -n 1) || :
        if [[ -z $other ]]; then
            printf 'abi <abi/4.0>,\ninclude <tunables/global>\n%s flags=(unconfined) {\n  userns,\n}\n' "$kit" |
                publish "$profile" 0644 || return 1
            apparmor_parser -r "$profile" || return 1
        else
            if [[ -f $profile ]]; then
                apparmor_parser -R "$profile" || :
                unpublish "$profile" || return 1
            fi
            apparmor_parser -r "$other" || return 1
        fi
    fi
    install -d -m 0755 /etc/afterglow-rootless /etc/afterglow-rootless/accounts
    publish /etc/systemd/user/afterglow-docker.service 0644 <<'UNIT' || return 1
[Unit]
Description=Afterglow booking Rootless Docker
ConditionPathExists=/etc/afterglow-rootless/accounts/%u-%U

[Service]
Type=notify
NotifyAccess=all
RuntimeDirectory=afterglow-docker
RuntimeDirectoryMode=0700
Environment=XDG_RUNTIME_DIR=%t/afterglow-docker
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus
Environment=PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
ExecStart=/usr/bin/env dockerd-rootless.sh --host=unix://%t/afterglow-docker/docker.sock --data-root=%h/.local/share/afterglow-docker
Delegate=yes
KillMode=control-group
Restart=on-failure
TimeoutStopSec=15
UNIT
    publish /etc/profile.d/afterglow-rootless.sh 0644 <<'PROFILE' || return 1
# An explicit Docker host or context still wins.
if [ -n "${XDG_RUNTIME_DIR:-}" ] && [ -z "${DOCKER_HOST:-}${DOCKER_CONTEXT:-}" ] &&
    [ -f "/etc/afterglow-rootless/accounts/$(id -un)-$(id -u)" ]; then
    export DOCKER_HOST="unix://$XDG_RUNTIME_DIR/afterglow-docker/docker.sock"
    systemctl --user start --no-block afterglow-docker.service >/dev/null 2>&1 || :
fi
PROFILE
    rootless_user_units || return 1
    # The booking unit has no global enablement: only an enrolled user's own login starts it.
    # Re-read active grants under the same lock used by grant and revoke.
    local access=/var/lib/afterglow-resident-access file user uid bad=0
    if [[ -d $access && ! -L $access ]]; then
        (
            flock -w 30 7 || exit 1
            for file in "$access/"*.reservation; do
                [[ -f $file && ! -L $file ]] || continue
                user=${file##*/}; user=${user%.reservation}
                uid=$(cat "$access/$user.uid" 2>/dev/null) || continue
                [[ $(getent shadow "$user" | cut -d: -f8) != 1 ]] || continue
                /bin/bash "$state/rootless-account.sh" "$user" "$uid" || bad=1
            done
            exit "$bad"
        ) 7>"$access/lock" || return 1
    fi
    if [[ -f $state/rootless-cloud-user ]]; then
        read -r user < "$state/rootless-cloud-user"
        uid=$(id -u -- "$user") || return 1
        /bin/bash "$state/rootless-account.sh" "$user" "$uid" || return 1
    fi
    local gpus
    if ! gpus=$(timeout 8 nvidia-smi -L 2>/dev/null) || [[ $gpus != GPU\ * ]]; then
        if [[ -d /sys/module/nvidia ]] || compgen -G '/dev/nvidia[0-9]*' >/dev/null; then
            docker_reason=docker_gpu_driver
            return 1
        fi
        rootless_check || return 1
        docker_reason=docker_ready
        return 0
    fi
    docker_reason=docker_toolkit_repo
    if ! command -v nvidia-ctk >/dev/null; then
        # Some Spark images already configure this repository. Use the same official upstream, pinned independently.
        add_repo nvidia https://nvidia.github.io/libnvidia-container/gpgkey 'c880576d6cf75a48e5027a871bac70fd0421ab07d2b55f30877b21f1c87959c9' \
            "deb [arch=$arch signed-by=/etc/apt/keyrings/afterglow-nvidia.asc] https://nvidia.github.io/libnvidia-container/stable/deb/$arch /" \
            nvidia.github.io/libnvidia-container/stable/deb || return 1
        docker_reason=docker_toolkit_packages
        packages=(nvidia-container-toolkit)
        protect_driver=1 apt_install_missing || return 1
    fi
    docker_reason=docker_gpu
    # CDI is interpreted by Docker/runc; it doesn't use the legacy NVIDIA runtime or its global no-cgroups flag.
    # Keep the spec out of the rootful engine's default search paths.
    dockerd --help | grep -- '--cdi-spec-dir' >/dev/null || return 1
    timeout 25 nvidia-ctk cdi generate > "$scratch/nvidia.yaml" || return 1
    grep -Eq '^kind: nvidia.com/gpu$' "$scratch/nvidia.yaml" || return 1
    install -d -m 0755 /etc/afterglow-rootless/cdi /etc/systemd/user/afterglow-docker.service.d
    publish /etc/afterglow-rootless/cdi/nvidia.yaml 0644 < "$scratch/nvidia.yaml" || return 1
    publish /etc/systemd/user/afterglow-docker.service.d/10-cdi.conf 0644 <<'UNIT' || return 1
[Service]
ExecStart=
ExecStart=/usr/bin/env dockerd-rootless.sh --host=unix://%t/afterglow-docker/docker.sock --data-root=%h/.local/share/afterglow-docker --feature=cdi=true --cdi-spec-dir=/etc/afterglow-rootless/cdi
UNIT
    install -d -m 0755 /etc/systemd/user/afterglow-user-docker.service.d
    publish /etc/systemd/user/afterglow-user-docker.service.d/10-cdi.conf 0644 <<'UNIT' || return 1
[Service]
ExecStart=
ExecStart=/usr/bin/env dockerd-rootless.sh --host=fd:// --data-root=%h/.local/share/afterglow-docker --feature=cdi=true --cdi-spec-dir=/etc/afterglow-rootless/cdi
UNIT
    docker_reason=docker_gpu
    rootless_check || return 1
    docker_reason=docker_gpu_configured
}

# Existing login accounts (reservation-rootless-users.sh). Nothing changes their default context, DOCKER_HOST or shell
# files, so they keep seeing the system engine. The enabled socket costs one idle listener per enrolled login; the daemon
# starts at the first request to it and, without lingering, ends with the last session. Nothing reloads the system systemd.
rootless_user_units() {
    local wants=/etc/systemd/user/sockets.target.wants
    install -d -m 0755 /etc/afterglow-rootless/users "$wants"
    publish /etc/systemd/user/afterglow-user-docker.socket 0644 <<'UNIT' || return 1
[Unit]
Description=Afterglow opt-in Rootless Docker socket
ConditionPathExists=/etc/afterglow-rootless/users/%u-%U

[Socket]
ListenStream=%t/afterglow-user-docker.sock
SocketMode=0600
UNIT
    publish /etc/systemd/user/afterglow-user-docker.service 0644 <<'UNIT' || return 1
[Unit]
Description=Afterglow opt-in Rootless Docker
ConditionPathExists=/etc/afterglow-rootless/users/%u-%U
Requires=afterglow-user-docker.socket
After=afterglow-user-docker.socket

[Service]
Type=notify
NotifyAccess=all
RuntimeDirectory=afterglow-user-docker
RuntimeDirectoryMode=0700
# Its own runtime directory keeps it apart from a rootless Docker that the user set up.
Environment=XDG_RUNTIME_DIR=%t/afterglow-user-docker
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus
Environment=PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
ExecStart=/usr/bin/env dockerd-rootless.sh --host=fd:// --data-root=%h/.local/share/afterglow-docker
Delegate=yes
KillMode=control-group
Restart=on-failure
TimeoutStopSec=15
UNIT
    publish /etc/afterglow-rootless/README 0644 <<'NOTE' || return 1
Your own rootless Docker (added by Afterglow). No sudo, no docker group.

Your default "docker" is unchanged and still shows the system engine and its containers.

    docker --context rootless info      # this command only
    docker --context rootless run --rm alpine id
    docker context use rootless         # make it your default; back: docker context use default

GPU (if the server has one): add --device nvidia.com/gpu=all (or =0).

If you were already logged in when it was added, run once:
    systemctl --user daemon-reload && systemctl --user start afterglow-user-docker.socket

The daemon starts at the first command and stops when your last session ends. Images and containers stay in
~/.local/share/afterglow-docker and are separate from the system engine. If you already had a context named
"rootless", it was not changed; use
    DOCKER_HOST=unix://$XDG_RUNTIME_DIR/afterglow-user-docker.sock docker info
NOTE
    if [[ ! -e $wants/afterglow-user-docker.socket && ! -L $wants/afterglow-user-docker.socket ]]; then
        ln -s ../afterglow-user-docker.socket "$wants/afterglow-user-docker.socket" || return 1
    fi
}

rootless_extras_version() {
    local installed engine available pick
    installed=$(dpkg-query -W -f='${db:Status-Status} ${Version}' docker-ce 2>/dev/null || :)
    if [[ $installed == 'installed '* ]]; then printf '%s\n' "${installed#installed }"; return 0; fi
    engine=$(dockerd --version | sed -n 's/^Docker version \([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*\).*/\1/p')
    [[ -n $engine ]] || return 1
    # Newest first: the engine's own release, else the newest of its major, else the newest.
    available=$(apt-cache madison docker-ce-rootless-extras | awk '$1 == "docker-ce-rootless-extras" {print $3}') || return 1
    pick=$(grep -F -m 1 ":$engine-" <<< "$available") || pick=$(grep -m 1 ":${engine%%.*}\." <<< "$available") ||
        pick=$(head -n 1 <<< "$available")
    [[ -n $pick ]] || return 1
    printf '%s\n' "$pick"
}

# "Ready" means a booking account can really do it: start the user service as a throwaway account and ask its daemon.
# The result is kept until the engine, kernel, installer or configuration changes.
rootless_check() {
    local digest
    digest=$({
        dockerd --version
        uname -r
        cat "$state/revision" /etc/systemd/user/afterglow-docker.service \
            /etc/systemd/user/afterglow-docker.service.d/10-cdi.conf /etc/afterglow-rootless/cdi/nvidia.yaml 2>/dev/null
    } | sha256sum | cut -d ' ' -f 1)
    [[ $(cat "$state/rootless-verified" 2>/dev/null || :) != "$digest" ]] || return 0
    local user=afterglow-check uid result=1 info=''
    rootless_check_remove "$user" || return 1
    useradd -K UID_MIN=60600 -K UID_MAX=60999 -m -s /usr/sbin/nologin -c 'Afterglow rootless Docker check' "$user" ||
        return 1
    if uid=$(id -u -- "$user") && /bin/bash "$state/rootless-account.sh" "$user" "$uid" &&
        timeout 40 systemctl start "user@$uid.service"; then
        # shellcheck disable=SC2016
        info=$(timeout 90 runuser -u "$user" -- env -C / HOME="/home/$user" XDG_RUNTIME_DIR="/run/user/$uid" \
            DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" bash -c '
                systemctl --user daemon-reload && systemctl --user start afterglow-docker.service &&
                docker --host "unix://$XDG_RUNTIME_DIR/afterglow-docker/docker.sock" info --format "{{json .}}"') &&
            grep -q 'name=rootless' <<< "$info" && result=0
        # Engines that list discovered devices must see the GPUs through CDI.
        if (( ! result )) && [[ -f /etc/afterglow-rootless/cdi/nvidia.yaml ]] && grep -q '"DiscoveredDevices"' <<< "$info"; then
            grep -q 'nvidia.com/gpu' <<< "$info" || result=1
        fi
        if (( result )); then
            journalctl --no-pager -n 30 "_UID=$uid" >&2 || :
        fi
    fi
    rootless_check_remove "$user" || return 1
    (( ! result )) || return 1
    printf '%s\n' "$digest" > "$state/rootless-verified"
}

rootless_check_remove() {
    local user=$1 uid entry
    entry=$(getent passwd "$user") || return 0
    # Never touch an account of this name that Afterglow did not create.
    [[ $(cut -d: -f5 <<< "$entry") == 'Afterglow rootless Docker check' ]] || return 1
    uid=$(cut -d: -f3 <<< "$entry")
    timeout 40 systemctl stop "user@$uid.service" || :
    pkill -KILL -u "$uid" || :
    rm -f -- "/etc/afterglow-rootless/accounts/$user-$uid"
    local i
    for i in 1 2 3 4 5 6 7 8 9 10; do
        userdel -r "$user" 2>/dev/null && return 0
        getent passwd "$user" >/dev/null || return 0
        sleep 1
    done
    return 1
}

publish() {
    local path=$1 mode=$2 marker candidate=$scratch/publish digest
    marker=$state/rootless-owned/${path//\//_}
    cat > "$candidate" || return 1
    digest=$(hash_file "$candidate") || return 1
    if [[ -e $path || -L $path ]]; then
        [[ -f $path && ! -L $path && -f $marker && $(hash_file "$path") == "$(cat "$marker")" ]] || return 1
        if [[ $digest == "$(cat "$marker")" ]]; then return 0; fi
    fi
    # Same-filesystem publication, never follow a symlink or claim an unmarked existing file.
    local stage
    stage=$(mktemp "${path%/*}/.afterglow.XXXXXXXX") || return 1
    if ! install -m "$mode" "$candidate" "$stage" ||
        ! { if [[ -f $marker && -f $path ]]; then mv -fT "$stage" "$path"; else ln -T "$stage" "$path"; fi; }; then
        rm -f -- "$stage"
        return 1
    fi
    rm -f -- "$stage"
    printf '%s\n' "$digest" > "$marker"
}

unpublish() {
    local path=$1 marker=$state/rootless-owned/${1//\//_}
    [[ -f $marker && -f $path && ! -L $path && $(hash_file "$path") == "$(cat "$marker")" ]] || return 0
    rm -f -- "$path" "$marker"
}

# A second entry for the same repository with another Signed-By breaks every apt command on the host.
repo_configured() {
    local match=$1 own=$2 file
    for file in /etc/apt/sources.list /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources; do
        [[ -f $file && $file != "$own" ]] || continue
        ! grep -qiE '^Enabled:[[:space:]]*no' "$file" || continue
        if grep -vE '^[[:space:]]*#' "$file" | grep -F -- "$match" >/dev/null; then return 0; fi
    done
    return 1
}

add_repo() {
    local name=$1 url=$2 digest=$3 line=$4 match=$5
    if repo_configured "$match" "/etc/apt/sources.list.d/afterglow-$name.list"; then
        unpublish "/etc/apt/sources.list.d/afterglow-$name.list" || return 1
        unpublish "/etc/apt/keyrings/afterglow-$name.asc"
        return
    fi
    install -d -m 0755 /etc/apt/keyrings
    curl --disable --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
        --connect-timeout 10 --max-time 25 "$url" -o "$scratch/key.asc" || return 1
    [[ $(hash_file "$scratch/key.asc") == "$digest" ]] || return 1
    publish "/etc/apt/keyrings/afterglow-$name.asc" 0644 < "$scratch/key.asc" || return 1
    printf '%s\n' "$line" | publish "/etc/apt/sources.list.d/afterglow-$name.list" 0644
}
