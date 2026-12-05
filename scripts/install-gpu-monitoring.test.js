const assert = require("node:assert/strict")
const fs = require("node:fs")
const os = require("node:os")
const path = require("node:path")
const test = require("node:test")
const { spawnSync } = require("node:child_process")

const installer = path.join(__dirname, "../frontend/static/install-gpu-monitoring.sh")
const commands = `#!/bin/bash
set -eu
name=\${0##*/}
if [[ $name == awk ]]; then
  for arg; do
    if [[ $arg == /etc/os-release ]]; then
      printf '%s\\n' "$TEST_OS"
      exit 0
    fi
  done
  exec /usr/bin/awk "$@"
fi
printf '%s\\n' "$name $*" >> "$TEST_DIR/calls"
case $name in
  id) printf '%s\\n' "$TEST_UID" ;;
  dpkg)
    case $1 in
      --print-architecture) printf '%s\\n' "$TEST_ARCH" ;;
      -i) [[ -f $2 ]]; touch "$TEST_DIR/keyring" ;;
      *) exit 90 ;;
    esac
    ;;
  lspci) printf '%s\\n' "$TEST_PCI" ;;
  nvidia-smi)
    if [[ -f $TEST_DIR/driver ]]; then
      printf '%s\\n' "$TEST_DRIVER_AFTER"
      exit "$TEST_SMI_AFTER_STATUS"
    fi
    printf '%s\\n' "$TEST_DRIVER_BEFORE"
    exit "$TEST_SMI_BEFORE_STATUS"
    ;;
  modprobe) exit 0 ;;
  modinfo)
    [[ -n $TEST_MODULE ]] || exit 1
    printf '%s\\n' "$TEST_MODULE"
    ;;
  ubuntu-drivers)
    [[ $1 == devices ]]
    printf '%s\\n' "$TEST_RECOMMENDATIONS"
    ;;
  apt-cache)
    [[ $1 == policy ]]
    printf '%s:\\n  Installed: (none)\\n  Candidate: %s\\n' "$2" "$TEST_CANDIDATE"
    ;;
  apt-get)
    case " $* " in
      *" --simulate "*nvidia-driver-*) printf '%s\\n' "$TEST_DRIVER_PLAN" ;;
      *" --simulate "*) printf '%s\\n' "$TEST_PLAN" ;;
      *" nvidia-driver-"*) touch "$TEST_DIR/driver" ;;
      *" datacenter-gpu-manager-4-core "*) exit "$TEST_INSTALL_STATUS" ;;
      " update ") ;;
      *) exit 91 ;;
    esac
    ;;
  dpkg-query)
    case \${!#} in
      cuda-keyring) [[ $TEST_KEYRING == installed || -f $TEST_DIR/keyring ]] || exit 1 ;;
      datacenter-gpu-manager) [[ $TEST_LEGACY == installed ]] || exit 1 ;;
      datacenter-gpu-manager-config) [[ $TEST_LEGACY_CONFIG == installed ]] || exit 1 ;;
      *) exit 92 ;;
    esac
    printf 'install ok installed'
    ;;
  systemctl)
    case $1 in
      is-active) [[ $TEST_SERVICES == active || -f $TEST_DIR/services ]] ;;
      enable)
        if [[ $* == 'enable --now nvidia-dcgm-exporter.service' ]]; then
          touch "$TEST_DIR/services"
        fi
        ;;
      *) exit 93 ;;
    esac
    ;;
  curl)
    case \${!#} in
      http://127.0.0.1:9400/metrics)
        printf '%s\\n' "$TEST_METRICS"
        ;;
      https://developer.download.nvidia.com/compute/cuda/repos/*/cuda-keyring_1.1-1_all.deb)
        while [[ $1 != --output ]]; do shift; done
        touch "$2"
        ;;
      *) exit 94 ;;
    esac
    ;;
  sleep) ;;
  *) exit 95 ;;
esac
`

const gpu = "00:05.0 3D controller [0302]: NVIDIA Corporation GA100 [A100 PCIe 80GB] [10de:20b5]"
const fixture = {
	TEST_UID: "0",
	TEST_OS: "ubuntu 24.04",
	TEST_ARCH: "amd64",
	TEST_PCI: gpu,
	TEST_DRIVER_BEFORE: "535.216.03",
	TEST_SMI_BEFORE_STATUS: "0",
	TEST_DRIVER_AFTER: "580.105.08",
	TEST_SMI_AFTER_STATUS: "0",
	TEST_MODULE: "580.105.08",
	TEST_RECOMMENDATIONS: [
		"driver   : nvidia-driver-590 - third-party non-free",
		"driver   : nvidia-driver-580-server-open - distro non-free recommended",
	].join("\n"),
	TEST_CANDIDATE: "580.105.08-0ubuntu1",
	TEST_DRIVER_PLAN: "Remv nvidia-driver-535:amd64 [535.216.03]",
	TEST_PLAN: "Inst datacenter-gpu-manager-4-core (1:4.8.0-2 NVIDIA:stable [amd64])",
	TEST_KEYRING: "absent",
	TEST_LEGACY: "absent",
	TEST_LEGACY_CONFIG: "absent",
	TEST_SERVICES: "inactive",
	TEST_METRICS: [
		'DCGM_FI_DEV_GPU_UTIL{gpu="0"} 7',
		'DCGM_FI_DEV_FB_USED{gpu="0"} 512',
		'DCGM_FI_DEV_FB_FREE{gpu="0"} 7168',
		'DCGM_FI_DEV_FB_RESERVED{gpu="0"} 512',
	].join("\n"),
	TEST_INSTALL_STATUS: "0",
}

function guest(t, overrides = {}) {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "afterglow-gpu-test-"))
	t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
	const shim = path.join(dir, "shim")
	fs.writeFileSync(shim, commands, { mode: 0o755 })
	for (const command of [
		"id", "awk", "dpkg", "lspci", "nvidia-smi", "ubuntu-drivers", "apt-cache", "apt-get",
		"dpkg-query", "systemctl", "curl", "sleep", "modprobe", "modinfo",
	]) {
		fs.symlinkSync(shim, path.join(dir, command))
	}
	for (const command of ["cat", "grep", "mktemp", "rm", "touch"]) {
		const tool = ["/usr/bin", "/bin"].map((base) => path.join(base, command))
			.find((filename) => fs.existsSync(filename))
		assert.ok(tool, `missing test utility ${command}`)
		fs.symlinkSync(tool, path.join(dir, command))
	}
	return (args = [], streamed = false) => {
		const log = path.join(dir, "calls")
		fs.writeFileSync(log, "")
		const result = spawnSync("/bin/bash", streamed ? ["-s", "--", ...args] : [installer, ...args], {
			env: { ...fixture, ...overrides, PATH: dir, TEST_DIR: dir, TMPDIR: dir },
			input: streamed ? fs.readFileSync(installer).subarray(0, streamed === "truncated" ? -2 : undefined) : undefined,
			detached: true,
			encoding: "utf8",
			timeout: 5000,
		})
		assert.ifError(result.error)
		return { ...result, calls: fs.readFileSync(log, "utf8") }
	}
}

test("installer parses as Bash and help does not need root", (t) => {
	const syntax = spawnSync("/bin/bash", ["-n", installer], { encoding: "utf8", timeout: 5000 })
	assert.equal(syntax.status, 0, syntax.stderr)
	const result = guest(t, { TEST_UID: "1000" })(["--help"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stdout, /--driver-version BRANCH/)
	assert.equal(result.calls, "")
})

test("a truncated installer stream fails before doing any system work", (t) => {
	const result = guest(t)([], "truncated")
	assert.notEqual(result.status, 0)
	assert.equal(result.calls, "")
})

test("curl-style stdin preserves a healthy driver and installs monitoring once", (t) => {
	const run = guest(t)
	const result = run([], true)
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stdout, /OS: Ubuntu 24\.04 \(amd64\)/)
	assert.match(result.stdout, /GA100 \[A100 PCIe 80GB\]/)
	assert.match(result.stdout, /Keeping working NVIDIA driver 535\.216\.03/)
	assert.match(result.calls, /ubuntu2404\/x86_64\/cuda-keyring_1\.1-1_all\.deb/)
	assert.match(result.calls, /apt-get install -y --no-install-recommends --no-remove datacenter-gpu-manager-4-core datacenter-gpu-manager-exporter/)
	assert.match(result.calls, /systemctl enable --now nvidia-dcgm\.service\nsystemctl enable --now nvidia-dcgm-exporter\.service\ncurl .*9400\/metrics/)
	assert.doesNotMatch(result.calls, /apt-get install.*nvidia-driver|ubuntu-drivers/)
	const second = run()
	assert.equal(second.status, 0, second.stderr)
	assert.match(second.stdout, /DCGM monitoring already works/)
	assert.doesNotMatch(second.calls, /apt-get|apt-cache|keyring.*\.deb/)
})

test("forced branch uses that exact package and the arm64 keyring", (t) => {
	const result = guest(t, { TEST_OS: "ubuntu 22.04", TEST_ARCH: "arm64" })(["--driver-version", "580-server-open"])
	assert.equal(result.status, 0, result.stderr)
	assert.doesNotMatch(result.calls, /ubuntu-drivers/)
	assert.match(result.calls, /apt-cache policy nvidia-driver-580-server-open\napt-get --simulate install nvidia-driver-580-server-open\napt-get install -y nvidia-driver-580-server-open\nnvidia-smi/)
	assert.match(result.calls, /ubuntu2204\/sbsa\/cuda-keyring_1\.1-1_all\.deb/)
	assert.match(result.stdout, /NVIDIA driver: 580\.105\.08 \(nvidia-smi works\)/)
})

test("working driver upgrade uses Ubuntu's recommendation rather than the highest listed branch", (t) => {
	const result = guest(t)(["--upgrade"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.calls, /ubuntu-drivers devices\napt-cache policy nvidia-driver-580-server-open\napt-get --simulate install nvidia-driver-580-server-open\napt-get install -y nvidia-driver-580-server-open/)
	assert.doesNotMatch(result.calls, /apt-get install.*nvidia-driver-590/)
})

test("an automatic upgrade does not downgrade a newer working driver", (t) => {
	const result = guest(t, { TEST_DRIVER_BEFORE: "590.1.2" })(["--upgrade"])
	assert.equal(result.status, 1)
	assert.match(result.stderr, /Ubuntu recommends older branch 580; keeping NVIDIA driver 590\.1\.2/)
	assert.doesNotMatch(result.calls, /apt-get install|systemctl enable/)
})

test("driver package install cannot bypass DCGM migration approval", (t) => {
	const result = guest(t, {
		TEST_DRIVER_PLAN: "Remv nvidia-driver-535:amd64 [535.216.03]\nRemv datacenter-gpu-manager [1:3.3.9]",
		TEST_LEGACY: "installed",
	})(["--upgrade"])
	assert.equal(result.status, 1)
	assert.match(result.stderr, /would remove non-driver package datacenter-gpu-manager/)
	assert.doesNotMatch(result.calls, /apt-get install -y|systemctl enable/)
})

test("missing driver is installed and probed before DCGM changes", (t) => {
	const result = guest(t, { TEST_DRIVER_BEFORE: "Unable to load NVML", TEST_SMI_BEFORE_STATUS: "1" })()
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stdout, /No working NVIDIA driver: Unable to load NVML/)
	assert.match(result.calls, /apt-get install -y nvidia-driver-580-server-open\nnvidia-smi[^\n]*\nmodinfo[^\n]*\nsystemctl is-active/)
})

test("missing and transitional APT candidates never install a different branch", (t) => {
	for (const candidate of ["(none)", "1:590.2.3-0ubuntu1"]) {
		const result = guest(t, { TEST_CANDIDATE: candidate })(["--driver-version", "580"])
		assert.equal(result.status, 1)
		assert.match(result.stderr, /No matching APT candidate for nvidia-driver-580/)
		assert.doesNotMatch(result.calls, /apt-get install|curl|systemctl/)
	}
})

test("an upgrade never treats stale driver version as a successful nvidia-smi probe", (t) => {
	const result = guest(t, {
		TEST_DRIVER_BEFORE: "580.105.08",
		TEST_DRIVER_AFTER: "Failed to initialize NVML: Driver/library version mismatch",
		TEST_SMI_AFTER_STATUS: "1",
	})(["--upgrade"])
	assert.equal(result.status, 2)
	assert.match(result.stderr, /Reboot required; reboot and rerun/)
	assert.match(result.calls, /apt-get install -y nvidia-driver-580-server-open/)
	assert.doesNotMatch(result.calls, /datacenter-gpu-manager|curl|systemctl/)
})

test("unsupported guests and PCI audio-only NVIDIA devices are rejected", (t) => {
	for (const [overrides, message] of [
		[{ TEST_UID: "1000" }, /Run this installer as root/],
		[{ TEST_OS: "debian 24.04" }, /Unsupported OS/],
		[{ TEST_OS: "ubuntu 20.04" }, /Unsupported OS/],
		[{ TEST_ARCH: "i386" }, /Unsupported architecture/],
		[{ TEST_PCI: "00:05.1 Audio device [0403]: NVIDIA Corporation [10de:228b]" }, /No NVIDIA GPU detected/],
	]) {
		const result = guest(t, overrides)()
		assert.equal(result.status, 1)
		assert.match(result.stderr, message)
		assert.doesNotMatch(result.calls, /apt-get|nvidia-smi|curl|systemctl/)
	}
})

test("healthy legacy monitoring is retained; broken legacy stack requires explicit migration", (t) => {
	const active = guest(t, { TEST_LEGACY: "installed", TEST_SERVICES: "active" })()
	assert.equal(active.status, 0, active.stderr)
	assert.match(active.stdout, /DCGM monitoring already works/)
	assert.doesNotMatch(active.calls, /apt-get|dpkg-query/)

	const run = guest(t, {
		TEST_LEGACY: "installed",
		TEST_LEGACY_CONFIG: "installed",
		TEST_PLAN: "Remv datacenter-gpu-manager [1:3.3.9]\nRemv datacenter-gpu-manager-config [1:3.3.9]",
	})
	const refused = run()
	assert.equal(refused.status, 1)
	assert.match(refused.stderr, /removing: datacenter-gpu-manager datacenter-gpu-manager-config/)
	assert.doesNotMatch(refused.calls, /apt-get|curl|systemctl enable/)
	const migrated = run(["--migrate-dcgm"])
	assert.equal(migrated.status, 0, migrated.stderr)
	assert.match(migrated.calls, /apt-get install -y --no-install-recommends datacenter-gpu-manager-4-core datacenter-gpu-manager-exporter datacenter-gpu-manager- datacenter-gpu-manager-config-/)
	assert.doesNotMatch(migrated.calls, /apt-get install.*nvidia-driver/)
})

test("unsafe APT monitoring plans never execute", (t) => {
	for (const [plan, message] of [
		["Remv openssh-server [1:9.6]", /remove unrelated package openssh-server/],
		["Inst libnvidia-compute-580:amd64 [580.10] (580.11 NVIDIA:stable [amd64])", /change NVIDIA driver package libnvidia-compute-580/],
	]) {
		const result = guest(t, { TEST_LEGACY: "installed", TEST_PLAN: plan })(["--migrate-dcgm"])
		assert.equal(result.status, 1)
		assert.match(result.stderr, message)
		assert.doesNotMatch(result.calls, /apt-get install|systemctl enable/)
	}
})

test("DCGM package failure never enables services", (t) => {
	const result = guest(t, { TEST_INSTALL_STATUS: "100" })()
	assert.equal(result.status, 100)
	assert.doesNotMatch(result.calls, /systemctl enable/)
})

test("active services without the complete GPU counter schema do not report ready", (t) => {
	for (const metrics of [
		"# HELP DCGM_FI_DEV_GPU_UTIL GPU utilization",
		'DCGM_FI_DEV_GPU_UTIL{gpu="0"} 7\nDCGM_FI_DEV_FB_USED{gpu="0"} 512\nDCGM_FI_DEV_FB_FREE{gpu="0"} 7168',
		'DCGM_FI_DEV_GPU_UTIL_RATIO{gpu="0"} 0.7\nDCGM_FI_DEV_FB_USED_BYTES{gpu="0"} 536870912',
	]) {
		const result = guest(t, { TEST_SERVICES: "active", TEST_METRICS: metrics })()
		assert.equal(result.status, 1)
		assert.match(result.stderr, /Required GPU utilization\/framebuffer samples missing on port 9400/)
		assert.doesNotMatch(result.stdout, /DCGM monitoring ready/)
	}
})

test("readiness accepts complete modern DCGM byte and ratio counters", (t) => {
	const result = guest(t, {
		TEST_SERVICES: "active",
		TEST_METRICS: [
			'DCGM_FI_DEV_GPU_UTIL_RATIO{gpu="0"} 0.7',
			'DCGM_FI_DEV_FB_USED_BYTES{gpu="0"} 536870912',
			'DCGM_FI_DEV_FB_CAPACITY_BYTES{gpu="0"} 17179869184',
		].join("\n"),
	})()
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stdout, /DCGM monitoring already works/)
	assert.doesNotMatch(result.calls, /apt-get|systemctl enable --now/)
})
