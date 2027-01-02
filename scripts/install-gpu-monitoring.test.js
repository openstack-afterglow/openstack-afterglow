const assert = require("node:assert/strict")
const fs = require("node:fs")
const os = require("node:os")
const path = require("node:path")
const test = require("node:test")
const { spawnSync } = require("node:child_process")

const installer = path.join(__dirname, "../backend/app/data/install-gpu-monitoring.sh")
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
if [[ $name == apt-get ]]; then
  printf 'env %s|%s\\n' "\${APT_CONFIG:+set}" "\${NEEDRESTART_MODE-}" >> "$TEST_DIR/apt-env"
  if [[ -n \${APT_CONFIG-} ]]; then
    cat "$APT_CONFIG" >> "$TEST_DIR/apt-env"
  fi
fi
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
    candidate=$TEST_CANDIDATE
    while IFS='=' read -r pkg version; do
      [[ $pkg != "$2" ]] || candidate=$version
    done <<< "$TEST_CANDIDATES"
    printf '%s:\\n  Installed: (none)\\n  Candidate: %s\\n' "$2" "$candidate"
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
      datacenter-gpu-manager-4-core|datacenter-gpu-manager-exporter) [[ $TEST_DCGM == installed ]] || exit 1 ;;
      'nvidia-driver-*')
        [[ -n $TEST_INSTALLED_PKG ]] || exit 1
        printf 'ii  %s\\n' "$TEST_INSTALLED_PKG"
        exit 0
        ;;
      nvidia-driver-*) [[ $TEST_INSTALLED_PKG == "\${!#}" ]] || exit 1 ;;
      nvidia-dkms-*) [[ $TEST_DKMS == installed ]] || exit 1 ;;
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
      daemon-reload|disable|restart|--no-block) ;;
      *) exit 93 ;;
    esac
    ;;
  whiptail)
    mode=
    for arg; do
      case $arg in --msgbox|--yesno|--menu|--inputbox) mode=$arg ;; esac
    done
    [[ $mode != --msgbox ]] || exit 0
    answers=$TEST_DIR/answers
    [[ -f $answers ]] || printf '%s\\n' "$TEST_TUI_ANSWERS" > "$answers"
    answer=
    rest=
    { IFS= read -r answer || true; rest=$(cat); } < "$answers"
    printf '%s' "$rest" > "$answers"
    if [[ $mode == --yesno ]]; then
      [[ $answer == yes ]]
      exit
    fi
    [[ $answer != __CANCEL__ ]] || exit 1
    printf '%s' "$answer" >&2
    ;;
  curl)
    case \${!#} in
      http://127.0.0.1:9400/metrics)
        if [[ -n $TEST_REFUSE_COUNTERS ]] && grep -q 'Added by Afterglow' "$AFTERGLOW_GPU_COUNTERS_FILE"; then exit 7; fi
        printf '%s\\n' "$TEST_METRICS"
        ;;
      https://developer.download.nvidia.com/compute/cuda/repos/*/cuda-keyring_1.1-1_all.deb)
        while [[ $1 != --output ]]; do shift; done
        touch "$2"
        ;;
      http://169.254.169.254/openstack/latest/meta_data.json)
        [[ -n $TEST_META ]] || exit 22
        printf '%s\\n' "$TEST_META"
        ;;
      */api/v1/sd/dcgm/register)
        printf '%s\\n%s' "$TEST_REGISTER_BODY" "$TEST_REGISTER_CODE"
        ;;
      */install-gpu-monitoring.sh)
        [[ -n $TEST_REMOTE_INSTALLER ]] || exit 22
        while [[ $1 != --output ]]; do shift; done
        cat "$TEST_REMOTE_INSTALLER" > "$2"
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
	TEST_CANDIDATES: "",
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
	TEST_META: '{"uuid": "11111111-2222-3333-4444-555555555555", "name": "gpu-vm"}',
	TEST_REGISTER_CODE: "200",
	TEST_REGISTER_BODY: '{"registered":true,"target":"10.0.0.5:9400"}',
	TEST_INSTALLED_PKG: "",
	TEST_DKMS: "absent",
	TEST_TUI_ANSWERS: "",
	TEST_DCGM: "absent",
	TEST_REMOTE_INSTALLER: "",
}

function guest(t, overrides = {}, skipCommands = []) {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "afterglow-gpu-test-"))
	t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
	const shim = path.join(dir, "shim")
	fs.writeFileSync(shim, commands, { mode: 0o755 })
	for (const command of [
		"id", "awk", "dpkg", "lspci", "nvidia-smi", "ubuntu-drivers", "apt-cache", "apt-get",
		"dpkg-query", "systemctl", "curl", "sleep", "modprobe", "modinfo", "whiptail",
	]) {
		if (!skipCommands.includes(command)) fs.symlinkSync(shim, path.join(dir, command))
	}
	for (const command of ["cat", "grep", "mktemp", "rm", "touch", "mkdir", "cp", "chmod", "sort", "ln", "mv", "cmp", "head", "bash"]) {
		const tool = ["/usr/bin", "/bin"].map((base) => path.join(base, command))
			.find((filename) => fs.existsSync(filename))
		assert.ok(tool, `missing test utility ${command}`)
		fs.symlinkSync(tool, path.join(dir, command))
	}
	const env = {
		...fixture,
		AFTERGLOW_GPU_TTY: path.join(dir, "tty"),
		AFTERGLOW_GPU_STATE_DIR: path.join(dir, "afterglow-gpu-state"),
		AFTERGLOW_GPU_UNIT_DIR: path.join(dir, "units"),
		AFTERGLOW_GPU_COUNTERS_FILE: path.join(dir, "default-counters.csv"),
		TEST_REFUSE_COUNTERS: "",
		AFTERGLOW_GPU_HOME: path.join(dir, "opt-afterglow"),
		AFTERGLOW_GPU_BIN_DIR: path.join(dir, "usr-local-bin"),
		...overrides,
		PATH: dir,
		TEST_DIR: dir,
		TMPDIR: dir,
	}
	const run = (args = [], streamed = false, script = installer) => {
		const log = path.join(dir, "calls")
		fs.writeFileSync(log, "")
		fs.writeFileSync(path.join(dir, "apt-env"), "")
		const result = spawnSync("/bin/bash", streamed ? ["-s", "--", ...args] : [script, ...args], {
			env,
			input: streamed ? fs.readFileSync(installer).subarray(0, streamed === "truncated" ? -2 : undefined) : undefined,
			detached: true,
			encoding: "utf8",
			timeout: 5000,
		})
		assert.ifError(result.error)
		return { ...result, dir, calls: fs.readFileSync(log, "utf8"), aptEnv: fs.readFileSync(path.join(dir, "apt-env"), "utf8") }
	}
	run.dir = dir
	run.env = env
	return run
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

test("the NVIDIA repository is enabled before ubuntu-drivers picks the driver, so install matches update", (t) => {
	const result = guest(t, { TEST_DRIVER_BEFORE: "Unable to load NVML", TEST_SMI_BEFORE_STATUS: "1" })()
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.calls, /dpkg -i [^\n]*cuda-keyring_1\.1-1_all\.deb\napt-get update\nubuntu-drivers devices\n/)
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
		assert.doesNotMatch(result.calls, /apt-get install|systemctl/)
	}
})

test("an upgrade never treats stale driver version as a successful nvidia-smi probe", (t) => {
	const result = guest(t, {
		TEST_DRIVER_BEFORE: "580.105.08",
		TEST_DRIVER_AFTER: "Failed to initialize NVML: Driver/library version mismatch",
		TEST_SMI_AFTER_STATUS: "1",
	})(["--upgrade"])
	assert.equal(result.status, 2)
	assert.match(result.stderr, /Reboot required; reboot and run the same command again/)
	assert.match(result.calls, /apt-get install -y nvidia-driver-580-server-open/)
	assert.doesNotMatch(result.calls, /datacenter-gpu-manager|systemctl/)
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
		'DCGM_FI_DEV_GPU_UTIL{gpu="0"} 7\nDCGM_FI_DEV_FB_USED{gpu="0"} 512',
		'DCGM_FI_DEV_GPU_UTIL_RATIO{gpu="0"} 0.7\nDCGM_FI_DEV_FB_USED_BYTES{gpu="0"} 536870912',
	]) {
		const result = guest(t, { TEST_SERVICES: "active", TEST_METRICS: metrics })()
		assert.equal(result.status, 1)
		assert.match(result.stderr, /Required GPU utilization\/framebuffer samples missing on port 9400/)
		assert.doesNotMatch(result.stdout, /DCGM monitoring ready/)
	}
})

test("an image's own counters without FB_RESERVED count as working monitoring and change no package", (t) => {
	const result = guest(t, {
		TEST_SERVICES: "active",
		TEST_METRICS: 'DCGM_FI_DEV_GPU_UTIL{gpu="0"} 7\nDCGM_FI_DEV_FB_USED{gpu="0"} 512\nDCGM_FI_DEV_FB_FREE{gpu="0"} 7168',
	})(["--unattended"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stdout, /DCGM monitoring already works/)
	assert.doesNotMatch(result.calls, /apt-get install|datacenter-gpu-manager/)
})

const OLD_COUNTERS = [
	"# DCGM_FI_DEV_FAN_SPEED, gauge, a comment is not a counter", "DCGM_FI_DEV_GPU_UTIL, gauge, use",
	"DCGM_FI_DEV_POWER_USAGE, gauge, power", "DCGM_FI_DEV_GPU_TEMP, gauge, temperature", "",
].join("\n")
const READY = 'DCGM_FI_DEV_GPU_UTIL{gpu="0"} 7\nDCGM_FI_DEV_FB_USED{gpu="0"} 512\nDCGM_FI_DEV_FB_FREE{gpu="0"} 7168'
const counterNames = (text) => text.split("\n").filter((line) => /^DCGM/.test(line)).map((line) => line.split(",")[0])

test("a working exporter gets the counters that its list lacks, once", (t) => {
	const run = guest(t, { TEST_SERVICES: "active", TEST_METRICS: READY })
	const file = run.env.AFTERGLOW_GPU_COUNTERS_FILE
	fs.writeFileSync(file, OLD_COUNTERS)
	const result = run(["--unattended"])
	assert.equal(result.status, 0, result.stderr)
	const text = fs.readFileSync(file, "utf8")
	assert.ok(text.startsWith(OLD_COUNTERS))
	assert.deepEqual(counterNames(text), [
		"DCGM_FI_DEV_GPU_UTIL", "DCGM_FI_DEV_POWER_USAGE", "DCGM_FI_DEV_GPU_TEMP", "DCGM_FI_DEV_POWER_MGMT_LIMIT",
		"DCGM_FI_DEV_MEMORY_TEMP", "DCGM_FI_DEV_SM_CLOCK", "DCGM_FI_DEV_MEM_CLOCK", "DCGM_FI_DEV_FAN_SPEED",
		"DCGM_FI_DEV_CLOCK_THROTTLE_REASONS",
	])
	assert.match(result.calls, /systemctl restart nvidia-dcgm-exporter\.service/)
	const again = run(["--unattended"])
	assert.equal(again.status, 0, again.stderr)
	assert.equal(fs.readFileSync(file, "utf8"), text)
	assert.doesNotMatch(again.calls, /systemctl restart/)
})

test("a list with the new counter names gets new names", (t) => {
	const run = guest(t, { TEST_SERVICES: "active", TEST_METRICS: READY })
	fs.writeFileSync(run.env.AFTERGLOW_GPU_COUNTERS_FILE, "DCGM_FI_DEV_GPU_UTIL_RATIO, gauge, use\n")
	assert.equal(run(["--unattended"]).status, 0)
	const names = counterNames(fs.readFileSync(run.env.AFTERGLOW_GPU_COUNTERS_FILE, "utf8"))
	assert.ok(names.includes("DCGM_FI_DEV_BOARD_POWER_LIMIT_ENFORCED_WATTS"))
	assert.ok(names.includes("DCGM_FI_DEV_FAN_SPEED_RATIO"))
	assert.ok(!names.includes("DCGM_FI_DEV_FAN_SPEED"))
})

test("an exporter that refuses the longer list gets its own list back", (t) => {
	const run = guest(t, { TEST_SERVICES: "active", TEST_METRICS: READY, TEST_REFUSE_COUNTERS: "1" })
	fs.writeFileSync(run.env.AFTERGLOW_GPU_COUNTERS_FILE, OLD_COUNTERS)
	const result = run(["--unattended"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stderr, /its own list was restored/)
	assert.equal(fs.readFileSync(run.env.AFTERGLOW_GPU_COUNTERS_FILE, "utf8"), OLD_COUNTERS)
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

test("without an Afterglow URL the installer skips registration and makes no registration request", (t) => {
	const result = guest(t)()
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stdout, /Skipping Afterglow service discovery registration/)
	assert.doesNotMatch(result.calls, /169\.254\.169\.254|dcgm\/register/)
})

test("a ready exporter is registered once with the instance ID from the metadata service", (t) => {
	const result = guest(t)(["--afterglow-url", "https://cloud.example.com/"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stdout, /Registered 11111111-2222-3333-4444-555555555555 with Afterglow service discovery/)
	const registrations = result.calls.match(/dcgm\/register/g) ?? []
	assert.equal(registrations.length, 1)
	assert.match(result.calls, /9400\/metrics\n[\s\S]*--data \{"instance_id":"11111111-2222-3333-4444-555555555555"\}[\s\S]*https:\/\/cloud\.example\.com\/api\/v1\/sd\/dcgm\/register/)
})

test("an already working exporter is re-registered, and AFTERGLOW_URL is an equivalent source", (t) => {
	const result = guest(t, { TEST_SERVICES: "active", AFTERGLOW_URL: "https://cloud.example.com" })()
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stdout, /DCGM monitoring already works[\s\S]*Registered 11111111/)
	assert.doesNotMatch(result.calls, /apt-get/)
})

test("a copy served by Afterglow registers with the serving origin unless a URL is given", (t) => {
	const run = guest(t, { TEST_SERVICES: "active" })
	const served = path.join(run.dir, "served-install-gpu-monitoring.sh")
	fs.writeFileSync(served, fs.readFileSync(installer, "utf8").replace("__AFTERGLOW_SERVED_ORIGIN__", "https://served.example.com"))
	const byDefault = run([], false, served)
	assert.equal(byDefault.status, 0, byDefault.stderr)
	assert.match(byDefault.calls, /https:\/\/served\.example\.com\/api\/v1\/sd\/dcgm\/register/)
	fs.rmSync(path.join(run.dir, "opt-afterglow"), { recursive: true, force: true })
	const explicit = run(["--afterglow-url", "https://other.example.com"], false, served)
	assert.equal(explicit.status, 0, explicit.stderr)
	assert.match(explicit.calls, /https:\/\/other\.example\.com\/api\/v1\/sd\/dcgm\/register/)
	assert.doesNotMatch(explicit.calls, /served\.example\.com/)
})

test("registration failure retries transient errors, warns, and never fails the install", (t) => {
	const transient = guest(t, { TEST_REGISTER_CODE: "502", TEST_REGISTER_BODY: '{"detail":"exporter unreachable"}' })(["--afterglow-url", "https://cloud.example.com"])
	assert.equal(transient.status, 0, transient.stderr)
	assert.equal((transient.calls.match(/dcgm\/register/g) ?? []).length, 3)
	assert.match(transient.stderr, /NOT registered with Afterglow service discovery \(HTTP 502\).*exporter unreachable/)
	assert.match(transient.stdout, /DCGM monitoring ready/)

	const rejected = guest(t, { TEST_REGISTER_CODE: "404", TEST_REGISTER_BODY: '{"detail":"not found"}' })(["--afterglow-url", "https://cloud.example.com"])
	assert.equal(rejected.status, 0, rejected.stderr)
	assert.equal((rejected.calls.match(/dcgm\/register/g) ?? []).length, 1)
	assert.match(rejected.stderr, /NOT registered.*HTTP 404/)
})

test("a guest without an OpenStack instance ID is not registered", (t) => {
	const result = guest(t, { TEST_META: "" })(["--afterglow-url", "https://cloud.example.com"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stderr, /no OpenStack instance ID/)
	assert.doesNotMatch(result.calls, /dcgm\/register/)
})

test("an invalid Afterglow URL is rejected before any system work", (t) => {
	for (const url of ["cloud.example.com", "ftp://cloud.example.com", "https://cloud.example.com/path", "https://a b"]) {
		const result = guest(t)(["--afterglow-url", url])
		assert.equal(result.status, 1)
		assert.match(result.stderr, /Invalid Afterglow URL/)
		assert.equal(result.calls, "")
	}
	const fromEnv = guest(t, { AFTERGLOW_URL: "not-a-url" })()
	assert.equal(fromEnv.status, 1)
	assert.match(fromEnv.stderr, /Invalid Afterglow URL/)
	assert.equal(fromEnv.calls, "")
})

test("--check reports an up-to-date driver without root or any package change", (t) => {
	const result = guest(t, { TEST_UID: "1000", TEST_DRIVER_BEFORE: "580.105.08" })(["--check"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stdout, /Loaded driver\s+: 580\.105\.08/)
	assert.match(result.stdout, /Recommended\s+: nvidia-driver-580-server-open 580\.105\.08/)
	assert.match(result.stdout, /Status\s+: UP TO DATE with the Ubuntu-recommended driver/)
	assert.doesNotMatch(result.calls, /apt-get|systemctl (enable|restart)|modprobe/)
})

test("--check exit codes distinguish a newer branch, a patch update, an older branch and no driver", (t) => {
	for (const [overrides, status, pattern] of [
		[{ TEST_DRIVER_BEFORE: "590.1.2" }, 0, /UP TO DATE\. Installed branch 590 is newer/],
		[{ TEST_DRIVER_BEFORE: "580.100.01" }, 10, /UPDATE AVAILABLE: 580\.100\.01 -> 580\.105\.08/],
		[{ TEST_DRIVER_BEFORE: "535.216.03" }, 10, /UPDATE AVAILABLE: 535\.216\.03 -> 580\.105\.08/],
		[{ TEST_DRIVER_BEFORE: "Unable to load NVML", TEST_SMI_BEFORE_STATUS: "1" }, 11, /NO WORKING DRIVER/],
	]) {
		const result = guest(t, { TEST_UID: "1000", ...overrides })(["--check"])
		assert.equal(result.status, status, result.stderr)
		assert.match(result.stdout, pattern)
	}
})

test("--check as root refreshes package lists but never installs", (t) => {
	const result = guest(t, { TEST_DRIVER_BEFORE: "535.216.03" })(["--check"])
	assert.equal(result.status, 10, result.stderr)
	assert.match(result.calls, /apt-get update/)
	assert.doesNotMatch(result.calls, /apt-get install/)
})

test("--check cannot be combined with an action option", (t) => {
	for (const args of [["--check", "--upgrade"], ["--check", "--unattended"], ["--check", "--reinstall-driver"], ["--check", "--tui"]]) {
		const result = guest(t)(args)
		assert.equal(result.status, 1)
		assert.match(result.stderr, /--check changes nothing and cannot be combined/)
		assert.equal(result.calls, "")
	}
})

test("--reinstall-driver reinstalls the installed packages with --reinstall and restarts running DCGM", (t) => {
	const result = guest(t, {
		TEST_DRIVER_BEFORE: "580.105.08",
		TEST_INSTALLED_PKG: "nvidia-driver-580-server-open",
		TEST_DKMS: "installed",
		TEST_SERVICES: "active",
	})(["--reinstall-driver", "--yes"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stdout, /Reinstalling NVIDIA driver package: nvidia-driver-580-server-open nvidia-dkms-580-server-open/)
	assert.match(result.calls, /apt-get --simulate install --reinstall nvidia-driver-580-server-open nvidia-dkms-580-server-open\napt-get install -y --reinstall nvidia-driver-580-server-open nvidia-dkms-580-server-open\n/)
	assert.match(result.calls, /systemctl restart nvidia-dcgm\.service nvidia-dcgm-exporter\.service/)
	assert.doesNotMatch(result.calls, /ubuntu-drivers/)
	assert.match(result.stdout, /DCGM monitoring already works/)
})

test("--reinstall-driver repairs a broken driver using the installed package and can skip monitoring", (t) => {
	const result = guest(t, {
		TEST_DRIVER_BEFORE: "Unable to load NVML",
		TEST_SMI_BEFORE_STATUS: "1",
		TEST_INSTALLED_PKG: "nvidia-driver-580-server-open",
	})(["--reinstall-driver", "--yes", "--skip-monitoring"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stdout, /No working NVIDIA driver/)
	assert.match(result.stdout, /Reinstalling NVIDIA driver package: nvidia-driver-580-server-open/)
	assert.match(result.stdout, /Skipping DCGM monitoring/)
	assert.doesNotMatch(result.calls, /datacenter-gpu-manager|ubuntu-drivers/)
})

test("--reinstall-driver needs confirmation when there is no terminal and no --yes", (t) => {
	const result = guest(t, { TEST_DRIVER_BEFORE: "580.105.08", TEST_INSTALLED_PKG: "nvidia-driver-580-server-open" })(["--reinstall-driver"])
	assert.equal(result.status, 1)
	assert.match(result.stderr, /needs confirmation: rerun with --yes/)
	assert.doesNotMatch(result.calls, /apt-get install/)
})

test("--reinstall-driver conflicts with --upgrade", (t) => {
	const result = guest(t)(["--reinstall-driver", "--upgrade"])
	assert.equal(result.status, 1)
	assert.match(result.stderr, /--reinstall-driver cannot be combined with --upgrade/)
	assert.equal(result.calls, "")
})

test("--unattended makes APT wait for locks, silences needrestart and removes its temporary config", (t) => {
	const result = guest(t, { TEST_DRIVER_BEFORE: "Unable to load NVML", TEST_SMI_BEFORE_STATUS: "1" })(["--unattended"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.aptEnv, /env set\|a/)
	assert.match(result.aptEnv, /DPkg::Lock::Timeout "600"/)
	assert.deepEqual(fs.readdirSync(result.dir).filter((name) => name.startsWith("afterglow-gpu-apt.")), [])
})

test("--yes silences needrestart and keeps conffiles without APT lock waits; --unattended keeps a working driver", (t) => {
	const yes = guest(t, { TEST_DRIVER_BEFORE: "580.105.08" })(["--upgrade", "--yes"])
	assert.equal(yes.status, 0, yes.stderr)
	assert.match(yes.aptEnv, /env set\|a/)
	// Keep locally changed conffiles (e.g. an image's default-counters.csv) instead of prompting on a pipe.
	assert.match(yes.aptEnv, /DPkg::Options \{ "--force-confdef"; "--force-confold"; \};/)
	assert.doesNotMatch(yes.aptEnv, /Lock::Timeout/)

	const keep = guest(t, { TEST_DRIVER_BEFORE: "580.105.08", TEST_SERVICES: "active" })(["--unattended"])
	assert.equal(keep.status, 0, keep.stderr)
	assert.match(keep.stdout, /Keeping working NVIDIA driver 580\.105\.08/)
	assert.doesNotMatch(keep.calls, /ubuntu-drivers|apt-get install/)
})

test("--reboot saves the installer, schedules one boot-time rerun and reboots when the driver needs it", (t) => {
	const result = guest(t, {
		TEST_DRIVER_BEFORE: "580.105.08",
		TEST_DRIVER_AFTER: "Failed to initialize NVML: Driver/library version mismatch",
		TEST_SMI_AFTER_STATUS: "1",
	})(["--unattended", "--upgrade", "--reboot", "--afterglow-url", "https://cloud.example.com"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stdout, /A reboot is required to load the NVIDIA driver\. Setup resumes automatically after boot\./)
	assert.match(result.calls, /systemctl daemon-reload\nsystemctl enable afterglow-gpu-resume\.service\nsystemctl --no-block reboot/)
	assert.doesNotMatch(result.calls, /datacenter-gpu-manager|dcgm\/register/)
	const state = path.join(result.dir, "afterglow-gpu-state")
	assert.equal(fs.readFileSync(path.join(state, "args"), "utf8"), "--unattended\n--upgrade\n--afterglow-url\nhttps://cloud.example.com\n")
	assert.ok(fs.statSync(path.join(state, "install-gpu-monitoring.sh")).size > 1000)
	assert.match(fs.readFileSync(path.join(state, "resume.sh"), "utf8"), /AFTERGLOW_GPU_RESUME=1/)
	assert.match(fs.readFileSync(path.join(result.dir, "units/afterglow-gpu-resume.service"), "utf8"), /ExecStart=\/bin\/bash .*afterglow-gpu-state\/resume\.sh/)
})

test("without --reboot a driver that needs a reboot still exits 2 and schedules nothing", (t) => {
	const result = guest(t, {
		TEST_DRIVER_BEFORE: "580.105.08",
		TEST_DRIVER_AFTER: "Failed to initialize NVML: Driver/library version mismatch",
		TEST_SMI_AFTER_STATUS: "1",
	})(["--unattended", "--upgrade"])
	assert.equal(result.status, 2)
	assert.doesNotMatch(result.calls, /afterglow-gpu-resume|reboot/)
	assert.equal(fs.existsSync(path.join(result.dir, "afterglow-gpu-state")), false)
})

test("--reboot needs --yes or --unattended and an installer saved as a file", (t) => {
	const alone = guest(t)(["--reboot"])
	assert.equal(alone.status, 1)
	assert.match(alone.stderr, /--reboot requires --unattended or --yes/)
	assert.equal(alone.calls, "")

	const streamed = guest(t)(["--unattended", "--reboot"], true)
	assert.equal(streamed.status, 1)
	assert.match(streamed.stderr, /--reboot needs an installer file/)
	assert.equal(streamed.calls, "")
})

test("a resumed run removes its unit and saved state when it finishes", (t) => {
	const run = guest(t, { TEST_DRIVER_BEFORE: "580.105.08", TEST_SERVICES: "active", AFTERGLOW_GPU_RESUME: "1" })
	const state = path.join(run.dir, "afterglow-gpu-state")
	const unit = path.join(run.dir, "units/afterglow-gpu-resume.service")
	fs.mkdirSync(state)
	fs.writeFileSync(path.join(state, "args"), "--unattended\n")
	fs.mkdirSync(path.dirname(unit))
	fs.writeFileSync(unit, "[Unit]\n")
	const result = run(["--unattended"])
	assert.equal(result.status, 0, result.stderr)
	assert.equal(fs.existsSync(state), false)
	assert.equal(fs.existsSync(unit), false)
	assert.match(result.calls, /systemctl disable afterglow-gpu-resume\.service/)
})

test("--tui shows the options, applies the chosen update and registers with the entered URL", (t) => {
	const result = guest(t, { TEST_TUI_ANSWERS: ["update", "yes", "https://cloud.example.com", "yes"].join("\n") })(["--tui"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.calls, /whiptail --title Driver --menu What should happen to the NVIDIA driver\? 20 78 10 keep Keep the current driver update Update to the Ubuntu-recommended driver \(nvidia-driver-580-server-open 580\.105\.08\) branch Choose a specific driver branch quit Quit without changes/)
	assert.match(result.calls, /apt-get install -y nvidia-driver-580-server-open/)
	assert.match(result.stdout, /Registered 11111111-2222-3333-4444-555555555555 with Afterglow service discovery/)
})

test("--tui offers reinstall only when a driver package is installed and can install a chosen branch", (t) => {
	const withPackage = guest(t, { TEST_INSTALLED_PKG: "nvidia-driver-535", TEST_TUI_ANSWERS: "quit" })(["--tui"])
	assert.equal(withPackage.status, 0, withPackage.stderr)
	assert.match(withPackage.calls, /reinstall Reinstall the current driver \(nvidia-driver-535\)/)

	const branch = guest(t, {
		TEST_CANDIDATE: "590.2.3-0ubuntu1",
		TEST_DRIVER_AFTER: "590.2.3",
		TEST_MODULE: "590.2.3",
		TEST_TUI_ANSWERS: ["branch", "nvidia-driver-590", "no", "yes"].join("\n"),
	})(["--tui"])
	assert.equal(branch.status, 0, branch.stderr)
	assert.match(branch.calls, /apt-get install -y nvidia-driver-590\n/)
	assert.doesNotMatch(branch.calls, /reinstall Reinstall/)
	assert.match(branch.stdout, /Skipping DCGM monitoring/)
})

test("--tui changes nothing when the user quits, declines the summary or cancels a dialog", (t) => {
	for (const [answers, status, output] of [
		["quit", 0, /No changes made/],
		[["keep", "no", "no"].join("\n"), 0, /No changes made/],
		["__CANCEL__", 1, /Cancelled; nothing was changed/],
	]) {
		const result = guest(t, { TEST_TUI_ANSWERS: answers })(["--tui"])
		assert.equal(result.status, status, result.stderr)
		assert.match(result.stdout + result.stderr, output)
		assert.doesNotMatch(result.calls, /apt-get install|systemctl enable|systemctl restart/)
	}
})

test("--tui needs a terminal and cannot be combined with --unattended", (t) => {
	const noTerminal = guest(t, { AFTERGLOW_GPU_TTY: "/nonexistent/tty" })(["--tui"])
	assert.equal(noTerminal.status, 1)
	assert.match(noTerminal.stderr, /--tui needs an interactive terminal/)
	assert.doesNotMatch(noTerminal.calls, /apt-get/)

	const both = guest(t)(["--tui", "--unattended"])
	assert.equal(both.status, 1)
	assert.match(both.stderr, /--tui and --unattended cannot be combined/)
	assert.equal(both.calls, "")
})

// Drives the installer through a real pseudo-terminal so /dev/tty and the whiptail-less plain menu are exercised.
const ptyDriver = `
import os, pty, select, sys, time
installer, answers = sys.argv[1], sys.argv[2:]
pid, fd = pty.fork()
if pid == 0:
    os.execv("/bin/bash", ["bash", installer, "--tui"])
out, pending, idle = b"", list(answers), 0
deadline = time.time() + 25
while time.time() < deadline:
    ready, _, _ = select.select([fd], [], [], 0.6)
    if ready:
        try:
            data = os.read(fd, 4096)
        except OSError:
            break
        if not data:
            break
        out += data
        idle = 0
    elif pending:
        os.write(fd, pending.pop(0).encode() + b"\\n")
    else:
        idle += 1
        if idle > 3:
            break
_, status = os.waitpid(pid, 0)
sys.stdout.write(out.decode(errors="replace"))
sys.exit(os.WEXITSTATUS(status) if os.WIFEXITED(status) else 99)
`

function terminalSession(t, overrides, answers) {
	const python = spawnSync("/bin/sh", ["-c", "command -v python3"], { encoding: "utf8" }).stdout.trim()
	if (!python) {
		t.skip("python3 is required to allocate a pseudo-terminal")
		return null
	}
	const run = guest(t, overrides, ["whiptail"])
	const env = { ...run.env }
	delete env.AFTERGLOW_GPU_TTY
	fs.writeFileSync(path.join(run.dir, "calls"), "")
	const result = spawnSync(python, ["-c", ptyDriver, installer, ...answers], { env, encoding: "utf8", timeout: 40000 })
	assert.ifError(result.error)
	return { ...result, calls: fs.readFileSync(path.join(run.dir, "calls"), "utf8") }
}

test("--tui falls back to plain prompts on a real terminal and quits without changes", (t) => {
	const result = terminalSession(t, {}, ["4"])
	if (!result) return
	assert.equal(result.status, 0, result.stdout + result.stderr)
	assert.match(result.stdout, /== Afterglow GPU setup ==[\s\S]*Loaded driver\s+: 535\.216\.03/)
	assert.match(result.stdout, /1\) Keep the current driver\r?\n\s+2\) Update to the Ubuntu-recommended driver \(nvidia-driver-580-server-open 580\.105\.08\)\r?\n\s+3\) Choose a specific driver branch\r?\n\s+4\) Quit without changes/)
	assert.match(result.stdout, /No changes made\./)
	assert.doesNotMatch(result.calls, /apt-get install/)
})

test("--tui plain prompts apply the chosen update after the summary is confirmed", (t) => {
	const result = terminalSession(t, {}, ["2", "n", "y"])
	if (!result) return
	assert.equal(result.status, 0, result.stdout + result.stderr)
	assert.match(result.stdout, /Driver\s+: install nvidia-driver-580-server-open[\s\S]*Monitoring : skipped/)
	assert.match(result.calls, /apt-get install -y nvidia-driver-580-server-open\n/)
	assert.match(result.stdout, /Skipping DCGM monitoring/)
})

test("--check names the same newest package whatever order ubuntu-drivers lists the variants", (t) => {
	const lists = [
		["nvidia-driver-580-server", "nvidia-driver-580-open", "nvidia-driver-580", "nvidia-driver-580-server-open"],
		["nvidia-driver-580", "nvidia-driver-580-server-open", "nvidia-driver-580-open", "nvidia-driver-580-server"],
	]
	for (const [overrides, expected] of [
		// Same version everywhere: -open wins the tie (-open, -server-open, plain, -server).
		[{}, /Newest branch\s+: nvidia-driver-580-open 580\.196\.11 /],
		// A higher candidate version beats the plain package.
		[{ TEST_CANDIDATES: "nvidia-driver-580-server=580.196.12-0ubuntu1" }, /Newest branch\s+: nvidia-driver-580-server 580\.196\.12 /],
	]) {
		for (const names of lists) {
			const result = guest(t, {
				TEST_UID: "1000",
				TEST_CANDIDATE: "580.196.11-0ubuntu1",
				...overrides,
				TEST_RECOMMENDATIONS: [
					...names.map((name) => `driver   : ${name} - distro non-free`),
					"driver   : nvidia-driver-570 - distro non-free",
				].join("\n"),
			})(["--check"])
			assert.match(result.stdout, expected, names.join(","))
		}
	}
})

test("--tui lists driver packages by branch, then -open, -server-open, plain, -server", (t) => {
	const result = guest(t, {
		TEST_TUI_ANSWERS: ["branch", "nvidia-driver-580-open", "no", "no"].join("\n"),
		TEST_RECOMMENDATIONS: [
			"driver   : nvidia-driver-580 - distro non-free",
			"driver   : nvidia-driver-570-open - distro non-free",
			"driver   : nvidia-driver-580-server - distro non-free",
			"driver   : nvidia-driver-580-server-open - distro non-free recommended",
			"driver   : nvidia-driver-580-open - distro non-free",
			"driver   : nvidia-driver-570 - distro non-free",
		].join("\n"),
	})(["--tui"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.calls, /--menu Choose the driver package to install\. 20 78 10 nvidia-driver-580-open 580-open nvidia-driver-580-server-open 580-server-open nvidia-driver-580 580 nvidia-driver-580-server 580-server nvidia-driver-570-open 570-open nvidia-driver-570 570\n/)
})

const kept = (run) => path.join(run.dir, "opt-afterglow/install-gpu-monitoring.sh")
const command = (run) => path.join(run.dir, "usr-local-bin/afterglow-gpu")

test("a root run keeps the installer as afterglow-gpu, remembers the URL, and status reads both without root", (t) => {
	const run = guest(t, { TEST_SERVICES: "active" })
	const result = run(["--afterglow-url", "https://cloud.example.com/"])
	assert.equal(result.status, 0, result.stderr)
	assert.deepEqual(fs.readFileSync(kept(run)), fs.readFileSync(installer))
	assert.equal(fs.realpathSync(command(run)), fs.realpathSync(kept(run)))
	assert.equal(fs.readFileSync(path.join(run.dir, "opt-afterglow/gpu-monitoring.conf"), "utf8"), "AFTERGLOW_URL=https://cloud.example.com\n")
	assert.match(result.stdout, /afterglow-gpu help/)

	run.env.TEST_UID = "1000"
	const status = run(["status"], false, command(run))
	assert.equal(status.status, 10, status.stderr)
	assert.match(status.stdout, /UPDATE AVAILABLE: 535\.216\.03 -> 580\.105\.08/)
	assert.match(status.stdout, /Installer\s+: .*opt-afterglow\/install-gpu-monitoring\.sh \(afterglow-gpu\)/)
	assert.match(status.stdout, /Afterglow URL\s+: https:\/\/cloud\.example\.com\n/)
	assert.doesNotMatch(status.calls, /apt-get|systemctl (enable|restart)/)

	run.env.TEST_UID = "0"
	const register = run(["register"], false, command(run))
	assert.equal(register.status, 0, register.stderr)
	assert.match(register.calls, /https:\/\/cloud\.example\.com\/api\/v1\/sd\/dcgm\/register/)
	assert.doesNotMatch(register.calls, /apt-get/)
})

test("update replaces the installer from Afterglow, keeps a newer driver, upgrades and restarts DCGM and registers", (t) => {
	const run = guest(t, { TEST_SERVICES: "active", TEST_DCGM: "installed", TEST_DRIVER_BEFORE: "590.1.2" })
	assert.equal(run(["--afterglow-url", "https://cloud.example.com"]).status, 0)
	const newest = path.join(run.dir, "newest.sh")
	fs.writeFileSync(newest, `${fs.readFileSync(installer, "utf8")}# newest\n`)
	run.env.TEST_REMOTE_INSTALLER = newest

	const result = run(["update", "--yes"], false, command(run))
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.stdout, /Installed the newest installer from https:\/\/cloud\.example\.com\/install-gpu-monitoring\.sh/)
	assert.equal(fs.readFileSync(kept(run), "utf8"), fs.readFileSync(newest, "utf8"))
	assert.match(result.stdout, /Keeping working NVIDIA driver 590\.1\.2: installed branch 590 is newer/)
	assert.doesNotMatch(result.calls, /apt-get( --simulate)? install( -y)? (--reinstall )?nvidia-driver/)
	assert.match(result.calls, /apt-get install -y --no-install-recommends --no-remove datacenter-gpu-manager-4-core datacenter-gpu-manager-exporter\n/)
	assert.match(result.calls, /systemctl restart nvidia-dcgm\.service nvidia-dcgm-exporter\.service\n/)
	assert.match(result.stdout, /Registered 11111111-2222-3333-4444-555555555555/)

	const again = run(["self-update"], false, command(run))
	assert.equal(again.status, 0, again.stderr)
	assert.match(again.stdout, /already the newest version/)
})

test("update installs a newer recommended driver and keeps one that already matches the recommendation", (t) => {
	const older = guest(t)(["update", "--yes"])
	assert.equal(older.status, 0, older.stderr)
	assert.match(older.stderr, /Skipping installer self-update: no Afterglow URL is known/)
	assert.match(older.calls, /apt-get install -y nvidia-driver-580-server-open\n/)
	assert.match(older.calls, /datacenter-gpu-manager-4-core/)

	const current = guest(t, { TEST_DRIVER_BEFORE: "580.105.08", TEST_SERVICES: "active", TEST_DCGM: "installed" })(["update", "--yes"])
	assert.equal(current.status, 0, current.stderr)
	assert.match(current.stdout, /Keeping working NVIDIA driver 580\.105\.08: it is up to date with Ubuntu's recommendation/)
	assert.doesNotMatch(current.calls, /apt-get install -y nvidia-driver/)
})

test("an update that needs a reboot resumes the same update after boot", (t) => {
	const run = guest(t, {
		TEST_DRIVER_AFTER: "Failed to initialize NVML: Driver/library version mismatch",
		TEST_SMI_AFTER_STATUS: "1",
	})
	const result = run(["update", "--yes", "--reboot"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.calls, /systemctl --no-block reboot/)
	assert.equal(fs.readFileSync(path.join(run.dir, "afterglow-gpu-state/args"), "utf8"), "--yes\n--update\n--upgrade-monitoring\n--migrate-dcgm\n")
})

test("reinstall reinstalls the driver and DCGM packages; reinstall-monitoring keeps the driver", (t) => {
	const state = {
		TEST_DRIVER_BEFORE: "580.105.08",
		TEST_INSTALLED_PKG: "nvidia-driver-580-server-open",
		TEST_SERVICES: "active",
		TEST_DCGM: "installed",
		TEST_KEYRING: "installed",
	}
	const both = guest(t, state)(["reinstall", "--yes"])
	assert.equal(both.status, 0, both.stderr)
	assert.match(both.calls, /apt-get install -y --reinstall nvidia-driver-580-server-open\n/)
	assert.match(both.calls, /apt-get install -y --no-install-recommends --reinstall --no-remove datacenter-gpu-manager-4-core datacenter-gpu-manager-exporter\n/)
	assert.match(both.calls, /systemctl enable --now nvidia-dcgm-exporter\.service\nsystemctl restart nvidia-dcgm\.service nvidia-dcgm-exporter\.service\n/)

	const monitoring = guest(t, state)(["reinstall-monitoring"])
	assert.equal(monitoring.status, 0, monitoring.stderr)
	assert.match(monitoring.stdout, /Reinstalling DCGM packages/)
	assert.doesNotMatch(monitoring.calls, /nvidia-driver|ubuntu-drivers/)
	assert.match(monitoring.calls, /--reinstall --no-remove datacenter-gpu-manager-4-core/)
})

test("register fails visibly without a URL, without a ready exporter, or when Afterglow rejects it", (t) => {
	const noUrl = guest(t, { TEST_SERVICES: "active" })(["register"])
	assert.equal(noUrl.status, 1)
	assert.match(noUrl.stderr, /No Afterglow URL is known/)

	const notReady = guest(t, { TEST_METRICS: "" })(["register", "--afterglow-url", "https://cloud.example.com"])
	assert.equal(notReady.status, 1)
	assert.match(notReady.stderr, /afterglow-gpu reinstall-monitoring/)
	assert.doesNotMatch(notReady.calls, /dcgm\/register|apt-get/)

	const rejected = guest(t, { TEST_REGISTER_CODE: "404", TEST_REGISTER_BODY: '{"detail":"not found"}' })(["register", "--afterglow-url", "https://cloud.example.com"])
	assert.equal(rejected.status, 1)
	assert.match(rejected.stderr, /NOT registered.*HTTP 404/)

	const mixed = guest(t)(["register", "--upgrade"])
	assert.equal(mixed.status, 1)
	assert.equal(mixed.calls, "")
})

test("self-update keeps the installed copy when the download is not an Afterglow installer", (t) => {
	const run = guest(t, { TEST_SERVICES: "active" })
	assert.equal(run(["--afterglow-url", "https://cloud.example.com"]).status, 0)
	const before = fs.readFileSync(kept(run))
	const bogus = path.join(run.dir, "bogus.sh")
	for (const content of ["<html>login</html>\n", "#!/usr/bin/env bash\necho unrelated\n", "#!/usr/bin/env bash\n# afterglow-gpu self-update\nif then\n"]) {
		fs.writeFileSync(bogus, content)
		run.env.TEST_REMOTE_INSTALLER = bogus
		const result = run(["self-update"], false, command(run))
		assert.equal(result.status, 1)
		assert.match(result.stderr, /did not return a valid Afterglow GPU installer/)
		assert.deepEqual(fs.readFileSync(kept(run)), before)
	}
	run.env.TEST_REMOTE_INSTALLER = ""
	const unreachable = run(["update", "--yes"], false, command(run))
	assert.equal(unreachable.status, 0, unreachable.stderr)
	assert.match(unreachable.stderr, /could not download[\s\S]*continuing with the installed copy/)
	assert.deepEqual(fs.readFileSync(kept(run)), before)
})

test("unknown commands fail and the remembered URL file is parsed, never sourced", (t) => {
	const unknown = guest(t)(["upgrade-everything"])
	assert.equal(unknown.status, 1)
	assert.match(unknown.stderr, /Unknown command: upgrade-everything/)
	assert.equal(unknown.calls, "")

	const run = guest(t, { TEST_SERVICES: "active" })
	fs.mkdirSync(path.join(run.dir, "opt-afterglow"))
	const marker = path.join(run.dir, "sourced")
	fs.writeFileSync(path.join(run.dir, "opt-afterglow/gpu-monitoring.conf"), `AFTERGLOW_URL=$(touch ${marker})\n`)
	const result = run()
	assert.equal(result.status, 0, result.stderr)
	assert.equal(fs.existsSync(marker), false)
	assert.match(result.stdout, /Skipping Afterglow service discovery registration/)
})

// `curl -sfL https://<afterglow>/install-gpu-monitoring.sh | sudo sh -s - install`, k3s style.
const posixShell = ["/bin/dash", "/usr/bin/dash", "/bin/sh"].find((candidate) => fs.existsSync(candidate))

function piped(run, shell, script, args) {
	fs.writeFileSync(path.join(run.dir, "calls"), "")
	const result = spawnSync(shell, shell.endsWith("bash") ? ["-s", "--", ...args] : ["-s", "-", ...args], {
		env: run.env,
		input: fs.readFileSync(script),
		detached: true,
		encoding: "utf8",
		timeout: 5000,
	})
	assert.ifError(result.error)
	return { ...result, calls: fs.readFileSync(path.join(run.dir, "calls"), "utf8") }
}

function servedCopy(run) {
	const served = path.join(run.dir, "served.sh")
	fs.writeFileSync(served, fs.readFileSync(installer, "utf8").replace("__AFTERGLOW_SERVED_ORIGIN__", "https://cloud.example.com"))
	run.env.TEST_REMOTE_INSTALLER = served
	return served
}

const leftoverCopies = (run) => fs.readdirSync(run.dir).filter((name) => name.startsWith("install-gpu-monitoring."))

test("piped into sh, install fetches a file copy from its Afterglow, can reboot and resume, and cleans up", (t) => {
	const run = guest(t, {
		TEST_DRIVER_BEFORE: "Unable to load NVML",
		TEST_SMI_BEFORE_STATUS: "1",
		TEST_DRIVER_AFTER: "Failed to initialize NVML: Driver/library version mismatch",
		TEST_SMI_AFTER_STATUS: "1",
	})
	const served = servedCopy(run)
	const result = piped(run, posixShell, served, ["install"])
	assert.equal(result.status, 0, result.stderr)
	assert.match(result.calls, /^curl .*--proto =https .*https:\/\/cloud\.example\.com\/install-gpu-monitoring\.sh\n/)
	assert.match(result.calls, /apt-get install -y nvidia-driver-580-server-open\n/)
	assert.match(result.calls, /systemctl enable afterglow-gpu-resume\.service\nsystemctl --no-block reboot/)
	const args = fs.readFileSync(path.join(run.dir, "afterglow-gpu-state/args"), "utf8")
	assert.match(args, /^--unattended\n--migrate-dcgm\n--afterglow-url\nhttps:\/\/cloud\.example\.com\n$/)
	assert.equal(fs.readFileSync(path.join(run.dir, "afterglow-gpu-state/install-gpu-monitoring.sh"), "utf8"), fs.readFileSync(served, "utf8"))
	assert.equal(fs.readFileSync(kept(run), "utf8"), fs.readFileSync(served, "utf8"))
	assert.deepEqual(leftoverCopies(run), [])
})

test("piped into sh or bash, any command runs from the fetched copy with its arguments", (t) => {
	for (const shell of [posixShell, "/bin/bash"]) {
		const run = guest(t, { TEST_SERVICES: "active", TEST_DCGM: "installed", TEST_KEYRING: "installed" })
		const result = piped(run, shell, servedCopy(run), ["reinstall-monitoring"])
		assert.equal(result.status, 0, `${shell}: ${result.stderr}`)
		assert.match(result.calls, /--reinstall --no-remove datacenter-gpu-manager-4-core/)
		assert.match(result.calls, /https:\/\/cloud\.example\.com\/api\/v1\/sd\/dcgm\/register/)
		assert.equal(fs.readFileSync(path.join(run.dir, "opt-afterglow/gpu-monitoring.conf"), "utf8"), "AFTERGLOW_URL=https://cloud.example.com\n")
		assert.deepEqual(leftoverCopies(run), [])

		run.env.TEST_UID = "1000"
		const status = piped(run, shell, servedCopy(run), ["status"])
		assert.equal(status.status, 10, status.stderr)
		assert.match(status.stdout, /UPDATE AVAILABLE/)
	}
})

test("piped into sh without a known Afterglow or with a failed download, nothing else runs", (t) => {
	const unknown = guest(t)
	const raw = piped(unknown, posixShell, installer, ["install"])
	assert.equal(raw.status, 1)
	assert.match(raw.stderr, /no Afterglow URL/)
	assert.equal(raw.calls, "")

	const offline = guest(t)
	servedCopy(offline)
	offline.env.TEST_REMOTE_INSTALLER = ""
	const failed = piped(offline, posixShell, path.join(offline.dir, "served.sh"), ["install"])
	assert.equal(failed.status, 1)
	assert.match(failed.stderr, /could not download https:\/\/cloud\.example\.com\/install-gpu-monitoring\.sh/)
	assert.match(failed.calls, /^curl [^\n]*\n$/)
	assert.deepEqual(leftoverCopies(offline), [])
})
