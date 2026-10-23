"""Reproducible audit, indexing, and chat outside Streamlit."""
import argparse

from kbo_config import ROOT, Settings, chat_model
from kbo_data import Dataset, dump
from kbo_index import Index
from kbo_rag import Rag


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['audit', 'index', 'ask'])
    parser.add_argument('question', nargs='?', default='')
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--output')
    parser.add_argument('--collected', action='store_true', help='.cache/collected_documents.json을 추가 사용')
    args = parser.parse_args()
    data = Dataset(collected_path=ROOT / '.cache' / 'collected_documents.json' if args.collected else None)
    settings = Settings()
    if args.command == 'audit':
        result = data.report()
    elif args.command == 'index':
        result = Index(settings).build(data)
    else:
        result = Rag(data, settings, None if args.offline else chat_model(settings),
                     None if args.offline else Index(settings)).ask(args.question)
    output = dump(result)
    if args.output:
        from pathlib import Path
        path = Path(args.output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(output, encoding='utf-8')
    else:
        print(output)


if __name__ == '__main__':
    main()
