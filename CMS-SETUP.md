# ติดตั้ง Decap CMS สำหรับเขียนบทความบน SET Monitor

หลังติดตั้งเสร็จ คุณจะเข้าไปเขียนบทความได้ที่ `https://kklover1230.github.io/set-monitor/admin/`
ล็อกอินด้วยบัญชี GitHub ของคุณ เมื่อกดเผยแพร่ CMS จะบันทึกไฟล์ลง repo แล้ว GitHub Actions จะสร้างหน้าเว็บใหม่ให้เองภายในไม่กี่นาที

ทั้งหมดใช้ได้ฟรี และไม่ต้องมีโดเมนของตัวเอง

## ไฟล์ที่เพิ่มเข้ามา

| ไฟล์ | หน้าที่ |
|---|---|
| `admin/index.html` | หน้าจัดการบทความ (Decap CMS) |
| `admin/config.yml` | ตั้งค่า CMS: repo, ช่องข้อมูลบทความ, ที่เก็บรูป |
| `content/articles/*.md` | บทความที่เขียนผ่าน CMS (มีบทความตัวอย่างที่ตั้งเป็นฉบับร่างไว้ 1 เรื่อง) |
| `content/images/` | รูปที่อัปโหลดผ่าน CMS |
| `article_page.html` | เทมเพลตหน้าบทความและหน้ารวมบทความ |
| `cms-auth/worker.js` | ตัวกลางล็อกอิน GitHub ที่นำไปวางบน Cloudflare Worker |

สคริปต์ `update_site.py` จะสร้าง `/articles/` (หน้ารวมบทความ) และ `/articles/<url-บทความ>/` ให้เอง
พร้อมใส่บทความในหน้าแรก (3 เรื่องล่าสุด), sitemap.xml และ schema แบบ Article ที่ Google ใช้

---

## ขั้นที่ 1 อัปโหลดไฟล์ขึ้น GitHub

อัปโหลดไฟล์และโฟลเดอร์ทั้งหมดในชุดนี้ทับของเดิมใน repo `set-monitor` (รวม `requirements.txt` ที่เพิ่ม `markdown` และ `pyyaml`)

## ขั้นที่ 2 สร้าง Cloudflare Worker (ตัวกลางล็อกอิน)

GitHub Pages เป็นเว็บแบบไฟล์อย่างเดียว จึงต้องมีตัวกลางเล็ก ๆ คอยแลกรหัสล็อกอินกับ GitHub แผนฟรีของ Cloudflare ใช้ได้

1. สมัครหรือเข้าสู่ระบบที่ https://dash.cloudflare.com
2. ไปที่ **Workers & Pages** → **Create** → **Create Worker** (เลือกแบบ Hello World)
3. ตั้งชื่อ `set-monitor-cms-auth` แล้วกด **Deploy**
4. กด **Edit code** ลบโค้ดเดิมทั้งหมด วางเนื้อหาจากไฟล์ `cms-auth/worker.js` แล้วกด **Deploy**
5. จด URL ของ Worker ไว้ เช่น `https://set-monitor-cms-auth.ชื่อของคุณ.workers.dev`

## ขั้นที่ 3 สร้าง GitHub OAuth App

1. ไปที่ https://github.com/settings/developers → **OAuth Apps** → **New OAuth App**
2. กรอก
   - **Application name:** `SET Monitor CMS`
   - **Homepage URL:** `https://kklover1230.github.io/set-monitor/`
   - **Authorization callback URL:** URL ของ Worker ต่อท้ายด้วย `/callback`
     เช่น `https://set-monitor-cms-auth.ชื่อของคุณ.workers.dev/callback`
3. กด **Register application**
4. คัดลอก **Client ID** แล้วกด **Generate a new client secret** และคัดลอก **Client secret** ไว้ (ระบบจะแสดงให้เห็นครั้งเดียว)

## ขั้นที่ 4 ใส่ค่าใน Worker

ใน Cloudflare เปิด Worker `set-monitor-cms-auth` → **Settings** → **Variables and Secrets** → **Add** ทีละตัว

| ชื่อ | ชนิด | ค่า |
|---|---|---|
| `GITHUB_CLIENT_ID` | Text | Client ID จากขั้นที่ 3 |
| `GITHUB_CLIENT_SECRET` | **Secret** | Client secret จากขั้นที่ 3 |
| `ALLOWED_ORIGIN` | Text | `https://kklover1230.github.io` (ไม่มี / ปิดท้าย และไม่มี /set-monitor) |

กด **Deploy** หรือ **Save** ให้ค่ามีผล

## ขั้นที่ 5 ใส่ URL ของ Worker ใน config.yml

แก้ไฟล์ `admin/config.yml` บน GitHub บรรทัดนี้ให้เป็น URL ของ Worker (ไม่มี / ปิดท้าย) แล้ว Commit

```yaml
  base_url: https://set-monitor-cms-auth.ชื่อของคุณ.workers.dev
```

## ขั้นที่ 6 ทดลองใช้

1. รอ GitHub Actions สร้างเว็บเสร็จ (ดูที่แท็บ Actions)
2. เปิด `https://kklover1230.github.io/set-monitor/admin/` แล้วกด **Login with GitHub**
3. เปิดบทความตัวอย่าง "เริ่มลงทุนหุ้นไทยสำหรับมือใหม่ ใน 6 ขั้นตอน" ปิดสวิตช์ **ฉบับร่าง** แล้วกด **Publish** เพื่อลองเผยแพร่
4. ภายในไม่กี่นาที บทความจะขึ้นที่ `https://kklover1230.github.io/set-monitor/articles/`

---

## วิธีเขียนบทความให้ดีต่อ SEO

- **หัวข้อบทความ:** ใส่คำที่คนค้นหา ยาวไม่เกินราว 60 ตัวอักษร ระบบใช้เป็น H1 และชื่อหน้าใน Google
- **URL ของบทความ:** ภาษาอังกฤษตัวเล็กคั่นด้วยขีด เช่น `what-is-xd` ตั้งครั้งเดียวแล้วห้ามเปลี่ยน
- **คำอธิบายสั้น:** 120–160 ตัวอักษร แสดงใต้ลิงก์ใน Google
- **รูปปก:** ขนาด 1200×630 px ใช้ตอนแชร์ลิงก์ใน Facebook และ LINE และใส่คำอธิบายรูปด้วย
- **ในเนื้อหา:** ใช้หัวข้อ H2 และ H3 เท่านั้น (H1 มีแล้ว)
- **ตั้งเวลาเผยแพร่:** ใส่วันที่ในอนาคตได้ บทความจะขึ้นเว็บเองในรอบอัปเดตแรกหลังถึงเวลานั้น (เว็บสร้างใหม่ทุก 10 นาที)
- **ฉบับร่าง:** เปิดสวิตช์ไว้ถ้ายังไม่อยากให้ขึ้นเว็บ

## เมื่อมีโดเมนของตัวเองในอนาคต

1. แก้ `site_url` และ `display_url` ใน `admin/config.yml`
2. เพิ่มโดเมนใหม่ใน `ALLOWED_ORIGIN` ของ Worker โดยคั่นด้วยจุลภาค เช่น `https://kklover1230.github.io,https://www.โดเมนของคุณ.com`
3. แก้ **Homepage URL** ของ OAuth App (ไม่ต้องแก้ callback URL)
4. ตั้ง `SITE_URL` ใน workflow เป็นโดเมนใหม่ เพื่อให้ canonical และ sitemap ถูกต้อง

ลิงก์รูปในบทความเขียนเป็น `/images/...` และสคริปต์จะแปลงให้ถูกต้องเอง จึงไม่ต้องแก้บทความเดิม

## แก้ปัญหาเบื้องต้น

- **ล็อกอินแล้วป๊อปอัปค้าง:** ตรวจว่า `ALLOWED_ORIGIN` ตรงกับที่อยู่เว็บทุกตัวอักษร (https, ไม่มี / ปิดท้าย)
- **GitHub แจ้ง redirect_uri mismatch:** callback URL ใน OAuth App ต้องเป็น URL ของ Worker ตามด้วย `/callback`
- **บทความไม่ขึ้นเว็บ:** ดู log ในแท็บ Actions ขั้น "สร้างหน้าเว็บ" สคริปต์จะบอกว่าข้ามไฟล์ไหนเพราะอะไร เช่น URL ไม่ถูกต้อง หรือยังเป็นฉบับร่าง
- **ถ้า repo เป็นแบบ private:** เพิ่มตัวแปร `GITHUB_SCOPE` ใน Worker เป็น `repo`
