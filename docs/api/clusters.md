---
title: 클러스터 (Clusters)
parent: API 레퍼런스
nav_order: 42
---

# 클러스터 (Clusters) API

> 태그: `clusters`
> 기본 경로: `/api/v1/clusters`

Magnum 쿠버네티스 클러스터를 관리합니다. **afterglow.conf에서 Magnum 서비스가 활성화된 경우에만 사용 가능합니다.**

---

## 인증 헤더

| 헤더 | 설명 |
|------|------|
| `Authorization` | `Bearer <access_token>` (로그인 응답의 access JWT) |
| `X-Project-Id` | (선택) 프로젝트 UUID — 생략 시 토큰의 프로젝트로 처리, 다른 값이면 rescope |

---

## 쿠버네티스 클러스터 (Magnum)

**afterglow.conf에서 Magnum 서비스가 활성화된 경우에만 사용 가능합니다.**

### 엔드포인트 목록

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/clusters` | 클러스터 목록 |
| `POST` | `/api/v1/clusters` | 클러스터 생성 |
| `GET` | `/api/v1/clusters/{cluster_id}` | 클러스터 상세 |
| `DELETE` | `/api/v1/clusters/{cluster_id}` | 클러스터 삭제 |

### GET /api/v1/clusters

프로젝트의 Magnum 쿠버네티스 클러스터 목록을 반환합니다.

**응답 (200 OK)** — 배열

### POST /api/v1/clusters

새 쿠버네티스 클러스터를 생성합니다.

**요청 본문**

```json
{
  "name": "string (필수)",
  "cluster_template_id": "uuid-string (필수)",
  "node_count": 1,
  "master_count": 1,
  "keypair": "string (선택)"
}
```

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `name` | string | 예 | 클러스터 이름 |
| `cluster_template_id` | string | 예 | 클러스터 템플릿 UUID |
| `node_count` | integer | 아니오 | 워커 노드 수 |
| `master_count` | integer | 아니오 | 마스터 노드 수 |
| `keypair` | string | 아니오 | SSH 키페어 이름 |

### GET /api/v1/clusters/{cluster_id}

특정 클러스터의 상세 정보를 반환합니다.

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `cluster_id` | path | string | 예 | 클러스터 UUID |

### DELETE /api/v1/clusters/{cluster_id}

클러스터를 삭제합니다.

**응답**: `204 No Content`
