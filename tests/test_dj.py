import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from downtify.auth import dj
from downtify.playlists import manual
from downtify.services import batches


def test_history_is_optional_and_only_uses_requester():
    class History:
        @staticmethod
        def summary(uid, limit):
            assert uid == 2
            return dict(top_tracks=[{'title': 'Top'}], hours=['private'])

    cmd = dj.Mix(action='mix', tracks=['Local'], taste=['liked'])
    text = dj.prompt(cmd, History(), 2)
    assert 'Top' in text
    assert 'private' not in text
    assert 'liked' in text
    cmd.personal = False
    text = dj.prompt(cmd, History(), 7)
    assert 'Top' not in text
    assert 'liked' not in text
    assert 'Local' in text


def test_choice_validation_and_source_limits():
    with pytest.raises(ValueError, match='question'):
        dj.validate(
            dj.Mix(action='ask'),
            dict(question='Mood?', options=['a', 'a', 'b']),
        )
    cmd = dj.Mix(action='mix', tracks=['Track ' + str(i) for i in range(130)])
    new = dict(index=-1, title='Title', artist='Artist')
    result = dict(
        title='../Friday',
        target=100,
        note='Mix',
        songs=[new, dict(index=1), dict(index=1), dict(index=2222)],
    )
    assert dj.validate(cmd, result)['songs'] == [dict(index=1)]
    cmd.source = 'downloads'
    assert dj.validate(cmd, result)['songs'] == [new, dict(index=1)]
    assert dj.validate(cmd, result)['title'] == 'Friday'
    result['songs'] = [dict(index=i) for i in range(130)]
    assert len(dj.validate(cmd, result)['songs']) == 100


def test_device_link_and_isolation(tmp_path, monkeypatch):
    monkeypatch.setenv('SIMPLY_DJ_HOME', str(tmp_path))
    monkeypatch.setattr(dj.shutil, 'which', lambda _: 'test')
    jobs = dj.Jobs()
    a = SimpleNamespace(user_id=1, device_id='one', kind='device')
    b = SimpleNamespace(user_id=2, device_id='one', kind='device')
    c = SimpleNamespace(user_id=1, device_id='two', kind='device')

    class Client:
        async def login(self, state):
            state.update(code='EXAMPLE')
            await asyncio.sleep(0)
            return await self.account()

        @staticmethod
        async def account():
            return 'example@example.test'

        @staticmethod
        async def generate(prompt, schema, cwd):
            if schema is dj.CHAT:
                assert 'Late nights' in prompt
                return dict(
                    kind='answer',
                    message='Try this.',
                    options=[],
                    songs=[dict(index=0)],
                )
            assert schema is dj.PLAYLIST
            return dict(
                title='Test', note='Mix', songs=[dict(index=0)], target=1
            )

    @asynccontextmanager
    async def worker(saved):
        yield Client(), ''
        saved.write_text('fixture')

    monkeypatch.setattr(dj, 'worker', worker)

    async def run():
        status = dj.Mix(action='status')
        mix = dj.Mix(
            action='mix', messages=['One song'], tracks=['Artist — Title']
        )
        with pytest.raises(HTTPException):
            await jobs.request(a, mix, None)
        chat = dj.Mix(
            action='chat',
            turns=[dict(role='listener', text='Late nights')],
            tracks=['Song'],
        )
        with pytest.raises(HTTPException):
            await jobs.request(a, chat, None)
        state = await jobs.request(a, dj.Mix(action='connect'), None)
        assert state['busy']
        await asyncio.sleep(0)
        assert state['code'] == 'EXAMPLE'
        retry = await jobs.request(a, dj.Mix(action='connect'), None)
        assert retry is state
        assert len(jobs.tasks) == 1
        assert await jobs.request(b, status, None) == {}
        assert await jobs.request(c, status, None) == {}
        await asyncio.gather(*jobs.tasks.values())
        assert state['connected']
        assert 'code' not in state
        assert await jobs.request(c, status, None) == {'connected': True}
        assert await jobs.request(b, status, None) == {}
        with pytest.raises(HTTPException):
            await jobs.request(b, mix, None)
        result = await jobs.request(a, mix, None)
        await asyncio.gather(*jobs.tasks.values())
        assert result['songs'] == [dict(index=0)]
        result = await jobs.request(a, chat, None)
        await asyncio.gather(*jobs.tasks.values())
        assert result['message'] == 'Try this.'
        retry = await jobs.request(a, dj.Mix(action='connect'), None)
        assert retry == dict(connected=True, email='example@example.test')
        assert not jobs.tasks
        assert result['songs'] == [dict(index=0)]
        assert await jobs.request(b, status, None) == {}
        assert await jobs.request(c, status, None) == {'connected': True}
        await jobs.request(c, dj.Mix(action='disconnect'), None)
        assert await jobs.request(a, status, None) == {}
        assert not list(tmp_path.iterdir())

    asyncio.run(run())


def test_abandoned_login_and_server_capacity(tmp_path, monkeypatch):
    monkeypatch.setenv('SIMPLY_DJ_HOME', str(tmp_path))
    monkeypatch.setattr(dj.shutil, 'which', lambda _: 'test')
    jobs = dj.Jobs()
    phones = [
        SimpleNamespace(user_id=i + 1, device_id=str(i), kind='device')
        for i in range(6)
    ]
    connect = dj.Mix(action='connect')
    status = dj.Mix(action='status')

    @asynccontextmanager
    async def worker(saved):
        await asyncio.Event().wait()
        yield None, ''

    monkeypatch.setattr(dj, 'worker', worker)

    async def run():
        await jobs.request(phones[0], connect, None)
        # An interrupted request can be cancelled before run() ever starts.
        task = next(iter(jobs.tasks.values()))
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert not jobs.tasks
        assert await jobs.request(phones[0], status, None) == {}
        for phone in phones[:5]:
            await jobs.request(phone, connect, None)
        with pytest.raises(HTTPException) as exc:
            await jobs.request(phones[5], connect, None)
        assert exc.value.status_code == 429
        assert exc.value.headers['Retry-After'] == '5'
        assert (await jobs.request(phones[0], connect, None))['busy']
        for phone in phones[:5]:
            await jobs.request(phone, dj.Mix(action='cancel'), None)
        assert not jobs.tasks
        assert not jobs.states
        assert not list(tmp_path.iterdir())

    asyncio.run(run())


def test_only_append_successful_downloads_in_order_to_own_playlist(
    monkeypatch,
):

    seen = []
    monkeypatch.setattr(
        batches.state,
        'manual_playlist_owners',
        SimpleNamespace(owner=lambda _: 4),
    )
    monkeypatch.setattr(batches.app_state, 'library_context', lambda: None)
    monkeypatch.setattr(
        manual, 'edit_manual_playlist', lambda ctx, name, add: seen.extend(add)
    )
    results = {2: 'b.flac', 0: 'a.flac', 1: None}
    assert not batches._append_downloads('Test', 5, results)
    assert batches._append_downloads('Test', 4, results)
    assert seen == ['a.flac', 'b.flac']


def test_chat_cards_choices_and_draft():
    cmd = dj.Mix(
        action='chat',
        tracks=[str(i) for i in range(20)],
        turns=[dict(role='listener', text='Why?', songs=['My reference'])],
        personal=False,
        taste=['Private'],
        title='Night',
        draft=['Artist — Track'],
    )
    prompt = dj.prompt(cmd, object(), 3)
    assert 'My reference' in prompt
    assert 'Artist — Track' in prompt
    assert 'Private' not in prompt
    result = dict(
        kind='answer',
        message='Try this.',
        options=['One', 'Two', 'Two', '  ', 'Three', 'Four'],
        songs=[
            dict(index=-1, title='External', artist='Artist'),
            dict(index=99),
        ]
        + [dict(index=i) for i in range(9)],
    )
    answer = dj.validate(cmd, result)
    assert answer['options'] == ['One', 'Two', 'Three']
    assert answer['songs'] == [dict(index=i) for i in range(6)]
    assert not answer['title']
    assert answer['target'] == 0
    result.update(kind='mix', title='Night', target=9, options=[])
    assert dj.validate(cmd, result) == dict(kind='source')
    cmd.sourceChosen = True
    assert len(dj.validate(cmd, result)['songs']) == 9
    result.update(songs=[])
    assert dj.validate(cmd, result)['kind'] == 'answer'


def test_chat_limits_and_free_text():
    cmd = dj.Mix(action='chat')
    answer = dj.validate(
        cmd, dict(kind='answer', message='Fine', options=[], songs=[])
    )
    assert answer['message'] == 'Fine'
    assert not answer['options']
    assert not answer['songs']
    with pytest.raises(ValueError, match='songs'):
        dj.Mix(
            action='chat',
            turns=[dict(role='listener', text='', songs=['a'] * 7)],
        )
    with pytest.raises(ValueError, match='empty reply'):
        dj.validate(cmd, dict(kind='answer', message='', options=[], songs=[]))


def test_conflicting_old_logins_need_confirmation(tmp_path, monkeypatch):
    monkeypatch.setenv('SIMPLY_DJ_HOME', str(tmp_path))
    store = SimpleNamespace(list_devices=lambda uid: [{'id': 'a'}, {'id': 'b'}])
    for device in ('a', 'b'):
        (tmp_path / dj.identity(1, device)).write_text('fixture')
    other = tmp_path / dj.identity(2, 'b')
    other.write_text('other')
    dj.migrate(store, 1)
    assert not dj.account_file(1).exists()
    assert list(tmp_path.iterdir()) == [other]
