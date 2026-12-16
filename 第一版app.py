import streamlit as st
import requests
import pandas as pd

st.title("🛍️ 跨境电商 AI Listing 生成器 (批量版)")
st.write("支持单次输入，或上传 CSV 文件一键批量生成！")

# 创建一个分页标签，让界面看起来更高端
tab1, tab2 = st.tabs(["单次生成", "批量生成 (CSV)"])

# ----------------- 单次生成页面 -----------------
with tab1:
    product_name = st.text_input("请输入商品名称：", placeholder="例如：宠物自动喂食器")
    if st.button("开始生成 🚀"):
        if product_name:
            with st.spinner("AI 正在努力生成中..."):
                try:
                    # 调用后端 FastAPI
                    response = requests.post("http://127.0.0.1:8000/generate", json={"product_name": product_name})
                    if response.status_code == 200:
                        st.success("生成成功！🎉")
                        st.text_area("生成的 Listing：", value=response.json().get("data", ""), height=200)
                    else:
                        st.error(f"后端报错：{response.status_code}")
                except Exception as e:
                    st.error(f"连接后端失败：{e}")

# ----------------- 批量生成页面 -----------------
with tab2:
    st.info("请上传包含 `product_name` 这一列的 CSV 文件。")
    uploaded_file = st.file_uploader("上传 CSV 文件", type=["csv"])

    if uploaded_file is not None:
        # 读取上传的 CSV 文件
        df = pd.read_csv(uploaded_file)
        st.write("预览上传的数据：")
        st.dataframe(df)

        if st.button("开始批量生成 🚀🚀"):
            # 准备两个列表，用来装结果
            results = []

            # 进度条初始化
            progress_bar = st.progress(0)
            status_text = st.empty()  # 用来显示当前处理到第几个了

            # 遍历 CSV 里的每一行
            for index, row in df.iterrows():
                product = row['product_name']
                status_text.text(f"正在生成第 {index + 1}/{len(df)} 个：{product}")

                try:
                    # 发送给后端 FastAPI
                    response = requests.post("http://127.0.0.1:8000/generate", json={"product_name": product})
                    if response.status_code == 200:
                        listing_text = response.json().get("data", "")
                    else:
                        listing_text = f"生成失败，状态码：{response.status_code}"
                except Exception as e:
                    listing_text = f"连接失败：{e}"

                # 把生成的结果加到列表中
                results.append({"product_name": product, "listing": listing_text})

                # 更新进度条
                progress_bar.progress((index + 1) / len(df))

            status_text.text("全部生成完毕！🎉")

            # 把结果转成 DataFrame
            result_df = pd.DataFrame(results)
            st.write("生成结果预览：")
            st.dataframe(result_df)

            # 提供下载按钮 (注意编码用 utf-8-sig，防止 Excel 打开中文乱码)
            csv_data = result_df.to_csv(index=False).encode('utf-8-sig')
            st.download_button(
                label="📥 下载 CSV 结果",
                data=csv_data,
                file_name="generated_listings.csv",
                mime="text/csv"
            )