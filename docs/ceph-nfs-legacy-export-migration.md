# Ceph NFS legacy export 전환 런북 (DMS Lab, 점검 시간용)

작성: 2026-12-17 UTC. 대상: DMS Lab Ceph 클러스터의 NFS 클러스터 `nfs-cephfs`.

이 문서는 점검 시간에 실행할 절차다. 평상시에 실행하지 않는다. 모든 NFS 클라이언트가 수 분간 멈춘다.

이 절차는 아직 한 번도 끝까지 실행되지 않았다. 5-4~5-6의 canary 단계가 첫 검증이다.

## 1. 왜 필요한가

- Ceph 20.2.5의 mgr `nfs` 모듈은 `ceph nfs export rm`을 실행할 때 클러스터의 모든 export를 훑으며 `fsal.cmount_path`를 읽는다. 이 값이 없는 export가 하나라도 있으면 `Error EINVAL: 'cmount_path'`로 실패한다.
- export_id 1–12(Afterglow 레이어 share, 모두 RO)는 예전 버전에서 만들어져 `cmount_path`가 없다. export마다 cephx 사용자 `nfs.nfs-cephfs.<id>`를 따로 쓴다.
- 그 결과 Manila가 NFS share를 지울 때와 NFS 접근 규칙을 회수(deny)할 때 export 제거가 실패한다. share는 `error_deleting`, 접근 규칙은 `error`가 된다(2026-12-17 시험 share `c713600f…`에서 관측).
- Afterglow에서는 NFS share를 지울 수 없다. 관리형 NFS 접근 규칙이 붙은 VM은 삭제 전 규칙 회수에서 409(`접근 규칙 회수가 아직 완료되지 않았습니다`)로 막힐 수 있다.
- CephFS native share(`cephfs` type)는 이 문제와 무관하다.

## 2. 2026-12-17에 확인된 제약 (먼저 읽을 것)

- `ceph nfs export apply`로 `cmount_path`만 추가하면 거부된다. 오류 메시지는 `export FSAL user_id must be 'nfs.nfs-cephfs.manila.3786030a'`이다. `cmount_path`를 넣으려면 사용자도 공용 사용자 `nfs.nfs-cephfs.manila.3786030a`로 바꿔야 한다. 공용 사용자의 caps는 `mds allow rw path=/`, `osd allow rw pool=.nfs namespace=nfs-cephfs, allow rw tag cephfs data=manila`이다.
- 12번 export 하나를 운영 중에 전환하자 cephadm이 NFS-Ganesha 5.9 데몬 3개를 재시작했다. 그 뒤 12번 export를 열지 못했다.
  ```
  reclaim_reset :FSAL :EVENT :start_reclaim failed: Operation not permitted
  create_export :FSAL :CRIT :Unable to mount Ceph cluster for /volumes/_nogroup/09b8abd7-…: Operation not permitted
  ```
- 추정 원인([추정], 미확정): Ganesha가 해당 export의 이전 MDS 세션(엔티티 `client.nfs.nfs-cephfs.12`)을 다른 cephx 사용자로 reclaim하려다 거부됐다. 아래 절차가 새 데몬을 시작하기 전에 이전 NFS 세션을 모두 없애는 것도 이 때문이다.
- 이 추정이 틀릴 수 있다. 그래서 절차는 12번 하나로 먼저 확인하고, 실패하면 즉시 되돌린다.
- NFS 데몬 이미지의 Ganesha 버전은 5.9다(`ceph orch ps --daemon_type nfs`의 VERSION 열). Ganesha 6 이상의 공용 cmount 처리와 다를 수 있다. Ceph 제공 이미지로 NFS 데몬만 올리는 것이 대안이 될 수 있지만 검증하지 않았다.
- 같은 날 되돌림: 12번의 RADOS 객체를 원래 사용자와 키로 복원했고, `ceph orch restart nfs.nfs-cephfs`, `ceph mgr fail`을 실행했다. 이후 MDS에서 12개 legacy 사용자가 storage1·2·4 세 데몬 모두에 `open` 세션을 가진 것을 확인했다.

## 3. 대상

| export_id | cephx 사용자 | 경로(subvolume) | 등록된 클라이언트 수 |
|---|---|---|---|
| 1 | `nfs.nfs-cephfs.1` | `/volumes/_nogroup/1aa0fd04-…` | 6 |
| 2 | `nfs.nfs-cephfs.2` | `/volumes/_nogroup/535d9cfb-…` | 1 |
| 3 | `nfs.nfs-cephfs.3` | `/volumes/_nogroup/98cc402a-…` | 2 |
| 4 | `nfs.nfs-cephfs.4` | `/volumes/_nogroup/328311b4-…` | 9 |
| 5 | `nfs.nfs-cephfs.5` | `/volumes/_nogroup/9bd478c5-…` | 1 |
| 6 | `nfs.nfs-cephfs.6` | `/volumes/_nogroup/11b426f9-…` | 3 |
| 7 | `nfs.nfs-cephfs.7` | `/volumes/_nogroup/2069bafa-…` | 3 |
| 8 | `nfs.nfs-cephfs.8` | `/volumes/_nogroup/8d10bdcf-…` | 3 |
| 9 | `nfs.nfs-cephfs.9` | `/volumes/_nogroup/c5d3a363-…` | 3 |
| 10 | `nfs.nfs-cephfs.10` | `/volumes/_nogroup/61503025-…` | 3 |
| 11 | `nfs.nfs-cephfs.11` | `/volumes/_nogroup/779cef18-…` | 1 |
| 12 | `nfs.nfs-cephfs.12` | `/volumes/_nogroup/09b8abd7-…` | 1 (`172.30.103.191`) |

정확한 경로와 클라이언트 목록은 점검 직전에 3-1의 백업에서 다시 확인한다. 모두 Manila `cephfsnfstype` share이고 RO이다.

NFS 데몬: `nfs.nfs-cephfs.0.241.dms-storage1`, `nfs.nfs-cephfs.1.27.dms-storage4`, `nfs.nfs-cephfs.2.3.dms-storage2`. CephFS는 `manila`, MDS rank 0이 하나다.

## 4. 준비 (점검 전날까지)

1. 클라이언트 VM 소유자에게 알린다. 3절의 등록 IP에 해당하는 VM의 레이어 NFS 마운트가 수 분간 멈춘다.
2. 작업 위치: Mac에서 `ssh dms-ceph1` → `sudo cephadm shell`. 아래 `ceph`/`rados` 명령은 모두 이 shell 안에서 실행한다. cephx 키는 화면에 출력하지 않는다(`ceph auth get-key` 결과는 변수에만 담는다).
3. 점검 시간에는 Afterglow·Manila에서 NFS share 생성·삭제와 접근 규칙 변경이 일어나지 않게 한다. 필요하면 공지한다.

## 5. 절차

### 5-1. 백업 (변경 전 필수)

```bash
TS=$(date -u +%Y%m%dT%H%M%SZ); mkdir -p /tmp/nfs-mig-$TS && cd /tmp/nfs-mig-$TS
ceph nfs export ls nfs-cephfs --detailed --format json > exports-before.json
rados -p .nfs -N nfs-cephfs ls | sort > rados-objects.txt
for o in $(grep -E '^(export-|conf-)' rados-objects.txt); do rados -p .nfs -N nfs-cephfs get "$o" "$o.raw"; done
for i in $(seq 1 12); do ceph auth get client.nfs.nfs-cephfs.$i > auth-$i.keyring; done
chmod 600 *.raw auth-*.keyring
```

이 디렉터리는 cephadm shell이 끝나면 사라진다. 호스트의 root 전용 경로(예: `/root/nfs-mig-$TS`)로 옮겨 보관한다. `*.raw`와 `auth-*.keyring`에는 비밀 키가 들어 있다.

### 5-2. 현재 상태 기록

```bash
ceph orch ps --daemon_type nfs
ceph fs status manila
ceph tell mds.<active-mds> session ls > sessions-before.json   # <active-mds>는 fs status의 active 이름
```

legacy 12개 사용자가 각각 세 호스트에 `open` 세션을 갖는지 본다(2절과 같은 상태여야 한다).

### 5-3. cephadm 자동 재배포 멈춤

```bash
ceph orch pause
```

export를 바꿀 때 cephadm이 NFS 데몬을 곧바로 재시작하지 못하게 하려는 단계다. 재시작 시점은 5-5에서 직접 정한다.

[미확인] 2026-12-17에는 apply 직후 데몬이 재시작됐다. 그 재시작이 cephadm이 한 것인지, mgr `nfs` 모듈이 직접 한 것인지는 확인하지 못했다. pause 상태에서도 apply 직후 데몬이 재시작되면, 이미 시작된 데몬을 5-5처럼 `ceph orch stop`으로 멈춘다(pause 상태에서 stop이 거부되면 `ceph orch resume` 후 멈춘다). 그다음 세션을 정리하고 다시 시작한다.

### 5-4. 12번 하나만 전환 (canary)

```bash
python3 - <<'EOF'
import json
d = json.load(open("exports-before.json"))
shared = "nfs.nfs-cephfs.manila.3786030a"
sel = [e for e in d if e["export_id"] == 12]
for e in sel:
    e["fsal"]["cmount_path"] = "/"
    e["fsal"]["user_id"] = shared
json.dump(sel, open("apply-12.json", "w"), indent=1)
EOF
ceph nfs export apply nfs-cephfs -i apply-12.json      # 기대: state "updated"
ceph nfs export info nfs-cephfs <12번 pseudo>           # user_id·cmount_path 확인
```

### 5-5. NFS 데몬 정지 → 이전 세션 정리 → 시작

```bash
ceph orch stop nfs.nfs-cephfs
# 세 데몬이 모두 stopped인지 확인
ceph orch ps --daemon_type nfs
# 남은 NFS 세션 확인 (client_metadata.entity_id가 nfs.nfs-cephfs. 로 시작)
ceph tell mds.<active-mds> session ls | python3 -c '
import json,sys
for s in json.load(sys.stdin):
    ent = s.get("client_metadata", {}).get("entity_id", "")
    if ent.startswith("nfs.nfs-cephfs."): print(s["id"], ent, s.get("client_metadata", {}).get("hostname"), s.get("state"))'
# 남아 있는 세션은 evict한다 (12번 canary 단계에서는 nfs.nfs-cephfs.12만 대상으로 해도 된다)
ceph tell mds.<active-mds> client evict id=<session id>
# 다시 조회해 대상 세션이 0개인지 확인
ceph orch start nfs.nfs-cephfs
```

- 데몬을 멈추는 순간부터 모든 NFS export가 멈춘다. 시작 후에는 Ganesha grace 기간(기본 약 90초)이 지나야 새 open이 정상 처리된다.
- evict는 해당 클라이언트 주소를 OSD blocklist에 올린다. 새로 시작한 Ganesha는 다른 주소·nonce로 접속하므로 영향이 없다. 그래도 evict 대상은 `nfs.nfs-cephfs.*` 세션으로만 한정한다.

### 5-6. canary 확인

```bash
ceph orch ps --daemon_type nfs                     # 3/3 running
ceph tell mds.<active-mds> session ls              # 공용 사용자가 세 호스트에 open, legacy 11개도 세 호스트에 open
```

세 호스트 각각에서 Ganesha 로그에 export 오류가 없는지 본다. 로그는 그 호스트에서 `sudo podman logs <nfs 컨테이너>`로 본다. 2026-12-17 기준으로 dms-storage2·4는 Mac에서 바로 SSH가 되지 않았다. 확인 경로를 미리 준비한다.

```
grep -E "start_reclaim failed|Unable to mount|Could not create export|validation errors"
```

- 성공 기준: 위 패턴이 세 호스트 모두에서 0건이다. MDS에 공용 사용자 세션이 세 호스트에 모두 `open`이다.
- 실패하면 6절의 롤백을 즉시 실행한다. 원인 분석은 롤백 뒤에 한다.

### 5-7. 나머지 11개 전환

5-4의 선택 조건을 `e["export_id"] in range(1, 12)`로 바꿔 `apply-rest.json`을 만든다. 그다음 apply를 실행하고 5-5와 5-6을 반복한다. evict 대상은 legacy 11개 사용자의 세션 전체다.

### 5-8. 마무리

```bash
ceph orch resume
ceph mgr fail                 # mgr export 캐시를 RADOS와 다시 맞춘다
ceph nfs export ls nfs-cephfs --detailed --format json   # 12개 모두 cmount_path "/", 공용 user_id
```

legacy cephx 사용자(`client.nfs.nfs-cephfs.1`~`12`)는 바로 지우지 않는다. 6절 롤백에 필요하다. 하루 이상 문제가 없을 때 `ceph auth rm`으로 정리한다.

## 6. 롤백 (export 하나 기준, 반복 적용)

```bash
N=12
cp export-$N.raw restore-$N.conf      # 5-1에서 받은 원본 RADOS 객체 (원래 user_id·키·cmount_path 없음)
rados -p .nfs -N nfs-cephfs put export-$N restore-$N.conf
rm -f restore-$N.conf
ceph orch restart nfs.nfs-cephfs
ceph mgr fail
```

- 원본 객체를 그대로 다시 넣으므로 키를 따로 조립할 필요가 없다. 원본이 없으면 2026-12-17 복구 방식을 쓴다. 현재 객체에서 `user_id`를 `nfs.nfs-cephfs.$N`으로, `secret_access_key`를 `ceph auth get-key client.nfs.nfs-cephfs.$N` 값으로 바꾸고, `cmount_path` 줄을 지운다.
- `ceph orch pause` 상태였다면 restart 전에 `ceph orch resume`을 실행하거나, `ceph orch daemon restart <daemon>`을 데몬별로 실행한다.
- 확인: 5-6과 같다. legacy 사용자 세션이 세 호스트에 `open`이어야 한다.
- `conf-nfs.nfs-cephfs` 객체는 export 목록(`%url` 줄)만 담는다. export를 추가하거나 제거하지 않는 이 절차에서는 바뀌지 않는다. 바뀌었다면 5-1의 `conf-nfs.nfs-cephfs.raw`로 되돌린다.

## 7. 전환 후 검증

0. 전환 전 임시 차단을 푼다. 2026-12-17부터 `cephfsnfstype`은 비공개 type이고 `admin` 프로젝트(`e4f1487023f047b59901f28a91876e7b`, 레이어 share 12개의 소유 프로젝트)에만 접근이 허용돼 있다. 그래서 일반 사용자에게는 NFS 생성이 보이지 않는다. 7-1~7-3을 확인할 때 `openstack share type set cephfsnfstype --public True`로 다시 공개한다. 공개 뒤에도 admin 프로젝트 접근 항목은 남아 있어도 된다.
1. Afterglow 임시 멤버로 `cephfsnfstype` NFS share를 만들고, IP 접근 규칙을 추가한다. 규칙이 `active`가 되는지 확인한다.
2. 접근 규칙을 회수한 뒤 share를 삭제한다. share가 Manila에서 사라지는지 확인한다(`error_deleting`이 아니어야 한다).
3. 관리형 NFS grant가 붙은 시험 VM을 삭제할 때 409 없이 정리되는지 확인한다(선택).
4. 레이어를 마운트한 VM 하나에서 레이어 경로를 읽을 수 있는지 확인한다(소유자 협조 필요).
5. 결과를 `docs/testing.md` 형식의 수령 기록으로 남긴다.

## 8. 참고 기록

- Afterglow 1.54.6/1.54.7 OpenSpec 기록: `openspec/changes/archive/2026-12-17-fix-file-storage-nfs-create/tasks.md`
- 배포 서버 백업(2026-12-17, export JSON. 키 없음): `/etc/kolla/afterglow-release-backups/nfs-exports-20261217T032358Z`, `-032421Z`, `-032734Z`
- 관련 이슈: [rook/rook#16057](https://github.com/rook/rook/issues/16057) (`KeyError: 'cmount_path'` on export rm)
