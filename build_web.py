"""인터넷 주소판 만들기 (GitHub Actions가 1시간마다 실행)

python build_web.py          → 공고를 새로 모아 docs/jobs.json, docs/index.html 을 씀
python build_web.py --page   → 공고는 모으지 않고 화면(docs/index.html)만 다시 씀
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"

HEAD = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#ffffff">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="새일열기">
<link rel="apple-touch-icon" href="icon-180.png">
<link rel="icon" href="icon-192.png">
<link rel="manifest" href="manifest.json">
"""

MANIFEST = {
    "name": "새일열기 - 용인·수원 단기일자리 찾기",
    "short_name": "새일열기",
    "start_url": "./",
    "display": "standalone",
    "background_color": "#ffffff",
    "theme_color": "#ffffff",
    "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"},
              {"src": "icon-512.png", "sizes": "512x512", "type": "image/png"}],
}


def write_page():
    body = (ROOT / "template.html").read_text(encoding="utf-8")
    (DOCS / "index.html").write_text(HEAD + body + "\n</html>\n", encoding="utf-8")
    (DOCS / "manifest.json").write_text(json.dumps(MANIFEST, ensure_ascii=False, indent=1), encoding="utf-8")


def write_jobs():
    from collect import collect
    data = collect()
    out = DOCS / "jobs.json"
    # 해외 서버에서 어느 게시판이 잠깐 막혀 0건이 되면, 지난번 목록을 그대로 둔다(빈 화면 방지)
    if out.exists():
        old = json.loads(out.read_text(encoding="utf-8"))
        for g, items in data["groups"].items():
            prev = old.get("groups", {}).get(g) or []
            if not items and prev:
                data["groups"][g] = prev
                print(f"{g}: 이번에 0건이라 지난 목록 {len(prev)}건 유지", file=sys.stderr)
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("공고:", data["updated"], {k: len(v) for k, v in data["groups"].items()})


DOCS.mkdir(exist_ok=True)
write_page()
if "--page" not in sys.argv:
    write_jobs()
