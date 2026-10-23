"""Synthetic edge cases are isolated here; snapshot tests use original dataset read-only."""
import copy
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from kbo_config import Settings
from kbo_data import Dataset
from kbo_external import keywords, select_documents
from kbo_index import Index, external_documents, player_documents
from kbo_query import interpret, parse_json
from kbo_rag import Rag, cited_sources
from kbo_stats import innings_outs, values


@pytest.fixture(scope='module')
def data():
    return Dataset()


def named(data, name):
    return next(p for p in data.players if p['name_ko'] == name)


def test_snapshot_and_paths(data, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    fresh = Dataset()
    assert len(fresh.players) == 943 and len(fresh.rules) == 140 and len(fresh.documents) == 1274
    assert len({p['player_id'] for p in data.players}) == 943
    assert data.report()['minimum_100_shortfall'] == 0


@pytest.mark.parametrize('text,expected', [('6.1', 19), ('6.2', 20), ('0', 0), ('134.2', 404)])
def test_innings(text, expected):
    assert innings_outs(text) == expected


def test_invalid_innings():
    with pytest.raises(ValueError):
        innings_outs('6.3')


def test_derivation_null_zero_and_level(data):
    p = copy.deepcopy(named(data, '류현진'))
    stats, _ = values(p)
    assert stats['SO/9'] == pytest.approx(115 * 27 / 404)
    assert stats['K/BB'] == 5.75
    assert values(p, 'second_team')[0] == {}
    p['first_team']['pitching_stats']['walks'] = 0
    assert values(p)[0]['K/BB'] is None
    assert values(p)[0]['BB/9'] == 0
    p['first_team']['pitching_stats']['strikeouts'] = None
    assert values(p)[0]['SO/9'] is None
    p['season'] = 2025
    assert values(p)[0] == {}


def test_no_source_no_stats(data):
    p = copy.deepcopy(named(data, '류현진'))
    p['sources']['first_team'] = []
    assert values(p)[0] == {}


def test_compare_and_followup(data):
    rag = Rag(data, Settings())
    first = rag.ask('류현진과 문동주의 2026년 성적을 비교해 줘')
    assert len(first['rows']) == 2
    assert 'SO/9' in first['answer'] and '3.880' in first['answer']
    follow = rag.ask('그럼 둘 중에서 탈삼진 능력은 누가 더 좋아?', previous=first['plan'])
    assert follow['plan']['player_ids'] == first['plan']['player_ids']
    changed = rag.ask('김도영의 성적은?', previous=first['plan'])
    assert changed['plan']['player_names'] == ['김도영']
    assert len(cited_sources(first['answer'], first['sources'])) >= 2


def test_batters_and_mixed(data):
    rag = Rag(data, Settings())
    assert 'OPS' in rag.ask('김도영과 구자욱의 타격 성적을 비교해 줘')['answer']
    assert '종합 우열 판단을 보류' in rag.ask('류현진과 김도영을 비교해 줘')['answer']


def test_filter_and_sort(data):
    result = Rag(data, Settings()).ask('2026년 KBO에서 100이닝 이상 던지고 ERA가 가장 낮은 투수 5명을 알려줘')
    rows = result['rows']
    assert len(rows) == 5 and all(r['stats']['IP'] >= 100 for r in rows)
    assert [r['stats']['ERA'] for r in rows] == sorted(r['stats']['ERA'] for r in rows)
    assert '데이터셋 내' in result['answer']
    filtered = Rag(data, Settings()).ask('한화 이글스의 ERA 3.00 미만 투수를 알려줘')
    assert all(r['stats']['ERA'] < 3 for r in filtered['rows'])


def test_season_transfer_and_abs(data):
    rag = Rag(data, Settings())
    assert '2026년 시즌만' in rag.ask('류현진 2025년 성적')['answer']
    assert '미수집' in rag.ask('류현진 이적 구단별 분할 성적')['answer']
    result = rag.ask('KBO ABS 규칙을 설명해 줘')
    assert any(s['kind'] == 'rule' for s in result['sources'])
    assert '[근거 ' in result['answer']


def test_unknown_id_and_ambiguous(data):
    duplicate_names = {}
    for p in data.players:
        duplicate_names.setdefault(p['name_ko'], []).append(p)
    people = next(v for v in duplicate_names.values() if len(v) > 1)
    plan, candidates, notice = interpret(people[0]['name_ko'] + ' 성적', data)
    assert notice and len(candidates) > 1
    plan, candidates, notice = interpret(people[0]['name_ko'] + ' 성적', data,
                                       selected=[people[0]['player_id']])
    assert not notice and len(plan.player_ids) == 1
    assert not interpret('그 선수 성적', data, selected=['nonexistent'])[0].player_ids


class FakeModel:
    def __init__(self, output):
        self.output = output

    def invoke(self, messages):
        return SimpleNamespace(content=json.dumps(self.output))


@pytest.mark.parametrize('question', [
    '홍길동의 성적', '홍길동 선수의 키와 몸무게는?', '홍길동 성적을 알려줘',
    '홍길동과 류현진의 성적 비교', '류현진과 홍길동을 비교해 줘',
    '한화 이글스의 홍길동 성적', '홍길동 선수에 대해 알려줘',
])
def test_missing_local_player_never_falls_back_to_selected_or_previous_player(data, question):
    assert not any(p['name_ko'] == '홍길동' for p in data.players)
    selected = [named(data, '류현진')['player_id']]
    state = Rag(data, Settings()).ask(question, selected=selected,
                                    previous={'player_ids': selected, 'level': 'first_team'})
    assert state['answer'] == '존재하지 않는 선수입니다.'
    assert state['notice'] == state['answer']
    assert state['rows'] == [] and state['sources'] == [] and state['details'] == ''


def test_missing_model_extracted_player_stops_before_search_and_generation(data):
    class NameModel:
        calls = 0
        def invoke(self, messages):
            self.calls += 1
            assert self.calls == 1, 'Missing players must not trigger answer generation.'
            return SimpleNamespace(content=json.dumps({'intent': 'compare', 'player_names': ['류현진', '홍길동']}))

    class UnusedIndex:
        def search(self, *args):
            pytest.fail('Missing players must not trigger document search.')

    model = NameModel()
    state = Rag(data, Settings(), model=model, index=UnusedIndex()).ask('류현진과 홍길동을 비교해 줘')
    assert state['answer'] == '존재하지 않는 선수입니다.' and model.calls == 1
    assert state['rows'] == [] and state['sources'] == []


def test_existing_player_without_stats_and_empty_search_are_not_missing_players(data):
    rag = Rag(data, Settings())
    assert rag.ask('류현진의 2군 성적')['answer'] != '존재하지 않는 선수입니다.'
    assert rag.ask('한화 이글스의 ERA 0.00 미만 투수를 알려줘')['answer'] != '존재하지 않는 선수입니다.'
    selected = [named(data, '류현진')['player_id']]
    for question in ('투구 스타일을 알려줘', '구종 정보를 알려줘', '키와 몸무게를 알려줘', '한화 소속 선수 성적'):
        assert not interpret(question, data, selected=selected)[2]


def test_json_and_keywords(data):
    assert parse_json('```json\n{"queries":["ERA"]}\n```')['queries'] == ['ERA']
    p = named(data, '류현진')
    assert '류현진' in keywords('장점?', [p], FakeModel({'queries': ['투구 스타일']}))
    with pytest.raises(ValueError):
        keywords('장점?', [p], FakeModel({'queries': []}))


def test_document_identity_gate(data):
    a, b = named(data, '류현진'), named(data, '문동주')
    docs = [d for d in data.documents if b['player_id'] in d.get('related_player_ids', [])]
    selected, excluded = select_documents('류현진 설명', docs, [a['player_id']])
    assert not selected and excluded
    docs = [d for d in data.documents if a['player_id'] in d.get('related_player_ids', [])]
    with pytest.raises(ValueError):
        select_documents('류현진', docs, [a['player_id']], FakeModel({'document_ids': ['invented']}))


def test_chunk_config_and_metadata(data):
    docs, _ = external_documents(data, Settings())
    smaller, _ = external_documents(data, replace(Settings(), chunk_size=300, chunk_overlap=50))
    assert len(smaller) > len(docs)
    assert len({d.metadata['id'] for d in docs}) == len(docs)
    assert all(len(d.page_content) <= 1000 for d in docs)
    assert all('related_player_ids' in d.metadata and d.metadata['source_url'] for d in docs)
    assert len(player_documents(data)) == 943


def test_chroma_idempotency_and_both_collections(data, tmp_path):
    # Deterministic synthetic embeddings test persistence/upsert, not retrieval quality.
    from langchain_core.embeddings import DeterministicFakeEmbedding
    class LocalSettings:
        metadata_collection = 'test_metadata'
        external_collection = 'test_external'
        top_k = 3
        index_dir = tmp_path
    index = Index(LocalSettings(), embeddings=DeterministicFakeEmbedding(size=16))
    players = player_documents(data)[:3]
    docs, _ = external_documents(data, Settings())
    assert Index.sync(index.players, players)['after'] == 3
    assert Index.sync(index.players, players)['updated'] == 0
    assert Index.sync(index.external, docs[:5])['after'] == 5
    assert Index.sync(index.external, docs[:5])['updated'] == 0
    metadata, external = index.search('야구', [players[0].metadata['player_id']])
    assert len(metadata) == 1 and len(external) == 3
    assert Index.sync(index.external, docs[:2])['deleted'] == 3


def test_missing_file_and_duplicate(tmp_path):
    (tmp_path / 'kbo_players.json').write_text(json.dumps({'players': [
        {'player_id': '1', 'season': 2026}, {'player_id': '1', 'season': 2026}]}))
    d = Dataset(tmp_path)
    assert d.players == [] and len(d.warnings) == 3


def test_query_model_does_not_authorize_invented_id(data):
    plan, _, error = interpret('그 선수 성적', data,
        FakeModel({'intent': 'stats', 'player_ids': ['76715']}))
    assert not error and plan.player_ids == []
    with pytest.raises(ValueError):
        interpret('류현진', data, FakeModel({'intent': 'unsupported'}))


def test_generated_citations_are_validated(data):
    rag = Rag(data, Settings(), model=FakeModel({'answerable': True,
        'paragraphs': [{'text': '없는 사실을 답해요.', 'citations': [999]}]}))
    result = rag.generate({'rows': [], 'plan': {'level': 'first_team', 'intent': 'rule'}, 'question': 'ABS',
                           'sources': [{'kind': 'rule', 'rule': data.rules[0]}]})
    assert '없는 사실' not in result['answer'] and '[근거 999]' not in result['answer']
    assert result['generation_mode'] == 'local_summary'


def test_wiki_cache_without_network(tmp_path, monkeypatch):
    import kbo_external
    monkeypatch.setenv('WIKI_CONTACT', 'test@example.com')
    monkeypatch.setattr(kbo_external, 'ROOT', tmp_path)
    client = kbo_external.WikiClient()
    calls = []
    class Response:
        def raise_for_status(self):
            pass
        def json(self):
            return {'query': {'search': []}}
    monkeypatch.setattr(client.session, 'get', lambda *a, **k: calls.append(k) or Response())
    assert client.request({'action': 'query'}) == client.request({'action': 'query'})
    assert len(calls) == 1


def test_pdf_extraction_local(tmp_path):
    from pypdf import PdfWriter
    from kbo_external import read_local_pdf
    path = tmp_path / 'synthetic.pdf'
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(path)
    result = read_local_pdf(path, 'https://example.com/synthetic.pdf', [1])
    assert result[0]['page_number'] == 1 and result[0]['content'] == ''


def test_full_graph_with_mock_llm_and_real_chroma(data, tmp_path):
    from langchain_core.embeddings import DeterministicFakeEmbedding
    class LocalSettings:
        metadata_collection = 'graph_metadata'
        external_collection = 'graph_external'
        top_k = 5
        index_dir = tmp_path
    settings = LocalSettings()
    index = Index(settings, embeddings=DeterministicFakeEmbedding(size=16))
    ids = {named(data, name)['player_id'] for name in ('류현진', '문동주')}
    Index.sync(index.players, [d for d in player_documents(data) if d.metadata['player_id'] in ids])
    chunks, _ = external_documents(data, Settings())
    chunks = [d for d in chunks if set(json.loads(d.metadata['related_player_ids'])) & ids]
    Index.sync(index.external, chunks)
    class ScriptedModel:
        def invoke(self, messages):
            prompt = messages[0]['content']
            if 'KBO 질문을 JSON으로 분석' in prompt:
                result = {'intent': 'compare', 'player_names': ['류현진', '문동주']}
            elif '자료 조사자' in prompt:
                result = {'queries': ['탈삼진 능력']}
            elif '후보만 선택' in prompt:
                payload = json.loads(messages[1]['content'])
                result = {'document_ids': [d['document_id'] for d in payload['candidates']]}
            else:
                result = {'answerable': True, 'paragraphs': [
                        {'text': '두 선수의 평균자책점과 탈삼진, 투구 이닝을 함께 비교합니다.', 'citations': [1, 2]}]}
            return SimpleNamespace(content=json.dumps(result))
    progress = []
    result = Rag(data, settings, model=ScriptedModel(), index=index, progress=progress.append).ask('류현진과 문동주를 비교해 줘')
    assert result['diagnostics']['metadata_vector_hits'] == 2
    assert result['diagnostics']['external_vector_hits'] > 0
    assert '탈삼진 능력' in result['diagnostics']['queries']
    assert len(result['rows']) == 2
    assert result['generation_mode'] == 'llm_paragraphs'
    assert progress.index('질문과 관련된 문서를 찾고 있습니다.') < progress.index('찾은 자료가 질문과 관련 있는지 확인하고 있습니다.')
    assert progress[-1] == '답변의 수치와 각주, 문체를 확인하고 있습니다.'
    assert '두 선수의 평균자책점' in result['answer']
    assert '| 선수 |' in result['details'] and '| 선수 |' not in result['answer']
    assert all(any(s.get('player_id') == pid for s in result['sources']) for pid in ids)
