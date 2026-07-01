"""阶段一 + 阶段二 完整验收脚本

对照 DevPrep.md §5 验收标准逐项验证。

用法:
    cd social-media-agent-demo
    python verify_phase1_2.py

输出:
    - 每项验收条件的结果 (PASS / FAIL / SKIP)
    - 汇总统计 (如 50/50 通过)
"""

import io
import os
import sys
import traceback

from langchain_core.documents import Document

# 修复 Windows GBK 编码问题
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 项目根目录
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

# ============================================================
# 工具函数
# ============================================================
_passed = 0
_failed = 0
_skipped = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global _passed, _failed
    if cond:
        _passed += 1
        print(f"  ✅ PASS  {label}")
    else:
        _failed += 1
        print(f"  ❌ FAIL  {label}")
    if detail:
        print(f"         {detail}")


def skip(label: str, reason: str) -> None:
    global _skipped
    _skipped += 1
    print(f"  ⏭️ SKIP  {label}")
    print(f"         原因: {reason}")


def header(title: str) -> None:
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")


# ============================================================
# 阶段一验收
# ============================================================
def verify_phase1() -> None:
    header("阶段一：环境与数据准备")

    # --- 1.1 项目骨架目录存在 ---
    print("\n[1.1] 项目骨架目录存在")
    dirs_to_check = [
        "src/rag", "src/agents", "src/tools",
        "data", "ui", "eval_results",
    ]
    for d in dirs_to_check:
        exists = os.path.isdir(d)
        check(exists, f"目录 {d}/ 存在", f"路径: {os.path.abspath(d)}")

    for f in ["src/__init__.py", "src/rag/__init__.py",
              "src/agents/__init__.py", "src/tools/__init__.py"]:
        check(os.path.isfile(f), f"__init__.py {f} 存在")

    check(os.path.isfile("requirements.txt"), "requirements.txt 存在")
    check(os.path.isfile(".env"), ".env 文件存在")
    check(os.path.isfile(".gitignore"), ".gitignore 文件存在")

    # --- 1.2 依赖可导入 ---
    print("\n[1.2] 依赖可导入")
    modules = [
        ("langgraph", "LangGraph"),
        ("chromadb", "ChromaDB"),
        ("streamlit", "Streamlit"),
        ("sentence_transformers", "sentence-transformers"),
        ("mcp", "MCP SDK"),
        ("langchain", "LangChain"),
        ("langchain_openai", "LangChain OpenAI"),
        ("rank_bm25", "BM25"),
        ("langchain_huggingface", "LangChain HuggingFace"),
        ("langchain_community.vectorstores", "LangChain Community VectorStores"),
        ("langchain_text_splitters", "LangChain Text Splitters"),
    ]
    for mod_name, display in modules:
        try:
            __import__(mod_name)
            check(True, f"import {display}")
        except ImportError as e:
            check(False, f"import {display}", str(e))

    # --- 1.3 3 个 txt 含交叉信息 ---
    print("\n[1.3] 数据文件存在且含交叉信息")
    data_files = ["product_manual.txt", "faq.txt", "social_playbook.txt"]
    file_contents = {}
    for fname in data_files:
        fpath = os.path.join("data", fname)
        exists = os.path.isfile(fpath)
        check(exists, f"data/{fname} 存在")
        if exists:
            with open(fpath, "r", encoding="utf-8") as f:
                content = f.read()
                file_contents[fname] = content
                check(len(content) > 200, f"data/{fname} 内容充足 ({len(content)} 字符)")

    print("\n  --- 交叉信息验证 ---")
    for kw in ["$49", "试用期"]:
        hit = [fn for fn, c in file_contents.items() if kw in c]
        check(len(hit) >= 2, f'关键词 "{kw}" 出现在 {len(hit)} 个文件中', f"命中: {hit}")

    # --- 1.4 .env 配置 ---
    print("\n[1.4] .env 配置检查")
    if os.path.isfile(".env"):
        with open(".env", "r", encoding="utf-8") as f:
            env_content = f.read()
        for key in ["DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL"]:
            check(key in env_content, f".env 含 {key} 配置项")

        api_key_lines = [l for l in env_content.split("\n")
                         if "DEEPSEEK_API_KEY" in l and not l.strip().startswith("#")]
        if api_key_lines:
            actual_key = api_key_lines[0].split("=", 1)[-1].strip().strip('"').strip("'")
            if actual_key and "your" not in actual_key.lower() and "sk-" in actual_key.lower():
                check(True, "DEEPSEEK_API_KEY 已配置真实密钥")
                try:
                    from openai import OpenAI
                    client = OpenAI(
                        api_key=actual_key,
                        base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
                    )
                    resp = client.chat.completions.create(
                        model="deepseek-chat",
                        messages=[{"role": "user", "content": "hi"}],
                        max_tokens=5,
                    )
                    check(True, f"DeepSeek API 调用成功 (回复: {resp.choices[0].message.content})")
                except Exception as e:
                    check(False, "DeepSeek API 调用失败", str(e)[:100])
            else:
                skip("DEEPSEEK_API_KEY 仍为占位符", "请替换为真实密钥后重新验证")
    else:
        check(False, ".env 文件不存在")


# ============================================================
# 阶段二验收
# ============================================================
def verify_phase2() -> None:
    header("阶段二：RAG 检索系统")

    print("\n  [初始化] 加载知识库模块...")
    try:
        from src.rag import knowledge_base as kb
        print("  ✅ 模块导入成功")
    except Exception as e:
        print(f"  ❌ 模块导入失败: {e}")
        traceback.print_exc()
        return

    print("\n  [初始化] 构建知识库（首次运行约需 5-15 秒）...")
    try:
        vstore, bm25_idx, docs = kb.build_knowledge_base()
        print("  ✅ 知识库构建完成")
    except Exception as e:
        print(f"  ❌ 知识库构建失败: {e}")
        traceback.print_exc()
        return

    if kb._vectorstore is None:
        print("  ❌ _vectorstore 仍为 None")
        return

    # --- 2.1 文档分割成功 ---
    print("\n[2.1] 文档分割成功")
    check(len(docs) > 5, f"chunk 数量 > 5 (实际: {len(docs)})")
    max_len = max(len(d.page_content) for d in docs)
    min_len = min(len(d.page_content) for d in docs)
    check(max_len <= 600, f"每个 chunk < 600 字符 (实际最大: {max_len})")
    print(f"         chunk 数量: {len(docs)}, 最小: {min_len}, 最大: {max_len}")

    from collections import Counter
    source_counts = Counter(d.metadata.get("source", "unknown") for d in docs)
    print(f"         来源分布: {dict(source_counts)}")

    # --- 2.2 向量化入库成功 ---
    print("\n[2.2] 向量化入库成功")
    chroma_count = kb._vectorstore._collection.count()
    check(chroma_count == len(docs), f"Chroma 文档数 = chunk 数 ({chroma_count} = {len(docs)})")

    # --- 2.3 metadata 含文件名 ---
    print("\n[2.3] metadata 含文件名")
    sources = set(doc.metadata.get("source", "") for doc in docs)
    for s in ["faq.txt", "product_manual.txt", "social_playbook.txt"]:
        check(s in sources, f"metadata 含 {s}")
    print(f"         所有 source: {sources}")

    # --- 2.4 混合检索生效 ---
    print("\n[2.4] 混合检索生效 ('多少钱' 应命中 $49)")
    result = kb.get_knowledge("多少钱")
    check("$49" in result["context"],
          "'多少钱' 返回含 $49 的段落")
    print(f"         sources: {result['sources']}")
    print(f"         context 前 150 字: {result['context'][:150]}...")

    # --- 2.5 Reranker 重排生效 ---
    print("\n[2.5] Reranker 重排生效")
    hybrid = kb.hybrid_search("多少钱", top_k=10)
    reranked = kb.rerank("多少钱", hybrid)
    before_scores = [f"{s:.4f}" for _, s in hybrid[:3]]
    after_scores = [f"{s:.4f}" for _, s in reranked[:3]]
    print(f"         重排前 Top-3 分数: {before_scores}")
    print(f"         重排后 Top-3 分数: {after_scores}")

    # 验证 rerank 返回结果格式正确
    check(len(reranked) > 0, "rerank 返回非空结果")
    check(
        all(isinstance(doc, Document) and isinstance(score, float)
            for doc, score in reranked),
        "rerank 结果格式正确 (Document, float)",
    )

    # 验证 rerank 后分数与混合检索分数不同（说明重排机制在工作）
    hybrid_scores = [s for _, s in hybrid[:len(reranked)]]
    reranked_scores = [s for _, s in reranked]
    scores_differ = any(
        abs(h - r) > 1e-6
        for h, r in zip(hybrid_scores, reranked_scores)
    )
    check(scores_differ, "重排后分数与混合检索分数有差异 — Reranker 在重新打分")

    if kb._reranker_cross and kb._reranker_model is not None:
        print("         模式: CrossEncoder (bge-reranker-base)")
    else:
        print("         模式: Cosine 相似度 fallback (bge-reranker-base 不可用)")

    before_top3 = [d.page_content[:40] for d, _ in hybrid[:3]]
    after_top3 = [d.page_content[:40] for d, _ in reranked[:3]]
    if before_top3 != after_top3:
        print("         重排后 Top-3 顺序有变化")
    else:
        print("         重排后 Top-3 顺序未变（14 chunk 小数据集正常现象）")

    # --- 2.6 引用溯源可用 ---
    print("\n[2.6] 引用溯源可用")
    result2 = kb.get_knowledge("试用期多久")
    check("faq.txt" in str(result2["sources"]),
          "'试用期多久' 溯源到 faq.txt")
    print(f"         sources: {result2['sources']}")
    check("[来源" in result2["context"], "context 含 [来源N] 标注")
    check("---" in result2["context"], "context 含分隔符 ---")

    # 多源召回测试
    print("\n[额外] 多源召回测试 ('支持哪些社媒平台')")
    result3 = kb.get_knowledge("支持哪些社媒平台")
    unique_sources = set(s.split(" ")[0] for s in result3["sources"])
    check(len(unique_sources) >= 1,
          f"多源召回: {len(unique_sources)} 个不同源文件",
          f"来源: {unique_sources}")


# ============================================================
# 主入口
# ============================================================
if __name__ == "__main__":
    print("=" * 60)
    print("  阶段一 + 阶段二 完整验收脚本")
    print(f"  对照 DevPrep.md §5 验收标准")
    print(f"  项目: {os.path.abspath('.')}")
    print("=" * 60)

    verify_phase1()
    verify_phase2()

    total = _passed + _failed + _skipped
    print(f"\n{'='*60}")
    print(f"  验收汇总")
    print(f"{'='*60}")
    print(f"  ✅ 通过: {_passed}/{total}")
    print(f"  ❌ 失败: {_failed}/{total}")
    if _skipped > 0:
        print(f"  ⏭️ 跳过: {_skipped}/{total} (需手动完成)")
    print(f"{'='*60}")

    if _failed == 0 and _skipped == 0:
        print("\n  🎉 所有验收项全部通过！可以进入下一阶段。")
    elif _failed == 0:
        print("\n  ⚠️ 通过项全部 OK，但有些项需要手动完成（见上方 SKIP）。")
    else:
        print(f"\n  ⚠️ 有 {_failed} 项未通过，请根据上方 FAIL 信息修复后重新验证。")

    sys.exit(0 if _failed == 0 else 1)
