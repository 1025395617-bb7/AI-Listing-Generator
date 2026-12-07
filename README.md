# 🛍️ 跨境电商 AI Listing 生成器

基于 FastAPI + Streamlit + Dify 开发的 AI 全栈应用。

## 功能特性
- 后端：FastAPI 提供接口，Pydantic 校验数据，调用本地私有化部署的 Dify 工作流。
- 前端：Streamlit 构建交互界面，通过 requests 发送 POST 请求。
- 特性：支持中英文商品名输入，大模型（DeepSeek）自动生成高质量英文电商 Listing。

## 本地运行指南
1. 安装依赖：`pip install -r requirements.txt`
2. 启动后端：`python -m uvicorn main:app --reload`
3. 启动前端：`streamlit run app.py`