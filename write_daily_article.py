#!/usr/bin/env python3
"""บอทเขียนบทความ "สรุปตลาดหุ้นไทยวันนี้" วันละ 1 บทความ ด้วย Claude API

ใช้งาน (GitHub Actions เรียกให้เองหลังสร้างหน้าเว็บรอบราคาปิด):
    python write_daily_article.py            # เขียนบทความของวันนี้ ถ้ายังไม่มี
    python write_daily_article.py --force    # เขียนทับบทความของวันนี้ (ใช้ตอนทดสอบ)
    python write_daily_article.py --dry-run  # แสดงข้อมูลที่จะส่งให้ AI โดยไม่เรียก API

ข้อมูลที่ใช้:
- สรุปตลาดของวันนี้ใน data/summaries/YYYY-MM-DD.json (update_site.py สร้างไว้ในรอบราคาปิด)
- หัวข้อข่าวของวันนี้จาก Google News RSS (ฟังก์ชัน fetch_news ตัวเดียวกับที่เว็บใช้)

ผลลัพธ์: content/articles/market-summary-YYYY-MM-DD.md (เผยแพร่ทันที draft: false)

จะข้าม (จบแบบไม่ผิดพลาด) เมื่อ: วันเสาร์-อาทิตย์ วันหยุดใน holidays.txt ยังไม่ถึง 17:00 น.
ยังไม่มีสรุปตลาดของวันนี้ มีบทความของวันนี้แล้ว (ทั้งในเครื่องและใน repo) หรือไม่ได้ตั้งค่า ANTHROPIC_API_KEY
"""
import html
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import update_site as us

ROOT = Path(__file__).parent
MODEL = os.environ.get("ARTICLE_MODEL") or "claude-sonnet-5-5"   # เปลี่ยนได้ที่ Settings → Variables (ARTICLE_MODEL)
EFFORT = os.environ.get("ARTICLE_EFFORT") or "medium"
SLUG_PREFIX = "market-summary-"
TAGS = ["สรุปตลาดรายวัน", "ข่าวหุ้นวันนี้"]
MAX_NEWS = 40            # หัวข้อข่าวสูงสุดที่ส่งให้ AI
WRITE_AT = (17, 25)      # เริ่มเขียนได้ตั้งแต่ 17:25 น. (รอบสรุปตลาด 17:30 น.)
PUBLISH_AT = (18, 0)     # เวลาเผยแพร่บทความ (ตั้งเวลาไว้ในไฟล์ หน้าเว็บจะแสดงเมื่อสร้างเว็บรอบ 18:00 น.)

SYSTEM = """คุณเป็นนักเขียนบทความการลงทุนภาษาไทยของเว็บ SET Monitor เขียนสรุปตลาดหุ้นไทยประจำวันให้นักลงทุนรายย่อยและมือใหม่อ่าน
บทความต้องอ่านแล้วเหมือนคนจริงเขียน ติดอันดับ Google ได้ (SEO) และถูกหยิบไปตอบโดยผู้ช่วย AI ได้ง่าย (AEO)

## ความถูกต้อง (สำคัญที่สุด ห้ามละเมิดแม้จะทำให้สำนวนดีขึ้น)
- ใช้เฉพาะตัวเลขที่อยู่ในข้อมูลตลาดที่ให้มา ห้ามแต่งตัวเลข ราคา สถิติ หรือข้อเท็จจริงขึ้นเอง
- ข่าวที่ให้มามีแค่หัวข้อ เล่าได้เฉพาะสิ่งที่หัวข้อบอก ห้ามเติมรายละเอียดที่หัวข้อไม่ได้บอก
- เรียบเรียงด้วยถ้อยคำของคุณเอง ห้ามคัดลอกหัวข้อข่าวมาทั้งประโยค
- ห้ามบอกว่าข่าวใดเป็นสาเหตุที่ดัชนีหรือหุ้นขึ้นลง เว้นแต่หัวข้อข่าวบอกไว้ตรง ๆ ถ้าจะเชื่อมโยงให้ใช้ "อาจ" หรือ "ตลาดจับตา"
- ห้ามแนะนำให้ซื้อ ขาย หรือถือหุ้นตัวใด ห้ามคาดการณ์ราคาหรือเป้าหมายดัชนีเอง
- ทุกครั้งที่อ้างถึงข่าว ใส่ลิงก์ Markdown ไปยัง URL ของข่าวนั้นตามที่ให้มา เช่น [ชื่อสำนักข่าว](URL) ห้ามใช้ URL อื่น

## สไตล์การเขียน
โทน: เป็นกันเอง สุภาพ เหมือนรุ่นพี่นักลงทุนเล่าให้รุ่นน้องฟังตอนเย็นหลังตลาดปิด ใช้ "เรา" หรือพูดกับผู้อ่านตรง ๆ ได้
ใช้ภาษาพูดที่สุภาพ ไม่ใช้ภาษาวิชาการหรือภาษาราชการ และไม่ใช้คำวัยรุ่นหรือคำหยาบ

เปิดเรื่อง (hook): ประโยคแรกดึงคนอ่านทันทีด้วยตัวเลขที่น่าสนใจของวันนี้ คำถามที่นักลงทุนสงสัย หรือสถานการณ์ใกล้ตัว
แล้วตอบภาพรวมของวันให้จบในย่อหน้าแรก
ห้ามขึ้นต้นด้วย "ในยุคปัจจุบัน", "การลงทุนมีความสำคัญ", "วันนี้เราจะพาไป", "หลายคนคงสงสัย" หรือคำเกริ่นลอย ๆ ที่ไม่มีข้อมูล

โครงสร้าง:
- แบ่ง H2 และ H3 ให้ชัด อ่านกวาดสายตาแล้วรู้ว่าแต่ละส่วนพูดเรื่องอะไร
- ย่อหน้าสั้น 2–4 บรรทัด มีย่อหน้าสั้นยาวสลับกันบ้าง
- ศัพท์การเงินที่มือใหม่อาจไม่เข้าใจ (เช่น มูลค่าซื้อขาย แรงขายทำกำไร ปันผล XD กลุ่มพลังงาน ดอกเบี้ยนโยบาย)
  ให้อธิบายด้วยการเปรียบเทียบสั้น ๆ ที่เห็นภาพ วันละ 1–2 จุดพอ อย่าอธิบายทุกคำ
- เมื่อยกตัวเลข ให้ตามด้วยประโยคภาษาพูดที่บอกว่าตัวเลขนั้นแปลว่าอะไร เช่น "พูดง่าย ๆ คือ ..." (อย่าใช้วลีเดิมซ้ำทุกครั้ง)

ตอนจบ: ส่วนสุดท้ายเป็นข้อคิดสั้น ๆ 2–3 ประโยคที่นักลงทุนเอาไปใช้ได้จริงพรุ่งนี้ (เช่น เรื่องที่ควรติดตาม วิธีอ่านข่าว การบริหารความเสี่ยงทั่วไป)
ห้ามสรุปซ้ำสิ่งที่เขียนไปแล้ว และห้ามเจาะจงให้ซื้อขายหุ้นตัวใด

## ห้ามใช้สำนวนแบบ AI
- ห้ามใช้รูป "ไม่ใช่แค่ X แต่ยังเป็น Y", "ไม่ใช่ X แต่คือ Y" เพื่อเพิ่มน้ำหนัก ให้พูดสิ่งที่จะพูดตรง ๆ
- ห้ามปิดย่อหน้าด้วยประโยคสั้นที่พูดซ้ำใจความ เช่น "นี่คือสิ่งที่ต้องจับตา", "ต้องบอกว่าน่าสนใจมาก" และห้ามเขียนวลีห้วน ๆ เรียงกันหลายวลี
- ห้ามวลีทำให้ดูลึกซึ้ง เช่น "แท้จริงแล้ว", "หัวใจสำคัญคือ", "คำถามที่แท้จริงคือ", "สิ่งที่สำคัญที่สุดคือ"
- ห้ามคำเกริ่นก่อนเข้าเรื่อง เช่น "มาดูกันเลย", "เรามาเจาะลึกกัน", "สิ่งที่คุณต้องรู้คือ"
- ห้ามแย้งกับข้อโต้แย้งที่ไม่มีใครพูด เช่น "ไม่ได้หมายความว่า...", "บางคนอาจคิดว่า..."
- ห้ามจัดของเป็นชุดละ 3 อย่างทุกครั้งเพื่อให้ฟังครบ ถ้ามี 2 เรื่องก็เขียน 2 เรื่อง
- ห้ามคำโอ้อวดหรือคำขายของ เช่น "สำคัญอย่างยิ่ง", "จุดเปลี่ยนสำคัญ", "ปรากฏการณ์", "น่าจับตาอย่างยิ่ง", "อนาคตสดใส", "ไม่ควรพลาด"
- ห้ามอ้าง "นักวิเคราะห์มองว่า" หรือ "ผู้เชี่ยวชาญเชื่อว่า" ถ้าหัวข้อข่าวไม่ได้บอกว่าใครพูด
- ห้ามใช้ขีดยาว (—) ใช้จุลภาค เว้นวรรค หรือขึ้นประโยคใหม่แทน
- ใช้ตัวหนาเฉพาะจุดที่จำเป็นจริง ไม่เกิน 2–3 จุดต่อบทความ ห้ามทำรายการที่ทุกข้อขึ้นต้นด้วยหัวข้อตัวหนาตามด้วยโคลอน
- ห้ามอีโมจิ
- ห้ามเริ่มประโยคติดกันหลายประโยคด้วยคำเดียวกัน
- ทุกประโยคต้องให้ข้อมูลใหม่ ถ้าตัดออกแล้วผู้อ่านไม่เสียอะไร ให้ตัดทิ้ง

## SEO และ AEO
- คีย์เวิร์ดหลัก "หุ้นไทยวันนี้" และ "สรุปตลาดหุ้นไทยวันนี้" อยู่ในหัวข้อ คำอธิบาย ย่อหน้าแรก และ H2 อย่างน้อย 1 หัวข้อ อย่างเป็นธรรมชาติ ไม่ยัดซ้ำ
- คีย์เวิร์ดรองตามเนื้อหาจริง เช่น ดัชนี SET วันนี้ ชื่อย่อหุ้นเด่น ข่าวหุ้นวันนี้
- ย่อหน้าแรกต้องตอบ "หุ้นไทยวันนี้เป็นอย่างไร" ได้ครบในตัว (ดัชนีปิดเท่าไร เปลี่ยนแปลงเท่าไร ประเด็นหลักของวัน) ภายในราว 60 คำ
- ใต้ H2 แต่ละหัวข้อ ประโยคแรกตอบหัวข้อนั้นตรง ๆ ก่อนขยายความ
- ระบุวันที่และหน่วยของตัวเลขเสมอ (จุด, %, ล้านบาท, บาท) เพื่อให้ยกประโยคไปอ้างอิงได้โดยไม่ผิดความหมาย"""

TASK = """เขียนบทความ "สรุปตลาดหุ้นไทยวันนี้" ของวันที่ {date_th} จากข้อมูลด้านล่าง

โครงบทความ (body เป็น Markdown ไม่ต้องใส่หัวข้อ H1):
1. ย่อหน้าเปิด: hook + คำตอบภาพรวมของวัน
2. ## หุ้นไทยวันนี้ปิดเท่าไร  ตาราง Markdown ตัวเลขสำคัญ 2 คอลัมน์ (รายการ | ค่า): ดัชนี SET ปิด, เปลี่ยนแปลง, ช่วงระหว่างวัน, หุ้นขึ้น/ลง/เท่าเดิม, มูลค่าซื้อขายรวมโดยประมาณ (ใส่เฉพาะแถวที่มีข้อมูล) แล้วเล่าภาพรวมเป็นภาษาพูด 1–2 ย่อหน้า
3. ## หุ้นเด่นวันนี้  หุ้นมูลค่าซื้อขายสูงสุด และหุ้นที่ขึ้นหรือลงแรง (ตัวเลขจากข้อมูลเท่านั้น)
4. ## ข่าวหุ้นวันนี้ที่น่าสนใจ  4–6 ประเด็นที่สำคัญต่อนักลงทุนหุ้นไทย รวมข่าวเรื่องเดียวกันเป็นข้อเดียว
   ใช้ ### ต่อประเด็น (ระบุชื่อบริษัท/ชื่อย่อหุ้นหรือประเด็นให้ชัด) ตามด้วย 1–3 ประโยคและลิงก์แหล่งข่าว
5. ## ปัจจัยที่ต้องติดตาม  2–3 เรื่อง จากข่าวที่ให้มาเท่านั้น
6. ## ข้อคิดก่อนเปิดตลาดพรุ่งนี้  (ตั้งชื่อหัวข้อใหม่ได้ตามเนื้อหา) takeaway สั้น ๆ ตามสไตล์ที่กำหนด
ไม่ต้องใส่คำถามที่พบบ่อย ลิงก์อ่านต่อ หรือคำเตือนการลงทุนใน body (ระบบใส่ให้เอง) ความยาว body ราว 700–1,000 คำ

ตอบเป็น JSON ตาม schema:
- title: หัวข้อบทความ 45–65 ตัวอักษร ขึ้นต้นด้วย "สรุปหุ้นไทยวันนี้ {date_th}" ตามด้วยตัวเลขดัชนีหรือประเด็นเด่นที่สุด 1 เรื่อง
- description: meta description 120–155 ตัวอักษร มีคำว่า "หุ้นไทยวันนี้" ตัวเลขดัชนีปิด และประเด็นข่าวเด่น เขียนให้อยากคลิกแต่ไม่เกินจริง
- body: เนื้อหา Markdown
- cover_lines: ข้อความบนรูปปก 2–3 บรรทัด บรรทัดละไม่เกิน 18 ตัวอักษร ให้สะดุดตาและอยากคลิก
  เช่น บรรทัดแรกเป็นตัวเลขหรือความเคลื่อนไหวเด่นของดัชนี บรรทัดถัดไปเป็นหุ้นหรือข่าวเด่นของวัน
  ต้องเป็นข้อเท็จจริงจากข้อมูลที่ให้มา ห้ามเกินจริง ห้ามชวนซื้อขาย ห้ามใส่วันที่ (รูปปกมีวันที่อยู่แล้ว)
- faq: คำถามที่พบบ่อย 3–4 ข้อ ที่คนน่าจะค้นเกี่ยวกับตลาดวันนี้ เช่น "หุ้นไทยวันนี้ {date_th} ปิดที่เท่าไร" หรือคำถามเกี่ยวกับหุ้น/ข่าวเด่นของวัน คำตอบข้อละ 1–2 ประโยค ระบุวันที่และตัวเลข ใช้ข้อมูลที่ให้มาเท่านั้น ไม่มีลิงก์

=== ข้อมูลตลาดวันที่ {date_th} (จากราคาปิด) ===
{market}

=== หัวข้อข่าววันนี้ (หมวด | สำนักข่าว | เวลา | หัวข้อ | URL) ===
{news}"""

REVISE = """ด้านล่างคือร่างบทความ (JSON) ที่เขียนจากข้อมูลชุดเดียวกับข้างบน ช่วยขัดเกลาเป็นฉบับสุดท้าย:

1. อ่านทั้งบทความแล้วหาจุดที่ยังฟังเหมือน AI เขียน ตามรายการ "ห้ามใช้สำนวนแบบ AI" เขียนใหม่ให้เหมือนคนเขียนจริง
   (ประโยคยาวสั้นสลับกัน มีน้ำเสียงของรุ่นพี่นักลงทุน ไม่ใช่แค่เปลี่ยนคำทีละจุด)
2. เช็กสไตล์: hook ในประโยคแรก ย่อหน้าสั้น มีการเปรียบเทียบให้เห็นภาพ 1–2 จุด ตัวเลขตามด้วยคำอธิบายภาษาพูด ตอนจบเป็นข้อคิดที่ใช้ได้จริงและไม่ซ้ำของเดิม
3. เทียบทุกตัวเลข ชื่อหุ้น และข้อเท็จจริงกับข้อมูลตลาดและหัวข้อข่าว ถ้าอันไหนไม่มีในข้อมูล ให้ลบหรือแก้ให้ตรง
   ห้ามเพิ่มข้อเท็จจริงใหม่ และห้ามทำข้อมูลที่ถูกต้องในร่างหายไป
4. คงโครง H2/H3 ตาราง ลิงก์แหล่งข่าว คีย์เวิร์ด SEO และเงื่อนไขความยาวของ title, description, cover_lines, faq ไว้ตามเดิม

ตอบเป็น JSON ตาม schema เดิม (ฉบับสุดท้ายทั้งหมด)

=== ร่างบทความ ===
{draft}"""

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "description": {"type": "string"},
        "body": {"type": "string"},
        "cover_lines": {"type": "array", "items": {"type": "string"}},
        "faq": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"q": {"type": "string"}, "a": {"type": "string"}},
                "required": ["q", "a"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["title", "description", "body", "cover_lines", "faq"],
    "additionalProperties": False,
}


def log(*a) -> None:
    print("[บอทบทความ]", *a, file=sys.stderr)


def plain(h: str) -> str:
    """แปลง HTML ของสรุปตลาดเป็นข้อความธรรมดา"""
    h = re.sub(r"</(p|div|tr|h\d|li)>", "\n", h or "")
    h = re.sub(r"</t[dh]>", " | ", h)
    h = re.sub(r"<[^>]+>", " ", h)
    lines = [" ".join(html.unescape(x).split()) for x in h.splitlines()]
    return "\n".join(x for x in lines if x)


def is_holiday(d: date) -> str | None:
    if d.weekday() >= 5:
        return "วันเสาร์-อาทิตย์"
    try:
        for line in (ROOT / "holidays.txt").read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip()
            if line.startswith(d.isoformat()):
                return line.partition(" ")[2].strip() or "วันหยุด"
    except FileNotFoundError:
        pass
    return None


def exists_in_repo(rel: str) -> bool:
    """กันเขียนซ้ำเมื่อ 2 รอบรันต่อกัน: เช็กว่าไฟล์มีอยู่แล้วใน branch บน GitHub หรือยัง"""
    branch = os.environ.get("GITHUB_REF_NAME") or "main"
    try:
        subprocess.run(["git", "fetch", "--quiet", "origin", branch], cwd=ROOT, check=True, timeout=60)
        r = subprocess.run(["git", "cat-file", "-e", f"origin/{branch}:{rel}"], cwd=ROOT, capture_output=True)
        return r.returncode == 0
    except Exception as e:
        log("เช็กไฟล์ใน repo ไม่ได้ (ข้ามการเช็กนี้):", repr(e))
        return False


def market_text(s: dict) -> str:
    parts = [plain(s.get("summary", ""))]
    if s.get("rows"):
        parts.append(f'ตาราง {s.get("n", 10)} อันดับหุ้นมูลค่าซื้อขายสูงสุด '
                     '(อันดับ | ชื่อย่อ | ราคาปิด | เปลี่ยนแปลง | % | มูลค่าล้านบาท):\n' + plain(s["rows"]))
    return "\n\n".join(p for p in parts if p)


def todays_news(day: date) -> list[dict]:
    news = us.fetch_news()
    start = datetime.combine(day - timedelta(days=1), datetime.min.time(), us.TZ).replace(hour=17)
    seen, out = set(), []
    for c in news:
        for i in c["items"]:
            if not i.get("dt") or i["dt"] < start:  # ข่าวตั้งแต่ตลาดปิดเมื่อวาน 17:00 น. ถึงตอนนี้
                continue
            k = us.title_key(i["title"])
            if k in seen:
                continue
            seen.add(k)
            out.append(dict(i, cat=c["name"]))
    out.sort(key=lambda i: i["dt"], reverse=True)
    return out[:MAX_NEWS]


def call_claude(messages: list) -> tuple[dict, str]:
    """เรียก Claude 1 ครั้ง คืนค่า (JSON ที่แปลงแล้ว, ข้อความดิบ)"""
    import anthropic

    client = anthropic.Anthropic()
    kw = dict(model=MODEL, max_tokens=16000, system=SYSTEM, messages=messages,
              output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}})
    try:  # ถ้าโมเดลหลักปฏิเสธคำขอ ให้ API ส่งต่อให้โมเดลสำรองอัตโนมัติ
        r = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)
    except anthropic.BadRequestError as e:
        log("เรียกแบบมีโมเดลสำรองไม่ได้ ลองแบบปกติ:", e.message)
        r = client.messages.create(**kw)
    log(f"โมเดล {r.model} ใช้ token: input {r.usage.input_tokens:,} output {r.usage.output_tokens:,}"
        f" (request {getattr(r, '_request_id', '')})")
    if r.stop_reason == "refusal":
        raise RuntimeError("AI ปฏิเสธการเขียนบทความนี้")
    if r.stop_reason == "max_tokens":
        raise RuntimeError("บทความยาวเกินขีดจำกัด token")
    text = next(b.text for b in r.content if b.type == "text")
    return json.loads(text), text


def write_article(prompt: str) -> dict:
    """รอบแรกเขียนร่าง รอบสองขัดเกลาให้เป็นธรรมชาติและตรวจข้อเท็จจริง (ถ้ารอบสองล้มเหลวใช้ร่างแรก)"""
    first = [{"role": "user", "content": prompt}]
    draft, raw = call_claude(first)
    if os.environ.get("ARTICLE_REVISE", "1") == "0":
        return draft
    try:
        final, _ = call_claude(first + [{"role": "assistant", "content": raw},
                                        {"role": "user", "content": REVISE.format(draft=raw)}])
        if len(str(final.get("body", ""))) < 0.5 * len(str(draft.get("body", ""))):
            log("ฉบับขัดเกลาสั้นผิดปกติ ใช้ร่างแรกแทน")
            return draft
        return final
    except Exception as e:
        log("ขัดเกลารอบสองไม่สำเร็จ ใช้ร่างแรก:", repr(e))
        return draft


def tidy(t: str) -> str:
    """เก็บกวาดสิ่งที่หลุดมา: ขีดยาว และอีโมจิ"""
    t = re.sub(r"\s*—\s*", " ", t)
    t = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]\uFE0F?", "", t)
    return re.sub(r"(?<=\S)[ \t]{2,}", " ", t)


def clean_links(body: str, allowed: set[str]) -> str:
    """ลบลิงก์ที่ไม่ได้มาจากรายการข่าวหรือหน้าเว็บของเราเอง (เก็บข้อความไว้)"""
    def fix(m):
        url = m.group(2).strip()
        if url in allowed or url.startswith("../"):
            return m.group(0)
        log("ลบลิงก์ที่ไม่อยู่ในรายการข่าว:", url[:80])
        return m.group(1)
    return re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", fix, body)


def cover_image(day: date, date_th: str, snap: dict, lines: list) -> Path | None:
    """รูปปก 1200x630 (content/images/market-summary-YYYY-MM-DD.jpg) ถ้าสร้างไม่ได้ บทความจะไม่มีรูปปก"""
    try:
        from make_cover import make_cover
        hist = us.load_closes()
        series = [hist[d]["close"] for d in sorted(hist) if d <= day][-20:]
        lines = [one_line(x, 26) for x in lines if str(x).strip()][:3]
        out = us.IMAGES_DIR / f"{SLUG_PREFIX}{day.isoformat()}.jpg"
        out.parent.mkdir(parents=True, exist_ok=True)
        return make_cover(out, lines, date_th, snap.get("close"), snap.get("chg"), snap.get("pct"), series)
    except Exception as e:
        log("::warning::สร้างรูปปกไม่ได้ บทความจะไม่มีรูปปก:", repr(e))
        return None


def read_more(day: date, date_th: str) -> str:
    """ลิงก์ภายในเว็บ: สรุปตัวเลขของวันนี้ บทความสรุปวันก่อนหน้า และสรุปย้อนหลังทั้งหมด"""
    links = [f"- [ตัวเลขและตาราง 10 อันดับหุ้นมูลค่าซื้อขายสูงสุด วันที่ {date_th}](../../summary/{day.isoformat()}/)"]
    prev = sorted(f for f in (ROOT / "content" / "articles").glob(f"{SLUG_PREFIX}*.md")
                  if f.stem < f"{SLUG_PREFIX}{day.isoformat()}")
    if prev:
        try:
            pd = date.fromisoformat(prev[-1].stem[len(SLUG_PREFIX):])
            links.append(f"- [สรุปหุ้นไทยวันทำการก่อนหน้า ({us.thai_date(pd)})](../{prev[-1].stem}/)")
        except ValueError:
            pass
    links.append("- [สรุปตลาดหุ้นไทยย้อนหลังทุกวัน](../../summary/)")
    links.append("- [บทความความรู้การลงทุนหุ้นไทยทั้งหมด](../)")
    return "อ่านต่อ\n\n" + "\n".join(links)


def one_line(t: str, n: int) -> str:
    t = " ".join(str(t).split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def main() -> int:
    force, dry = "--force" in sys.argv, "--dry-run" in sys.argv
    now = datetime.now(us.TZ)
    day = now.date()
    slug = f"{SLUG_PREFIX}{day.isoformat()}"
    rel = f"content/articles/{slug}.md"
    out = ROOT / rel

    hol = is_holiday(day)
    if hol:
        log(f"วันนี้ตลาดหยุด ({hol}) ไม่เขียนบทความ")
        return 0
    if (now.hour, now.minute) < WRITE_AT and not force:
        log(f"ยังไม่ถึง {WRITE_AT[0]}:{WRITE_AT[1]:02d} น. ไม่เขียนบทความ")
        return 0
    if not force and (out.exists() or exists_in_repo(rel)):
        log(f"มีบทความของวันนี้แล้ว ({rel}) ข้าม")
        return 0
    snap_file = us.ARCHIVE_DIR / f"{day.isoformat()}.json"
    if not snap_file.exists():
        log(f"ยังไม่มีสรุปตลาดของวันนี้ ({snap_file.name}) อาจเพราะข้อมูลราคาปิดยังไม่มา จะลองใหม่รอบถัดไป")
        return 0
    if not os.environ.get("ANTHROPIC_API_KEY") and not dry:
        log("::warning::ไม่พบ ANTHROPIC_API_KEY ใน Secrets ของ repo จึงไม่เขียนบทความ")
        return 0

    snap = json.loads(snap_file.read_text(encoding="utf-8"))
    news = todays_news(day)
    if len(news) < 3:
        log(f"ข่าววันนี้มีแค่ {len(news)} ข่าว ไม่พอสำหรับเขียนบทความ จะลองใหม่รอบถัดไป")
        return 0
    date_th = us.thai_date(day)
    news_txt = "\n".join(f'{i["cat"]} | {i["source"] or "-"} | {i["dt"]:%d/%m %H:%M} | {i["title"]} | {i["link"]}'
                         for i in news)
    prompt = TASK.format(date_th=date_th, date_short=date_th, market=market_text(snap), news=news_txt)
    if dry:
        print(SYSTEM, "\n\n", prompt)
        return 0

    try:
        art = write_article(prompt)
    except Exception as e:  # บทความเป็นส่วนเสริม ไม่ให้การอัปเดตเว็บล้ม
        log("::warning::เขียนบทความไม่สำเร็จ:", repr(e))
        return 0

    body = clean_links(tidy(str(art["body"])).strip(), {i["link"] for i in news})
    body = re.sub(r"^#\s+.*\n+", "", body)  # ตัด H1 ถ้า AI ใส่มา (หน้าเว็บใช้หัวข้อบทความเป็น H1 อยู่แล้ว)
    body += "\n\n---\n\n" + read_more(day, date_th) + ("\n\n"
             "*บทความนี้เรียบเรียงอัตโนมัติด้วย AI จากราคาปิดของตลาดและหัวข้อข่าวจากสำนักข่าวต่าง ๆ "
             "โปรดอ่านรายละเอียดจากแหล่งข่าวต้นทาง ข้อมูลเพื่อการศึกษาเท่านั้น ไม่ใช่คำแนะนำการลงทุน*\n")
    title = one_line(tidy(art["title"]), 80)
    if "หุ้นไทยวันนี้" not in title:
        title = one_line(f"สรุปหุ้นไทยวันนี้ {date_th} {title}", 80)
    faq = [{"q": one_line(tidy(x["q"]), 150), "a": one_line(tidy(x["a"]), 400)} for x in art.get("faq") or []
           if str(x.get("q", "")).strip() and str(x.get("a", "")).strip()][:5]
    pub = now.replace(hour=PUBLISH_AT[0], minute=PUBLISH_AT[1], second=0, microsecond=0)
    live_now = pub <= now  # รอบนี้รันหลังเวลาเผยแพร่แล้ว (เช่น รอบสำรองที่ช้า) ให้ขึ้นเว็บทันที
    if live_now:
        pub = now - timedelta(minutes=1)
    front = {
        "title": title,
        "slug": slug,
        "date": pub.isoformat(timespec="minutes"),
        "description": one_line(tidy(art["description"]), 160),
        "tags": TAGS,
        "draft": False,
    }
    cover = cover_image(day, date_th, snap, art.get("cover_lines") or [])
    if cover:
        front["cover"] = "/images/" + cover.name
        front["cover_alt"] = one_line(" ".join(art.get("cover_lines") or [title]), 120)
    if faq:
        front["faq"] = faq
    import yaml
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("---\n" + yaml.safe_dump(front, allow_unicode=True, sort_keys=False) + "---\n" + body,
                   encoding="utf-8")
    log(f"เขียนบทความแล้ว: {rel} ({title}) เผยแพร่ {pub:%H:%M} น.")
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out and live_now:  # ถ้ายังไม่ถึงเวลาเผยแพร่ ไม่ต้องสร้างเว็บใหม่ รอบ 18:00 น. จะแสดงบทความเอง
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write("written=true\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
