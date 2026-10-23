"""Explicit API smoke: no credentials, headers or raw exceptions in artifacts."""
from kbo_config import ROOT, Settings, chat_model
from kbo_data import dump


def main():
    from langchain_openai import OpenAIEmbeddings
    settings = Settings()
    report = {'model': settings.model, 'embedding_model': settings.embedding_model, 'checks': {}}
    for name, action in {
        'chat': lambda: chat_model(settings).invoke('JSON 객체 {"ok":true}만 반환하세요.').content,
        'embedding': lambda: len(OpenAIEmbeddings(model=settings.embedding_model, api_key=settings.key,
            base_url=settings.base_url, check_embedding_ctx_length=False, request_timeout=30, max_retries=1
            ).embed_query('2026 KBO 야구')),
    }.items():
        if not settings.key:
            report['checks'][name] = {'status': 'not_run', 'reason': 'GMS_KEY/OPENAI_API_KEY 미설정'}
            continue
        try:
            output = action()
            report['checks'][name] = {'status': 'passed', 'output': output}
        except Exception as exc:
            report['checks'][name] = {'status': 'failed', 'error_type': type(exc).__name__}
    path = ROOT / 'verification' / 'api_smoke.json'
    path.parent.mkdir(exist_ok=True)
    path.write_text(dump(report), encoding='utf-8')
    print(dump(report))


if __name__ == '__main__':
    main()
