# 학습 데이터 NAS 보관 위치

용량 확보를 위해 로컬에서 지우고 NAS로 옮긴 데이터 목록. 지운 날짜 2026-11-08.

| 로컬 원래 경로 | NAS 경로 | 크기(바이트) |
|---|---|---|
| `datasets/aihub/71307/TL.zip` | `/home/font-training-data/aihub/71307/TL.zip` | 14,146,387,226 |
| `datasets/aihub/71307/VL.zip` | `/home/font-training-data/aihub/71307/VL.zip` | 1,779,071,549 |

- 업로드 직후 NAS의 Content-Length와 로컬 크기가 일치하는 것만 확인했다(내용 해시 대조는 안 함).
- 이 zip은 AIHub(데이터셋 71307) 원본이다. NAS 파일이 깨지면 AIHub에서 다시 받아야 한다.

## 접속

- WebDAV: `https://gockbob.synology.me:5006` (포트포워딩 5006, 인증서가 이 호스트명용이라 TLS 검증을 끄지 않고 접속된다)
- `webdav.5gockbob.com`은 인증서 이름이 달라 쓰지 않는다. DNS는 프록시 없이(DNS only) 집 공인 IP를 가리킨다.
- 계정 `5gockbob`, 비밀번호는 macOS 키체인(서비스 `nas-backup`)에 있다.
- Cloudflare 프록시(터널)로는 요청 본문 100MB 제한 때문에 큰 파일이 안 올라간다.

## 되돌려 받기

```sh
PW=$(security find-generic-password -a 5gockbob -s nas-backup -w)
mkdir -p datasets/aihub/71307
for f in TL.zip VL.zip; do
  curl -u "5gockbob:$PW" -o datasets/aihub/71307/$f \
    https://gockbob.synology.me:5006/home/font-training-data/aihub/71307/$f
done
```

`datasets/aihub`는 `.gitignore` 대상이라 git에는 올라가지 않는다.
