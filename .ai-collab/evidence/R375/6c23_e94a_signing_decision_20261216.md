# 6c231a9e·e94a469f — 독립 주체 인증 방식 사용자 결정용 단일 보고 (f1cc71ef 후속 · 개인키 생성·서명 대행 없음)

## 현재 검증 경계 [확인]
- `ai-collab-report.py:2229 _approval_signals`: 원격 추적 ref 의 리뷰 파일 = 작업본 동일성 + `ls-remote` 원격 끝 일치(8b0cb3e1)만 검사 · 작성자·서명 검사 없음
- 원격 main 최근 20 커밋 `%G?` = N 20/20 · 작성자 = 사용자 계정 1개 → 사용자·ChatGPT·Claude 커밋 구분 불가
- 설치 Git 2.52.0.windows.1 (SSH 서명 지원 = 2.34+)

## 선택지 (공식 원문 대조)
| 안 | 방식 | 지원 근거 | 권한 분리 | 폐기·회전 | 남는 위험 |
|---|---|---|---|---|---|
| ① 검토 전용 SSH 서명 키 | 검토 주체(ChatGPT 쪽 게시 경로)만 가진 키로 커밋 서명 · 저장소에 `allowed_signers`(검토 공개키만) · 우리 쪽 `git verify-commit` 로 승인 커밋만 인정 | Git `gpg.format=ssh`·`gpg.ssh.allowedSignersFile` — 목록 밖 서명자는 trust undefined → verify 실패 (Git config gpg 문서) | 서명 키가 Claude 작업 환경에 없어야 함 (있으면 자기 승인 가능) | allowed_signers 에서 줄 삭제 = 즉시 폐기 · 새 키 추가 = 회전 | 키를 둘 위치 = ChatGPT 게시 경로가 서명할 수 있어야 함 (현재 ChatGPT 가 커밋을 만드는 방식에 달림 · [미확인]) |
| ② GPG 검토 전용 키 | ①과 같고 OpenPGP | `gpg.format=openpgp`(기본) | 같음 | 키 폐기 인증서 | Windows 에 GPG 설치·관리 부담 |
| ③ 별도 검토 GitHub 계정 | 검토 커밋을 다른 계정으로 push · 우리 쪽은 작성자/커미터 + 원격 서명 검증(GitHub verified) 확인 | GitHub 계정 분리 | 계정 토큰이 Claude 환경에 없어야 함 | 계정 권한 회수 | 작성자 이름은 위조 가능 → 서명(①·②)과 함께여야 강함 |

## 권고 [추정]
①(SSH 검토 전용 키 + allowed_signers) — Git 2.52 기본 지원 · 추가 설치 없음 · 폐기 간단. 단, 키는 **사용자가 직접** 만들어 검토 주체 쪽에만 두고 Claude 작업 환경·저장소에는 공개키만.

## 결정 뒤 우리 쪽 구현 범위 (결정 전 착수 X)
- `_approval_signals` 에 `git verify-commit <리뷰 커밋>` + allowed_signers 대조 추가 · 무서명 기존 승인 호환 = 기존 «수동 독립 확인 유지» 계약 그대로(자동 적용 OFF)
- 반례 fixture: 무서명 · 목록 밖 키 서명 · 폐기 키 · 리뷰 파일 위변조 → 전부 거부

출처: Git config gpg 문서 https://code.googlesource.com/git/+/master/Documentation/config/gpg.adoc · GitLab SSH 서명 https://docs.gitlab.com/user/project/repository/signed_commits/ssh · Bitbucket SSH 서명 https://support.atlassian.com/bitbucket-cloud/docs/use-ssh-keys-to-sign-commits/ (확인 2026-12-16 · 검색 요약 단계 — 본문 전체 열람은 [미확인])
