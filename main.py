from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import requests

app = FastAPI(title="跨境电商AI助手API")


# 1. 定义“安检规则”：告诉 API 我需要接收什么数据
# BaseModel 是 Pydantic 的魔法，专门用来校验前端发来的数据
class ListingRequest(BaseModel):#class意思是创建 这行的意思是创建一个以BaseModel为模版的表格模版
    product_name: str  # 接收一个字符串类型的商品名


# 2. 你的 Dify 配置（本地接口）
DIFY_API_URL = "http://localhost/v1/workflows/run"
DIFY_API_KEY = "app-t0wkB9WbBJTFQx4VsRFC6coc"  # ⚠️ 换成你的真实 Key！


# 3. 核心接口：POST 请求
@app.post("/generate")#@app.叫装饰器 意思是给下面def后面的generate_listing贴上generate的标签 generate是门牌号 当别人访问http://127.0.0.1:8000/generate这个网址时 找的就是这里 post是一种动作 意思是提交数据
def generate_listing(req: ListingRequest):#def：define 定义函数的意思 generate_listing：这是自定义的函数名 req：请求体 请求被命名为ListingRequest
    # 准备请求头（带上门禁卡 Key）
    headers = {
        "Authorization": f"Bearer {DIFY_API_KEY}",
        "Content-Type": "application/json"
    }

    # 准备发给 Dify 的数据
    # ⚠️ 这里的 product_name 必须和你的 Dify 工作流里的输入变量名一致！
    payload = {
        "inputs": {
            "product_name": req.product_name
        },
        "response_mode": "blocking",
        "user": "test_user"
    }

    try:
        # 让 requests 去敲门发请求
        response = requests.post(DIFY_API_URL, headers=headers, json=payload)
        response.raise_for_status()  # 如果 Key 错了或者余额不足，这里会报错

        # 把 Dify 返回的结果解析成 JSON 字典
        data = response.json()

        # 提取我们需要的 result 变量 (你交接文档里提过的 outputs.get("result"))
        result_text = data.get("data", {}).get("outputs", {}).get("result", "没找到结果")

        # 清洗 DeepSeek 的思考标签（如果你之前的工作流需要）
        if "</think>" in result_text:
            result_text = result_text.split("</think>")[-1].strip()

        return {"status": "success", "data": result_text}

    except requests.exceptions.RequestException as e:
        # 报错拦截：把报错信息友好地抛出来，方便排错
        raise HTTPException(status_code=500, detail=f"调用 Dify 失败: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"发生未知错误: {str(e)}")