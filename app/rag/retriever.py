"""Retriever utilities for the RAG pipeline."""
from app.core.config import CHROMA_PERSIST_DIR
from app.rag.vectorstore import get_vectorstore


def build_metadata_filter(user_id: int | None = None, document_id: int | None = None) -> dict:
    conditions = []
    if user_id is not None:
        conditions.append({"user_id": int(user_id)})
    if document_id is not None:
        conditions.append({"document_id": int(document_id)})

    if len(conditions) > 1:
        return {"$and": conditions}
    if len(conditions) == 1:
        return conditions[0]
    return {}


def get_retriever(
    user_id: int | None = None,
    document_id: int | None = None,
    top_k: int = 6,
    search_type: str = "mmr",
):
    vectorstore = get_vectorstore()
    filter_dict = build_metadata_filter(user_id=user_id, document_id=document_id)

    search_kwargs: dict = {"k": top_k}
    if search_type == "mmr":
        search_kwargs["fetch_k"] = max(top_k * 3, 15)
        search_kwargs["lambda_mult"] = 0.7

    if filter_dict:
        search_kwargs["filter"] = filter_dict

    return vectorstore.as_retriever(
        search_type=search_type,
        search_kwargs=search_kwargs,
    )


def retrieve_documents(
    query: str,
    user_id: int | None = None,
    document_id: int | None = None,
    top_k: int = 6,
    search_type: str = "mmr",
) -> list:
    """Execute retrieval with runtime fallback from MMR to similarity search."""
    try:
        retriever = get_retriever(
            user_id=user_id,
            document_id=document_id,
            top_k=top_k,
            search_type=search_type,
        )
        return retriever.invoke(query)
    except Exception:
        if search_type != "similarity":
            try:
                fallback = get_retriever(
                    user_id=user_id,
                    document_id=document_id,
                    top_k=top_k,
                    search_type="similarity",
                )
                return fallback.invoke(query)
            except Exception as fallback_err:
                print(f"Retrieval notice: {fallback_err}")
                return []
        return []
