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

RAG_SESSION = requests.Session()#创建一个“会话对象”。可以把它理解成专门跑 RAG 网络请求的快递员，会复用连接、支持连接池，比每次临时 requests.post 更稳定高效。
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
    conn = sqlite3.connect(DB_PATH)#建立sqlite3与DB_PATH的连接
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
import math#用 Python 自带数学库算平方根，做余弦相似度要用。

RAG_KB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "knowledge")#os.path.join(..., "knowledge")：拼出 fastapi_demo/knowledge。
RAG_CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rag_cache.json")#RAG_CACHE_PATH：向量缓存 JSON 文件路径，fastapi_demo/rag_cache.json。

RAG_CHUNKS = []#存切分后的知识片段列表。后面每个元素都是带商品标题的文本块。
RAG_VECTORS = []#存每个片段对应的 Embedding 向量列表。RAG_VECTORS[i] 就是 RAG_CHUNKS[i] 的向量。
RAG_INITIALIZED = False#状态判断，一开始是 False，第一次收到问答请求时才去切块、调智谱算向量；算完改成 True，以后直接用缓存，避免每次提问都重复请求 Embedding。

def load_rag_docs_from_files():
    """从 knowledge 目录读取所有 .txt，按空行切成一个个商品段落"""
    if not os.path.isdir(RAG_KB_DIR):
        os.makedirs(RAG_KB_DIR, exist_ok=True)#检查knowledge目录是否存在，不存在就创建，exist_ok=True表示已存在也不报错。

    docs = []
    for filename in sorted(os.listdir(RAG_KB_DIR)):#sorted(os.listdir(RAG_KB_DIR))列出目录下所有文件，并排序，保证读取顺序稳定。
        if not filename.endswith(".txt"):#只读txt，其他文件跳过
            continue

        file_path = os.path.join(RAG_KB_DIR, filename)#拼出完整文件路径
        with open(file_path, "r", encoding="utf-8") as f:#“r”以只读的方式打开 明确utf-8，防止中文乱码。
            content = f.read().strip()#读全部内容，去掉空白

        if not content:
            continue#空文件跳过

        blocks = [b.strip() for b in content.split("\n\n") if b.strip()]#按空行切分，每个元素是一个商品段落。[b.strip() for b in ... if b.strip()]去掉每个段落的前后空白，过滤空段。
        docs.extend(blocks)#把当前文件里的商品段落追加到总列表。

    return docs#返回所有商品段落列表


def build_rag_chunks(docs):
    """
    上下文增强分块：
    每个片段第一行是“商品：xxx”，后面是该商品的一行卖点/注意事项。
    这样检索到“注意：不能打冰块...”时也不会丢失商品名。
    """
    chunks = []

    for doc in docs:
        lines = [ln.strip() for ln in doc.strip().splitlines() if ln.strip()]#把段落拆成一行一行，去掉每行前后空格，过滤空行。
        if not lines:
            continue#空段落跳过

        title = lines[0]#第一行是标题。
        if not title.startswith("商品"):#容错：如果第一行没写“商品”，自动补前缀。
            title = f"商品：{title}"

        if len(lines) == 1:#如果只有标题一行，就直接作为一个chunk。
            chunks.append(title)
        else:
            for ln in lines[1:]:
                chunks.append(f"{title}\n{ln}")

    return chunks


def init_rag_kb(force_reload: bool = False):
    """
    初始化 RAG 知识库：
    1. 从 knowledge/*.txt 读取文档并切块；
    2. 如果 rag_cache.json 里缓存了同样 chunks 的向量，就直接读缓存；
    3. 否则调用智谱 Embedding 计算向量，并写入缓存。
    """
    global RAG_CHUNKS, RAG_VECTORS, RAG_INITIALIZED#声明要修改的是全局变量，不是新建局部变量。

    if RAG_INITIALIZED and not force_reload:
        return#懒加载：已经初始化过、又不是强制重建，就直接返回，不重复花钱。

    if not ZHIPU_API_KEY:
        raise RuntimeError("没读到 ZHIPU_API_KEY，请检查 .env")

    docs = load_rag_docs_from_files()#从外部knowledge/*.txt读商品段落。
    chunks = build_rag_chunks(docs)#做上下文增强分块。

    if not chunks:
        raise RuntimeError("knowledge 目录下没有可用的 txt 知识文档")#如果知识库为空，明错报错

    # 先尝试读取本地缓存
    if not force_reload and os.path.exists(RAG_CACHE_PATH):#不是强制重建，并且缓存文件存在，才尝试读缓存。
        try:
            with open(RAG_CACHE_PATH, "r", encoding="utf-8") as f:
                cache = json.load(f)#读取json缓存文件

            cache_chunks = cache.get("chunks")
            cache_vectors = cache.get("vectors")#读取缓存里的片段列表和向量列表。

            if (
                cache_chunks == chunks#缓存一致性校验：缓存里的片段，和当前txt切出来的片段必须一模一样。
                and isinstance(cache_vectors, list)
                and len(cache_vectors) == len(chunks)#向量得是列表，并且数量跟片段数相对应。
            ):#以上条件皆满足时，往下继续进行。
                RAG_CHUNKS = chunks#赋给全局变量RAG_CHUNKS,RAG_VECTORS
                RAG_VECTORS = cache_vectors
                RAG_INITIALIZED = True
                print(f"[RAG] 从缓存加载向量，共 {len(chunks)} 块")#打印日志
                return#直接结束，不调智谱。
        except Exception as e:
            print(f"[RAG] 读取缓存失败，将重新计算向量: {e}")

    # 缓存没命中或不匹配，重新计算
    print(f"[RAG] 正在计算 {len(chunks)} 个片段的向量...")
    vectors = [get_zhipu_embedding(c) for c in chunks]#对每个片段调用智谱Embedding，算出向量列表。

    RAG_CHUNKS = chunks
    RAG_VECTORS = vectors
    RAG_INITIALIZED = True

    # 写入缓存
    try:
        with open(RAG_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(
                {"chunks": chunks, "vectors": vectors},
                f,
                ensure_ascii=False
            )#把片段和向量存成JSON文件，ensure_ascii=False让中文正常写进去，不变成\uXXX。
        print(f"[RAG] 向量已缓存到 {RAG_CACHE_PATH}")
    except Exception as e:
        print(f"[RAG] 写入缓存失败（不影响运行）: {e}")#写缓存失败只打印日志，不影响问答功能。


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
    return resp.json()["data"][0]["embedding"]#取返回的JSON的第一条结果的向量列表


def cosine_sim(a, b):
    dot = sum(x * y for x, y in zip(a, b))#zip(a, b)：把两个向量同位置元素配对。
    norm_a = math.sqrt(sum(x * x for x in a))#sum(x * y for x, y in zip(a, b))：对应元素相乘后求和，也就是点积。norm_a / norm_b：各自向量的长度（平方和开根号）。
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:#防除零：如果哪个向量是全 0（异常情况），直接返回 0，避免程序崩。
        return 0.0
    return dot / (norm_a * norm_b)#dot / (norm_a * norm_b)：点积除以两向量长度乘积，得到余弦值。

class RagRequest(BaseModel):#创建一个请求体模版 前端调 /rag/ask 时，必须传一个 question 字段，且必须是字符串。
    question: str
    session_id: str = "default"#这次对话属于哪个“聊天窗口/客户”= "default"如果前端没传，默认用"default"，保证老代码不出错。

@app.post("/rag/ask")
def rag_ask(req: RagRequest):
    try:
        init_rag_kb()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"初始化知识库失败: {e}")

    question = req.question.strip()
    session_id = (req.session_id or "default").strip()
    if not question:
        raise HTTPException(status_code=400, detail="问题不能为空")

    # 1. 取该会话历史，做查询改写
    history = get_rag_history(session_id, limit=6)
    search_query = rewrite_rag_query(question, history)#question：用户原话，比如“它怎么清洗？”。history：最近 6 条对话。search_query：改写后的查询，比如“便携式榨汁机怎么清洗？”。

    # 2. 先保存用户原始问题
    save_rag_message(session_id, "user", question)

    # 3. 用改写后的问题去向量化
    try:
        q_vec = get_zhipu_embedding(search_query)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"问题向量化失败: {e}")

    # 4. 余弦相似度 + 双重阈值
    scored = [(i, cosine_sim(q_vec, v)) for i, v in enumerate(RAG_VECTORS)]
    scored.sort(key=lambda x: x[1], reverse=True)

    answer = "资料中没有提到。"
    sources = []

    if scored:
        best_score = scored[0][1]
        min_score = 0.35
        relative_ratio = 0.88

        if best_score >= min_score:
            cutoff = max(min_score, best_score * relative_ratio)
            top = [(i, s) for i, s in scored if s >= cutoff][:3]

            if top:
                context_parts = []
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
{search_query}
"""#Prompt 里的用户问题也用改写后的，模型看到的是完整问题，就不会再因为缺主语而拒答。

                try:
                    resp = RAG_SESSION.post(
                        "https://api.deepseek.com/chat/completions",
                        headers={
                            "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
                            "Content-Type": "application/json"
                        },
                        json={
                            "model": "deepseek-chat",
                            "messages": [{"role": "user", "content": prompt}],#messages 里把拼接好的 prompt 作为用户消息发过去。
                            "temperature": 0
                        },
                        timeout=120
                    )
                    if resp.status_code != 200:
                        raise RuntimeError(f"DeepSeek失败: {resp.status_code} {resp.text[:200]}")
                    data = resp.json()
                    answer = data["choices"][0]["message"]["content"]#正常时取 choices[0].message.content 作为最终回答。
                except Exception as e:
                    raise HTTPException(status_code=500, detail=f"生成回答失败: {e}")

    # 5. 保存助手回答
    save_rag_message(session_id, "assistant", answer)#不管回答是正常内容还是“资料中没有提到。”，都存进历史，下一轮改写时能看到。

    return {
        "status": "success",
        "answer": answer,
        "rewritten_question": search_query,
        "sources": sources
    }#sources 转成 Pandas DataFrame，展示来源编号、相似度、片段预览。前端可以对比原问题和改写后的问题，决定要不要显示“已结合上下文改写为：xxx”。
@app.post("/rag/reload")#新增一个post接口，供前端“重建知识库”按钮调用。
def rag_reload():
    """强制重新读取 knowledge/*.txt 并重新计算向量"""
    try:
        init_rag_kb(force_reload=True)#强制重读txt、重新算向量、重写缓存，不走缓存。
        return {
            "status": "success",
            "chunk_count": len(RAG_CHUNKS)#成功返回状态和当前片段数量chunk_count。
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"重建知识库失败: {e}")#出错捕获异常，返回500和具体错误信息。

# ================= 7. 多轮 RAG 会话记忆与查询改写 =================
def init_rag_chat_db():
    conn = sqlite3.connect(DB_PATH)#打开同一个history.db数据库。
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS rag_chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)#CREATE TABLE IF NOT EXISTS rag_chat_history：如果没有这张表就创建。session_id：属于哪个会话。role：谁说的，"user" 代表用户，"assistant" 代表 AI。content：聊天文字。created_at：时间。建完表后调用一次 init_rag_chat_db()，保证服务启动时表一定存在。
    conn.commit()
    conn.close()

init_rag_chat_db()


def get_rag_history(session_id: str, limit: int = 6):#limit=6：最多只带最近 6 条（约 3 轮问答），既能保留上下文，又不会让 Prompt 太长、太贵。
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute(
        "SELECT role, content, created_at FROM rag_chat_history "
        "WHERE session_id = ? ORDER BY id DESC LIMIT ?",#1. WHERE session_id = ?：只查当前这个会话的聊天记录。2. ORDER BY id DESC LIMIT ?：按时间倒序取最近 6 条。
        (session_id, limit)
    )
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return list(reversed(rows))#3. list(reversed(rows))：取出来后再倒回来，变回正常的“从旧到新”顺序，方便大模型按时间理解对话。

#往 rag_chat_history 表插一条记录。
def save_rag_message(session_id: str, role: str, content: str):#用户问的话：save_rag_message(session_id, "user", 问题)；AI 回答的话：save_rag_message(session_id, "assistant", 答案)
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute(
        "INSERT INTO rag_chat_history (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",#用 ? 占位符防 SQL 注入。
        (session_id, role, content, now)
    )
    conn.commit()#真正写入数据库。
    conn.close()


def rewrite_rag_query(question: str, history: list):
    if not history:
        return question#如果这个会话还没有历史记录，不需要改写，直接返回原问题。

    history_text = "\n".join(
        f"{'用户' if h['role'] == 'user' else '助手'}：{h['content'][:200]}"#每条只取前 200 个字符，防止 Prompt 太长。
        for h in history[-4:]#history[-4:]：只拿最近 4 条历史。
    )
#让 DeepSeek 当“翻译官”，把“它怎么清洗？”这种有代词的问题，结合历史改写成“便携式榨汁机怎么清洗？”。
    prompt = f"""请根据下面的对话历史，把用户最新问题改写成一句独立、完整、不依赖上下文的问题。
要求：
1. 保留对话历史中的商品名称和关键条件；
2. 不要回答问题，只输出改写后的问题；
3. 如果最新问题本身已经完整，也可以原样返回。

【对话历史】
{history_text}

【用户最新问题】
{question}
"""

    try:
        resp = RAG_SESSION.post(
            "https://api.deepseek.com/chat/completions",
            headers={
                "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
                "Content-Type": "application/json"
            },
            json={
                "model": "deepseek-chat",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0
            },
            timeout=60
        )
        if resp.status_code == 200:
            rewritten = resp.json()["choices"][0]["message"]["content"].strip()
            if rewritten:
                return rewritten
    except Exception as e:
        print(f"[RAG] 查询改写失败，使用原问题: {e}")

    return question#正常返回改写后的问题，如果网络报错、余额不足、返回为空，就回退用原问题，不让整个问答崩掉。这是很关键的容错设计。


class RagClearRequest(BaseModel):
    session_id: str = "default"


@app.get("/rag/history")
def rag_history(session_id: str = "default"):
    history = get_rag_history(session_id, limit=20)#前端传 ?session_id=xxx 就能拿到这个会话最近 20 条历史，用来在页面底部展示聊天记录。
    return {"status": "success", "history": history}

#把当前 session_id 的所有历史删掉，相当于“清空聊天记录”。
@app.post("/rag/clear")
def rag_clear(req: RagClearRequest):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM rag_chat_history WHERE session_id = ?", (req.session_id,))
    conn.commit()
    conn.close()
    return {"status": "success"}