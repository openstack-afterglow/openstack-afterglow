# Palimpsest — 레이어드 VM

> afterglow가 제공하는 **레이어드 VM** 기능의 공식 명칭.
> 작성일: 2026-07-27 | 대상: 관리자 / 개발자

Docker 이미지처럼 패키지 환경을 레이어로 쌓되, 컨테이너가 아니라 **VM 안에서 OverlayFS로 직접 마운트**한다.
지운 글 위에 새로 쓴 층이 비쳐 보이는 양피지(palimpsest)에서 이름을 따왔다.

---

## 1. 왜 이 문서가 필요한가 — 레이어 서브시스템 3세대

afterglow에는 역사적으로 레이어 관련 코드가 **세 갈래**로 자라났다. 이 관계를 모르면 어느 코드를 고쳐야
하는지 판단할 수 없다.

| 세대 | 모델 (`backend/app/models/db.py`) | 주요 코드 | API | 상태 |
|------|-----------------------------------|-----------|-----|------|
| 1세대 "library" | `LibraryRecipe`(236) `LibraryBuild`(261) `LibraryCatalog`(694) | `services/library_builder.py`, `library_recipes.py` | `/api/v1/libraries` | 독립 파일 스토리지 카탈로그 보존; 일반 VM wizard 소비 선택은 제거 |
| 2세대 "union" | `UnionLayer`(492) `UnionTemplate`(542) `UnionUserMount`(562) | `services/union_layers.py`, `scripts/layerbuild.py`, `scripts/envmgr-*.sh` | `/api/v1/union` | 코드만 존재, 인프라 미배포 |
| 3세대 "squashfs" | `LayerBuild`(296) `LayerConsume`(350) `LayerArtifact`(373) `LayerProfile`(469) | `services/layer_build.py`, `layer_builder.py`, `recipe_blocks.py`, `cloud_init_builder.py`, `dockerfile_import.py`, `builder_vm.py`, `manila.py` | `/api/v1/admin/libraries` | 관리자 빌드·소비 보존; 공개 `/api/v1/libraries/squashfs` 제거 (local source) |

3세대 운영 상태는 기존 squashfs 경로도 포함한다. 아래 4.4의 Dockerfile 전체-root/Cinder-upper 경로는 DMSLab OpenStack에서 루트·단계 빌드, 캐시 재사용, SSH 소비 VM(`afterglow-pal-proof-20260927`, `c8b5e99e-83b5-4199-8f9f-dec2343e759d`), 재부팅 후 overlay/upper 영속성, 임시 빌더 정리까지 검증했다. Afterglow 1.29.0 백엔드·워커·프런트엔드는 Kolla에 배포되었지만, 운영자의 인증된 Dockerfile 빌드·소비 화면과 API는 아직 검증되지 않았다.

### Palimpsest의 처리 방침

| 대상 | 처리 |
|------|------|
| 3세대 squashfs 파이프라인 | **흡수** — Palimpsest 코어다. 코드 경로와 스토리지 전략을 유지한 채 확장한다 |
| 2세대 union | **폐기** — `/api/v1/union` 표면과 `union_layers.py`·`layerbuild.py`·`envmgr-*.sh`를 제거한다. 다만 `union.md`의 설계 원칙(content-addressable, single-parent, 3-lock, GC 규칙)과 결정적 해시 개념은 Palimpsest로 이식한다. `union_*` 테이블은 데이터 보존을 위해 남긴다 |
| 1세대 library | 독립 파일 스토리지 카탈로그는 **보존**한다. 일반 VM 생성 위저드의 library 소비 옵션·호출은 제거했다. |

> **읽는 순서**: 이 문서 → `docs/squashfs-layer-pipeline.md`(운영 중인 파이프라인의 상세) → `union.md`
> (설계 원칙의 출처, 단 구현 현황 서술은 낡았음).

---

## 2. 용어

| 용어 | 의미 |
|------|------|
| **레이어(layer)** | 불변(read-only) 파일 트리 하나. squashfs `.sqsh` 파일로 봉인되어 레이어 전용 Manila NFS share에 저장된다 |
| **digest** | 레이어의 정체성. `.sqsh` blob 바이트의 sha256 → `sha256:<64hex>` |
| **chain_id** | 스택 전체의 정체성. `chain_id(root)=blob_digest(root)`, `chain_id(n)=sha256(chain_id(n-1) + " " + blob_digest(n))` |
| **부모(parent)** | 이 레이어가 그 위에 쌓인 직계 상위 레이어. 단일 상속(0개 또는 1개) |
| **봉인(seal)** | 빌드 완료 후 share의 RW access rule을 회수해 RO 전용으로 만드는 것 |
| **프로파일(profile)** | 함께 마운트할 레이어 집합에 이름을 붙인 것 (`LayerProfile`) |
| **소비(consume)** | 프로파일을 마운트한 VM을 만드는 것 (`LayerConsume`) |
| **허브(hub)** | 레이어를 digest로 저장·검색·배포하는 저장소 |
| **번들(bundle)** | 부모 체인 전체를 담은 OCI image-layout 디렉터리/tar |

---

## 3. digest 규칙

**digest = `.sqsh` blob 바이트 자체의 sha256.**

`union.md` §3.3이 제안한 "결정적 tar 해시"(같은 recipe → 같은 해시)를 채택하지 않는다. `union.md` §6.4가
스스로 결론냈듯 같은 recipe를 재실행해도 해시는 보통 달라지기 때문이다. blob digest는 대신 이 셋을 준다:

1. 이미 share에 존재하는 산출물에 그대로 적용 가능 → **백필 가능**
2. 다운로드 후 재계산만으로 **검증 가능**
3. OCI blob digest와 의미론이 같아 허브 번들이 **OCI image-layout에 그대로 매핑**

파생 값:

- `config_digest` — 레이어 메타 JSON(name/kind/ubuntu_base/packages/parent digest…)을 `sort_keys` 정규화한 sha256.
- `chain_id` — 위 표 참조. "이 스택 전체가 동일한가"를 O(1)로 비교하므로 Dockerfile 빌드 캐시와
  프로파일 중복 제거의 근거가 된다.

`blob_md5`는 외부 도구 호환을 위한 **보조 검색 키**다. 식별과 무결성의 권위는 언제나 sha256이며,
md5를 보안 목적으로 쓰지 않는다.

정책은 union.md를 계승한다 — **"재현 = 기존 레이어 재사용", "재빌드 = 새 digest로 새 레이어 추가."**
기존 레이어를 덮어쓰지 않는다.

---

## 4. 저장과 마운트

### OpenStack (운영 경로)

레이어마다 전용 Manila **NFS** share를 만들고 `.sqsh`를 넣는다. 소비 VM은 cloud-init으로 각 share를
RO 마운트 → `.sqsh` loop-mount → OverlayFS 합성한다. 상세는 `docs/squashfs-layer-pipeline.md`.

```
afterglow-layer-<name>-<token>/
  images/<name>-<ts>.sqsh
         <name>-latest.sqsh
  _build_logs/…
```

### 로컬 KVM

허브 번들을 호스트에 그대로 펼친 뒤 **virtio-blk 읽기 전용 디스크**로 붙인다. 번들이 OCI
image-layout 이므로 펼친 배치가 곧 레이어 경로다 — 변환 단계가 없다.

```
<kvm_layer_root>/blobs/sha256/<hex>     # 허브 blob store 와 같은 배치
```

게스트는 `/dev/vdX` 가 아니라 **`/dev/disk/by-id/virtio-<serial>`** 로 디스크를 찾는다. 부착 순서와
게스트 디바이스 이름 순서는 보장되지 않기 때문이다. serial 은 digest 앞 20자다(QEMU 가 20자로 자른다).

레이어 수 상한은 25개(`vdb`~`vdz`). 그 이상은 레이어를 병합하거나 EROFS 다중 blob 병합을 검토한다.

설정은 `[palimpsest] kvm_uri` / `kvm_layer_root` / `kvm_state_dir`. `kvm_uri` 가 비면 기능 비활성.
`libvirt-python` 은 별도 extra 다 — `uv sync --extra kvm`.

수동 검증 절차는 **[로컬 KVM 런북](palimpsest-local-kvm-runbook.md)** 참조. 이 경로는 CI 로 검증할 수 없다.

### virtio-blk / virtio-scsi (OpenStack) — 미구현

**Cinder는 read-only 멀티어태치를 지원하지 않는다**(2차 이후 attach는 RW, read-only 정책은 future work,
암호화 볼륨 multiattach 불가). 따라서 레이어 볼륨 1개를 여러 소비 VM에 RO로 공유할 수 없고, virtio는
NFS의 마운트 옵션 교체가 아니라 **다른 스토리지 토폴로지**(VM당 볼륨)다.

착수 게이트는 **Cinder 백엔드가 Ceph RBD인가**이다. RBD면 COW clone으로 저렴하지만, 아니면 VM당 전체 복사가
되어 비현실적이다. 구현 계획은 `openspec/changes/palimpsest-layered-vm/` Phase 6 참조.

---

## 4.4. Dockerfile 로 레이어 빌드

관리자 `/admin/libraries`는 레이어 탐색을 기본으로 열며 `tab=catalog|studio|profiles|artifacts|builds|instances`로 작업을 구분한다. **빌드 생성**은 실제 active 기반 이미지, 정확한 봉인 profile/digest, 또는 기존 Dockerfile의 명시 선택에서 시작한다. 새 이미지 선택은 해당 UUID를 FROM에 넣어 기존 lint가 같은 이미지를 해석했는지 확인한다. Profile 선택은 실제 child-first leaf와 완전한 artifact 계보/digest를 확인한 뒤 digest-pinned FROM을 사용하며 legacy/불명 profile을 임의 기반으로 바꾸지 않는다. 선택 전에는 기본 FROM 오류를 표시하지 않지만 선택·편집한 문서의 실제 lint 오류는 보존한다.

Studio의 `step=editor`는 검증된 in-memory source 선택 이후에만 열린다. 기반을 다시 고르면 첫 FROM만 교체/추가하고 기존 RUN·ENV·WORKDIR 본문은 유지한다. URL·파일·직접 작성·고정 GitHub 입력과 기존 빌드/VM 생성 API는 그대로다. 뒤로/앞으로·작업 탭 전환은 자동 저장·빌드·VM 생성이 아니며 레이어 검색과 과거 작업/프로필/아티팩트/실행 기록의 기존 권한·불변 ID·오류·정리 경계를 유지한다.


Glance 이미지 기반 Dockerfile은 전체 루트(`dockerfile-root` squashfs)에서 시작하는 레이어 체인이고, 이후 지원하는 명령마다 변경분(`dockerfile` squashfs) 한 개를 봉인한다. 현재 native lint와 Studio의 plan/build 입장에는 FROM 외에 RUN·COPY·ADD·ENV·WORKDIR 같은 레이어 생성 명령이 최소 하나 필요하다. FROM-only도 정확한 기반 이미지를 해석할 수 있지만 문서 전체는 valid=false이며, source 선택 뒤 editor에서 실제 진단을 유지한 채 본문을 작성한다. FROM 해결 성공을 빌드 가능으로 바꾸지 않는다. 임시 builder 자체의 `/usr`나 부팅 후 변경된 root를 FROM의 대체물로 사용하지 않는다.

| 소스 | 엔드포인트 | 빌드 컨텍스트 |
|---|---|---|
| GitHub (commit 고정) | `POST /api/v1/admin/libraries/imports/dockerfile` | 커밋 archive — `COPY`/`ADD` 사용 가능 |
| 업로드(inline) | `POST /api/v1/palimpsest/builds/dockerfile` | **없음 — `COPY`/`ADD` 거부** |

`POST /api/v1/palimpsest/builds/dockerfile/plan`은 캐시를 포함한 빌드 계획을 미리 본다.
`POST /api/v1/palimpsest/builds/dockerfile/lint`는 관리자 전용 읽기 검사다.
`{"dockerfile":"FROM ubuntu:24.04\nRUN true", "layer_prefix":"demo"}`를 받아
`valid`, `diagnostics` (`line`, `message`), `warnings` (`line`, `message`), `from`
(`line`, `ref`, `kind`, `image`, `parent`, `error`, `note`, `completions`) 및 `layers`
(`new`, `inherited`, `total`, `limit`, `by_instruction`)를 반환한다. 문법 오류가 여러 줄이면
한 번에 모두 보고, 해석 가능한 FROM은 문법 오류와 무관하게 미리 확인한다. `from.image`는
활성 Ubuntu Glance 이미지 목록의 항목이며 부모 참조는 `from.parent`에 계보 깊이까지 포함한다.
tag가 모호하면 `completions[].ref`를 FROM에 복사할 수 있다. 로컬 KVM 디스크 상한 25개를
넘으면 `warnings`로 알리되 OpenStack 빌드 제출을 막지는 않는다. 린트는 잡·빌드 캐시·VM을
생성하지 않고 실제 `/plan`과 빌드는 독립적으로 다시 검사한다. 인라인과 URL/파일 입력에는
빌드 컨텍스트가 없으므로 `COPY`/`ADD`를 오류로 보고한다.
`FROM` 행이 유효하지 않아도 뒤따르는 정상 지시어의 예상 레이어 수는 계속 계산한다.
부모 레이어에 Glance base image ID가 없으면 lint와 plan/build 모두 snapshot 백필 오류를 반환한다.
Glance 조회 장애는 인라인 plan/build에서 내부 오류나 자격 증명 원문을 노출하지 않고 안전한 오류로 반환한다.

### 지원하는 문법

- `FROM ubuntu:18.04|20.04|22.04|24.04` — 새 체인을 시작한다. 그 버전에 해당하는
  active Glance 이미지가 정확히 하나일 때 자동 선택한다. 같은 이름의 정확한 Glance 이미지가
  있으면 이름 조회가 먼저 적용된다. 후보가 둘 이상이면 lint가 제시한 개별 이미지 이름/UUID를
  FROM에 넣어 지정한다. 다른 Ubuntu release tag는 거부한다.
- `FROM <Glance image name:tag>` (또는 image UUID) — 현재 관리자의 Glance catalog에서 정확히
  일치하는 이름을 우선, 이어 UUID를 찾는다. 같은 이름이 여러 개면 `created_at` 최신 이미지
  (동일 시각이면 ID 순서)가 선택되며 lint에 안내한다. 선택된 이미지는 active이고 지원하는
  Ubuntu 이미지여야 한다. Dockerfile 요청에는 별도 `base_image_id` 선택 필드가 없다.
- `FROM palimpsest/<name>@sha256:<64hex>` — 같은 Glance 이미지의 **봉인되고 digest가 준비된 전체 루트**에서 이어진 부모 체인 위에 쌓는다. `/usr` 전용 등 기존 partial-root artifact는 거부한다. Ubuntu base 및 Glance image ID를 부모에게서 상속하며, inline과 GitHub 모두 동일하게 검증한다.
- `RUN` · `ENV` · `WORKDIR` — 각각 레이어가 된다. `FROM palimpsest/<name>@sha256:…`는 부모 전체 계보의 누적 `ENV`와 `WORKDIR`를 복원하며, 자식의 상대 `WORKDIR`와 뒤따르는 `RUN`에도 반영한다. `RUN` 환경은 복합 셸 명령 전체에 전달한다.
- `COPY` · `ADD` — GitHub 소스에서만.

거부: `FROM scratch`, multi-stage `FROM … AS`, `FROM --platform=…`, heredoc,
`RUN --mount/--network/--security`, 그리고 `ARG`/`USER`/`EXPOSE`/`CMD`/`ENTRYPOINT`/`LABEL`/`SHELL` 등.

### 빌드 캐시

`step_digest = sha256("dockerfile-full-root-v2\n" + 부모 chain_id + "\n" + 정규화된 instruction)`. 실행기가 생성하는 guest 파일 형식이 바뀌어 과거 ENV 레이어를 잘못 재사용하지 않도록 v2 namespace를 사용한다. 기존 봉인 artifact의 digest/내용은 변경하지 않는다. 첫 루트는 고정 문자열이 아니라 Glance 이미지 UUID·강한 hash/checksum에 정확히 일치하는 실제 `dockerfile-root` squashfs의 blob SHA-256 및 `chain_id`로 식별한다. 실제 루트 digest가 생기기 전에는 어떠한 단계도 캐시하지 않는다. 각 명령은 직전 artifact의 `chain_id`를 부모로 삼고, GitHub `COPY`/`ADD`는 pin된 commit도 키에 포함한다.

**선두 연속 구간만 재사용한다.** 모든 단계가 캐시에 맞거나 FROM만 있는 경우에도 import job은 정상 완료되어 기존 봉인 체인을 profile에 연결한다(필요하면 SSH 소비 VM 생성). 오래된 partial-root 체인, 이미지 지문 불일치, 미봉인/미완성 digest는 캐시나 FROM 부모가 될 수 없다.


### 전체 루트 빌드와 SSH 소비

빌드는 service-project 일회용 Ubuntu builder에 **부팅하지 않은** Glance→Cinder 볼륨 복제본을 attach하고, 볼륨 serial을 확인해 read-only로 mount한다. `/dev`, `/proc`, `/sys`, cloud-init state, 머신 ID, SSH host/private key를 제외하고 전체 root squashfs를 별도 Manila NFS share에 만든다. builder는 root와 각 명령의 OverlayFS upper 변경분을 개별 share에 쓰고 byte SHA-256·MD5·size를 계산한다. 모든 단계가 성공한 뒤 첫 번째 share에 token-bound manifest를 원자적으로 저장하고 Nova console에도 보고를 시도한다. 정상 SHUTOFF를 확인한 다음 console 출력 여부와 무관하게 일회용 SSH VM에 각 share의 read-only 권한만 부여해 NFS manifest의 token·순서를 확인하고 모든 실제 squashfs 바이트의 SHA-256·MD5·size를 다시 검증한다. 실패·누락은 봉인하지 않는다. 검증 뒤 검증 VM/접근 권한, builder 접근 권한 및 임시 Nova/Cinder/Neutron 자원을 정리한 다음에만 root→명령 순서의 parent/chain digest와 profile을 한 DB 트랜잭션으로 봉인한다. 실패한 미봉인 share는 정리한다.

DMSLab에서 관측한 virtio serial은 Cinder UUID의 하이픈 포함 앞 20자다. 소비 helper는 `/dev/vdX` 순서 대신 전체 UUID, compact UUID 또는 정확히 20자인 dashed/compact 접두사를 전체 공급된 volume ID inventory와 대조한다. 여러 ID/장치에 맞는 접두사는 거부한다. 실제 whole-disk `virtio_blk`와 kernel RO를 lower마다 확인하고 부트 디스크·layer ID와 충돌하는 upper는 포맷하지 않는다.

Glance 복제본은 builder 부트 이미지의 파일시스템 UUID를 그대로 가진다. `findmnt SOURCE /`가 복제본을 부트 장치로 잘못 나타내는 환경에서 builder는 실제 `/` mount의 `MAJ:MIN`과 각 block device의 `MAJ:MIN`을 비교한다. 유일한 부트 디스크를 확인하지 못하면 안전하게 거부한다.

재사용하는 각 ancestor는 읽기 전용 NFS에서 SHA-256을 검증하며 일회용 builder 로컬 디스크에 복사하고 input share를 먼저 unmount한다. SquashFS lower의 backing file은 로컬 복사본이다. 빌드 완료 시 manifest를 저장하고 lower를 해제한 뒤 `losetup -a`의 backing path가 일치하는 loop만 detach하고 output NFS share를 unmount한 후 shutdown한다. 실제 NFS-backed SquashFS loop는 `losetup -j`에서 누락되고 `losetup -a`로 detach를 시도해도 input share를 `device is busy`로 붙잡았으므로 입력 blob을 직접 loop mount하지 않는다.

Manila가 동일 share에 반환한 여러 NFS export 위치는 builder 입력/출력과 일회용 검증 VM에서 순서대로 시도한다. 각 mount 최대 15초, 전체 180초·12회전 이내이며 모든 위치가 실패하면 봉인을 거부한다. 검증 manifest 또는 byte digest가 틀리면 mount 성공과 무관하게 봉인을 거부한다. `ENV` delta는 일반 SSH의 비로그인 명령에 `sshd SetEnv`, login shell과 대화형 세션에 profile script, systemd 서비스에 `DefaultEnvironment`로 전달한다. `WORKDIR`는 이후 `RUN`과 대화형 로그인 셸의 시작 디렉터리이며 비로그인 SSH 명령에 임의 `cd`를 강제하지 않는다.

두 import API의 선택적 `consumer`는 flavor, network, server 이름과 SSH keypair 또는 public key를 받는다. SSH 공개키와 placement는 인증된 관리자 요청 중 확정하며 비밀키는 저장하지 않는다. import 응답은 `consumer_requested`, `consumer_status`, `consume_id`를 제공하고 완료 뒤 `/api/v1/admin/libraries/consumes/{id}`로 작업을 추적한다. 소비 VM은 child-first 변경분들과 전체 root를 NFS read-only·digest 검증 후 합성하고 전용 쓰기 upper를 사용한다. `/var/lib/cloud`와 머신 identity는 원래 bootstrap disk에서 유지한다. 활성화는 initramfs root overlay 부팅·재부팅 뒤 health token이 관측될 때에만 완료된다. SSH username에 `root`는 허용하지 않는다. 이미지 내용 실행과 NFS export는 관리자 권한·service project 정책에 한정한다.

관리자 `POST /api/v1/admin/libraries/consume`는 `transport: "nfs" | "block"`을 받으며 생략 시 `nfs`다. 다른 값과 명시적 null은 거부한다. 두 import API가 공유하는 `DockerfileConsumerRequest`도 같은 transport를 받지만, 즉시 import+block 소비는 **관리자 인가 후, GitHub 다운로드·Glance/부모 계획 전에 422**로 거부한다. 먼저 import를 봉인하고 정확한 `import_id`로 별도 block consume을 요청해야 한다. 일반 사용자는 기존 403을 유지한다. `/api/v1/palimpsest/builds/dockerfile`도 이 관리자 경계를 재사용하며 일반 사용자 native consume endpoint를 추가하지 않는다. 명시적으로 전달된 compute 연결을 다른 service 연결로 바꾸지 않으며 인증 project·연결 marker·service-project snapshot과 `expected_project_id`를 일치시킨 뒤 run을 admission한다.

`089_layer_block_consumes.sql`은 `layer_consumes.transport VARCHAR(16) NOT NULL DEFAULT 'nfs'`, nullable `run_id CHAR(32)`, `resources JSON`, `cleanup_state VARCHAR(32)`를 추가한다. 기존 행은 NFS이며 lifecycle ledger 필드는 기존 행과 생성 직후에 null일 수 있다. `resources`는 소비 lifecycle이 관리하는 내구성 ledger이며 자원 인증/권한 계약이 아니다. 소비 행의 `project_id`는 확정된 service-project snapshot에서 가져오고, share가 아직 없는 생성 시점에는 `share_id`를 빈 문자열로 기록한다. 새 ORM/writer 실행 전에 manifest에 등록된 migration 적용이 필요하며, 기존 writer는 새 컬럼의 기본값/null을 사용할 수 있다. 운영 schema·mixed-version·rollback 검증은 이 문서 변경으로 입증하지 않는다.

전체 루트 소비자는 첫 부팅 시 각 share의 Manila NFS export 후보를 순서대로 시도하고 실제 `.sqsh` digest를 검증해 Cinder `blobs/`에 보관한 뒤 NFS를 해제한다. root fstab에 NFS 자동 마운트를 남기지 않으므로 다음 부팅은 해당 로컬 blob으로만 진행한다. 기존 `/usr` 전용 소비자의 fstab 마운트 동작은 유지한다.

Import의 `artifact_ids`와 소비 레코드는 root→delta 계보 순서로 저장한다. 소비 validation은 이 순서로 parent 연결을 확인한 뒤 guest NFS manifest에만 delta→root(child-first)로 뒤집어 제공한다. 저장된 ID를 먼저 뒤집으면 전체 루트 계보 검사에서 소비 VM 생성이 거부된다.

완료된 Dockerfile 작업 기록에서 새 VM을 실행할 때는 관리자 `POST /api/v1/admin/libraries/consume`에 `import_id`와 VM 설정을 보내며, `profile_name`을 함께 보내지 않는다. 서버는 작업에 기록된 정확한 `artifact_ids`가 모두 봉인된 연속 root→delta 계보인지 다시 확인하고 같은 IDs를 소비 레코드에 고정한다. 프로필이 나중에 다른 artifact를 가리켜도 과거 작업의 VM 내용은 바뀌지 않는다. 별도 `profile_name` 선택자는 기존 관리 API 호환용으로 유지한다.

Nova console이 없는 설치에서는 root 소비 VM의 guest health unit이 overlay `/`와 SSH 활성화를 확인한 다음 `/run/afterglow-layer-ready`에 일회용 token을 기록한다. Backend는 VM 생성 시 생성한 임시 Ed25519 공개키만 guest의 사용자 계정에 넣고, private key로 SSH에서 token·`findmnt / = overlay`·SSH active를 확인한다. SSH만으로 상태를 증명한 경우 임시 공개키 회수까지 성공해야 `active`가 된다. Console로 상태를 증명한 경우 회수는 시도하고 실패를 경고로 남긴다. 모든 경우 local private key 파일은 삭제한다. 연결·token·root 상태를 확인할 수 없으면 VM을 `active`로 기록하지 않으며 진단 가능한 VM을 보존한다. Backend에서 소비 VM의 provider IP:22에 도달할 수 있어야 console 없는 환경의 readiness proof가 가능하다.

소비 생성은 별도의 빈 Cinder volume(`upper_volume_size_gb`)을 먼저 준비하고 Nova server의 비부팅 block-device mapping(`boot_index=-1`, `delete_on_termination=true`)으로 붙인다. 첫 부팅 guest는 volume UUID의 serial과 부팅 디스크가 아닌 빈 장치를 검증한 뒤 **그 volume만** ext4로 포맷한다. NFS의 모든 `.sqsh`는 SHA-256 검증 후 같은 volume의 `blobs/`에 복사하며 upper/work도 그곳에 둔다. `layer-identity-merge.py`는 부팅하지 않은 Glance 루트에 아직 없는 첫 부팅 cloud-init SSH 계정(`ubuntu` 등)을 실제 소비자 `/`의 `/etc/{passwd,shadow,group,gshadow}`에서 `$ROOT_UPPER/etc`로 병합하고 `/home/<user>` 및 `.ssh` 소유권을 맞춘다. `$ROOT_UPPER/etc/fstab`에는 `/boot`·`/boot/efi`만 남기고 `multi-user.target.wants/layer-{activate,health}.service`와 `initramfs-tools` hook(`prereqs` 인자 처리 포함)을 보존한다. initramfs는 저장된 파일시스템 UUID로 volume을 mount해 네트워크 없이 child-first root stack을 구성한다. Nova 생성 전 실패하면 Cinder volume·port·access rule을 정리하고, 생성 후 health 실패는 VM과 진단 가능한 attached volume을 보존한다. 기존 `/usr` profile은 이 부팅 경로와 volume allocation을 사용하지 않는다.

Image-backed 부트와 별도 upper를 함께 요청할 때는 Nova BDM에 Glance 이미지와 일치하는 `image→local, boot_index=0` 항목, 그리고 `volume→volume, boot_index=-1` upper 항목을 모두 보낸다. 비부팅 볼륨만 BDM으로 전달하면 실제 Nova가 부트 순서를 거부한다.

### Cinder/RBD block 소비

관리자 `PUT /api/v1/admin/libraries/artifacts/{artifact_id}/block-source?store_id=<rbd-store>&member_project_id=<project>`의 body는 봉인된 원래 SquashFS 바이트다. 길이·SHA-256·magic 검증을 provider/DB 변경보다 먼저 완료한다. `088_layer_block_sources.sql`의 nullable `layer_artifacts.block_source`에 artifact/blob/chain/길이와 owner/store/member, 미리 정한 Glance UUID·upload UUID를 기록한 뒤 raw/bare 원본을 게시한다. 재시도는 같은 내구성 UUID를 회수하며 임의 새 이미지로 대체하지 않는다. GET 같은 경로는 source 상태를 반환한다. Glance 원본은 protected/shared이며 member 프로젝트의 실제 acceptance와 정책은 별도 prerequisite다. 일반 artifact DELETE는 source reservation이 있으면 409이고, reservation이 없는 share DELETE도 같은 artifact row lock을 사용한다. 요청 취소 시 provider thread와 SQL 처분을 drain할 때까지 그 lock을 유지한다.

Block consume은 검증한 RBD volume type·실제 프로젝트 quota와 봉인 source를 사용해 **VM별** image-backed layer 볼륨을 만든다. 레이어 readonly flag를 확인한 뒤 `boot_index=-1`으로 attach하고 writable upper는 별도 빈 volume이다. Lower는 sealed 길이만 SHA-256으로 확인하고 raw device를 read-only SquashFS로 직접 mount한다. SquashFS 파일 복사·loop mount·네트워크/NFS fallback을 사용하지 않는다. root→delta IDs는 DB에 보존하고 mount manifest만 child-first로 뒤집는다. 공급자가 RBD·원본 visibility·readonly를 증명하지 못하면 실패하며 NFS로 자동 전환하지 않는다.

Upper는 부트 ancestry·모든 layer ID와의 alias·whole-disk/driver/RW·partition/signature를 검사하고 **전체 디스크가 zero인지** 확인한 뒤 정확한 장치만 ext4로 포맷한다. 재부팅은 Cinder identity를 다시 resolve하고 저장된 ext4 UUID를 확인하며 serial 없는 장치/partition까지 포함해 중복 FSUUID를 거부한다. initramfs hook은 `prereqs`에서 즉시 끝나고 Bash/GNU·block/ancestry helper 및 `virtio_blk`, `squashfs`, `overlay`, `ext4` 모듈을 명시적으로 포함한다. 런타임 config/manifest/upper identity는 mounted bootstrap root에서 읽으며 build-host의 임시 config 복사에 의존하지 않는다.

`layer_consume_resources`는 CREATE 전에 intent/name/ownership metadata를 commit하고 CREATE의 transport/status 재시도를 끈다. 응답 유실은 UUID discovery를 위한 pending으로 보존하며 확정된 HTTP rejection만 rejected로 기록한다. Cleanup은 row lock으로 새 원장과 병합해 concurrent rejection/deleted 증거를 되돌리지 않는다. 단건·bulk VM 삭제와 관리자 `DELETE /api/v1/admin/libraries/consumes/{id}`가 동일한 cleanup을 사용한다. 정확한 managed Manila grant denial이 실패/pending이면 VM·tracking·원장을 유지하고, 인가된 callback이 없는 자동 cleanup도 해당 grant를 버리지 않는다. 소유 FIP를 아직 bound된 port로 발견·DELETE·정확한 404 확인한 뒤 Nova와 port를 제거한다. 불확실한 CREATE/discovery/delete 결과는 재시도 가능한 pending으로 남고 외부/다른 run 자원과 공유 Glance source는 지우지 않는다.

Opt-in smoke는 `backend/.venv/bin/python scripts/layer-block-smoke.py --help`를 따른다. 기본은 기존 consume 관찰이며 `--exercise`와 `--cleanup`이 생성/회수의 명시적 선택이다. 원본 SDK scope와 `--expected-project`를 먼저 대조하고 token을 출력/파일로 저장하거나 helper/payload를 cloud로 전송하지 않는다. 로컬 SDK/SQL/TCG 증거와 실제 Cinder/RBD·Glance membership·cloud-init/SSH·운영 acceptance는 [`testing.md`](testing.md)에 구분한다.


### 🔴 보안

**inline Dockerfile 의 `RUN` 은 임의 셸 명령이다.** 실행은 격리된 임시 Builder VM 안에서만 일어나고
모든 보간이 `shlex.quote` 되지만, 그럼에도 이 경로는 **관리자 전용**이다. 일반 사용자 개방은
격리 강도·쿼터·네트워크 정책이 선행되어야 하는 별도 결정이다.

GitHub context는 커밋 SHA를 고정하고 archive path traversal·link·special entry를 거부한다. 압축 archive 50MiB, 압축 해제 일반 파일 총량 512MiB, entry 5000개가 상한이다. 이 경로는 임의의 GitHub 저장소/스크립트를 관리자 권한의 일회용 builder에서 실행하므로 신뢰할 수 있는 소스만 선택한다.

## 4.5. 허브 (레이어 레지스트리)

레이어를 digest로 저장·검색·배포하는 기존 Hub와 4.6의 프로젝트 package registry는 다른 모델이다.
현행 Afterglow는 독립 Hub의 BFF이며 `service_palimpsest_enabled`로 기능을 제한한다.
일반 legacy JWT Hub 경로는 설정 URL 또는 caller catalog를 사용하지만, browser package BFF와 native key gateway는
신뢰된 `SERVICE_PALIMPSEST_INTERNAL_URL` / `[services] palimpsest_internal_url`이 필수이고 없거나 비면 503이다.
이전 Afterglow 로컬 설정 `[palimpsest] hub_local_path`는 현행 Hub 활성화 조건이 아니다.

### 대시보드의 Hub 이미지/레이어

`/palimpsest/packages`의 기본 **Hub 이미지/레이어** 탭은 현재 호출자가 볼 수 있는 기존 Hub metadata를 읽는다. 별도 **네이티브 패키지** 탭의403은 그 탭에만 표시하며 **로컬 사용 가이드**도 계속 열 수 있다. 관리자 빌드·소비 스튜디오를 이 페이지의 VM 실행 기능으로 대신하지 않는다.

Exact name, SHA-256 접두사4–64hex, kind·architecture·disk format으로 서버 검색한다.50개+lookahead1개 페이지이며 표시된 항목 수·offset은 전체 inventory 수가 아니다. Shared/public artifact는 다른 project 소유라도 Hub가 허용한 가시성대로 보인다. 상세에서 전체 digest·JSON·ancestor chain/완전성을 확인하고, incomplete/orphan 레이어에는 VM 실행 버튼을 제공하지 않는다.

최근 build/export는 각각 최대20개이며 status·제공된 progress/error·시작/완료 시각과 마지막 성공 관측만 표시한다. 누락된 계측을0%/정상으로 바꾸지 않고, 실패·권한 거부·directory 장애·정상 빈 목록을 구별한다. 선택적30초 자동 갱신은 hidden tab에서 멈추며 요청이 겹치지 않는다.

Artifact와 build/export의 UTC 시각은 브라우저 시간대와 선택 언어로 표시한다. Hub가 timezone 없는 ISO datetime을 반환해도 UTC로 읽고, 명시적 timezone과 마지막 성공 관측의 epoch가 가리키는 실제 시각은 보존한다.

현재 JWT·user·project와 permission snapshot/Hub capability가 모두 유효해야 액션을 사용한다. 갱신·권한 조회 pending/error에서는 이전 데이터와 액션을 가리고, token/filter/ABA 전환의 늦은 응답은 버린다.64MiB 이하는 인증된 stream·길이·SHA-256 검증 후 저장하며 손상/크기 초과/미지원 브라우저/권한 변화에는 저장하지 않는다. 더 큰 파일의 CLI 경로는 아래 로컬 가이드의 원본 user/project 검증을 먼저 통과해야 한다.

### Build & Run: Hub 이미지 빌드와 VM 실행

`/palimpsest/packages`의 **빌드 및 실행 (Build & Run)** 탭은 독립 Hub의 이미지 잡과 인스턴스를 사용한다. 관리자 `/admin/libraries`의 Manila squashfs 스튜디오나 네이티브 패키지 탭을 대체하지 않는다. 현재 Afterglow 브라우저 JWT의 사용자·프로젝트와 Hub `/me`의 현재 capability를 확인한다. 실제 제출·가시성·제어 권한은 Hub가 다시 판정한다. 목록 읽기 권한으로 VM을 제어할 수 없고, 프로젝트 쓰기 권한으로 다른 일반 회원의 VM을 제어할 수 없다. Start server와 dev 위임 갱신은 생성자만 할 수 있다. 프로젝트·사용자 전환 시 이전 scope의 폼·영수증을 비우고 늦은 응답은 적용하지 않는다.

이 작업 공간은 Palimpsest Hub **0.3.43 이상**이 필요하다.

#### 브라우저 API 범위

아래 경로 앞에 `/api/v1/palimpsest/hub`를 붙인다. BFF는 같은 메서드와 경로를 Hub `/v1`에 전달한다. 이 표는 **새로 추가한 정확한 allowlist**다. 경로 매개변수는 하이픈이 있는 canonical UUID이며, 추가 경로 조각이나 목록에 없는 메서드는 기존 `403 ACTION_DENIED`로 거부한다.

| 메서드 | 상대 경로 | Afterglow 요청 본문 상한 |
| --- | --- | --- |
| GET | `/instance-options` | — |
| POST | `/registry-imports` | 8 KiB |
| POST | `/dockerfile-builds` | 2 MiB |
| POST | `/git-builds` | 64 KiB |
| GET | `/image-jobs`, `/image-jobs/{job_id}` | — |
| GET | `/published-images` | — |
| POST | `/instances` | 256 KiB |
| GET | `/instances`, `/instances/{instance_id}`, `/instances/{instance_id}/connection` | — |
| POST | `/instances/{instance_id}/advance` | 1 KiB |
| POST | `/instances/{instance_id}/stop`, `/instances/{instance_id}/resume`, `/instances/{instance_id}/lifecycle/renew` | 0 바이트 |
| DELETE | `/instances/{instance_id}`, `/image-jobs/{job_id}`, `/published-images/{image_id}` | 0 바이트 |

상한은 전체 요청 본문에 적용한다. 초과 요청은 Hub에 전달하기 전에 `413`으로 거부한다. 256 KiB는 Afterglow의 전송 상한이며 Hub의 인스턴스 필드 검사와 별개다. `/image-jobs`, `/instance-options` 및 허용된 `/instances` 계열 응답(액션·연결 정보 포함)은 `Cache-Control: private, no-store`다. 기존 legacy 루트 및 export-ticket, 네이티브 `ppk_v1_…` allowlist, 브라우저에서 받은 raw `X-Auth-Token` 거부 동작은 유지한다. `/build-contexts`, 그 밖의 `/published-images` 하위 경로·메서드 및 guest callback은 새 범위에 없다.

#### 게시 이미지 목록과 삭제 거부 응답

`GET /published-images?limit=&offset=`는 `{items: [...]}`를 반환한다(최대 200개씩, 오래된 것부터). `created_by`는 호출자가 만든 항목에만 포함된다. `/published-images`와 `DELETE /image-jobs/{job_id}`는 호출자의 논리 프로젝트와 연결 프로젝트가 다르면 Hub에 전달하지 않고 `403 PROJECT_SCOPE_MISMATCH`로 거부한다. 패키지 키는 `403 ACTION_DENIED`다.

`published-images`·`image-jobs` 삭제의 성공은 `204`다. 실패는 Hub 상태와 `Retry-After`를 유지하고 본문을 안정된 코드로 바꾼다. Hub의 임의 문구는 전달하지 않는다.

| 상태 | 코드 |
| --- | --- |
| 400 | `REQUEST_FAILED` |
| 401 | `AUTH_REQUIRED` |
| 403 | `ACTION_DENIED` |
| 404 | `IMAGE_NOT_FOUND` (없거나 다른 사용자·프로젝트의 항목) |
| 409 | `IMAGE_HAS_JOB`, `IMAGE_IN_USE`, `IMAGE_MANAGED`, `IMAGE_REFERENCED`, `IMAGE_JOB_RUNNING`, 그 밖은 `IMAGE_CONFLICT` |
| 429 | `RATE_LIMITED` |

Hub에 연결할 수 없거나 응답을 잃으면 삭제 결과를 알 수 없다. Afterglow는 재전송하지 않는다. 삭제해도 레이어 파일은 Hub에 남는다.

#### 빌드 소스와 진행 상태

- **Docker Hub 가져오기**: 이미지 `reference`와 이름, OS family/version, 가시성(`private`, `internal`, `public`)을 지정한다. 기본 가시성은 `internal`이다. Hub free 등급의 `private` 이미지는 사용자당 2개로 제한되어 초과 시 잡이 `image_count_limit`로 실패하며, 프로젝트 `internal` 한도는 별도다. Docker Hub를 포함한 registry 호스트와 허용 저장소 목록(`palimpsest_image_source_policy`, 정확한 저장소 단위)은 **Hub 운영자**가 설정한다. Afterglow가 목록을 넓히거나 registry 자격 증명을 받지 않는다.
- **Dockerfile 빌드**: Dockerfile 본문, 이름, OS family/version, 가시성을 지정한다. `target`, `build_args`, 이미 등록된 `context_digest`는 선택 사항이다. 브라우저에서 tar 등 **빌드 컨텍스트를 업로드하지 않는다**. `COPY`/`ADD`로 로컬 소스 파일을 가져오려면 Git 빌드나 기존 컨텍스트가 필요하다.
- **Git 빌드**: 운영자가 허용한 HTTPS 저장소 URL과 전체 40자리 hex 커밋 `revision`, 이름, OS family/version, 가시성을 지정한다. checkout 내부 `dockerfile_path`(기본 `Dockerfile`)와 `context_subdir`(기본 `.`)를 고를 수 있다. URL에 자격 증명을 넣지 않으며 private Git credential은 받지 않는다. OS 항목은 이미지에 대한 선언이며 감지 결과가 아니다.

제출 전에 UUID `request_id`를 생성한다. 응답이 불확실하면 먼저 읽기 요청으로 상태를 확인하고, 변경하지 않은 동일 제출을 명시적으로 다시 보낼 때만 같은 UUID를 사용한다. 접수 영수증을 확인하면 그 제출은 끝난다. 성공한 잡은 `complete` 상태와 순서가 정해진 `output_digests`를 제공한다. `published_image_id`는 Hub가 제공할 때만 표시한다. `error` 또는 진행 상황은 Hub가 제공한 필드만 텍스트로 표시한다. **로그는 상태·결과 projection뿐이며**, 빌드 worker나 guest의 실시간 로그 스트림은 없다.
완료되었거나 실패한 잡은 작업 ID를 입력해 확인한 뒤 삭제할 수 있다. Hub는 소유자의 잡과 그 잡이 만든 게시 이미지 메타데이터를 지우며, 다른 이미지와 공유할 수 있는 레이어 바이트는 남긴다. 실행 중인 잡이나 VM·관리 이미지·확장 이미지가 참조하는 잡은 `409`로 거부한다. Palimpsest Hub 0.3.47 이상이 필요하다.

#### 실행과 VM 두 단계 시작

실행 폼은 `/instance-options`가 반환한 부트 이미지·flavor·네트워크·선택 SSH 키를 사용한다. 이름과 부트/쓰기 용량을 지정해 `dev` 또는 `service` VM intent를 제출한다. 기본 수명 주기는 `dev`다. 부트 기본값은 선택 이미지 최소 디스크와 쓰기 용량을 고려한다. 쓰기 기본값은 8 GiB이며 쓰기 용량은 부트 용량보다 작아야 한다. 완료 잡을 선택하면 해당 `image_job_id`와 **정확한 순서의** `output_digests`를 `layer_digests`로 제출한다. 직접 입력하는 경우에도 digest 순서를 보존하고 Hub의 소스·가시성·런타임 검사를 거친다. 게시 이미지가 보인다는 사실만으로 실행할 수 없다.

1. `POST /instances`는 intent를 받아 전용 부트 볼륨을 준비한다. `202`는 VM이 시작됐거나 준비됐다는 뜻이 아니다.
2. `GET /instances/{instance_id}`로 진행을 확인한다. `booting`, `provider_phase=volume_ready`, `server_create_attempted=false`, 원래 부트 볼륨 ID가 확인된 경우에만 생성자가 **서버 시작**을 선택한다. `advance`에 `operation: "create-server"`, 최초 생성 `request_id`, `boot_volume_id`를 보낸다. 자동으로 시작하지 않는다.

인스턴스의 상태·phase·서버/볼륨 ID와 현재 권한에 따라 중지, dev 재개, 위임 갱신, 삭제, 부트 볼륨 제거, 연결 정보가 제공된다. Hub의 목록은 생성자 ID를 반환하지 않으므로 위임 갱신 버튼은 현재 연결에서 생성 영수증을 확인한 dev VM에만 표시한다. 부트 볼륨 제거는 `delete_volume_ready`에서 같은 두 ID와 `operation: "delete-volume"`을 사용하는 별도 명시 액션이다. 최초 실행 결과와 마지막 dev 재개 결과는 별개다. 연결 정보는 SSH 사용자나 신뢰할 수 있는 host key를 제공하지 않는다.

진행 중인 잡·VM은 약 10초 간격부터 읽기로 관측하고, 일정 시간 진전이 없으면 자동 관측을 멈춘다. 수동 새로고침과 개별 ID 조회를 사용할 수 있다. 제한된 최신순 목록에서 ID가 사라져도 삭제로 보지 않는다. Instance admission의 `409`와 `Retry-After: 10`은 미적용이다. mutation의 `503`과 `Retry-After: 1`, timeout 또는 응답 유실은 결과 불명으로 처리한다. 지정 시간 이후 읽기로 확인하며, 단순 `409`를 미적용으로 단정하거나 lifecycle 요청을 자동 재전송하지 않는다.
결과 불명 액션은 지정된 대기 시간이 지난 뒤 인스턴스 단건 조회가 성공하면 잠금을 푼다. 조회로 적용을 확인할 수 없으면 결과 불명 안내를 유지한다.

상위 계약: Palimpsest `origin/dev:docs/afterglow-api-contract.md`의 [Hub consumer API contract](https://github.com/openstack-afterglow/palimpsest/blob/93665c1ef1bbad99bb368def740c8d1d2df71b3a/docs/afterglow-api-contract.md). 상위 계약의 전체 `/v1` 표면이 Afterglow 브라우저에 열린다는 뜻은 아니다.


### 저장 배치

blob store 는 **OCI image-layout 그대로**다. 덕분에 번들이 곧 디렉터리이고, 로컬 KVM 호스트에
펼치면 바로 레이어 경로가 된다.

```
<Hub blob store>/blobs/sha256/<hex>     # 레이어 blob · config · manifest (전부 콘텐츠 주소)
<Hub blob store>/uploads/<session_id>   # 진행 중인 업로드 (완료 시 blobs/ 로 승격)
```

소비 VM이 마운트하는 Manila share와는 **다른 저장소**다. 독립 Hub가 blob 저장·read/write를 소유하고,
Afterglow는 인증된 BFF로 바이트를 스트리밍한다. Afterglow 백엔드가 Hub filesystem을 소유하거나 직접 마운트하지 않는다.

### 엔드포인트

아래 `/hub/...`는 Afterglow `/api/v1/palimpsest` 아래의 **기존** legacy JWT Hub 경로다.
위 Build & Run 브라우저 allowlist, 프로젝트 패키지 browser API, native key allowlist는 각각 별도이며 이 레이어 API 전체를 key에 개방하지 않는다.


| 메서드·경로 | 하는 일 |
|---|---|
| `GET /api/v1/palimpsest/hub/me` | 현재 Hub user/project·실제 legacy capabilities. Browser JWT와 현재 service/system 권한 필요, `private, no-store` |
| `GET /api/v1/palimpsest/hub/layers` | 검색 — `digest` · `digest_prefix` · `md5` · `chain_id` · `name` · `kind` · `parent_digest` |
| `GET /hub/images` | **베이스 cloud image 목록** — `ubuntu_base` · `arch` · `os_variant` · `disk_format` |
| `GET /hub/layers/{digest}` | 상세 + 조상 요약 + `chain_complete` |
| `GET /hub/layers/{digest}/ancestors` | 루트→리프 순서 부모 체인 |
| `GET /hub/layers/{digest}/blob` | blob 스트리밍 (HTTP Range 지원) |
| `POST /hub/uploads` | 업로드 세션 시작. 선언 digest 가 이미 있으면 즉시 완료로 단축 |
| `PATCH /hub/uploads/{id}` | 청크 이어붙이기 |
| `PUT /hub/uploads/{id}` | 완료 — **수신 바이트로 digest 재계산 후 불일치면 폐기** |
| `DELETE /hub/uploads/{id}` | 세션 취소 |
| `POST /hub/bundles` | `{refs:[digest…]}` → 부모 체인 전체를 OCI image-layout tar 로 스트리밍 |
| `POST /hub/bundles/import` | 번들 업로드 → 전 blob digest 재검증 후 등록 |
| `DELETE /hub/layers/{digest}` | 관리자. **자식이 있으면 거부**(union.md §10 GC 규칙 계승) |

업로드는 OCI Distribution 의 blob upload(POST/PATCH/PUT)를 `/v2/` 없이 차용한다 — 재개 가능하고
구현자에게 익숙하다. **선언된 digest 를 신뢰하지 않는다**: 완료 시 재계산해 다르면 받지 않는다.

### 번들 = 부모 추적 일괄 다운로드

manifest 의 `layers[]` 가 **루트→리프 순서의 부모 체인 전체**이므로, "부모 레이어를 추적해 한 번에
다운로드"가 manifest 하나를 받는 것과 같아진다. 공통 조상은 콘텐츠 주소라 자동으로 한 번만 실린다.

mediaType 은 프로젝트 고유값을 쓴다 — 표준 도구가 squashfs 를 tar 레이어로 오해하지 않게:

- config: `application/vnd.afterglow.palimpsest.layer.config.v1+json`
- layer: `application/vnd.afterglow.palimpsest.layer.squashfs.v1`

### 가시성

조회·다운로드는 **공개(`is_published`) 이거나 사이트 공용(`project_id IS NULL`) 이거나 내 프로젝트**
것만 보인다. 그 외는 존재 여부도 흘리지 않고 404. 업로드 세션도 타 프로젝트가 건드릴 수 없다.

### 베이스 cloud image

허브는 레이어뿐 아니라 **빌드의 출발점인 cloud image(qcow2/raw)도 보관·배포**한다. 로컬 빌드
환경이 여기서 이미지를 받아 VM 을 띄우고 그 위에 레이어를 만들기 때문이다.

`kind='cloud-image'` 로 구분하며 저장·업로드·다운로드 machinery 는 레이어와 완전히 같다
(별도 테이블을 두면 그걸 통째로 복제하게 된다). 레이어 전용 필드는 NULL 이고, 대신
`disk_format`(qcow2|raw) · `arch` · `os_variant` 를 갖는다. mediaType 도 다르다 —
받는 쪽이 qcow2 를 squashfs 로 착각하면 마운트가 실패한다.

레이어는 `base_image_digest` 로 "어떤 베이스 위에서 만들어졌는지"를 선언한다. 그러면
`POST /hub/bundles` 에 `include_base_image: true` 를 주어 **베이스 이미지 + 레이어 체인 전체**를
번들 하나로 받을 수 있다.

### 아직 없는 것

- **OpenStack 에서 빌드한 artifact 를 허브로 올리기**. 그 레이어의 `.sqsh` 는 Manila share 에 있고
  백엔드가 마운트하지 않으므로, digest 백필과 같은 임시 Builder VM 경유 전송이 필요하다. 별도 작업.
  (로컬에서 빌드해 올리는 경로는 `scripts/palimpsest.py` 로 이미 가능하다.)
- Swift/S3 드라이버, 레이어 서명(cosign 등), `/v2/` OCI Distribution 호환 레지스트리.

## 4.6a. 이름 기반 에셋 탐색과 관리자 계보 (2026-10-25 source)

Palimpsest는 하나의 저장소가 아니다. Afterglow가 관리하는 Manila layer/profile/build 기록, 독립 Hub의 digest 레이어·전체 번들, 현재 프로젝트의 native OCI/runtime package는 서로 다른 정본·권한·배포 경계를 가진다. `/palimpsest/packages`의 첫 탭 **에셋 찾기**는 이름 검색을 각 정본 API에 병렬 전송하고 **공개·공유 묶음 / 프로젝트 패키지 / 클라우드 환경** 결과와 오류·빈 페이지를 독립적으로 표시한다. Torch·TensorFlow 같은 패키지 이름과 태그를 private registry 전체에서 서버 검색하며 현재 namespace·key/action ceiling 밖은 조회하지 않는다. Docker Hub 연합 검색은 포함하지 않으므로 외부 registry latency를 내부 검색에 합치지 않는다. 기존 Hub 상세·package/access-key·로컬 안내 탭도 유지한다.

### 실제 조회·사용 API

| Afterglow 경로 | 정본과 계약 |
| --- | --- |
| `GET /api/v1/admin/palimpsest/catalog?source=managed\|hub&q=&limit=&offset=` | Managed는 side-effect-free local SQL, Hub는 원본 human subject의 새 native `/v1/admin/catalog/layers`; 시스템 관리자 목록·상세만 전체 비공개 레이어 조회 허용 |
| `GET /api/v1/admin/palimpsest/catalog/{id}?source=...` | 실제 부모·루트→직계부모 ancestors·direct children·묶음 참조와 recorded/unrecorded origin. Managed ID와 Hub digest는 별개 namespace |
| `GET /api/v1/palimpsest/catalog/assets?q=&limit=&offset=` | Native `/v1/catalog/assets`: 현재 native policy로 허용된 공개/site/project/shared leaf의 complete chain. 숨겨진 자식으로 공개 부모를 숨기거나 private 부모를 유출하지 않음 |
| `GET /api/v1/palimpsest/packages?q=&cursor=` | Native 현재-project package inventory의 이름·태그 substring 검색, namespace·scope·query에 묶인 cursor |
| `GET /api/v1/palimpsest/catalog/environments?q=&limit=&offset=` | 공개·봉인된 managed profile을 exact artifact snapshot/revision으로 투영. 최신 sealed private artifact 뒤의 이전 public 버전으로 fallback하지 않음 |
| `POST /api/v1/palimpsest/catalog/environments/{id}/consume` | 명시한 revision·flavor·network·SSH 설정으로 **현재 caller 프로젝트**에 생성; quota·fresh authority·공개 전체 chain을 다시 검증. `202/ready=false`는 준비 성공이 아님 |
| `GET /api/v1/palimpsest/catalog/environments/consumes/{id}` | 현재 프로젝트의 실제 SQL/journal 상태만 읽으며 provisioning을 시작하거나 재전송하지 않음 |
| `DELETE /api/v1/palimpsest/catalog/environments/consumes/{id}` | 명시적 정리 요청. Exact owner/marker와 journal 증거로 VM·RO grants·port·upper·FIP의 제거를 관측한 뒤에만 `deleted`. 불명 CREATE는 반복하지 않음 |

검색은 literal 대소문자 무시 부분 일치이고 wildcard를 escape한다. `q`는128자, page limit은100이하다. Native asset pagination은 **SQL candidate leaf 페이지**다. Private/missing/cyclic chain을 제외한 결과가0개여도 `has_more/next_offset`이 있으면 다음 페이지를 열 수 있다. 각 요청은 그 candidate page만 검증하고 depth64 초과를 명시적으로 거부하며 이전 페이지부터 전체 inventory를 재스캔하지 않는다. 표시된 수는 페이지 결과 수이지 전체 수가 아니다.

### 출처는 증거 수준을 보존한다

관리자 route는 catalog를 Dockerfile studio보다 먼저 보여 준다. Managed artifact의 own `build_id`와 exact import artifact/build receipt, Hub의 완료 build output 또는 image-export result가 연결되어야 **빌드 기록 있음 / 이미지 내보내기**로 표시한다. Cached artifact를 참조한 나중 작업은 생성 출처가 아니다. Upload/import가 생성 origin을 보존하지 않은 기존 행은 **출처 미확인·unrecorded**이며, 단지 build link가 없다는 이유로 가져온 레이어라고 단정하지 않는다. Raw recipe·Dockerfile 본문·내부 경로·credential은 catalog DTO에 포함하지 않는다. 관리자 전체 visibility는 현재 작업 프로젝트에 따라 바뀌지 않는 public/site/shared/private 값이다.

### 로컬과 클라우드의 사용 가능성은 별개다

- Hub의 `chain_complete`는 부모 관계가 완전하다는 뜻이며 부팅 가능성은 아니다. `local_supported/local_reason`은 visible raw/qcow2 base와 알려진 일치 architecture를 확인한 metadata eligibility다. 실제 bytes 검증·설치된 host/backend·VM readiness는 별도다. `size_bytes`는 포함할 base와 layer의 콘텐츠 합계이며 tar/config/index framing은 포함하지 않는다.
- Hub 전체 번들은 original SDK의 `palimpsest bundle pull <선택 digest> --include-base --output ./palimpsest-bundle` → `palimpsest run ./palimpsest-bundle --name palimpsest-app`로 이어진다. 사용자가 레이어 digest를 직접 고를 필요는 없으며 UI가 선택한 opaque identity를 명령에 넣는다. 원본 Hub 연결과 로컬 인증은 먼저 설정한다.
- Private native package는 namespace/이름/선택 버전의 불변 참조로 `palimpsest pull ...@sha256:... --output ./palimpsest-runtime.oci.tar` → **새 native CLI** `palimpsest bundle unpack ./palimpsest-runtime.oci.tar --output ./palimpsest-bundle` → `palimpsest run ...`을 사용한다. Unpack은 standard directory markers만 허용하고 graph/digest를 안전하게 검증·원자적으로 추출한다. `uv tool` 환경과 무관한 system Python import를 안내하지 않는다. 이 명령을 포함한 클라이언트 발행/검증된 source 설치는 별도 선행 조건이며 기존 안내의0.3.5 wheel에 있다고 주장하지 않는다. UI는 `bundle unpack --help` 확인을 명시적으로 요구한다.
- OCI-image package는 cloud-image/runtime-bundle과 다르며 `oci-root`의 Linux amd64/KVM 제한을 명시한다. Apple Silicon 호환이나 native Hub VM API를 가정하지 않는다. 모호한 multi-root package와 호환되지 않는 base/architecture는 기존 SDK가 거부하며 임의 root를 선택하지 않는다.
- 브라우저 다운로드는 streaming reader로64MiB 상한과 actor/session/permission body fence를 지킨다. 큰 ML 환경은 CLI 전송으로 안내하고 raw secret을 URL·명령·storage에 넣지 않는다. 임의 resource name은 shell/path로 삽입하지 않는다.
- 클라우드 생성은 호환되는 published managed 환경만 기존 caller compute/service Manila 분리 runner로 실행한다. Hub/private package를 자동으로 관리형 profile이나 provider 이미지로 위장하지 않는다. Native Hub 등록만으로 Nova materialization이 완료되는 것은 아니며, 동일한 전체 content의 cloud preparation은 운영자 작업이다.
- Accepted cloud receipt·unknown-outcome lock은 정상 JWT refresh·일시적 권한 확인 장애와 workspace 탭 변경에서 유지하고 권한이 미확인일 때만 숨긴다. Project/user/session 변경은 늦은 결과를 폐기한다. 원래 key issuance/once-only secret은 기존 마스킹·폐기 경계를 유지한다.

Caller NFS consume은 기존 SQL `LayerConsume`과 Redis work journal을 사용하고 assignment/lease를 유지한다. 일반·bulk·admin·MCP VM 삭제와 외부 삭제 사후 정리는 exact captured share/rule/IP 및 caller resource ID·owner/marker를 확인한다. SDK 호출이 drain되기 전에 connection/lease를 해제하지 않는다. Unknown CREATE는 fresh exact 관측으로 존재/부재를 판정하고 재생하지 않으며, 새 명시적 정리 요청의 idempotent DELETE도 같은 exact 자원을 다시 관측한 뒤에만 재제출한다. GET에서는 migration/bootstrap·cloud/SQL 상태 갱신을 하지 않는다. 새 SQL model/schema·운영 IAM 변경은 없다.

**배포 경계:** Afterglow BFF/UI와 matching Palimpsest Hub/client source가 함께 검증되어야 한다. 이 source 변경만으로 이미 실행 중인 Hub API/worker/client가 갱신되었다고 판단하지 않는다. 실제 서비스·DB·SDK/TCP·합성 cloud/browser와 운영 VM/사용자 수용의 범위는 `docs/testing.md`에 분리한다.

## 4.6. 프로젝트 패키지와 내 접근 키 (`/palimpsest/packages`)

사용자 Palimpsest 메뉴는 Hub·네이티브 패키지·로컬 가이드 workspace를 연다. 이 절의 **네이티브 패키지**는 선택한 프로젝트의 **비공개 inventory**이며 OCI 이미지·런타임 번들과 CLI로 게시한 패키지를 조회한다. 보호된 administrator/service identity의 native403을 우회하지 않는다. 관리자 `/admin/libraries`의 Dockerfile 빌드·artifact/profile·VM 소비 파이프라인이나 기존 VM 위저드의 library 카탈로그를 대체하지 않는다.

- **목록**: `xl` 이상은 **패키지 / 유형**, **태그 / digest**, **플랫폼**,
  **검증된 크기 / 최근 게시**, **작업**의 다섯 열 표이고, 그 아래는 카드다.
  표의 태그·최근 digest는 앞 19자(`sha256:` + 앞 12자리 hex) 뒤에 `…`를 붙여 줄인다.
  title·카드·상세·복사 값은 전체 digest를 유지한다. 크기는 최신 버전의 검증된 descriptor graph 크기다.
  검색은 이미 로드된 이름·namespace·태그·digest·플랫폼만 대상으로 하며 서버 전체 검색이 아니다. 다음 cursor가 있으면 검색 결과0건에서도 더 불러오기를 사용할 수 있다.
- **상세 / 이력**: 버전 이력과 태그 해석, 전체 root digest·플랫폼·게시자/시각·미디어 유형,
  graph/다운로드 크기, 클라이언트 출처 정보와 검증된 descriptor graph를 보여 준다.
  이 root digest는 패키지 버전 식별자이며 위의 단일 `.sqsh` blob digest와 구별한다.
  다운로드는 브라우저 access JWT와 선택 프로젝트로 `/api/v1/palimpsest/packages`의 버전 다운로드를
  요청하는 인증된 tar 다운로드다. BFF는 현재 namespace와 버전 metadata의 project/package/digest를 먼저 대조한다.
- **불변 참조 복사**: `<package_authority>/<namespace>/<package>@sha256:<64hex>` 형식이며,
  Hub context가 반환한 신뢰된 `package_authority`만 사용한다. 근거는 Hub 운영자가 설정한 HTTPS
  `palimpsest_hub_package_public_origin`의 authority(host[:port])다. 브라우저 origin·요청 Host·Afterglow/Hub
  internal URL로 추측하거나 대체하지 않는다. authority가 `null`이면 복사만 비활성이고 조회·인증된 다운로드는 유지된다.
- **namespace 등록**: 자동 등록하지 않는다. 미등록 상태에서 `capabilities.packages_write`가 있을 때만
  사용자가 명시적으로 등록한다(`PUT /api/v1/palimpsest/packages/namespace`). 읽기 쉬운 namespace는 Hub 운영자의
  `palimpsest_hub_package_namespace_bindings`에 namespace → 정확한 프로젝트 UUID/ID 바인딩이 필요하며,
  프로젝트 표시 이름에서 유도하지 않는다. 기본 namespace도 프로젝트 ID에서 생성한다. project/user ID는
  UUID로만 한정하지 않는 opaque 식별자이며 정규화·소문자 변환·하이픈 제거 없이 정확히 비교한다.
- **내 접근 키**: `/api/v1/palimpsest/package-keys`로 현재 프로젝트에서 **인증된 본인이 소유한 키만**
  발급·목록·폐기한다(프로젝트 소유자/관리자라는 이유로 다른 사용자의 키를 관리하지 않는다).
  목록에는 secret과 별개인 공개 `key_id` UUID와 복사 동작을 표시한다. 이 값은 native CLI `--username`이며 private key 값이 아니다.
  발급은 `keys_issue`로 제한하며 정확한 패키지 이름 또는 명시적 전체 프로젝트 범위, 패키지/캐시별 읽기·쓰기,
  1–90일 만료를 선택한다. 쓰기 위임에는 `packages_write`가 필요하다. secret은 발급 응답에서 한 번만 표시하고
  브라우저 메모리에만 보관하며, 명시적 닫기·탭/페이지 이동·pagehide·프로젝트 전환·로그아웃에서 화면 상태를 폐기한다.
  이는 키 자체의 폐기(revoke)와 별개이며, 사용자가 복사한 클립보드/외부 저장소 값까지 지우는 것은 아니다.
- **늦은 응답 차단**: `ProjectSelector.svelte`는 rescope 요청 전에 `auth.ts`의 `projectSwitching`을 설정한다.
  패키지 controller는 이전 목록·상세·키·secret을 즉시 비우고 요청을 abort한다. project/user identity,
  generation과 요청 lane 소유권을 대조하며, 별도 secret generation으로 닫힌 화면에 늦은 발급 응답이 secret을
  다시 표시하지 못하게 한다. 같은 project/user의 JWT 갱신 자체는 identity 전환으로 취급하지 않는다.
  공유 전환 상태는 selector의 unmount/remount에도 유지하여 동시 rescope를 막습니다. 전환 중 로그아웃·identity 변경이 있었다면 같은 사용자·프로젝트로 재로그인해도 이전 전환 응답을 적용하지 않고, 동일 identity의 JWT refresh는 허용합니다.

### 프로젝트 package 권한 (표준 project role)

Palimpsest는 별도 서비스 role 없이 사용자의 표준 Keystone project role로 동작합니다. Native Palimpsest의 `oslo.policy` 기본값은 `reader`에게 조회·다운로드·본인 키 목록을, `member`에게 게시·tag·build-cache 쓰기·이미지 가져오기와 빌드·본인 키 발급과 폐기를, `manager`/`admin`에게 package 삭제와 관리를 허용합니다. Afterglow의 `project_reader`/`project_member`/`project_admin`/`project_owner` 프리셋은 각각 `reader`/`member`를 함의하므로 프로젝트에 멤버로 추가하는 것만으로 충분합니다. 옛 `palimpsest_admin/editor/user/reader`와 `palimpsest-*` 이름의 role은 폐기되어 할당할 수 없습니다.

화면에 쓰이는 `palimpsest-inventory_reader`(metadata/manifest), `palimpsest-download_user`(다운로드), `palimpsest-publish_editor`(게시·빌드·실행), `palimpsest-keys_editor`(본인 키 발급), `palimpsest-keys_admin`(본인 키 폐기)은 할당하는 role이 아니라 native 정책이 돌려준 action(`packages:inventory`, `packages:read`, `packages:write`, `keys:issue`, `keys:revoke`)을 Afterglow가 이름 붙인 표시값입니다. 운영자는 `policy.yaml`로 action별 규칙을 바꿀 수 있지만 project/namespace/package·user ownership과 machine/key ceiling은 유지됩니다.

대시보드 연동이 꺼져 있으면(`[services] palimpsest = false`) `/api/v1/projects/current/permissions`는 `service_permission_errors.palimpsest = "service_disabled"`를 돌려주고, Palimpsest 화면은 탭별 "권한 없음" 대신 연동이 꺼져 있다는 안내 하나만 표시합니다. Kolla의 `afterglow_service_palimpsest_enabled`는 `enable_palimpsest`를 기본값으로 따릅니다.

키의 요청 actions는 발급자의 현재 native 정책에서 허용한 download/publish의 부분집합이어야 합니다. Publish-only 키는 download 권한을 얻지 않으며 현재 owner 권한·policy 변경은 기존 키·다운로드 ticket 사용에도 반영됩니다. Project 서비스 admin이나 package key로 verified human system-only builder/GC·삭제 경계 또는 OpenStack VM 실행 권한을 얻지 않습니다.

같은 user/project의 JWT 갱신이나 permission directory 장애는 확정 회수가 아닙니다. 기존 목록·초안·일회성 secret은 메모리에 유지하고 secret은 숨긴 뒤 현재 keys/action 권한이 복구되면 다시 표시합니다. 발급/위임 leaf의 확정 회수는 secret과 진행 중 발급 epoch를 폐기하므로 권한 재부여만으로 되살아나지 않습니다. 그 외 명시적 닫기·탭/페이지 이동·scope 전환의 기존 폐기 규칙은 유지합니다.


브라우저 package 경로는 단일 Bearer access JWT만 받고 `ppk_v1_` 키와 `X-Auth-Token` 입력은 거부한다.
BFF는 JWT·세션·선택 프로젝트의 정확한 project/user ID를 대조하고 원본 세션 Keystone subject token을 Hub에
전달한다. 이 경로는 token exchange·admin override·project rescope·세션 token/scope 재작성을 하지 않는다.
일반 ProjectSelector의 프로젝트 전환은 별도 인증 동작이며, 패키지 요청이 scope를 바꾸는 것과 구별한다.
namespace 등록·키 소유권/위임 권한의 최종 인가는 Hub가 수행하고, Afterglow는 성공 응답의 소유권을 대조한다.

일반 JWT의 `/api/v1/palimpsest/hub/...` catch-all은 기존 root/health·layers·images·image-exports·uploads·bundles·builds와 읽기 전용 `/me`만 허용합니다. `/me`는 검증된 시스템 관리자 또는 현재 Palimpsest service 권한으로 제한됩니다. Native projects·keys·cache control과 `/auth/me`는 token exchange·rescope·upstream 호출 전에403으로 거부합니다. Native browser 작업은 위 dedicated BFF를 사용하고 기존 unauthenticated export-ticket 다운로드는 유지합니다.

Native CLI key gateway는 단일 `Bearer ppk_v1_…`와 method/path allowlist를 사용합니다. 단일 `X-Project-Id`는 Hub로 그대로 전달해 key의 실제 scope와 대조하며, 같은 값의 중복 헤더도 401로 거부합니다. Browser JWT·Keystone 자격을 이 경로와 혼용하지 않습니다. 두 package transport는 명시적으로 설정된 trusted internal Hub URL만 사용하고 redirect 없이 `private, no-store`로 응답합니다. HTTPS는 `os_cacert` 또는 시스템 CA로 항상 검증하며 `os_insecure`로 비활성화하지 않습니다. CA/client 초기화나 transport 오류는 자격·내부 예외를 노출하지 않고 503으로 반환합니다.

사용자 tutorial에는 native package fixture가 없으므로 해당 메뉴를 노출하지 않습니다. 일반 로그인 사용자의 프로젝트 패키지 탐색은 유지합니다.

구현 근거: `frontend/src/routes/palimpsest/packages/+page.svelte`,
`frontend/src/lib/stores/palimpsestPackagesController.svelte.ts`, `frontend/src/lib/api/palimpsestPackages.ts`,
`backend/app/api/palimpsest/{packages,package_keys}.py`와 독립 Hub의 package registry/config.
이 절은 현재 소스 계약을 설명하며 운영 환경의 실시간 검증 결과를 주장하지 않는다.

## 4.7. 로컬 사용 가이드

페이지의 가이드는 `uv tool install --python 3.11 "palimpsest-client==0.3.5"`와 version 확인, macOS Apple Silicon의 Lima/VZ·Linux KVM·Windows의 지원 경계를 설명한다. CLI 설치만으로 VM prerequisites가 설치되거나 Hub 서버를 설치하는 것은 아니다. Afterglow browser JWT, 원본 Keystone token, native package key는 다른 자격이며 URL·명령 인자·화면/공유 파일에 secret을 넣지 않는다.

복사한 SDK 명령은 사용자의 private `./clouds.yaml`에서 지정 cloud를 읽고 HTTPS·`verify=True`·`insecure=False`로 원본 계정을 인증한다. 선택 프로젝트와 SDK token의 project를 비교하고 token은 출력/파일 저장하지 않고 같은 child 환경에만 넘긴다. 기존 `PALIMPSEST_PACKAGE_KEY`를 제거해 자격 도메인을 혼용하지 않는다. Legacy `image/layer ls/pull`은 `PALIMPSEST_PROJECT_ID`로 scope되지 않으므로 bounded/no-redirect Hub `/v1/me`의 default user/project도 원본 access와 대조한다. 불일치하면 실행하지 말고 project-scoped local web action을 선택한다.

원격 inventory는 `palimpsest image ls --limit 20`/`palimpsest layer ls --limit 20`, 다운로드는 실제 canonical digest의 `image/layer pull`과 `--output ./downloads`다. `--output`은 디렉터리이며 handler가 digest 기반 파일명을 만든다. `palimpsest store ls --kind image`와 `palimpsest ps`는 로컬 상태다. 기본 `palimpsest web`은 foreground·read-only이고 종료 시 서버도 끝난다. 원격 다운로드 등 제어는 같은 SDK subprocess에서 명시적으로 선택한 `web --allow-control`을 사용해야 하며 Afterglow의 원격 작업 상태와 로컬 VM 상태를 동일시하지 않는다.

Native package login은 검증된 `package_authority`·namespace와 **명시적으로 확인한 같은 HTTPS authority의 API base**를 요구한다. Authority만으로 `/api/v1/palimpsest/hub`나 `/v1`을 추측하지 않는다. IPv6 authority도 shell quote하며 `registry add ... && palimpsest login --registry dmslab --username <공개 key_id>`로 실행한다. 기존 alias가 있으면 add 실패 뒤 login하지 않고 설정을 확인한다. 키 값은 CLI private prompt/승인된 helper로 제공하며 snippet에 넣지 않는다. Native 보호 identity 정책과 발급자·scope·action 검사는 별도로 유지한다.


## 5. OverlayFS 제약 (변하지 않는 규칙)

- **`upperdir`/`workdir`은 반드시 VM 로컬 디스크(ext4/xfs).** CephFS/NFS에 두면 조용히 깨진다 —
  overlayfs는 upperdir에 xattr, 원자적 rename, whiteout char device를 요구한다.
- `lowerdir`는 RO 네트워크 파일시스템 가능. 커널 **6.1 LTS 이상** 권장.
- `lowerdir=A:B:C`에서 **왼쪽이 최상위**다. 조상 체인(루트→리프)을 넘길 때 역순이 된다.
- 삭제는 char device 0:0(whiteout)으로 표현되므로 tar 패킹 시 `--xattrs` 필수.

---

## 6. 관련 문서

- `docs/squashfs-layer-pipeline.md` — 운영 중인 파이프라인의 빌드/소비 흐름, DB 모델, 버그 이력
- `union.md` — 설계 원칙의 출처(content-addressable, single-parent, 3-lock, GC). 구현 현황 서술은 낡음
- `openspec/changes/palimpsest-layered-vm/` — 통합 작업의 proposal과 Phase별 tasks

### Administrator Hub publication quotas

Open **Admin → Libraries → Hub Quotas**. This page shows the live Hub's free and paid tier defaults (stored or seed) and, for an exact Keystone ID, its effective limits and whether they are inherited or overridden. It is not the OpenStack quota or billing-tier editor.

- **Public publication:** select a Keystone user ID. **Internal publication:** select a Keystone project ID. Palimpsest `dev` at `627dee08` charges **private** publication to the publishing user, not the project. No project-private quota or mutation is exposed; this dashboard does not edit user-private quotas either.
- Edits replace the unique-name count, per-image chain bytes and per-image source bytes for the indicated tier/visibility or subject. Zero is distinct from unlimited; limits use exact decimal bytes/counts through the signed 64-bit maximum. Reset removes only the subject override, resuming its current tier default. Hub enforces the limits on future publication; edits do not delete existing images.
- Afterglow verifies the current system administrator grant and sends only the original project-scoped human Keystone identity to the trusted Hub. Hub rechecks that grant and applies its own policy. Afterglow uses fixed `GET /v1/admin/image-quota/{policies,usage}`, `PUT .../policies/{tier}/{visibility}`, and `PUT`/`DELETE .../overrides/{kind}/{id}/{visibility}`. Hub remains the source of truth and audits override changes. Changes appear in the Afterglow activity log as `palimpsest_image_quota`. The override routes need a Hub that contains Palimpsest `fec30806`; an older Hub answers 404, which Afterglow reports as unsupported. An unavailable or incompatible Hub does not cause the UI to fall back to example quota values.
- Build-worker maximum blob bytes and registry allowlist are Kolla deployment settings without an authoritative live API in the inspected Hub. The page displays neither a guessed value nor an edit control for either setting.
