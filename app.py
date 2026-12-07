import streamlit as st
import requests

# 设置网页标题
st.title("🛍️ 跨境电商 AI Listing 生成器")
st.write("输入商品名称，一键生成专业英文 Listing！")

# 前端输入框
product_name = st.text_input("请输入商品名称：", placeholder="例如：宠物自动喂食器")

# 前端按钮
if st.button("开始生成 🚀"):
    if not product_name:
        st.warning("老板，商品名不能为空哦！")
    else:
        with st.spinner("AI 正在努力生成中，请稍候..."):
            # 这里的 URL 就是你昨天 FastAPI 的接口地址
            api_url = "http://127.0.0.1:8000/generate"

            # 打包外卖订单（必须和后端的 Pydantic 格式一模一样）
            payload = {"product_name": product_name}

            try:
                # 发送 POST 请求给 FastAPI
                response = requests.post(api_url, json=payload)

                # 如果状态码是 200，说明成功
                if response.status_code == 200:
                    result_data = response.json()
                    # 提取后端返回的 data 字段
                    final_text = result_data.get("data", "")

                    st.success("生成成功！🎉")
                    # 把结果展示出来
                    st.text_area("生成的 Listing：", value=final_text, height=300)
                else:
                    st.error(f"后端开小差了，错误代码：{response.status_code}")
                    st.json(response.json())

            except Exception as e:
                st.error(f"连接后端失败，请检查 FastAPI 是否启动！报错信息：{e}")