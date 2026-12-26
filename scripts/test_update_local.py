import datetime as dt
import unittest
import update_local as u

POP = {2015: 51529338, 2021: 51638809, 2024: 51217221, 2025: 51117378}
NAMES = ["일반공공행정", "공공질서및안전", "교육", "문화및관광", "환경보호", "사회복지", "보건", "농림해양수산",
         "산업ㆍ중소기업", "수송및교통", "국토및지역개발", "과학기술", "예비비", "기타"]


def fake(svc, y, scale=1.0):
    rs = [r for r in u.R if r != "세종" or y >= 2012]
    n = len(rs)
    if y > (2026 if svc == "pop" else 2025):
        return {"count": 0, "regions": {}}
    t = u.ANCHOR_TOTAL.get(y, 1e6 + (y - 2002) * 1e5) * 1e8 * scale
    if svc == "pop":
        return {"count": n, "regions": {r: {"본청": round(POP.get(y - 1, 5e7) / n), "시군구": 1} for r in rs}}
    if svc == "func":
        return {"count": n, "regions": {r: {k: t / n / 14 for k in NAMES} for r in rs}}
    if svc == "kind":
        return {"count": n, "regions": {r: {"인건비": t / n * .8, "시설비및부대비": t / n * .2} for r in rs}}
    g = {"2:지방교부세": t / n * .2, "3:지방교부세": t / n * .2, "3:국고보조금등": t / n * .25, "3:지방교부세감액": 1}
    if y <= 2004:
        g["3:지방양여금"] = t / n * .02
    return {"count": n, "regions": {r: dict(g) for r in rs}}


D = dt.date(2026, 12, 26)


class T(unittest.TestCase):
    def test_build(self):
        s = u.build({}, D, fake)["series"]
        self.assertEqual((min(s["rev"]), max(s["rev"]), min(s["func"]), min(s["pop"]), max(s["pop"])),
                         ("2002", "2025", "2010", "2000", "2025"))
        self.assertIsNone(s["kind"]["2011"]["세출"][7])
        self.assertIsNotNone(s["kind"]["2012"]["세출"][7])
        self.assertIn("양여금", s["rev"]["2004"])
        self.assertNotIn("양여금", s["rev"]["2005"])
        # 상하위에 같은 이름이 있어도 한 번만 센다
        self.assertAlmostEqual(u.total(s["rev"]["2025"]["교부세"]) / u.total(s["kind"]["2025"]["세출"]), .2, 2)

    def test_incremental_and_revision(self):
        old = u.build({}, D, fake)
        seen = []

        def get(svc, y):
            seen.append((svc, y))
            return fake(svc, y, 1.001 if (svc, y) == ("func", 2025) else 1)
        new = u.build(old, D, get)
        self.assertNotIn(("rev", 2010), seen)
        self.assertIn({"date": "2026-12-26", "set": "func", "year": 2025}, new["revisions"])
        self.assertEqual(len(new["revisions"]), 1)

    def test_reject(self):
        with self.assertRaises(SystemExit):
            u.build({}, D, lambda s, y: fake(s, y, 1.2))
        with self.assertRaises(SystemExit):
            u.build({}, D, lambda s, y: fake(s, y) if y != 2013 else {"count": 0, "regions": {}})

        def odd(s, y):
            d = fake(s, y)
            if s == "func" and y == 2020:
                d["regions"]["전남광주"] = {"교육": 1}
            return d
        with self.assertRaises(SystemExit):
            u.build({}, D, odd)


if __name__ == "__main__":
    unittest.main()
