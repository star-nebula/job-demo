"""RAG 知识库模块 — 文档加载、混合检索、重排序、引用溯源

技术栈：
  - Embedding: BAAI/bge-small-zh-v1.5 (本地离线, sentence-transformers)
  - Reranker: BAAI/bge-reranker-base (CrossEncoder) 或 fallback 相似度重排
  - 向量库: Chroma (内存模式)
  - 混合检索: BM25 (权重0.4) + 向量检索 (权重0.6)

注意：
  - 生产环境应使用 bge-reranker-base 做 CrossEncoder 重排序
  - 当前若 reranker 模型不可用，自动 fallback 到 cosine 相似度重排
"""

import os
from typing import Optional

# 离线模式：禁止连接 HuggingFace Hub，仅从本地缓存加载
# 避免网络挂起、消除 "unauthenticated requests" 警告
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

import numpy as np
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import Chroma
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_core.documents import Document
from rank_bm25 import BM25Okapi

# ============================================================
# 全局缓存（模块级别，避免重复加载模型和构建索引）
# ============================================================
_vectorstore: Optional[Chroma] = None
_bm25_index: Optional[BM25Okapi] = None
_bm25_docs: list[Document] = []
_embedding_model: Optional[HuggingFaceEmbeddings] = None
# Reranker: 优先使用 CrossEncoder，不可用时 fallback
_reranker_cross: bool = True  # True=CrossEncoder, False=cosine fallback
_reranker_model: object = None  # CrossEncoder 实例


def _load_documents(data_dir: str = "data") -> list[Document]:
    """加载 data/ 下所有 .txt 文件为 Document 列表。

    Args:
        data_dir: 数据目录路径，相对于项目根目录

    Returns:
        Document 列表，每个 Document 的 metadata 中包含 source 文件名
    """
    docs: list[Document] = []
    for filename in sorted(os.listdir(data_dir)):
        if not filename.endswith(".txt"):
            continue
        filepath = os.path.join(data_dir, filename)
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()
        docs.append(Document(
            page_content=content,
            metadata={"source": filename}
        ))
    return docs


def _split_documents(docs: list[Document]) -> list[Document]:
    """使用 RecursiveCharacterTextSplitter 分割文档。

    分隔符优先级：双换行 → 单换行 → 中文标点 → 空格 → 字符
    Chunk Size=500, Overlap=50

    Args:
        docs: 原始 Document 列表

    Returns:
        分割后的 Document 列表，metadata 继承自原始文档
    """
    splitter = RecursiveCharacterTextSplitter(
        separators=["\n\n", "\n", "。", "！", "？", " ", ""],
        chunk_size=500,
        chunk_overlap=50,
    )
    chunks = splitter.split_documents(docs)
    return chunks


def _get_embedding_model() -> HuggingFaceEmbeddings:
    """获取或初始化 Embedding 模型（BAAI/bge-small-zh-v1.5，离线加载）。

    使用 v1.5 版本（本地缓存可用），CPU 推理。
    生产环境可直接替换为 bge-large-zh-v1.5 提升精度。

    Returns:
        HuggingFaceEmbeddings 实例
    """
    global _embedding_model
    if _embedding_model is None:
        _embedding_model = HuggingFaceEmbeddings(
            model_name="BAAI/bge-small-zh-v1.5",
            model_kwargs={"device": "cpu"},
            encode_kwargs={"normalize_embeddings": True},
        )
        print("[RAG] Embedding 模型加载完成: BAAI/bge-small-zh-v1.5 (CPU)")
    return _embedding_model


def _get_reranker():
    """获取或初始化 Reranker 模型。

    优先加载 BAAI/bge-reranker-base (CrossEncoder)，
    若模型不可用则 fallback 到 cosine 相似度重排。

    Returns:
        CrossEncoder 实例 或 None（表示使用 fallback）
    """
    global _reranker_model, _reranker_cross
    if _reranker_model is not None:
        return _reranker_model
    if not _reranker_cross and _reranker_model is None:
        # 已经尝试过且失败，直接返回
        return None

    # 尝试加载 CrossEncoder（HF_HUB_OFFLINE=1 保证不联网）
    try:
        from sentence_transformers import CrossEncoder
        _reranker_model = CrossEncoder(
            "BAAI/bge-reranker-base",
            local_files_only=True,
        )
        _reranker_cross = True
        print("[RAG] Reranker 模型加载完成: BAAI/bge-reranker-base (CrossEncoder)")
        return _reranker_model
    except Exception as e:
        _reranker_cross = False
        _reranker_model = None
        print(f"[RAG] Reranker 模型不可用 ({e})，fallback 到 cosine 相似度重排")
        print("[RAG] 提示：生产环境建议部署 bge-reranker-base 获得更好精度")
        return None


def build_knowledge_base(data_dir: str = "data") -> tuple[Chroma, BM25Okapi, list[Document]]:
    """构建知识库：加载文档 → 分割 → 向量化 + BM25 索引。

    结果缓存在模块全局变量中，后续调用直接复用。

    Args:
        data_dir: 数据目录路径

    Returns:
        (Chroma 向量库, BM25 索引, BM25 对应的 Document 列表)
    """
    global _vectorstore, _bm25_index, _bm25_docs

    # 1. 加载原始文档
    raw_docs = _load_documents(data_dir)
    print(f"[RAG] 加载了 {len(raw_docs)} 个原始文档")

    # 2. 智能分割
    chunks = _split_documents(raw_docs)
    print(f"[RAG] 分割为 {len(chunks)} 个 chunk")
    for i, chunk in enumerate(chunks[:3]):
        src = chunk.metadata.get("source", "unknown")
        print(f"[RAG]   chunk[{i}] source={src} len={len(chunk.page_content)}")

    # 3. 向量化存储 (Chroma)
    embedding = _get_embedding_model()
    _vectorstore = Chroma.from_documents(
        documents=chunks,
        embedding=embedding,
        collection_name="glowlink_knowledge",
    )
    print(f"[RAG] Chroma 入库完成，collection 文档数={_vectorstore._collection.count()}")

    # 4. 构建 BM25 索引
    _bm25_docs = chunks
    tokenized_corpus = [chunk.page_content.split() for chunk in chunks]
    _bm25_index = BM25Okapi(tokenized_corpus)
    print(f"[RAG] BM25 索引构建完成，文档数={len(chunks)}")

    # 5. 预热 Reranker（有缓存则加载，无缓存则快速跳过）
    _get_reranker()

    return _vectorstore, _bm25_index, _bm25_docs


def hybrid_search(
    query: str,
    top_k: int = 10,
) -> list[tuple[Document, float]]:
    """混合检索：BM25 + 向量检索，权重 4:6。

    先各自召回 top_k，合并去重后按加权分数排序，返回 top_k。

    Args:
        query: 检索查询
        top_k: 返回文档数量

    Returns:
        [(Document, 加权分数), ...] 按分数降序排列
    """
    global _vectorstore, _bm25_index, _bm25_docs

    if _vectorstore is None or _bm25_index is None:
        build_knowledge_base()

    # BM25 检索
    tokenized_query = query.split()
    bm25_scores = _bm25_index.get_scores(tokenized_query)
    bm25_top_indices = sorted(
        range(len(bm25_scores)), key=lambda i: bm25_scores[i], reverse=True
    )[:top_k]

    # 向量检索
    vector_results_raw = _vectorstore.similarity_search_with_score(query, k=top_k)

    # 合并去重，加权打分（BM25 权重 0.4，向量权重 0.6）
    all_docs: dict[str, tuple[Document, float]] = {}

    # 归一化 BM25
    max_bm25 = max(bm25_scores) if max(bm25_scores) > 0 else 1.0
    for idx in bm25_top_indices:
        doc = _bm25_docs[idx]
        doc_id = f"bm25_{idx}"
        weight = 0.4 * (bm25_scores[idx] / max_bm25)
        all_docs[doc_id] = (doc, weight)

    # 合并向量检索结果
    for doc, score in vector_results_raw:
        doc_id = f"vec_{doc.metadata.get('source', '')}_{hash(doc.page_content)}"
        # Chroma 返回距离，转为相似度 [0, 1]
        similarity = 1.0 / (1.0 + score)
        vec_weight = 0.6 * similarity
        if doc_id in all_docs:
            existing_doc, existing_weight = all_docs[doc_id]
            all_docs[doc_id] = (existing_doc, existing_weight + vec_weight)
        else:
            all_docs[doc_id] = (doc, vec_weight)

    # 按加权分数排序
    sorted_results = sorted(all_docs.values(), key=lambda x: x[1], reverse=True)
    return sorted_results[:top_k]


def rerank(query: str, docs_with_scores: list[tuple[Document, float]]) -> list[tuple[Document, float]]:
    """对混合检索结果进行重排序。

    优先使用 CrossEncoder (bge-reranker-base) 做 (query, doc) pair 打分；
    若 CrossEncoder 不可用，fallback 到 cosine 相似度重排
    （用 embedding 模型对 query 和每个 chunk 计算余弦相似度）。

    Args:
        query: 原始查询
        docs_with_scores: [(Document, 混合检索分数), ...]

    Returns:
        重排后的 [(Document, reranker_score), ...] 按分数降序
    """
    global _reranker_cross

    if _reranker_cross and _reranker_model is not None:
        # === 方案 A: CrossEncoder 精排 ===
        pairs = [(query, doc.page_content) for doc, _ in docs_with_scores]
        scores = _reranker_model.predict(pairs)
        scores_list = [float(s) for s in scores]
    else:
        # === 方案 B: Cosine 相似度重排 (fallback) ===
        # 将 query 和每个 chunk 分别做 embedding，计算 cosine 相似度
        embedding = _get_embedding_model()
        query_vec = np.array(embedding.embed_query(query))
        scores_list = []
        for doc, _ in docs_with_scores:
            doc_vec = np.array(embedding.embed_query(doc.page_content))
            # cosine 相似度
            cos_sim = np.dot(query_vec, doc_vec) / (
                np.linalg.norm(query_vec) * np.linalg.norm(doc_vec) + 1e-8
            )
            scores_list.append(float(cos_sim))

    # 组装结果并排序
    results = list(zip(
        [doc for doc, _ in docs_with_scores],
        scores_list,
    ))
    results.sort(key=lambda x: x[1], reverse=True)
    return results


def get_knowledge(query: str, top_k: int = 3) -> dict:
    """知识检索入口函数：混合检索 → 重排序 → 拼接上下文 + 溯源。

    这是后续 Agent 调用的唯一入口。返回结构化结果包含
    context（拼接文本）和 sources（来源列表）。

    Args:
        query: 用户查询
        top_k: 最终返回的文档数量

    Returns:
        {
            "context": "拼接好的上下文字符串",
            "sources": ["faq.txt 第3段", "product_manual.txt 第1段"],
            "chunks": [Document, ...]
        }
    """
    # Step 1: 混合检索 (召回 Top-10)
    hybrid_results = hybrid_search(query, top_k=10)

    # Step 2: Reranker 重排
    reranked = rerank(query, hybrid_results)
    top_docs = reranked[:top_k]

    # Step 3: 拼接上下文 + 溯源
    context_parts: list[str] = []
    sources: list[str] = []
    for i, (doc, score) in enumerate(top_docs):
        source = doc.metadata.get("source", "unknown")
        context_parts.append(f"[来源{i+1}: {source}]\n{doc.page_content}")
        sources.append(f"{source} 第{i+1}段")

    context = "\n\n---\n\n".join(context_parts)

    return {
        "context": context,
        "sources": sources,
        "chunks": [doc for doc, _ in top_docs],
    }


# ============================================================
# 自检入口
# ============================================================
if __name__ == "__main__":
    print("=" * 60)
    print("RAG 知识库自检")
    print("=" * 60)

    # Step 1-2: 构建知识库
    build_knowledge_base()

    # Step 3-4: 检索测试
    test_queries = [
        ("多少钱", "定价查询 — 验证 BM25 命中 $49"),
        ("试用期多久", "FAQ 查询 — 验证溯源到 faq.txt"),
        ("支持哪些社媒平台", "功能查询 — 验证多源召回"),
    ]
    for q, desc in test_queries:
        print(f"\n>>> [{desc}] 查询: {q}")
        result = get_knowledge(q)
        print(f"    sources: {result['sources']}")
        print(f"    context 前 200 字: {result['context'][:200]}...")

    # 验收检查：验证重排前后有变化
    print("\n" + "=" * 60)
    print("重排序效果验证 (Reranker)")
    print("=" * 60)
    test_q = "多少钱"
    hybrid = hybrid_search(test_q, top_k=10)
    reranked = rerank(test_q, hybrid)
    print(f"重排前 Top-3 分数: {[f'{s:.4f}' for _, s in hybrid[:3]]}")
    print(f"重排后 Top-3 分数: {[f'{s:.4f}' for _, s in reranked[:3]]}")
    if [d.page_content[:30] for d, _ in hybrid[:3]] != [d.page_content[:30] for d, _ in reranked[:3]]:
        print(">> 重排后顺序有变化 — Reranker 生效")
    else:
        print(">> 重排后顺序未变（在小数据集上可能一致，大数据集会有明显差异）")
