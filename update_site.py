name: update-site

on:
  push:
    branches: [main, master]   # แก้ไฟล์แล้ว Commit จะสร้างหน้าเว็บใหม่ทันที
  schedule:
    # เวลา GitHub เป็น UTC: 09:45 UTC = 16:45 น. เวลาไทย (จันทร์–ศุกร์)
    - cron: "45 9 * * 1-5"
    # รอบสำรอง 17:30 น. เผื่อ Yahoo ส่งข้อมูลล่าช้า หรือรอบแรกถูกเลื่อน
    - cron: "30 10 * * 1-5"
  workflow_dispatch:   # กดรันเองได้จากแท็บ Actions

permissions:
  contents: read
  pages: write
  id-token: write

concurrency:
  group: pages
  cancel-in-progress: true

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v6
      - uses: actions/setup-python@v6
        with:
          python-version: "3.12"
          cache: pip
      - run: pip install -r requirements.txt
      - run: python update_site.py
      - uses: actions/configure-pages@v6
      - uses: actions/upload-pages-artifact@v5
        with:
          path: site

  deploy:
    needs: build
    runs-on: ubuntu-latest
    environment:
      name: github-pages
      url: ${{ steps.deployment.outputs.page_url }}
    steps:
      - id: deployment
        uses: actions/deploy-pages@v5
