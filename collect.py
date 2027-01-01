import json, os, re, time, datetime
from playwright.sync_api import sync_playwright

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
PAGES = {
    "adx": {
        "page": "https://www.adx.ae/",
        "want": {
            "stocks": r"/marketwatch/1\.1/securityBoards/mainMarket",
            # All boards in one table. Only the rows the main board does not have are kept (ANAN, MODON, GHITHA ...)
            "board": r"/marketwatch/1\.1/securityBoard/marketwatch",
            "status": r"/marketwatch/1\.1/trading-status",
        },
    },
    # Since 2026-12-14 the DFM home page no longer carries prices; they moved to the public Market Watch page (15 min delayed)
    "dfm": {
        "page": "https://marketwatch.dfm.ae/",
        "want": {"stocks": r"marketwatch\.dfm\.ae/d?api/fetch"},
        "pick": lambda j: pick_dfm(j),
    },
}

def pick_dfm(j):
    """Market Watch answers several commands in one reply: return the stocks table, else None."""
    for part in j if isinstance(j, list) else []:
        d = part.get("data") if isinstance(part, dict) else None
        if isinstance(d, list) and len(d) > 30 and isinstance(d[0], dict) and "lastradeprice" in d[0] and "totalvolume" in d[0]:
            return d
    return None

def keep_extra(got):
    """Keep only the board rows that are missing from the main board, so the files stay small."""
    try:
        main = {r["companySymbol"] for r in got["stocks"]["response"]["results"]}
        rows = [r for r in got["board"]["response"]["results"] if r["companySymbol"] not in main]
        got["board"] = {"response": {"results": rows}}
    except Exception:
        got.pop("board", None)  # the main board works without it

now = datetime.datetime.now(datetime.timezone.utc)
out = {"ts_utc": now.isoformat(timespec="seconds"), "sources": {}}

with sync_playwright() as p:
    b = p.chromium.launch()
    for name, cfg in PAGES.items():
        rec = {"ok": False, "parts": {}}
        got = {}
        try:
            ctx = b.new_context(user_agent=UA)
            pg = ctx.new_page()
            def on_resp(r, got=got, cfg=cfg):
                for key, pat in cfg["want"].items():
                    if re.search(pat, r.url) and r.status == 200 and key not in got:
                        try:
                            val = json.loads(r.text())
                            val = cfg["pick"](val) if "pick" in cfg else val
                            if val is not None:
                                got[key] = val
                        except Exception:
                            pass
            pg.on("response", on_resp)
            pg.goto(cfg["page"], wait_until="domcontentloaded", timeout=60000)
            for _ in range(20):
                if "stocks" in got and ("board" in got or "board" not in cfg["want"]):
                    break
                pg.wait_for_timeout(1500)
            pg.wait_for_timeout(1500)
            ctx.close()
        except Exception as e:
            rec["error"] = str(e)[:200]
        if "board" in got:
            keep_extra(got)
        rec["parts"] = got
        rec["ok"] = "stocks" in got
        out["sources"][name] = rec
    b.close()

os.makedirs("data", exist_ok=True)
day = now.strftime("%Y-%m-%d")
os.makedirs("data/" + day, exist_ok=True)
txt = json.dumps(out, ensure_ascii=False)
open("data/latest.json", "w", encoding="utf-8").write(txt)
open("data/%s/%s.json" % (day, now.strftime("%H%M")), "w", encoding="utf-8").write(txt)
print({k: (v["ok"], list(v["parts"].keys()), v.get("error")) for k, v in out["sources"].items()})
