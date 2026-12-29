# คลังความรู้ทาง DIGITAL (`led-digital-news`)

โปรเจกต์อัตโนมัติสำหรับดึงข่าวสารด้านดิจิทัลและความปลอดภัยไซเบอร์จากแหล่งข่าวที่เชื่อถือได้ แล้วเรียบเรียงเป็นบทความภาษาไทยทางการด้วย **Gemini API** สำหรับหมวด **"คลังความรู้ทาง DIGITAL"** ทำงานอัตโนมัติผ่าน GitHub Actions ทุกวันพุธและวันศุกร์ เวลา 08:30 น. (UTC+7)

## โครงสร้างโปรเจกต์

- `fetch_news.py` — สคริปต์หลักสำหรับดึง RSS Feed คัดเลือกข่าว 1–2 เรื่องที่ยังไม่ซ้ำ เรียบเรียงบทความภาษาไทย 400–500 คำ และบันทึกลง `drafts/`
- `drafts/` — โฟลเดอร์เก็บไฟล์ฉบับร่างบทความแบบ Markdown ตั้งชื่อตามวันที่ (`YYYY-MM-DD.md`)
- `history.json` — เก็บรายการ URL ข่าวที่เคยสรุปไปแล้วเพื่อป้องกันข่าวซ้ำ
- `requirements.txt` — รายการ Python dependencies
- `.github/workflows/biweekly_digital_knowledge.yml` — GitHub Actions workflow สำหรับรันอัตโนมัติและกดทดสอบรันเอง (`workflow_dispatch`)

## การตั้งค่าบน GitHub

1. ไปที่ **Settings** > **Secrets and variables** > **Actions** > **New repository secret**
   - Name: `GEMINI_API_KEY`
   - Secret: ใส่ API Key จาก Google AI Studio
2. ไปที่ **Settings** > **Actions** > **General** > ส่วน **Workflow permissions**
   - เลือก **Read and write permissions** แล้วกด **Save**
3. ทดสอบรันครั้งแรกที่แท็บ **Actions** > เลือก **Biweekly Digital Knowledge Digest** > กด **Run workflow**

## การทดสอบรันบนเครื่อง

```bash
pip install -r requirements.txt

# ทดสอบดึงและคัดกรองข่าวจาก RSS โดยยังไม่เรียก Gemini API
python fetch_news.py --dry-run

# รันจริง (ต้องตั้งค่า GEMINI_API_KEY ก่อน)
python fetch_news.py
```
