# คลังความรู้ทาง DIGITAL (`led-digital-news`)

โปรเจกต์อัตโนมัติสำหรับดึงข่าวสารด้านดิจิทัลและความปลอดภัยไซเบอร์จากแหล่งข่าวที่เชื่อถือได้ แล้วเรียบเรียงเป็นบทความภาษาไทยทางการสำหรับหมวด **"คลังความรู้ทาง DIGITAL"** ทำงานอัตโนมัติผ่าน GitHub Actions ทุกวันพุธและวันศุกร์ เวลา 08:30 น. (UTC+7)

## โมเดล AI ที่รองรับ

- **OpenRouter Free Tier (แนะนำ — ฟรี 100% ไม่ต้องผูกบัตรเครดิต)**: ใส่ Secret ชื่อ `OPENROUTER_API_KEY` (สมัครฟรีด้วย Google/GitHub ที่ https://openrouter.ai/settings/keys) ระบบจะใช้ **`google/gemma-4-31b-it:free`** และสลับไป `openrouter/free` อัตโนมัติหากโควตารอบนั้นเต็ม
- **Gemini API (ทางเลือก)**: หากมี `GEMINI_API_KEY` ที่ใช้งานได้ (และไม่ได้ตั้ง `OPENROUTER_API_KEY` หรือกำหนด `LLM_PROVIDER=gemini`) ระบบจะใช้ `gemini-2.5-flash`

## โครงสร้างโปรเจกต์

- `fetch_news.py` — สคริปต์หลักสำหรับดึง RSS Feed คัดเลือกข่าว 1–2 เรื่องที่ยังไม่ซ้ำ เรียบเรียงบทความภาษาไทย 400–500 คำ และบันทึกลง `drafts/`
- `drafts/` — โฟลเดอร์เก็บไฟล์ฉบับร่างบทความแบบ Markdown ตั้งชื่อตามวันที่ (`YYYY-MM-DD.md`)
- `history.json` — เก็บรายการ URL ข่าวที่เคยสรุปไปแล้วเพื่อป้องกันข่าวซ้ำ
- `requirements.txt` — รายการ Python dependencies
- `.github/workflows/biweekly_digital_knowledge.yml` — GitHub Actions workflow สำหรับรันอัตโนมัติและกดทดสอบรันเอง (`workflow_dispatch`)

## การทดสอบรันบนเครื่อง

```bash
pip install -r requirements.txt

# ทดสอบดึงและคัดกรองข่าวจาก RSS โดยยังไม่เรียก AI
python fetch_news.py --dry-run
```
