#!/usr/bin/env python3
"""다정맨션 결재 후 자동 게시: queue/ 안에서 결재(approved)되고 시각이 된 게시물을 인스타에 올린다.

GitHub Actions에서 돈다. 필요한 값(저장소 Secrets/Variables):
  IG_TOKEN            인스타 사용자 토큰(Secrets, 코드·파일에 절대 넣지 않음)
  IG_EXPECT_USERNAME  올릴 계정 이름(Variables, 예: dajeong.mansion) - 다른 계정이면 멈춤
선택: DRY_RUN=1 이면 실제 게시 없이 점검만.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

IG_USER_ID = os.environ.get("IG_USER_ID", "17841437719914509")  # dajeong.mansion


def _clean_token(raw: str) -> str:
    """붙여 넣을 때 섞이기 쉬운 공백·줄바꿈·따옴표·'access_token=' 앞머리를 걷어 낸다."""
    t = "".join(raw.split()).strip("\"'")
    if t.lower().startswith("access_token="):
        t = t.split("=", 1)[1]
    return t


TOKEN = _clean_token(os.environ.get("IG_TOKEN", ""))
# 인스타 로그인 토큰(IG…)은 graph.instagram.com, 페이스북 로그인 토큰(EAA…)은 graph.facebook.com
_DEFAULT_GRAPH = "https://graph.facebook.com/v21.0" if TOKEN.startswith("EA") else "https://graph.instagram.com"
GRAPH = os.environ.get("IG_GRAPH_BASE", _DEFAULT_GRAPH)  # 시험용으로만 바꿈
ROOT = pathlib.Path(__file__).resolve().parent
QUEUE = ROOT / "queue"
DONE = ROOT / "published"
KST = dt.timezone(dt.timedelta(hours=9))
WAIT_MAX_MIN = int(os.environ.get("WAIT_MAX_MIN", "70"))  # 이 시간 안에 올릴 게 있으면 기다렸다 올림


def api(method: str, path: str, **params) -> dict:
    params["access_token"] = TOKEN
    data = urllib.parse.urlencode(params).encode()
    url = f"{GRAPH}/{path}"
    if method == "GET":
        req = urllib.request.Request(url + "?" + data.decode())
    else:
        req = urllib.request.Request(url, data=data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        # 토큰이 응답에 섞여 나오지 않게 지움
        if TOKEN:
            body = body.replace(TOKEN, "***")
        raise RuntimeError(f"{method} {path} 실패 {e.code}: {body}") from None


def wait_ready(container_id: str) -> None:
    for _ in range(10):
        st = api("GET", container_id, fields="status_code").get("status_code")
        if st == "FINISHED":
            return
        if st in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"컨테이너 {container_id} 상태 {st}")
        time.sleep(30)
    raise RuntimeError(f"컨테이너 {container_id} 준비 시간 초과")


def load(item: pathlib.Path) -> dict:
    meta = json.loads((item / "post.json").read_text(encoding="utf-8"))
    meta["caption"] = (item / meta.get("caption_file", "caption.txt")).read_text(encoding="utf-8").strip()
    meta["when"] = dt.datetime.fromisoformat(meta["publish_at"])
    if meta["when"].tzinfo is None:
        meta["when"] = meta["when"].replace(tzinfo=KST)
    return meta


def check(item: pathlib.Path, meta: dict) -> list[str]:
    errs = []
    imgs = meta.get("images", [])
    if not 1 <= len(imgs) <= 10:
        errs.append(f"그림은 1~10장이어야 함(지금 {len(imgs)}장)")
    for name in imgs:
        p = item / name
        if not p.exists():
            errs.append(f"{name} 없음")
        elif p.suffix.lower() not in (".jpg", ".jpeg"):
            errs.append(f"{name}: 인스타 API는 JPG만 받음")
    if len(meta["caption"]) > 2200:
        errs.append("게시글 2200자 초과")
    if meta["caption"].count("#") > 30:
        errs.append("해시태그 30개 초과")
    return errs


def publish(item: pathlib.Path, meta: dict, ig_id: str) -> dict:
    repo = os.environ["GITHUB_REPOSITORY"]
    sha = os.environ.get("GITHUB_SHA") or subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    rel = item.relative_to(ROOT).as_posix()
    urls = [f"https://raw.githubusercontent.com/{repo}/{sha}/{urllib.parse.quote(rel)}/{n}" for n in meta["images"]]
    if len(urls) == 1:
        cid = api("POST", f"{ig_id}/media", image_url=urls[0], caption=meta["caption"])["id"]
    else:
        kids = []
        for u in urls:
            kids.append(api("POST", f"{ig_id}/media", image_url=u, is_carousel_item="true")["id"])
        for k in kids:
            wait_ready(k)
        cid = api("POST", f"{ig_id}/media", media_type="CAROUSEL", children=",".join(kids), caption=meta["caption"])["id"]
    wait_ready(cid)
    media_id = api("POST", f"{ig_id}/media_publish", creation_id=cid)["id"]
    result = {"media_id": media_id, "published_at": dt.datetime.now(KST).isoformat(timespec="seconds")}
    try:
        result["permalink"] = api("GET", media_id, fields="permalink").get("permalink")
    except RuntimeError as e:
        result["permalink_error"] = str(e)
    if meta.get("first_comment"):
        try:
            result["comment_id"] = api("POST", f"{media_id}/comments", message=meta["first_comment"])["id"]
        except RuntimeError as e:
            result["comment_error"] = str(e)  # 댓글 실패는 게시 성공을 되돌리지 않음
    return result


def token_shape() -> str:
    """토큰 값은 숨기고 모양만 알려 준다(앞 2글자·길이)."""
    raw = os.environ.get("IG_TOKEN", "")
    kind = "인스타 로그인(IG)" if TOKEN.startswith("IG") else "페이스북 로그인(EA)" if TOKEN.startswith("EA") else "알 수 없는 형식"
    extra = " · 붙여 넣은 값에 공백/줄바꿈/따옴표가 있어 걷어 냄" if raw != TOKEN else ""
    return f"토큰 모양: {kind}, 길이 {len(TOKEN)}{extra}"


def still_queued(item: pathlib.Path) -> bool:
    """중복 게시 방지: 원격 main에 아직 대기열로 남아 있는지 확인."""
    try:
        subprocess.run(["git", "fetch", "-q", "origin", "main"], check=True, timeout=60)
        r = subprocess.run(["git", "cat-file", "-e", f"origin/main:queue/{item.name}/post.json"])
        return r.returncode == 0
    except Exception as e:  # 확인 실패 시엔 올림(기존 동작)
        print(f"[경고] 원격 확인 실패: {e}")
        return True


def whoami() -> dict:
    if TOKEN.startswith("EA"):
        r = api("GET", IG_USER_ID, fields="id,username")
        return {"user_id": r.get("id"), "username": r.get("username")}
    return api("GET", "me", fields="user_id,username")


def check_only() -> int:
    """토큰·계정·게시 한도만 확인(게시 안 함)."""
    print(token_shape())
    if not TOKEN:
        print("[중단] IG_TOKEN 비밀값이 비어 있습니다.")
        return 1
    me = whoami()
    print(f"토큰 계정: {me.get('username')} (id {me.get('user_id')})")
    expect = os.environ.get("IG_EXPECT_USERNAME", "").strip()
    if expect and me.get("username") != expect:
        print(f"[중단] {expect}가 아닙니다.")
        return 1
    lim = api("GET", f"{me['user_id']}/content_publishing_limit", fields="quota_usage,config")
    print(f"게시 한도: {lim}")
    print("연결 정상")
    return 0


def main() -> int:
    if os.environ.get("CHECK_ONLY") == "1":
        return check_only()
    dry = os.environ.get("DRY_RUN") == "1"
    now = dt.datetime.now(KST)
    items = sorted(p for p in QUEUE.iterdir() if (p / "post.json").exists()) if QUEUE.exists() else []
    due = []
    for item in items:
        meta = load(item)
        if not meta.get("approved"):
            print(f"[대기] {item.name}: 결재 전")
            continue
        if meta["when"] - now > dt.timedelta(minutes=WAIT_MAX_MIN):
            print(f"[대기] {item.name}: {meta['when']:%m-%d %H:%M} 게시 예정")
            continue
        errs = check(item, meta)
        if errs:
            print(f"[오류] {item.name}: " + " / ".join(errs))
            return 1
        due.append((item, meta))
    if not due:
        print("지금 올릴 게시물 없음")
        return 0

    me = whoami()
    expect = os.environ.get("IG_EXPECT_USERNAME", "").strip()
    if expect and me.get("username") != expect:
        print(f"[중단] 토큰 계정이 {me.get('username')}입니다. {expect}만 올립니다.")
        return 1
    ig_id = me["user_id"]

    failed = False
    for item, meta in due:
        wait = (meta["when"] - dt.datetime.now(KST)).total_seconds()
        if wait > 0:
            print(f"{item.name}: {int(wait)}초 기다렸다 게시")
            time.sleep(wait)
            wait = 0
        if not dry and not still_queued(item):
            print(f"[건너뜀] {item.name}: 다른 실행이 이미 올림")
            continue
        if dry:
            print(f"[시험] {item.name}: 그림 {len(meta['images'])}장, 게시글 {len(meta['caption'])}자 - 실제 게시 안 함")
            continue
        try:
            result = publish(item, meta, ig_id)
        except RuntimeError as e:
            print(f"[실패] {item.name}: {e}")
            failed = True
            continue
        (item / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        DONE.mkdir(exist_ok=True)
        subprocess.run(["git", "mv", str(item), str(DONE / item.name)], check=True)
        print(f"[게시] {item.name}: {result.get('permalink', result['media_id'])}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
