#!/usr/bin/env python3
"""สร้างหน้าเว็บ SET Monitor จาก Yahoo Finance (yfinance) + หัวข้อข่าวหุ้นไทยจาก Google News RSS

ใช้งาน:  python update_site.py
ผลลัพธ์: site/index.html, site/articles/, site/admin/, site/robots.txt, site/sitemap.xml
ถ้าข้อมูลหุ้นไม่ครบหรือดึงไม่ได้ สคริปต์จะจบด้วย exit code 1 เพื่อไม่ให้เผยแพร่หน้าที่ผิดพลาด
(ข่าวเป็นข้อมูลเสริม ถ้าโหลดไม่ได้ หน้าเว็บยังสร้างได้ตามปกติ)
"""
import html
import json
import os
import re
import shutil
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
TZ = ZoneInfo("Asia/Bangkok")
MIN_STOCKS = 20          # ต้องมีข้อมูลอย่างน้อยกี่ตัว จึงจะถือว่าดึงสำเร็จ
TOP_N = 10
INDEX_TICKER = "^SET.BK"
CLOSE_HOUR = 17          # ถือว่าราคาของวันนั้นเป็น "ราคาปิด" ตั้งแต่ 17:00 น. (ใช้กับสรุปตลาด, Top 10, ดัชนี)
CUTOFF: date | None = None  # ตัดแถวข้อมูลของวันที่ยังไม่ถึง 17:00 ออก (ตั้งค่าใน main)


def close_cutoff(now: datetime) -> date:
    """ก่อน 17:00 น. ใช้ได้เฉพาะข้อมูลถึงเมื่อวาน หลัง 17:00 น. ใช้ข้อมูลของวันนี้ได้"""
    return now.date() if now.hour < CLOSE_HOUR else now.date() + timedelta(days=1)


def closed_only(d):
    """ตัดแถวที่ยังไม่ใช่ราคาปิด (ข้อมูลระหว่างวันของวันนี้) ออกจากตาราง yfinance"""
    if CUTOFF is None or d is None or not len(d):
        return d
    return d[[ix.date() < CUTOFF for ix in d.index]]
SITE_NAME = "SET Monitor"
HOME_TITLE = "ดัชนี SET วันนี้ สรุปตลาดหุ้นไทย หุ้นเด่น และข่าวหุ้น"
SITE_AUTHOR = "ทีมงาน SET Monitor"  # ชื่อผู้จัดทำที่แสดงใต้ตัวเลขดัชนีและใน schema


def org_ld(base: str) -> dict:
    """schema Organization ของเว็บ ใช้ @id เดียวกันทุกหน้าเพื่อให้ Google รู้ว่าเป็นผู้เผยแพร่รายเดียวกัน"""
    if not base:
        return {"@type": "Organization", "name": SITE_NAME}
    return {"@type": "Organization", "@id": base + "#organization", "name": SITE_NAME,
            "alternateName": SITE_AUTHOR, "url": base, "description": HOME_DESC,
            "logo": {"@type": "ImageObject", "url": base + "images/icon-512.png", "width": 512, "height": 512},
            "publishingPrinciples": base + "about/"}
HOME_DESC = ("ดัชนี SET ระหว่างวัน หุ้นมูลค่าซื้อขายสูงสุด สรุปตลาดหุ้นไทยทุกวันทำการ ข่าวหุ้น "
             "และเครื่องคิดเลขการลงทุน ใช้ฟรี")
NEWS_PER_CAT = 5          # จำนวนข่าวต่อหมวดในหน้าแรก (การ์ดเล็กแยกหมวด)
NEWS_PER_PAGE = 20        # หน้ารวมข่าวทั้งหมด: จำนวนข่าวต่อหน้า (หน้า 2 ขึ้นไปอยู่ที่ /ข่าวหุ้นไทย/page/2/)
LATEST_N = 8              # จำนวนข่าวล่าสุดรวมทุกหมวดบนหน้าแรก (ข่าวเด่น 1 + การ์ดเล็ก 2 + รายการ 5)
ARCHIVE_N = 20            # จำนวนข่าวต่อหมวดในหน้า "อ่านข่าวเพิ่มเติม"
MAX_TITLE = 90           # ตัดหัวข้อข่าวที่ยาวเกินกี่ตัวอักษร เพื่อให้การ์ดแต่ละหมวดสูงใกล้เคียงกัน
SKIP_SOURCES = {"facebook", "youtube", "tiktok", "instagram", "x", "twitter"}  # โพสต์โซเชียลมักยาวและไม่ใช่ข่าว
# (slug, ชื่อหมวด, คำค้นข่าว) แก้ไขหรือเพิ่มหมวดได้ตามต้องการ
CATEGORIES = [
    ("market", "ข่าวตลาดหุ้นไทย", "หุ้นไทย SET Index"),
    ("earnings", "งบการเงินและผลประกอบการ", "งบการเงิน ผลประกอบการ หุ้นไทย"),
    ("dividend", "เงินปันผลและ XD", "ปันผล XD หุ้นไทย"),
    ("ipo", "IPO และหุ้นเข้าใหม่", "IPO หุ้นไทย"),
    ("analyst", "บทวิเคราะห์และแนวโน้ม", "แนวรับ แนวต้าน หุ้นไทย"),
    ("macro", "เศรษฐกิจและปัจจัยต่างประเทศ", "เฟด น้ำมัน ค่าเงินบาท หุ้นไทย"),
]
# ชื่อหมวดแบบสั้น ใช้บนปุ่มหมวดในมือถือ (จัดเป็น 2 คอลัมน์ให้พอดี) หมวดที่ไม่มีในนี้จะใช้ชื่อเต็ม
CAT_SHORT = {
    "market": "ตลาดหุ้นไทย", "earnings": "งบการเงิน", "dividend": "ปันผลและ XD",
    "ipo": "IPO หุ้นใหม่", "analyst": "บทวิเคราะห์", "macro": "เศรษฐกิจต่างประเทศ",
}
THAI_URLS = True         # True: /ข่าวหุ้นไทย/ตลาดหุ้น/  False: /news/market/ (ถ้าโฮสต์มีปัญหากับ URL ภาษาไทย)
NEWS_DIR = {True: "ข่าวหุ้นไทย", False: "news"}
THAI_PATH = {
    "market": "ตลาดหุ้น",
    "earnings": "งบการเงิน-ผลประกอบการ",
    "dividend": "เงินปันผล-xd",
    "ipo": "ipo-หุ้นเข้าใหม่",
    "analyst": "วิเคราะห์หุ้น-แนวรับ-แนวต้าน",
    "macro": "เศรษฐกิจ-ปัจจัยต่างประเทศ",
}
FAQ = [
    ("ตลาดหุ้นไทยเปิดซื้อขายกี่โมง?",
     "วันทำการแบ่งเป็น 2 รอบ ประมาณ 10:00–12:30 น. และ 14:30–16:30 น. มีช่วงเปิดและปิดการซื้อขายเพิ่มเติม และหยุดตามวันหยุดราชการ"),
    ("หุ้นไทยขึ้นหรือลงได้สูงสุดวันละเท่าไร?",
     "หุ้นส่วนใหญ่ขึ้นหรือลงได้ไม่เกิน 30% จากราคาปิดวันก่อน และราคาขยับเป็นช่วง (ticks) ตามระดับราคา"),
    ("ซื้อขายหุ้นไทยขั้นต่ำกี่หุ้น?",
     "โดยทั่วไปซื้อขายครั้งละ 100 หุ้น (1 board lot) ส่วนจำนวนน้อยกว่านั้นซื้อขายในกระดานแยก"),
    ("ดัชนี SET, SET50, SET100 และ mai ต่างกันอย่างไร?",
     "SET ครอบคลุมหุ้นทั้งตลาด SET50 และ SET100 วัดหุ้นขนาดใหญ่ที่มีสภาพคล่อง ส่วน mai คือตลาดของบริษัทขนาดเล็กที่กำลังเติบโต"),
    ("มือใหม่เริ่มซื้อหุ้นไทยต้องทำอย่างไร?",
     "เปิดบัญชีซื้อขายหุ้นกับบริษัทหลักทรัพย์ (โบรกเกอร์) ด้วยบัตรประชาชนและบัญชีธนาคาร ทำแบบประเมินความเสี่ยง "
     "แล้วเริ่มจากบัญชีเงินสด (Cash Balance) ซึ่งต้องฝากเงินก่อนซื้อ เหมาะกับผู้เริ่มต้นที่สุด"),
    ("ซื้อหุ้นแล้วต้องจ่ายเงินเมื่อไร?",
     "ตลาดหุ้นไทยชำระราคาแบบ T+2 คือชำระเงินและรับหุ้นภายใน 2 วันทำการหลังวันที่ซื้อขาย"),
    ("ค่าธรรมเนียมซื้อขายหุ้นไทยเท่าไร?",
     "ค่าคอมมิชชันซื้อขายออนไลน์ทั่วไปประมาณ 0.15% ของมูลค่าซื้อขายบวก VAT 7% อัตราจริงแตกต่างตามโบรกเกอร์ "
     "ลองคำนวณกำไรสุทธิได้ที่เครื่องคิดเลขผลตอบแทนหุ้นในหน้านี้"),
    ("P/E และอัตราเงินปันผลบอกอะไร?",
     "P/E คือราคาหุ้นหารกำไรต่อหุ้น บอกว่าผู้ลงทุนจ่ายกี่บาทเพื่อกำไร 1 บาท ส่วนอัตราเงินปันผลคือเงินปันผลต่อปีเทียบกับราคาหุ้น"),
    ("XD คืออะไร?",
     "XD (Excluding Dividend) คือวันที่ผู้ซื้อหุ้นจะไม่ได้สิทธิรับเงินปันผลรอบนั้นแล้ว ต้องถือหุ้นก่อนวัน XD จึงจะได้สิทธิ"),
]
TH_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
             "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]


def thai_date(d: date) -> str:
    return f"{d.day} {TH_MONTHS[d.month - 1]} {d.year}"


def ok(x) -> bool:
    return x is not None and x == x  # ไม่ใช่ None และไม่ใช่ NaN


def esc(t: str) -> str:
    return html.escape(t, quote=True)


def page_dir(slug: str) -> tuple[str, str]:
    return (NEWS_DIR[True], THAI_PATH[slug]) if THAI_URLS else (NEWS_DIR[False], slug)


def all_news_url() -> str:
    """หน้ารวมข่าวทุกหมวด เช่น /ข่าวหุ้นไทย/ (เข้ารหัสเปอร์เซ็นต์แล้ว)"""
    return urllib.parse.quote(NEWS_DIR[THAI_URLS]) + "/"


def chip_label(slug: str, name: str) -> str:
    """ข้อความบนปุ่มหมวด: ชื่อเต็มบนจอใหญ่ ชื่อสั้นบนมือถือ"""
    short = CAT_SHORT.get(slug)
    if not short or short == name:
        return esc(name)
    return f'<span class="cl">{esc(name)}</span><span class="cs" aria-hidden="true">{esc(short)}</span>'


def rel_url(slug: str) -> str:
    """เส้นทางของหน้าหมวดข่าวเทียบกับรากเว็บ (เข้ารหัสเปอร์เซ็นต์แล้ว) เช่น %E0%B8%82.../..../"""
    d, p = page_dir(slug)
    return f"{urllib.parse.quote(d)}/{urllib.parse.quote(p)}/"


def footer_nav(prefix: str, news: list[dict]) -> str:
    """ลิงก์ท้ายเว็บ แบ่งเป็นกลุ่ม"""
    groups = [
        ("ตลาดหุ้นวันนี้", [(prefix, "หน้าแรก"), (prefix + "#summary", "สรุปตลาดวันนี้"),
                            (prefix + "#stocks", "10 อันดับมูลค่าซื้อขาย"), (prefix + "#indices", "ดัชนีตลาด"),
                            (prefix + "summary/", "สรุปตลาดย้อนหลัง")]),
        ("ข่าวหุ้น", [(prefix + "#news", "ข่าวหุ้นไทยล่าสุด"), (prefix + all_news_url(), "ข่าวหุ้นทั้งหมด")]
                     + [(prefix + rel_url(c["slug"]), c["name"]) for c in news if c["items"]]),
        ("เครื่องมือ", [(prefix + "stock-return-calculator/", "คำนวณผลตอบแทนหุ้น"),
                       (prefix + "savings-calculator/", "คำนวณเงินออม"), (prefix + "search/", "ค้นหาในเว็บ")]),
        ("ความรู้และข้อมูล", [(prefix + "articles/", "บทความ"), (prefix + "#guide", "คำถามที่พบบ่อย"),
                             (prefix + "about/", "เกี่ยวกับเรา")]),
    ]
    cols = "".join(f'<div><p class="fh">{esc(g)}</p><ul>'
                   + "".join(f'<li><a href="{esc(h)}">{esc(t)}</a></li>' for h, t in links) + "</ul></div>"
                   for g, links in groups)
    return f'<nav class="footnav" aria-label="ลิงก์สำคัญ">{cols}</nav>'


# ---------------------------------------------------------------- หุ้น
SET_LIST_URL = "https://www.set.or.th/dat/eod/listedcompany/static/listedCompanies_en_US.xls"
SYM_RE = re.compile(r"^[A-Z0-9&\-]{1,12}$")


def fetch_set_list() -> list[str]:
    """โหลดรายชื่อบริษัทจดทะเบียนจาก SET (ตลาด SET และ mai เหมือนที่ Yahoo Finance มี) คืนค่า [] ถ้าทำไม่ได้
    ตั้ง MARKETS=SET ถ้าต้องการเฉพาะตลาด SET"""
    markets = {m.strip().upper() for m in os.environ.get("MARKETS", "SET,MAI").split(",") if m.strip()}
    import io
    import urllib.request

    import pandas as pd
    try:
        req = urllib.request.Request(SET_LIST_URL, headers={"User-Agent": "Mozilla/5.0"})
        raw = urllib.request.urlopen(req, timeout=60).read()
        if raw[:200].lstrip().lower().startswith((b"<", b"\xef\xbb\xbf<")):  # ไฟล์ .xls ที่จริงเป็น HTML
            tables = pd.read_html(io.StringIO(raw.decode("utf-8", "ignore")))
        else:
            tables = [pd.read_excel(io.BytesIO(raw), header=None)]
        best: list[str] = []
        for t in tables:
            t = t.fillna("").map(lambda v: str(v).strip())
            t = pd.concat([pd.DataFrame([[str(c).strip() for c in t.columns]]), t.set_axis(range(t.shape[1]), axis=1)],
                          ignore_index=True)  # รวมแถวหัวคอลัมน์ที่ read_html แยกไว้
            for r in range(min(len(t), 15)):  # หาแถวหัวตารางที่มีคำว่า Symbol
                hdr = [str(c).strip().lower() for c in t.iloc[r]]
                if "symbol" not in hdr:
                    continue
                body = t.iloc[r + 1:]
                col = body.iloc[:, hdr.index("symbol")].str.strip().str.upper()
                mk = next((i for i, h in enumerate(hdr) if h == "market"), None)
                if mk is not None:
                    col = col[body.iloc[:, mk].str.strip().str.upper().isin(markets)]
                syms = [x for x in col if SYM_RE.match(x)]
                if len(syms) > len(best):
                    best = syms
        return list(dict.fromkeys(best))
    except Exception as e:
        print("คำเตือน: โหลดรายชื่อหุ้นจาก SET ไม่ได้:", repr(e), file=sys.stderr)
        return []


# ชื่อบริษัทสำหรับตาราง Top 10 (เก็บไว้ใน data/names.json ให้รอบที่ดึงไม่ได้ยังมีชื่อแสดง)
NAMES_FILE = ROOT / "data" / "names.json"
SET_LIST_TH = SET_LIST_URL.replace("_en_US", "_th_TH")
NAMES: dict[str, str] = {}
INDUSTRIES: dict[str, str] = {}  # ชื่อย่อ -> กลุ่มอุตสาหกรรม (เก็บใน data/industries.json)
IND_FILE = ROOT / "data" / "industries.json"
IND_TH = [("agro", "เกษตรและอาหาร"), ("consumer", "สินค้าอุปโภคบริโภค"), ("financ", "ธุรกิจการเงิน"),
          ("industrial", "สินค้าอุตสาหกรรม"), ("property", "อสังหาฯ และก่อสร้าง"), ("resource", "ทรัพยากร"),
          ("service", "บริการ"), ("tech", "เทคโนโลยี")]
IND_SHORT = {"เกษตรและอุตสาหกรรมอาหาร": "เกษตรและอาหาร", "อสังหาริมทรัพย์และก่อสร้าง": "อสังหาฯ และก่อสร้าง"}
IND_LAST: dict[str, str] = {}  # กลุ่มอุตสาหกรรมที่อ่านได้จากไฟล์รายชื่อรอบล่าสุด


def industry_th(v: str) -> str:
    v = re.sub(r"\s+", " ", str(v)).strip()
    low = v.lower()
    for k, th in IND_TH:
        if k in low:
            return th
    return IND_SHORT.get(v, v)


def fetch_company_names() -> dict[str, str]:
    """ชื่อบริษัทจากไฟล์รายชื่อของ SET (ภาษาไทยก่อน ถ้าไม่ได้ใช้ภาษาอังกฤษ)"""
    import io
    import urllib.request

    import pandas as pd
    sym_h, name_h = ("symbol", "หลักทรัพย์", "ชื่อย่อ", "ชื่อย่อหลักทรัพย์"), ("company", "company name", "บริษัท", "ชื่อบริษัท")
    ind_h = ("industry", "กลุ่มอุตสาหกรรม")
    best: dict[str, str] = {}
    for url in (SET_LIST_TH, SET_LIST_URL):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            raw = urllib.request.urlopen(req, timeout=60).read()
            if raw[:200].lstrip().lower().startswith((b"<", b"\xef\xbb\xbf<")):
                tables = pd.read_html(io.StringIO(raw.decode("utf-8", "ignore")))
            else:
                tables = [pd.read_excel(io.BytesIO(raw), header=None)]
            out: dict[str, str] = {}
            for t in tables:
                t = t.fillna("").map(lambda v: str(v).strip())
                t = pd.concat([pd.DataFrame([[str(c).strip() for c in t.columns]]),
                               t.set_axis(range(t.shape[1]), axis=1)], ignore_index=True)
                for r in range(min(len(t), 15)):
                    hdr = [str(c).strip().lower() for c in t.iloc[r]]
                    si = next((i for i, h in enumerate(hdr) if h in sym_h), None)
                    ni = next((i for i, h in enumerate(hdr) if h in name_h), None)
                    ii = next((i for i, h in enumerate(hdr) if h in ind_h), None)
                    if si is None or ni is None:
                        continue
                    for _, row in t.iloc[r + 1:].iterrows():
                        s, n = str(row[si]).strip().upper(), str(row[ni]).strip()
                        if SYM_RE.match(s) and n:
                            out[s] = re.sub(r"\s+", " ", n)
                            if ii is not None and str(row[ii]).strip() and s not in IND_LAST:
                                IND_LAST[s] = industry_th(row[ii])
                    break
            if len(out) >= 100 and not best:
                print(f"ชื่อบริษัท {len(out)} รายการจาก {url.rsplit('/', 1)[-1]}", file=sys.stderr)
                best = out
            if best and len(IND_LAST) >= 100:  # มีทั้งชื่อและกลุ่มอุตสาหกรรมแล้ว
                break
        except Exception as e:
            print(f"คำเตือน: โหลดชื่อบริษัทจาก {url.rsplit('/', 1)[-1]} ไม่ได้: {e!r}", file=sys.stderr)
    if IND_LAST:
        print(f"กลุ่มอุตสาหกรรม {len(IND_LAST)} รายการ", file=sys.stderr)
    return best


def load_names(fetch: bool) -> dict[str, str]:
    try:
        names = json.loads(NAMES_FILE.read_text(encoding="utf-8"))
    except Exception:
        names = {}
    if fetch:
        new = fetch_company_names()
        if new:
            merged = {**names, **new}
            if merged != names:
                NAMES_FILE.parent.mkdir(exist_ok=True)
                NAMES_FILE.write_text(json.dumps(dict(sorted(merged.items())), ensure_ascii=False, indent=0),
                                      encoding="utf-8")
            names = merged
    global INDUSTRIES
    try:
        INDUSTRIES = json.loads(IND_FILE.read_text(encoding="utf-8"))
    except Exception:
        INDUSTRIES = {}
    if IND_LAST:
        merged = {**INDUSTRIES, **IND_LAST}
        if merged != INDUSTRIES:
            IND_FILE.parent.mkdir(exist_ok=True)
            IND_FILE.write_text(json.dumps(dict(sorted(merged.items())), ensure_ascii=False, indent=0), encoding="utf-8")
        INDUSTRIES = merged
    return names


def short_name(n: str) -> str:
    """ตัดคำนำหน้าและคำต่อท้ายที่ยาว เช่น บริษัท ... จำกัด (มหาชน)"""
    n = re.sub(r"^บริษัท\s*", "", n)
    n = re.sub(r"\s*จำกัด\s*\(มหาชน\)\s*$|\s*(public company limited|pcl\.?|public co\.?,? ltd\.?)\s*$", "", n, flags=re.I)
    return n.strip()


def set100_pool(fresh: list[dict]) -> tuple[list[dict], bool]:
    """หุ้นใน SET100 (ตาม symbols.txt) ที่มีข้อมูลวันล่าสุด; ถ้าน้อยกว่า 20 ตัวใช้ทั้งหมดแทน"""
    names = set()
    for line in (ROOT / "symbols.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip().upper()
        if line:
            names.add(line)
    pool = [r for r in fresh if r["symbol"] in names]
    return (pool, True) if len(pool) >= 20 else (fresh, False)


def load_symbols() -> list[str]:
    if os.environ.get("ALL_SET", "1") != "0":
        full = fetch_set_list()
        if len(full) >= 300:
            print(f"ใช้รายชื่อหุ้นทั้งตลาด SET และ mai จาก set.or.th {len(full)} ตัว", file=sys.stderr)
            return full
        # โหลดรายชื่อจาก set.or.th ไม่ได้ (เกิดเป็นครั้งคราว) ใช้รายชื่อทั้งตลาดที่เก็บไว้จากรอบก่อนใน data/names.json
        try:
            saved = [k for k in json.loads(NAMES_FILE.read_text(encoding="utf-8")) if SYM_RE.match(k)]
        except Exception:
            saved = []
        if len(saved) >= 300:
            print(f"รายชื่อจาก SET ได้ {len(full)} ตัว ใช้รายชื่อที่เก็บไว้ใน data/names.json {len(saved)} ตัวแทน",
                  file=sys.stderr)
            return saved
        print(f"รายชื่อจาก SET ได้ {len(full)} ตัว (น้อยเกินไป) ใช้ symbols.txt แทน", file=sys.stderr)
    out = []
    for line in (ROOT / "symbols.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip().upper()
        if line:
            out.append(line)
    return list(dict.fromkeys(out))


def parse_stock(symbol: str, d, cut: bool = True) -> dict | None:
    cols = [c for c in ("High", "Low", "Close", "Volume") if c in d.columns]
    d = d[cols].dropna(subset=["Close", "Volume"])
    if cut:
        d = closed_only(d)
    if len(d) < 2:
        return None
    last, prev = d.iloc[-1], d.iloc[-2]
    if float(last["Volume"]) <= 0:
        return None
    close, pclose = float(last["Close"]), float(prev["Close"])
    # ราคาเฉลี่ยโดยประมาณของวัน (สูง+ต่ำ+ปิด)/3 ใกล้มูลค่าซื้อขายจริงกว่าใช้ราคาปิดอย่างเดียว
    hi, lo = float(last.get("High", close) or close), float(last.get("Low", close) or close)
    avg = (hi + lo + close) / 3 if hi >= lo > 0 else close
    return {
        "symbol": symbol,
        "date": d.index[-1].date(),
        "close": close,
        "chg": close - pclose,
        "pct": (close / pclose - 1) * 100,
        "value": avg * float(last["Volume"]) / 1e6,  # ล้านบาท (ค่าประมาณ)
        "vol": float(last["Volume"]),
        "pvalue": typical(prev) * float(prev["Volume"]) / 1e6 if ok(prev["Volume"]) else None,  # มูลค่าวันก่อน
    }


def typical(r) -> float:
    """ราคาเฉลี่ยโดยประมาณของแถวข้อมูลรายวัน (สูง+ต่ำ+ปิด)/3"""
    c = float(r["Close"])
    hi, lo = float(r.get("High", c) or c), float(r.get("Low", c) or c)
    return (hi + lo + c) / 3 if hi >= lo > 0 else c


def fetch_stocks(symbols: list[str], cut: bool = True, retry: bool = True) -> list[dict]:
    import time

    import yfinance as yf

    # threads=False เลี่ยงข้อผิดพลาด "database is locked" ของแคช yfinance
    rows, missing = [], []
    BATCH = 80
    for i in range(0, len(symbols), BATCH):
        chunk = symbols[i:i + BATCH]
        df = None
        for attempt in range(3):
            try:
                df = yf.download([s + ".BK" for s in chunk], period="10d", interval="1d", group_by="ticker",
                                 auto_adjust=False, progress=False, threads=False)
                if df is not None and not df.empty:
                    break
            except Exception as e:
                print(f"คำเตือน: ชุดที่ {i // BATCH + 1} ครั้งที่ {attempt + 1}: {e!r}", file=sys.stderr)
            time.sleep(3)
        for s in chunk:
            r = None
            try:
                if df is not None and not df.empty:
                    r = parse_stock(s, df[s + ".BK"] if len(chunk) > 1 else df, cut)
            except Exception:
                r = None
            if r:
                rows.append(r)
            else:
                missing.append(s)
        time.sleep(1)
    if not rows:
        raise RuntimeError("Yahoo Finance ไม่ส่งข้อมูลกลับมา")
    print(f"ดึงสำเร็จ {len(rows)} ตัว ขาด {len(missing)} ตัว", file=sys.stderr)
    if not retry:  # รอบระหว่างวันไม่ลองซ้ำ เพื่อให้จบเร็ว
        missing = []
    if len(missing) > 60:  # ตัวที่ขาดมาก (มักเป็นหุ้นพักการซื้อขาย) ไม่ลองซ้ำทีละตัว ประหยัดเวลา
        missing = missing[:60]
    for s in missing:  # ลองดึงตัวที่ขาดซ้ำทีละตัว
        for attempt in range(2):
            try:
                h = yf.Ticker(s + ".BK").history(period="10d", auto_adjust=False)
                r = parse_stock(s, h, cut)
                if r:
                    rows.append(r)
                    break
            except Exception as e:
                print(f"คำเตือน: {s} ลองครั้งที่ {attempt + 1} ไม่สำเร็จ: {e!r}", file=sys.stderr)
            time.sleep(1)
        else:
            print(f"ข้าม {s}: ไม่มีข้อมูล", file=sys.stderr)
    return rows


def load_indices() -> list[tuple[str, str]]:
    out = []
    for line in (ROOT / "indices.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if "," in line:
            label, tk = (x.strip() for x in line.split(",", 1))
            if label and tk:
                out.append((label, tk))
    return out or [("SET", INDEX_TICKER)]


def fetch_indices() -> list[dict]:
    """ดึงดัชนีจาก Yahoo ตามรายการใน indices.txt ตัวที่ไม่มีข้อมูลจะถูกข้าม
    ถ้าได้แถวเดียว จะแสดงเฉพาะราคาปิด (ไม่เดาค่าเปลี่ยนแปลง)"""
    import yfinance as yf

    out = []
    for label, tk in load_indices():
        try:
            h = closed_only(yf.Ticker(tk).history(period="3mo", auto_adjust=False).dropna(subset=["Close"]))
        except Exception as e:  # ดัชนีเป็นข้อมูลเสริม ไม่ให้ทั้งหน้าล้มเพราะส่วนนี้
            print(f"คำเตือน: ดึงดัชนี {label} ({tk}) ไม่ได้: {e!r}", file=sys.stderr)
            continue
        print(f"ดัชนี {label} ({tk}): ได้ {len(h)} แถว", file=sys.stderr)
        if label == "SET" and len(h):
            print(h.tail(3), file=sys.stderr)
        if len(h) < 1:
            continue
        last = h.iloc[-1]
        close = float(last["Close"])
        prev = float(h.iloc[-2]["Close"]) if len(h) >= 2 else None
        prev_date = h.index[-2].date() if len(h) >= 2 else None
        out.append({
            "label": label, "date": h.index[-1].date(), "close": close,
            "chg": close - prev if prev else None,
            "pct": (close / prev - 1) * 100 if prev else None,
            "high": float(last["High"]), "low": float(last["Low"]), "prev": prev, "prev_date": prev_date,
        })
    return out


def fetch_live_set() -> dict | None:
    """ราคาดัชนี SET ล่าสุด (ระหว่างวัน) สำหรับส่วนหัว ดึงทุกรอบรวมถึงรอบ 10 นาที"""
    import yfinance as yf

    t = yf.Ticker(INDEX_TICKER)
    d = t.history(period="5d", interval="1d", auto_adjust=False).dropna(subset=["Close"])
    if not len(d):
        return None
    last, day = d.iloc[-1], d.index[-1].date()
    price, ts, spark = float(last["Close"]), None, []
    try:
        m = t.history(period="1d", interval="1m", auto_adjust=False).dropna(subset=["Close"])
        if len(m) and m.index[-1].date() == day:
            price = float(m["Close"].iloc[-1])
            ts = m.index[-1].to_pydatetime().astimezone(TZ)
            # จุดสำหรับกราฟเส้นในส่วนหัว: เก็บทุก 5 นาที และจุดล่าสุดเสมอ
            for i, (k, v) in enumerate(m["Close"].items()):
                tt = k.to_pydatetime().astimezone(TZ)
                if tt.minute % 5 == 0 or i == len(m) - 1:
                    spark.append((tt.hour * 60 + tt.minute, float(v)))
    except Exception as e:
        print("คำเตือน: ดึงราคาระหว่างวันไม่ได้ ใช้ราคารายวันแทน:", repr(e), file=sys.stderr)
    prev = float(d.iloc[-2]["Close"]) if len(d) >= 2 else None
    if prev is None:  # Yahoo มักให้ข้อมูลรายวันของดัชนีไทยแค่วันล่าสุด
        prev = index_prev_close(t, day)
    hi, lo = float(last["High"]), float(last["Low"])
    op = float(last["Open"]) if "Open" in last and ok(last["Open"]) and float(last["Open"]) > 0 else None
    print(f"SET ล่าสุด {price:,.2f} วันที่ {day} เวลา {ts}", file=sys.stderr)
    return {"label": "SET", "date": day, "close": price, "time": ts, "prev": prev, "spark": spark,
            "open": op, "series": fetch_set_series(t),
            "high": max(hi, price) if ok(hi) else None, "low": min(lo, price) if ok(lo) else None,
            "chg": price - prev if prev else None, "pct": (price / prev - 1) * 100 if prev else None}


def index_prev_close(t, day: date) -> float | None:
    """ราคาปิดวันทำการก่อนหน้าของดัชนี (ตัวเลขเดียวกับที่ Yahoo ใช้คำนวณส่วนต่างบนหน้าเว็บ)
    ลองจากข้อมูลประกอบของกราฟ 1 วันก่อน แล้วค่อยใช้ข้อมูลรายชั่วโมงเป็นทางสำรอง"""
    try:
        m = t.history(period="1d", interval="5m", auto_adjust=False).dropna(subset=["Close"])
        meta = t.get_history_metadata() or {}
        if len(m) and m.index[-1].date() == day:
            for k in ("previousClose", "chartPreviousClose"):
                v = meta.get(k)
                if v and ok(v) and float(v) > 0:
                    return float(v)
    except Exception as e:
        print(f"คำเตือน: อ่านราคาปิดวันก่อนจากข้อมูลกราฟไม่ได้: {e!r}", file=sys.stderr)
    try:
        hr = t.history(period="7d", interval="1h", auto_adjust=False).dropna(subset=["Close"])
        last = hr["Close"].groupby(hr.index.date).last()
        prior = [d for d in last.index if d < day]
        if prior:
            return float(last[max(prior)])
    except Exception as e:
        print(f"คำเตือน: อ่านราคาปิดวันก่อนจากข้อมูลรายชั่วโมงไม่ได้: {e!r}", file=sys.stderr)
    return None


def fetch_index_board() -> list[dict]:
    """ตารางดัชนีล่าสุด (ระหว่างวัน) จาก Yahoo ตามรายการใน indices.txt ตัวที่ Yahoo ไม่มีข้อมูลจะถูกข้าม"""
    import yfinance as yf

    out = []
    for label, tk in load_indices():
        t = yf.Ticker(tk)
        try:
            h = t.history(period="5d", auto_adjust=False).dropna(subset=["Close"])
        except Exception as e:
            print(f"คำเตือน: ดึงดัชนี {label} ({tk}) ไม่ได้: {e!r}", file=sys.stderr)
            continue
        if not len(h):
            print(f"ข้ามดัชนี {label} ({tk}): Yahoo ไม่มีข้อมูล", file=sys.stderr)
            continue
        c = float(h["Close"].iloc[-1])
        p = float(h["Close"].iloc[-2]) if len(h) >= 2 else None
        if p is None:  # Yahoo มักให้ข้อมูลรายวันของดัชนีไทยแค่วันล่าสุด จึงใช้ราคาปิดวันก่อนแบบเดียวกับหน้า Yahoo
            p = index_prev_close(t, h.index[-1].date())
        spark = []
        if label in TILE_INDICES:  # กราฟเล็กระหว่างวันของการ์ดดัชนีย่อย
            try:
                m = t.history(period="1d", interval="5m", auto_adjust=False).dropna(subset=["Close"])
                if len(m) and m.index[-1].date() == h.index[-1].date():
                    spark = [(k.hour * 60 + k.minute, float(v)) for k, v in m["Close"].items()]
            except Exception as e:
                print(f"คำเตือน: ดึงกราฟระหว่างวันของ {label} ไม่ได้: {e!r}", file=sys.stderr)
        out.append({"label": label, "date": h.index[-1].date(), "close": c, "spark": spark,
                    "chg": c - p if p else None, "pct": (c / p - 1) * 100 if p else None})
    shown = [f"{i['label']} {i['close']:,.2f} ({'—' if i['chg'] is None else format(i['chg'], '+.2f')})" for i in out]
    print("ตารางดัชนี: " + ", ".join(shown), file=sys.stderr)
    return out


# ---------------------------------------------------------------- ข่าว
def fetch_feed(query: str, days: int = 7) -> list[dict]:
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": query + f" when:{days}d", "hl": "th", "gl": "TH", "ceid": "TH:th"})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; SETMonitorBot/1.0)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        root = ET.fromstring(r.read())
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        src_el = it.find("source")
        source = (src_el.text or "").strip() if src_el is not None else ""
        try:
            dt = parsedate_to_datetime(it.findtext("pubDate")).astimezone(TZ)
        except Exception:
            dt = None
        if source and title.endswith(" - " + source):
            title = title[: -len(source) - 3].rstrip()
        title = " ".join(title.split())
        if source.lower() in SKIP_SOURCES:
            continue
        if len(title) > MAX_TITLE:
            title = title[:MAX_TITLE].rstrip() + "\u2026"
        if title and link.startswith("http"):
            items.append({"title": title, "link": link, "source": source, "dt": dt, "img": feed_image(it)})
    return items


MRSS = "{http://search.yahoo.com/mrss/}"


def feed_image(it) -> str:
    """รูปปกจาก RSS (media:content / media:thumbnail / enclosure / <img> ในคำอธิบาย) ถ้ามี"""
    for tag in (MRSS + "thumbnail", MRSS + "content"):
        for el in it.iter(tag):
            url = el.get("url") or ""
            if url.startswith("https://") and el.get("medium", "image") == "image":
                return url
    enc = it.find("enclosure")
    if enc is not None and (enc.get("type") or "").startswith("image/") and (enc.get("url") or "").startswith("https://"):
        return enc.get("url")
    m = re.search(r'<img[^>]+src="(https://[^"]+)"', it.findtext("description") or "")
    return html.unescape(m.group(1)) if m else ""


def news_thumb(i: dict, slug: str, pre: str) -> str:
    """รูปปกเล็กหน้าข่าว ใช้รูปจากข่าวถ้ามี ไม่มีก็ใช้ภาพประจำหมวดของเว็บ (assets/news/<หมวด>-1..3.svg)"""
    alt = ""  # หัวข้อข่าวอยู่ข้างรูปแล้ว รูปจึงเป็นภาพประกอบ
    if i.get("img"):
        return (f'<img class="nthumb" src="{esc(i["img"])}" alt="{alt}" width="64" height="64" '
                'loading="lazy" decoding="async" referrerpolicy="no-referrer">')
    icon = slug if (ROOT / "assets" / "news" / f"{slug}-1.svg").exists() else "market"
    n = sum(map(ord, i["title"])) % 3 + 1  # สลับโทนสีให้รายการติดกันไม่เหมือนกันทั้งหมด
    return (f'<img class="nthumb" src="{pre}images/news/{icon}-{n}.svg" alt="{alt}" width="64" height="64" '
            'loading="lazy" decoding="async">')


def title_key(title: str) -> str:
    return "".join(title.split(" | ")[0].lower().split())


def fetch_news() -> list[dict]:
    """ข่าวต่อหมวด สูงสุด ARCHIVE_N รายการ เรียงใหม่สุดก่อน ตัดข่าวซ้ำภายในหมวด"""
    oldest = datetime(1970, 1, 1, tzinfo=TZ)
    out = []
    for slug, name, query in CATEGORIES:
        items = []
        for days in (1, 7):  # ข่าว 24 ชม.ล่าสุดก่อน แล้วเติมด้วยข่าว 7 วัน เพราะ Google เรียงตามความเกี่ยวข้อง ไม่ใช่เวลา
            try:
                items += fetch_feed(query, days)
            except Exception as e:
                print(f"คำเตือน: ดึงข่าวหมวด {name} ({days} วัน) ไม่ได้: {e!r}", file=sys.stderr)
        items.sort(key=lambda i: i["dt"] or oldest, reverse=True)
        seen, picked = set(), []
        for i in items:
            k = title_key(i["title"])
            if k in seen:
                continue
            seen.add(k)
            picked.append(i)
            if len(picked) >= ARCHIVE_N:
                break
        out.append({"slug": slug, "name": name, "items": picked})
    return out


def latest_news(news: list[dict], n: int = LATEST_N) -> list[dict]:
    """ข่าวใหม่สุด n รายการ รวมจากทุกหมวด เรียงตามเวลา ไม่ซ้ำกัน (เก็บหมวดของข่าวไว้ใช้แสดงป้ายหมวด)"""
    oldest = datetime(1970, 1, 1, tzinfo=TZ)
    pool = [dict(i, cat=c["slug"], cat_name=c["name"]) for c in news for i in c["items"]]
    pool.sort(key=lambda i: i["dt"] or oldest, reverse=True)
    seen, out = set(), []
    for i in pool:
        k = title_key(i["title"])
        if k in seen:
            continue
        seen.add(k)
        out.append(i)
        if len(out) >= n:
            break
    return out


def home_view(news: list[dict], skip: set | None = None) -> list[dict]:
    """มุมมองหน้าแรก: หมวดละ NEWS_PER_CAT ข่าว ไม่ซ้ำกันข้ามหมวด และไม่ซ้ำกับคอลัมน์ข่าวล่าสุด (skip)"""
    seen, out = set(skip or ()), []
    for c in news:
        picked = []
        for i in c["items"]:
            k = title_key(i["title"])
            if k in seen:
                continue
            seen.add(k)
            picked.append(i)
            if len(picked) >= NEWS_PER_CAT:
                break
        out.append({"slug": c["slug"], "name": c["name"], "items": picked, "total": len(c["items"])})
    return out


def news_when(i: dict) -> str:
    if not i["dt"]:
        return ""
    d = i["dt"]
    return f'<time datetime="{d.isoformat()}">{thai_date(d.date())} {d.strftime("%H:%M")} น.</time>'


def hero_img(i: dict, slug: str, eager: bool = False) -> str:
    """รูปปก 16:9 ใช้รูปจากข่าวถ้ามี ไม่มีก็ใช้ภาพประจำหมวดวางกลางบนพื้นเบลอสีเดียวกัน"""
    load = 'loading="eager" fetchpriority="high"' if eager else 'loading="lazy"'
    if i.get("img"):
        return (f'<img class="nhero" src="{esc(i["img"])}" alt="" width="640" height="360" {load} '
                'decoding="async" referrerpolicy="no-referrer">')
    src = re.search(r'src="([^"]+)"', news_thumb(i, slug, "")).group(1)
    return (f'<div class="nhero nfb" style="background-image:url(\'{src}\')">'
            f'<img src="{src}" alt="" width="64" height="64" decoding="async" {load}></div>')


def render_latest(latest: list[dict]) -> str:
    """กล่องข่าวล่าสุดหน้าแรก: ซ้าย = ข่าวเด่น 1 + การ์ดเล็ก 2 / ขวา = รายการข่าวพร้อมรูปเล็ก"""
    def body(i: dict) -> str:
        meta = " · ".join(x for x in (esc(i["source"]), news_when(i)) if x)
        return (f'<a class="ntag" href="{rel_url(i["cat"])}">{esc(i["cat_name"])}</a>'
                f'<a class="nt" href="{esc(i["link"])}" target="_blank" rel="noopener nofollow">{esc(i["title"])}</a>'
                f'<span class="meta">{meta}</span>')
    lead, cards, rest = latest[:1], latest[1:3], latest[3:]
    left = "".join(f'<article class="nlead">{hero_img(i, i["cat"], True)}<div>{body(i)}</div></article>' for i in lead)
    if cards:
        left += ('<div class="ncards">' + "".join(
            f'<article class="ncard">{hero_img(i, i["cat"])}<div>{body(i)}</div></article>' for i in cards) + "</div>")
    right = "".join(f'<li>{news_thumb(i, i["cat"], "")}<div>{body(i)}</div></li>' for i in rest)
    return (f'<div class="newslatest" id="news-latest"><h3><span>ข่าวล่าสุด</span><small>รวมทุกหมวด</small></h3>'
            f'<div class="nl-body"><div class="nl-main">{left}</div>'
            + (f'<ol class="latest">{right}</ol>' if right else "") + '</div></div>'
            f'<div class="secfoot"><a class="seeall" href="{all_news_url()}">ดูข่าวทั้งหมด</a></div>')


def render_news(news: list[dict], latest: list[dict]) -> tuple[str, str, list[dict]]:
    """ส่วนข่าวหน้าแรก: แถบเมนูหมวด + กล่องข่าวล่าสุดรวมทุกหมวด (ข่าวแยกหมวดอยู่ในหน้าของแต่ละหมวด)"""
    if not latest:
        return "", '<p class="note">ไม่สามารถโหลดหัวข้อข่าวในรอบนี้ จะลองใหม่ในรอบอัปเดตถัดไป</p>', []
    chips = [f'<a class="{"c1" if k % 2 == 0 else "c2"}" href="{rel_url(c["slug"])}">{chip_label(c["slug"], c["name"])}</a>'
             for k, c in enumerate(c for c in news if c["items"])]
    nav = '<nav class="menubar" aria-label="หมวดข่าว">' + "".join(chips) + "</nav>"
    return nav, render_latest(latest), list(latest)


def news_pages(n: int) -> int:
    return max(1, -(-n // NEWS_PER_PAGE))


def all_news_path(page: int = 1) -> str:
    return all_news_url() + (f"page/{page}/" if page > 1 else "")


def news_pager(page: int, pages: int, root: str) -> str:
    """ปุ่มก่อนหน้า/ถัดไป และเลขหน้า ของหน้ารวมข่าว (หน้าตาเดียวกับหน้ารวมบทความ)"""
    if pages <= 1:
        return ""
    href = lambda n: root + all_news_path(n)
    show = sorted({1, pages, page - 1, page, page + 1} & set(range(1, pages + 1)))
    nums, last = [], 0
    for n in show:
        if n - last > 1:
            nums.append('<span class="gap">…</span>')
        nums.append(f'<span aria-current="page">{n}</span>' if n == page else f'<a href="{href(n)}">{n}</a>')
        last = n
    prev = f'<a class="pp" href="{href(page - 1)}" rel="prev">← ใหม่กว่า</a>' if page > 1 else ""
    nxt = f'<a class="pp" href="{href(page + 1)}" rel="next">เก่ากว่า →</a>' if page < pages else ""
    return (f'<nav class="pages" aria-label="เลือกหน้ารายการข่าว">{prev}'
            f'<span class="nums">{"".join(nums)}</span>{nxt}</nav>')


def render_news_page(cat: dict, news: list[dict], now: datetime, base: str, root: str = "../../",
                     page: int = 1) -> str:
    """หน้ารายการข่าวของหมวด หรือหน้ารวมข่าวทุกหมวด (cat["slug"] == "all") ซึ่งแบ่งหน้าละ NEWS_PER_PAGE ข่าว"""
    is_all = cat["slug"] == "all"
    pages = news_pages(len(cat["items"])) if is_all else 1
    start = (page - 1) * NEWS_PER_PAGE if is_all else 0
    shown = cat["items"][start:start + NEWS_PER_PAGE] if is_all else cat["items"]
    tpl = (ROOT / "news_page.html").read_text(encoding="utf-8")
    style = re.search(r"<style>(.*?)</style>", (ROOT / "template.html").read_text(encoding="utf-8"), re.S).group(1)
    visible = [c for c in news if c["items"]]
    cur_all = ' aria-current="page"' if is_all else ""
    chips, tone = [f'<a class="c1 call" href="{root}{all_news_url()}"{cur_all}>ข่าวทั้งหมด</a>'], "c1"
    for k, c in enumerate(visible):
        t = "c1" if k % 2 == 0 else "c2"
        cur = ' aria-current="page"' if c["slug"] == cat["slug"] else ""
        if cur:
            tone = t
        chips.append(f'<a class="{t}" href="{root}{rel_url(c["slug"])}"{cur}>{chip_label(c["slug"], c["name"])}</a>')
    lis = []
    for n, i in enumerate(shown, start + 1):
        when = ""
        if i["dt"]:
            d = i["dt"]
            when = f'<time datetime="{d.isoformat()}">{thai_date(d.date())} {d.strftime("%H:%M")} น.</time>'
        meta = " · ".join(x for x in (esc(i["source"]), when) if x)
        tag = f'<a class="ntag" href="{root}{rel_url(i["cat"])}">{esc(i["cat_name"])}</a>' if is_all else ""
        lis.append(f'<li class="nw"><span class="idx mono">{n:02d}</span>{news_thumb(i, i.get("cat", cat["slug"]), root)}<div>{tag}'
                   f'<a href="{esc(i["link"])}" target="_blank" rel="noopener nofollow">{esc(i["title"])}</a>'
                   f'<span class="meta">{meta}</span></div></li>')
    name, count = cat["name"], len(cat["items"])
    kw = name if "หุ้น" in name else f"{name} หุ้นไทย"
    title = f"{kw} ล่าสุดวันนี้ {thai_date(now.date())}" + (f" หน้า {page}" if page > 1 else "")
    heads = "; ".join(i["title"][:45] for i in shown[:2])
    desc = f"{kw} ล่าสุด: {heads} อัปเดต {thai_date(now.date())} รวม {count} หัวข้อข่าวหุ้นไทย ลิงก์ไปยังสำนักข่าวต้นทาง"
    if len(desc) > 160:
        desc = desc[:157].rstrip() + "…"
    url = (f"{base}{all_news_path(page)}" if is_all else f"{base}{rel_url(cat['slug'])}") if base else ""
    canon = f'<link rel="canonical" href="{esc(url)}">\n<meta property="og:url" content="{esc(url)}">' if url else ""
    graph = [
        {"@type": "CollectionPage", "name": title, "description": desc, "inLanguage": "th",
         "dateModified": now.isoformat(), **({"url": url} if url else {})},
        {"@type": "ItemList", "name": f"{name} ล่าสุด",
         "itemListElement": [{"@type": "ListItem", "position": n + 1, "url": i["link"], "name": i["title"]}
                             for n, i in enumerate(shown, start)]},
    ]
    if base:
        graph.append({"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": SITE_NAME, "item": base},
            {"@type": "ListItem", "position": 2, "name": "ข่าวหุ้น", "item": base + "#news"},
            {"@type": "ListItem", "position": 3, "name": name, "item": url}] if not is_all else [
            {"@type": "ListItem", "position": 1, "name": SITE_NAME, "item": base},
            {"@type": "ListItem", "position": 2, "name": name, "item": url}]})
    ld = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False).replace("<", "\\u003c")
    repl = {
        "STYLE": style, "TITLE": esc(title), "DESC": esc(desc), "CANONICAL": canon, "JSONLD": ld,
        "NAME": esc(name), "ROOT": root, "FOOTER_NAV": footer_nav(root, news), "TONE": tone, "COUNT": str(count), "CHIPS": "".join(chips),
        "LIST": "".join(lis),
        "UPDATED": now.strftime("%d/%m/%Y %H:%M") + " น. (เวลาไทย)",
        "UPDATED_ISO": now.isoformat(timespec="minutes"),
    }
    for k, v in repl.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    pager = news_pager(page, pages, root) if is_all else ""
    if pager:  # ใส่ปุ่มเลือกหน้าต่อจากรายการข่าว
        if '<ol class="archive">' in tpl:
            head, tail = tpl.split('<ol class="archive">', 1)
            body, rest = tail.split("</ol>", 1)
            tpl = head + '<ol class="archive">' + body + "</ol>" + pager + rest
        if page > 1:  # หน้า 2 ขึ้นไปบอกเลขหน้าในหัวข้อและคำอธิบาย
            tpl = tpl.replace(f"{count} ข่าวล่าสุด เรียงใหม่สุดก่อน", f"หน้า {page} จาก {pages} · {count} ข่าวล่าสุด เรียงใหม่สุดก่อน", 1)
    if is_all:  # หน้าแรกของหน้ารวมข่าว ลิงก์หน้าถัดไปให้เครื่องมือค้นหา
        links = ""
        if base and page > 1:
            links += f'<link rel="prev" href="{esc(base + all_news_path(page - 1))}">\n'
        if base and page < pages:
            links += f'<link rel="next" href="{esc(base + all_news_path(page + 1))}">\n'
        if links:
            tpl = tpl.replace("</head>", links + "</head>", 1)
    return tpl


# ---------------------------------------------------------------- บทความ (เขียนผ่าน Decap CMS)
ARTICLES_DIR = ROOT / "content" / "articles"
IMAGES_DIR = ROOT / "content" / "images"
SLUG_OK = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
HOME_ARTICLES = 3        # จำนวนบทความล่าสุดที่แสดงในหน้าแรก
FRONT = re.compile(r"^﻿?---\s*\n(.*?)\n---\s*(?:\n(.*))?$", re.S)


def as_dt(v) -> datetime | None:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=TZ)
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day, tzinfo=TZ)
    if isinstance(v, str) and v.strip():
        try:
            d = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
            return d if d.tzinfo else d.replace(tzinfo=TZ)
        except ValueError:
            return None
    return None


def load_articles(now: datetime) -> list[dict]:
    """อ่านบทความ Markdown จาก content/articles ข้ามฉบับร่าง บทความที่ตั้งเวลาไว้ในอนาคต และไฟล์ที่ข้อมูลไม่ครบ"""
    if not ARTICLES_DIR.is_dir():
        return []
    import markdown
    import yaml

    out, seen = [], set()
    for f in sorted(ARTICLES_DIR.glob("*.md")):
        m = FRONT.match(f.read_text(encoding="utf-8"))
        if not m:
            print(f"คำเตือน: {f.name} ไม่มีส่วนหัว --- จึงข้าม", file=sys.stderr)
            continue
        try:
            meta = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError as e:
            print(f"คำเตือน: อ่านส่วนหัวของ {f.name} ไม่ได้: {e}", file=sys.stderr)
            continue
        if meta.get("draft"):
            continue
        title = str(meta.get("title") or "").strip()
        slug = str(meta.get("slug") or f.stem).strip().lower()
        if not title or not SLUG_OK.match(slug) or slug in seen:
            print(f"คำเตือน: {f.name} ไม่มีหัวข้อ หรือ URL ไม่ถูกต้อง/ซ้ำ ({slug}) จึงข้าม", file=sys.stderr)
            continue
        dt = as_dt(meta.get("date")) or datetime.fromtimestamp(f.stat().st_mtime, TZ)
        dt = dt.astimezone(TZ)
        if dt > now:
            print(f"บทความ {slug} ตั้งเวลาเผยแพร่ {dt:%Y-%m-%d %H:%M} ยังไม่แสดง", file=sys.stderr)
            continue
        body = markdown.markdown(m.group(2) or "", extensions=["extra", "sane_lists"])
        desc = " ".join(str(meta.get("description") or "").split())
        if not desc:
            plain = " ".join(re.sub(r"<[^>]+>", " ", body).split())
            desc = html.unescape(plain)[:155].rstrip()
        tags = meta.get("tags") or []
        if isinstance(tags, str):
            tags = tags.split(",")
        faq = []  # คำถามที่พบบ่อยในส่วนหัวบทความ (faq: - q: ... a: ...) แสดงท้ายบทความ + schema FAQPage
        for x in meta.get("faq") or []:
            if isinstance(x, dict):
                q = " ".join(str(x.get("q") or x.get("question") or "").split())
                ans = " ".join(str(x.get("a") or x.get("answer") or "").split())
                if q and ans:
                    faq.append((q, ans))
        seen.add(slug)
        out.append({"slug": slug, "title": title, "date": dt, "desc": desc, "body": body, "faq": faq,
                    "updated": as_dt(meta.get("updated")),
                    "cover": str(meta.get("cover") or "").strip(),
                    "cover_alt": str(meta.get("cover_alt") or "").strip() or title,
                    "tags": [str(t).strip() for t in tags if str(t).strip()]})
    out.sort(key=lambda a: a["date"], reverse=True)
    print(f"บทความที่เผยแพร่: {len(out)} เรื่อง", file=sys.stderr)
    return out


def media(path: str, prefix: str) -> str:
    """แปลง /images/x.jpg จาก CMS ให้เป็นลิงก์ที่ถูกต้องเทียบกับหน้าที่อยู่ (ใช้ได้ทั้ง github.io และโดเมนของตัวเอง)"""
    return prefix + path[1:] if path.startswith("/images/") else path


# ---- ย่อรูปบทความเป็น WebP อัตโนมัติ (ไฟล์ต้นฉบับใน content/images ยังอยู่เหมือนเดิม)
IMG_CACHE = ROOT / "cache" / "img"  # รูป WebP ที่ย่อแล้ว (แคชไว้ ไม่ต้องย่อใหม่ทุกรอบ)
IMG_WIDTHS = (480, 960, 1440)
IMG_SKIP = ("icon-", "apple-touch-icon", "og-")  # ไอคอนและรูปแชร์โซเชียลใช้ไฟล์เดิม
IMG_INFO: dict[str, dict] = {}  # ชื่อไฟล์ -> {"w","h","set":[(กว้าง, ชื่อไฟล์ webp)]}


def optimize_images() -> None:
    """สร้าง WebP หลายขนาดจากรูปใน content/images ใช้ใน <picture> ของบทความ ถ้าย่อไม่ได้จะใช้รูปเดิม"""
    try:
        from PIL import Image
    except ImportError:
        print("คำเตือน: ไม่มี Pillow จึงไม่ย่อรูป (เพิ่ม pillow ใน requirements.txt)", file=sys.stderr)
        return
    if not IMAGES_DIR.is_dir():
        return
    IMG_CACHE.mkdir(parents=True, exist_ok=True)
    made = 0
    for f in sorted(IMAGES_DIR.iterdir()):
        if f.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp") or f.name.startswith(IMG_SKIP):
            continue
        try:
            st = f.stat()
            key = f"{f.stem}-{int(st.st_mtime)}-{st.st_size}"
            with Image.open(f) as im:
                w, h = im.size
                todo = [x for x in IMG_WIDTHS if x < w] + [min(w, IMG_WIDTHS[-1])]
                sset = []
                for tw in sorted(set(todo)):
                    name = f"{f.stem}-{tw}.webp"
                    dst, stamp = IMG_CACHE / name, IMG_CACHE / (name + ".src")
                    if not (dst.exists() and stamp.exists() and stamp.read_text() == key):
                        th = round(h * tw / w)
                        img = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")
                        img.resize((tw, th), Image.LANCZOS).save(dst, "WEBP", quality=80, method=6)
                        stamp.write_text(key)
                        made += 1
                    sset.append((tw, name))
            if dst.stat().st_size < st.st_size or len(sset) > 1:
                IMG_INFO[f.name] = {"w": w, "h": h, "set": sset}
        except Exception as e:
            print(f"คำเตือน: ย่อรูป {f.name} ไม่ได้: {e!r}", file=sys.stderr)
    if IMG_INFO:
        print(f"รูป WebP: {len(IMG_INFO)} รูป (สร้างใหม่ {made} ไฟล์)", file=sys.stderr)


def picture(path: str, prefix: str, alt: str = "", cls: str = "", lazy: bool = True,
            sizes: str = "(max-width: 860px) 100vw, 960px", w: int | None = None, h: int | None = None) -> str:
    """<img> ที่ใช้ WebP หลายขนาด (srcset) ถ้าไม่มีรูปย่อจะใช้รูปเดิม"""
    src = media(path, prefix)
    name = path.rsplit("/", 1)[-1] if path.startswith("/images/") else None
    info = IMG_INFO.get(name) if name else None
    if info:
        w, h = w or info["w"], h or round(info["h"] * (w or info["w"]) / info["w"])
    attrs = (f' class="{cls}"' if cls else "") + f' alt="{esc(alt)}"' + (f' width="{w}" height="{h}"' if w and h else "")
    attrs += ' loading="lazy" decoding="async"' if lazy else ' fetchpriority="high"'
    if not info:
        return f'<img src="{esc(src)}"{attrs}>'
    srcset = ", ".join(f'{prefix}images/w/{esc(n)} {tw}w' for tw, n in info["set"])
    mid = min(info["set"], key=lambda x: abs(x[0] - 960))[1]  # รูป WebP กว้างราว 960px เป็นค่าเริ่มต้น
    return f'<img src="{prefix}images/w/{esc(mid)}" srcset="{srcset}" sizes="{sizes}"{attrs}>'


def body_images(html_body: str, prefix: str) -> str:
    """แปลง <img src="/images/..."> ในเนื้อบทความให้ใช้ WebP พร้อม lazy load"""
    def sub(m):
        tag = m.group(0)
        src = re.search(r'src="([^"]+)"', tag)
        if not src or not src.group(1).startswith("/images/"):
            return tag
        alt = re.search(r'alt="([^"]*)"', tag)
        return picture(src.group(1), prefix, html.unescape(alt.group(1)) if alt else "")
    return re.sub(r"<img\b[^>]*>", sub, html_body)


def art_url(a: dict) -> str:
    return f"articles/{a['slug']}/"


def tag_slug(t: str) -> str:
    """ชื่อโฟลเดอร์ของหน้าแท็ก เช่น "มือใหม่" -> articles/tag/มือใหม่/"""
    return re.sub(r"[\s/\\?#%&\"'<>]+", "-", t.strip().lower()).strip("-") or "tag"


def tag_url(t: str) -> str:
    from urllib.parse import quote
    return f"articles/tag/{quote(tag_slug(t))}/"


def tag_list(tags: list[str], prefix: str, label: str = "แท็ก", current: str | None = None) -> str:
    if not tags:
        return ""
    lis = "".join(
        f'<li><a href="{prefix}{tag_url(t)}"'
        + (' aria-current="page"' if current is not None and tag_slug(t) == tag_slug(current) else "")
        + f'>#{esc(t)}</a></li>' for t in tags)
    return f'<ul class="tags" aria-label="{label}">{lis}</ul>'


def all_tags(articles: list[dict]) -> list[str]:
    """แท็กทั้งหมด เรียงตามจำนวนบทความมากไปน้อย ถ้าเท่ากันแท็กที่ใช้ล่าสุดมาก่อน (ไม่ซ้ำ ไม่สนตัวพิมพ์ใหญ่เล็ก)"""
    count, name, first = {}, {}, {}
    for n, a in enumerate(sorted(articles, key=lambda a: a["date"], reverse=True)):
        for t in a["tags"]:
            k = tag_slug(t)
            count[k] = count.get(k, 0) + 1
            name.setdefault(k, t)
            first.setdefault(k, n)
    return [name[k] for k in sorted(count, key=lambda k: (-count[k], first[k]))]


TAG_CHIPS = 10  # จำนวนแท็กสูงสุดที่แสดงในหน้ารวมบทความ (เลือกแท็กที่มีบทความมากที่สุด)

def art_card(a: dict, prefix: str, h: str = "h3") -> str:
    img = (picture(a["cover"], prefix, a["cover_alt"], sizes="(max-width: 600px) 100vw, 400px", w=1200, h=630)
           if a["cover"] else '<span class="ph" aria-hidden="true"></span>')
    return (f'<a class="artcard" href="{prefix}{art_url(a)}">{img}<div>'
            f'<time datetime="{a["date"].isoformat()}">{thai_date(a["date"].date())}</time>'
            f'<{h}>{esc(a["title"])}</{h}><p>{esc(a["desc"])}</p></div></a>')


def render_home_articles(articles: list[dict]) -> str:
    if not articles:
        return ""
    cards = "".join(art_card(a, "./") for a in articles[:HOME_ARTICLES])
    return ('<section id="articles" aria-labelledby="articles-h"><h2 id="articles-h">บทความล่าสุด</h2>'
            f'<div class="artgrid">{cards}</div>'
            '<div class="secfoot"><a class="seeall" href="articles/">ดูบทความทั้งหมด</a></div></section>')


def fill(tpl: str, repl: dict) -> str:
    for k, v in repl.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    return tpl


def shared_style() -> str:
    return re.search(r"<style>(.*?)</style>", (ROOT / "template.html").read_text(encoding="utf-8"), re.S).group(1)


def ld_dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("<", "\\u003c")


def render_article(a: dict, articles: list[dict], news: list[dict], now: datetime, base: str) -> str:
    pre = "../../"
    url = base + art_url(a) if base else ""
    cover_abs = (base + a["cover"][1:] if base and a["cover"].startswith("/images/") else
                 (a["cover"] if a["cover"].startswith("http") else ""))
    title = f'{a["title"]}'
    canon = f'<link rel="canonical" href="{esc(url)}">\n<meta property="og:url" content="{esc(url)}">' if url else ""
    og = [f'<meta property="article:published_time" content="{a["date"].isoformat()}">']
    og += [f'<meta property="article:tag" content="{esc(t)}">' for t in a["tags"]]
    if cover_abs:
        og += [f'<meta property="og:image" content="{esc(cover_abs)}">',
               f'<meta property="og:image:alt" content="{esc(a["cover_alt"])}">',
               '<meta name="twitter:card" content="summary_large_image">',
               f'<meta name="twitter:image" content="{esc(cover_abs)}">']
    else:
        og.append('<meta name="twitter:card" content="summary">')
    org = org_ld(base)
    art = {"@type": "Article", "headline": a["title"][:110], "description": a["desc"], "inLanguage": "th",
           "datePublished": a["date"].isoformat(),
           "dateModified": (a.get("updated") or a["date"]).astimezone(TZ).isoformat(),
           "author": org, "publisher": org, **({"image": [cover_abs]} if cover_abs else {}),
           **({"mainEntityOfPage": url, "url": url} if url else {}),
           **({"keywords": ", ".join(a["tags"])} if a["tags"] else {})}
    graph = [art]
    if a.get("faq"):
        graph.append({"@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": ans}} for q, ans in a["faq"]]})
    if base:
        graph.append({"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": SITE_NAME, "item": base},
            {"@type": "ListItem", "position": 2, "name": "บทความ", "item": base + "articles/"},
            {"@type": "ListItem", "position": 3, "name": a["title"], "item": url}]})
    body = body_images(a["body"], pre).replace('src="/images/', f'src="{pre}images/').replace('href="/images/', f'href="{pre}images/')
    cover = (picture(a["cover"], pre, a["cover_alt"], "cover", lazy=False, w=1200, h=630) if a["cover"] else "")
    tags = tag_list(a["tags"], pre)
    if a.get("faq"):  # วางก่อนเส้นคั่นสุดท้าย (ส่วนลิงก์อ่านต่อ/หมายเหตุ) ถ้ามี
        faq_html = ('<section aria-labelledby="afaq-h"><h2 id="afaq-h">คำถามที่พบบ่อย</h2><div class="faqlist">'
                    + "".join(f"<div><h3>{esc(q)}</h3><p>{esc(ans)}</p></div>" for q, ans in a["faq"])
                    + "</div></section>")
        head, hr, tail = body.rpartition("<hr />")
        body = head + faq_html + hr + tail if hr else body + faq_html
    others = [o for o in articles if o["slug"] != a["slug"]][:3]
    more = ""
    if others:
        more = ('<section aria-labelledby="more-h"><h2 id="more-h">บทความอื่นที่น่าสนใจ</h2><div class="artgrid">'
                + "".join(art_card(o, pre) for o in others) + "</div></section>")
    return fill((ROOT / "article_page.html").read_text(encoding="utf-8"), {
        "STYLE": shared_style(), "TITLE": esc(title), "DESC": esc(a["desc"]), "CANONICAL": canon,
        "OG_TYPE": "article", "OG_EXTRA": "\n".join(og),
        "JSONLD": ld_dump({"@context": "https://schema.org", "@graph": graph}),
        "ROOT": pre, "H1": esc(a["title"]),
        "CRUMB": f'<a href="{pre}">SET Monitor</a> › <a href="{pre}articles/">บทความ</a> › <span aria-current="page">{esc(a["title"])}</span>',
        "LEAD": f'<p class="byline">เผยแพร่ <time datetime="{a["date"].isoformat()}">{thai_date(a["date"].date())}</time> · {SITE_NAME}</p>',
        "BODY": f'<article>{cover}<div class="prose">{body}</div>{tags}</article>{more}',
        "FOOTER_NAV": footer_nav(pre, news),
        "UPDATED": now.strftime("%d/%m/%Y %H:%M") + " น. (เวลาไทย)", "UPDATED_ISO": now.isoformat(timespec="minutes"),
    })


ARTICLES_PER_PAGE = 12  # จำนวนบทความต่อหน้าในหน้ารวมบทความและหน้าแท็ก


def page_count(n: int) -> int:
    return max(1, -(-n // ARTICLES_PER_PAGE))


def list_path(tag: str | None, page: int = 1) -> str:
    """path ของหน้ารวมบทความ เช่น articles/ articles/page/2/ articles/tag/<แท็ก>/page/3/"""
    root = tag_url(tag) if tag else "articles/"
    return root + (f"page/{page}/" if page > 1 else "")


def pager_html(tag: str | None, page: int, pages: int, pre: str) -> str:
    """ปุ่มก่อนหน้า/ถัดไป และเลขหน้า (ย่อด้วย … เมื่อมีหลายหน้า)"""
    if pages <= 1:
        return ""
    href = lambda n: pre + list_path(tag, n)
    show = sorted({1, pages, page - 1, page, page + 1} & set(range(1, pages + 1)))
    nums, last = [], 0
    for n in show:
        if n - last > 1:
            nums.append('<span class="gap">…</span>')
        nums.append(f'<span aria-current="page">{n}</span>' if n == page else f'<a href="{href(n)}">{n}</a>')
        last = n
    prev = f'<a class="pp" href="{href(page - 1)}" rel="prev">← ใหม่กว่า</a>' if page > 1 else ""
    nxt = f'<a class="pp" href="{href(page + 1)}" rel="next">เก่ากว่า →</a>' if page < pages else ""
    return (f'<nav class="pages" aria-label="เลือกหน้ารายการบทความ">{prev}'
            f'<span class="nums">{"".join(nums)}</span>{nxt}</nav>')


def render_articles_index(articles: list[dict], news: list[dict], now: datetime, base: str,
                          tag: str | None = None, every: list[dict] | None = None, page: int = 1) -> str:
    """หน้ารวมบทความ (tag=None) หรือหน้ารวมบทความของแท็กหนึ่ง (articles/tag/<แท็ก>/)
    แบ่งหน้าละ ARTICLES_PER_PAGE บทความ หน้า 2 ขึ้นไปอยู่ที่ .../page/<เลขหน้า>/"""
    pre = ("../../../" if tag else "../") + ("../../" if page > 1 else "")
    every = every or articles
    total, pages = len(articles), page_count(len(articles))
    start = (page - 1) * ARTICLES_PER_PAGE
    shown = articles[start:start + ARTICLES_PER_PAGE]
    pg = f" หน้า {page}" if page > 1 else ""
    url = base + list_path(tag, page) if base else ""
    if tag:
        title = f"บทความแท็ก {tag} ({total} บทความ){pg}"
        desc = (f"รวมบทความหุ้นไทยในหัวข้อ {tag} ทั้งหมด {total} บทความ{pg}"
                + (f" ล่าสุด: {shown[0]['title']}" if shown else ""))[:160]
    else:
        title = f"บทความหุ้นไทย ความรู้การลงทุนสำหรับมือใหม่{pg}"
        desc = (("รวมบทความความรู้หุ้นไทย วิธีเริ่มลงทุน การอ่านงบการเงิน เงินปันผล และการวิเคราะห์ตลาดหุ้นไทย" if page == 1
                 else f"บทความหุ้นไทย หน้า {page} จาก {pages} รวม {total} บทความ")
                + (f" ล่าสุด: {shown[0]['title']}" if shown else ""))[:160]
    canon = f'<link rel="canonical" href="{esc(url)}">\n<meta property="og:url" content="{esc(url)}">' if url else ""
    if base and page > 1:
        canon += f'\n<link rel="prev" href="{esc(base + list_path(tag, page - 1))}">'
    if base and page < pages:
        canon += f'\n<link rel="next" href="{esc(base + list_path(tag, page + 1))}">'
    graph = [{"@type": "CollectionPage", "name": title, "description": desc, "inLanguage": "th",
              **({"url": url} if url else {})}]
    if shown:
        graph.append({"@type": "ItemList", "itemListElement": [
            {"@type": "ListItem", "position": start + n + 1, "name": a["title"],
             **({"url": base + art_url(a)} if base else {})} for n, a in enumerate(shown)]})
    if tag and base:
        graph.append({"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": SITE_NAME, "item": base},
            {"@type": "ListItem", "position": 2, "name": "บทความ", "item": base + "articles/"},
            {"@type": "ListItem", "position": 3, "name": f"แท็ก {tag}", "item": url}]})
    body = ('<div class="artgrid">' + "".join(art_card(a, pre, "h2") for a in shown) + "</div>"
            + pager_html(tag, page, pages, pre) if shown else '<p class="note">ยังไม่มีบทความ</p>')
    top = all_tags(every)[:TAG_CHIPS]
    if tag and tag_slug(tag) not in {tag_slug(t) for t in top}:
        top.append(tag)  # หน้าแท็กที่ไม่ติด 10 อันดับ ยังแสดงแท็กของหน้านั้นให้เห็นว่าอยู่ตรงไหน
    chips = tag_list(top, pre, "แท็กยอดนิยม", tag)
    if chips:
        chips = chips.replace('class="tags"', 'class="tags tagnav"', 1)
    return fill((ROOT / "article_page.html").read_text(encoding="utf-8"), {
        "STYLE": shared_style(), "TITLE": esc(title), "DESC": esc(desc), "CANONICAL": canon,
        "OG_TYPE": "website", "OG_EXTRA": '<meta name="twitter:card" content="summary">',
        "JSONLD": ld_dump({"@context": "https://schema.org", "@graph": graph}),
        "ROOT": pre, "H1": f"บทความแท็ก #{esc(tag)}" if tag else "บทความหุ้นไทย",
        "CRUMB": (f'<a href="{pre}">SET Monitor</a> › <a href="{pre}articles/">บทความ</a> › '
                  f'<span aria-current="page">แท็ก {esc(tag)}</span>') if tag else
                 f'<a href="{pre}">SET Monitor</a> › <span aria-current="page">บทความ</span>',
        "LEAD": (f'<p class="lead">บทความในหัวข้อ {esc(tag)} ทั้งหมด {total} บทความ เรียงจากใหม่ล่าสุด'
                 if tag else '<p class="lead">ความรู้การลงทุนหุ้นไทย เรียงจากบทความใหม่ล่าสุด')
                + (f' · หน้า {page} จาก {pages}' if pages > 1 else "") + '</p>' + chips,
        "BODY": f'<section aria-label="รายการบทความ" style="padding-top:12px">{body}</section>',
        "FOOTER_NAV": footer_nav(pre, news),
        "UPDATED": now.strftime("%d/%m/%Y %H:%M") + " น. (เวลาไทย)", "UPDATED_ISO": now.isoformat(timespec="minutes"),
    })


# ---------------------------------------------------------------- หน้าเสริม: เกี่ยวกับเรา สรุปย้อนหลัง เครื่องคิดเลข
OG_DEFAULT = "/images/og-home.png"  # รูปแชร์เริ่มต้น (content/images/og-home.png)
PAGES_DIR = ROOT / "content" / "pages"
DATA_DIR = ROOT / "data"  # ข้อมูลถาวรที่ GitHub Actions บันทึกกลับเข้า repo ให้อัตโนมัติ
ARCHIVE_DIR = DATA_DIR / "summaries"  # สรุปตลาดรายวัน 1 ไฟล์ต่อวัน (YYYY-MM-DD.json)
LEGACY_ARCHIVE = ROOT / "cache" / "summaries"  # ที่เก็บเดิมในแคช ย้ายเข้า data/ อัตโนมัติ
SNAPSHOT: dict | None = None  # สรุปตลาดของรอบนี้ (ตั้งค่าใน render_page)


def og_image_tags(base: str, path: str = OG_DEFAULT, alt: str = SITE_NAME) -> str:
    if not base or not (IMAGES_DIR / path.rsplit("/", 1)[-1]).is_file():
        return '<meta name="twitter:card" content="summary">'
    u = esc(base + path[1:])
    return (f'<meta property="og:image" content="{u}">\n<meta property="og:image:width" content="1200">\n'
            f'<meta property="og:image:height" content="630">\n<meta property="og:image:alt" content="{esc(alt)}">\n'
            f'<meta name="twitter:card" content="summary_large_image">\n<meta name="twitter:image" content="{u}">')


def crumbs_ld(base: str, items: list[tuple[str, str]]) -> dict:
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": n + 1, "name": name, "item": base + path}
        for n, (name, path) in enumerate(items)]}


def simple_page(pre: str, path: str, title: str, desc: str, h1: str, crumb: str, lead: str, body: str,
                graph: list[dict], news: list[dict], now: datetime, base: str, og_type: str = "website") -> str:
    url = base + path if base else ""
    canon = f'<link rel="canonical" href="{esc(url)}">\n<meta property="og:url" content="{esc(url)}">' if url else ""
    return fill((ROOT / "article_page.html").read_text(encoding="utf-8"), {
        "STYLE": shared_style(), "TITLE": esc(title), "DESC": esc(desc), "CANONICAL": canon,
        "OG_TYPE": og_type, "OG_EXTRA": og_image_tags(base),
        "JSONLD": ld_dump({"@context": "https://schema.org", "@graph": graph}),
        "ROOT": pre, "H1": h1, "CRUMB": crumb, "LEAD": lead, "BODY": body,
        "FOOTER_NAV": footer_nav(pre, news),
        "UPDATED": now.strftime("%d/%m/%Y %H:%M") + " น. (เวลาไทย)", "UPDATED_ISO": now.isoformat(timespec="minutes"),
    })


# ---- หน้าเว็บทั่วไปจาก content/pages/*.md (เช่น เกี่ยวกับเรา)
def load_pages() -> list[dict]:
    if not PAGES_DIR.is_dir():
        return []
    import markdown
    import yaml

    out = []
    for f in sorted(PAGES_DIR.glob("*.md")):
        m = FRONT.match(f.read_text(encoding="utf-8"))
        if not m:
            continue
        meta = yaml.safe_load(m.group(1)) or {}
        slug = str(meta.get("slug") or f.stem).strip().lower()
        title = str(meta.get("title") or "").strip()
        if not title or not SLUG_OK.match(slug):
            print(f"คำเตือน: หน้า {f.name} ไม่มีหัวข้อ หรือ URL ไม่ถูกต้อง จึงข้าม", file=sys.stderr)
            continue
        out.append({"slug": slug, "title": title, "desc": str(meta.get("description") or "").strip(),
                    "body": markdown.markdown(m.group(2) or "", extensions=["extra", "sane_lists"])})
    return out


def render_static_page(pg: dict, news: list[dict], now: datetime, base: str) -> str:
    pre, path = "../", f"{pg['slug']}/"
    graph = [{"@type": "AboutPage" if pg["slug"] == "about" else "WebPage", "name": pg["title"],
              "description": pg["desc"], "inLanguage": "th", "publisher": org_ld(base),
              **({"mainEntity": {"@id": base + "#organization"}} if base and pg["slug"] == "about" else {}),
              **({"url": base + path} if base else {})}]
    if base:
        graph.append(crumbs_ld(base, [(SITE_NAME, ""), (pg["title"], path)]))
    body = pg["body"].replace('src="/images/', f'src="{pre}images/')
    return simple_page(pre, path, f'{pg["title"]}', pg["desc"][:160] or pg["title"], esc(pg["title"]),
                       f'<a href="{pre}">SET Monitor</a> › <span aria-current="page">{esc(pg["title"])}</span>',
                       "", f'<article class="prose">{body}</article>', graph, news, now, base)


# ---- สรุปตลาดรายวันแบบถาวร: /summary/ และ /summary/YYYY-MM-DD/
def migrate_legacy() -> None:
    """ย้ายข้อมูลที่เคยเก็บในแคชของ GitHub Actions มาไว้ใน data/ (ทำครั้งเดียว ไฟล์ที่มีอยู่แล้วไม่ทับ)"""
    if LEGACY_ARCHIVE.is_dir():
        for f in LEGACY_ARCHIVE.glob("*.json"):
            t = ARCHIVE_DIR / f.name
            if not t.exists():
                ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, t)


def tracked_count(snap: dict) -> int | None:
    """จำนวนหุ้นที่ใช้คำนวณสรุปตลาด (ไฟล์เก่าไม่มีช่อง tracked จึงอ่านจากข้อความสรุป)"""
    if snap.get("tracked"):
        return int(snap["tracked"])
    m = re.search(r"หุ้นที่ติดตาม (\d+)", snap.get("summary") or "")
    return int(m.group(1)) if m else None


def save_snapshot(snap: dict | None, overwrite: bool) -> None:
    if not snap:
        return
    snap = dict(snap)
    f = ARCHIVE_DIR / f'{snap["date"]}.json'
    if f.exists():  # ไม่เขียนซ้ำถ้าเนื้อหาเหมือนเดิม (ไม่นับเวลาที่บันทึก) เพื่อไม่ให้มี commit ที่ไม่จำเป็น
        try:
            old = json.loads(f.read_text(encoding="utf-8"))
            if {k: v for k, v in old.items() if k != "saved"} == {k: v for k, v in snap.items() if k != "saved"}:
                return
        except Exception:
            pass
    if f.exists() and not overwrite:
        try:  # รอบอัปเดตข่าวไม่เขียนทับ ยกเว้นรอบนี้ได้มูลค่าซื้อขายทางการจาก ตลท. แต่ที่เก็บไว้ยังเป็นค่าประมาณ
            if not (snap.get("official") and not old.get("official")
                    and "มูลค่าซื้อขายรวมโดยประมาณ" in (old.get("summary") or "")):
                return
        except Exception:
            return
    if f.exists():  # ไม่เขียนทับสรุปที่ใช้มูลค่าซื้อขายทางการ ด้วยสรุปที่ใช้ค่าประมาณ
        try:
            if ("มูลค่าซื้อขายรวมทั้งตลาด" in (old.get("summary") or "")
                    and "มูลค่าซื้อขายรวมโดยประมาณ" in (snap.get("summary") or "")):
                print(f"คำเตือน: สรุปวันที่ {snap['date']} รอบนี้ใช้มูลค่าซื้อขายโดยประมาณ จึงไม่เขียนทับฉบับทางการ",
                      file=sys.stderr)
                return
        except Exception:
            pass
    if f.exists():  # ไม่เขียนทับสรุปเดิมด้วยรอบที่ได้ข้อมูลหุ้นน้อยกว่ามาก (เช่น รอบที่โหลดรายชื่อทั้งตลาดไม่ได้)
        try:
            old_n, new_n = tracked_count(old), tracked_count(snap)
            if old_n and new_n and new_n < old_n * 0.8:
                print(f"คำเตือน: สรุปวันที่ {snap['date']} รอบนี้มีหุ้น {new_n} ตัว น้อยกว่าที่เก็บไว้ ({old_n} ตัว) "
                      "จึงไม่เขียนทับ", file=sys.stderr)
                return
        except Exception:
            pass
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(snap, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


def load_archive() -> list[dict]:
    """สรุปที่เก็บไว้ทั้งหมด เรียงจากวันล่าสุด"""
    out = []
    for f in sorted(ARCHIVE_DIR.glob("*.json"), reverse=True) if ARCHIVE_DIR.is_dir() else []:
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
            s["d"] = date.fromisoformat(s["date"])
            out.append(s)
        except Exception as e:
            print(f"คำเตือน: อ่านสรุปย้อนหลัง {f.name} ไม่ได้: {e!r}", file=sys.stderr)
    return out


def summary_title(s: dict) -> str:
    t = f'สรุปตลาดหุ้นไทยวันที่ {thai_date(s["d"])}'
    if s.get("close"):
        t += f' SET ปิด {s["close"]:,.2f} จุด'
        if s.get("chg") is not None:
            t += f' ({sign(s["chg"])}{abs(s["chg"]):,.2f})'
    return t


def render_summary_day(s: dict, newer: dict | None, older: dict | None, news: list[dict], now: datetime,
                       base: str) -> str:
    pre, path = "../../", f'summary/{s["date"]}/'
    title = summary_title(s)
    desc = re.sub(r"<[^>]+>", "", s.get("lead") or "")[:160] or title
    pub = datetime.combine(s["d"], datetime.min.time(), TZ).replace(hour=17, minute=30).isoformat()  # สรุปตลาดสร้างรอบ 17:30 น.
    org = org_ld(base)
    graph = [{"@type": "Article", "headline": title[:110], "description": desc, "inLanguage": "th",
              "datePublished": pub, "dateModified": s.get("saved") or pub, "author": org, "publisher": org,
              **({"image": [base + OG_DEFAULT[1:]], "mainEntityOfPage": base + path, "url": base + path} if base else {})}]
    if base:
        graph.append(crumbs_ld(base, [(SITE_NAME, ""), ("สรุปตลาดย้อนหลัง", "summary/"),
                                      (f'วันที่ {thai_date(s["d"])}', path)]))
    nav = ""
    if newer or older:
        nav = ('<nav class="pager" aria-label="สรุปวันอื่น">'
               + (f'<a href="{pre}summary/{older["date"]}/" rel="prev">← {esc(thai_date(older["d"]))}</a>' if older else "<span></span>")
               + (f'<a href="{pre}summary/{newer["date"]}/" rel="next">{esc(thai_date(newer["d"]))} →</a>' if newer else "")
               + "</nav>")
    table = ""
    if s.get("rows"):
        table = ('<section aria-labelledby="top-h"><div class="card">'
                 f'<h2 id="top-h">{s.get("n", 10)} อันดับหุ้นมูลค่าซื้อขายสูงสุด วันที่ {esc(thai_date(s["d"]))}</h2>'
                 '<div class="scroll"><table class="top"><caption>ราคาปิดและมูลค่าซื้อขายโดยประมาณ</caption>'
                 + (TOP_HEAD.format(price="ราคาปิด") if 'class="chb' in s["rows"] else
                  '<thead><tr><th scope="col">#</th><th scope="col">ชื่อย่อ</th><th scope="col" class="r">ราคาปิด</th>'
                  '<th scope="col" class="r">เปลี่ยนแปลง</th><th scope="col" class="r">%</th>'
                  '<th scope="col" class="r">มูลค่า (ล้านบาท)</th></tr></thead>')
                 + f'<tbody>{s["rows"]}</tbody></table></div></div></section>')
    body = (f'<section aria-label="สรุปตลาด" class="sum" style="padding-top:12px">{s["summary"]}</section>{table}'
            f'{nav}<p class="note">ข้อมูลเพื่อการศึกษาเท่านั้น ไม่ใช่คำแนะนำการลงทุน ราคาจาก Yahoo Finance '
            f'มูลค่าซื้อขายเป็นค่าประมาณ · <a href="{pre}summary/">ดูสรุปทุกวัน</a> · <a href="{pre}">ดูตลาดวันนี้</a></p>')
    return simple_page(pre, path, f"{title}", desc, esc(f'สรุปตลาดหุ้นไทยวันที่ {thai_date(s["d"])}'),
                       f'<a href="{pre}">SET Monitor</a> › <a href="{pre}summary/">สรุปตลาดย้อนหลัง</a> › '
                       f'<span aria-current="page">{esc(thai_date(s["d"]))}</span>',
                       '<p class="byline">สรุปจากราคาปิด เผยแพร่หลังตลาดปิด ประมาณ 17:30 น.</p>',
                       body, graph, news, now, base, "article")


def render_summary_index(arch: list[dict], news: list[dict], now: datetime, base: str) -> str:
    pre, path = "../", "summary/"
    title = f"สรุปตลาดหุ้นไทยย้อนหลังรายวัน ดัชนี SET ราคาปิด"
    desc = ("รวมสรุปตลาดหุ้นไทยทุกวันทำการ ดัชนี SET ราคาปิด หุ้นมูลค่าซื้อขายสูงสุด และหุ้นขึ้นลงเด่น"
            + (f" ล่าสุดวันที่ {thai_date(arch[0]['d'])}" if arch else ""))[:160]
    graph = [{"@type": "CollectionPage", "name": title, "description": desc, "inLanguage": "th",
              **({"url": base + path} if base else {})}]
    if base:
        graph.append(crumbs_ld(base, [(SITE_NAME, ""), ("สรุปตลาดย้อนหลัง", path)]))
        if arch:
            graph.append({"@type": "ItemList", "itemListElement": [
                {"@type": "ListItem", "position": n + 1, "url": base + f'summary/{s["date"]}/', "name": summary_title(s)}
                for n, s in enumerate(arch[:50])]})
    if not arch:
        body = '<p class="note">ยังไม่มีสรุปย้อนหลัง ระบบจะเริ่มเก็บหลังตลาดปิดรอบถัดไป</p>'
    else:
        groups, out = {}, []
        for s in arch:
            groups.setdefault((s["d"].year, s["d"].month), []).append(s)
        for (y, m), items in groups.items():
            lis = []
            for s in items:
                c = cls(s["chg"]) if s.get("chg") is not None else ""
                chg = (f'<span class="chg mono {c}">SET {s["close"]:,.2f} ({sign(s["chg"])}{abs(s["chg"]):,.2f} · '
                       f'{sign(s["pct"])}{abs(s["pct"]):.2f}%)</span>' if s.get("close") and s.get("chg") is not None
                       else (f'<span class="chg mono">SET {s["close"]:,.2f}</span>' if s.get("close") else ""))
                lis.append(f'<li><span class="idx mono">{s["d"].day:02d}</span><div>'
                           f'<a href="{s["date"]}/">สรุปตลาดหุ้นไทยวันที่ {esc(thai_date(s["d"]))}</a>{chg}</div></li>')
            out.append(f'<h2>{TH_MONTHS_FULL[m - 1]} {y}</h2><ol class="archive">{"".join(lis)}</ol>')
        body = "".join(f'<section style="padding-top:28px">{o}</section>' for o in out)
    return simple_page(pre, path, title, desc, "สรุปตลาดหุ้นไทยย้อนหลัง",
                       f'<a href="{pre}">SET Monitor</a> › <span aria-current="page">สรุปตลาดย้อนหลัง</span>',
                       '<p class="lead">สรุปภาวะตลาดหุ้นไทยทุกวันทำการจากราคาปิด เรียงจากวันล่าสุด</p>',
                       body, graph, news, now, base)


TH_MONTHS_FULL = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม",
                  "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]


# ---- เครื่องคิดเลขแยกหน้า: นำส่วนเครื่องคิดเลขจากหน้าแรก (ระหว่าง <!--CALC--> และ <!--SAV-->) มาใช้
CALC_PAGES = [
    {"slug": "stock-return-calculator", "mark": "CALC",
     "title": "คำนวณผลตอบแทนหุ้น กำไรขาดทุนสุทธิ หลังค่าคอมและภาษีปันผล",
     "h1": "เครื่องคิดเลขผลตอบแทนหุ้น",
     "desc": ("คำนวณกำไรขาดทุนจากการซื้อขายหุ้นไทยแบบสุทธิ หักค่าคอมมิชชัน VAT และภาษีเงินปันผล "
              "พร้อมผลตอบแทนต่อปีและราคาเสมอทุน ใช้ฟรี ดึงราคาปิดล่าสุดให้อัตโนมัติ"),
     "lead": "กรอกราคาซื้อ ราคาขาย และจำนวนหุ้น เพื่อดูกำไรสุทธิหลังค่าธรรมเนียมและภาษี ใส่ชื่อหุ้นเพื่อดึงราคาปิดล่าสุดได้",
     "how": ("<h2>วิธีคำนวณ</h2>"
             "<p><b>ต้นทุนรวม</b> = ราคาซื้อ × จำนวนหุ้น + ค่าคอมมิชชันและ VAT ฝั่งซื้อ</p>"
             "<p><b>เงินที่ได้สุทธิ</b> = ราคาขาย × จำนวนหุ้น − ค่าคอมมิชชันและ VAT ฝั่งขาย + เงินปันผลหลังหักภาษี</p>"
             "<p><b>กำไรสุทธิ</b> = เงินที่ได้สุทธิ − ต้นทุนรวม และ <b>ผลตอบแทนต่อปี</b> คิดแบบทบต้นตามระยะเวลาที่ถือ</p>"
             "<p><b>ราคาเสมอทุน</b> คือราคาขายต่ำสุดที่ไม่ขาดทุนเมื่อรวมค่าธรรมเนียมทั้งสองฝั่งและเงินปันผลที่ได้รับแล้ว</p>"),
     "faq": [("ค่าคอมมิชชันซื้อขายหุ้นไทยประมาณเท่าไร?",
              "ขึ้นกับโบรกเกอร์และช่องทาง ส่วนใหญ่อยู่ราว 0.1–0.25% ของมูลค่าซื้อขาย บวก VAT 7% ของค่าคอม และมีขั้นต่ำต่อวันในบางโบรกเกอร์"),
             ("ภาษีเงินปันผลหุ้นไทยคิดอย่างไร?",
              "เงินปันผลจะถูกหักภาษี ณ ที่จ่าย 10% ก่อนเข้าบัญชี ผู้ลงทุนเลือกจบที่ 10% หรือนำไปยื่นรวมเพื่อขอเครดิตภาษีได้"),
             ("กำไรจากส่วนต่างราคาหุ้นไทยต้องเสียภาษีไหม?",
              "บุคคลธรรมดาที่ซื้อขายหุ้นในตลาดหลักทรัพย์แห่งประเทศไทยได้รับยกเว้นภาษีเงินได้จากกำไรส่วนต่างราคา"),
             ("ราคาเสมอทุนคืออะไร?",
              "คือราคาขายที่ทำให้ไม่กำไรไม่ขาดทุนหลังรวมค่าธรรมเนียมซื้อขายทั้งหมด ช่วยตั้งจุดขายหรือจุดตัดขาดทุนได้แม่นยำขึ้น")]},
    {"slug": "savings-calculator", "mark": "SAV",
     "title": "คำนวณเงินออมรายเดือน ดอกเบี้ยทบต้น วางแผนเงินเก็บ",
     "h1": "เครื่องคิดเลขเงินออมและดอกเบี้ยทบต้น",
     "desc": ("คำนวณเงินออมรายเดือนแบบดอกเบี้ยทบต้น ใส่เงินต้น เงินออมต่อเดือน ผลตอบแทนที่คาดหวัง และจำนวนปี "
              "ดูยอดเงินปลายทาง ดอกผล และกราฟการเติบโตรายปี ปรับเงินเฟ้อได้"),
     "lead": "วางแผนเงินเก็บระยะยาว ดูว่าการออมเดือนละเท่านี้จะเติบโตเป็นเท่าไรเมื่อทบต้นทุกเดือน",
     "how": ("<h2>วิธีคำนวณ</h2>"
             "<p>เครื่องคิดเลขแปลงผลตอบแทนต่อปีเป็นอัตราต่อเดือนแบบทบต้น คือ (1 + ผลตอบแทนต่อปี)<sup>1/12</sup> − 1 "
             "แล้วนำเงินออมเข้าทุกต้นเดือนและคิดผลตอบแทนทบต้นจนครบจำนวนปี</p>"
             "<p><b>ดอกผล</b> = ยอดเงินรวมปลายทาง − เงินที่ฝากทั้งหมด ส่วน <b>มูลค่าเทียบค่าเงินวันนี้</b> "
             "คือยอดปลายทางหารด้วย (1 + เงินเฟ้อ)<sup>จำนวนปี</sup></p>"),
     "faq": [("ดอกเบี้ยทบต้นคืออะไร?",
              "คือการนำผลตอบแทนที่ได้ไปลงทุนต่อ ทำให้งวดถัดไปได้ผลตอบแทนจากทั้งเงินต้นและผลตอบแทนเดิม ยิ่งออมนานยิ่งเห็นผลชัด"),
             ("ควรใส่ผลตอบแทนคาดหวังเท่าไร?",
              "เงินฝากประจำราว 1–2% ต่อปี กองทุนตราสารหนี้ราว 2–3% ส่วนหุ้นหรือกองทุนหุ้นระยะยาวอาจสูงกว่าแต่ผันผวนและไม่รับประกัน ควรลองหลายค่าเพื่อเผื่อความเสี่ยง"),
             ("ทำไมต้องคิดเงินเฟ้อ?",
              "เงินเฟ้อทำให้ของแพงขึ้นทุกปี เงินจำนวนเท่าเดิมในอนาคตจึงซื้อของได้น้อยลง การหักเงินเฟ้อช่วยให้เห็นมูลค่าจริงของเงินเก็บ"),
             ("ออมเดือนละเท่าไรดี?",
              "หลักทั่วไปคือออมอย่างน้อย 10–20% ของรายได้ และเริ่มให้เร็วที่สุด เพราะระยะเวลามีผลต่อดอกผลทบต้นมากกว่าจำนวนเงินต่อเดือน")]},
]


def calc_block(home_html: str, mark: str) -> str:
    m = re.search(rf"<!--{mark}-->(.*?)<!--/{mark}-->", home_html, re.S)
    if not m:
        return ""
    blk = re.sub(r'<p class="note"><a href="[^"]*"><b>เปิดเครื่องคิดเลข[^<]*</b></a></p>\n?', "", m.group(1))
    blk = re.sub(r'<h2 id="(calc-h|sav-h)">.*?</h2>\s*<p class="lede">.*?</p>', "", blk, count=1, flags=re.S)
    blk = re.sub(r'aria-labelledby="(calc-h|sav-h)"', 'aria-label="เครื่องคิดเลข"', blk, count=1)
    return blk.replace('<section id=', '<section style="padding-top:8px" id=', 1)


def home_only(page: str) -> str:
    """หน้าแรกแสดงเครื่องมือคำนวณแบบย่อ (<!--TOOLS-->) จึงตัดเครื่องคิดเลขตัวเต็ม (<!--CALC--> / <!--SAV-->) ออก
    ตัวเต็มยังอยู่ใน page ที่ส่งให้ render_calc_page() สร้างหน้า /stock-return-calculator/ และ /savings-calculator/"""
    for mark in ("CALC", "SAV"):
        page = re.sub(rf"<!--{mark}-->.*?<!--/{mark}-->\n?", "", page, flags=re.S)
    return page


def render_calc_page(c: dict, home_html: str, news: list[dict], now: datetime, base: str) -> str:
    pre, path = "../", f'{c["slug"]}/'
    blk = calc_block(home_html, c["mark"])
    graph = [{"@type": "WebApplication", "name": c["h1"], "description": c["desc"], "inLanguage": "th",
              "applicationCategory": "FinanceApplication", "operatingSystem": "Any",
              "offers": {"@type": "Offer", "price": "0", "priceCurrency": "THB"},
              **({"url": base + path} if base else {})},
             {"@type": "FAQPage", "mainEntity": [
                 {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in c["faq"]]}]
    if base:
        graph.append(crumbs_ld(base, [(SITE_NAME, ""), (c["h1"], path)]))
    other = next(o for o in CALC_PAGES if o is not c)
    body = (blk + f'<section class="how prose" aria-label="วิธีคำนวณ">{c["how"]}</section>'
            '<section aria-labelledby="cfaq-h"><h2 id="cfaq-h">คำถามที่พบบ่อย</h2><div class="faqlist">'
            + "".join(f"<div><h3>{esc(q)}</h3><p>{esc(a)}</p></div>" for q, a in c["faq"])
            + f'</div><p class="note">เครื่องมืออื่น: <a href="{pre}{other["slug"]}/">{esc(other["h1"])}</a> · '
              f'<a href="{pre}articles/">บทความความรู้การลงทุน</a></p></section>')
    return simple_page(pre, path, f'{c["title"]}', c["desc"][:160], esc(c["h1"]),
                       f'<a href="{pre}">SET Monitor</a> › <span aria-current="page">{esc(c["h1"])}</span>',
                       f'<p class="lead">{esc(c["lead"])}</p>', body, graph, news, now, base)


# ---- ค้นหาในเว็บ: site/search.json (ค้นในเบราว์เซอร์) และหน้า /search/
PRICES_MAP: dict = {}


def build_search_index(articles: list[dict], arch: list[dict], pages: list[dict], news: list[dict]) -> list[dict]:
    """k = ประเภท: s หุ้น, a บทความ, t แท็ก, d สรุปตลาด, p หน้าเว็บ, c หมวดข่าว, n ข่าว"""
    items = []
    for a in articles:
        items.append({"k": "a", "t": a["title"], "d": a["desc"], "g": " ".join(a["tags"]), "u": art_url(a)})
    for t in all_tags(articles):
        n = sum(1 for a in articles if tag_slug(t) in {tag_slug(x) for x in a["tags"]})
        items.append({"k": "t", "t": f"#{t}", "d": f"บทความแท็ก {t} {n} บทความ", "g": t, "u": tag_url(t)})
    fixed = [("", "หน้าแรก SET Monitor", "ดัชนี SET ล่าสุด สรุปตลาด Top 10 ดัชนี ข่าวหุ้น", "set index ราคาหุ้นวันนี้"),
             ("summary/", "สรุปตลาดหุ้นไทยย้อนหลัง", "สรุปตลาดทุกวันทำการจากราคาปิด", "สรุปตลาด ย้อนหลัง"),
             ("articles/", "บทความทั้งหมด", "ความรู้การลงทุนหุ้นไทย", "บทความ")]
    fixed += [(f'{c["slug"]}/', c["h1"], c["desc"], c["title"]) for c in CALC_PAGES]
    fixed += [(f'{p["slug"]}/', p["title"], p["desc"], "about เกี่ยวกับ ติดต่อ ข้อจำกัดความรับผิดชอบ") for p in pages]
    items += [{"k": "p", "t": t, "d": d, "g": g, "u": u} for u, t, d, g in fixed]
    for s in arch:
        items.append({"k": "d", "t": f'สรุปตลาดหุ้นไทยวันที่ {thai_date(s["d"])}',
                      "d": re.sub(r"<[^>]+>", "", s.get("lead") or "")[:140],
                      "g": s["date"], "u": f'summary/{s["date"]}/'})
    for c in news:
        if c["items"]:
            items.append({"k": "c", "t": c["name"], "d": f'ข่าวล่าสุด {len(c["items"])} ข่าว', "g": "ข่าว",
                          "u": rel_url(c["slug"])})
            for i in c["items"][:40]:
                items.append({"k": "n", "t": i["title"], "d": i.get("source") or "", "g": c["name"], "u": i["link"]})
    for sym, px in sorted(PRICES_MAP.items()):
        items.append({"k": "s", "t": sym, "d": f"ราคาล่าสุด {px:,.2f} บาท · กดเพื่อคำนวณผลตอบแทน", "g": "หุ้น",
                      "u": f"stock-return-calculator/?sym={sym}"})
    return items


def render_search_page(news: list[dict], now: datetime, base: str) -> str:
    pre, path = "../", "search/"
    body = ('<section class="spage" style="padding-top:12px"><form class="sform" role="search" '
            'onsubmit="window.siteSearch&&window.siteSearch(this.q.value);return false">'
            '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>'
            '<input name="q" type="search" placeholder="ค้นหาหุ้น บทความ ข่าว หรือสรุปตลาด" aria-label="คำค้นหา">'
            '<button type="submit">ค้นหา</button></form>'
            '<p class="note">พิมพ์ชื่อย่อหุ้น เช่น PTT หรือคำอย่าง ปันผล, P/E, สรุปตลาด แล้วกดค้นหา '
            'กดปุ่มรูปแว่นขยายที่หัวเว็บเพื่อค้นหาจากหน้าไหนก็ได้</p></section>')
    html_ = simple_page(pre, path, f"ค้นหา", "ค้นหาหุ้น บทความ ข่าว และสรุปตลาดหุ้นไทยใน SET Monitor",
                        "ค้นหาในเว็บ", f'<a href="{pre}">SET Monitor</a> › <span aria-current="page">ค้นหา</span>',
                        "", body, [], news, now, base)
    return re.sub(r'<meta name="robots" content="[^"]*">', '<meta name="robots" content="noindex,follow">', html_, count=1)


# ---------------------------------------------------------------- เว็บ/SEO
def site_url() -> str:
    u = os.environ.get("SITE_URL", "").strip()
    if not u:
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        if "/" in repo:
            owner, name = repo.split("/", 1)
            if name.lower() == f"{owner.lower()}.github.io":
                u = f"https://{name.lower()}/"
            else:
                u = f"https://{owner.lower()}.github.io/{name}/"
    if u and not u.endswith("/"):
        u += "/"
    return u


def sign(x: float) -> str:
    return "+" if x > 0 else ("\u2212" if x < 0 else "")


def cls(x: float) -> str:
    return "u" if x > 0 else ("d" if x < 0 else "")


TOP_HEAD = ('<thead><tr><th scope="col" class="rk"><button type="button" data-c="0">#</button></th>'
            '<th scope="col"><button type="button" data-c="1">หุ้น</button></th>'
            '<th scope="col" class="r"><button type="button" data-c="2">{price}</button></th>'
            '<th scope="col" class="r"><button type="button" data-c="3">เปลี่ยนแปลง</button></th>'
            '<th scope="col" class="r vol"><button type="button" data-c="4">ปริมาณ (ล้านหุ้น)</button></th>'
            '<th scope="col" class="r" aria-sort="descending"><button type="button" data-c="5">มูลค่า (ล้านบาท)</button></th></tr></thead>')


def render_rows(top: list[dict]) -> str:
    """แถวตารางหุ้นมูลค่าซื้อขายสูงสุด: อันดับ ชื่อหุ้น+ชื่อบริษัท ราคา ป้าย % ปริมาณ แถบมูลค่า
    ทุกช่องมี data-s สำหรับเรียงลำดับเมื่อกดหัวคอลัมน์"""
    mx = max((r["value"] for r in top), default=0) or 1
    out = []
    for i, r in enumerate(top):
        c = cls(r["chg"])
        arrow = "▲" if c == "u" else ("▼" if c == "d" else "")
        w = max(3, round(r["value"] / mx * 100))
        name = short_name(NAMES.get(r["symbol"], ""))
        vol = r.get("vol")
        out.append(
            f'<tr><td class="rk mono" data-s="{i + 1}">{i + 1:02d}</td>'
            f'<th scope="row" class="sym" data-s="{esc(r["symbol"])}"><b>{esc(r["symbol"])}</b>'
            + (f'<span class="cn">{esc(name)}</span>' if name else "") + '</th>'
            f'<td class="r mono" data-s="{r["close"]:.4f}" data-k="p:{esc(r["symbol"])}" data-v="{r["close"]:.4f}">{r["close"]:,.2f}</td>'
            f'<td class="r" data-s="{r["pct"]:.4f}"><span class="chb mono {c}">{arrow} {sign(r["pct"])}{abs(r["pct"]):.2f}%</span>'
            f'<span class="sub mono {c}">{sign(r["chg"])}{abs(r["chg"]):,.2f}</span></td>'
            f'<td class="r mono vol" data-s="{(vol or 0) / 1e6:.4f}">{(vol or 0) / 1e6:,.1f}</td>'
            f'<td class="r mono val" data-s="{r["value"]:.4f}"><span>{r["value"]:,.0f}</span>'
            f'<i class="vb" aria-hidden="true"><i style="width:{w}%"></i></i></td></tr>'
        )
    return "\n".join(out)

def render_index_rows(indices: list[dict]) -> str:
    if not indices:
        return '<tr><td colspan="4">ไม่มีข้อมูลดัชนีในรอบนี้</td></tr>'
    out = []
    for i in indices:
        if i["chg"] is None:
            c, chg, pct = "", "—", "—"
        else:
            c = cls(i["chg"])
            chg = f'{sign(i["chg"])}{abs(i["chg"]):,.2f}'
            pct = f'{sign(i["pct"])}{abs(i["pct"]):.2f}%'
        out.append(f'<tr><th scope="row" class="sym">{esc(i["label"])}</th>'
                   f'<td class="r mono" data-k="i:{esc(i["label"])}" data-v="{i["close"]:.4f}">{i["close"]:,.2f}</td>'
                   f'<td class="r mono {c}">{chg}</td><td class="r mono {c}">{pct}</td></tr>')
    return "\n".join(out)


def render_movers(fresh: list[dict], tag: str = "SET100") -> str:
    fresh, is100 = set100_pool(fresh)
    tag = f" {tag}" if is100 else ""
    gain = sorted((r for r in fresh if r["pct"] > 0), key=lambda r: r["pct"], reverse=True)[:3]
    lose = sorted((r for r in fresh if r["pct"] < 0), key=lambda r: r["pct"])[:3]

    def col(title: str, rows: list[dict], c: str) -> str:
        lis = "".join(
            f'<li><span class="sym mono">{esc(r["symbol"])}</span>'
            f'<span class="mono" data-k="m:{esc(r["symbol"])}" data-v="{r["close"]:.4f}">{r["close"]:,.2f}</span>'
            f'<span class="mono {c}">{sign(r["chg"])}{abs(r["chg"]):,.2f} ({sign(r["pct"])}{abs(r["pct"]):.2f}%)</span></li>'
            for r in rows
        ) or '<li><span>—</span></li>'
        return f'<div class="mv"><div class="label">{title}</div><ul>{lis}</ul></div>'

    return col(f"หุ้นขึ้นสูงสุด{tag}", gain, "mvu") + col(f"หุ้นลงสูงสุด{tag}", lose, "mvd")


def render_sectors(rows: list[dict]) -> str:
    """ภาพรวมตามกลุ่มอุตสาหกรรม: % เฉลี่ยถ่วงน้ำหนักด้วยมูลค่าซื้อขาย และจำนวนหุ้นขึ้น/ลง"""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        g = INDUSTRIES.get(r["symbol"])
        if g:
            groups.setdefault(g, []).append(r)
    stats = []
    for g, rs in groups.items():
        v = sum(r["value"] for r in rs)
        if len(rs) < 3 or v <= 0:
            continue
        stats.append((g, sum(r["pct"] * r["value"] for r in rs) / v, v,
                      sum(1 for r in rs if r["chg"] > 0), sum(1 for r in rs if r["chg"] < 0), len(rs)))
    if len(stats) < 3:
        return '<p class="note">ยังไม่มีข้อมูลกลุ่มอุตสาหกรรม ระบบจะเพิ่มให้หลังดึงรายชื่อบริษัทจาก SET ในรอบถัดไป</p>'
    stats.sort(key=lambda x: x[1], reverse=True)
    mx = max(abs(x[1]) for x in stats) or 1
    out = []
    for g, p, v, up, dn, n in stats:
        c = cls(p if abs(p) >= 0.005 else 0)
        w = max(2, abs(p) / mx * 50)
        bar = (f'<i class="secb {c}" style="{"left" if p >= 0 else "right"}:50%;width:{w:.1f}%"></i>')
        out.append(f'<li><span class="sn">{esc(g)}<small>ขึ้น {up} · ลง {dn} · {v:,.0f} ล้านบาท</small></span>'
                   f'<span class="secbar" aria-hidden="true">{bar}</span>'
                   f'<span class="secp mono {c}">{sign(p)}{abs(p):.2f}%</span></li>')
    return ('<div class="sectors"><ul>' + "".join(out) + '</ul>'
            '<p class="note">% เฉลี่ยถ่วงน้ำหนักด้วยมูลค่าซื้อขายของหุ้นในกลุ่ม</p></div>')


SET_INFO_URL = "https://www.set.or.th/api/set/index/info/list?type=INDEX"
_OFFICIAL: dict | None = None  # มูลค่าซื้อขายรวมจาก ตลท. (ดึงครั้งเดียวต่อรอบ)


def fetch_official_turnover() -> dict:
    """มูลค่าซื้อขายรวมทั้งตลาด (SET + mai) จาก API หน้าเว็บ set.or.th ตัวเลขเดียวกับที่ ตลท. แสดง
    คืนค่า {"date": "YYYY-MM-DD", "value": ล้านบาท, "vol": ล้านหุ้น} หรือ {} ถ้าดึงไม่ได้
    (ใช้ curl_cffi ปลอมเป็นเบราว์เซอร์ เพราะเว็บ ตลท. บล็อกคำขอที่ไม่ใช่เบราว์เซอร์)"""
    global _OFFICIAL
    if _OFFICIAL is not None:
        return _OFFICIAL
    _OFFICIAL = {}
    try:
        from curl_cffi import requests as creq
    except ImportError:
        print("คำเตือน: ไม่มี curl_cffi ใช้มูลค่าซื้อขายโดยประมาณจาก Yahoo แทน", file=sys.stderr)
        return _OFFICIAL
    try:
        with creq.Session(impersonate="chrome") as ses:
            ses.get("https://www.set.or.th/th/market/index/set/overview", timeout=30)  # รับคุกกี้ก่อน
            r = ses.get(SET_INFO_URL, timeout=30, headers={
                "Accept": "application/json, text/plain, */*",
                "Referer": "https://www.set.or.th/th/market/index/set/overview"})
            r.raise_for_status()
            items = {str(x.get("symbol", "")).upper(): x for x in r.json().get("indexIndustrySectors", [])}
        s, m = items.get("SET"), items.get("MAI")
        if not s or not ok(s.get("value")) or s["value"] <= 0:
            raise ValueError("ไม่พบมูลค่าซื้อขายของ SET")
        when = str(s.get("marketDateTime") or "")[:10]
        date.fromisoformat(when)
        val = float(s["value"]) + (float(m["value"]) if m and ok(m.get("value")) else 0)
        vol = float(s.get("volume") or 0) + (float(m.get("volume") or 0) if m else 0)
        _OFFICIAL = {"date": when, "value": val / 1e6, "vol": vol / 1e6}
        # ราคาปิด/สูง/ต่ำของดัชนี SET ตามที่ ตลท. ประกาศ (Yahoo มักได้ราคาก่อนช่วงจับคู่ปิดตลาด ATC จึงคลาดเคลื่อน)
        print("ช่องข้อมูล SET จาก set.or.th:", ", ".join(sorted(map(str, s.keys()))), file=sys.stderr)
        for k_out, keys in (("close", ("last", "close")), ("high", ("high",)), ("low", ("low",)),
                            ("prior", ("prior", "previousClose"))):
            v = next((s.get(k) for k in keys if ok(s.get(k)) and float(s.get(k)) > 0), None)
            if v is not None:
                _OFFICIAL[k_out] = float(v)
        _OFFICIAL["status"] = str(s.get("marketStatus") or "")
        print(f"มูลค่าซื้อขายรวมจาก set.or.th วันที่ {when}: {_OFFICIAL['value']:,.0f} ล้านบาท", file=sys.stderr)
    except Exception as e:
        print("คำเตือน: ดึงมูลค่าซื้อขายจาก set.or.th ไม่ได้ ใช้ค่าประมาณจาก Yahoo แทน:", repr(e), file=sys.stderr)
    return _OFFICIAL


def market_total(rows: list[dict]) -> tuple[float, float, bool]:
    """(มูลค่าซื้อขายรวม ล้านบาท, ปริมาณ ล้านหุ้น, เป็นตัวเลขทางการของ ตลท. หรือไม่)
    ใช้ตัวเลขจาก ตลท. เมื่อวันที่ตรงกับข้อมูลหุ้น ไม่เช่นนั้นรวมค่าประมาณจาก Yahoo"""
    est = sum(r["value"] for r in rows)
    vol = sum(r.get("vol") or 0 for r in rows) / 1e6
    days = {str(r.get("date"))[:10] for r in rows if r.get("date")}
    off = fetch_official_turnover() if rows else {}
    if off and days and off["date"] == max(days):
        return off["value"], off["vol"] or vol, True
    if days:  # วันนี้ ตลท. แสดงตัวเลขของวันใหม่แล้ว: ใช้ตัวเลขทางการของวันนั้นที่เก็บไว้ใน data/turnover.json
        saved = (TURNOVER_DATA if TURNOVER_DATA is not None else load_turnover()).get(max(days)) or {}
        if saved.get("src") == "set" and ok(saved.get("value")):
            return saved["value"], saved.get("vol") or vol, True
    return est, vol, False


def approx(official: bool) -> str:
    return "" if official else "โดยประมาณ"


def render_breadth(fresh: list[dict]) -> str:
    up = sum(1 for r in fresh if r["chg"] > 0)
    down = sum(1 for r in fresh if r["chg"] < 0)
    flat = len(fresh) - up - down
    total, _, off = market_total(fresh)
    return (
        f'<div class="breadth"><div class="label">ภาพรวมหุ้นที่ติดตาม {len(fresh)} ตัว</div>'
        f'<div class="bbar" role="img" aria-label="ขึ้น {up} ไม่เปลี่ยน {flat} ลง {down}">'
        f'<span style="flex:{up};background:var(--g)"></span>'
        f'<span style="flex:{flat};background:var(--mute)"></span>'
        f'<span style="flex:{down};background:var(--r)"></span></div>'
        f'<div class="bnums mono"><span class="u">ขึ้น {up}</span><span>ไม่เปลี่ยน {flat}</span>'
        f'<span class="d">ลง {down}</span></div>'
        + (f'<p class="note">มูลค่าซื้อขายรวมทั้งตลาด (SET + mai) {total:,.0f} ล้านบาท ที่มา: ตลท.</p></div>' if off else
         f'<p class="note">มูลค่าซื้อขายรวมโดยประมาณของหุ้นที่ติดตาม {total:,.0f} ล้านบาท</p></div>')
    )


def fmt_move(r: dict) -> str:
    return f'{esc(r["symbol"])} {sign(r["chg"])}{abs(r["chg"]):,.2f} บาท ({sign(r["pct"])}{abs(r["pct"]):.2f}%)'


def render_summary(top: list[dict], idx: dict | None, fresh: list[dict], data_date: date) -> str:
    """สรุปตลาดประจำวัน สร้างจากข้อมูลที่ดึงได้เท่านั้น ไม่เดาสาเหตุและไม่อ้างข่าวภายนอก"""
    d = thai_date(data_date)
    paras = []

    # 1) ดัชนี
    if idx:
        close = f'{idx["close"]:,.2f}'
        if idx["chg"] is not None:
            verb = "ปรับขึ้น" if idx["chg"] > 0 else ("ปรับลง" if idx["chg"] < 0 else "ไม่เปลี่ยนแปลง")
            move = (f'{verb} {abs(idx["chg"]):,.2f} จุด ({abs(idx["pct"]):.2f}%) จากวันทำการก่อนหน้า'
                    if idx["chg"] else verb + "จากวันทำการก่อนหน้า")
            p1 = f'ตลาดหุ้นไทยวันที่ {d} ดัชนี SET ปิดที่ {close} จุด {move}'
        else:
            p1 = f'ตลาดหุ้นไทยวันที่ {d} ดัชนี SET ปิดที่ {close} จุด'
        if ok(idx["high"]) and ok(idx["low"]):
            p1 += f' โดยระหว่างวันแกว่งตัวในช่วง {idx["low"]:,.2f}–{idx["high"]:,.2f} จุด'
        paras.append(p1)
    else:
        paras.append(f'สรุปตลาดหุ้นไทยวันที่ {d} จากกลุ่มหุ้นที่ติดตาม (ไม่มีข้อมูลดัชนี SET ในรอบนี้)')

    # 2) ความกว้างของตลาด
    n = len(fresh)
    up = sum(1 for r in fresh if r["chg"] > 0)
    down = sum(1 for r in fresh if r["chg"] < 0)
    flat = n - up - down
    total, _, off = market_total(fresh)
    if up >= 2 * max(down, 1) and up > down:
        tone = "หุ้นขึ้นมากกว่าหุ้นลงตั้งแต่ 2 เท่าขึ้นไป"
    elif down >= 2 * max(up, 1) and down > up:
        tone = "หุ้นลงมากกว่าหุ้นขึ้นตั้งแต่ 2 เท่าขึ้นไป"
    else:
        tone = "จำนวนหุ้นขึ้นและหุ้นลงไม่ห่างกันถึง 2 เท่า"
    paras.append(
        f'จากหุ้นที่ติดตาม {n} ตัว มี {up} ตัวปรับขึ้น {down} ตัวปรับลง และ {flat} ตัวไม่เปลี่ยนแปลง '
        f'({up / n * 100:.0f}% ปรับขึ้น) {tone} ' + (f'มูลค่าซื้อขายรวมทั้งตลาด {total:,.0f} ล้านบาท' if off else
                     f'มูลค่าซื้อขายรวมโดยประมาณของกลุ่มนี้ราว {total:,.0f} ล้านบาท'))

    # 3) มูลค่าซื้อขายสูงสุด
    lead = ", ".join(f'{esc(r["symbol"])} {r["value"]:,.0f} ล้านบาท ปิดที่ {r["close"]:,.2f} บาท '
                     f'({sign(r["pct"])}{abs(r["pct"]):.2f}%)' for r in top[:3])
    paras.append(f'หุ้นที่มีมูลค่าซื้อขายโดยประมาณสูงสุด 3 อันดับแรก ได้แก่ {lead}')

    # 4) ขึ้น/ลงมากสุด
    pool, is100 = set100_pool(fresh)
    scope = "ใน SET100" if is100 else "ในกลุ่มที่ติดตาม"
    gain = sorted((r for r in pool if r["pct"] > 0), key=lambda r: r["pct"], reverse=True)[:3]
    lose = sorted((r for r in pool if r["pct"] < 0), key=lambda r: r["pct"])[:3]
    parts = []
    if gain:
        parts.append(f"หุ้นที่ปรับขึ้นสูงสุด{scope} ได้แก่ " + ", ".join(fmt_move(r) for r in gain))
    if lose:
        parts.append(f"หุ้นที่ปรับลงมากที่สุด{scope} ได้แก่ " + ", ".join(fmt_move(r) for r in lose))
    if parts:
        paras.append(" ส่วน".join(parts) if len(parts) == 2 else parts[0])

    body = "".join(f"<p>{p}</p>" for p in paras)

    # กรอบขวา: ตัวเลขสำคัญ
    st = []
    if idx:
        pill = ""
        if idx["chg"] is not None:
            c = cls(idx["chg"])
            pill = (f'<span class="{c} mono">{sign(idx["chg"])}{abs(idx["chg"]):,.2f} '
                    f'({sign(idx["pct"])}{abs(idx["pct"]):.2f}%)</span>')
        st.append(f'<div class="label">ดัชนี SET ปิด</div><div class="kbig mono">{idx["close"]:,.2f}</div>'
                  f'<div class="kchg">{pill}</div>')
        if ok(idx["high"]) and ok(idx["low"]) and idx["high"] > idx["low"]:
            pos = min(max((idx["close"] - idx["low"]) / (idx["high"] - idx["low"]) * 100, 0), 100)
            st.append(f'<div class="krow"><div class="label">ช่วงราคาระหว่างวัน</div>'
                      f'<div class="rng" role="img" aria-label="ปิดที่ {pos:.0f}% ของช่วงสูง-ต่ำ">'
                      f'<i style="left:{pos:.1f}%"></i></div>'
                      f'<div class="bnums mono"><span>{idx["low"]:,.2f}</span><span>{idx["high"]:,.2f}</span></div></div>')
    st.append(f'<div class="krow"><div class="label">หุ้นที่ติดตาม {n} ตัว</div>'
              f'<div class="bbar" role="img" aria-label="ขึ้น {up} ไม่เปลี่ยน {flat} ลง {down}">'
              f'<span style="flex:{up};background:var(--g)"></span>'
              f'<span style="flex:{flat};background:var(--mute)"></span>'
              f'<span style="flex:{down};background:var(--r)"></span></div>'
              f'<div class="bnums mono"><span class="u">ขึ้น {up}</span><span>เท่าเดิม {flat}</span>'
              f'<span class="d">ลง {down}</span></div></div>')
    st.append(f'<div class="krow"><div class="label">มูลค่าซื้อขายรวม{approx(off)}</div>'
              f'<div class="kmid mono">{total:,.0f} <small>ล้านบาท</small></div></div>')
    if top:
        st.append(f'<div class="krow"><div class="label">มูลค่าซื้อขายสูงสุด</div>'
                  f'<div class="kmid mono">{esc(top[0]["symbol"])} <small>{top[0]["value"]:,.0f} ล้านบาท</small></div></div>')
    return (f'<h2 id="summary-h">สรุปตลาดหุ้นไทยวันที่ {esc(d)}</h2>'
            f'<p class="lede">สรุปจากราคาปิด อัปเดตทุกวันทำการหลังตลาดปิด เวลาประมาณ 17:30 น.</p>'
            f'<div class="cols2 sumgrid"><div class="card sumtxt">{body}</div>'
            f'<aside class="card g sumstat" aria-label="ตัวเลขสำคัญของวัน">{"".join(st)}</aside></div>')


def render_spark(idx: dict | None) -> str:
    """กราฟเส้นดัชนี SET ระหว่างวัน (SVG) แกนเวลา 10:00-16:40 น. เส้นประคือราคาปิดวันก่อน"""
    pts = (idx or {}).get("spark") or []
    if len(pts) < 2:
        return ""
    t0, t1 = 9 * 60 + 55, 16 * 60 + 40
    prev = idx.get("prev")
    vals = [v for _, v in pts] + ([prev] if prev else [])
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.12 or 1
    lo, hi = lo - pad, hi + pad
    W, H = 600, 150
    x = lambda m: (min(max(m, t0), t1) - t0) / (t1 - t0) * W
    y = lambda v: H - (v - lo) / (hi - lo) * H
    line = " ".join(f"{x(m):.1f},{y(v):.1f}" for m, v in pts)
    area = f"M{x(pts[0][0]):.1f},{H} L" + line.replace(" ", " L") + f" L{x(pts[-1][0]):.1f},{H} Z"
    up = (idx.get("chg") or 0) >= 0
    col = "var(--g)" if up else "var(--r)"
    base = (f'<line x1="0" x2="{W}" y1="{y(prev):.1f}" y2="{y(prev):.1f}" stroke="var(--outline)" '
            f'stroke-width="1" stroke-dasharray="4 4" vector-effect="non-scaling-stroke"/>') if prev else ""
    lx, ly = x(pts[-1][0]), y(pts[-1][1])
    first, last = pts[0][1], pts[-1][1]
    label = (f"กราฟดัชนี SET ระหว่างวัน จาก {first:,.2f} ถึง {last:,.2f} จุด"
             + (f" เทียบราคาปิดวันก่อน {prev:,.2f} จุด" if prev else ""))
    return (f'<figure class="spark" aria-label="{esc(label)}">'
            + (f'<div class="sleg mono"><i></i>ปิดวันก่อน {prev:,.2f}</div>' if prev else "")
            + f'<div class="sp"><svg viewBox="0 0 {W} {H}" preserveAspectRatio="none" aria-hidden="true" focusable="false">'
            f'<defs><linearGradient id="sg" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0" stop-color="{col}" stop-opacity=".22"/><stop offset="1" stop-color="{col}" stop-opacity="0"/>'
            f'</linearGradient></defs>{base}'
            f'<path d="{area}" fill="url(#sg)"/>'
            f'<polyline points="{line}" fill="none" stroke="{col}" stroke-width="2" stroke-linejoin="round" '
            f'stroke-linecap="round" vector-effect="non-scaling-stroke"/></svg>'
            f'<i class="dot" style="left:{lx / W * 100:.2f}%;top:{ly / H * 100:.2f}%;background:{col}"></i></div>'
            f'<figcaption class="mono">'
            + "".join(f'<span style="left:{x(h * 60 + mm) / W * 100:.1f}%">{h}:{mm:02d}</span>'
                      for h, mm in ((10, 0), (12, 30), (14, 30), (16, 30)))
            + '</figcaption>'
            f'</figure>')


# ---- Heatmap: หุ้นมูลค่าซื้อขายสูงสุด ขนาดตามมูลค่า สีตาม %
HEAT_N = 40


MIN_TILE_PX = 34  # ด้านสั้นสุดของกล่อง heatmap (พิกเซล ที่ความกว้างอ้างอิงของ board)


def squarify(values: list[float], x: float, y: float, w: float, h: float) -> list[tuple[float, float, float, float]]:
    """จัดกล่องแบบ squarified treemap คืนค่า (x, y, w, h) ตามลำดับของ values (เรียงจากมากไปน้อยแล้ว)"""
    out = []
    total = sum(values) or 1
    areas = [v * w * h / total for v in values]

    def worst(row, side):
        t = sum(row)
        return max(max(side * side * r / (t * t), (t * t) / (side * side * r)) for r in row)

    i = 0
    while i < len(areas):
        side = min(w, h)
        row = [areas[i]]
        i += 1
        while i < len(areas) and worst(row + [areas[i]], side) <= worst(row, side):
            row.append(areas[i])
            i += 1
        t = sum(row)
        if w >= h:  # วางเป็นคอลัมน์ด้านซ้าย
            cw = t / h if h else 0
            cy = y
            for a in row:
                ch = a / cw if cw else 0
                out.append((x, cy, cw, ch))
                cy += ch
            x, w = x + cw, w - cw
        else:  # วางเป็นแถวด้านบน
            rh = t / w if w else 0
            cx = x
            for a in row:
                rw = a / rh if rh else 0
                out.append((cx, y, rw, rh))
                cx += rw
            y, h = y + rh, h - rh
    return out


def heat_color(pct: float) -> str:
    """เขียวเมื่อบวก แดงเมื่อลบ เข้มขึ้นตามขนาด % (เต็มที่ ±5%)"""
    if abs(pct) < 0.005:
        return "var(--heat0)"
    t = min(abs(pct) / 5, 1.0)
    return f"color-mix(in srgb,var({'--heatu' if pct > 0 else '--heatd'}) {30 + round(t * 70)}%,var(--heat0))"


def render_heat(rows: list[dict], note: str) -> str:
    top = sorted((r for r in rows if r["value"] > 0), key=lambda r: r["value"], reverse=True)[:HEAT_N]
    if len(top) < 6:
        return ""

    def layout(vals, cw, ch, px, min_px=MIN_TILE_PX):
        # ขยายกล่องเล็กสุดให้กว้างและสูงอย่างน้อย min_px พิกเซล เพื่อให้กดได้ง่าย (Lighthouse touch target ≥ 24px)
        # ชื่อและ % ของทุกกล่องยังแสดงครบ ขนาดกล่องยังเรียงตามมูลค่าซื้อขายเหมือนเดิม
        # ถ้ามีกล่องแคบเกินไป ค่อย ๆ ลดความต่างของขนาด (ยกกำลัง k < 1) ลำดับใหญ่ไปเล็กยังเหมือนเดิม
        rects = squarify(vals, 0, 0, cw, ch)
        k = 1.0
        while k > 0.05 and min(min(w, h) for _, _, w, h in rects) * px < min_px:
            k -= 0.05
            rects = squarify([x ** k for x in vals], 0, 0, cw, ch)
        return rects

    def board(items, cw, ch, px, cls):
        # cw x ch คือสัดส่วนกล่อง, px คือความกว้างจริงโดยประมาณ (พิกเซลต่อ 1 หน่วย) ใช้เลือกขนาดตัวอักษร
        tiles = []
        for r, (x, y, w, h) in zip(items, layout([r["value"] for r in items], cw, ch, px)):
            wp, hp = w * px, h * px
            size = ("xl" if wp >= 150 and hp >= 90 else "l" if wp >= 90 and hp >= 56 else
                    "m" if wp >= 58 and hp >= 40 else "s" if wp >= 36 and hp >= 20 else "xs")
            # กล่องเล็ก: ย่อชื่อหุ้นให้พอดีกับกล่องจริง (หน่วย cqw = % ของความกว้างแผนภาพ) แทนการซ่อนชื่อ
            fit = ""
            if size in ("s", "xs"):
                pl = len(f'{sign(r["pct"])}{abs(r["pct"]):.2f}%')
                fs = min(w / cw * 100 * 0.88 / (max(len(r["symbol"]), 2) * 0.66), h / cw * 100 * 0.4)
                fp = min(w / cw * 100 * 0.9 / (pl * 0.62), fs * 0.9)
                fit = f"--fit:{fs:.2f}cqw;--fitp:{fp:.2f}cqw;"
            tiles.append(
                f'<a class="ht {size}" href="stock-return-calculator/?sym={esc(r["symbol"])}" '
                f'style="left:{x / cw * 100:.3f}%;top:{y / ch * 100:.3f}%;width:{w / cw * 100:.3f}%;height:{h / ch * 100:.3f}%;'
                f'{fit}background:{heat_color(r["pct"])}" '
                f'title="{esc(r["symbol"])} {r["close"]:,.2f} บาท ({sign(r["pct"])}{abs(r["pct"]):.2f}%) มูลค่า {r["value"]:,.0f} ล้านบาท">'
                f'<b>{esc(r["symbol"])}</b><span class="mono">{sign(r["pct"])}{abs(r["pct"]):.2f}%</span></a>')
        return f'<div class="heat {cls}">{"".join(tiles)}</div>'

    return (f'<div role="group" aria-label="แผนภาพหุ้นที่มีมูลค่าซื้อขายสูงสุด ขนาดกล่องตามมูลค่าซื้อขาย '
            f'สีเขียวคือราคาขึ้น สีแดงคือราคาลง">'
            + board(top, 200, 100, 5.5, "hd")  # จอใหญ่ 40 ตัว กล่อง 2:1
            + board(top[:24], 100, 100, 3.4, "hm")  # มือถือ 24 ตัว กล่องสี่เหลี่ยมจัตุรัส
            + '</div><div class="hlegend mono" aria-hidden="true"><span>−5%</span><i class="d"></i><span>0</span><i class="u"></i><span>+5%</span></div>'
            f'<p class="note">{note} ขนาดกล่องตามมูลค่าซื้อขายโดยประมาณ กดที่กล่องเพื่อคำนวณผลตอบแทนของหุ้นตัวนั้น '
            '<a href="#stocks">ดูข้อมูลเดียวกันแบบตาราง</a></p>')

LIVE: dict = {}  # ชิ้นส่วนหน้าแรกที่เปลี่ยนตามราคา เขียนเป็น site/live.json ให้หน้าเว็บดึงไปอัปเดตเอง


# ---- กราฟดัชนีหลายช่วงเวลา + ตัวเลขสำคัญ + การ์ดดัชนีย่อย (ส่วนบนของหน้าแรก)
RANGES = [("1d", "1 วัน"), ("1w", "1 สัปดาห์"), ("1m", "1 เดือน"), ("3m", "3 เดือน"), ("1y", "1 ปี")]
TILE_INDICES = ("SET50", "SET100", "mai")
TURNOVER = ROOT / "data" / "turnover.json"  # มูลค่าซื้อขายรวมรายวัน (โดยประมาณ) ใช้วาดกราฟเล็กในการ์ดมูลค่าซื้อขาย
TURNOVER_DATA: dict | None = None


def fetch_set_series(t) -> dict:
    """ข้อมูลดัชนี SET ย้อนหลังสำหรับกราฟ: 1 สัปดาห์ (ราย 30 นาที) และรายวันย้อนหลัง 1 ปี"""
    out = {"week": [], "daily": {}}
    try:
        w = t.history(period="5d", interval="30m", auto_adjust=False).dropna(subset=["Close"])
        out["week"] = [(k.to_pydatetime().astimezone(TZ), float(v)) for k, v in w["Close"].items()]
    except Exception as e:
        print("คำเตือน: ดึงกราฟ 1 สัปดาห์ไม่ได้:", repr(e), file=sys.stderr)
    try:
        d = t.history(period="1y", interval="1d", auto_adjust=False).dropna(subset=["Close"])
        daily = {k.date(): float(v) for k, v in d["Close"].items()}
        if len(daily) < 20:  # Yahoo บางครั้งส่งข้อมูลรายวันของดัชนีไทยมาแค่วันเดียว ใช้รายชั่วโมงแทน
            h = t.history(period="1y", interval="1h", auto_adjust=False).dropna(subset=["Close"])
            last = h["Close"].groupby([k.astimezone(TZ).date() for k in h.index]).last()
            daily = {**{k: float(v) for k, v in last.items()}, **daily}
        out["daily"] = daily
    except Exception as e:
        print("คำเตือน: ดึงกราฟรายวันย้อนหลังไม่ได้:", repr(e), file=sys.stderr)
    return out


def nice_ticks(lo: float, hi: float, n: int = 4) -> list[float]:
    import math
    span = (hi - lo) or 1
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    first = math.ceil(lo / step) * step
    out, v = [], first
    while v <= hi + 1e-9:
        out.append(round(v, 6))
        v += step
    return out


def short_date(d: date) -> str:
    return f"{d.day} {TH_MONTHS[d.month - 1]}"


def chart_panel(key: str, pts: list[tuple[float, float]], xlabels: list[tuple[float, str]], x0: float, x1: float,
                base: float | None, label: str, hidden: bool) -> str:
    """แผงกราฟเส้น 1 ช่วงเวลา: pts = [(x, ค่า)], xlabels = [(x, ข้อความ)]"""
    vals = [v for _, v in pts] + ([base] if base else [])
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.1 or 1
    lo, hi = lo - pad, hi + pad
    W, H = 600, 220
    x = lambda m: (min(max(m, x0), x1) - x0) / ((x1 - x0) or 1) * W
    y = lambda v: H - (v - lo) / (hi - lo) * H
    up = pts[-1][1] >= (base if base else pts[0][1])
    col = "var(--g)" if up else "var(--r)"
    line = " ".join(f"{x(m):.1f},{y(v):.1f}" for m, v in pts)
    area = f"M{x(pts[0][0]):.1f},{H} L" + line.replace(" ", " L") + f" L{x(pts[-1][0]):.1f},{H} Z"
    ticks = nice_ticks(lo, hi)
    dec = 0 if (ticks[1] - ticks[0] if len(ticks) > 1 else 1) >= 1 else 1
    grid = "".join(f'<line x1="0" x2="{W}" y1="{y(t):.1f}" y2="{y(t):.1f}" class="cg" vector-effect="non-scaling-stroke"/>'
                   for t in ticks)
    basel = (f'<line x1="0" x2="{W}" y1="{y(base):.1f}" y2="{y(base):.1f}" class="cb" vector-effect="non-scaling-stroke"/>'
             if base else "")
    lx, ly = x(pts[-1][0]), y(pts[-1][1])
    return (f'<figure class="cpanel" data-r="{key}"{" hidden" if hidden else ""}>'
            f'<div class="cbox" role="img" aria-label="{esc(label)}"><svg viewBox="0 0 {W} {H}" preserveAspectRatio="none" aria-hidden="true" focusable="false">'
            f'<defs><linearGradient id="cg-{key}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{col}" stop-opacity=".28"/>'
            f'<stop offset="1" stop-color="{col}" stop-opacity="0"/></linearGradient></defs>{grid}{basel}'
            f'<path d="{area}" fill="url(#cg-{key})"/>'
            f'<polyline points="{line}" fill="none" stroke="{col}" stroke-width="2.2" stroke-linejoin="round" '
            f'stroke-linecap="round" vector-effect="non-scaling-stroke"/></svg>'
            f'<i class="dot" style="left:{lx / W * 100:.2f}%;top:{ly / H * 100:.2f}%;background:{col};color:{col}"></i>'
            f'<div class="yl mono" aria-hidden="true">'
            + "".join(f'<span style="top:{y(t) / H * 100:.1f}%">{t:,.{dec}f}</span>' for t in ticks)
            + '</div></div><figcaption class="mono" aria-hidden="true">'
            + "".join(f'<span style="left:{x(m) / W * 100:.1f}%">{esc(s)}</span>' for m, s in xlabels)
            + '</figcaption></figure>')


def render_chart(idx: dict | None) -> str:
    """กราฟดัชนี SET พร้อมปุ่มเลือกช่วงเวลา 1 วัน / 1 สัปดาห์ / 1 เดือน / 3 เดือน / 1 ปี"""
    if not idx:
        return ""
    panels: dict[str, tuple] = {}
    pts = idx.get("spark") or []
    if len(pts) >= 2:
        t0, t1 = 9 * 60 + 55, 16 * 60 + 40
        panels["1d"] = (pts, [(h * 60 + m, f"{h}:{m:02d}") for h, m in ((10, 0), (12, 30), (14, 30), (16, 30))],
                        t0, t1, idx.get("prev"),
                        f"กราฟดัชนี SET ระหว่างวัน จาก {pts[0][1]:,.2f} ถึง {pts[-1][1]:,.2f} จุด")
    week = (idx.get("series") or {}).get("week") or []
    if len(week) >= 4:
        wp = [(i, v) for i, (_, v) in enumerate(week)]
        days, xl = set(), []
        for i, (tt, _) in enumerate(week):
            if tt.date() not in days:
                days.add(tt.date())
                xl.append((i, short_date(tt.date())))
        panels["1w"] = (wp, xl, 0, len(wp) - 1, None,
                        f"กราฟดัชนี SET 1 สัปดาห์ จาก {week[0][1]:,.2f} ถึง {week[-1][1]:,.2f} จุด")
    daily = sorted(((idx.get("series") or {}).get("daily") or {}).items())
    if daily and idx.get("date") and idx.get("close"):
        daily = [(d, v) for d, v in daily if d != idx["date"]] + [(idx["date"], idx["close"])]
        daily.sort()
    for key, n, name in (("1m", 22, "1 เดือน"), ("3m", 66, "3 เดือน"), ("1y", 260, "1 ปี")):
        seg = daily[-n:]
        if len(seg) < 5 or (key != "1m" and len(seg) <= len(daily[-22:]) and "1m" in panels):
            continue  # ข้อมูลไม่พอ หรือยาวไม่ต่างจากช่วงที่สั้นกว่า
        dp = [(i, v) for i, (_, v) in enumerate(seg)]
        step = max(1, (len(seg) - 1) // 3)
        xl = [(i, short_date(seg[i][0]) if key != "1y" else f"{TH_MONTHS[seg[i][0].month - 1]} {str(seg[i][0].year + 543)[-2:]}")
              for i in range(0, len(seg), step)][:4]
        panels[key] = (dp, xl, 0, len(dp) - 1, None,
                       f"กราฟดัชนี SET {name} จาก {seg[0][1]:,.2f} ถึง {seg[-1][1]:,.2f} จุด")
    if not panels:
        return ""
    first = next(k for k, _ in RANGES if k in panels)
    tabs = "".join(f'<button type="button" role="tab" data-r="{k}" aria-selected="{"true" if k == first else "false"}" '
                   f'tabindex="{0 if k == first else -1}">{n}</button>'
                   for k, n in RANGES if k in panels)
    body = "".join(chart_panel(k, *panels[k], hidden=(k != first)) for k, _ in RANGES if k in panels)
    return (f'<div class="chart"><div class="ctabs" role="tablist" aria-label="ช่วงเวลาของกราฟ">{tabs}</div>{body}</div>')


def mini_spark(vals: list[float], up: bool) -> str:
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    W, H = 200, 48
    n = len(vals) - 1
    line = " ".join(f"{i / n * W:.1f},{H - 4 - (v - lo) / span * (H - 10):.1f}" for i, v in enumerate(vals))
    col = "var(--g)" if up else "var(--r)"
    return (f'<svg class="msp" viewBox="0 0 {W} {H}" preserveAspectRatio="none" aria-hidden="true" focusable="false">'
            f'<path d="M0,{H} L{line.replace(" ", " L")} L{W},{H} Z" fill="{col}" fill-opacity=".14"/>'
            f'<polyline points="{line}" fill="none" stroke="{col}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>')


def fmt_chg(chg: float | None, pct: float | None, dec: int = 2) -> str:
    if chg is None:
        return '<p class="tc mono">&nbsp;</p>'
    c = cls(chg)
    arrow = "▲" if c == "u" else ("▼" if c == "d" else "")
    p = f" ({sign(pct)}{abs(pct):.2f}%)" if pct is not None else ""
    return f'<p class="tc mono {c}">{arrow} {sign(chg)}{abs(chg):,.{dec}f}{p}</p>'


def load_turnover() -> dict:
    try:
        return json.loads(TURNOVER.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except Exception as e:
        print("คำเตือน: อ่าน turnover.json ไม่ได้:", repr(e), file=sys.stderr)
        return {}


def save_turnover(data: dict | None) -> None:
    if not data:
        return
    keep = sorted(data)[-260:]
    text = json.dumps({k: data[k] for k in keep}, ensure_ascii=False, indent=0)
    TURNOVER.parent.mkdir(exist_ok=True)
    if not TURNOVER.exists() or TURNOVER.read_text(encoding="utf-8") != text:
        TURNOVER.write_text(text, encoding="utf-8")


def render_stats(idx: dict | None, rows: list[dict]) -> str:
    """ตัวเลขสำคัญของวัน: เปิด สูงสุด ต่ำสุด ปิดก่อนหน้า มูลค่าซื้อขาย ปริมาณ"""
    items = []
    f = lambda v: f"{v:,.2f}" if ok(v) else "–"
    if idx:
        items += [("เปิด", f(idx.get("open")), ""), ("สูงสุด", f(idx.get("high")), "u"),
                  ("ต่ำสุด", f(idx.get("low")), "d"), ("ปิดก่อนหน้า", f(idx.get("prev")), "")]
    if rows:
        total, vol, _ = market_total(rows)
        items.append(("มูลค่าซื้อขาย (ล้านบาท)", f'{total:,.0f}', ""))
        if vol:
            items.append(("ปริมาณ (ล้านหุ้น)", f"{vol:,.0f}", ""))
    return "".join(f'<div><dt>{esc(k)}</dt><dd class="mono {c}">{v}</dd></div>' for k, v, c in items)


def render_tiles(board: list[dict], rows: list[dict], data_date: date, intraday_at: str | None) -> str:
    out = []
    for lab in TILE_INDICES:
        i = next((b for b in board if b["label"] == lab), None)
        if not i:
            continue
        spark = [v for _, v in (i.get("spark") or [])]
        up = (i.get("chg") or 0) >= 0
        out.append(f'<div class="tile"><p class="tl">{esc(lab)}</p>'
                   f'<p class="tv mono" data-k="t:{esc(lab)}" data-v="{i["close"]:.4f}">{i["close"]:,.2f}</p>'
                   f'{fmt_chg(i.get("chg"), i.get("pct"))}{mini_spark(spark, up)}</div>')
    if rows:
        total, _, off = market_total(rows)
        hist = TURNOVER_DATA or {}
        series = [hist[k]["value"] for k in sorted(hist) if k < data_date.isoformat()][-19:]
        if intraday_at:
            chg = f'<p class="tc mono">สะสมถึง {esc(intraday_at)}</p>'
        else:
            prev = sum(r.get("pvalue") or 0 for r in rows)
            if off:  # เทียบกับวันก่อนจากตัวเลข ตลท. ที่บันทึกไว้เท่านั้น ไม่ปนกับค่าประมาณ
                pk = [k for k in sorted(hist) if k < data_date.isoformat()]
                prev = hist[pk[-1]]["value"] if pk and hist[pk[-1]].get("src") == "set" else 0
            chg = fmt_chg(total - prev, (total / prev - 1) * 100, 0) if prev else fmt_chg(None, None)
        prevs = series[-1] if series else None
        out.append(f'<div class="tile"><p class="tl">มูลค่าซื้อขาย</p>'
                   f'<p class="tv mono">{total:,.0f}<small>ล้านบาท</small></p>{chg}'
                   f'{mini_spark(series + [total], prevs is None or total >= prevs) if not intraday_at else mini_spark(series, True)}</div>')
    return "".join(out)


def load_holidays(today: date) -> dict[str, str]:
    """วันหยุดตลาดจาก holidays.txt (ตั้งแต่วันนี้ไป 60 วัน) สำหรับป้ายสถานะตลาด"""
    out = {}
    try:
        for line in (ROOT / "holidays.txt").read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip()
            if not line:
                continue
            d, _, name = line.partition(" ")
            try:
                day = date.fromisoformat(d)
            except ValueError:
                continue
            if today <= day <= today + timedelta(days=60):
                out[day.isoformat()] = name.strip() or "วันหยุด"
    except FileNotFoundError:
        pass
    return out


def render_page(top, indices, data_date, now, fresh, news, base, articles=None, live=None, movers=None,
                board=None, board_top=None, board_rows=None) -> str:
    idx = live or next((i for i in indices if i["label"] == "SET"), None)
    tpl = (ROOT / "template.html").read_text(encoding="utf-8")
    intraday = bool(live and live["date"] == now.date() and now.hour < CLOSE_HOUR)
    if idx:
        if idx["chg"] is not None:
            c = cls(idx["chg"])
            pill = (f'<span class="pill {"down" if c == "d" else "up"} mono">'
                    f'{sign(idx["chg"])}{abs(idx["chg"]):,.2f} ({sign(idx["pct"])}{abs(idx["pct"]):.2f}%)</span>')
        else:
            pill = ""
        if intraday:
            at = f' เวลา {idx["time"]:%H:%M} น.' if idx.get("time") else ""
            parts = [f'ล่าสุด {thai_date(idx["date"])}{at}']
        else:
            parts = [f'ราคาปิด {thai_date(idx["date"])}']
        meta = " · ".join(parts)
        close = f'{idx["close"]:,.2f}'
        rng = ""
        if ok(idx["high"]) and ok(idx["low"]) and idx["high"] > idx["low"]:
            pos = min(max((idx["close"] - idx["low"]) / (idx["high"] - idx["low"]) * 100, 0), 100)
            rng = (f'<div class="hrng"><div class="label"><span>ช่วงแกว่งตัว{"ระหว่างวัน" if intraday else "ของวัน"}</span>'
                   f'<span class="mono">{idx["low"]:,.2f} – {idx["high"]:,.2f}</span></div>'
                   f'<div class="rng" role="img" aria-label="อยู่ที่ {pos:.0f}% ของช่วงต่ำสุดถึงสูงสุด">'
                   f'<i style="left:{pos:.1f}%"></i></div></div>')
        label = ("ดัชนี SET วันนี้ และสรุปตลาดหุ้นไทย" if intraday
                 else f"ดัชนี SET วันนี้ · ปิดวันที่ {thai_date(idx['date'])}")
        chg_txt = (f' ({sign(idx["pct"])}{abs(idx["pct"]):.2f}%)' if idx["pct"] is not None else "")
        title = f"SET Index วันนี้ {close} | ข่าวหุ้นไทย และ {TOP_N} อันดับมูลค่าซื้อขาย"
        desc = (f"ดัชนี SET {'ล่าสุด' if intraday else 'ปิด'} {close}{chg_txt} วันที่ {thai_date(idx['date'])} "
                f"พร้อม {TOP_N} อันดับหุ้นมูลค่าซื้อขายโดยประมาณ และข่าวหุ้นไทยล่าสุดแยกหมวด งบการเงิน ปันผล IPO")
    else:
        up = sum(1 for r in fresh if r["chg"] > 0)
        down = sum(1 for r in fresh if r["chg"] < 0)
        flat = len(fresh) - up - down
        close = thai_date(data_date)
        pill = ""
        rng = ""
        meta = (f"ภาพรวมหุ้นที่ติดตาม {len(fresh)} ตัว: ขึ้น {up} · ลง {down} · ไม่เปลี่ยน {flat} "
                f"· ไม่มีข้อมูลดัชนี SET ในรอบนี้")
        label = "ตลาดหุ้นไทยวันนี้ · ปิดตลาดวันที่"
        title = f"ตลาดหุ้นไทยวันนี้ | ข่าวหุ้นไทย และ {TOP_N} อันดับมูลค่าซื้อขาย"
        desc = (f"สรุปตลาดหุ้นไทยวันที่ {thai_date(data_date)} พร้อม {TOP_N} อันดับหุ้นมูลค่าซื้อขายโดยประมาณ "
                f"และข่าวหุ้นไทยล่าสุดแยกหมวด งบการเงิน ปันผล IPO")
    # ชื่อหน้าและคำอธิบายของหน้าแรก (กำหนดเอง) แก้ได้ที่ HOME_TITLE / HOME_DESC ด้านบนของไฟล์
    title, desc = HOME_TITLE, HOME_DESC

    news_nav, news_html, flat_news = render_news(news, latest_news(news))

    canon = ""
    if base:
        canon = (f'<link rel="canonical" href="{esc(base)}">\n'
                 f'<meta property="og:url" content="{esc(base)}">')
    ld = {
        "@context": "https://schema.org",
        "@graph": [
            org_ld(base),
            {"@type": "WebSite", "name": SITE_NAME, "inLanguage": "th",
             **({"@id": base + "#website", "publisher": {"@id": base + "#organization"}} if base else {}),
             **({"url": base, "potentialAction": {"@type": "SearchAction",
                                                  "target": base + "search/?q={search_term_string}",
                                                  "query-input": "required name=search_term_string"}} if base else {})},
            {"@type": "WebPage", "name": title, "description": desc, "inLanguage": "th",
             "dateModified": now.isoformat(),
             **({"@id": base + "#webpage", "url": base, "isPartOf": {"@id": base + "#website"},
                 "publisher": {"@id": base + "#organization"}, "about": {"@id": base + "#organization"}}
                if base else {"publisher": org_ld(base)})},
        ],
    }
    if flat_news:
        ld["@graph"].append({
            "@type": "ItemList", "name": "หัวข้อข่าวหุ้นไทยล่าสุด",
            "itemListElement": [{"@type": "ListItem", "position": n + 1, "url": i["link"], "name": i["title"]}
                                for n, i in enumerate(flat_news[:20])],
        })
    ld["@graph"].append({"@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in FAQ]})
    ld_json = json.dumps(ld, ensure_ascii=False).replace("<", "\\u003c")

    if board_rows and live:
        at = f' เวลา {live["time"]:%H:%M} น.' if live.get("time") else ""
        board_note = f"ข้อมูลระหว่างวัน {thai_date(live['date'])}{at}"
    else:
        board_note = f"ข้อมูลปิดตลาดวันที่ {thai_date(data_date)}"
    prices = {r["symbol"]: round(r["close"], 2) for r in sorted(board_rows or fresh, key=lambda r: r["symbol"])}
    prices_json = json.dumps(prices, ensure_ascii=False).replace("<", "\\u003c")
    global PRICES_MAP
    PRICES_MAP = prices
    for k in ("SUMMARY", "PRICES_JSON", "FOOTER_NAV", "FAQ"):
        if "{{" + k + "}}" not in tpl:
            print(f"คำเตือน: template.html ไม่มีช่อง {{{{{k}}}}} ไฟล์ใน repo อาจเป็นเวอร์ชันเก่า ควรแทนที่ด้วยไฟล์ล่าสุด",
                  file=sys.stderr)
    global SNAPSHOT, TURNOVER_DATA
    TURNOVER_DATA = load_turnover()
    if fresh:  # มูลค่าซื้อขายรวมของวันที่ปิดตลาดแล้ว เก็บไว้วาดกราฟย้อนหลัง
        total, vol, off = market_total(fresh)
        if off or TURNOVER_DATA.get(data_date.isoformat(), {}).get("src") != "set":  # ไม่เขียนทับตัวเลขทางการด้วยค่าประมาณ
            TURNOVER_DATA[data_date.isoformat()] = {"value": round(total, 1), "vol": round(vol, 2),
                                                   **({"src": "set"} if off else {})}
    sidx = next((i for i in indices if i["label"] == "SET"), None)
    summary_html = render_summary(top, sidx, fresh, data_date)
    lead = re.search(r'<div class="card sumtxt"><p>(.*?)</p>', summary_html)
    SNAPSHOT = {"date": data_date.isoformat(), "saved": now.isoformat(timespec="minutes"),
                "summary": re.sub(r'^<h2 id="summary-h">.*?</h2><p class="lede">.*?</p>', "", summary_html),
                "lead": lead.group(1) if lead else "", "rows": render_rows(top), "n": len(top),
                "close": sidx["close"] if sidx else None, "chg": sidx["chg"] if sidx else None,
                "pct": sidx["pct"] if sidx else None, "tracked": len(fresh),
                "official": bool(fresh) and market_total(fresh)[2]}
    repl = {
        "PRICES_JSON": prices_json,
        "TITLE": esc(title), "DESC": esc(desc), "CANONICAL": canon, "JSONLD": ld_json,
        "HERO_LABEL": label, "AUTHOR": esc(SITE_AUTHOR), "INDEX_CLOSE": close, "INDEX_PILL": pill, "INDEX_META": meta, "INDEX_RANGE": rng, "INDEX_CHART": render_chart(idx),
        "HEAT": render_heat(board_rows or fresh, board_note),
        "STATS": render_stats(idx, board_rows or fresh),
        "TOP_HEAD": TOP_HEAD.format(price="ราคาล่าสุด" if board_top else "ราคาปิด"),
        "TILES": render_tiles(board or indices, board_rows or fresh, data_date,
                              f'{live["time"]:%H:%M} น.' if board_rows and live and live.get("time") else None),
        "LIVE_DATE": idx["date"].isoformat() if idx and idx.get("date") else "",
        "LIVE_V": now.isoformat(timespec="seconds"), "ROOT": "",
        "HOLIDAYS": esc(json.dumps(load_holidays(now.date()), ensure_ascii=False)),
        "TOP_N": str(len(board_top or top)), "ROWS": render_rows(board_top or top),
        "MOVERS": render_movers(board_rows or fresh), "INDEX_ROWS": render_index_rows(board or indices),
        "BREADTH": render_breadth(board_rows or fresh), "SECTORS": render_sectors(board_rows or fresh), "BOARD_NOTE": board_note,
        "SUMMARY": summary_html,
        "OG_IMAGE": og_image_tags(base, OG_DEFAULT, "SET Monitor ราคาหุ้น SET วันนี้ สรุปตลาด ข่าวหุ้นไทย"),
        "CALC_LINK": "stock-return-calculator/", "SAV_LINK": "savings-calculator/",
        "NEWS_NAV": news_nav, "NEWS": news_html, "ARTICLES": render_home_articles(articles or []),
        "FAQ": "".join(f"<div><h3>{esc(q)}</h3><p>{esc(a)}</p></div>" for q, a in FAQ),
        "FOOTER_NAV": footer_nav("./", news),
        "DATA_DATE": thai_date(data_date),
        "UPDATED": now.strftime("%d/%m/%Y %H:%M") + " น. (เวลาไทย)",
        "UPDATED_ISO": now.isoformat(timespec="minutes"),
    }
    global LIVE
    LIVE = {"v": repl["LIVE_V"], "date": repl["LIVE_DATE"], "hol": load_holidays(now.date()),
            **{k.lower(): repl[k] for k in ("HERO_LABEL", "INDEX_CLOSE", "INDEX_PILL", "INDEX_META", "INDEX_RANGE",
                                             "INDEX_CHART", "MOVERS", "ROWS", "INDEX_ROWS", "BREADTH", "BOARD_NOTE",
                                             "HEAT", "TOP_N", "STATS", "TILES", "SECTORS")}}
    for k, v in repl.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    return tpl


def render_404(base: str, news: list[dict] | None = None, now: datetime | None = None) -> str:
    """หน้าไม่พบ ใช้ลิงก์แบบเต็ม (URL ของเว็บ) เพราะ GitHub Pages ใช้หน้านี้กับทุก URL ที่ไม่มีอยู่จริง"""
    pre = base or "/"
    now = now or datetime.now(TZ)
    links = [("", "หน้าแรก", "ดัชนี SET ล่าสุด สรุปตลาด และ Top 10"),
             ("summary/", "สรุปตลาดย้อนหลัง", "สรุปตลาดหุ้นไทยทุกวันทำการ"),
             ("articles/", "บทความ", "ความรู้การลงทุนหุ้นไทยสำหรับมือใหม่"),
             ("stock-return-calculator/", "คำนวณผลตอบแทนหุ้น", "กำไรขาดทุนสุทธิหลังค่าคอมและภาษี"),
             ("savings-calculator/", "คำนวณเงินออม", "เงินออมรายเดือนแบบดอกเบี้ยทบต้น")]
    cards = "".join(f'<div><h3><a href="{esc(pre + h)}">{esc(t)}</a></h3><p>{esc(d)}</p></div>' for h, t, d in links)
    body = (f'<section style="padding-top:12px"><p><a class="btn" href="{esc(pre)}">กลับไปหน้าแรก {SITE_NAME}</a></p></section>'
            f'<section aria-labelledby="nf-h"><h2 id="nf-h">หน้าหลักในเว็บ</h2><div class="cols">{cards}</div></section>')
    html_ = simple_page(pre, "", f"ไม่พบหน้าที่ค้นหา", "ไม่พบหน้าที่ค้นหา", "ไม่พบหน้าที่ค้นหา",
                        f'<a href="{esc(pre)}">SET Monitor</a> › <span aria-current="page">ไม่พบหน้า</span>',
                        '<p class="lead">ไม่มีหน้าตามลิงก์นี้ ลิงก์อาจพิมพ์ผิดหรือหน้าถูกย้ายไปแล้ว เลือกหน้าที่ต้องการจากรายการด้านล่างได้</p>',
                        body, [], news or [], now, "")
    return re.sub(r'<meta name="robots" content="[^"]*">', '<meta name="robots" content="noindex">', html_, count=1)


def build(rows, indices, now, news=None, base="", articles=None, live=None, board=None, board_rows=None) -> str:
    if not rows:
        raise RuntimeError("ไม่มีข้อมูลหุ้นเลย")
    latest = max(r["date"] for r in rows)
    fresh = [r for r in rows if r["date"] == latest]  # ตัดหุ้นที่ข้อมูลเก่า/พักการซื้อขาย
    if len(fresh) < MIN_STOCKS:
        raise RuntimeError(f"มีข้อมูลวันที่ {latest} เพียง {len(fresh)} ตัว (ต้องการอย่างน้อย {MIN_STOCKS})")
    top = sorted(fresh, key=lambda r: r["value"], reverse=True)[:TOP_N]
    btop = sorted(board_rows, key=lambda r: r["value"], reverse=True)[:TOP_N] if board_rows else None
    return render_page(top, indices or [], latest, now, fresh, news or [], base, articles, live, None,
                       board, btop, board_rows)


CACHE = ROOT / "cache" / "market.json"


def save_market(rows: list[dict], indices: list[dict]) -> None:
    def enc(r):
        return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in r.items()}
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps({"rows": [enc(r) for r in rows], "indices": [enc(i) for i in indices]},
                                ensure_ascii=False), encoding="utf-8")


def load_market() -> tuple[list[dict], list[dict]] | None:
    try:
        d = json.loads(CACHE.read_text(encoding="utf-8"))

        def dec(r):
            return {k: (date.fromisoformat(v) if k in ("date", "prev_date") and v else v) for k, v in r.items()}
        return [dec(r) for r in d["rows"]], [dec(i) for i in d["indices"]]
    except Exception as e:
        print("คำเตือน: อ่านแคชข้อมูลตลาดไม่ได้:", repr(e), file=sys.stderr)
        return None


# ราคาปิด SET รายวันที่เว็บเก็บเอง เพราะ Yahoo มักส่งข้อมูลรายวันของ ^SET.BK มาแค่วันล่าสุดวันเดียว
# set_closes.json ใน repo = ค่าตั้งต้น (แก้เองได้) ส่วน data/set_closes.json = ค่าที่สะสมจากแต่ละรอบ (บันทึกเข้า repo อัตโนมัติ)
SEED_CLOSES = ROOT / "set_closes.json"
LEGACY_CLOSES = ROOT / "cache" / "set_closes.json"
CLOSES = ROOT / "data" / "set_closes.json"


def load_closes() -> dict[date, dict]:
    hist = {}
    for f in (SEED_CLOSES, LEGACY_CLOSES, CLOSES):
        try:
            for k, v in json.loads(f.read_text(encoding="utf-8")).items():
                if ok(v.get("close")):
                    hist[date.fromisoformat(k)] = v
        except FileNotFoundError:
            pass
        except Exception as e:
            print(f"คำเตือน: อ่าน {f.name} ไม่ได้: {e!r}", file=sys.stderr)
    return hist


def save_closes(hist: dict[date, dict]) -> None:
    CLOSES.parent.mkdir(exist_ok=True)
    keep = sorted(hist)[-400:]
    text = json.dumps({d.isoformat(): hist[d] for d in keep}, ensure_ascii=False, indent=0)
    if not CLOSES.exists() or CLOSES.read_text(encoding="utf-8") != text:
        CLOSES.write_text(text, encoding="utf-8")


INDEX_CLOSES = ROOT / "data" / "index_closes.json"
LEGACY_INDEX_CLOSES = ROOT / "cache" / "index_closes.json"


def fill_index_changes(board: list[dict], now: datetime) -> None:
    """Yahoo มักให้ดัชนีแค่วันล่าสุด จึงเก็บราคาปิดของแต่ละดัชนีไว้เอง แล้วใช้คำนวณส่วนต่างในวันถัดไป"""
    ih = {}
    for f in (LEGACY_INDEX_CLOSES, INDEX_CLOSES):  # ค่าใน data/ ทับค่าเดิมจากแคช
        try:
            for label, rec in json.loads(f.read_text(encoding="utf-8")).items():
                ih.setdefault(label, {}).update(rec)
        except Exception:
            pass
    for i in board:
        d = i.get("date")
        if not d:
            continue
        rec = ih.setdefault(i["label"], {})
        if d < now.date() or now.hour >= CLOSE_HOUR:
            rec[d.isoformat()] = round(i["close"], 2)
        if i["chg"] is None:
            prior = [k for k in rec if k < d.isoformat()]
            if prior:
                p = rec[max(prior)]
                i.update(chg=i["close"] - p, pct=(i["close"] / p - 1) * 100)
        for k in sorted(rec)[:-30]:
            del rec[k]
    INDEX_CLOSES.parent.mkdir(exist_ok=True)
    text = json.dumps({k: dict(sorted(v.items())) for k, v in sorted(ih.items())}, ensure_ascii=False, indent=1)
    if not INDEX_CLOSES.exists() or INDEX_CLOSES.read_text(encoding="utf-8") != text:
        INDEX_CLOSES.write_text(text, encoding="utf-8")


def closing_set(hist: dict[date, dict], day: date) -> dict | None:
    """ข้อมูลดัชนี SET ณ ราคาปิดของวันที่ day พร้อมส่วนต่างจากวันทำการก่อนหน้า"""
    v = hist.get(day)
    if not v:
        return None
    before = [d for d in hist if d < day]
    prev = hist[max(before)]["close"] if before else None
    c = v["close"]
    return {"label": "SET", "date": day, "close": c, "high": v.get("high"), "low": v.get("low"), "prev": prev,
            "chg": c - prev if prev else None, "pct": (c / prev - 1) * 100 if prev else None}


def main() -> int:
    global CUTOFF
    now = datetime.now(TZ)
    CUTOFF = close_cutoff(now)
    optimize_images()
    base = site_url()
    try:
        news = fetch_news()
    except Exception as e:
        print("คำเตือน: โหลดข่าวไม่ได้:", repr(e), file=sys.stderr)
        news = []
    try:
        articles = load_articles(now)
    except Exception as e:  # บทความเป็นส่วนเสริม ไม่ให้ทั้งเว็บล้มเพราะไฟล์บทความผิดรูปแบบ
        print("คำเตือน: สร้างบทความไม่ได้:", repr(e), file=sys.stderr)
        articles = []
    news_only = "--news-only" in sys.argv
    cached = load_market() if news_only else None
    if news_only and not any(c["items"] for c in news):
        print("ผิดพลาด: โหมดอัปเดตข่าว แต่โหลดข่าวไม่ได้เลย จึงไม่เผยแพร่ทับหน้าเดิม", file=sys.stderr)
        return 1
    try:
        if cached:
            rows, indices = cached
            print("ใช้ข้อมูลหุ้นจากแคช อัปเดตเฉพาะข่าว", file=sys.stderr)
        else:
            if news_only:
                print("ไม่พบแคชข้อมูลหุ้น จึงดึงข้อมูลใหม่ทั้งหมด", file=sys.stderr)
            rows, indices = fetch_stocks(load_symbols()), fetch_indices()
        try:
            live = fetch_live_set()
        except Exception as e:  # ถ้าดึงราคาล่าสุดไม่ได้ ส่วนหัวจะใช้ราคาปิดแทน
            print("คำเตือน: ดึงราคา SET ล่าสุดไม่ได้:", repr(e), file=sys.stderr)
            live = None
        try:  # หลังตลาดปิด ใช้ราคาปิดทางการของ ตลท. แทนราคาจาก Yahoo
            off = fetch_official_turnover()
            if (live and off.get("close") and off["date"] == live["date"].isoformat()
                    and (live["date"] < now.date() or now.hour >= CLOSE_HOUR)):
                print(f"ใช้ราคาปิด SET จาก ตลท. {off['close']:,.2f} แทน Yahoo {live['close']:,.2f}", file=sys.stderr)
                live.update(close=off["close"], high=off.get("high", live["high"]), low=off.get("low", live["low"]))
                if live.get("prev"):
                    live.update(chg=live["close"] - live["prev"], pct=(live["close"] / live["prev"] - 1) * 100)
        except Exception as e:
            print("คำเตือน: ใช้ราคาปิดจาก ตลท. ไม่ได้:", repr(e), file=sys.stderr)
        global NAMES
        NAMES = load_names(fetch=not cached)
        hist = load_closes()
        for i in indices:  # ราคาปิดจากตารางรายวันของ Yahoo (ผ่าน closed_only แล้ว)
            if i["label"] == "SET":
                hist.setdefault(i["date"], {"close": i["close"], "high": i["high"], "low": i["low"]})
                if i.get("prev") and i.get("prev_date"):
                    hist.setdefault(i["prev_date"], {"close": i["prev"]})
        if live and (live["date"] < now.date() or now.hour >= CLOSE_HOUR):
            hist[live["date"]] = {"close": round(live["close"], 2), "high": live["high"], "low": live["low"]}
        if live:  # ส่วนต่างของราคาล่าสุด เทียบราคาปิดวันทำการก่อนหน้าที่เก็บไว้
            before = [d for d in hist if d < live["date"]]
            if before:
                p = hist[max(before)]["close"]
                live.update(prev=p, chg=live["close"] - p, pct=(live["close"] / p - 1) * 100)
        latest = max(r["date"] for r in rows) if rows else None
        cset = closing_set(hist, latest) if latest else None
        if cset:  # ใช้ราคาปิดที่ตรงกับวันที่ของข้อมูลหุ้น ในสรุปตลาดและตารางดัชนี
            indices = [cset] + [i for i in indices if i["label"] != "SET"]
        else:
            print(f"คำเตือน: ไม่มีราคาปิด SET ของวันที่ {latest} (เพิ่มใน set_closes.json ได้)", file=sys.stderr)
            indices = [i for i in indices if i["label"] != "SET" or i["date"] == latest]
        save_closes(hist)
        board_rows = None
        if live and latest and live["date"] > latest:  # วันนี้มีการซื้อขายแต่ยังไม่ถึงรอบราคาปิด
            try:  # Top 10, หุ้นขึ้น/ลงสูงสุด และภาพรวมหุ้น ใช้ราคาระหว่างวัน
                lr = [r for r in fetch_stocks(load_symbols(), cut=False, retry=False) if r["date"] == live["date"]]
                board_rows = lr if len(lr) >= MIN_STOCKS else None
                print(f"ราคาระหว่างวัน: {len(lr)} ตัว", file=sys.stderr)
            except Exception as e:
                print("คำเตือน: ดึงราคาหุ้นระหว่างวันไม่ได้ ใช้ราคาปิดแทน:", repr(e), file=sys.stderr)
        try:
            board = fetch_index_board()
        except Exception as e:
            print("คำเตือน: ดึงตารางดัชนีล่าสุดไม่ได้:", repr(e), file=sys.stderr)
            board = None
        if board:
            fill_index_changes(board, now)
        if board and live:  # ให้แถว SET ตรงกับตัวเลขที่ส่วนหัว
            board = [dict(i, close=live["close"], chg=live["chg"], pct=live["pct"]) if i["label"] == "SET" else i
                     for i in board]
        page = build(rows, indices, now, news, base, articles, live, board, board_rows)
        if not cached:
            save_market(rows, indices)
    except Exception as e:
        print("ผิดพลาด:", e, file=sys.stderr)
        return 1
    out = ROOT / "site"
    out.mkdir(exist_ok=True)
    (out / "index.html").write_text(home_only(page), encoding="utf-8")
    (out / "live.json").write_text(json.dumps(LIVE, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    urls = [(base, now.date())] if base else []
    cats = [c for c in news if c["items"]]
    if cats:  # หน้ารวมข่าวทุกหมวด (ปุ่ม "ดูข่าวทั้งหมด" ในหน้าแรก)
        every = {"slug": "all", "name": "ข่าวหุ้นไทยทั้งหมด", "items": latest_news(news, 10**6)}
        shutil.rmtree(out / NEWS_DIR[THAI_URLS] / "page", ignore_errors=True)  # ลบหน้าเก่าที่เกินจำนวนหน้าปัจจุบัน
        for pg in range(1, news_pages(len(every["items"])) + 1):
            folder = out / NEWS_DIR[THAI_URLS] / (f"page/{pg}" if pg > 1 else "")
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "index.html").write_text(
                render_news_page(every, news, now, base, "../" + ("../../" if pg > 1 else ""), pg), encoding="utf-8")
            if base:
                urls.append((base + all_news_path(pg), now.date()))
    for c in cats:
        d, p = page_dir(c["slug"])
        folder = out / d / p
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "index.html").write_text(render_news_page(c, news, now, base), encoding="utf-8")
        if base:
            urls.append((base + rel_url(c["slug"]), now.date()))
    (out / "articles").mkdir(exist_ok=True)
    for pg in range(1, page_count(len(articles)) + 1):
        folder = out / list_path(None, pg)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "index.html").write_text(render_articles_index(articles, news, now, base, page=pg), encoding="utf-8")
        if base:
            first = articles[(pg - 1) * ARTICLES_PER_PAGE] if articles else None
            urls.append((base + list_path(None, pg), first["date"].date() if first else now.date()))
    for a in articles:
        folder = out / "articles" / a["slug"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "index.html").write_text(render_article(a, articles, news, now, base), encoding="utf-8")
        if base:
            urls.append((base + art_url(a), a["date"].date()))
    for t in all_tags(articles):
        tagged = [a for a in articles if tag_slug(t) in {tag_slug(x) for x in a["tags"]}]
        for pg in range(1, page_count(len(tagged)) + 1):
            folder = out / "articles" / "tag" / tag_slug(t) / (f"page/{pg}" if pg > 1 else "")
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "index.html").write_text(
                render_articles_index(tagged, news, now, base, tag=t, every=articles, page=pg), encoding="utf-8")
            if base:
                urls.append((base + list_path(t, pg), tagged[(pg - 1) * ARTICLES_PER_PAGE]["date"].date()))
    # สรุปตลาดรายวันแบบถาวร (รอบเต็มเขียนทับได้ รอบข่าวเพิ่มเฉพาะวันที่ยังไม่มี)
    try:
        migrate_legacy()
        save_snapshot(SNAPSHOT, overwrite=not cached)
        save_turnover(TURNOVER_DATA)
    except Exception as e:
        print("คำเตือน: เก็บสรุปตลาดย้อนหลังไม่ได้:", repr(e), file=sys.stderr)
    arch = load_archive()
    (out / "summary").mkdir(exist_ok=True)
    (out / "summary" / "index.html").write_text(render_summary_index(arch, news, now, base), encoding="utf-8")
    if base:
        urls.append((base + "summary/", arch[0]["d"] if arch else now.date()))
    for n, sm in enumerate(arch):
        folder = out / "summary" / sm["date"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "index.html").write_text(render_summary_day(
            sm, arch[n - 1] if n else None, arch[n + 1] if n + 1 < len(arch) else None, news, now, base), encoding="utf-8")
        if base:
            urls.append((base + f'summary/{sm["date"]}/', sm["d"]))
    for c in CALC_PAGES:  # เครื่องคิดเลขแยกหน้า
        folder = out / c["slug"]
        folder.mkdir(exist_ok=True)
        (folder / "index.html").write_text(render_calc_page(c, page, news, now, base), encoding="utf-8")
        if base:
            urls.append((base + f'{c["slug"]}/', now.date()))
    try:
        pages = load_pages()
    except Exception as e:
        print("คำเตือน: สร้างหน้าเว็บทั่วไปไม่ได้:", repr(e), file=sys.stderr)
        pages = []
    for pg in pages:  # เช่น เกี่ยวกับเรา
        folder = out / pg["slug"]
        folder.mkdir(exist_ok=True)
        (folder / "index.html").write_text(render_static_page(pg, news, now, base), encoding="utf-8")
        if base:
            urls.append((base + f'{pg["slug"]}/', now.date()))
    try:  # ค้นหาในเว็บ
        (out / "search.json").write_text(json.dumps(build_search_index(articles, arch, pages, news),
                                                    ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        (out / "search").mkdir(exist_ok=True)
        (out / "search" / "index.html").write_text(render_search_page(news, now, base), encoding="utf-8")
    except Exception as e:
        print("คำเตือน: สร้างข้อมูลค้นหาไม่ได้:", repr(e), file=sys.stderr)
    if IMAGES_DIR.is_dir():
        shutil.copytree(IMAGES_DIR, out / "images", dirs_exist_ok=True)
    if (ROOT / "assets" / "news").is_dir():  # ภาพประจำหมวดข่าว ใช้แทนเมื่อข่าวไม่มีรูป
        shutil.copytree(ROOT / "assets" / "news", out / "images" / "news", dirs_exist_ok=True)
    if (ROOT / "assets" / "fonts").is_dir():  # ฟอนต์ที่เก็บในเว็บเอง (แทน Google Fonts)
        shutil.copytree(ROOT / "assets" / "fonts", out / "fonts", dirs_exist_ok=True)
    if IMG_INFO:  # รูป WebP ที่ย่อแล้ว
        (out / "images" / "w").mkdir(parents=True, exist_ok=True)
        for info in IMG_INFO.values():
            for _, n in info["set"]:
                shutil.copy2(IMG_CACHE / n, out / "images" / "w" / n)
    if (ROOT / "admin").is_dir():
        shutil.copytree(ROOT / "admin", out / "admin", dirs_exist_ok=True)
    (out / "404.html").write_text(render_404(base, news, now), encoding="utf-8")
    if (IMAGES_DIR / "icon-192.png").is_file():  # ไอคอนตอนเพิ่มเว็บไปหน้าจอโฮม (Android)
        (out / "manifest.webmanifest").write_text(json.dumps({
            "name": SITE_NAME, "short_name": SITE_NAME, "lang": "th", "start_url": "./", "scope": "./",
            "display": "standalone", "background_color": "#F6F8FA", "theme_color": "#172B4D",
            "icons": [{"src": "images/icon-192.png", "sizes": "192x192", "type": "image/png"},
                      {"src": "images/icon-512.png", "sizes": "512x512", "type": "image/png"},
                      {"src": "images/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}],
        }, ensure_ascii=False, indent=1), encoding="utf-8")
    if base:
        (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {base}sitemap.xml\n", encoding="utf-8")
        entries = "".join(f"  <url><loc>{esc(u)}</loc><lastmod>{d.isoformat()}</lastmod></url>\n"
                          for u, d in urls)
        (out / "sitemap.xml").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + entries + '</urlset>\n',
            encoding="utf-8")
    else:
        print("คำเตือน: ไม่ทราบ URL เว็บ จึงไม่สร้าง canonical/sitemap (ตั้งค่า SITE_URL ได้)", file=sys.stderr)
    print("เขียน site/index.html เรียบร้อย")
    return 0


if __name__ == "__main__":
    sys.exit(main())
