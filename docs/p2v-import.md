---
title: 물리 서버 디스크 가져오기 (P2V)
lang: ko
---

# 물리 서버 디스크 가져오기 (P2V)

사용 권한이 있는 물리 서버의 **전체 부팅 디스크**를 오프라인에서 복제하고, DMS Cloud 프로젝트의 비공개 이미지로 가져와 Cinder 볼륨에서 부팅하는 방법입니다. Afterglow가 원본 서버에 접속하거나 디스크를 자동으로 읽지는 않습니다. 복제는 서버 운영자가 수행합니다.

## 1. 원본과 대상 확인

- OS와 CPU 아키텍처, BIOS/UEFI, Secure Boot, 부팅 디스크와 EFI 파티션 위치, 디스크 개수·용량을 확인합니다. 대상 VM은 호환되는 아키텍처와 펌웨어가 필요합니다.
- 이 절차의 기본 대상은 단일 부팅 디스크입니다. 루트가 여러 디스크에 걸친 LVM·RAID, Windows의 VirtIO 스토리지 드라이버, TPM에 묶인 볼륨은 별도 계획이 필요합니다. 암호화가 있다면 정상 복구 키와 가상 하드웨어 지원 여부부터 확인하세요. Windows 또는 다중 디스크는 [virt-p2v](https://libguestfs.org/virt-p2v.1.html)와 [Cinder 직접 출력](https://libguestfs.org/virt-v2v-output-openstack.1.html)을 검토하세요.
- `raw` 파일의 논리 크기만큼 캡처 대상 저장소 여유가 있어야 합니다. Cinder 쿼터는 사용한 파일 크기가 아니라 가상 디스크 용량을 GiB로 올림한 값 이상이어야 합니다. Glance 이미지 용량·업로드 제한, 스테이징 여유 및 Cinder 볼륨 유형도 확인하세요.
- 디스크에는 개인 키·서비스 자격 증명·DB·삭제된 파일의 흔적까지 있을 수 있습니다. 허용된 프로젝트에만 넣고 원본 덤프와 복제 이미지를 공개하거나 공유하지 마세요.

## 2. 전체 디스크 캡처

서비스와 DB를 정상 종료한 뒤 복구용 Linux ISO로 부팅합니다. **원본 디스크나 그 파티션을 쓰기 가능 상태로 마운트하지 않습니다.** `/` 파티션만 복사하면 파티션 테이블, EFI, 부트로더 등이 빠집니다.

다음은 예시입니다. `/dev/disk/by-id/SOURCE_DISK`를 실제 **전체 원본 디스크**로 바꾸고, `/mnt/p2v-stage`가 원본과 다른 디스크에 있는지 확인하세요. 출력 파일은 새 이름이어야 합니다. 읽기 오류가 나면 손상된 이미지를 올리지 말고 승인된 복구 절차로 전환합니다.

```bash
lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS,MODEL
src=/dev/disk/by-id/SOURCE_DISK
out=/mnt/p2v-stage/server.raw
sudo blockdev --getsize64 "$src"
df -h "$(dirname "$out")"
# 장치와 마운트를 확인한 뒤에만 실행. oflag=excl은 기존 파일 덮어쓰기를 막습니다.
sudo dd if="$src" of="$out" bs=16M status=progress oflag=excl conv=fsync
sudo qemu-img info -f raw "$out"
sudo sha256sum "$out"
```

`dd` 종료 코드와 파일 크기가 올바른지 확인하고, 파일을 다른 머신으로 전송했다면 체크섬을 비교하세요. 체크섬은 전송 무결성 확인용이며 VM 부팅을 보장하지 않습니다. Ceph RBD에서는 Glance `raw` 형식을 권장합니다. `qemu-img`의 형식 변환만으로 부트로더나 VirtIO 드라이버가 설치되지는 않습니다.

## 3. Afterglow에서 가져오기 및 격리 부팅

1. 올바른 OpenStack 프로젝트를 선택하고 **컴퓨트 → 이미지**에서 **서버 가져오기 (P2V)**를 엽니다. 준비한 `raw` 파일(권장) 또는 다른 파일을 참조하지 않는 단독 `qcow2`와 원본의 BIOS/UEFI를 지정합니다. 이미지는 비공개로 등록됩니다. 웹 업로드는 서버의 `app_max_upload_gb` 설정을 따릅니다(코드 기본값 10 GiB; 운영 값과 프록시 제한은 다를 수 있음). 많은 물리 디스크는 이 한도를 넘으므로 아래 CLI 경로를 사용하세요. 대용량 업로드가 중단되면 실패한 이미지 상태를 먼저 확인하세요.
2. 이미지가 `active`인지 확인합니다. **컴퓨트 → 인스턴스 → 생성**에서 해당 이미지를 소스로 선택하고, 이미지에서 새 부팅 볼륨을 만드는 옵션을 사용합니다. 최초 테스트에서는 **VM 삭제 시 루트 디스크도 삭제** 옵션을 끄고 운영과 분리된 네트워크를 사용하세요.
3. VM 콘솔에서 정상 부팅, 루트·데이터 디스크 마운트, 네트워크, SSH/RDP, 서비스 및 데이터 정합성을 확인합니다. 기존 고정 IP, 호스트명, MAC 기반 NIC 설정은 복제 환경에 맞게 수정할 수 있습니다. 기존 OS에 cloud-init이 없거나 비활성화돼 있다면 Nova 키페어·사용자 데이터는 자동 적용되지 않습니다.

### 대용량 전송용 OpenStack CLI

브라우저 업로드가 현장 제한을 넘는다면 승인된 프로젝트 인증이 설정된 CLI에서 다음처럼 진행합니다. `ISOLATED_NETWORK`와 `FLAVOR`는 실제 UUID 또는 이름으로 바꾸세요. BIOS 원본은 UEFI 속성을 추가하지 않고 배포 환경의 기본 BIOS 지원을 확인합니다. UEFI는 Nova 측 UEFI 지원이 필요합니다. `afterglow_import_source=p2v`는 빼지 마세요. 이 속성이 있어야 Afterglow가 이미지를 public/community로 바꾸는 요청을 거부합니다.

```bash
# UEFI 원본일 때. BIOS 원본이면 --property hw_firmware_type=uefi를 생략합니다.
openstack image create --private --disk-format raw --container-format bare \
  --property afterglow_import_source=p2v \
  --property hw_firmware_type=uefi --file server.raw p2v-server
openstack image show p2v-server -c status -c visibility -c size -c properties
# active 확인 후; 예시 100은 실제 가상 용량 이상으로 바꿉니다.
openstack volume create --image p2v-server --size 100 p2v-server-root
openstack volume show p2v-server-root -c status -c bootable -c size
# available, bootable 및 볼륨 크기 확인 후
openstack server create --flavor FLAVOR --network ISOLATED_NETWORK \
  --volume p2v-server-root --wait p2v-server-test
```

## 4. 전환과 되돌리기

원본은 격리 테스트가 끝날 때까지 삭제하지 않습니다. 같은 IP나 DB 쓰기 역할을 가진 두 서버를 운영망에서 동시에 실행하지 마세요. 테스트가 실패하면 운영 전환을 하지 않고 대상 VM만 중지한 뒤 부팅 모드, EFI/GRUB, VirtIO 스토리지 또는 `fstab`을 확인합니다. 전환 후 대상에서 쓰기가 발생했다면 단순히 원본을 다시 켜는 것으로 데이터가 되돌아가지 않습니다. 전환 전에 최종 동기화와 복구 기준을 합의하세요.

공식 문서: [Nova 볼륨 부팅](https://docs.openstack.org/nova/latest/user/launch-instance-from-volume.html) · [Nova UEFI](https://docs.openstack.org/nova/latest/admin/uefi.html) · [Ceph RBD와 OpenStack](https://docs.ceph.com/en/latest/rbd/rbd-openstack/) · [QEMU 이미지 도구](https://www.qemu.org/docs/master/tools/qemu-img.html)
