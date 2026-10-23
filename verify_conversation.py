"""Small live acceptance run using the existing index; never logs credentials or raw API errors."""
import argparse
import json
import time

from kbo_config import ROOT, Settings, chat_model
from kbo_data import Dataset, dump
from kbo_index import Index
from kbo_rag import Rag, cited_sources


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--question', action='append', help='지정한 질문만 검증하고 기존 결과를 갱신')
    args = parser.parse_args()
    settings = Settings()
    rag = Rag(Dataset(), settings, model=chat_model(settings), index=Index(settings))
    questions = [
        '2026년 KBO ABS 규칙을 설명해 줘',
        '류현진의 키와 몸무게는?',
        '류현진과 문동주 중에서 누가 더 2026년 시즌에 뛰어나?',
        '한화 이글스에서 ERA가 3.00 미만인 투수를 알려줘',
        '류현진의 2026년 연봉은 얼마야?',
    ]
    path = ROOT / 'verification' / 'conversation_live.json'
    results = json.loads(path.read_text(encoding='utf-8')) if args.question and path.exists() else []
    questions = args.question or questions
    for question in questions:
        started = time.monotonic()
        try:
            result = rag.ask(question)
            item = {'question': question, 'answer': result['answer'], 'details': result.get('details', ''),
                    'mode': result.get('generation_mode'), 'plan': result['plan'],
                    'used_sources': [{'number': n, 'title': s['title'], 'url': s['url']}
                                     for n, s in cited_sources(result['answer'] + '\n' + result.get('details', ''), result['sources'])],
                    'seconds': round(time.monotonic() - started, 2)}
        except Exception as exc:
            item = {'question': question, 'error_type': type(exc).__name__, 'seconds': round(time.monotonic() - started, 2)}
            if hasattr(exc, 'errors'):
                item['validation_fields'] = [{'location': list(error['loc']), 'type': error['type']}
                                             for error in exc.errors()]
        results = [old for old in results if old['question'] != question] + [item]
        print(dump({k: item[k] for k in ('question', 'mode', 'error_type', 'seconds') if k in item}), flush=True)
        path.write_text(dump(results), encoding='utf-8')


if __name__ == '__main__':
    main()
