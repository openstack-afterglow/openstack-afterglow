# A server that somebody already uses. It has systemd and sshd, but no sudo.
ARG BASE=ubuntu:24.04
FROM $BASE
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -yqq --no-install-recommends \
    systemd systemd-sysv dbus libpam-systemd openssh-server openssh-client curl ca-certificates procps \
    >/dev/null && rm -f /etc/ssh/ssh_host_*key* && ssh-keygen -A
# Only the cgroup of this container is writable; systemd needs that and nothing else of the host.
CMD ["/bin/bash", "-c", "mount -o remount,rw /sys/fs/cgroup && exec /sbin/init"]
