import unittest
import update as u


def row(y, k, v, n="사업"): return dict(FSCL_YY=y, TBCOST_BZ_TY_LCLS_NM=k, TBCOST=v, TBCOST_NM=n, OFFC_NM="국토교통부")
def resp(rows, total): return {"TotalProjectCost": [{"head": [{"list_total_count": total}, {"RESULT": {"CODE": "INFO-000", "MESSAGE": "정상"}}]}, {"row": rows}]}
def good(m): return {y: [row(y, "토목", (a - 100) * m), row(y, "건축", 100 * m)] for y, a in u.ANCHOR.items()}


class T(unittest.TestCase):
    def test_pages(self):
        g = lambda k, y, p: resp([row(y, "토목", 1)] * (2 if p == 1 else 1), 3)
        self.assertEqual(len(u.year_rows("k", 2025, g)), 3)
    def test_bad_key(self):
        with self.assertRaises(u.ApiError): u.year_rows("k", 2025, lambda *a: {"RESULT": {"CODE": "ERROR-290", "MESSAGE": "x"}})
    def test_no_data(self):
        self.assertEqual(u.year_rows("k", 2030, lambda *a: {"RESULT": {"CODE": "INFO-200", "MESSAGE": "없음"}}), [])
    def test_units(self):
        for m in (1, 1000, 1000000):
            d = u.build(good(m)); self.assertEqual(d["years"][-1]["건축"], 100); self.assertEqual(d["kinds"]["건축"][0]["cost"], 100)
    def test_double_json(self):
        import json
        o = resp([row(2025, "토목", 1)], 1)
        self.assertEqual(u.decode(json.dumps(json.dumps(o))), o); self.assertEqual(u.decode(json.dumps(o)), o)
    def test_mismatch(self):
        g = good(1); g[2025][0]["TBCOST"] *= .8
        with self.assertRaises(u.ApiError): u.build(g)


unittest.main()
