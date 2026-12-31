# 🛍️ 跨境电商 AI Listing 生成与知识库问答系统

基于 FastAPI + Streamlit + Dify + SQLite + 智谱 Embedding + DeepSeek 的全栈 AI 应用。

## ✨ 核心功能

- **单次 Listing 生成**：调用本地私有化 Dify 工作流，生成英文电商 Listing。
- **CSV 批量生成**：Pandas 读取上传表格，逐行调用后端，支持进度条、异常隔离、CSV 导出。
- **真实流式输出**：Dify `response_mode=streaming` → FastAPI `StreamingResponse` → Streamlit 打字机效果。
- **历史记录**：SQLite 持久化生成结果，倒序查询最近 20 条。
- **成本与性能看板**：统计累计生成次数、Token 消耗、平均耗时。
- **RAG 知识库问答**：
  - 外部 `knowledge/*.txt` 文档自动加载
  - 上下文增强分块（每块前置商品标题）
  - 智谱 `embedding-2` 真实语义向量 + 余弦相似度检索
  - 双重阈值拒答（知识库未覆盖直接回“资料中没有提到”，不调用大模型）
  - 向量缓存 `rag_cache.json` + `/rag/reload` 热重建
  - 多轮会话记忆（SQLite `rag_chat_history`）
  - Query Rewriting 查询改写，解决“它怎么清洗”这类指代问题
  - 返回来源编号、相似度、片段预览，方便追溯

## 🛠️ 技术栈

- 后端：Python、FastAPI、Pydantic、SQLite、requests、Streamlit
- AI 能力：Dify、LangChain / LangGraph、智谱 Embedding、DeepSeek Chat
- 工程化：Docker Compose、Git、GitHub、`.env` 密钥管理、离线评估脚本

## 🚀 快速启动

1. 安装依赖：
   ```bash
   pip install -r requirements.txt