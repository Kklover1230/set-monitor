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


def ok(x) -> bool:
    return x is not None and x == x  # ไม่ใช่ None และไม่ใช่ NaN


def parse_stock(symbol: str, d) -> dict | None:
    d = d[["Close", "Volume"]].dropna()
    if len(d) < 2:
        return None
    last, prev = d.iloc[-1], d.iloc[-2]
    if float(last["Volume"]) <= 0:
        return None
    close, pclose = float(last["Close"]), float(prev["Close"])
    return {
        "symbol": symbol,
        "date": d.index[-1].date(),
        "close": close,
        "chg": close - pclose,
        "pct": (close / pclose - 1) * 100,
        "value": close * float(last["Volume"]) / 1e6,  # ล้านบาท (ค่าประมาณ)
    }


def fetch_stocks(symbols: list[str]) -> list[dict]:
    import time

    import yfinance as yf

    tickers = [s + ".BK" for s in symbols]
    # threads=False เลี่ยงข้อผิดพลาด "database is locked" ของแคช yfinance
    df = yf.download(tickers, period="10d", interval="1d", group_by="ticker",
                     auto_adjust=False, progress=False, threads=False)
    if df is None or df.empty:
        raise RuntimeError("Yahoo Finance ไม่ส่งข้อมูลกลับมา")
    rows, missing = [], []
    for s in symbols:
        try:
            r = parse_stock(s, df[s + ".BK"])
        except KeyError:
            r = None
        (rows if r else missing).append(r or s)
    # ลองดึงตัวที่ขาดซ้ำทีละตัว
    for s in missing:
        for attempt in range(2):
            try:
                h = yf.Ticker(s + ".BK").history(period="10d", auto_adjust=False)
                r = parse_stock(s, h)
                if r:
                    rows.append(r)
                    break
            except Exception as e:
                print(f"คำเตือน: {s} ลองครั้งที่ {attempt + 1} ไม่สำเร็จ: {e!r}", file=sys.stderr)
            time.sleep(1)
        else:
            print(f"ข้าม {s}: ไม่มีข้อมูล", file=sys.stderr)
    return rows


def fetch_index() -> dict | None:
    """ดึงดัชนี SET ถ้า Yahoo ให้ข้อมูลแถวเดียว จะลองหาราคาปิดวันก่อนจาก fast_info"""
    import yfinance as yf

    try:
        t = yf.Ticker(INDEX_TICKER)
        h = t.history(period="3mo", auto_adjust=False).dropna(subset=["Close"])
        print(f"ดัชนี {INDEX_TICKER}: ได้ {len(h)} แถว\n{h.tail(3)}", file=sys.stderr)
        if len(h) < 1:
            return None
        last = h.iloc[-1]
        close = float(last["Close"])
        prev = float(h.iloc[-2]["Close"]) if len(h) >= 2 else None
        if prev is None:
            try:
                p = float(t.fast_info["previous_close"])
                prev = p if ok(p) and p > 0 and p != close else None
            except Exception as e:
                print("fast_info ใช้ไม่ได้:", repr(e), file=sys.stderr)
        return {
            "date": h.index[-1].date(), "close": close,
            "chg": close - prev if prev else None,
            "pct": (close / prev - 1) * 100 if prev else None,
            "high": float(last["High"]), "low": float(last["Low"]), "prev": prev,
        }
    except Exception as e:  # ดัชนีเป็นข้อมูลเสริม ไม่ให้ทั้งหน้าล้มเพราะส่วนนี้
        print("คำเตือน: ดึงดัชนีไม่ได้:", repr(e), file=sys.stderr)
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
        if idx["chg"] is not None:
            c = cls(idx["chg"])
            pill = (f'<span class="pill {"down" if c == "d" else "up"} mono">'
                    f'{sign(idx["chg"])}{abs(idx["chg"]):,.2f} ({sign(idx["pct"])}{abs(idx["pct"]):.2f}%)</span>')
        else:
            pill = ""
        parts = [f'ราคาปิด {thai_date(idx["date"])}']
        if ok(idx["high"]) and ok(idx["low"]):
            parts.append(f'สูงสุด {idx["high"]:,.2f} · ต่ำสุด {idx["low"]:,.2f}')
        if idx["prev"]:
            parts.append(f'ปิดวันก่อน {idx["prev"]:,.2f}')
        meta = " · ".join(parts)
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
