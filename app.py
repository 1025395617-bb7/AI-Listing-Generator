import streamlit as st
import requests
import pandas as pd

st.title("🛍️ 跨境电商 AI Listing 生成器（生产升级版）")
st.write("支持单次生成、CSV 批量生成、历史记录查询、流式输出体验！")

# 四个标签页
tab1, tab2, tab3, tab4 = st.tabs([
    "单次生成",
    "批量生成 (CSV)",
    "历史记录",
    "流式输出体验"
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
        df = pd.read_csv(uploaded_file)
        st.write("预览上传的数据：")
        st.dataframe(df)

        if st.button("开始批量生成 🚀🚀"):
            results = []
            progress_bar = st.progress(0)
            status_text = st.empty()

            for index, row in df.iterrows():
                product = row["product_name"]
                status_text.text(f"正在生成第 {index+1}/{len(df)} 个：{product}")

                try:
                    response = requests.post(
                        "http://127.0.0.1:8000/generate",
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
                })
                progress_bar.progress((index + 1) / len(df))

            status_text.text("全部生成完毕！🎉")
            result_df = pd.DataFrame(results)
            st.write("生成结果预览：")
            st.dataframe(result_df)

            csv_data = result_df.to_csv(index=False).encode("utf-8-sig")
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
                history = data.get("history", [])

                if not history:
                    st.info("账本还是空的，先去生成一条吧！")
                else:
                    st.success(f"共查到 {data.get('count', len(history))} 条记录")
                    history_df = pd.DataFrame(history)
                    st.dataframe(history_df)
            else:
                st.error(f"查询失败，状态码：{response.status_code}")
        except Exception as e:
            st.error(f"连接后端失败：{e}")

# ----------------- 4. 流式输出体验 -----------------
with tab4:
    st.subheader("🎬 打字机效果体验")
    st.write("体验 FastAPI StreamingResponse 的逐词输出效果（先不消耗大模型，纯演示流式管道）。")

    stream_prompt = st.text_input(
        "输入一个商品名：",
        value="便携式榨汁机",
        key="stream_prompt"
    )

    if st.button("开始流式输出 🎬"):
        try:
            with requests.post(
                "http://127.0.0.1:8000/stream_demo",
                json={"text": stream_prompt},
                stream=True
            ) as response:
                if response.status_code != 200:
                    st.error(f"流式接口报错：{response.status_code}")
                else:
                    response.encoding = "utf-8"
                    placeholder = st.empty()
                    full_text = ""

                    # 逐块读取后端吐出来的内容
                    for chunk in response.iter_content(chunk_size=None, decode_unicode=True):
                        if chunk:
                            full_text += chunk
                            placeholder.markdown(f"### 流式结果：\n{full_text}")

                    st.success("流式输出完成！🎉")
        except Exception as e:
            st.error(f"连接后端失败：{e}")