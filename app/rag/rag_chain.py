from langchain_groq import ChatGroq
from langchain_core.output_parsers import StrOutputParser

from app.core.config import GROQ_API_KEY, GROQ_MODEL
from app.prompts.rag_prompt import rag_prompt
from app.rag.retriever import retrieve_documents


def generate_rag_response(question: str):
    docs = retrieve_documents(question)
    context = "\n\n".join(doc.page_content for doc in docs)

    llm = ChatGroq(
        model=GROQ_MODEL,
        api_key=GROQ_API_KEY,
    )
    chain = rag_prompt | llm | StrOutputParser()

    return chain.invoke(
        {
            "history": [],
            "context": context,
            "question": question,
        }
    )


if __name__ == "__main__":
    question = "What is Deep Learning?"
    answer = generate_rag_response(question)
    print(answer)
