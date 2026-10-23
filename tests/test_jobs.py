from threading import Event

import kbo_jobs


def test_inflight_answer_uses_submitted_selection_and_context(monkeypatch):
    started, release = Event(), Event()
    selected = ['76715']
    previous = {'player_ids': ['76715'], 'conditions': [{'metric': 'era', 'value': 3}]}

    def delayed_answer(data, online, question, submitted_selected, submitted_previous, progress):
        started.set()
        assert release.wait(10)
        return submitted_selected, submitted_previous

    monkeypatch.setattr(kbo_jobs, 'generate_answer', delayed_answer)
    job = kbo_jobs.start_answer(None, False, '후속 질문', selected, previous)
    try:
        assert started.wait(3)
        selected.append('68743')
        previous['conditions'][0]['value'] = 5
        release.set()
        submitted_selected, submitted_previous = job.future.result(timeout=10)
        assert submitted_selected == ['76715']
        assert submitted_previous['conditions'][0]['value'] == 3
    finally:
        release.set()


def test_sample_filters_and_resolved_identity_are_snapshotted(monkeypatch):
    started, release = Event(), Event()
    options = {'minimums': {'min_innings': 50, 'min_pa': 200}, 'resolved': {'이주형': '50167'}}

    def delayed(*args):
        started.set()
        assert release.wait(10)
        return args[-1]

    monkeypatch.setattr(kbo_jobs, 'generate_answer', delayed)
    job = kbo_jobs.start_answer(None, False, '원래 질문', [], {}, options)
    try:
        assert started.wait(3)
        options['minimums']['min_innings'] = 100
        options['resolved']['이주형'] = '52901'
        release.set()
        submitted = job.future.result(timeout=10)
        assert submitted['minimums']['min_innings'] == 50
        assert submitted['resolved']['이주형'] == '50167'
        assert job.request['question'] == '원래 질문'
    finally:
        release.set()
