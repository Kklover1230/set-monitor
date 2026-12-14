#!/usr/bin/env python3
"""สร้างหน้าเว็บ SET Monitor จากข้อมูล Yahoo Finance (yfinance)

ใช้งาน:  python update_site.py
ผลลัพธ์: site/index.html
ถ้าข้อมูลไม่ครบหรือดึงไม่ได้ สคริปต์จะจบด้วย exit code 1 เพื่อไม่ให้เผยแพร่หน้าที่ผิดพลาด
"""
import html
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
TZ = ZoneInfo("Asia/Bangkok")
MIN_STOCKS = 20          # ต้องมีข้อมูลอย่างน้อยกี่ตัว จึงจะถือว่าดึงสำเร็จ
TOP_N = 10
INDEX_TICKER = "^SET.BK"
TH_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
             "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]


def thai_date(d: date) -> str:
    return f"{d.day} {TH_MONTHS[d.month - 1]} {d.year}"


def load_symbols() -> list[str]:
    out = []
    for line in (ROOT / "symbols.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip().upper()
        if line:
            out.append(line)
    return list(dict.fromkeys(out))


def fetch_stocks(symbols: list[str]) -> list[dict]:
    import yfinance as yf

    tickers = [s + ".BK" for s in symbols]
    df = yf.download(tickers, period="10d", interval="1d", group_by="ticker",
                     auto_adjust=False, progress=False, threads=True)
    if df is None or df.empty:
        raise RuntimeError("Yahoo Finance ไม่ส่งข้อมูลกลับมา")
    rows = []
    for s in symbols:
        try:
            d = df[s + ".BK"][["Close", "Volume"]].dropna()
        except KeyError:
            continue
        if len(d) < 2:
            continue
        last, prev = d.iloc[-1], d.iloc[-2]
        if float(last["Volume"]) <= 0:
            continue
        close, pclose = float(last["Close"]), float(prev["Close"])
        rows.append({
            "symbol": s,
            "date": d.index[-1].date(),
            "close": close,
            "chg": close - pclose,
            "pct": (close / pclose - 1) * 100,
            "value": close * float(last["Volume"]) / 1e6,  # ล้านบาท (ค่าประมาณ)
        })
    return rows


def fetch_index() -> dict | None:
    """ดึงดัชนี SET ลองสองวิธี และพิมพ์สาเหตุลง log ถ้าไม่สำเร็จ"""
    import yfinance as yf

    for method in ("history", "download"):
        try:
            if method == "history":
                h = yf.Ticker(INDEX_TICKER).history(period="1mo", auto_adjust=False)
            else:
                h = yf.download(INDEX_TICKER, period="1mo", interval="1d",
                                auto_adjust=False, progress=False)
                if getattr(h.columns, "nlevels", 1) > 1:
                    h.columns = h.columns.get_level_values(0)
            h = h.dropna(subset=["Close"])
            print(f"ดัชนี {INDEX_TICKER} ({method}): ได้ {len(h)} แถว", file=sys.stderr)
            if len(h) < 2:
                continue
            last, prev = h.iloc[-1], h.iloc[-2]
            close, pclose = float(last["Close"]), float(prev["Close"])
            return {"date": h.index[-1].date(), "close": close, "chg": close - pclose,
                    "pct": (close / pclose - 1) * 100,
                    "high": float(last["High"]), "low": float(last["Low"]), "prev": pclose}
        except Exception as e:  # ดัชนีเป็นข้อมูลเสริม ไม่ให้ทั้งหน้าล้มเพราะส่วนนี้
            print(f"คำเตือน: ดึงดัชนีด้วย {method} ไม่ได้: {e!r}", file=sys.stderr)
    return None


def sign(x: float) -> str:
    return "+" if x > 0 else ("\u2212" if x < 0 else "")


def cls(x: float) -> str:
    return "u" if x > 0 else ("d" if x < 0 else "")


def render_rows(top: list[dict]) -> str:
    mx = top[0]["value"] or 1
    out = []
    for i, r in enumerate(top):
        c = cls(r["chg"])
        color = "var(--y)" if i == 0 else "var(--g)"
        out.append(
            f'<tr><td class="mono">{i + 1}</td>'
            f'<td class="sym mono">{html.escape(r["symbol"])}</td>'
            f'<td class="r mono">{r["close"]:,.2f}</td>'
            f'<td class="r mono {c}">{sign(r["chg"])}{abs(r["chg"]):,.2f}</td>'
            f'<td class="r mono {c}">{sign(r["pct"])}{abs(r["pct"]):.2f}%</td>'
            f'<td class="r mono">{r["value"]:,.2f}</td>'
            f'<td><div style="height:10px;background:{color};width:{round(r["value"] / mx * 100)}%"></div></td></tr>'
        )
    return "\n".join(out)


def render_page(top: list[dict], idx: dict | None, data_date: date, now: datetime,
                fresh: list[dict] | None = None) -> str:
    tpl = (ROOT / "template.html").read_text(encoding="utf-8")
    if idx:
        c = cls(idx["chg"])
        pill = (f'<span class="pill {"down" if c == "d" else "up"} mono">'
                f'{sign(idx["chg"])}{abs(idx["chg"]):,.2f} ({sign(idx["pct"])}{abs(idx["pct"]):.2f}%)</span>')
        meta = (f'ราคาปิด {thai_date(idx["date"])} · สูงสุด {idx["high"]:,.2f} · ต่ำสุด {idx["low"]:,.2f} '
                f'· ปิดวันก่อน {idx["prev"]:,.2f}')
        close = f'{idx["close"]:,.2f}'
        label = "SET Index · ตลาดหลักทรัพย์แห่งประเทศไทย"
    else:
        # ไม่มีข้อมูลดัชนี: แสดงภาพรวมจากหุ้นที่ติดตามแทน เพื่อไม่ให้กรอบดำว่าง
        fresh = fresh or top
        up = sum(1 for r in fresh if r["chg"] > 0)
        down = sum(1 for r in fresh if r["chg"] < 0)
        flat = len(fresh) - up - down
        close = thai_date(data_date)
        pill = ""
        meta = (f"ภาพรวมหุ้นที่ติดตาม {len(fresh)} ตัว: ขึ้น {up} · ลง {down} · ไม่เปลี่ยน {flat} "
                f"· ไม่มีข้อมูลดัชนี SET ในรอบนี้")
        label = "ภาพรวมตลาดหลักทรัพย์แห่งประเทศไทย · ปิดตลาดวันที่"
    repl = {
        "HERO_LABEL": label,
        "INDEX_CLOSE": close,
        "INDEX_PILL": pill,
        "INDEX_META": meta,
        "TOP_N": str(len(top)),
        "ROWS": render_rows(top),
        "DATA_DATE": thai_date(data_date),
        "UPDATED": now.strftime("%d/%m/%Y %H:%M") + " น. (เวลาไทย)",
    }
    for k, v in repl.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    return tpl


def build(rows: list[dict], idx: dict | None, now: datetime) -> str:
    if not rows:
        raise RuntimeError("ไม่มีข้อมูลหุ้นเลย")
    latest = max(r["date"] for r in rows)
    fresh = [r for r in rows if r["date"] == latest]  # ตัดหุ้นที่ข้อมูลเก่า/พักการซื้อขาย
    if len(fresh) < MIN_STOCKS:
        raise RuntimeError(f"มีข้อมูลวันที่ {latest} เพียง {len(fresh)} ตัว (ต้องการอย่างน้อย {MIN_STOCKS})")
    top = sorted(fresh, key=lambda r: r["value"], reverse=True)[:TOP_N]
    return render_page(top, idx, latest, now, fresh)


def main() -> int:
    now = datetime.now(TZ)
    symbols = load_symbols()
    try:
        page = build(fetch_stocks(symbols), fetch_index(), now)
    except Exception as e:
        print("ผิดพลาด:", e, file=sys.stderr)
        return 1
    out = ROOT / "site"
    out.mkdir(exist_ok=True)
    (out / "index.html").write_text(page, encoding="utf-8")
    print("เขียน site/index.html เรียบร้อย")
    return 0


if __name__ == "__main__":
    sys.exit(main())
