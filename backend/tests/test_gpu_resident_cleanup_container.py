"""The end of the management on a machine with real accounts, sshd, sudo and systemd: it is as it was before."""

import difflib
import json
import shlex
import time
from uuid import uuid4

import pytest

from app.services import gpu_access, gpu_external_servers, gpu_resident_ssh, gpu_shared_volume_guest
from app.services import gpu_resident_cleanup_guest as cleanup
from app.services.gpu_resident_access_guest import CONFIG_TEXT
from tests.resident_guest_machine import PEOPLE, SNAPSHOT, machine, needs_docker  # noqa: F401 - machine is a fixture

pytestmark = needs_docker
DOMAIN = "domain-1"
OWN = gpu_resident_ssh.management_account(DOMAIN)
LATER = "20990101000000Z"
# The first time each place is reached, the whole job dies there without any chance to clean up.
CRASH = """mark() {
    local place="${BASH_LINENO[0]} ${FUNCNAME[1]} $user"
    if ! grep -qxF -- "$place" /w/crashed 2>/dev/null; then echo "$place" >> /w/crashed; kill -9 $$; fi
}
"""


class Afterglow:
    """What the service does, over the same kind of login."""

    def __init__(self, machine, account=OWN):  # noqa: F811
        self.machine, self.account, self.id = machine, account, str(uuid4())
        self.key = machine.public("manager")
        self.script = cleanup.SCRIPT

    def setup(self):
        commands = gpu_external_servers.setup_command(self.account, self.key)
        # As a person with sudo, twice because people do that.
        for _ in range(2):
            done = self.machine.ssh("person1", "people", "bash -s", stdin="set -e\n" + commands)
            assert done.returncode == 0, done.stderr

    def access(self, *arguments, key=None):
        stdin = self.machine.shell(f"cat /w/{key}.pub") if key else ""
        command = gpu_resident_ssh.root_script(gpu_resident_ssh.ACCESS_SCRIPT, *arguments)
        return self.machine.ssh(self.account, "manager", command, stdin=stdin).returncode

    def grant(self, user, key):
        booking = str(uuid4())
        assert self.access("grant", user, booking, LATER, "", key=key) == 0
        return booking

    def send(self, *arguments):
        command = gpu_resident_ssh.root_script(self.script, *arguments)
        done = self.machine.ssh(self.account, "manager", command)
        return cleanup.parse(done.stdout.encode()) if done.returncode == 0 else None

    def own(self):
        return str(int(self.account == OWN))

    def inspect(self):
        return self.send("inspect", self.account, self.own(), cleanup.key_blob(self.key))

    def start(self, attempt=1, homes=0, login=""):
        return self.send(
            "start", self.id, str(attempt), self.account, self.own(), str(homes), cleanup.key_blob(self.key), login
        )

    def clean(self, **options):
        for _ in range(400):
            state = self.start(**options)
            if state and state["phase"] != "running":
                return state
            time.sleep(0.3)
        raise AssertionError("the first stage does not end")

    def finish(self):
        state = self.send("finish", self.id)
        assert state and state["phase"] == "finishing", state

    def refused(self, seconds=60):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            done = self.machine.ssh(self.account, "manager", "true")
            if "Permission denied" in done.stderr:
                return True
            time.sleep(0.5)
        print(
            done,
            self.machine.shell(
                "systemctl list-jobs; systemctl status 'afterglow*' ssh --no-pager; journalctl -b -u afterglow-disconnect --no-pager | tail -n 40"
            ),
        )
        return False

    def gone(self, seconds=30):
        """The unit removes itself right after the login."""
        deadline = time.monotonic() + seconds
        left = "ls -d /var/lib/afterglow* /etc/systemd/system/afterglow* /etc/systemd/system/*/afterglow* 2>/dev/null; true"
        while (found := self.machine.shell(left)) and time.monotonic() < deadline:
            time.sleep(0.5)
        return not found


def same(before, after, *, except_for=()):
    changed = [
        line
        for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0)
        if line[:1] in "+-" and line[:3] not in ("+++", "---") and not any(text in line for text in except_for)
    ]
    assert not changed, "\n".join(changed[:60])


KEPT_HOMES = ("/home/afterglow-kept", "+/home drwx")


def snapshot(machine):  # noqa: F811
    machine.shell("rm -rf /run/sudo/ts; sleep 0.2")
    return machine.shell(SNAPSHOT)


def precreated(machine):  # noqa: F811
    """Somebody made this domain's account before Afterglow did, and a colleague uses it too. No newline at the end."""
    machine.shell(
        f"""useradd --create-home --shell /bin/bash {OWN}
        install -d -m 750 -o {OWN} -g {OWN} /home/{OWN}/.ssh
        printf '%s' "$(cat /w/colleague.pub)" > /home/{OWN}/.ssh/authorized_keys
        chown {OWN}: /home/{OWN}/.ssh/authorized_keys; chmod 640 /home/{OWN}/.ssh/authorized_keys"""
    )


def test_a_server_with_a_shared_precreated_account_is_as_it_was(machine):  # noqa: F811
    precreated(machine)
    before = snapshot(machine)
    # A person works on the server the whole time.
    machine.shell(
        "setsid -f ssh -F none -o StrictHostKeyChecking=no -i /w/people person5@127.0.0.1 'sleep 7777' </dev/null >/dev/null 2>&1; sleep 1"
    )
    afterglow = Afterglow(machine)
    afterglow.setup()
    afterglow.grant("alice", "alice")
    booking = afterglow.grant("bob", "bob")
    assert machine.works("alice", "alice") and machine.works("bob", "bob")
    machine.ssh(
        "alice",
        "alice",
        "mkdir -p data; echo result > data/file; ln -s /mnt/afterglow/alice/set data/set; echo mine > private",
    )
    machine.ssh("alice", "alice", "setsid -f sleep 8888 >/dev/null 2>&1 </dev/null")
    assert afterglow.access("revoke", "bob", booking) == 0

    seen = afterglow.inspect()
    assert (seen["phase"], seen["management"], seen["reason"]) == ("inspected", "keep", "existing")
    assert sorted(seen["accounts"]) == ["alice", "bob"]
    assert set(PEOPLE) <= set(seen["logins"]) and not {"alice", "bob", OWN} & set(seen["logins"])

    done = afterglow.clean()
    assert done["phase"] == "cleaned", done
    assert {"what": "home", "name": "alice", "path": done["kept"][0]["path"]} == done["kept"][0]
    homes = {item["name"]: item["path"] for item in done["kept"] if item["what"] == "home"}
    assert set(homes) == {"alice", "bob"}
    assert not machine.works("alice", "alice")
    assert machine.shell("pgrep -f 'sleep 8888' || echo none").strip() == "none"
    # Still managed: the second stage has not been asked for.
    assert afterglow.inspect()["accounts"] == []
    assert afterglow.clean() == done  # Asking again only reports.
    afterglow.finish()
    assert afterglow.refused() and afterglow.gone()

    same(before, snapshot(machine), except_for=("/home/afterglow-kept",))
    assert machine.works(OWN, "colleague")
    assert all(machine.works(person, "people") for person in PEOPLE)
    assert machine.shell("pgrep -u person5 -f 'sleep 7777' >/dev/null && echo open").strip() == "open"
    facts = machine.shell(
        f"stat -c '%U %a' {homes['alice']} /home/afterglow-kept; cat {homes['alice']}/private; ls {homes['alice']}/data"
    )
    assert facts.splitlines() == ["root 700", "root 700", "mine", "file", "set"]
    assert "Permission denied" in machine.shell(f"runuser -u person1 -- ls {homes['alice']} 2>&1; true")


def test_an_account_that_afterglow_made_goes_and_every_step_can_be_interrupted(machine):  # noqa: F811
    machine.shell("mkdir -p -m 711 /mnt/afterglow/alice/set /mnt/afterglow/bob; mkdir -p /etc/ocfs2")
    before = snapshot(machine)
    afterglow = Afterglow(machine)
    afterglow.setup()
    afterglow.script = cleanup.SCRIPT.replace("mark() { :; }\n", CRASH)
    assert afterglow.script != cleanup.SCRIPT
    afterglow.grant("alice", "alice")
    booking = afterglow.grant("bob", "bob")
    assert afterglow.access("revoke", "bob", booking) == 0
    # What a data volume, a borrowed volume and an interrupted package operation can leave behind.
    machine.shell(
        r"""mkdir -p -m 711 /mnt/afterglow/alice/set /mnt/afterglow/bob
        echo 'UUID=0b8f5f1c-0000-4000-8000-000000000000 /mnt/afterglow/alice/set ext4 defaults,nofail,nosuid,nodev 0 2' | tee -a /etc/fstab > /var/lib/afterglow-resident-access/0b8f5f1c-0000-4000-8000-000000000000.fstab
        d=/var/lib/afterglow-resident-packages/0b8f5f1c-0000-4000-8000-000000000001
        mkdir -p $d; echo cron > $d/holds; : > $d/held; apt-mark hold cron >/dev/null
        echo '# Runs as a systemd unit. Deliberately without ``set -e``: every path must end in a result.' > $d/job
        : > /run/afterglow-resident-volumes.lock
        mkdir -p /var/lib/afterglow-shared-volumes /etc/ocfs2
        printf 'node:\n\tcluster = afterglow\n\ncluster:\n\tnode_count = 1\n\theartbeat_mode = local\n\tname = afterglow\n' > /etc/ocfs2/cluster.conf
        cp /etc/ocfs2/cluster.conf /var/lib/afterglow-shared-volumes/cluster.conf
        printf 'table inet afterglow_shared { chain input { type filter hook input priority -10; policy accept;\ntcp dport 7777 drop\n}\n}\n' | nft -f -
        nft -s list table inet afterglow_shared > /var/lib/afterglow-shared-volumes/firewall
        """
    )
    assert afterglow.inspect()["management"] == "delete"
    done = afterglow.clean()
    assert done["phase"] == "cleaned", done
    removed = {item["what"] for item in done["removed"]}
    assert removed >= {"account", "fstab", "package_holds", "firewall", "cluster_config", "sshd_config", "access_state"}
    afterglow.finish()
    assert afterglow.refused(seconds=200) and afterglow.gone(seconds=60)
    crashes = machine.shell("cat /w/crashed").splitlines()
    assert len(crashes) >= 25 and {"final", "delete_management", "remove_account", "keep_home", "clean_sshd"} <= {
        line.split()[1] for line in crashes
    }, crashes
    same(before, snapshot(machine), except_for=("/home/afterglow-kept",))
    assert machine.shell("ls /home/afterglow-kept").split() == sorted(
        item["path"].rsplit("/", 1)[1] for item in done["kept"] if item["what"] == "home"
    )


def test_a_power_cut_during_the_last_stage(machine):  # noqa: F811
    before = snapshot(machine)
    afterglow = Afterglow(machine)
    afterglow.setup()
    afterglow.grant("alice", "alice")
    # The manager's login is gone but cleanup has not completed: the boot unit must resume it.
    slow = "mark() { if [[ ${FUNCNAME[1]} == final && ! -e /w/hit ]]; then : > /w/hit; sync; sleep 600; fi; }\n"
    afterglow.script = cleanup.SCRIPT.replace("mark() { :; }\n", slow)
    assert afterglow.clean()["phase"] == "cleaned"
    afterglow.finish()
    for _ in range(60):
        if machine.shell("ls /w/hit 2>/dev/null; true"):
            break
        time.sleep(0.5)
    else:
        pytest.fail("the final stage did not reach the interruption point")
    assert not machine.works(afterglow.account, "manager")
    assert (
        machine.shell("test -f /etc/systemd/system/afterglow-disconnect.service && echo pending").strip() == "pending"
    )
    machine.restart()
    assert afterglow.refused() and afterglow.gone()
    same(before, snapshot(machine), except_for=("/home/afterglow-kept", "MainPID"))


def test_another_account_keeps_everything_but_our_key(machine):  # noqa: F811
    machine.shell(f"rm -f /etc/ssh/sshd_config.d/none; useradd -m -s /bin/bash {OWN}x")
    before = snapshot(machine)
    afterglow = Afterglow(machine, "person7")
    afterglow.setup()
    afterglow.grant("alice", "alice")
    machine.shell("useradd --create-home --shell /bin/bash carol; userdel -r carol")
    assert afterglow.inspect()["reason"] == "named"
    assert afterglow.clean(homes=1)["phase"] == "cleaned"
    afterglow.finish()
    assert afterglow.refused() and afterglow.gone()
    same(before, snapshot(machine))  # The home was deleted because the manager asked for it.
    assert machine.works("person7", "people")


def test_what_stops_it_and_what_it_leaves_alone(machine):  # noqa: F811
    afterglow = Afterglow(machine)
    afterglow.setup()
    afterglow.grant("alice", "alice")
    afterglow.grant("bob", "bob")
    # A mounted volume: nothing at all is touched.
    machine.shell("mkdir -p /mnt/afterglow/alice/set; mount -t tmpfs none /mnt/afterglow/alice/set")
    assert "data_attached" in afterglow.inspect()["busy"]
    refused = afterglow.clean()
    assert (refused["phase"], refused["code"], refused["removed"]) == ("failed", "data_attached", [])
    assert machine.works("alice", "alice")
    machine.shell("umount /mnt/afterglow/alice/set")
    # A configuration that the administrator broke meanwhile: no reload, and it can be repeated afterwards.
    machine.shell("echo 'Nonsense yes' > /etc/ssh/sshd_config.d/99-broken.conf")
    refused = afterglow.clean(attempt=2)
    assert (refused["phase"], refused["code"]) == ("failed", "sshd_broken")
    assert machine.shell("ls /etc/ssh/sshd_config.d | grep -c afterglow").strip() == "2"
    machine.shell("rm /etc/ssh/sshd_config.d/99-broken.conf")
    # An administrator replaced this account by one of the same name.
    machine.shell(
        """echo 'b' > /etc/ssh/keep; useradd --create-home --shell /bin/bash bob2
        useradd --create-home --shell /bin/bash dora; echo 4242 > /var/lib/afterglow-resident-access/dora.uid"""
    )
    done = afterglow.clean(attempt=3, login=machine.public("new"))
    assert done["phase"] == "failed" and done["code"] == "login_refused"  # No account of the image to give it to.
    machine.shell("useradd --create-home --shell /bin/bash ubuntu 2>/dev/null; true")
    done = afterglow.clean(attempt=4, login=machine.public("new"))
    assert done["phase"] == "cleaned", done
    assert {"what": "account", "name": "dora"} in done["kept"] and {"what": "login_key", "name": "ubuntu"} in done[
        "kept"
    ]
    assert machine.shell("id -un dora; stat -c %U /home/dora").split() == ["dora", "dora"]
    assert machine.works("ubuntu", "new") and "ubuntu" in done["logins"]
    # Two accounts with one number, or another key: the account is not provably ours alone.
    machine.shell(f"cat /w/colleague.pub >> /home/{OWN}/.ssh/authorized_keys")
    assert afterglow.inspect()["reason"] == "other_keys"
    afterglow.finish()
    assert afterglow.refused() and afterglow.gone()
    assert machine.works(OWN, "colleague")
    assert machine.shell(f"ls /etc/sudoers.d | grep -c {OWN}; true").strip() == "0"


def test_the_manual_command_does_the_same(machine):  # noqa: F811
    before = snapshot(machine)
    afterglow = Afterglow(machine)
    afterglow.setup()
    afterglow.grant("alice", "alice")
    command = gpu_external_servers.cleanup_command(DOMAIN, OWN, afterglow.key)
    itself = machine.ssh(OWN, "manager", "bash -s", stdin=command + "\n")
    assert itself.returncode == 1 and machine.works("alice", "alice")
    for expected in ("Done.", ""):  # A second run finds nothing and harms nothing.
        done = machine.ssh("person1", "people", "bash -s", stdin=command + "\n")
        assert done.returncode == 0, done.stderr
        assert expected in done.stdout
    assert not machine.works(OWN, "manager")
    same(before, snapshot(machine), except_for=("/home/afterglow-kept",))


@pytest.mark.parametrize("replaced_home", [False, True])
def test_an_instance_that_cloud_init_set_up(machine, replaced_home):  # noqa: F811
    """As on a managed instance: cloud-init made the account and wrote both sudo rules into one file."""
    machine.shell(
        f"""id ubuntu >/dev/null 2>&1 || useradd --create-home --shell /bin/bash ubuntu
        useradd --create-home --comment "Afterglow GPU reservation" --shell /bin/bash {OWN}
        install -d -m 700 -o {OWN} -g {OWN} /home/{OWN}/.ssh
        install -m 600 -o {OWN} -g {OWN} /w/manager.pub /home/{OWN}/.ssh/authorized_keys
        printf '# Created by cloud-init\\n\\n# User rules for ubuntu\\nubuntu ALL=(ALL) NOPASSWD:ALL\\n\\n# User rules for {OWN}\\n{OWN} ALL=(ALL) NOPASSWD:ALL\\n' > /etc/sudoers.d/90-cloud-init-users
        chmod 440 /etc/sudoers.d/90-cloud-init-users
        for n in $(seq 11); do userdel -r person$n 2>/dev/null; done; rm -f /etc/sudoers.d/person1
        mkdir -p /root/.ssh; printf 'no-pty,command="echo Please login as ubuntu" %s\\n' "$(cat /w/people.pub)" > /root/.ssh/authorized_keys"""
    )
    afterglow = Afterglow(machine)
    cloud_config = json.loads(gpu_access.resident_management_userdata(OWN, afterglow.key).split("\n", 1)[1])
    machine.shell(shlex.join(cloud_config["runcmd"][0]))
    if replaced_home:
        machine.shell(
            f"mv /home/{OWN} /home/{OWN}-initial; cp -a /home/{OWN}-initial /home/{OWN}; echo keep > /home/{OWN}/existing"
        )
    afterglow.own = lambda: "2"
    seen = afterglow.inspect()
    # Nobody else could log in: the key that cloud images refuse for root does not count.
    assert (seen["logins"], seen["default_user"], seen["management"]) == ([], "ubuntu", "delete")
    done = afterglow.clean(login=machine.public("new"))
    assert done["logins"] == ["ubuntu"]
    afterglow.finish()
    assert afterglow.refused() and afterglow.gone()
    rules = machine.shell("cat /etc/sudoers.d/90-cloud-init-users; visudo -cq && echo valid")
    assert OWN not in rules and "ubuntu ALL=(ALL) NOPASSWD:ALL" in rules and rules.endswith("valid\n")
    assert machine.ssh("ubuntu", "new", "sudo -n id -u").stdout.strip() == "0"
    assert machine.shell(f"getent passwd {OWN}; true") == ""
    if replaced_home:
        assert machine.shell(f"cat /home/{OWN}/existing").strip() == "keep"
    else:
        assert machine.shell(f"ls -d /home/{OWN} 2>/dev/null; true") == ""


def test_names_do_not_prove_ownership(machine):  # noqa: F811
    afterglow = Afterglow(machine)
    afterglow.setup()
    afterglow.grant("alice", "alice")
    machine.shell(
        """set -e
        useradd --create-home --shell /bin/bash carol
        touch /var/lib/afterglow-resident-access/carol.creating
        useradd --create-home --shell /bin/bash dora
        id -u dora > /var/lib/afterglow-resident-access/dora.uid
        mv /home/alice /home/alice-original
        install -d -o alice -g alice /home/alice
        echo preexisting >/home/alice/keep
        mkdir -p /etc/ocfs2 /mnt/afterglow/admin /var/lib/afterglow-shared-volumes
        echo '# administrator SSH settings' >/etc/ssh/sshd_config.d/90-afterglow-resident-carol.conf
        echo 'keep' >/etc/ssh/afterglow-resident-keys/carol
        echo unrelated >/etc/ocfs2/cluster.conf.new
        printf 'cluster:\n\tname = afterglow\n' >/etc/ocfs2/cluster.conf
        echo 'UUID=0b8f5f1c-0000-4000-8000-000000000000 /mnt/afterglow/admin/disk ext4 defaults,nofail,nosuid,nodev 0 2' >>/etc/fstab
        nft add table inet afterglow_shared
        """
    )
    paths = (
        "/home/alice/keep /etc/ssh/sshd_config.d/90-afterglow-resident-carol.conf "
        "/etc/ssh/afterglow-resident-keys/carol /etc/ocfs2/cluster.conf{,.new} /etc/fstab"
    )
    before = machine.shell(f"sha256sum {paths}; ls -ld /mnt/afterglow/admin; nft -s list table inet afterglow_shared")
    state = afterglow.clean(homes=1)
    assert state["phase"] == "cleaned", state
    assert {"what": "account", "name": "carol"} in state["kept"]
    assert {"what": "account", "name": "dora"} in state["kept"]
    assert machine.shell("id -un dora").strip() == "dora"
    assert {"what": "home_left", "name": "alice"} in state["kept"]
    assert (
        machine.shell(f"sha256sum {paths}; ls -ld /mnt/afterglow/admin; nft -s list table inet afterglow_shared")
        == before
    )
    assert machine.shell("id -un carol; test -d /home/alice-original && echo kept").split() == ["carol", "kept"]


def test_existing_management_key_and_sudo_rule_are_not_claimed(machine):  # noqa: F811
    precreated(machine)
    afterglow = Afterglow(machine)
    machine.shell(
        f"""set -e
        cp /w/manager.pub /home/{OWN}/.ssh/authorized_keys
        chown {OWN}: /home/{OWN}/.ssh/authorized_keys
        printf '%s\n' '{OWN} ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/afterglow-{OWN}
        chmod 440 /etc/sudoers.d/afterglow-{OWN}"""
    )
    before = snapshot(machine)
    afterglow.setup()
    command = gpu_external_servers.cleanup_command(DOMAIN, OWN, afterglow.key)
    done = machine.ssh("person1", "people", "bash -s", stdin=command + "\n")
    assert done.returncode == 0, done.stderr
    assert machine.works(OWN, "manager")
    same(before, snapshot(machine))


def test_unrelated_service_and_package_state_are_not_claimed(machine):  # noqa: F811
    afterglow = Afterglow(machine)
    afterglow.setup()
    machine.shell(
        """set -e
        echo 'administrator service' >/etc/systemd/system/afterglow-disconnect.service
        mkdir -p /var/lib/afterglow-resident-packages/0b8f5f1c-0000-4000-8000-000000000001
        echo cron > /var/lib/afterglow-resident-packages/0b8f5f1c-0000-4000-8000-000000000001/holds
        apt-mark hold cron >/dev/null
        """
    )
    assert afterglow.start() is None
    assert machine.shell("cat /etc/systemd/system/afterglow-disconnect.service").strip() == "administrator service"
    assert machine.shell("test ! -e /var/lib/afterglow-disconnect && echo absent").strip() == "absent"
    machine.shell("rm /etc/systemd/system/afterglow-disconnect.service")
    state = afterglow.clean()
    assert state["phase"] == "cleaned", state
    assert "cron" in machine.shell("apt-mark showhold").splitlines()
    assert machine.shell("cat /var/lib/afterglow-resident-packages/*/holds").strip() == "cron"


# What the release before the records left after it set up shared volumes: the same commands, nothing else.
EARLIER_SHARED = r"""set -e
mkdir -p /var/lib/afterglow-shared-volumes /etc/ocfs2 /tmp/configfs/afterglow/{node,heartbeat}
chmod 700 /var/lib/afterglow-shared-volumes
echo 901 > /tmp/configfs/afterglow/heartbeat/dead_threshold
{
    echo 'table inet afterglow_shared'
    echo 'delete table inet afterglow_shared'
    echo 'table inet afterglow_shared { chain input { type filter hook input priority -10; policy accept;'
    echo "tcp dport 7777 ip saddr { 10.0.0.2 } accept"
    echo 'tcp dport 7777 drop'
    printf '}\n}\n'
} | nft -f -
{
    for number in 1 2; do
        printf 'node:\n\tip_port = 7777\n\tip_address = %s\n\tnumber = %s\n\tname = n%s\n\tcluster = %s\n\n' 10.0.0.$number $number $number afterglow
    done
    printf 'cluster:\n\tnode_count = %s\n\theartbeat_mode = local\n\tname = %s\n' 2 afterglow
} > /etc/ocfs2/cluster.conf
"""


def test_shared_volumes_of_an_earlier_release_still_work_and_go(machine):  # noqa: F811
    precreated(machine)
    afterglow = Afterglow(machine)
    afterglow.setup()
    machine.shell(EARLIER_SHARED)
    # The kernel parts that a container does not have; nft, the files and the decisions are real.
    script = "modinfo() { :; }; modprobe() { :; }; mountpoint() { :; }; mkfs.ocfs2() { :; }; debugfs.ocfs2() { :; }\n"
    script += "ip() { echo '1: eth0 inet 10.0.0.1/24'; }\n"
    # configfs gives a new node its attributes; a directory in /tmp does not.
    script += 'mkdir() { command mkdir "$@"; [[ ${!#} != /tmp/configfs/*/node/* ]] || echo 0 > "${!#}/local"; }\n'
    script += gpu_shared_volume_guest.SCRIPT.replace("/sys/kernel/config/cluster", "/tmp/configfs").replace(
        "/sys/fs/ocfs2/cluster_stack", "/tmp/cluster_stack"
    )
    machine.shell(f"echo o2cb > /tmp/cluster_stack\ncat > /w/nodes.sh <<'END_OF_SCRIPT'\n{script}\nEND_OF_SCRIPT")
    records = "/var/lib/afterglow-shared-volumes/{cluster.conf,firewall,cluster-id}"

    def nodes(generation):
        arguments = f"nodes {generation}:1=10.0.0.1,2=10.0.0.2 1 '' '' '' '' '' ''"
        return machine.shell(f"bash /w/nodes.sh {arguments} 2>&1; echo exit=$?").split()[-1]

    assert nodes(1) == "exit=0"
    # Interrupted before anything was recorded: the next attempt goes through as well.
    machine.shell(f"rm -f {records}")
    assert nodes(2) == "exit=0"
    # One line of somebody else makes it theirs.
    machine.shell(f"rm -f {records}; cp /etc/ocfs2/cluster.conf /w/ours; echo '# mine' >> /etc/ocfs2/cluster.conf")
    assert nodes(3) == "exit=87"
    assert machine.shell("tail -n 1 /etc/ocfs2/cluster.conf").strip() == "# mine"
    machine.shell("cp /w/ours /etc/ocfs2/cluster.conf; rm -rf /tmp/configfs")

    state = afterglow.clean()
    assert state["phase"] == "cleaned", state
    assert {item["what"] for item in state["removed"]} >= {"cluster_config", "firewall"}
    left = "ls /etc/ocfs2/cluster.conf 2>/dev/null; nft list tables | grep afterglow; true"
    assert machine.shell(left) == ""


# The setup command of the release before there were records, as it printed it.
def earlier_setup(account, key):
    rule = f"/etc/sudoers.d/afterglow-{account}"
    return f"""id -u {account} >/dev/null 2>&1 || sudo useradd --create-home --shell /bin/bash {account}
home=$(getent passwd {account} | cut -d: -f6); group=$(id -gn {account})
sudo install -d -m 700 -o {account} -g "$group" "$home/.ssh"
sudo grep -qsF '{key}' "$home/.ssh/authorized_keys" || echo '{key}' | sudo tee -a "$home/.ssh/authorized_keys" >/dev/null
sudo chown {account}:"$group" "$home/.ssh/authorized_keys" && sudo chmod 600 "$home/.ssh/authorized_keys"
echo '{account} ALL=(ALL) NOPASSWD:ALL' | sudo tee {rule} >/dev/null
sudo chmod 440 {rule} && sudo visudo -cf {rule}"""


@pytest.mark.parametrize("account", [OWN, "mgmtuser"])
def test_a_server_that_an_earlier_release_set_up_loses_our_access(machine, account):  # noqa: F811
    afterglow = Afterglow(machine, account)
    done = machine.ssh("person1", "people", "bash -s", stdin="set -e\n" + earlier_setup(account, afterglow.key))
    assert done.returncode == 0, done.stderr
    machine.shell(
        f"""cat /w/colleague.pub >> /home/{account}/.ssh/authorized_keys
        useradd --create-home --shell /bin/bash carol
        mkdir -p -m 700 /var/lib/afterglow-resident-access
        id -u carol > /var/lib/afterglow-resident-access/carol.uid
        printf 'Match User carol\\n    SetEnv CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=3 NVIDIA_VISIBLE_DEVICES=3\\n' \
            > /etc/ssh/sshd_config.d/90-afterglow-resident-carol.conf"""
    )
    # One with the complete rule, as the last release wrote it.
    machine.shell(
        "useradd --create-home --shell /bin/bash erin; id -u erin > /var/lib/afterglow-resident-access/erin.uid\n"
        + CONFIG_TEXT
        + "user=erin key_file=/etc/ssh/afterglow-resident-keys/erin\n"
        + "config_text 0 > /etc/ssh/sshd_config.d/00-afterglow-resident-erin.conf; sshd -t"
    )
    # A separate annotated line with the same blob is not the line installed by the old command.
    note = f"# {cleanup.key_blob(afterglow.key)} administrator note"
    machine.shell(f"echo {shlex.quote(note)} >> /home/{account}/.ssh/authorized_keys")
    assert machine.works(account, "manager")
    state = afterglow.clean()
    assert state["phase"] == "cleaned", state
    afterglow.finish()
    assert afterglow.refused(seconds=200) and afterglow.gone(seconds=60)
    left = f"ls /etc/sudoers.d/afterglow-{account} /etc/ssh/sshd_config.d/*afterglow-resident-* 2>/dev/null; true"
    assert machine.shell(left) == ""
    # The accounts and the other person's key stay.
    assert machine.shell("id -un carol erin").split() == ["carol", "erin"]
    assert machine.works(account, "colleague")
    assert note in machine.shell(f"cat /home/{account}/.ssh/authorized_keys").splitlines()


def test_an_earlier_setup_whose_home_is_gone_can_still_be_ended(machine):  # noqa: F811
    afterglow = Afterglow(machine, "mgmtuser")
    done = machine.ssh("person1", "people", "bash -s", stdin="set -e\n" + earlier_setup("mgmtuser", afterglow.key))
    assert done.returncode == 0, done.stderr
    machine.shell("mv /home/mgmtuser /home/mgmtuser-away")
    assert not machine.works("mgmtuser", "manager")
    command = gpu_external_servers.cleanup_command(DOMAIN, afterglow.account, afterglow.key)
    done = machine.ssh("person1", "people", "bash -s", stdin=command + "\n")
    assert done.returncode == 0, done.stderr
    assert "Done." in done.stdout
    assert machine.shell("ls /etc/sudoers.d/afterglow-mgmtuser 2>/dev/null; id -un mgmtuser").split() == ["mgmtuser"]
    assert machine.shell("cat /home/mgmtuser-away/.ssh/authorized_keys").strip() == afterglow.key


def test_existing_home_parent_and_bind_mounts_are_preserved(machine):  # noqa: F811
    afterglow = Afterglow(machine)
    afterglow.setup()
    afterglow.grant("alice", "alice")
    afterglow.grant("bob", "bob")
    machine.shell(
        "set -e; mkdir -m 700 /home/afterglow-kept; mkdir -p /tmp/admin /home/alice/borrowed; "
        "echo keep > /tmp/admin/file; mount --bind /tmp/admin /home/alice/borrowed"
    )
    state = afterglow.clean(homes=1)
    assert state["phase"] == "cleaned", state
    assert {"what": "home_left", "name": "alice"} in state["kept"]
    assert {"what": "home", "name": "bob"} in state["removed"]
    assert machine.shell(
        "set -e; cat /home/alice/borrowed/file /tmp/admin/file; test -d /home/afterglow-kept"
    ).split() == ["keep", "keep"]


def test_cleanup_keeps_a_cluster_with_an_unrecorded_node(machine):  # noqa: F811
    afterglow = Afterglow(machine)
    afterglow.setup()
    machine.shell(EARLIER_SHARED)
    afterglow.script = cleanup.SCRIPT.replace("/sys/kernel/config/cluster", "/tmp/configfs")
    machine.shell(
        "base=/tmp/configfs/afterglow; mkdir -p $base/node/n9; "
        "echo 9 > $base/node/n9/num; echo 10.0.0.9 > $base/node/n9/ipv4_address; echo 7777 > $base/node/n9/ipv4_port; "
        "stat -c '%d:%i' $base > /var/lib/afterglow-shared-volumes/cluster-id"
    )
    original = machine.shell("sha256sum /etc/ocfs2/cluster.conf; nft -s list table inet afterglow_shared")
    state = afterglow.clean()
    assert state["phase"] == "cleaned", state
    assert {"what": "cluster", "name": None} in state["kept"]
    assert machine.shell("cat /tmp/configfs/afterglow/node/n9/ipv4_address").strip() == "10.0.0.9"
    assert machine.shell("sha256sum /etc/ocfs2/cluster.conf; nft -s list table inet afterglow_shared") == original


# The login windows around a booking: their state and deny policies go with the management, also while they are open.
@pytest.mark.parametrize("window", ["before", "after", "withdrawn_before", "capped"])
def test_the_manual_command_ends_an_open_login_window(machine, window):  # noqa: F811
    before = snapshot(machine)
    afterglow = Afterglow(machine)
    afterglow.setup()
    booking = str(uuid4())
    devices = {"after": "", "capped": "off"}.get(window, "none")
    caps = "1/2/50/50/1000" if window == "capped" else ""
    assert afterglow.access("grant", "alice", booking, LATER, "", devices, caps, key="alice") == 0
    if window == "after":
        assert afterglow.access("post", "alice", booking, LATER, "all", key="alice") == 0
    if window == "withdrawn_before":
        assert afterglow.access("revoke", "alice", booking, "all", "pre") == 0
    else:
        assert machine.works("alice", "alice")
        if caps:
            assert "41-afterglow-resources.conf" in machine.shell("ls /etc/systemd/system/user-*.slice.d")
            assert "50-MemoryMax.conf" in machine.shell("ls /run/systemd/system.control/user-*.slice.d")
        else:
            assert "afterglow-gpu-limit" in machine.shell("ls /etc/systemd/system")

    command = cleanup.manual_command(OWN, own=1, public_key=afterglow.key)
    done = machine.ssh("person1", "people", "bash -s", stdin=command)
    assert done.returncode == 0, done.stderr

    assert not machine.works("alice", "alice")
    assert machine.shell("ls -d /var/lib/afterglow-resident-access 2>/dev/null || echo none").strip() == "none"
    same(before, snapshot(machine), except_for=("/home/afterglow-kept",))
