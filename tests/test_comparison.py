import pytest

from kbo_comparison import chart_records, minimum_samples, sample_eligible
from kbo_config import Settings
from kbo_data import Dataset
from kbo_rag import Rag


@pytest.fixture(scope='module')
def data():
    return Dataset()


def test_minimum_innings_filters_answer_table_and_graph_rows(data):
    state = Rag(data, Settings()).ask('류현진과 문동주 성적을 비교해 줘', minimums={'min_innings': 100})
    assert [r['name'] for r in state['rows']] == ['류현진']
    assert state['sample_summary']['excluded_names'] == ['문동주']
    assert all(s.get('player_id') != '68743' for s in state['sources'])
    assert '문동주' not in state['answer'] and '문동주' not in state['details']
    assert '우열 비교는 할 수 없습니다' in state['answer'] and state['generation_mode'] == 'sample_summary'
    records = chart_records(state['rows'], 'IP')
    assert len(records) == 1 and records[0]['기록'] == pytest.approx(404 / 3)
    assert records[0]['표본'] == '134.2이닝 (야구식 표기)'


def test_minimum_filter_precedes_search_limit_and_all_filtered_notice(data):
    state = Rag(data, Settings()).ask('ERA가 가장 낮은 투수 5명을 알려줘', minimums={'min_innings': 100})
    assert len(state['rows']) == 5
    assert all(r['stats']['IP'] >= 100 for r in state['rows'])
    assert [r['stats']['ERA'] for r in state['rows']] == sorted(r['stats']['ERA'] for r in state['rows'])
    empty = Rag(data, Settings()).ask('류현진과 문동주 성적을 비교해 줘', minimums={'min_innings': 1000})
    assert not empty['rows'] and not empty['sources'] and not empty['details']
    assert '조건을 만족하는 수집 기록이 없습니다' in empty['answer']


def test_pa_minimum_and_question_conditions_are_both_applied(data):
    state = Rag(data, Settings()).ask('OPS가 가장 높은 타자 5명을 알려줘', minimums={'min_pa': 300})
    assert len(state['rows']) == 5 and all(r['stats']['PA'] >= 300 for r in state['rows'])
    state = Rag(data, Settings()).ask('500타석 이상 OPS가 가장 높은 타자 5명을 알려줘', minimums={'min_pa': 300})
    assert state['rows'] and all(r['stats']['PA'] >= 500 for r in state['rows'])


def test_fractional_innings_missing_zero_and_mixed_roles():
    minimums = minimum_samples({'min_innings': 1, 'min_pa': 50})
    pitcher = {'id': '1', 'name': 'A', 'role': 'pitcher', 'stats': {'IP': 1 / 3, 'IP_display': '0.1', 'ERA': 0}}
    assert not sample_eligible(pitcher, minimums)
    pitcher['stats']['IP'] = 1
    assert sample_eligible(pitcher, minimums)
    batter = {'id': '2', 'name': 'B', 'role': 'batter', 'stats': {'PA': 50, 'OPS': None}}
    assert sample_eligible(batter, minimums)
    batter['stats']['PA'] = None
    assert not sample_eligible(batter, minimums)
    assert chart_records([batter], 'OPS') == []
    assert chart_records([pitcher], 'ERA')[0]['기록'] == 0
    for bad in (-1, float('nan'), float('inf')):
        with pytest.raises(ValueError):
            minimum_samples({'min_innings': bad})


def test_minimums_do_not_filter_profiles_or_rules(data):
    rag = Rag(data, Settings())
    rule = rag.ask('ABS 규칙을 알려줘', minimums={'min_innings': 1000, 'min_pa': 2000})
    assert rule['sources'] and not rule['sample_summary']['applied']
    profile = rag.ask('류현진의 프로필', minimums={'min_innings': 1000})
    assert len(profile['rows']) == 1 and not profile['sample_summary']['applied']


def test_ambiguous_choice_resumes_validated_question_and_rejects_wrong_ids(data):
    class NoModelCalls:
        def invoke(self, messages):
            pytest.fail('A clarification must reuse the saved query plan.')
    from kbo_query import interpret
    question = '이주형과 류현진의 2026년 성적을 비교해 줘'
    first = Rag(data, Settings()).ask(question)
    assert len(first['ambiguities']) == 3 and not first['rows']
    choice = first['ambiguities'][0]
    plan, candidates, notice = interpret(question, data, NoModelCalls(), resolved={'이주형': choice['id']}, prepared_plan=first['plan'])
    assert not candidates and not notice
    assert set(plan.player_ids) == {choice['id'], '76715'}
    result = Rag(data, Settings()).ask(question, resolved={'이주형': choice['id']}, prepared_plan=first['plan'])
    assert {r['id'] for r in result['rows']} == {choice['id'], '76715'}
    assert 'birth_date' in choice['profile'] and choice['teams']
    rejected = Rag(data, Settings()).ask(question, resolved={'이주형': '76715'}, prepared_plan=first['plan'])
    assert '후보에서 확인할 수 없습니다' in rejected['answer'] and not rejected['sources']
    # A unique second name must not disappear during clarification.
    assert '류현진' in result['answer']
