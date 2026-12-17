// ตัวเรียกอัปเดตราคาระหว่างตลาดเปิด (Cloudflare Worker + Cron Trigger)
// GitHub ไม่รันตารางเวลา "ทุก 10 นาที" ตรงเวลา (จริง ๆ ห่างกัน 40–90 นาที) หน้าเว็บจึงไม่อัปเดตระหว่างวัน
// Worker นี้สั่งรัน workflow update-site แบบ mode=live ทุก 5 นาที ช่วงตลาดเปิด จันทร์–ศุกร์
// และหลังตลาดปิด: 17:30 น. รอบเต็ม (สรุปตลาด + บทความ AI) และ 18:00 น. สร้างเว็บใหม่ให้บทความที่ตั้งเวลาไว้ขึ้นเว็บ
//
// ตัวแปรที่ต้องตั้งใน Worker:
//   GITHUB_TOKEN (Secret)  Fine-grained token เฉพาะ repo set-monitor สิทธิ์ Actions: Read and write
//   GITHUB_REPO            เช่น Kklover1230/set-monitor (ไม่ตั้ง = ค่านี้)
//   WORKFLOW               ไม่ตั้ง = update.yml

const THAI_HOLIDAYS_URL = (repo) => `https://raw.githubusercontent.com/${repo}/main/holidays.txt`;

async function isHoliday(repo, ymd) {
  try {
    const r = await fetch(THAI_HOLIDAYS_URL(repo), { cf: { cacheTtl: 3600 } });
    if (!r.ok) return false;
    return (await r.text()).split("\n").some((l) => l.trim().startsWith(ymd));
  } catch {
    return false;
  }
}

// Cron ของรอบเต็ม (ต้องตรงกับที่ตั้งใน Trigger Events ทุกตัวอักษร) cron อื่นทั้งหมดเป็นรอบ live
const FULL_CRON = "30 10 * * mon-fri"; // 17:30 น. เวลาไทย

async function dispatch(env, mode) {
  const repo = env.GITHUB_REPO || "Kklover1230/set-monitor";
  const wf = env.WORKFLOW || "update.yml";
  const r = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/${wf}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "set-monitor-live-trigger",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ref: "main", inputs: { mode } }),
  });
  return { status: r.status, body: r.status === 204 ? "" : await r.text() };
}

export default {
  async scheduled(event, env, ctx) {
    const repo = env.GITHUB_REPO || "Kklover1230/set-monitor";
    const ymd = new Date(Date.now() + 7 * 3600 * 1000).toISOString().slice(0, 10); // วันที่เวลาไทย
    if (await isHoliday(repo, ymd)) {
      console.log("วันหยุดตลาด ไม่สั่งรัน", ymd);
      return;
    }
    const mode = (event.cron || "").trim() === FULL_CRON ? "full" : "live";
    const res = await dispatch(env, mode);
    console.log("dispatch", mode, event.cron, res.status, res.body);
  },
  // เปิด URL ของ Worker เพื่อดูว่ายังทำงานอยู่ (ไม่สั่งรัน workflow)
  async fetch() {
    return new Response("set-monitor live trigger: OK\n", { headers: { "Content-Type": "text/plain; charset=utf-8" } });
  },
};
