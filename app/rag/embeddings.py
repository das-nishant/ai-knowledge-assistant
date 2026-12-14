"""Embedding utilities for the RAG pipeline."""
from langchain_huggingface import HuggingFaceEmbeddings

_EMBEDDING_MODEL_CACHE = None
_load_failed = False


def model_status() -> str:
    if _EMBEDDING_MODEL_CACHE is not None:
        return "loaded"
    return "failed" if _load_failed else "not_loaded"


def model_loaded() -> bool:
    return _EMBEDDING_MODEL_CACHE is not None


def get_embedding_model():
    """
    Load and cache the embedding model globally in memory.
    Prevents reloading PyTorch model weights from disk on every single request.
    """
    global _EMBEDDING_MODEL_CACHE, _load_failed
    if _EMBEDDING_MODEL_CACHE is None:
        try:
            _EMBEDDING_MODEL_CACHE = HuggingFaceEmbeddings(
                model_name="sentence-transformers/all-MiniLM-L6-v2",
                model_kwargs={"device": "cpu"},
                encode_kwargs={"normalize_embeddings": True},
            )
        except Exception:
            _load_failed = True
            raise

    return _EMBEDDING_MODEL_CACHE


if __name__ == "__main__":
    embedding_model = get_embedding_model()
    vector = embedding_model.embed_query("What is Artificial Intelligence?")
    print(f"Vector Length: {len(vector)}")
    print(vector[:10])