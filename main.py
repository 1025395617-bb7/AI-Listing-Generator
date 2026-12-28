import os
import json
import time
from fastapi.responses import StreamingResponse#从（fastapi的responses模块）里面，单独请出（StreamingResponses这个类，普通接口是 return {...}，一次性全发；StreamingResponse 是一边生成一边发，像挤牙膏。）fastapi.responses是FastAPI专门管理各种响应格式的部门 负责把格式转化为JSONResponses
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel#pydantic用于检查格式
import requests
import sqlite3
from datetime import datetime
from dotenv import load_dotenv
env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
load_dotenv(env_path, override=True)#从dotenv这个第三方库里，单独请出load_dotenv函数 dotenv需要提前安装：pip install python-dotenv 作用是读取项目根目录的.env文件 把它里面的KEY=VALUE塞进系统环境变量
from dotenv import dotenv_values
#真正执行读取动作执行后，.env 里的 DIFY_API_KEY=xxx 就能被 os.getenv("DIFY_API_KEY") 拿到。⚠️ 前提：.env 必须在 fastapi_demo/ 根目录，和 main.py 平级。
DIFY_API_KEY = os.getenv("DIFY_API_KEY")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")
ZHIPU_API_KEY = os.getenv("ZHIPU_API_KEY")

RAG_SESSION = requests.Session()
RAG_SESSION.trust_env = False  # 调国内云端API也直连，避免代理干扰
DIFY_SESSION = requests.Session()
DIFY_SESSION.trust_env = False  # 强制不走系统代理，直连本地Dify


app = FastAPI(title="跨境电商AI助手API")

# ================= 1. 数据库初始化 =================
DB_PATH = "history.db"

# 启动时自动建表
def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS listing_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_name TEXT NOT NULL,
            result_text TEXT NOT NULL,
            created_at TEXT NOT NULL,
            total_tokens INTEGER DEFAULT 0,
            elapsed_time REAL DEFAULT 0
        )
    """)#新增total_tokens INTEGER DEFAULT 0：这次消耗了多少 Token，整数，默认 0。elapsed_time REAL DEFAULT 0：这次生成花了多少秒，浮点数，默认 0。
    conn.commit()

    # 兼容旧数据库：如果缺列就补上
    cursor.execute("PRAGMA table_info(listing_history)")#PRAGMA table_info 就是看表格目前有哪些列；缺 total_tokens 就 ALTER TABLE 加上，旧数据自动补 0。
    cols = [row[1] for row in cursor.fetchall()]#cols = [row[1] ...]：把列名抽出来放列表里。
    if "total_tokens" not in cols:#如果缺 total_tokens / elapsed_time，就用 ALTER TABLE ... ADD COLUMN 给旧表补上，旧数据自动填 0。
        cursor.execute("ALTER TABLE listing_history ADD COLUMN total_tokens INTEGER DEFAULT 0")
    if "elapsed_time" not in cols:
        cursor.execute("ALTER TABLE listing_history ADD COLUMN elapsed_time REAL DEFAULT 0")
    conn.commit()
    conn.close()

init_db()

def save_to_db(product_name: str, result_text: str, total_tokens: int = 0, elapsed_time: float = 0.0):
    conn = sqlite3.connect(DB_PATH)#SQLite3为轻量级数据库 数据的写入和读取靠cursor
    cursor = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute(
        """INSERT INTO listing_history
           (product_name, result_text, created_at, total_tokens, elapsed_time)
           VALUES (?, ?, ?, ?, ?)""",#? 占位符，防止 SQL 注入。
        (product_name, result_text, now, int(total_tokens or 0), float(elapsed_time or 0))#total_tokens or 0 / elapsed_time or 0：如果传进来是 None，就兜底成 0。
    )
    conn.commit()
    conn.close()

#==========================新增“提取指标”的工具小函数===========================
def extract_metrics(data_obj: dict):#extract_metrics()：专门提取指标的“工具人”
    """
    从 Dify 返回的 data 对象里提取 total_tokens 和 elapsed_time。
    做兼容兜底，取不到就返回 0。
    """
    if not isinstance(data_obj, dict):#不同版本 Dify 返回的指标位置可能不一样：有时在 data["data"] 顶层，有时塞在 data["metadata"] 里。这个函数先看顶层data.
        return 0, 0.0

    total_tokens = data_obj.get("total_tokens") or 0
    elapsed_time = data_obj.get("elapsed_time") or 0

    metadata = data_obj.get("metadata") or {}#取不到再看 metadata，哪都没有就返回 0。
    if isinstance(metadata, dict):
        total_tokens = total_tokens or metadata.get("total_tokens") or 0
        elapsed_time = elapsed_time or metadata.get("elapsed_time") or 0

    try:
        total_tokens = int(total_tokens)
    except Exception:
        total_tokens = 0

    try:
        elapsed_time = float(elapsed_time)
    except Exception:
        elapsed_time = 0.0

    return total_tokens, elapsed_time


# ================= 2. 接口定义 =================
class ListingRequest(BaseModel):
    product_name: str


DIFY_API_URL = "http://localhost/v1/workflows/run"
DIFY_API_KEY = os.getenv("DIFY_API_KEY")  # ⚠️ 换成你自己的真实 Key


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
        response = DIFY_SESSION.post(DIFY_API_URL, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()

        result_text = data.get("data", {}).get("outputs", {}).get("result", "没找到结果")
        if "</think>" in result_text:
            result_text = result_text.split("</think>")[-1].strip()

        # ✅ 新增：成功生成后，存进数据库账本！
        data_obj = data.get("data", {}) or {}#data 是 Dify 返回的整体 JSON。data_obj 是里面的 "data" 部分，里面通常有运行指标。
        total_tokens, elapsed_time = extract_metrics(data_obj)
        save_to_db(req.product_name, result_text, total_tokens, elapsed_time)#提取后连同商品名、生成文案一起存库。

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
    cursor.execute(
        "SELECT id, product_name, result_text, created_at, total_tokens, elapsed_time "
        "FROM listing_history ORDER BY id DESC LIMIT 20"
    )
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
        metrics = {"total_tokens": 0, "elapsed_time": 0.0}#记录所用token和生成耗费时间,开头初始化：token和elapsed_time为0。
        full_text = ""#记录目前完整生成的内容，最后用来存数据库。
        sent_any = False#标记“有没有往前端发过任何文本块”，用于兜底。
        think_buffer = ""#暂存 DeepSeek 的 <think>...</think> 思考过程。
        in_think = False#标记当前是不是处在思考标签内部。

        try:
            with DIFY_SESSION.post(
                    DIFY_API_URL,
                    headers=headers,
                    json=payload,
                    stream=True,
                    timeout=120
            ) as response:#with ... as response:上下文管理器，离开代码块自动关闭连接，释放资源。
                if response.status_code != 200:
                    error_text = response.text
                    yield f"【Dify调用失败】状态码：{response.status_code}，详情：{error_text[:200]}"
                    return

                # 逐行读取 SSE
                for line in response.iter_lines(decode_unicode=True):#把响应按行读取，并自动解码成字符串。Dify 流式返回的是 SSE 格式，一行一行来。
                    if not line:
                        continue#if not line: continue：空行跳过。

                    # Dify 一般返回 "data: {...}"
                    if line.startswith("data:"):#SSE 正常长这样：data: {"event": "text_chunk", ...}
                        data_str = line[5:].strip()#line[5:]：从第 5 个字符开始截取，把 data: 切掉。.strip()：把前后空格、换行去掉。
                    else:
                        data_str = line.strip()#不是 data: 开头的（比如注释行、ping）也尝试当 JSON 解析，不行就跳过。

                    try:
                        obj = json.loads(data_str)#把字符串转成 Python 字典。
                    except json.JSONDecodeError:
                        # 不是 JSON 的行（比如 ping 注释）就跳过
                        continue

                    event = obj.get("event")

                    # 模型正在吐字
                    if event == "text_chunk":#text_chunk 表示模型正在流式输出文本。
                        chunk_text = obj.get("data", {}).get("text", "")#chunk_text 是这一小块的文字。
                        if not chunk_text:
                            continue

                        # 处理 DeepSeek 的 <think> 思考标签：如果发现 <think>，进入思考模式，先把内容扣在 think_buffer，不发给前端。
                        # 如果遇到 <think> 先暂存，不展示给用户，等 </think> 后再展示
                        if "<think>" in chunk_text:
                            in_think = True
                            think_buffer += chunk_text
                            if "</think>" in think_buffer:
                                after_think = think_buffer.split("</think>")[-1]#split("</think>")[-1]：取 </think> 后面的正式回答。
                                in_think = False
                                think_buffer = ""
                                if after_think:
                                    full_text += after_think#如果有正式回答，追加到 full_text，通过 yield 发给前端。
                                    sent_any = True
                                    yield after_think
                            continue

                        if in_think:#如果当前处于思考模式，继续往缓冲区塞；
                            think_buffer += chunk_text
                            if "</think>" in think_buffer:#一旦缓冲区里出现 </think>，说明思考结束：
                                after_think = think_buffer.split("</think>")[-1]#split("</think>")[-1]：取 </think> 后面的正式回答。
                                in_think = False#思考结束
                                think_buffer = ""#清空缓冲
                                if after_think:
                                    full_text += after_think#如果有正式回答，追加到 full_text，
                                    sent_any = True
                                    yield after_think#通过 yield 发给前端。
                            continue

                        full_text += chunk_text#不在思考模式，正常文字直接追加到 full_text，并 yield 出去。
                        sent_any = True
                        yield chunk_text

                    # 整个工作流结束，拿到最终 outputs 有些工作流不会发 text_chunk，只在 workflow_finished 的 outputs.result 里给完整结果。
                    elif event == "workflow_finished":
                        outputs = obj.get("data", {}).get("outputs", {})
                        data_obj = obj.get("data", {}) or {}
                        metrics["total_tokens"], metrics["elapsed_time"] = extract_metrics(data_obj)
                        final_result = outputs.get("result", "")#outputs.get("result", "") 要求 Dify 工作流输出节点变量名必须是 result。

                        if final_result:
                            if "</think>" in final_result:
                                final_result = final_result.split("</think>")[-1].strip()

                            # 如果前面没有 text_chunk（比如纯知识库/代码节点），在这里一次性补发
                            if not sent_any:#如果前面压根没发过（sent_any=False），这里一次性补发。
                                full_text = final_result
                                yield final_result
                            elif not full_text.strip():#如果前面发过但结果为空，也补发。
                                full_text = final_result
                                yield final_result
                            else:
                                # 如果前面发过且有内容，用最终的 outputs.result 做一次校准，确保入库的是完整版。
                                full_text = final_result

            # 流结束后入库（清洗一下）
            final_to_save = full_text
            if "</think>" in final_to_save:
                final_to_save = final_to_save.split("</think>")[-1].strip()#流全部读完后，拿 full_text 做最后一次 <think> 清洗。

            if final_to_save:
                save_to_db(
                    req.product_name,
                    final_to_save,
                    metrics["total_tokens"],
                    metrics["elapsed_time"]
                )#如果内容非空，调用昨天写好的 save_to_db()，写进 SQLite listing_history 表。
            else:
                yield "【提示】本次未获取到有效内容，未写入历史记录。"

        except requests.exceptions.RequestException as e:#网络层错误（Dify 没开、超时、502 等）。
            yield f"【连接Dify失败】{str(e)}"
        except Exception as e:#Exception：兜底所有其他错误。
            yield f"【流式处理异常】{str(e)}"

    return StreamingResponse(
        generate(),
        media_type="text/plain; charset=utf-8"
    )
@app.get("/stats")
def get_stats():
    """返回累计生成次数、总 Token、平均耗时"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
        SELECT
            COUNT(*) AS total_count,
            COALESCE(SUM(total_tokens), 0) AS total_tokens,
            COALESCE(AVG(elapsed_time), 0) AS avg_elapsed
        FROM listing_history
    """)#COALESCE(..., 0) 是兜底：旧记录没值也算 0，不会返回 null。COUNT(*) AS total_count：一共生成了多少条。SUM(total_tokens)：所有记录的 Token 加起来。SUM(total_tokens)：所有记录的 Token 加起来。COALESCE(..., 0)：如果表里没数据，SUM/AVG 会返回 NULL，这里兜底成 0，避免前端拿到空值。
    row = dict(cursor.fetchone())
    conn.close()

    return {
        "status": "success",
        "total_count": row["total_count"],
        "total_tokens": row["total_tokens"],
        "avg_elapsed": round(float(row["avg_elapsed"] or 0), 2)#round(..., 2)：平均耗时保留两位小数。
    }
# ================= 6. RAG 知识库问答接口 =================
import math

RAG_DOCS = [
    """商品：防水运动蓝牙耳机 Pro
卖点：IPX7 级防水，游泳可戴；蓝牙 5.3 稳定连接；单次续航 8 小时，配合充电仓 40 小时。
适用场景：跑步、健身、户外运动。支持 Type-C 快充，10 分钟充电听歌 2 小时。""",

    """商品：便携式榨汁机
卖点：USB 充电，容量 500ml，6 叶不锈钢刀头；适合香蕉、草莓、芒果等软水果。
注意：不能打冰块和硬坚果。杯体 BPA-Free，可拆卸清洗。""",

    """商品：宠物自动喂食器
卖点：6L 大容量，可定时定量出粮；支持语音录音呼唤宠物；双电源供电（插电 + 电池备用）。
适用：猫狗通用，出差旅行也可保证按时喂食。""",

    """商品：便携式户外露营风扇
卖点：20000mAh 电池，支持 USB 输出当充电宝；三档风速；带 LED 夜灯。
适用：露营、钓鱼、停电应急。支持 180 度折叠悬挂。"""
]

RAG_CHUNKS = []
RAG_VECTORS = []
RAG_INITIALIZED = False


def get_zhipu_embedding(text: str):
    url = "https://open.bigmodel.cn/api/paas/v4/embeddings"
    headers = {
        "Authorization": f"Bearer {ZHIPU_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {"model": "embedding-2", "input": text}
    resp = RAG_SESSION.post(url, headers=headers, json=payload, timeout=60)
    if resp.status_code != 200:
        raise RuntimeError(f"智谱Embedding失败: {resp.status_code} {resp.text[:200]}")
    return resp.json()["data"][0]["embedding"]


def cosine_sim(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def init_rag_kb():
    global RAG_CHUNKS, RAG_VECTORS, RAG_INITIALIZED
    if RAG_INITIALIZED:
        return

    if not ZHIPU_API_KEY:
        raise RuntimeError("没读到 ZHIPU_API_KEY，请检查 .env")

    # 上下文增强分块：每一行片段都前置商品标题，防止主语丢失
    chunks = []
    for doc in RAG_DOCS:
        lines = [ln.strip() for ln in doc.strip().splitlines() if ln.strip()]
        title = lines[0]  # 例如：商品：便携式榨汁机
        for ln in lines[1:]:
            chunks.append(f"{title}\n{ln}")

    RAG_CHUNKS = chunks
    RAG_VECTORS = [get_zhipu_embedding(c) for c in RAG_CHUNKS]
    RAG_INITIALIZED = True


class RagRequest(BaseModel):
    question: str


@app.post("/rag/ask")
def rag_ask(req: RagRequest):
    try:
        init_rag_kb()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"初始化知识库失败: {e}")

    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="问题不能为空")

    # 1. 问题向量化
    try:
        q_vec = get_zhipu_embedding(question)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"问题向量化失败: {e}")

    # 2. 余弦相似度 + 双重阈值过滤
    scored = [(i, cosine_sim(q_vec, v)) for i, v in enumerate(RAG_VECTORS)]
    scored.sort(key=lambda x: x[1], reverse=True)

    if not scored:
        return {"status": "success", "answer": "资料中没有提到。", "sources": []}

    best_score = scored[0][1]
    min_score = 0.35
    relative_ratio = 0.88

    if best_score < min_score:
        return {"status": "success", "answer": "资料中没有提到。", "sources": []}

    cutoff = max(min_score, best_score * relative_ratio)
    top = [(i, s) for i, s in scored if s >= cutoff][:3]

    if not top:
        return {"status": "success", "answer": "资料中没有提到。", "sources": []}

    # 3. 拼接上下文
    context_parts = []
    sources = []
    for idx, score in top:
        context_parts.append(
            f"[来源 {idx} | 相似度 {score:.4f}]\n{RAG_CHUNKS[idx]}"
        )
        sources.append({
            "source_id": idx,
            "score": round(float(score), 4),
            "preview": RAG_CHUNKS[idx][:80].replace("\n", " ")
        })

    context = "\n\n".join(context_parts)

    prompt = f"""你是一个严谨的电商客服助手。
请只根据下面提供的商品资料回答用户问题。
如果资料中没有相关信息，请直接说“资料中没有提到”，不要编造。
只标注你实际引用到的来源编号，不要罗列所有候选来源，例如：[来源: 2]
资料片段前已经带有商品标题，请优先结合资料直接回答，不要因为问题口语化就拒答。

【资料】
{context}

【用户问题】
{question}
"""

    # 4. 调 DeepSeek 生成回答（直接用 requests，不依赖 langchain）
    try:
        resp = RAG_SESSION.post(
            "https://api.deepseek.com/chat/completions",
            headers={
                "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
                "Content-Type": "application/json"
            },
            json={
                "model": "deepseek-chat",
                "messages": [
                    {"role": "user", "content": prompt}
                ],
                "temperature": 0
            },
            timeout=120
        )
        if resp.status_code != 200:
            raise RuntimeError(f"DeepSeek失败: {resp.status_code} {resp.text[:200]}")
        data = resp.json()
        answer = data["choices"][0]["message"]["content"]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"生成回答失败: {e}")

    return {
        "status": "success",
        "answer": answer,
        "sources": sources
    }