"""Actual snapshot examples; deliberately no LLM/API quality claim."""
from kbo_config import ROOT, Settings
from kbo_data import Dataset, dump
from kbo_rag import Rag, cited_sources

QUESTIONS = [
    '류현진과 문동주 중에서 누가 더 2026년 시즌에 뛰어나?',
    '김도영과 구자욱의 타격 성적을 비교해 줘',
    '한화 이글스의 ERA 3.00 미만 투수를 알려줘',
    '류현진의 키와 몸무게는?',
    'KBO ABS 규칙을 설명해 줘',
    '2026년 KBO에서 100이닝 이상 던지고 ERA가 가장 낮은 투수 5명을 알려줘',
    '문동주의 투구 스타일과 장점을 설명해 줘',
]


def main():
    rag = Rag(Dataset(), Settings())
    results = []
    pages = ['# 실제 JSON 기반 로컬 실행 결과', '',
             'API 미사용. LangGraph 및 JSON 조회를 실행한 결과이며 LLM·임베딩 검색 품질 검증이 아닙니다.', '']
    previous = None
    for question in QUESTIONS:
        state = rag.ask(question)
        results.append({'question': question, 'rows': len(state['rows']), 'plan': state['plan'],
                        'cited_sources': len(cited_sources(state['answer'], state['sources']))})
        pages.extend(['## ' + question, '', state['answer'], ''])
        if state.get('details'):
            pages.extend(['<details><summary>비교·검색 기록 자세히 보기</summary>', '', state['details'], '', '</details>', ''])
        pages.extend(['### 인용 출처', ''])
        pages.extend(f"- [근거 {i}] [{s['title']}]({s['url']})" for i, s in cited_sources(state['answer'] + '\n' + state.get('details', ''), state['sources']))
        pages.append('')
        if previous is None:
            previous = state['plan']
    follow = rag.ask('그럼 둘 중에서 탈삼진 능력은 누가 더 좋아?', previous=previous)
    pages.extend(['## 후속 질문', '', follow['answer']])
    target = ROOT / 'verification'
    target.mkdir(exist_ok=True)
    (target / 'snapshot_examples.md').write_text('\n'.join(pages), encoding='utf-8')
    (target / 'snapshot_summary.json').write_text(dump(results), encoding='utf-8')
    (target / 'audit.json').write_text(dump(rag.dataset.report()), encoding='utf-8')
    (target / 'comparison_offline.json').write_text(dump(rag.ask(QUESTIONS[0])), encoding='utf-8')


if __name__ == '__main__':
    main()
