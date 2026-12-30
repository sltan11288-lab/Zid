from fastapi import FastAPI, Request
import logging

app = FastAPI()
logging.basicConfig(level=logging.INFO)

@app.post("/webhook/zid")
async def zid_webhook(request: Request):
    data = await request.json()
    logging.info(f"Zid webhook received: {data}")
    # هنا لاحقاً نربط قراءة الطلب (رقم الطلب، SKU، بيانات العميل) وصرف الملف تلقائياً
    return {"status": "ok"}
