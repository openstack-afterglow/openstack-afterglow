# 공유 볼륨을 직접 포맷하고 마운트하기

Afterglow의 **공유 볼륨**은 포맷과 마운트를 자동으로 합니다. 자동으로 할 수 없는 서버(상주 인스턴스가 아닌 VM 등)에서 Cinder `multiattach` 볼륨을 여러 서버가 동시에 쓸 때만 이 절차를 사용하세요.

> **시작하기 전에**
>
> - 볼륨을 **ext4나 XFS로 포맷해 두 서버에서 마운트하면 데이터가 깨집니다.**
> - OCFS2 볼륨을 마운트한 서버는 저장소나 서버 사이의 통신이 오래 끊기면 **스스로 재시작합니다.** 같은 서버를 쓰는 다른 사람의 작업도 모두 종료됩니다. 함께 쓰는 서버라면 먼저 모두에게 동의를 받으세요.
> - **한 서버의 저장소만 30분 넘게 멈췄다가 돌아오면 데이터가 손상될 수 있습니다.** 시험에서 저장이 끝난 파일도 사라졌습니다. 다른 곳에 백업이 있는 데이터에만 쓰세요.
> - Afterglow가 공유 볼륨용으로 준비한 인스턴스에서는 이 절차를 쓰지 마세요. 커널은 서버마다 클러스터를 하나만 지원합니다.
> - OpenStack 밖의 서버(DGX Spark 등)에는 Cinder 볼륨을 연결할 수 없으므로 이 방법을 쓸 수 없습니다.
> - **볼륨 하나를 서버마다 복제해 쓸 수 있다면 그 방법이 더 안전합니다.** 복제본은 서버마다 따로 쓰므로 이 절차가 필요 없습니다.

아래 예시는 `vm1`(10.0.0.11)과 `vm2`(10.0.0.12)가 볼륨을 함께 쓰는 경우입니다. 이름과 주소를 실제 값으로 바꾸세요. 서버들은 같은 서브넷에 있어야 하고, 플로팅 IP가 아닌 내부 IP를 써야 합니다.

## 1. 볼륨과 네트워크

```bash
openstack volume create --size 100 --type multiattach my-shared
openstack --os-compute-api-version 2.60 server add volume vm1 my-shared
openstack --os-compute-api-version 2.60 server add volume vm2 my-shared
```

볼륨을 쓰는 서버끼리만 TCP 7777을 열어 주세요. 이 통신에는 인증과 암호화가 없습니다.

```bash
openstack security group create shared-fs
openstack security group rule create --ingress --protocol tcp --dst-port 7777 --remote-ip 10.0.0.11/32 shared-fs
openstack security group rule create --ingress --protocol tcp --dst-port 7777 --remote-ip 10.0.0.12/32 shared-fs
openstack server add security group vm1 shared-fs
openstack server add security group vm2 shared-fs
```

## 2. 설치 (모든 서버)

```bash
sudo apt-get update
sudo apt-get install -y ocfs2-tools
modinfo -F filename ocfs2 || sudo apt-get install -y "linux-modules-extra-$(uname -r)"
modinfo -F filename ocfs2
```

마지막 명령이 파일 경로를 출력해야 합니다. 패키지를 찾을 수 없다면 현재 커널용 모듈이 없는 것이므로 커널을 새로 설치하고 재시작해야 합니다. GPU 서버에서는 NVIDIA 드라이버가 새 커널을 지원하는지 먼저 확인하세요.

## 3. 클러스터 설정 (모든 서버에 똑같이)

`name`은 각 서버의 `hostname`과 같아야 합니다. `node:`와 `cluster:` 아래 줄은 탭으로 시작합니다. **서버마다 내용이 한 글자라도 다르면 마운트가 거부됩니다.**

```bash
sudo tee /etc/ocfs2/cluster.conf >/dev/null <<'EOF'
cluster:
	node_count = 2
	heartbeat_mode = local
	name = shared

node:
	number = 1
	name = vm1
	ip_address = 10.0.0.11
	ip_port = 7777
	cluster = shared

node:
	number = 2
	name = vm2
	ip_address = 10.0.0.12
	ip_port = 7777
	cluster = shared
EOF
sudo sed -i -e 's/^O2CB_ENABLED=.*/O2CB_ENABLED=true/' \
  -e 's/^O2CB_BOOTCLUSTER=.*/O2CB_BOOTCLUSTER=shared/' \
  -e 's/^O2CB_HEARTBEAT_THRESHOLD=.*/O2CB_HEARTBEAT_THRESHOLD=901/' /etc/default/o2cb
sudo systemctl restart o2cb
cat /sys/kernel/config/cluster/shared/heartbeat/dead_threshold
```

모든 서버에서 `901`이 나와야 합니다. 저장소가 30분 동안 멈춰도 재시작하지 않는 값입니다. 기본값 `31`은 약 1분입니다. **서버마다 값이 다르면 데이터가 깨질 수 있습니다.** 한 서버의 저장소만 멈췄다면 30분이 되기 전에 그 서버를 강제 종료하세요. 30분이 지났다면 모든 서버에서 마운트를 해제하고 `sudo fsck.ocfs2 -fn "$DISK"`로 확인하세요. 이유는 [공유 볼륨 평가](adr/0002-shared-volume-file-system.md)의 “30분이 넘는 정지”에 있습니다.

## 4. 포맷 (한 서버에서 한 번만)

디스크 이름은 서버마다 다를 수 있으므로 볼륨 ID의 앞 20자로 찾습니다.

```bash
DISK=/dev/disk/by-id/virtio-$(echo "<볼륨 ID>" | cut -c1-20)
lsblk -o NAME,SIZE,SERIAL,FSTYPE "$DISK"
sudo wipefs "$DISK"
```

크기가 맞는지 확인하세요. `wipefs`가 **무엇이든 출력하면 멈추세요.** 이미 데이터가 있는 볼륨입니다. 다음 명령은 볼륨의 데이터를 모두 지웁니다.

```bash
sudo mkfs.ocfs2 -N 8 -L shared --cluster-stack=o2cb --cluster-name=shared "$DISK"
```

`-N 8`은 동시에 마운트할 수 있는 서버 수입니다.

## 5. 마운트 (서버마다 차례로)

```bash
sudo mkdir -p /mnt/shared
sudo mount -t ocfs2 -o nosuid,nodev,noatime "$DISK" /mnt/shared
sudo mounted.ocfs2 -f
```

두 번째 서버까지 마운트하면 `Nodes`에 `vm1, vm2`가 모두 나와야 합니다. 실패하면 `sudo dmesg | tail`에서 원인을 확인하세요. `node mismatch`는 3번의 설정이 서로 다르다는 뜻이고, `No connection established`는 TCP 7777이 막혔다는 뜻입니다.

`/etc/fstab`에는 넣지 마세요. 오래 꺼져 있던 서버가 옛 설정으로 마운트하면 데이터가 깨질 수 있습니다.

## 사용할 때

- 서버마다 다른 파일에 쓰세요. 잠그지 않고 같은 파일에 동시에 쓰면 이어 쓰기(`>>`)도 내용이 사라집니다. 같은 파일에 써야 하면 [사용자 가이드의 `flock` 예시](user-guide.md)를 따르세요. `fcntl` 잠금(SQLite 등)은 서버 사이에 적용되지 않습니다.
- **서버를 추가하거나 뺄 때는** 모든 서버에서 마운트를 해제하고 3번 설정을 모두 똑같이 바꾼 뒤 `sudo systemctl restart o2cb`를 실행하고 다시 마운트하세요.
- **볼륨을 분리하거나 서버를 끄기 전에** 반드시 먼저 마운트를 해제하세요.

```bash
sudo umount /mnt/shared
sudo systemctl stop o2cb
```

마운트를 해제하면 통신이 끊겨도 서버가 재시작하지 않습니다.

## 확인한 범위

3번부터 5번까지, 그리고 마운트 해제를 Ubuntu 24.04(커널 6.8.0-155)와 22.04(커널 5.15.0-208) 가상 머신 한 쌍에서 실행했습니다. 2번의 패키지는 같은 가상 머신에 Afterglow의 준비 스크립트로 설치했습니다. 1번의 OpenStack 명령과 실제 GPU 서버에서는 시험하지 않았습니다. 이 볼륨을 Cinder에서 복제했다면 마운트하기 전에 `sudo tunefs.ocfs2 --cloned-volume <복제한 디스크>`로 UUID를 바꾸세요. 원본과 UUID가 같으면 서로 다른 볼륨으로 구분되지 않습니다.

선택한 이유와 장애 시험 결과는 [공유 볼륨 평가](adr/0002-shared-volume-file-system.md)에 있습니다.
