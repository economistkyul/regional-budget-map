#!/usr/bin/env python3
"""모두의 재정 OpenAPI(TotalProjectCost)에서 총사업비현황을 받아 data/total-project-cost.json을 만든다.
인증키는 환경변수 OPENFISCAL_KEY로만 받는다. 표준 라이브러리만 쓴다.
검산을 통과하지 못하면 아무것도 저장하지 않고 실패로 끝낸다."""
import datetime, http.cookiejar, json, os, sys, time, urllib.parse, urllib.request

API = "https://openapi.openfiscaldata.go.kr/TotalProjectCost"
OUT = os.path.join(os.path.dirname(__file__), "..", "data", "total-project-cost.json")
CLASSES = ["토목", "건축", "R&D", "정보화"]
# 2026-12-25 누리집 화면에서 확인한 합계(백만 원). 단위 판별과 검산에 쓴다.
ANCHOR = {2015: 253507579, 2020: 234986832, 2025: 315818234}
FIRST, SIZE = 2008, 1000


class ApiError(Exception):
    pass


def parse(o):
    """응답에서 (행 목록, 전체 건수, 결과 코드, 메시지)를 찾는다."""
    r = dict(rows=[], total=None, code=None, msg=None)
    def walk(x):
        if isinstance(x, list):
            for v in x: walk(v)
        elif isinstance(x, dict):
            for k, v in x.items():
                if k == "row": r["rows"] += v if isinstance(v, list) else [v]
                elif k == "list_total_count": r["total"] = int(v)
                elif k == "CODE": r["code"], r["msg"] = str(v), str(x.get("MESSAGE", ""))
                else: walk(v)
    walk(o)
    return r


JAR = http.cookiejar.CookieJar()
WEB = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(JAR))
WEB.addheaders = [("User-Agent", "regional-budget-map/1.0 (+https://github.com/economistkyul/regional-budget-map)"),
                  ("Accept", "application/json")]


def where(e):
    """이동 위치에서 키가 든 질의문을 빼고 경로만 남긴다."""
    loc = (getattr(e, "headers", None) or {}).get("Location")
    if not loc: return ""
    u = urllib.parse.urlsplit(loc)
    return f"이동={u.scheme}://{u.netloc}{u.path[:60]} 쿠키={sorted(c.name for c in JAR)}"


TRACE = {}  # 마지막 응답의 모양(값과 키는 남기지 않음)


def decode(body):
    """이 API는 JSON을 문자열로 한 번 더 감싸 보내므로 풀릴 때까지 푼다."""
    o = json.loads(body)
    for _ in range(2):
        if isinstance(o, str): o = json.loads(o)
    return o


def shape(body):
    try: o = decode(body)
    except ValueError: return "JSON 아님"
    r = parse(o)
    return f"{list(o)[:5] if isinstance(o, dict) else type(o).__name__} {r['code']} {r['msg']} 전체={r['total']} 행={len(r['rows'])}"


def fetch(key, year, page):
    q = urllib.parse.urlencode(dict(Key=key, Type="json", pIndex=page, pSize=SIZE, FSCL_YY=year))
    why = ""
    for i in range(3):
        try:
            with WEB.open(f"{API}?{q}", timeout=40) as res:
                body = res.read().decode("utf-8", "replace")
                final = urllib.parse.urlsplit(res.geturl())
                TRACE.update(status=res.status, path=final.path, params=sorted(urllib.parse.parse_qs(final.query)),
                             type=res.headers.get("Content-Type"), size=len(body), shape=shape(body))
                return decode(body)
        except Exception as e:  # 주소에 키가 들어 있으므로 예외 내용은 종류만 남긴다
            why = f"{type(e).__name__} {getattr(e, 'code', '')} {type(getattr(e, 'reason', None)).__name__} {where(e)}"
            time.sleep(3 * (i + 1))
    raise ApiError(f"{year}년 접속 실패: {why}")


def year_rows(key, year, get=fetch):
    rows, page = [], 1
    while True:
        r = parse(get(key, year, page))
        if not r["rows"]:
            if r["code"] and r["code"].startswith("ERROR"):
                raise ApiError(f"{year}년 {r['code']} {r['msg']}")
            break
        rows += r["rows"]
        if r["total"] is None: raise ApiError(f"{year}년 전체 건수가 응답에 없음")
        if len(rows) >= r["total"]:
            if len(rows) != r["total"]: raise ApiError(f"{year}년 {r['total']}건 중 {len(rows)}건")
            break
        page += 1
    return rows


def num(v):
    return float(str(v if v not in (None, "") else 0).replace(",", ""))


def build(by_year):
    raw = {y: sum(num(x.get("TBCOST")) for x in r) for y, r in by_year.items()}
    ok = [s for s in (1, 1e-3, 1e-6) if all(y in raw and abs(raw[y] * s / a - 1) < .02 for y, a in ANCHOR.items())]
    if len(ok) != 1:
        raise ApiError(f"검산 실패: 확인된 합계와 맞지 않음 { {y: raw.get(y) for y in ANCHOR} }")
    s, years = ok[0], []
    for y, r in sorted(by_year.items()):
        c = dict.fromkeys(CLASSES, 0.0)
        for x in r:
            k = str(x.get("TBCOST_BZ_TY_LCLS_NM", "")).strip()
            if k not in c: raise ApiError(f"{y}년 모르는 사업유형: {k!r}")
            c[k] += num(x.get("TBCOST")) * s
        years.append(dict(year=y, count=len(r), **{k: round(v) for k, v in c.items()}))
    last, kinds = max(by_year), {}
    for x in by_year[last]:
        k = str(x.get("TBCOST_BZ_TY_LCLS_NM", "")).strip()
        g = kinds.setdefault(k, {}).setdefault(str(x.get("TBCOST_BZ_TY_MCLS_NM") or "미분류").strip(), [0, 0.0])
        g[0] += 1; g[1] += num(x.get("TBCOST")) * s
    kinds = {k: [dict(name=n, count=c, cost=round(v)) for n, (c, v) in sorted(kinds.get(k, {}).items(), key=lambda t: -t[1][1])]
             for k in ("건축", "토목")}
    return dict(unit="백만원", source="모두의 재정 OpenAPI TotalProjectCost", kindYear=last, years=years, kinds=kinds)


def main():
    key = os.environ.get("OPENFISCAL_KEY", "").strip()
    if not key:
        sys.exit("OPENFISCAL_KEY가 없습니다. Settings > Secrets and variables > Actions 에 등록하세요.")
    try:
        got = {}
        for y in [max(ANCHOR)] + [y for y in range(FIRST, datetime.date.today().year + 1) if y != max(ANCHOR)]:
            r = year_rows(key, y)
            print(f"{y}년 {len(r)}건")
            if r: got[y] = r
            elif y in ANCHOR: raise ApiError(f"자료가 있어야 할 {y}년이 비어 있음. 응답: {TRACE}")
        new = build(got)
    except ApiError as e:
        sys.exit(f"갱신하지 않음. {e}")
    old = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {}
    if {k: v for k, v in old.items() if k != "updated"} == new:
        return print("바뀐 자료 없음")
    new["updated"] = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=9)).date().isoformat()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(new, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("저장함")


if __name__ == "__main__":
    main()
