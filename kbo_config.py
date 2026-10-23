"""All paths are anchored to this project; credentials are never logged."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / '.env')


@dataclass(frozen=True)
class Settings:
    model: str = os.getenv('KBO_MODEL', 'gpt-5.4-nano')
    embedding_model: str = os.getenv('KBO_EMBEDDING_MODEL', 'text-embedding-3-small')
    base_url: str = os.getenv('KBO_BASE_URL', 'https://gms.ssafy.io/gmsapi/api.openai.com/v1/')
    chunk_size: int = int(os.getenv('KBO_CHUNK_SIZE', '1000'))
    chunk_overlap: int = int(os.getenv('KBO_CHUNK_OVERLAP', '200'))
    top_k: int = int(os.getenv('KBO_TOP_K', '5'))
    temperature: float = float(os.getenv('KBO_TEMPERATURE', '0'))
    metadata_collection: str = os.getenv('KBO_METADATA_COLLECTION', 'kbo_metadata')
    external_collection: str = os.getenv('KBO_EXTERNAL_COLLECTION', 'kbo_external_docs')

    def __post_init__(self):
        if not 0 <= self.chunk_overlap < self.chunk_size or self.top_k < 1:
            raise ValueError('청크 설정 또는 Top-k가 올바르지 않습니다.')

    @property
    def key(self):
        return os.getenv('GMS_KEY') or os.getenv('OPENAI_API_KEY')

    @property
    def index_dir(self):
        import hashlib
        identity = f'{self.base_url}|{self.embedding_model}|{self.chunk_size}|{self.chunk_overlap}'
        return ROOT / '.cache' / 'chroma' / hashlib.sha256(identity.encode()).hexdigest()[:16]


def chat_model(settings):
    from langchain_openai import ChatOpenAI
    if not settings.key:
        raise ValueError('GMS_KEY 또는 OPENAI_API_KEY가 필요합니다.')
    return ChatOpenAI(model=settings.model, api_key=settings.key, base_url=settings.base_url,
                      temperature=settings.temperature, timeout=60, max_retries=2)
