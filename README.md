# 다정맨션 게시 대기열

대표 결재를 받은 게시물만 정해진 시각에 @dajeong.mansion 인스타에 자동으로 올라갑니다.

- `queue/`: 올릴 게시물(그림 JPG, caption.txt, post.json). post.json의 `approved`가 true인 것만 올라감.
- `published/`: 올라간 게시물과 결과(result.json, 인스타 주소).
- 실행: GitHub Actions '결재된 게시물 올리기' (매일 20:30 깨어나 21:00 게시분 처리, 수동 실행 가능).
- 필요한 설정: Settings > Secrets and variables > Actions
  - Secret `IG_TOKEN`: 인스타 토큰(대표가 직접 입력)
  - Variable `IG_EXPECT_USERNAME`: `dajeong.mansion`

이 저장소는 공개입니다. 인스타가 그림을 가져가려면 공개 주소가 필요하기 때문입니다. 비밀번호·토큰은 절대 파일에 넣지 않습니다.
