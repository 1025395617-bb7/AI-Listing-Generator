import requests

BASE_URL = "http://127.0.0.1:8000"

session = requests.Session()
session.trust_env = False  # 不走系统代理，直连本机和国内API


def clear_session(sid: str):
    try:
        session.post(
            f"{BASE_URL}/rag/clear",
            json={"session_id": sid},
            timeout=30
        )
    except Exception as e:
        print(f"清空会话失败（可忽略）: {e}")


def ask(question: str, sid: str):
    resp = session.post(
        f"{BASE_URL}/rag/ask",
        json={"question": question, "session_id": sid},
        timeout=120
    )
    resp.raise_for_status()
    return resp.json()


def has_source_keyword(sources: list, keyword: str) -> bool:
    return any(keyword in (s.get("preview") or "") for s in sources)


def main():
    results = []

    # 1. 单轮命中：榨汁机注意事项
    sid1 = "e2e_single_1"
    clear_session(sid1)
    r1 = ask("不能打冰块的小家电使用时要注意什么？", sid1)
    a1 = r1.get("answer", "")
    s1 = r1.get("sources", [])
    ok1 = (
        ("不能打冰块" in a1 or "硬坚果" in a1 or "BPA" in a1 or "可拆卸" in a1)
        and has_source_keyword(s1, "榨汁机")
    )
    results.append(("单轮命中：榨汁机注意事项", ok1, r1))

    # 2. 单轮命中：宠物喂食器
    sid2 = "e2e_single_2"
    clear_session(sid2)
    r2 = ask("出差不在家怎么按时喂猫狗？", sid2)
    a2 = r2.get("answer", "")
    s2 = r2.get("sources", [])
    ok2 = (
        ("喂食器" in a2 or "定时" in a2 or "出差" in a2)
        and has_source_keyword(s2, "宠物自动喂食器")
    )
    results.append(("单轮命中：宠物自动喂食器", ok2, r2))

    # 3. 拒答测试：知识库没有的商品
    sid3 = "e2e_refuse"
    clear_session(sid3)
    r3 = ask("你们卖不卖笔记本电脑？", sid3)
    a3 = r3.get("answer", "")
    s3 = r3.get("sources", [])
    ok3 = (
        "资料中没有提到" in a3
        and len(s3) == 0
    )
    results.append(("拒答测试：知识库未覆盖", ok3, r3))

    # 4. 多轮追问：验证会话记忆 + 查询改写
    sid4 = "e2e_multi"
    clear_session(sid4)
    ask("便携式榨汁机使用时要注意什么？", sid4)
    r4 = ask("它怎么清洗？", sid4)
    rewritten = r4.get("rewritten_question", "")
    a4 = r4.get("answer", "")
    s4 = r4.get("sources", [])

    ok4 = (
        ("榨汁机" in rewritten or "清洗" in rewritten)
        and (
            "清洗" in a4
            or "BPA" in a4
            or "可拆卸" in a4
            or has_source_keyword(s4, "榨汁机")
        )
    )
    results.append(("多轮追问：指代消解与查询改写", ok4, r4))

    # 输出报告
    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\n========== RAG 端到端验收结果：{passed}/{total} 通过 ==========")

    for name, ok, data in results:
        print("\n" + ("✅" if ok else "❌"), name)
        if data.get("rewritten_question"):
            print("  改写后问题:", data.get("rewritten_question"))
        print("  回答:", data.get("answer"))
        sources = data.get("sources", [])
        if sources:
            print("  来源:")
            for s in sources:
                print(
                    f"    source_id={s.get('source_id')} "
                    f"score={s.get('score')} "
                    f"preview={s.get('preview')}"
                )
        else:
            print("  来源: 无")


if __name__ == "__main__":
    main()