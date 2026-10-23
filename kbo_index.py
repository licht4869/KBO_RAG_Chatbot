"""Persistent, content-aware Chroma upsert. No embeddings are generated in offline mode."""
import json

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from kbo_data import external_text, fingerprint, player_text


def player_documents(dataset):
    return [Document(page_content=player_text(p), metadata={
        'id': 'player:' + p['player_id'], 'player_id': p['player_id'],
        'title': p['name_ko'] + ' 선수 메타데이터', 'source_url': p.get('profile_url') or '',
        'record_as_of': p.get('record_as_of') or '', 'source_type': 'metadata',
    }) for p in dataset.players]


def external_documents(dataset, settings):
    splitter = RecursiveCharacterTextSplitter(chunk_size=settings.chunk_size,
                                              chunk_overlap=settings.chunk_overlap)
    records = []
    exclusions = []
    for d in dataset.documents:
        text = external_text(d)
        if not d.get('source_url') or not (d.get('content') or d.get('summary')):
            exclusions.append({'id': d['document_id'], 'reason': '출처 또는 본문/근거 요약 없음'})
            continue
        for i, chunk in enumerate(splitter.split_text(text)):
            records.append(Document(page_content=chunk, metadata={
                'id': f"external:{d['document_id']}:{i}", 'document_id': d['document_id'],
                'title': d['title'], 'source_url': d['source_url'],
                'related_player_ids': json.dumps(d.get('related_player_ids') or []),
                'related_rule_ids': json.dumps(d.get('related_rule_ids') or []),
                'retrieved_at': d.get('retrieved_at') or '', 'source_type': d['source_type'],
                'license': d.get('license') or '', 'usage_notes': d.get('usage_notes') or '',
                'page_number': str(d.get('page_number') or ''),
            }))
    return records, exclusions


class Index:
    def __init__(self, settings, embeddings=None):
        from langchain_chroma import Chroma
        from langchain_openai import OpenAIEmbeddings
        embeddings = embeddings or OpenAIEmbeddings(model=settings.embedding_model, api_key=settings.key,
                        base_url=settings.base_url, request_timeout=60, max_retries=2, check_embedding_ctx_length=False)
        self.settings = settings
        self.players = Chroma(collection_name=settings.metadata_collection, embedding_function=embeddings,
                              persist_directory=str(settings.index_dir))
        self.external = Chroma(collection_name=settings.external_collection, embedding_function=embeddings,
                               persist_directory=str(settings.index_dir))

    @staticmethod
    def sync(store, documents):
        existing = store.get()
        old = {pid: meta.get('content_hash') for pid, meta in zip(existing['ids'], existing['metadatas'])}
        desired = {d.metadata['id'] for d in documents}
        changed = []
        for d in documents:
            metadata = {k: v for k, v in d.metadata.items() if k != 'content_hash'}
            digest = fingerprint(d.page_content + json.dumps(metadata, sort_keys=True))
            if old.get(d.metadata['id']) != digest:
                d.metadata['content_hash'] = digest
                changed.append(d)
        for start in range(0, len(changed), 64):
            batch = changed[start:start + 64]
            store.add_documents(batch, ids=[d.metadata['id'] for d in batch])
        stale = list(set(old) - desired)
        if stale:
            store.delete(ids=stale)
        count = len(store.get()['ids'])
        if count != len(desired):
            raise RuntimeError('색인 수 검증 실패')
        return {'before': len(old), 'after': count, 'updated': len(changed), 'deleted': len(stale)}

    def build(self, dataset):
        docs, excluded = external_documents(dataset, self.settings)
        return {'dataset': dataset.report(), 'metadata': self.sync(self.players, player_documents(dataset)),
                'external': self.sync(self.external, docs), 'excluded': excluded}

    def search(self, question, player_ids):
        # Explicit players are always retrieved, regardless of similarity ranking.
        metadata = []
        if player_ids:
            data = self.players.get(ids=['player:' + pid for pid in player_ids])
            metadata = [Document(page_content=t, metadata=m) for t, m in zip(data['documents'], data['metadatas'])]
        else:
            metadata = self.players.similarity_search(question, k=self.settings.top_k)
        return metadata, self.external.similarity_search(question, k=self.settings.top_k)
