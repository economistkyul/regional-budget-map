// 지방재정365 OpenAPI 중계 (서울 리전). 허용한 네 가지 통계만 시도별로 합산해 돌려준다.
// 인증키는 Vercel 환경변수 LOFIN_KEY에만 있고, 응답과 로그에 내보내지 않는다.
const BASE = "https://www.lofin365.go.kr/lf/hub/";
const SVC = {
  rev: { code: "FIACRV", from: 2002, item: "armk_nm", amt: "prsm_amt", level: "lvl_no" }, // 재원별 세입결산(순계)
  func: { code: "ABIFB", from: 2010, item: "fld_nm", amt: "ep_amt" }, // 기능별 세출결산(순계)
  kind: { code: "SDSCF", from: 2002, item: "aemk_nm", amt: "bdg_prsm_cash_amt" }, // 성질별 세출결산(순계)
  pop: { code: "HCDIB", from: 2001, amt: "pptn_num" }, // 전년도 말 주민등록인구
};
const SIZE = 1000;

function read(o) {
  for (let i = 0; i < 2 && typeof o === "string"; i++) o = JSON.parse(o);
  const out = { total: null, code: null, msg: null, rows: [] };
  (function walk(x) {
    if (Array.isArray(x)) return x.forEach(walk);
    if (!x || typeof x !== "object") return;
    for (const [k, v] of Object.entries(x)) {
      if (k === "row") out.rows.push(...[].concat(v));
      else if (k === "list_total_count") out.total = Number(v);
      else if (k === "CODE") { out.code = String(v); out.msg = String(x.MESSAGE || ""); }
      else walk(v);
    }
  })(o);
  return out;
}

async function page(code, year, n, key) {
  const q = new URLSearchParams({ Type: "json", pIndex: String(n), pSize: String(key ? SIZE : 5), fyr: String(year) });
  if (key) q.set("Key", key);
  const r = await fetch(`${BASE}${code}?${q}`, { signal: AbortSignal.timeout(25000) });
  return read(await r.text());
}

function aggregate(name, rows) {
  const s = SVC[name], regions = {};
  for (const r of rows) {
    const g = r.wa_laf_hg_nm;
    if (name === "pop") {
      const o = (regions[g] ||= { 본청: 0, 시군구: 0 });
      o[r.laf_cd === r.wa_laf_cd ? "본청" : "시군구"] += Number(r[s.amt]);
      continue;
    }
    // 세입은 상위 항목이 하위 항목을 포함하므로 단계(lvl)를 붙여 구분한다
    const k = (s.level ? r[s.level] + ":" : "") + String(r[s.item]).trim();
    const o = (regions[g] ||= {});
    o[k] = (o[k] || 0) + Number(r[s.amt]);
  }
  return regions;
}

module.exports = async (req, res) => {
  const { svc, year, probe } = req.query || {};
  const s = Object.hasOwn(SVC, svc) ? SVC[svc] : null, y = Number(year);
  if (!s || !Number.isInteger(y) || y < s.from || y > new Date().getFullYear() + 1)
    return res.status(400).json({ error: "svc(rev, func, kind, pop)와 year를 확인하세요" });
  const key = (process.env.LOFIN_KEY || "").trim();
  try {
    if (probe) {
      const p = await page(s.code, y, 1, "");
      return res.status(200).json({ ok: p.code === "INFO-000", code: p.code, total: p.total, sampleRows: p.rows.length, keySet: !!key });
    }
    if (!key) return res.status(503).json({ error: "LOFIN_KEY가 등록되지 않았습니다" });
    const first = await page(s.code, y, 1, key), rows = first.rows;
    if (first.code === "INFO-200") return res.status(200).json({ svc, year: y, count: 0, regions: {} });
    if (first.code !== "INFO-000") return res.status(502).json({ error: `${first.code} ${first.msg}` });
    for (let n = 2; rows.length < first.total && n <= 30; n++) {
      const p = await page(s.code, y, n, key);
      if (!p.rows.length) break;
      rows.push(...p.rows);
    }
    if (rows.length !== first.total) return res.status(502).json({ error: `${first.total}건 중 ${rows.length}건만 받음` });
    res.setHeader("Cache-Control", "public, s-maxage=86400");
    return res.status(200).json({ svc, year: y, count: rows.length, regions: aggregate(svc, rows) });
  } catch (e) {
    return res.status(504).json({ error: `접속 실패: ${e.name}` });
  }
};
module.exports.read = read;
module.exports.aggregate = aggregate;
