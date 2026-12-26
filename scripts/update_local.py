"""지방재정365 자료를 시도별로 모아 data/local-series.json에 누적한다.

지방재정365는 해외 서버의 접속을 받지 않아 서울 리전 중계 함수(api/lofin.js)를 거친다.
매월 최근 3개 연도를 다시 받아 고쳐진 값까지 반영하고, 1월과 FULL=1일 때는 전체를 다시 받는다.
검산을 하나라도 통과하지 못하면 저장하지 않는다.
"""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

RELAY = os.environ.get("RELAY_URL") or "https://regional-budget-map.vercel.app/api/lofin"
OUT = os.path.join(os.path.dirname(__file__), "..", "data", "local-series.json")
R = "서울 부산 대구 인천 광주 대전 울산 세종 경기 강원 충북 충남 전북 전남 경북 경남 제주".split()
START = {"rev": 2002, "kind": 2002, "func": 2010, "pop": 2001}
FIELDS = [("행정", "일반공공행정"), ("안전", "공공질서"), ("교육", "교육"), ("문화", "문화"), ("환경", "환경"),
          ("복지", "사회복지"), ("보건", "보건"), ("농림", "농림"), ("산업", "산업"), ("교통", "수송|교통"),
          ("국토", "국토"), ("과기", "과학"), ("예비비", "예비비"), ("기타", "기타")]
REV = {"교부세": r"지방교부세", "국고보조금": r"국고보조금등?", "양여금": r"지방양여금"}
# 이미 따로 확인한 값: 결산 순계 합계(억원)와 연말 주민등록인구
ANCHOR_TOTAL = {2015: 1751745, 2025: 3647468}
ANCHOR_POP = {2015: 51529338, 2021: 51638809, 2024: 51217221, 2025: 51117378}


class NoKey(Exception):
    pass


def fetch(svc, year):
    for t in range(3):
        try:
            with urllib.request.urlopen(f"{RELAY}?svc={svc}&year={year}", timeout=90) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:200]
            if e.code == 503 and "LOFIN_KEY" in body:
                raise NoKey(body)
            err = f"HTTP {e.code} {body}"
        except (OSError, ValueError) as e:
            err = type(e).__name__
        time.sleep(3 * (t + 1))
    raise SystemExit(f"{svc} {year}년 수집 실패: {err}")


def clean(s):
    return re.sub(r"[\s·ㆍ.,]", "", s)


def column(regions, pick):
    """시도 순서대로 억 원. 그해 자료에 없는 시도는 None."""
    return [round(pick(regions[r]) / 1e8, 1) if r in regions else None for r in R]


def total(col):
    return sum(x for x in col if x is not None)


def shape(svc, regions):
    names = {n for v in regions.values() for n in v}
    if svc == "pop":
        return [(regions[r].get("본청") or regions[r].get("시군구")) if r in regions else None for r in R]
    if svc == "kind":
        out = {"세출": column(regions, lambda v: sum(v.values()))}
        if any("시설비" in n for n in names):
            out["시설비"] = column(regions, lambda v: sum(a for n, a in v.items() if "시설비" in n))
        return out
    if svc == "func":
        left = [n for n in names if not any(re.match(p, clean(n)) for _, p in FIELDS)]
        if left:
            raise SystemExit(f"처음 보는 분야 이름: {left}")

        def field(n):
            return next(k for k, p in FIELDS if re.match(p, clean(n)))
        return {k: column(regions, lambda v, k=k: sum(a for n, a in v.items() if field(n) == k)) for k, _ in FIELDS}
    # 세입은 같은 이름이 상위·하위 단계에 함께 나오므로 단계별로 보고 하나만 쓴다
    out = {}
    for k, p in REV.items():
        def one(v, p=p):
            return max((a for n, a in v.items() if re.fullmatch(p, clean(n.split(":", 1)[1]))), default=0)
        col = column(regions, one)
        if total(col) > 0:
            out[k] = col
    return out


def near(a, b, tol, what):
    if abs(a - b) > tol * b:
        raise SystemExit(f"검산 실패, 저장하지 않음: {what} 받은 값 {a:,.0f} / 기준 {b:,.0f}")


def verify(s):
    for y, v in s["func"].items():
        t = sum(total(c) for c in v.values())
        if int(y) in ANCHOR_TOTAL:
            near(t, ANCHOR_TOTAL[int(y)], 0.005, f"{y}년 분야별 결산 합계")
        if y in s["kind"]:
            near(total(s["kind"][y]["세출"]), t, 0.03, f"{y}년 성질별 합계와 분야별 합계")
    for y, col in s["pop"].items():
        if int(y) in ANCHOR_POP:
            near(total(col), ANCHOR_POP[int(y)], 0.002, f"{y}년 말 인구")
        if not 46e6 < total(col) < 54e6:
            raise SystemExit(f"검산 실패, 저장하지 않음: {y}년 말 인구 {total(col):,}")
    for y, v in s["rev"].items():
        if not {"교부세", "국고보조금"} <= set(v):
            raise SystemExit(f"{y}년 세입에서 교부세나 국고보조금을 찾지 못함: {list(v)}")
        if y in s["kind"] and not 0.25 < total(v["교부세"] + v["국고보조금"]) / total(s["kind"][y]["세출"]) < 0.75:
            raise SystemExit(f"{y}년 교부세와 국고보조금 비중이 비정상")
    for k in s:
        ys = sorted(map(int, s[k]))
        if ys != list(range(ys[0], ys[-1] + 1)):
            raise SystemExit(f"{k}: 중간에 빠진 연도가 있음 {ys}")


def build(old, today, get=fetch, full=False):
    s = {k: dict(old.get("series", {}).get(k, {})) for k in START}
    log = list(old.get("revisions", []))
    for svc, first in START.items():
        last = today.year + (svc == "pop")
        for fyr in range(first, last + 1):
            # 인구는 예산연도의 전년도 말 기준이므로 한 해를 뺀다
            y = str(fyr - 1 if svc == "pop" else fyr)
            if y in s[svc] and not full and fyr < last - 2:
                continue
            d = get(svc, fyr)
            if not d["count"]:
                print(svc, fyr, "자료 없음")
                continue
            extra = sorted(set(d["regions"]) - set(R))
            print(svc, fyr, f"{d['count']:,}건", f"목록 밖 지역 {extra}" if extra else "")
            if extra:
                raise SystemExit(f"{fyr}년 자료에 17개 시도 밖의 지역 이름이 있음: {extra}. 통합 등 구역 변경을 반영해야 함")
            new = shape(svc, d["regions"])
            if y in s[svc] and s[svc][y] != new:
                log.append({"date": today.isoformat(), "set": svc, "year": int(y)})
            s[svc][y] = new
    s = {k: dict(sorted(v.items())) for k, v in s.items()}
    verify(s)
    return {"updated": today.isoformat(), "source": "지방재정365 OpenAPI", "unit": "억원, 명", "regions": R,
            "series": s, "revisions": log[-200:]}


def main():
    today = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)).date()
    old = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {}
    try:
        new = build(old, today, full=os.environ.get("FULL") == "1" or today.month == 1)
    except NoKey:
        print("::warning::Vercel 환경변수 LOFIN_KEY가 없어 시도별 장기 시계열은 건너뜁니다")
        return 1 if old else 0
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(new, f, ensure_ascii=False, separators=(",", ":"))
    for k, v in new["series"].items():
        print(k, min(v), "~", max(v))
    return 0


if __name__ == "__main__":
    sys.exit(main())
