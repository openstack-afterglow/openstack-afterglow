# Pillow와 certifi 보안 업데이트

## Why

GitHub Dependabot이 `Pillow` 12.3.0 이하와 `certifi` 2026.10.18 미만에 critical 등급을 포함한 공개 권고를 열어 두었다.

## What changes

- `backend/pyproject.toml`과 `backend/uv.lock`의 Pillow를 12.3.0에서 13.0.0으로 올린다.
- root, `backend`, `deploy/kolla/operator`의 `uv.lock`에서 전이 의존성 certifi를 2026.10.19로 맞춘다. 권고(GHSA-6q48-6c7w-9gw2)는 2026.10.18에서 고쳐졌지만, 영향이 없는 루트 인증서를 되돌린 2026.10.19 이상을 권장한다.
- 다른 패키지의 버전은 바꾸지 않는다.
- 프로필 이미지와 오브젝트 축소본이 쓰는 회전, 첫 프레임, 투명도, 색 모드, 압축 TIFF, 잘린 파일, 픽셀 한도를 테스트로 고정한다.

## Compatibility

- Pillow 13은 Python 3.10 지원을 끝냈다. backend는 Python 3.12 이상만 지원하므로 영향이 없다.
- Pillow 13에서 제거되거나 바뀐 API(`Image.fromarray`의 자료형 변경, `Image._show`, `get_child_images`, `ImageCmsProfile.product_name`, `ExifTags.IFD.Makernote`, `I` 모드 PNG 저장)는 쓰지 않는다.
- 투명도가 있는 큰 이미지의 축소본은 Pillow 13에서 두 단계로 줄어 픽셀 값이 조금 달라질 수 있다. 크기와 투명 영역은 같다.

## Limits

- GHSA-rr9w-vmjp-9cg9는 Pillow 13.0.0까지 해당하며 아직 수정 버전이 없다. 해당 기능(`ImageMath`의 정수 나눗셈과 나머지)은 쓰지 않는다. 수정 버전이 나오면 다시 올린다.
- `main`에만 남은 `cloud-shell/uv.lock`의 certifi 경고는 그 디렉터리가 없는 `dev`가 `main`에 반영되면 닫힌다.
