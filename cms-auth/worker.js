// ตัวกลางล็อกอิน GitHub สำหรับ Decap CMS (Cloudflare Worker)
// ตั้งค่าตัวแปรใน Cloudflare: GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET (Secret), ALLOWED_ORIGIN
// ALLOWED_ORIGIN คือที่อยู่เว็บที่เปิดหน้า /admin เช่น https://kklover1230.github.io
// ถ้ามีหลายที่อยู่ (เช่นเพิ่มโดเมนของตัวเอง) คั่นด้วยจุลภาค

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const origins = (env.ALLOWED_ORIGIN || "").split(",").map((s) => s.trim()).filter(Boolean);

    if (url.pathname === "/auth") {
      const state = crypto.randomUUID();
      const gh = new URL("https://github.com/login/oauth/authorize");
      gh.searchParams.set("client_id", env.GITHUB_CLIENT_ID);
      gh.searchParams.set("redirect_uri", `${url.origin}/callback`);
      gh.searchParams.set("scope", env.GITHUB_SCOPE || "public_repo");
      gh.searchParams.set("state", state);
      return new Response(null, {
        status: 302,
        headers: {
          Location: gh.toString(),
          "Set-Cookie": `cms_state=${state}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=600`,
        },
      });
    }

    if (url.pathname === "/callback") {
      const code = url.searchParams.get("code");
      const state = url.searchParams.get("state");
      const cookie = (request.headers.get("Cookie") || "").match(/(?:^|;\s*)cms_state=([^;]+)/);
      if (!code || !state || !cookie || cookie[1] !== state) {
        return page("error", { message: "การยืนยันตัวตนไม่ถูกต้อง ลองล็อกอินใหม่อีกครั้ง" }, origins);
      }
      const res = await fetch("https://github.com/login/oauth/access_token", {
        method: "POST",
        headers: { Accept: "application/json", "Content-Type": "application/json", "User-Agent": "decap-cms-auth" },
        body: JSON.stringify({
          client_id: env.GITHUB_CLIENT_ID,
          client_secret: env.GITHUB_CLIENT_SECRET,
          code,
          redirect_uri: `${url.origin}/callback`,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!data.access_token) {
        return page("error", { message: data.error_description || "รับสิทธิ์จาก GitHub ไม่สำเร็จ" }, origins);
      }
      return page("success", { token: data.access_token, provider: "github" }, origins);
    }

    return new Response("Decap CMS auth: OK", { headers: { "Content-Type": "text/plain; charset=utf-8" } });
  },
};

// หน้าต่างป๊อปอัปส่งผลกลับไปให้หน้า /admin ตามขั้นตอนของ Decap CMS
// ส่งเฉพาะไปยังเว็บที่อยู่ใน ALLOWED_ORIGIN เท่านั้น
function page(status, content, origins) {
  const msg = `authorization:github:${status}:${JSON.stringify(content)}`;
  const html = `<!DOCTYPE html><html lang="th"><head><meta charset="utf-8"><title>กำลังเข้าสู่ระบบ</title></head><body>
<p>กำลังเข้าสู่ระบบ…</p>
<script>
(function () {
  var allowed = ${safe(origins)};
  var msg = ${safe(msg)};
  function receive(e) {
    if (allowed.indexOf(e.origin) === -1) return;
    window.opener.postMessage(msg, e.origin);
    window.removeEventListener("message", receive, false);
    setTimeout(function () { window.close(); }, 500);
  }
  window.addEventListener("message", receive, false);
  allowed.forEach(function (o) { window.opener && window.opener.postMessage("authorizing:github", o); });
})();
</script></body></html>`;
  return new Response(html, {
    headers: { "Content-Type": "text/html; charset=utf-8", "Set-Cookie": "cms_state=; Path=/; Max-Age=0; Secure; HttpOnly" },
  });
}

function safe(v) {
  return JSON.stringify(v).replace(/</g, "\\u003c");
}
