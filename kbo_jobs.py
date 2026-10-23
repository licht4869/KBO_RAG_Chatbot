"""Run answers outside Streamlit reruns; each session owns its pending Future."""
from concurrent.futures import Future, ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass, field
from functools import lru_cache
from threading import Lock

from kbo_config import Settings, chat_model
from kbo_index import Index
from kbo_rag import Rag


class SearchIndexNotReady(Exception):
    """The user must prepare the search index before asking online questions."""


@lru_cache(maxsize=2)
def resources(online):
    # No Streamlit API here: resource initialization also runs in the worker.
    settings = Settings()
    return settings, chat_model(settings) if online else None, Index(settings) if online else None


@lru_cache(maxsize=1)
def _executor():
    return ThreadPoolExecutor(max_workers=4, thread_name_prefix='kbo-answer')


class AnswerProgress:
    """Only public workflow status is shared with the UI, never model reasoning."""
    def __init__(self):
        self._lock = Lock()
        self._message = '답변 순서를 기다리고 있습니다.'

    def update(self, message):
        with self._lock:
            self._message = message

    @property
    def message(self):
        with self._lock:
            return self._message


def generate_answer(data, online, question, selected, previous, progress=None, options=None):
    if progress:
        progress.update('답변에 필요한 자료를 준비하고 있습니다.')
    settings, model, index = resources(online)
    if index and not index.players.get(limit=1)['ids']:
        raise SearchIndexNotReady()
    return Rag(data, settings, model, index,
               progress=progress.update if progress else None).ask(question, selected, previous, **(options or {}))


@dataclass(frozen=True)
class AnswerJob:
    future: Future
    selection_signature: tuple[str, ...]
    progress: AnswerProgress = field(default_factory=AnswerProgress)
    request: dict = field(default_factory=dict)


def start_answer(data, online, question, selected, previous, options=None):
    # Snapshot mutable input so sidebar changes cannot alter an in-flight query.
    progress = AnswerProgress()
    request = deepcopy({'online': online, 'question': question, 'selected': list(selected),
                        'previous': previous, 'options': options or {}})
    request['data'] = data
    args = (data, online, question, request['selected'], request['previous'], progress)
    future = _executor().submit(generate_answer, *args, request['options']) if options else _executor().submit(generate_answer, *args)
    return AnswerJob(future, tuple(sorted(selected)), progress, request)
