import json
import time
from fastapi.responses import StreamingResponse#从（fastapi的responses模块）里面，单独请出（StreamingResponses这个类）fastapi.responses是FastAPI专门管理各种响应格式的部门 负责把格式转化为JSONResponses
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel#pydantic用于检查格式
import requests
import sqlite3
from datetime import datetime
from dotenv import load_dotenv
load_dotenv()
DIFY_API_KEY = os.getenv("DIFY_API_KRY")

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
DIFY_API_KEY = os.getenv("DIFY_API_KRY")  # ⚠️ 换成你自己的真实 Key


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
    def generate_words():#generate_words内部生成器 负责把文本逐词输出
        # 先用模拟文本演示“逐词输出”
        demo_text = (
            f"Streaming Demo for {req.text}. "#req.text是用户输入的词 demo_text是一段模拟文本 把用户输入的词填入req.text的位置
            "This is like ChatGPT typing word by word. "
            "FastAPI StreamingResponse sends chunks continuously."
        )
        for word in demo_text.split(" "):#按空格把整段话切成一个个单词
            yield word + " "#yield是生成器 每走到这里就交出一小块 然后暂停 等外面要下一块再继续
            time.sleep(0.15)  # 停 0.15 秒，模拟大模型思考输出 所以每循环一次 就吐出word+" ",然后暂停0.15秒 再吐下一个词

    return StreamingResponse(
        generate_words(),
        media_type="text/plain; charset=utf-8"
    )#StreamingResponse 会不断调用这个生成器，拿到一块就立刻通过 HTTP 发给前端，不等全部生成完。text/plain：告诉浏览器/前端，这是纯文本，不是 JSON。 charset=utf-8：明确编码是 UTF-8，中文不会乱码。
# ================= 5. 真实 Dify 流式生成接口 =================
@app.post("/generate_stream")
def generate_listing_stream(req: ListingRequest):
    """
    真实流式接口：边接收 Dify 的生成内容，边转发给前端；
    结束后自动存入 SQLite 历史记录。
    """
    headers = {
        "Authorization": f"Bearer {DIFY_API_KEY}",
        "Content-Type": "application/json"
    }

    payload = {
        "inputs": {
            "product_name": req.product_name
        },
        "response_mode": "streaming",   # ⚠️ 关键：从 blocking 改成 streaming
        "user": "test_user"
    }

    def generate():
        full_text = ""
        sent_any = False
        think_buffer = ""
        in_think = False

        try:
            with requests.post(
                DIFY_API_URL,
                headers=headers,
                json=payload,
                stream=True,
                timeout=120
            ) as response:
                if response.status_code != 200:
                    error_text = response.text
                    yield f"【Dify调用失败】状态码：{response.status_code}，详情：{error_text[:200]}"
                    return

                # 逐行读取 SSE
                for line in response.iter_lines(decode_unicode=True):
                    if not line:
                        continue

                    # Dify 一般返回 "data: {...}"
                    if line.startswith("data:"):
                        data_str = line[5:].strip()
                    else:
                        data_str = line.strip()

                    try:
                        obj = json.loads(data_str)
                    except json.JSONDecodeError:
                        # 不是 JSON 的行（比如 ping 注释）就跳过
                        continue

                    event = obj.get("event")

                    # 模型正在吐字
                    if event == "text_chunk":
                        chunk_text = obj.get("data", {}).get("text", "")
                        if not chunk_text:
                            continue

                        # 处理 DeepSeek 的 <think> 思考标签：
                        # 如果遇到 <think> 先暂存，不展示给用户，等 </think> 后再展示
                        if "<think>" in chunk_text:
                            in_think = True
                            think_buffer += chunk_text
                            if "</think>" in think_buffer:
                                after_think = think_buffer.split("</think>")[-1]
                                in_think = False
                                think_buffer = ""
                                if after_think:
                                    full_text += after_think
                                    sent_any = True
                                    yield after_think
                            continue

                        if in_think:
                            think_buffer += chunk_text
                            if "</think>" in think_buffer:
                                after_think = think_buffer.split("</think>")[-1]
                                in_think = False
                                think_buffer = ""
                                if after_think:
                                    full_text += after_think
                                    sent_any = True
                                    yield after_think
                            continue

                        full_text += chunk_text
                        sent_any = True
                        yield chunk_text

                    # 整个工作流结束，拿到最终 outputs
                    elif event == "workflow_finished":
                        outputs = obj.get("data", {}).get("outputs", {})
                        final_result = outputs.get("result", "")

                        if final_result:
                            if "</think>" in final_result:
                                final_result = final_result.split("</think>")[-1].strip()

                            # 如果前面没有 text_chunk（比如纯知识库/代码节点），在这里一次性补发
                            if not sent_any:
                                full_text = final_result
                                yield final_result
                            elif not full_text.strip():
                                full_text = final_result
                                yield final_result
                            else:
                                # 以最终 outputs 为准做一次校准（防止前面少了尾巴）
                                full_text = final_result

            # 流结束后入库（清洗一下）
            final_to_save = full_text
            if "</think>" in final_to_save:
                final_to_save = final_to_save.split("</think>")[-1].strip()

            if final_to_save:
                save_to_db(req.product_name, final_to_save)
            else:
                yield "【提示】本次未获取到有效内容，未写入历史记录。"

        except requests.exceptions.RequestException as e:
            yield f"【连接Dify失败】{str(e)}"
        except Exception as e:
            yield f"【流式处理异常】{str(e)}"

    return StreamingResponse(
        generate(),
        media_type="text/plain; charset=utf-8"
    )