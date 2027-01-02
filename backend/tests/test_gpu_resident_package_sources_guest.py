"""Repositories in real guests: containers with systemd, apt and a signed HTTPS archive of our own.

Opt-in like ``test_gpu_resident_package_guest``, whose machine is used here. With ``AFTERGLOW_TEST_PACKAGE_NETWORK=1``
the last tests also use a real PPA and an official repository.
"""

import base64
import os
import re
import time
from uuid import uuid4

import pytest

import tests.test_gpu_resident_package_guest as real
from app.services import apt_repository_analysis as analysis
from app.services import gpu_package_repositories as repositories
from app.services import gpu_resident_package_inventory as inventory

IMAGES = real.IMAGES
HOST = "repo.tarsus.example"
URI = f"https://{HOST}/apt"
FILES = ("/etc/apt/sources.list.d/afterglow-{}.sources", "/etc/apt/preferences.d/afterglow-{}.pref")
FILES += ("/etc/apt/keyrings/afterglow-{}.gpg", "/var/lib/afterglow-resident-sources/{}.source")

SERVER = r"""
import http.server, ssl, time
class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if "/slow/" in self.path:
            time.sleep(600)
        super().do_GET()
server = http.server.ThreadingHTTPServer(("127.0.0.1", 443), Handler)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain("/srv/cert.pem", "/srv/key.pem")
server.socket = context.wrap_socket(server.socket, server_side=True)
server.serve_forever()
"""

PREPARE = r"""
set -eu
export DEBIAN_FRONTEND=noninteractive
cp -a /root/apt-before /tmp/apt-real
if ! command -v gpg >/dev/null || ! command -v openssl >/dev/null; then
    mv /etc/apt /etc/apt-test; cp -a /root/apt-before /etc/apt
    apt-get update -q >/dev/null; apt-get install -y -q --no-install-recommends gnupg openssl >/dev/null
    rm -rf /etc/apt; mv /etc/apt-test /etc/apt
fi
mkdir -p /srv/www/apt
cd /srv
openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 30 -subj /CN=repo.tarsus.example \
    -addext subjectAltName=DNS:repo.tarsus.example 2>/dev/null
cp cert.pem /usr/local/share/ca-certificates/tarsus.crt
update-ca-certificates >/dev/null 2>&1
grep -q tarsus /etc/hosts || echo '127.0.0.1 repo.tarsus.example' >>/etc/hosts
for name in good other; do
    export GNUPGHOME=/srv/$name; mkdir -m 700 -p $GNUPGHOME
    gpg --batch --quiet --passphrase '' --quick-gen-key "tarsus $name <t@example.org>" rsa3072 sign never 2>/dev/null
    gpg --batch --export >/srv/$name.gpg
done
"""

# publish <package version control postinst>...; signs everything that is in the folder
PUBLISH = (
    re.sub("(?m)^rm -rf /repo; mkdir.*$", "", real.REPOSITORY.split("pkg main ag-app 1.0")[0])
    + r"""
mkdir -p /repo/new
sign() { # key suite
    cd /srv/www/apt
    arch=$(dpkg --print-architecture)
    mkdir -p dists/$2/main/binary-$arch
    cp /repo/new/*.deb .
    dpkg-scanpackages -m . >dists/$2/main/binary-$arch/Packages 2>/dev/null
    cd dists/$2; f=main/binary-$arch/Packages
    printf 'Origin: tarsus\nLabel: tarsus\nSuite: %s\nCodename: %s\nDate: %s\nArchitectures: %s\nComponents: main\nSHA256:\n %s %s %s\n' \
        $2 $2 "$(date -Ru)" $arch "$(sha256sum <$f | cut -d' ' -f1)" "$(stat -c %s $f)" "$f" >Release
    rm -f InRelease
    if [ "$1" != none ]; then GNUPGHOME=/srv/$1 gpg --batch --quiet --clearsign -o InRelease Release; fi
}
"""
)


def spec(key, *, name="tarsus-repo", suite="stable", priority=100, **changes):
    value = {
        "name": name,
        "uri": URI,
        "suite": suite,
        "parts": "main",
        "pin": "host",
        "priority": priority,
        "key": base64.b64encode(key).decode(),
    }
    return {**value, **changes}


@pytest.fixture(scope="module", params=IMAGES or ["none"])
def machine(request):
    yield from real.machine.__wrapped__(request)


@pytest.fixture(scope="module")
def served(machine):
    machine.run(PREPARE)
    machine.run("cat >/srv/server.py", stdin=SERVER)
    machine.run("systemd-run -q --unit tarsus-repo --property=WorkingDirectory=/srv/www python3 /srv/server.py")
    machine.keys = {
        name: base64.b64decode(machine.run(f"base64 -w0 /srv/{name}.gpg").stdout) for name in ("good", "other")
    }
    return machine


@pytest.fixture
def box(served):
    real.box.__wrapped__(served)
    served.run(
        "rm -rf /srv/www/apt/* /repo/new /etc/apt/keyrings/afterglow-* "
        "/etc/apt/preferences.d/afterglow-* /var/lib/afterglow-resident-sources;"
        "dpkg --purge --force-all x-tool x-broken x-lib >/dev/null 2>&1; true"
    )
    served.run(
        PUBLISH
        + "pkg new x-tool 1.0 'Depends: x-lib\n' '' ''\npkg new x-lib 1.0 '' '' ''\npkg new ag-app 3.0 '' '' ''\n"
        "pkg new x-broken 1.0 '' 'exit 1' ''\npkg new nvidia-ag-driver 560.1 '' '' ''\nsign good stable\nsign good other"
    )
    served.run("apt-get update -q")
    return served


def state(box):
    return box.run(
        "find /etc/apt -type f -exec sha256sum {} + | sort -k2; dpkg-query -W; apt-mark showhold;"
        "ls /var/lib/afterglow-resident-sources /var/lib/apt 2>/dev/null | grep -v '^periodic'"
    ).stdout


def present(box, name="tarsus-repo"):
    return [path.format(name) for path in FILES if not box.run(f"test -e {path.format(name)}", check=False).returncode]


def plan(report):
    return [
        {key: row[key] for key in ("action", "name", "old", "new")}
        for row in report["plan"]
        if row["step"] == "install"
    ]


def test_a_check_shows_the_repository_without_adding_it(box):
    before = state(box)
    report = box.perform("check", packages=["x-tool"], repository=spec(box.keys["good"]))
    assert report["outcome"] == "succeeded", box.log
    assert report["repository"] == "planned" and report["steps"]["repository"]["state"] == "planned"
    assert plan(report) == [
        {"action": "install", "name": "x-lib", "old": None, "new": "1.0"},
        {"action": "install", "name": "x-tool", "old": None, "new": "1.0"},
    ]
    # With the low priority it replaces nothing; with the normal one it would replace two installed packages.
    assert "affects_now" not in report
    assert {row["name"]: row["new"] for row in report["affects_normal"]} == {
        "ag-app": "3.0",
        "nvidia-ag-driver": "560.1",
    }
    assert state(box) == before

    report = box.perform("check", repository=spec(box.keys["good"], priority=500))
    assert {row["name"] for row in report["affects_now"]} == {
        "ag-app",
        "nvidia-ag-driver",
    } and "affects_normal" not in report
    assert state(box) == before


def test_the_pin_protects_what_is_installed_and_removal_leaves_no_trace(box):
    before = box.run("find /etc/apt -type f -exec sha256sum {} + | sort -k2").stdout
    repository = spec(box.keys["good"])
    checked = box.perform("check", packages=["x-tool"], repository=repository)
    report = box.perform(packages=["x-tool"], repository=repository, expected=plan(checked))
    assert (report["outcome"], report["repository"]) == ("succeeded", "added"), box.log
    assert box.version("x-tool") == "1.0" and box.version("ag-app") == "1.0"
    assert {row["name"]: row["new"] for row in report["pending"]}["ag-app"] == "2.0"
    assert len(present(box)) == 4
    assert box.run("stat -c '%a %U' " + FILES[3].format("tarsus-repo")).stdout.strip() == "644 root"
    assert box.run("stat -c '%a %U' /var/lib/afterglow-resident-sources").stdout.strip() == "700 root"
    assert (
        "Signed-By: /etc/apt/keyrings/afterglow-tarsus-repo.gpg"
        in box.run("cat " + FILES[0].format("tarsus-repo")).stdout
    )
    assert box.run("apt-key list 2>/dev/null | grep -c tarsus", check=False).stdout.strip() == "0"
    # Every recorded digest is the one of the file.
    box.run(
        "grep '^file ' "
        + FILES[3].format("tarsus-repo")
        + ' | while read -r _ sum path; do echo "$sum  $path"; done | sha256sum -c'
    )

    # Updates of its own packages arrive, and an update of everything still takes nothing else from it.
    box.run(PUBLISH + "pkg new x-tool 1.1 'Depends: x-lib\n' '' ''\nsign good stable")
    report = box.perform(update="all")
    assert report["outcome"] == "succeeded", box.log
    assert (box.version("x-tool"), box.version("ag-app"), box.version("nvidia-ag-driver")) == ("1.1", "2.0", "550.1")

    values = inventory.read(report.pop("inventory"), report)
    source = next(item for item in values["data"]["sources"] if item["managed"])
    assert source["managed"]["intact"] and source["suites"] == [{"name": "stable", "result": "ok", "priority": 100}]
    assert source["keys"][0]["user_ids"] == ["tarsus good <t@example.org>"]
    assert inventory.rows(values["installed"])["x-tool"] == "1.1" and "ag-new" in inventory.rows(values["available"])

    report = box.perform("source", source="tarsus-repo", action="disable")
    assert (report["outcome"], report["repository"]) == ("succeeded", "disabled"), box.log
    assert HOST not in box.run("apt-cache policy").stdout and len(present(box)) == 4
    report = box.perform("source", source="tarsus-repo", action="remove")
    assert (report["outcome"], report["repository"]) == ("succeeded", "removed"), box.log
    assert present(box) == [] and box.version("x-tool") == "1.1"
    assert box.run("find /etc/apt -type f -exec sha256sum {} + | sort -k2").stdout == before
    assert box.perform("source", source="tarsus-repo", action="remove")["code"] == "source_unknown"


@pytest.mark.parametrize("change", ["version", "removal", "extra"])
def test_anything_else_than_what_was_approved_is_not_installed(box, change):
    repository = spec(box.keys["good"])
    checked = box.perform("check", packages=["x-tool"], repository=repository)
    before = state(box)
    box.run(
        PUBLISH
        + {
            "version": "pkg new x-tool 1.1 'Depends: x-lib\n' '' ''\n",
            "removal": "pkg new x-lib 1.1 'Conflicts: ag-old\n' '' ''\n",
            "extra": "pkg new x-more 1.0 '' '' ''\npkg new x-lib 1.1 'Depends: x-more\n' '' ''\n",
        }[change]
        + "sign good stable"
    )
    report = box.perform(packages=["x-tool"], repository=repository, expected=plan(checked))
    assert (report["outcome"], report["code"], report["repository"]) == ("failed", "plan_changed", "rolled_back"), (
        box.log
    )
    assert report["changed"] == [] and state(box) == before


def test_the_guard_also_knows_the_approved_versions(box):
    """apt calls it directly before dpkg, whatever was planned."""
    directory = "/var/lib/afterglow-resident-packages/guard-test"
    box.run(f"mkdir -p {directory}; cat >{directory}/guard; chmod 700 {directory}/guard", stdin=real.guest.GUARD)
    box.run(f"cd {directory}; echo 0 >include; : >agreed; echo 'install x-tool - 1.0' >expected")
    line = "x-tool - - - < {} all none /x.deb"
    for version, code in (("1.0", 0), ("1.1", 1)):
        text = "VERSION 3\nA=B\n\n" + line.format(version) + "\n"
        assert box.run(f"{directory}/guard", stdin=text, check=False).returncode == code
    box.run(f"rm -rf {directory}")


@pytest.mark.parametrize(
    ("problem", "code"),
    [
        ("wrong key", "repository_unsigned"),
        ("unsigned", "repository_unsigned"),
        ("no suite", "repository_missing"),
        ("no server", "repository_failed"),
        ("conflict", "repository_conflict"),
        ("shared host", "pin_ambiguous"),
        ("no package", "package_unknown"),
    ],
)
def test_a_repository_that_does_not_work_is_rolled_back(box, problem, code):
    repository = spec(box.keys["other" if problem == "wrong key" else "good"])
    packages = ["x-nothing" if problem == "no package" else "x-tool"]
    if problem == "unsigned":
        box.run(PUBLISH + "sign none stable")
    elif problem == "no suite":
        repository["suite"] = "nowhere"
    elif problem == "no server":
        repository["uri"] = "https://nowhere.tarsus.example/apt"
    elif problem == "conflict":
        line = f"deb [signed-by=/srv/other.gpg] {URI} stable main"
        box.run(f"mkdir -p /etc/apt/sources.list.d; echo '{line}' >/etc/apt/sources.list.d/mine.list")
    elif problem == "shared host":
        box.run(f"echo 'deb [signed-by=/srv/good.gpg] {URI} other main' >/etc/apt/sources.list.d/mine.list")
        box.run("chmod 644 /srv/good.gpg; apt-get update -q")
    before = state(box)
    for kind in ("check", "run"):
        report = box.perform(kind, packages=packages, repository=repository)
        assert (report["outcome"], report["code"]) == ("failed", code), (kind, box.log)
        assert kind == "check" or report.get("repository") == "rolled_back"
        assert state(box) == before, kind
    assert present(box) == []


def test_a_repository_from_which_something_was_installed_stays(box):
    report = box.perform(packages=["x-broken"], repository=spec(box.keys["good"]))
    assert (report["outcome"], report["code"]) == ("partial", "dpkg_failed"), box.log
    assert len(present(box)) == 4


def test_protected_packages_stay_without_a_separate_choice(box):
    repository = spec(box.keys["good"], priority=500)
    report = box.perform(packages=["nvidia-ag-driver"], repository=repository)
    assert (report["code"], report["repository"]) == ("protected_package", "rolled_back"), box.log
    report = box.perform(update="all", repository=repository)
    assert report["outcome"] == "succeeded", box.log
    assert (box.version("ag-app"), box.version("nvidia-ag-driver")) == ("3.0", "550.1")


def test_only_files_that_afterglow_wrote_are_changed(box):
    assert box.perform(repository=spec(box.keys["good"]))["outcome"] == "succeeded", box.log
    box.run("echo '# by hand' >>" + FILES[0].format("tarsus-repo"))
    before = state(box)
    for request in (
        {"kind": "source", "source": "tarsus-repo", "action": "remove"},
        {"repository": spec(box.keys["good"])},
    ):
        report = box.perform(**request)
        assert (report["outcome"], report["code"]) == ("failed", "source_modified"), box.log
        assert state(box) == before
    values = inventory.read(report["inventory"], report) if "inventory" in report else None
    assert (
        values is None or not next(item for item in values["data"]["sources"] if item["managed"])["managed"]["intact"]
    )


def test_a_guest_that_loses_power_while_a_repository_is_added_gets_its_old_sources_back(box):
    assert box.perform(repository=spec(box.keys["good"]))["outcome"] == "succeeded", box.log
    before = state(box)
    operation = str(uuid4())
    changed = spec(box.keys["good"], priority=500, suite="slow")
    for _ in range(100):
        phase, _, log = box.sync(operation, packages=["x-tool"], repository=changed)
        if box.run(f"test -e /var/lib/afterglow-resident-packages/{operation}/adding", check=False).returncode == 0:
            break
        time.sleep(0.2)
    else:
        pytest.fail(log)
    time.sleep(1)
    assert "Pin-Priority: 500" in box.run("cat " + FILES[1].format("tarsus-repo")).stdout
    box.run(f"systemctl kill -s KILL afterglow-resident-packages-{operation}")
    report, log = box.wait(operation, started=True)
    assert (report["outcome"], report["code"], report["repository"]) == ("failed", "interrupted", "rolled_back"), log
    assert "Pin-Priority: 100" in box.run("cat " + FILES[1].format("tarsus-repo")).stdout
    assert state(box) == before


@pytest.mark.parametrize(
    "line",
    [
        "uri http://repo.tarsus.example/apt",
        "uri https://repo.tarsus.example/$(id)",
        "suite stable;id",
        "repository ../../x",
        'pin release:x"',
        "priority 1001",
        "key !!!",
        "expect install x-tool -",
        "action restore",
    ],
)
def test_the_guest_checks_every_field_itself(box, line):
    operation = str(uuid4())
    text = f"update none\ninclude 0\n{line}\n"
    command = real.guest.command(operation, "check", cancel=False, started=False)
    box.run(command, stdin=text)
    report, log = box.wait(operation, "check")
    assert (report["outcome"], report["code"]) == ("failed", "request_invalid"), log


# --- real repositories ------------------------------------------------------------------

network = pytest.mark.skipif(
    os.environ.get("AFTERGLOW_TEST_PACKAGE_NETWORK") != "1", reason="set AFTERGLOW_TEST_PACKAGE_NETWORK=1"
)


@network
@pytest.mark.parametrize(
    ("address", "packages", "others"), [("ppa:git-core/ppa", ["git-lfs"], "git"), ("docker", ["docker-ce-cli"], None)]
)
async def test_real_repositories_from_analysis_to_removal(machine, monkeypatch, address, packages, others):
    async def not_ours(value):
        return None

    monkeypatch.undo()  # The guard against real addresses in unit tests; this test is about them and is opt-in.
    monkeypatch.setattr(analysis.gpu_external_policy, "refuse_own", not_ours)
    machine.run(real.CLEAN + "rm -rf /etc/apt; cp -a /root/apt-before /etc/apt")
    if others:
        machine.run(f"apt-get update -q; DEBIAN_FRONTEND=noninteractive apt-get install -y -q {others}")
    before = machine.version(others) if others else None
    files = machine.run("find /etc/apt | sort").stdout
    report = machine.perform("check", timeout=600)
    assert report["outcome"] == "succeeded", machine.log
    values = inventory.read(report["inventory"], report)
    assert values["data"]["available_total"] > 20_000 and values["data"]["sources"][0]["vendor"] == "Ubuntu"
    assert values["data"]["sources"][0]["keys"]
    target = analysis.Target(
        "ubuntu", report["os"]["version"], values["data"]["codename"], values["data"]["architecture"]
    )
    data, key = await analysis.analyse(
        analysis.parse_address(address), target, packages, inventory.rows(values["installed"])
    )
    assert data["usable"] and data["signature"] == "valid", data["warnings"]
    repository = repositories.describe(data, key, "low")
    checked = machine.perform("check", packages=packages, repository=repository, timeout=600)
    assert checked["outcome"] == "succeeded", machine.log
    if others:
        assert others in {row["name"] for row in checked["affects_normal"]}
        assert others in {row["name"] for row in data["replaces"]}
    report = machine.perform(packages=packages, repository=repository, expected=plan(checked), timeout=900)
    assert (report["outcome"], report["repository"]) == ("succeeded", "added"), machine.log
    assert all(machine.version(name) for name in packages)
    assert before is None or machine.version(others) == before
    report = machine.perform("source", source=repository["name"], action="remove", timeout=600)
    assert report["outcome"] == "succeeded", machine.log
    assert machine.run("find /etc/apt | sort").stdout == files


def test_template_preview_install_update_remove_and_cache(box):
    from shlex import quote

    from app.services import gpu_apt_cache_search as cache

    distro = box.run(
        '. /etc/os-release; printf "%s:%s %s " "$ID" "$VERSION_ID" "$VERSION_CODENAME"; dpkg --print-architecture'
    ).stdout
    release, codename, arch = distro.split()
    template_id = str(uuid4())
    name = f"tpl-{template_id}"
    recipe = spec(
        box.keys["good"],
        name=name,
        template_id=template_id,
        template_version=1,
        architectures=arch,
        architecture=arch,
        release=release,
        codename=codename,
    )
    wrong = box.perform("check", packages=["x-tool"], repository={**recipe, "codename": "invalid"}, strict=True)
    assert wrong["code"] == "unsupported_os" and not present(box, name)
    checked = box.perform("check", packages=["x-tool"], repository=recipe, strict=True)
    assert plan(checked) and not present(box, name), box.log
    installed = box.perform(packages=["x-tool"], repository=recipe, strict=True, expected=plan(checked))
    assert installed["outcome"] == "succeeded" and box.version("x-tool") == "1.0", box.log
    result = cache.parse(box.run(f"bash -c {quote(cache.SCRIPT)} afterglow x-tool 0").stdout.encode(), 0)
    assert [(x["name"], x["candidate"], x["installed"]) for x in result["items"]] == [("x-tool", "1.0", "1.0")]
    box.run(PUBLISH + "pkg new x-tool 1.1 'Depends: x-lib\n' '' ''\nsign good stable")
    recipe = {**recipe, "template_version": 2}
    preview = box.perform("check", packages=["x-tool"], repository=recipe, strict=True)
    result = box.perform(packages=["x-tool"], repository=recipe, strict=True, expected=plan(preview))
    assert result["outcome"] == "succeeded" and box.version("x-tool") == "1.1", box.log
    assert "template_version 2" in box.run(f"cat {FILES[3].format(name)}").stdout
    removed = box.perform("source", source=name, action="remove")
    assert removed["outcome"] == "succeeded" and not present(box, name) and box.version("x-tool") == "1.1", box.log
