import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI, OpenAIEmbeddings


load_dotenv(Path(__file__).resolve().parents[1] / ".env")


def get_llm() -> ChatOpenAI:
    return ChatOpenAI(
        model=os.getenv("LLM_MODEL", "gemini-3.5-flash-lite"),
        base_url=os.getenv(
            "LLM_BASE_URL",
            "https://generativelanguage.googleapis.com/v1beta/openai/",
        ),
        api_key=os.environ["LLM_API_KEY"],
        temperature=0,
        # The Intake Agent owns the three-attempt retry limit.
        max_retries=0,
        timeout=30,
    )


def get_embeddings() -> OpenAIEmbeddings:
    return OpenAIEmbeddings(
        model=os.getenv("EMBEDDING_MODEL", "gemini-embedding-001"),
        base_url=os.getenv(
            "LLM_BASE_URL",
            "https://generativelanguage.googleapis.com/v1beta/openai/",
        ),
        api_key=os.environ["LLM_API_KEY"],
        dimensions=768,
        check_embedding_ctx_length=False,
        max_retries=0,
        request_timeout=30,
    )
