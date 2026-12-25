import io
import tarfile
import json

import pytest
from fastapi.testclient import TestClient
import main
import store
import repository
import workflow
import model
import runner


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    store.init()


def test_lifespan_cleanup_on_error(monkeypatch):
    import asyncio
    import threading

    stopped = threading.Event()

    def worker(stop):
        if stop.wait(2):
            stopped.set()

    async def run():
        async with main.lifespan(main.app):
            raise RuntimeError('shutdown')

    monkeypatch.setattr(workflow, 'worker', worker)
    with pytest.raises(RuntimeError, match='shutdown'):
        asyncio.run(run())
    assert stopped.is_set()


def test_request_bounds():
    client = TestClient(main.app)
    url = '/api/jobs'
    for invalid in ('-1', 'unknown', '+5'):
        assert client.post(url, content=b'{}', headers={'Content-Length': invalid}).status_code == 400
    data = b'{"demo":true}'.ljust(main.MAX_BODY_BYTES)
    assert client.post(url, content=data + b' ').status_code == 413
    assert client.post(url, content=iter([data, b' '])).status_code == 413
    assert not store.listing()
    assert client.post(url, content=iter([data]), headers={'Content-Type': 'application/json'}).status_code == 200


def test_rpc_validation_and_error_privacy(monkeypatch):
    monkeypatch.setattr(main, 'TOKEN', 'testing')
    client = TestClient(main.app, headers={'Authorization': 'Bearer testing'})
    url = '/a2a/issue2patch'
    req = {'jsonrpc': '2.0', 'id': 4, 'method': 'message/send', 'params': {}}
    assert client.post(url, json={**req, 'jsonrpc': '1.0'}).json()['error']['code'] == -32600
    msg = {'messageId': ' ', 'parts': [{'data': {'demo': True}}]}
    req['params']['message'] = msg
    assert client.post(url, json=req).json()['error']['code'] == -32602
    assert not store.listing()

    def unavailable(*args):
        raise RuntimeError('private diagnostic')

    monkeypatch.setattr(store, 'create', unavailable)
    msg['messageId'] = 'demo-id'
    response = client.post(url, json=req)
    assert response.json()['error']['code'] == -32603
    assert 'private diagnostic' not in response.text


def test_metrics_excludes_demo_and_cancelled(monkeypatch):
    assert main.summary()['p50'] is None
    runs = []
    for status in ['SUCCEEDED', 'FAILED', 'NEEDS_INFO', 'CANCELLED', 'QUEUED']:
        steps = [{'name': 'PATCHING'}, {'name': 'VERIFYING'}] if status in ('SUCCEEDED','FAILED') else []
        steps.append({'name': status, 'at': '2026-01-01T00:00:10+00:00'})
        runs.append(dict(status=status, issue_url='private-url', tokens=50, attempts=1,
                         steps=steps, tests=[], created_at='2026-01-01T00:00:00+00:00'))
    runs[0]['tests'] = [dict(name=name, exit_code=0, passed_digest='a'*64) for name in ('Base · 原有测试','F2P · 1')]
    monkeypatch.setattr(main, 'jobs', lambda: runs + [dict(runs[0], issue_url='')])
    response = TestClient(main.app).get('/api/evals/summary')
    data = response.json()
    assert data['total'] == 3 and data['first'] == 1 and data['tokens'] == 150
    assert data['blocked'] == {'VERIFYING': 1, 'NEEDS_INFO': 1}
    assert data['p50'] == 10 and data['stages']['复现测试转绿'] == 1
    assert 'private-url' not in response.text


def test_model_settings_are_masked_and_persisted(monkeypatch, tmp_path):
    monkeypatch.setattr(model, 'CONFIG_PATH', tmp_path / 'model-config.json')
    for name in ('MODEL', 'KEY', 'BASE', 'DIAG', 'ADAPTER'):
        monkeypatch.setattr(model, name, getattr(model, name))
    from fastapi.testclient import TestClient
    with TestClient(main.app) as c:
        saved = c.put('/api/settings/model', json={'base_url':'https://api.example.com/v1','model':'small-code','api_key':'secret-value-1234','diag_base_url':'','diag_model':'repropatch-lora'})
        assert saved.status_code == 200 and saved.json()['api_key'].endswith('1234')
        assert 'secret-value' not in saved.text
        assert c.get('/api/settings').json()['api_ready'] is True
        reused = c.put('/api/settings/model', json={'base_url':'https://api.example.com/v1','model':'small-code','api_key':'********'})
        assert reused.status_code == 200 and model.KEY == 'secret-value-1234'
        changed = c.put('/api/settings/model', json={'base_url':'https://other.example.com/v1','model':'small-code','api_key':''})
        assert changed.status_code == 422
        bad = c.put('/api/settings/model', json={'base_url':'http://remote.example/v1','model':'x','api_key':'x'})
        assert bad.status_code == 422


def test_model_probe_checks_chat_and_json(monkeypatch):
    from unittest.mock import Mock
    response = Mock()
    response.json.return_value = {'choices': [{'message': {'content': '{"ok":true}'}}]}
    post = Mock(return_value=response)
    monkeypatch.setattr(model.httpx, 'post', post)
    result = model.probe({'base_url':'https://api.example.com/v1','model':'small-code','api_key':'secret-value-1234'})
    assert result['ok'] is True and '未保存' in result['message']
    assert post.call_args.args[0] == 'https://api.example.com/v1/chat/completions'
    assert post.call_args.kwargs['json']['model'] == 'small-code'
    response.json.return_value = {'choices': [{'message': {'content': 'not json'}}]}
    with pytest.raises(RuntimeError, match='JSON'):
        model.probe({'base_url':'https://api.example.com/v1','model':'small-code','api_key':'secret-value-1234'})


def test_demo_sse_and_access(monkeypatch):
    monkeypatch.setattr(main,'TOKEN','testing')
    with TestClient(main.app) as c:
        assert c.post('/api/jobs',json={'issue_url':'https://example.org/x'}).status_code==422
        assert c.post('/api/jobs',json={'demo':True},headers={'Origin':'https://example.org'}).status_code==403
        assert c.post('/a2a/issue2patch',json={}).status_code==401
        assert c.get('/.well-known/agent-card.json').json()['skills'][0]['id']=='issue-repair'
        headers={'Authorization':'Bearer testing'}
        req={'jsonrpc':'2.0','id':7,'method':'message/send','params':{'message':{'messageId':'abc','parts':[{'data':{'demo':True}}]}}}
        uid=c.post('/a2a/issue2patch',json=req,headers=headers).json()['result']['id']
        assert c.post('/a2a/issue2patch',json=req,headers=headers).json()['result']['id']==uid
        events=c.get(f'/api/jobs/{uid}/events').text.strip().split('\n\n')
        assert json.loads(events[-1][6:])['status']=='SUCCEEDED'
        assert 'tinycalc' in c.get(f'/api/jobs/{uid}/patch').text
        assert c.get('/api/evals').json()==[]
        req.update(method='tasks/get',params={'id':uid})
        result=c.post('/a2a/issue2patch',json=req,headers=headers).json()['result']
        assert result['status']['state']=='completed' and result['artifacts']
        retry=c.post(f'/api/jobs/{uid}/retry').json()
        assert retry['id']!=uid
        assert c.post('/api/jobs/'+retry['id']+'/cancel').json()['status']=='CANCELLED'


def test_repo():
    assert repository.parse('https://github.com/foo/bar/issues/1')==('foo/bar','1')
    for url in ['http://github.com/foo/bar/issues/2','https://github.com/../bar/issues/1','https://github.com/foo/bar/issues/1?q']:
        with pytest.raises(ValueError):
            repository.parse(url)
    files={'foo.py':b'def calculate(): return 1','bar.py':b'import foo'}
    assert repository.rank(files,'calculate')[0]=='foo.py'
    buf=io.BytesIO()
    with tarfile.open(fileobj=buf,mode='w:gz') as tar:
        tar.addfile(tarfile.TarInfo('root/../escape'))
    with pytest.raises(ValueError):
        repository.unpack(buf.getvalue())


def test_workflow_mocked_external_services(monkeypatch):
    monkeypatch.setattr(model,'KEY','test')
    monkeypatch.setattr(model,'MODEL','test')
    monkeypatch.setattr(model,'DIAG','http://127.0.0.1:5555')
    monkeypatch.setattr(repository,'snapshot',lambda *args: ('Bad sum','','a'*40,{'calc.py':b'def add(x): return x-1\n'}))
    answers=iter([{'test':'def test_repro(): assert False'}, {'matches':True}, {'changes':{'calc.py':'def add(x): return x\n'}}, {'suspect_files':['invalid.py']}, {'failure_type':'AssertionError','suspect_files':['calc.py'],'evidence':['AssertionError']}, {'changes':{'calc.py':'def add(x): return x+1\n'}}])
    monkeypatch.setattr(model,'ask',lambda *args: next(answers))
    codes=iter([0,1,1,0,0])
    monkeypatch.setattr(runner,'run',lambda *args:(next(codes),'AssertionError\nREPROPATCH_PASSED='+'a'*64))
    client=TestClient(main.app)
    def post(url,headers,json,**kwargs):
        return client.post('/a2a/repro',headers=headers,json=json)
    monkeypatch.setattr(workflow.httpx,'post',post)
    job=store.create('foo/bar','https://github.com/foo/bar/issues/1','')
    workflow.execute(job)
    result=store.get(job['id'])
    assert result['status']=='SUCCEEDED' and result['attempts']==2
    assert result['a2a']['state']=='completed'
    assert result['diagnosis']['source']=='fallback'
    assert len(result['tests'])==5
    assert 'x+1' in result['patch']


def test_missing_or_changed_evidence(monkeypatch):
    uid=store.create('demo/tinycalc','','')['id']
    logs=iter(['REPROPATCH_PASSED='+'a'*64,'REPROPATCH_PASSED='+'b'*64,'skipped'])
    monkeypatch.setattr(runner,'run',lambda *args:(0,next(logs)))
    workflow.run_test(uid,{},None,'base')
    with pytest.raises(RuntimeError,match='集合不一致'):
        workflow.run_test(uid,{},None,'p2p')
    with pytest.raises(RuntimeError,match='缺少有效'):
        workflow.run_test(uid,{},'test','f2p')


def test_model_redaction_preserves_json_and_usage(monkeypatch):
    from unittest.mock import Mock
    uid = store.create('fixture/calc', '', '')['id']
    response = Mock()
    response.json.return_value = {'choices': [{'message': {'content': '{"ok":true}'}}], 'usage': {'total_tokens': 42}}
    post = Mock(return_value=response)
    monkeypatch.setattr(model.httpx, 'post', post)
    payload = {'files': {'calc.py': 'password = "private-value"\nreturn 1'}, 'log': ['token: temporary-value']}
    assert model.ask(uid, 'test', payload) == {'ok': True}
    content = post.call_args.kwargs['json']['messages'][-1]['content']
    assert 'private-value' not in content and 'temporary-value' not in content
    assert json.loads(content)['files']['calc.py'].endswith('return 1')
    assert store.get(uid)['tokens'] == 42


def test_restart_and_cancellation():
    uid=store.create('demo/tinycalc','','')['id']
    store.update(uid,'INDEXING')
    store.init()
    assert store.get(uid)['status']=='FAILED'
    with pytest.raises(store.Stopped):
        store.update(uid,'SUCCEEDED')
