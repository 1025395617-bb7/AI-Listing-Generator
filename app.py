import streamlit as st
import requests
import pandas as pd

st.title("🛍️ 跨境电商 AI Listing 生成器（生产升级版）")
st.write("支持单次生成、CSV 批量生成、历史记录查询、流式输出体验！")

# 六个标签页
tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
    "单次生成",
    "批量生成 (CSV)",
    "历史记录",
    "流式输出体验",
    "成本与性能",
    "知识库问答 (RAG)"
])

# ----------------- 1. 单次生成 -----------------
with tab1:
    product_name = st.text_input("请输入商品名称：", placeholder="例如：宠物自动喂食器")

    if st.button("开始生成 🚀"):
        if not product_name:
            st.warning("老板，商品名不能为空哦！")
        else:
            with st.spinner("AI 正在努力生成中..."):
                try:
                    response = requests.post(
                        "http://127.0.0.1:8000/generate",
                        json={"product_name": product_name}
                    )
                    if response.status_code == 200:
                        st.success("生成成功！🎉")
                        st.text_area(
                            "生成的 Listing：",
                            value=response.json().get("data", ""),
                            height=220
                        )
                    else:
                        st.error(f"后端报错：{response.status_code}")
                        st.json(response.json())
                except Exception as e:
                    st.error(f"连接后端失败：{e}")

# ----------------- 2. 批量生成 -----------------
with tab2:
    st.info("请上传包含 `product_name` 这一列的 CSV 文件。")
    uploaded_file = st.file_uploader("上传 CSV 文件", type=["csv"])

    if uploaded_file is not None:
        df = pd.read_csv(uploaded_file)#pd为import pandas as pd df为DataFrame（表格对象） read_csv把上传的文件读成一个DataFrame 后续用df来操作这张表
        st.write("预览上传的数据：")
        st.dataframe(df)#把读出来的表格渲染到网页上 这就是网页上看到的“预览上传的数据”那张表

        if st.button("开始批量生成 🚀🚀"):
            results = []#准备一个空列表 后面每处理完一个商品，就把 {"product_name": ..., "listing": ...} 塞进去。
            progress_bar = st.progress(0)#在页面放一个进度条 初始值为0（0%）后面每跑完一个就更新它
            status_text = st.empty()#放一个“占位文本框”，用来实时显示：正在生成第 1/3 个：宠物自动喂食器用 empty() 是为了原地覆盖刷新，不是刷一行新文字，防止页面被日志刷屏。

            for index, row in df.iterrows():#df.iterrows是Pandas的遍历方法 每次循环返回两个东西：index：行号，从0开始 row：这一行的数据
                product = row["product_name"]#从当前行里，取出product_name那一列的值
                status_text.text(f"正在生成第 {index+1}/{len(df)} 个：{product}")#len（df）是总行数

                try:
                    response = requests.post(
                        "http://127.0.0.1:8000/generate",#把当前商品名发给后端的 /generate 接口。注意：前端不会直接去连 Dify，而是连 FastAPI，由 FastAPI 再去调 Dify。
                        json={"product_name": product}
                    )
                    if response.status_code == 200:
                        listing_text = response.json().get("data", "")
                    else:
                        listing_text = f"生成失败，状态码：{response.status_code}"
                except Exception as e:
                    listing_text = f"连接失败：{e}"

                results.append({
                    "product_name": product,
                    "listing": listing_text
                })#把“商品名”和“AI 生成结果（或失败原因）”拼成一条记录，放进总账列表。
                progress_bar.progress((index + 1) / len(df))#计算百分比

            status_text.text("全部生成完毕！🎉")
            result_df = pd.DataFrame(results)#把刚刚的字典列表重新变成一张表格 表头会自动变成 product_name 和 listing。
            st.write("生成结果预览：")
            st.dataframe(result_df)#把最终结果表展示在网页上

            csv_data = result_df.to_csv(index=False).encode("utf-8-sig")#把表格导出成CSV字符串 index=False：不要把 Pandas 默认的行号 0、1、2 写进文件里，否则多一列没用的数字。
            st.download_button(
                label="📥 下载 CSV 结果",
                data=csv_data,
                file_name="generated_listings.csv",
                mime="text/csv"
            )

# ----------------- 3. 历史记录 -----------------
with tab3:
    st.subheader("📜 最近 20 条生成记录")

    if st.button("🔄 刷新历史记录"):
        try:
            response = requests.get("http://127.0.0.1:8000/history")
            if response.status_code == 200:
                data = response.json()
                history = data.get("history", [])#从字典里取history列表 取不到的话就给空列表[]兜底，防止程序崩溃

                if not history:
                    st.info("账本还是空的，先去生成一条吧！")
                else:
                    st.success(f"共查到 {data.get('count', len(history))} 条记录")
                    history_df = pd.DataFrame(history)#把列表转化成表格
                    st.dataframe(history_df)#在网页展示表格
            else:
                st.error(f"查询失败，状态码：{response.status_code}")
        except Exception as e:
            st.error(f"连接后端失败：{e}")


# ----------------- 4. 真实流式输出体验 -----------------
with tab4:
    st.subheader("🎬 真实大模型打字机输出")
    st.write("调用本地 Dify 工作流，实时流式返回 Listing；完成后自动写入历史记录。")

    stream_product = st.text_input(
        "输入一个商品名：",
        value="便携式榨汁机",#value="便携式榨汁机"：默认填好，方便测试。
        key="stream_product"
    )

    if st.button("开始流式生成 🎬"):
        if not stream_product:
            st.warning("老板，商品名不能为空！")
        else:
            try:
                with requests.post(
                    "http://127.0.0.1:8000/generate_stream",
                    json={"product_name": stream_product},
                    stream=True#stream=True：核心！告诉 requests 不要等全部内容回来，来一块收一块。
                ) as response:#with ... as response:：用完自动关闭连接。
                    if response.status_code != 200:#非 200 直接报错。
                        st.error(f"流式接口报错：{response.status_code}")
                    else:
                        response.encoding = "utf-8"
                        placeholder = st.empty()#放一个可反复覆盖的占位框，实现打字机效果而不是刷屏。
                        full_text = ""#累积已收到的文本。

                        for chunk in response.iter_content(
                            chunk_size=None,#后端给多少就收多少，不额外攒。
                            decode_unicode=True#自动把字节解码成字符串。
                        ):
                            if chunk:
                                full_text += chunk#每收到一块就拼到full_text后面
                                placeholder.markdown(f"### 流式结果：\n{full_text}")#立刻覆盖刷新 placeholder.markdown(...)。

                        if full_text.strip() and "调用失败" not in full_text and "连接Dify失败" not in full_text:#如果最终有内容，提示成功并提醒已经自动存库。
                            st.success("流式输出完成！🎉 已自动存入历史记录。")
                        elif "调用失败" in full_text or "连接Dify失败" in full_text:
                            st.error("Dify 调用失败，未写入历史记录。")
                        else:#如果空内容，提示检查 Dify 输出变量名是不是 result。
                            st.warning("没有收到有效内容，请检查 Dify 工作流输出变量名是否为 result。")
            except Exception as e:#网络/后端没启动等异常，被 except 捕获，页面显示错误，程序不崩。
                st.error(f"连接后端失败：{e}")


# ----------------- 5. 成本与性能看板 -----------------
with tab5:
    st.subheader("📊 Token 消耗与性能看板")

    if st.button("🔄 刷新统计数据"):
        try:
            response = requests.get("http://127.0.0.1:8000/stats")
            if response.status_code == 200:
                stats = response.json()
                col1, col2, col3 = st.columns(3)#st.columns(3)：把页面横着分成三列。
                col1.metric("累计生成次数", stats.get("total_count", 0))
                col2.metric("累计消耗 Tokens", stats.get("total_tokens", 0))
                col3.metric("平均耗时 (秒)", stats.get("avg_elapsed", 0))
            else:
                st.error(f"查询失败，状态码：{response.status_code}")
        except Exception as e:
            st.error(f"连接后端失败：{e}")
# ----------------- 6. 知识库问答 (RAG) 多轮版 -----------------
with tab6:
    st.subheader("📚 跨境电商知识库问答 (RAG)")
    st.write("外部 knowledge/*.txt + 真实 Embedding + 阈值拒答 + 多轮查询改写。")

    rag_session_id = st.text_input(
        "会话 ID（不同 ID 记忆互相隔离）",
        value="web_user_001",
        key="rag_session_id"
    )

    col_a, col_b, col_c = st.columns([1.2, 1.2, 2])
    with col_a:
        if st.button("♻️ 重建知识库"):
            try:
                resp = requests.post("http://127.0.0.1:8000/rag/reload", timeout=120)
                if resp.status_code == 200:
                    data = resp.json()
                    st.success(f"知识库已重建，共 {data.get('chunk_count', 0)} 个片段")
                else:
                    st.error(f"重建失败：{resp.status_code}")
                    st.json(resp.json())
            except Exception as e:
                st.error(f"连接后端失败：{e}")

    with col_c:
        if st.button("🧹 清空当前会话"):
            try:
                resp = requests.post(
                    "http://127.0.0.1:8000/rag/clear",
                    json={"session_id": rag_session_id},
                    timeout=30
                )
                if resp.status_code == 200:
                    st.success("当前会话已清空")
                else:
                    st.error(f"清空失败：{resp.status_code}")
            except Exception as e:
                st.error(f"连接后端失败：{e}")

    rag_question = st.text_input(
        "请输入你的问题：",
        placeholder="例如：不能打冰块的小家电使用时要注意什么？",
        key="rag_question"
    )

    if st.button("开始提问 🤖"):
        if not rag_question.strip():
            st.warning("问题不能为空哦！")
        else:
            with st.spinner("正在改写问题、检索知识库并生成回答..."):
                try:
                    resp = requests.post(
                        "http://127.0.0.1:8000/rag/ask",
                        json={
                            "question": rag_question,
                            "session_id": rag_session_id
                        },
                        timeout=120
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        rewritten = data.get("rewritten_question", "")
                        answer = data.get("answer", "")
                        sources = data.get("sources", [])

                        if rewritten and rewritten != rag_question:
                            st.info(f"🔍 已结合上下文改写为：{rewritten}")

                        if answer.strip() == "资料中没有提到。":
                            st.warning(answer)
                        else:
                            st.success("回答完成！")
                            st.markdown(answer)

                        if sources:
                            st.write("检索到的来源：")
                            st.dataframe(pd.DataFrame(sources))
                    else:
                        st.error(f"后端报错：{resp.status_code}")
                        st.json(resp.json())
                except Exception as e:
                    st.error(f"连接后端失败：{e}")

    st.divider()
    st.write("💬 当前会话历史：")

    try:
        hist_resp = requests.get(
            "http://127.0.0.1:8000/rag/history",
            params={"session_id": rag_session_id},
            timeout=30
        )
        if hist_resp.status_code == 200:
            history = hist_resp.json().get("history", [])
            if history:
                for msg in history:
                    if msg["role"] == "user":
                        st.markdown(f"**🧑 你：** {msg['content']}")
                    else:
                        st.markdown(f"**🤖 助手：** {msg['content']}")
            else:
                st.caption("当前会话还没有历史记录。")
        else:
            st.caption(f"读取历史失败：{hist_resp.status_code}")
    except Exception as e:
        st.caption(f"连接后端失败：{e}")