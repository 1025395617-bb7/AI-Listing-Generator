import time
from fastapi.responses import StreamingResponse
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel#pydantic用于检查格式
import requests
import sqlite3
from datetime import datetime

app = FastAPI(title="跨境电商AI助手API")

# ================= 1. 数据库初始化 =================
DB_PATH = "history.db"


def init_db():
    # 连接数据库（如果 history.db 不存在，会自动创建）
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()#conn连接 连接cursor这个ai cursor是一款基于VS Code深度定制的AI代码编辑器，将AI能力直接集成到编辑器核心交互中而不是以插件形式存在。
    # 创建一张表：如果表不存在的话
    cursor.execute("""
                   CREATE TABLE IF NOT EXISTS listing_history
                   (
                       id
                       INTEGER
                       PRIMARY
                       KEY
                       AUTOINCREMENT,
                       product_name
                       TEXT
                       NOT
                       NULL,
                       result_text
                       TEXT
                       NOT
                       NULL,
                       created_at
                       TEXT
                       NOT
                       NULL
                   )
                   """)
    conn.commit()
    conn.close()


# 启动时自动建表
init_db()


def save_to_db(product_name: str, result_text: str):
    """把生成的结果写进账本"""
    conn = sqlite3.connect(DB_PATH)#SQLite3为轻量级数据库 数据的写入和读取靠cursor
    cursor = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    # ⚠️ 用 ? 占位符，防止 SQL 注入，这是安全规范 cursor.execute意思为cursor执行...
    cursor.execute(
        "INSERT INTO listing_history (product_name, result_text, created_at) VALUES (?, ?, ?)",
        (product_name, result_text, now)
    )
    conn.commit()  # 不 commit 等于没保存！commit记下
    conn.close()


# ================= 2. 接口定义 =================
class ListingRequest(BaseModel):
    product_name: str


DIFY_API_URL = "http://localhost/v1/workflows/run"
DIFY_API_KEY = "app-t0wkB9WbBJTFQx4VsRFC6coc"  # ⚠️ 换成你自己的真实 Key


@app.post("/generate")
def generate_listing(req: ListingRequest):
    headers = {
        "Authorization": f"Bearer {DIFY_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "inputs": {"product_name": req.product_name},
        "response_mode": "blocking",
        "user": "test_user"
    }

    try:
        response = requests.post(DIFY_API_URL, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()

        result_text = data.get("data", {}).get("outputs", {}).get("result", "没找到结果")
        if "</think>" in result_text:
            result_text = result_text.split("</think>")[-1].strip()

        # ✅ 新增：成功生成后，存进数据库账本！
        save_to_db(req.product_name, result_text)

        return {"status": "success", "data": result_text}

    except requests.exceptions.RequestException as e:
        raise HTTPException(status_code=500, detail=f"调用 Dify 失败: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"发生未知错误: {str(e)}")


# ================= 3. 新增：查询历史记录接口 =================
@app.get("/history")
def get_history():
    """查询最近 20 条生成记录"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # 让返回的数据像字典一样好取
    cursor = conn.cursor()
    cursor.execute("SELECT id, product_name, result_text, created_at FROM listing_history ORDER BY id DESC LIMIT 20")
    rows = cursor.fetchall()
    conn.close()

    # 把每行转成普通字典，方便转 JSON
    history_list = [dict(row) for row in rows]
    return {"status": "success", "count": len(history_list), "history": history_list}
# ================= 4. 流式输出演示接口 =================
class StreamRequest(BaseModel):
    text: str

@app.post("/stream_demo")
def stream_demo(req: StreamRequest):
    def generate_words():
        # 先用模拟文本演示“逐词输出”
        demo_text = (
            f"Streaming Demo for {req.text}. "
            "This is like ChatGPT typing word by word. "
            "FastAPI StreamingResponse sends chunks continuously."
        )
        for word in demo_text.split(" "):
            yield word + " "
            time.sleep(0.15)  # 停 0.15 秒，模拟大模型思考输出

    return StreamingResponse(
        generate_words(),
        media_type="text/plain; charset=utf-8"
    )