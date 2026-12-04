"""수원시·용인시·경기도 공공기관 채용 게시판을 읽어 공고를 모은다.

python collect.py            -> jobs.json 저장
각 게시판에서 제목·기관·게시일·마감일·글 주소를 뽑고, 합격자 발표 같은 안내글은 뺀다.
"""
import html as H
import json
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
K = urllib.parse.quote
TODAY = date.today()
KEEP_DAYS = 75
NO_DEADLINE_DAYS = 21  # 마감일이 안 적힌 공고는 3주 지나면 마감으로 본다


# ------------------------------------------------------------------ fetch
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131 Safari/537.36"


def _ssl_context():
    """https 인증서 확인: 프로그램에 넣은 인증서 묶음(certifi) + 이 PC 윈도우 인증서 둘 다 쓴다.
    (윈도우 8.1 같은 오래된 PC는 윈도우 인증서 목록이 낡았고, 회사망은 윈도우 쪽에 회사 인증서가 있다)"""
    ctx = ssl.create_default_context()
    ctx.set_ciphers("DEFAULT")  # 용인시청처럼 오래된 암호 방식(RSA)만 받는 사이트도 열리게
    try:
        import certifi
        ctx.load_verify_locations(certifi.where())
    except Exception:
        pass
    # 수원도시공사는 중간 인증서를 빠뜨리고 보낸다 → 그 인증서(TuringSign RSA Secure CA 2)를 따로 넣어 둠
    extra = Path(getattr(sys, "_MEIPASS", HERE)) / "extra_ca.pem"
    if extra.exists():
        ctx.load_verify_locations(str(extra))
    return ctx


SSL_CTX = _ssl_context()


@lru_cache(maxsize=256)  # 같은 주소를 한 번 모을 때 두 번 읽지 않게
def fetch(url, data=None):
    # curl을 쓰지 않는다: 윈도우 8.1에는 curl.exe가 없다
    req = urllib.request.Request(url, data=data.encode() if data else None, headers={"User-Agent": UA})
    if data:
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(req, timeout=25, context=SSL_CTX) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raw = e.read() or b""
    except Exception as e:
        print(f"읽기 실패 {url[:80]}: {e}", file=sys.stderr)
        raw = b""
    m = re.search(rb'charset=["\']?([A-Za-z0-9_-]+)', raw[:3000])
    enc = (m.group(1).decode() if m else "utf-8").lower()
    if enc in ("euc-kr", "ks_c_5601-1987"):
        enc = "cp949"
    try:
        return raw.decode(enc, "ignore")
    except LookupError:
        return raw.decode("utf-8", "ignore")


def clean(t):
    return re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", t or ""))).strip()


def d(s):
    m = re.search(r"(20\d\d)[-./](\d{1,2})[-./](\d{1,2})", s or "")
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""


# ------------------------------------------------------------------ sources
def yongin(keyword="", page=1):
    base = "https://www.yongin.go.kr"
    u = f"{base}/user/web/empmntestinfo/BD_selectEmpmnTestInfoList.do?q_menu=1&q_empmnType=1001&q_rowPerPage=50&q_currPage={page}"
    if keyword:
        u += f"&q_searchCnType=1001&q_searchVal={K(keyword)}"
    h = fetch(u)
    out = []
    for row in re.findall(r"<tr>(.*?)</tr>", h, flags=re.S):
        m = re.search(r'href="(/user/web/empmntestinfo/BD_selectEmpmnTestInfo\.do\?q_menu=1&(?:amp;)?empmnSn=\d+)"[^>]*>(.*?)</a>', row, flags=re.S)
        if not m:
            continue
        tds = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S)]
        period = next((t for t in tds if "~" in t), "")
        parts = period.split("~")
        dept = tds[-3] if len(tds) >= 3 else ""
        status = tds[-2] if len(tds) >= 2 else ""
        org = "용인시"
        for name in ("용인도시공사", "용인문화재단", "청소년미래재단", "용인시산업진흥원", "장학재단", "자원봉사센터", "용인시정연구원"):
            if name in clean(m.group(2)) or name in dept:
                org = name if name.startswith("용인") else "용인시" + name
        out.append(dict(title=clean(m.group(2)), url=base + H.unescape(m.group(1)), org=org, dept=dept,
                        posted=d(parts[0]), deadline=d(parts[1]) if len(parts) > 1 else "", status=status))
    return out


def suwon_notice(keyword="", page=1):
    base = "https://www.suwon.go.kr/web/saeallOfr/"
    q = f"&q_searchKey=SJ&q_searchVal={K(keyword)}" if keyword else ""
    h = fetch(f"{base}BD_ofrList.do?q_rowPerPage=50&q_currPage={page}{q}")
    out = []
    for row in re.findall(r"<tr>(.*?)</tr>", h, flags=re.S):
        m = re.search(r'href="BD_ofrView\.do\?notAncmtMgtNo=(\d+)[^"]*"[^>]*>(.*?)</a>', row, flags=re.S)
        if not m:
            continue
        tds = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S)]
        no = tds[1] if len(tds) > 1 else ""
        org = re.sub(r"\s*공고.*$", "", no) or "수원시"
        period = next((t for t in tds if "~" in t), "")
        posted = next((d(t) for t in tds if re.fullmatch(r"\s*20\d\d-\d\d-\d\d\s*", t)), "")
        out.append(dict(title=clean(m.group(2)), url=f"{base}BD_ofrView.do?notAncmtMgtNo={m.group(1)}", org=org,
                        dept=tds[3] if len(tds) > 3 else "", posted=posted,
                        deadline=d(period.split("~")[1]) if "~" in period else "", status=""))
    return out


def suwon_jobnews(page=1):
    h = fetch(f"https://www.suwon.go.kr/web/board/BD_board.list.do?bbsCd=1153&q_rowPerPage=50&q_currPage={page}")
    out = []
    for m in re.finditer(r"jsView\('1153',\s*'(\d+)'[^)]*\)[^>]*>(.*?)</a>(.*?)</tr>", h, flags=re.S):
        title = clean(m.group(2))
        tds = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", m.group(3), flags=re.S)]
        posted = next((d(t) for t in tds if d(t)), "")
        org = "수원시"
        for name in ("수원도시공사", "수원문화재단", "수원시청소년청년재단", "수원시정연구원", "수원시지속가능도시재단", "수원FC", "수원산업진흥원", "광교박물관"):
            if name in title:
                org = name
        out.append(dict(title=title, url=f"https://www.suwon.go.kr/web/board/BD_board.view.do?bbsCd=1153&seq={m.group(1)}",
                        org=org, dept="일자리 소식", posted=posted, deadline="", status=""))
    return out


def suwon_udc(keyword="", page=1):
    u = ("https://www.suwonudc.co.kr/PageLink.do?menuNo=050000&subMenuNo=050400&thirdMenuNo=050402"
         "&link=forward:/cop/bbs/selectBoardList.do?bbsId=Nomal10_main&tempParam1=&" + f"pageIndex={page}")
    if keyword:
        u += f"&searchCnd=0&searchWrd={K(keyword)}"
    h = fetch(u)
    out = []
    for m in re.finditer(r"fn_inqire_notice\('(\d+)','Nomal10_main'\)[^>]*>(.*?)</a>(.*?)</tr>", h, flags=re.S):
        tds = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", m.group(3), flags=re.S)]
        posted = next((d(t) for t in tds if d(t)), "")
        out.append(dict(title=clean(m.group(2)),
                        url=f"https://www.suwonudc.co.kr/cop/bbs/selectBoardArticle.do?nttId={m.group(1)}&bbsId=Nomal10_main",
                        org="수원도시공사", dept="", posted=posted, deadline="", status=""))
    return out


def suwon_cf():
    h = fetch("https://www.swcf.or.kr/?p=116")
    out = []
    for m in re.finditer(r'href="(/\?p=116&(?:amp;)?page=\d+&(?:amp;)?viewMode=view&(?:amp;)?idx=(\d+))"[^>]*>(.*?)</a>(.*?)</tr>', h, flags=re.S):
        tds = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", m.group(4), flags=re.S)]
        out.append(dict(title=clean(m.group(3)), url=f"https://www.swcf.or.kr/?p=116&viewMode=view&idx={m.group(2)}",
                        org="수원문화재단", dept="", posted=next((d(t) for t in tds if d(t)), ""), deadline="", status=""))
    return out


def ggcf(keyword="", page=1):
    u = f"https://www.ggcf.kr/boards/bulletinBoards/articles?category=03&page={page}" + (f"&keyword={K(keyword)}" if keyword else "")
    h = fetch(u)
    out = []
    for m in re.finditer(r'href="(https://www\.ggcf\.kr/boards/bulletinBoards/articles/\d+)"(.*?)</a>', h, flags=re.S):
        block = m.group(2)
        t = re.search(r'<p class="tit[^"]*">(.*?)</p>', block, flags=re.S)
        if not t:
            continue
        st = re.search(r"application-status[^\"]*\">([^<]*)<", block)
        title = clean(t.group(1))
        org = "경기문화재단"
        for name in ("경기도어린이박물관", "경기도박물관", "백남준아트센터", "실학박물관", "전곡선사박물관", "남한산성", "경기도미술관"):
            if name in title:
                org = name
                break
        out.append(dict(title=title, url=m.group(1), org=org, dept="경기문화재단", posted=d(clean(block)),
                        deadline="", status=clean(st.group(1)) if st else ""))
    return out


def gg(bs, menu, keyword, length=30):
    data = (f"bsIdx={bs}&menuId={menu}&isManager=false&isCharge=false&keyfield=SUBJECT"
            f"&keyword={K(keyword)}&offset=0&limit={length}")
    try:
        o = json.loads(fetch("https://www.gg.go.kr/ajax/board/getList.do", data))
    except ValueError:
        return []
    out = []
    for it in o.get("items") or []:
        out.append(dict(title=clean(it.get("SUBJECT")), org=clean(it.get("WRITER")) or "경기도",
                        url=f"https://www.gg.go.kr/bbs/boardView.do?bsIdx={bs}&bIdx={it.get('B_IDX')}&menuId={menu}",
                        dept="", posted=d(it.get("WRITE_DATE2")), deadline=d(it.get("ADD_COLUMN01")), status=""))
    return out



def suma_news():
    """수원시립미술관 새 소식(고시/공고)"""
    h = fetch("https://suma.suwon.go.kr/news/news_list.do")
    out = []
    for row in re.findall(r"<tr>(.*?)</tr>", h, flags=re.S):
        m = re.search(r"goUrl\('(/news/news_view\.do\?lang=ko&(?:amp;)?news_idx=\d+)'\)[^>]*>(.*?)</a>", row, flags=re.S)
        if not m:
            continue
        tds = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S)]
        out.append(dict(title=clean(m.group(2)), url="https://suma.suwon.go.kr" + H.unescape(m.group(1)),
                        org="수원시립미술관", dept=tds[-2] if len(tds) >= 2 else "", posted=next((d(t) for t in tds if d(t)), ""),
                        deadline="", status=""))
    return out


def swmedia():
    """수원시미디어센터 공지사항"""
    h = fetch("https://www.swmedia.or.kr/BBS001/1/list.do")
    out = []
    for m in re.finditer(r"view_go\((\d+),\s*\d+\)[^>]*>(.*?)</a>\s*<em>([^<]*)</em>", h, flags=re.S):
        out.append(dict(title=clean(m.group(2)), url=f"https://www.swmedia.or.kr/BBS001/1/view.do?articleSeq={m.group(1)}&rn=1",
                        org="수원시미디어센터", dept="", posted=d(m.group(3)), deadline="", status=""))
    return out


def suwon_cf_page(page):
    h = fetch(f"https://www.swcf.or.kr/?p=116&page={page}")
    out = []
    for m in re.finditer(r'href="(/\?p=116&(?:amp;)?page=\d+&(?:amp;)?viewMode=view&(?:amp;)?idx=(\d+))"[^>]*>(.*?)</a>(.*?)</tr>', h, flags=re.S):
        tds = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", m.group(4), flags=re.S)]
        out.append(dict(title=clean(m.group(3)), url=f"https://www.swcf.or.kr/?p=116&viewMode=view&idx={m.group(2)}",
                        org="수원문화재단", dept="", posted=next((d(t) for t in tds if d(t)), ""), deadline="", status=""))
    return out

GROUPS = {
    "suwon": [lambda: suwon_notice("", 1), lambda: suwon_notice("", 2)]
             + [lambda k=k: suwon_notice(k) for k in ("채용", "모집", "기간제", "단시간", "시간제", "요원", "근로자", "노동자", "강사")]
             + [lambda: suwon_jobnews(1), lambda: suwon_udc(), lambda: suwon_udc("", 2), suwon_cf],
    "yongin": [lambda: yongin("", 1), lambda: yongin("", 2)],
    "haenggung": [suma_news, swmedia, lambda: suwon_cf_page(1), lambda: suwon_cf_page(2)]
                 + [lambda k=k: suwon_notice(k) for k in ("행궁", "화성", "박물관", "미술관", "해설", "관광", "향교")],
    "gyeonggi": [lambda: ggcf("", 1), lambda: ggcf("", 2), lambda: ggcf("초단시간"), lambda: ggcf("기간제")]
                + [lambda k=k: gg(475, 1563, k, 50) for k in ("기간제", "단시간", "초단시간", "시간제", "대체인력", "강사", "요원", "아트센터")]
                + [lambda k=k: gg(476, 1564, k, 30) for k in ("기간제", "모집")],
}
# 수원시 게시판에서 모은 공고 중 행궁 주변 것도 함께 본다 (같은 주소는 fetch 캐시로 한 번만 읽음)
GROUPS["haenggung"] = GROUPS["haenggung"] + GROUPS["suwon"]

# 채용 공고가 아닌 안내글(합격자·면접·결과 등)과 임원 공모는 뺀다
DROP = re.compile(r"합격|결과|면접|서류전형|임용후보|최종|발표|취소|시험\s*시행|필기|인·적성|인적성|적격|명단|"
                  r"이사|감사|관장|본부장|사무국장|센터장|원장|위원|통장|수강생|자원봉사|봉사자|방범대|입찰|정보공개|"
                  r"경력경쟁|임기제|공무원|감리|안전점검|위탁|수탁|입주자|중개사무소|참여업체|사업자|"
                  r"대학생|교육생|선정")
YOUTH = re.compile(r"청년\s*(행정체험|인턴)")
JOBWORD = re.compile(r"채용|모집|구인|근로자|노동자|직원|강사|요원|조사원|도우미|해설사|안내원|보조원|상담원|관리원|단속원|감시원|참여자|인력")
SHORT = re.compile(r"기간제|단시간|초단시간|시간제|단기|아르바이트|대체인력|한시")
# 화성행궁 주변 기관·장소 (수원화성 안팎의 동, 행궁 주변 문화시설)
HG = re.compile(r"행궁|수원화성|화성사업소|화성어차|화성박물관|수원박물관|미술관|미디어센터|전통문화관|향교|창룡|부국원|"
                r"팔달문|장안문|화서문|화홍문|연무대|문화관광해설|관광안내|정조|수원문화재단|"
                r"북수동|남창동|신풍동|장안동|매향동|남수동|구천동|지동|팔달로[123]가")
# 경기도 기관 중 수원·용인에 있거나 가까운 곳
NEAR = re.compile(r"수원|용인|기흥|광교|영통|경기문화재단|경기도박물관|어린이박물관|백남준|경기아트센터|국악원|"
                  r"경기도경제과학진흥원|차세대융합기술연구원|경기연구원|경기평생교육진흥원|경기도사회서비스원|"
                  r"경기주택도시공사|GH|경기도농수산진흥원|경기신용보증재단|경기도청|도청|도담소|경기도의료원 수원")


def collect():
    fetch.cache_clear()
    result = {}
    with ThreadPoolExecutor(10) as ex:
        futures = {g: [ex.submit(f) for f in fns] for g, fns in GROUPS.items()}
        for g, fs in futures.items():
            seen, items, errors = set(), [], 0
            for f in fs:
                try:
                    rows = f.result()
                except Exception:
                    errors += 1
                    continue
                for r in rows:
                    tkey = re.sub(r"[^0-9A-Za-z가-힣]|공고|채용", "", re.sub(r"\[[^\]]*\]", "", r["title"]))[:28]
                    if r["url"] in seen or tkey in seen or not r["title"]:
                        continue
                    seen.add(r["url"])
                    seen.add(tkey)
                    t = r["title"]
                    if DROP.search(t) or not JOBWORD.search(t) or (YOUTH.search(t) and not SHORT.search(t)):
                        continue
                    if r["posted"] and r["posted"] < (TODAY - timedelta(days=KEEP_DAYS)).isoformat():
                        continue
                    if g == "haenggung":
                        blob = t + " " + r["org"] + " " + r["dept"]
                        if not HG.search(blob) or ("화성시" in blob and "수원화성" not in blob):
                            continue
                    r["short"] = bool(SHORT.search(t))
                    r["near"] = bool(NEAR.search(t + " " + r["org"])) if g == "gyeonggi" else True
                    closed = (r["deadline"] and r["deadline"] < TODAY.isoformat()) or ("완료" in r["status"] or "마감" in r["status"])
                    # 마감일이 없는 게시판: 올린 지 NO_DEADLINE_DAYS일이 넘었으면 마감된 것으로 본다
                    if not r["deadline"] and not r["status"] and r["posted"] and                             r["posted"] < (TODAY - timedelta(days=NO_DEADLINE_DAYS)).isoformat():
                        closed = True
                    r["closed"] = bool(closed)
                    items.append(r)
            items.sort(key=lambda r: r["posted"], reverse=True)
            items.sort(key=lambda r: (r["closed"], not r["near"]))
            result[g] = items
            print(f"{g}: {len(items)}건 (읽기 실패 {errors})", file=sys.stderr)
    return {"updated": datetime.now().strftime("%Y-%m-%d %H:%M"), "groups": result}


if __name__ == "__main__":
    data = collect()
    (HERE / "jobs.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved", HERE / "jobs.json")
