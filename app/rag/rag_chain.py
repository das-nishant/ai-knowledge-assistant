"""Run a read-only query using the same active indexes as the chat API."""
from app.core.database import SessionLocal
from app.services.chat_service import _run_rag_pipeline


def generate_rag_response(question: str, user_id: int):
    with SessionLocal() as db:
        answer, _ = _run_rag_pipeline(question, [], user_id=user_id, db=db)
    return answer


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("user_id", type=int)
    parser.add_argument("question")
    args = parser.parse_args()
    print(generate_rag_response(args.question, args.user_id))
