# ตัวเรียกอัปเดตราคาระหว่างตลาดเปิด

## ทำไมต้องมี
ใน `update.yml` ตั้งให้รันทุก 10 นาที แต่ GitHub ไม่รับประกันเวลาของตารางเวลา (schedule)
ในทางปฏิบัติรอบ "ทุก 10 นาที" ของ repo นี้รันห่างกัน 40–90 นาที ช่วงตลาดเปิดจึงอาจไม่มีการอัปเดตเลยนานเป็นชั่วโมง

Worker นี้ใช้ Cron Trigger ของ Cloudflare (ตรงเวลากว่า และฟรี) สั่งรัน workflow `update-site` แบบ `mode=live`
ทุก 5 นาที ช่วง 10:00–16:55 น. เวลาไทย จันทร์–ศุกร์ และข้ามวันหยุดตาม `holidays.txt`

## ติดตั้ง (ครั้งเดียว ประมาณ 10 นาที)
1. สร้าง token ที่ GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token
   - Repository access: **Only select repositories** → `set-monitor`
   - Permissions → Repository permissions → **Actions: Read and write** (อย่างอื่นไม่ต้องให้)
   - คัดลอก token เก็บไว้
2. ที่ Cloudflare Dashboard → Workers & Pages → Create → Worker ตั้งชื่อ `set-monitor-live` → Deploy
   → Edit code แล้ววางเนื้อหาไฟล์ `worker.js` แทนของเดิม → Deploy
3. Worker → Settings → Variables and Secrets → Add
   - `GITHUB_TOKEN` ชนิด **Secret** = token จากข้อ 1
   - (ถ้าชื่อ repo ไม่ใช่ `Kklover1230/set-monitor`) `GITHUB_REPO` = `ชื่อผู้ใช้/ชื่อrepo`
4. Worker → Settings → Trigger Events → Add → **Cron Triggers** เพิ่มทีละบรรทัด (เวลาเป็น UTC)
   - `*/5 3-9 * * mon-fri`  ทุก 5 นาที 10:00–16:55 น. เวลาไทย (รอบ live)
   - `30 10 * * mon-fri`  17:30 น. รอบเต็ม: สรุปตลาดจากราคาปิด และบอทเขียนบทความ AI (ต้องพิมพ์ตรงทุกตัวอักษร Worker ใช้ข้อความนี้แยกรอบเต็ม)
   - `0 11 * * mon-fri`  18:00 น. สร้างเว็บใหม่ให้บทความที่ตั้งเวลาไว้ขึ้นเว็บ
5. ทดสอบ: ในหน้า Cron Triggers กด **Trigger scheduled event** (หรือรอรอบถัดไป)
   แล้วดูที่ GitHub → Actions ต้องเห็นรอบ `update-site` ชนิด `workflow_dispatch` ขึ้นมาใหม่

ถ้าใช้ Wrangler: `cd live-trigger && npx wrangler deploy && npx wrangler secret put GITHUB_TOKEN`

## หมายเหตุ
- ราคามาจาก Yahoo Finance ข้อมูลแต่ละรอบจึงช้ากว่าตลาดจริงได้ราว 1–5 นาที บวกเวลารัน workflow ~1 นาที
- หน้าเว็บดึง `live.json` ใหม่ทุก 1 นาทีเองอยู่แล้ว ไม่ต้องรีเฟรชหน้า
- repo สาธารณะใช้ GitHub Actions ได้ฟรี รอบละประมาณ 1 นาที วันละ ~84 รอบ
- ถ้าอยากหยุด: ลบ Cron Trigger ใน Worker หรือ Revoke token
