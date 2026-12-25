import asyncio
import hmac
import json
import os
import subprocess
import threading
from contextlib import asynccontextmanager
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, HTTPException, Request, Header
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

import model
import repository
import runner
import store
import workflow


@asynccontextmanager
async def lifespan(app):
    store.init()
    stop=threading.Event()
    thread=threading.Thread(target=workflow.worker,args=(stop,),daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        store.wake.set()
        await asyncio.to_thread(thread.join, 1)


MAX_BODY_BYTES = 64 * 1024


class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        remaining = MAX_BODY_BYTES

        async def limited_receive():
            nonlocal remaining
            message = await receive()
            if message['type'] == 'http.request':
                remaining -= len(message.get('body', b''))
                if remaining < 0:
                    raise HTTPException(413, 'Request too large')
            return message

        await self.app(scope, limited_receive, send)


app=FastAPI(title='ReproPatch', lifespan=lifespan)
app.add_middleware(BodyLimit)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','localhost','testserver'])
DIST=store.ROOT/'web'/'dist'
TOKEN=os.getenv('A2A_TOKEN','')


@app.middleware('http')
async def local_only(request:Request,call_next):
    origin=request.headers.get('origin')
    if origin and origin not in {workflow.ORIGIN,workflow.ORIGIN.replace('127.0.0.1','localhost'),'http://localhost:5173','http://127.0.0.1:5173'}:
        return PlainTextResponse('Invalid origin',403)
    lengths = request.headers.getlist('content-length')
    length = lengths[0] if lengths else '0'
    if len(lengths) > 1 or not length.isascii() or not length.isdecimal():
        return PlainTextResponse('Invalid content length', 400)
    length = length.lstrip('0') or '0'
    if len(length) > len(str(MAX_BODY_BYTES)) or int(length) > MAX_BODY_BYTES:
        return PlainTextResponse('Request too large',413)
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Cache-Control']='no-store'
    return response


class ModelConfig(BaseModel):
    base_url: str = Field(default='https://api.openai.com/v1', max_length=300)
    model: str = Field(default='', max_length=160)
    api_key: str = Field(default='', max_length=500)
    diag_base_url: str = Field(default='', max_length=300)
    diag_model: str = Field(default='repropatch-lora', max_length=160)


class Submission(BaseModel):
    issue_url:str=Field(default='',max_length=500)
    commit:str|None=Field(default='',pattern='^(?:[0-9a-fA-F]{7,40})?$')
    demo:bool=False


@app.post('/api/jobs')
def submit(body:Submission,idempotency_key:str|None=Header(None,max_length=120)):
    if body.demo:
        return store.create('demo/tinycalc','','',idempotency_key)
    url=body.issue_url.strip()
    try:
        repo,_=repository.parse(url)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc
    return store.create(repo,url,body.commit or '',idempotency_key)


@app.get('/api/jobs')
def jobs():
    return store.listing()


@app.get('/api/jobs/{uid}')
def detail(uid:str):
    job=store.get(uid)
    if not job:
        raise HTTPException(404,'任务不存在')
    return job


@app.post('/api/jobs/{uid}/cancel')
def cancel(uid:str):
    detail(uid)
    try:
        return store.update(uid,'CANCELLED','已取消，当前隔离步骤结束后释放资源')
    except store.Stopped:
        return detail(uid)


@app.post('/api/jobs/{uid}/retry')
def retry(uid:str):
    job=detail(uid)
    if job['status'] not in store.END:
        raise HTTPException(409,'任务尚未结束')
    return store.create(job['repo'],job['issue_url'],job['commit'])


@app.get('/api/jobs/{uid}/patch')
def patch(uid:str):
    job=detail(uid)
    if not job['patch']:
        raise HTTPException(404,'暂无补丁')
    return PlainTextResponse(job['patch'],headers={'Content-Disposition':f'attachment; filename="{job["id"]}.patch"'})


@app.get('/api/jobs/{uid}/report')
def report(uid:str):
    job=detail(uid)
    return PlainTextResponse(job['report'] or job['error'])


async def stream(uid,rpc=None):
    last=None
    while True:
        job=await asyncio.to_thread(detail,uid)
        if job!=last:
            value=job
            if rpc is not None:
                result=as_task(job) if last is None else {'kind':'status-update','taskId':uid,'contextId':uid,'status':as_task(job)['status'],'final':job['status'] in store.END}
                if last and job['status']=='SUCCEEDED':
                    for artifact in as_task(job)['artifacts']:
                        event={'kind':'artifact-update','taskId':uid,'contextId':uid,'artifact':artifact,'lastChunk':True}
                        yield 'data: '+json.dumps({**rpc,'result':event})+'\n\n'
                value={**rpc,'result':result}
            yield 'data: '+json.dumps(value,ensure_ascii=False)+'\n\n'
            last=job
        if job['status'] in store.END:
            break
        await asyncio.sleep(0.4)


@app.get('/api/jobs/{uid}/events')
def events(uid:str):
    detail(uid)
    return StreamingResponse(stream(uid),media_type='text/event-stream')


@app.get('/api/settings')
def settings():
    try:
        ready=subprocess.run(['docker','image','inspect',runner.IMAGE],capture_output=True,timeout=4).returncode==0
    except (OSError,subprocess.TimeoutExpired):
        ready=False
    return dict(**model.public_config(), docker=ready, diagnosis=model.ADAPTER if model.DIAG else '主模型回退', max_steps=10, max_attempts=2, timeout=90)


@app.put('/api/settings/model')
def update_model_config(body: ModelConfig):
    try:
        return model.configure(body.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post('/api/settings/model/test')
def test_model_config(body: ModelConfig):
    try:
        return model.probe(body.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc


@app.get('/api/evals/summary')
def summary():
    from collections import Counter
    from statistics import median
    from datetime import datetime

    recent = jobs()
    stages = {'原有测试通过': 0, '问题已复现': 0, '进入补丁验证': 0, '复现测试转绿': 0, '回归验证通过': 0}
    blocked = Counter()
    durations = []
    total = tokens = first = 0
    for job in recent:
        if not job['issue_url'] or job['status'] not in {'SUCCEEDED', 'FAILED', 'NEEDS_INFO'}:
            continue
        total += 1
        tokens += job['tokens']
        steps = job['steps']
        names = {step['name'] for step in steps}
        if steps and steps[-1]['name'] == job['status']:
            try:
                seconds = (datetime.fromisoformat(steps[-1]['at']) - datetime.fromisoformat(job['created_at'])).total_seconds()
            except (KeyError, TypeError, ValueError):
                seconds = -1
            if seconds >= 0:
                durations.append(seconds)
        passed = {t['name'] for t in job['tests'] if t['exit_code'] == 0 and t.get('passed_digest')}
        stages['原有测试通过'] += 'Base · 原有测试' in passed
        stages['问题已复现'] += 'PATCHING' in names
        stages['进入补丁验证'] += 'VERIFYING' in names
        stages['复现测试转绿'] += any(n.startswith('F2P · ') for n in passed)
        if job['status'] == 'SUCCEEDED':
            stages['回归验证通过'] += 1
            first += job['attempts'] == 1
        elif job['status'] == 'NEEDS_INFO':
            blocked['NEEDS_INFO'] += 1
        else:
            phase = next((s['name'] for s in reversed(steps) if s['name'] not in store.END), 'PRECHECK')
            blocked[phase] += 1
    return dict(window=len(recent), total=total, tokens=tokens, first=first, stages=stages,
                blocked=blocked, timed=len(durations), p50=round(median(durations), 1) if durations else None)


@app.get('/api/evals')
def evals():
    return [dict(id=j['id'],repo=j['repo'],status=j['status'],tokens=j['tokens'],attempts=j['attempts']) for j in jobs() if j['issue_url'] and j['status'] in store.END]


@app.get('/api/agents')
def agents():
    return [dict(name='ReproPatch',skill='issue-repair',url=workflow.ORIGIN+'/a2a/issue2patch'),dict(name='Repro Agent',skill='reproduce-issue',url=workflow.ORIGIN+'/a2a/repro')]


@app.get('/.well-known/agent-card.json')
@app.get('/a2a/{agent}/.well-known/agent-card.json')
def card(agent:str='issue2patch'):
    if agent not in ('issue2patch','repro'):
        raise HTTPException(404)
    a=agents()[int(agent=='repro')]
    return dict(name=a['name'],url=a['url'],description=a['skill'],version='0.1.0',protocolVersion='0.3.0',preferredTransport='JSONRPC',capabilities={'streaming':agent=='issue2patch'},defaultInputModes=['application/json'],defaultOutputModes=['application/json'],securitySchemes={'bearer':{'type':'http','scheme':'bearer'}},security=[{'bearer':[]}],skills=[dict(id=a['skill'],name=a['skill'],description=a['skill'],tags=['python','pytest'])])


def artifact(uid,data):
    return dict(artifactId=uid,parts=[{'kind':'data','data':data}])


def as_task(job):
    uid=job['id']
    state={'QUEUED':'submitted','NEEDS_INFO':'input-required','SUCCEEDED':'completed','CANCELLED':'canceled','FAILED':'failed'}.get(job['status'],'working')
    task=dict(kind='task',id=uid,contextId=uid,status=dict(state=state,timestamp=store.now()))
    if state=='completed':
        task['artifacts']=[artifact(uid,{k:job.get(k,'') for k in ['patch','report','repro']})]
    if job['error']:
        task['status']['message']=dict(kind='message',role='agent',messageId=uuid4().hex,parts=[dict(kind='text',text=job['error'])])
    return task


@app.post('/a2a/{agent}')
def rpc(agent:str,body:dict,authorization:str=Header('')):
    expected={'issue2patch':TOKEN,'repro':workflow.INTERNAL}.get(agent)
    if not expected or not hmac.compare_digest(authorization.encode(),('Bearer '+expected).encode()):
        raise HTTPException(401,'A2A 未启用或凭据无效')
    request_id = body.get('id')
    method = body.get('method')
    valid_id = request_id is None or type(request_id) in (str, int)
    envelope = {'id': request_id if valid_id else None, 'jsonrpc': '2.0'}

    def error(code, message):
        return {**envelope, 'error': {'code': code, 'message': message}}

    if body.get('jsonrpc') != '2.0' or not valid_id or not isinstance(method, str):
        return error(-32600, 'Invalid request')
    params = body.get('params')
    task_method = agent == 'issue2patch' and method in ('tasks/get', 'tasks/cancel')
    if not task_method and method not in ('message/send', 'message/stream'):
        return error(-32601, 'Unsupported method')
    try:
        if task_method:
            uid = rpc_id(params['id'])
        else:
            msg = params['message']
            uid = rpc_id(msg['messageId'])
            data = msg['parts'][0]['data']
            if agent == 'repro':
                job_id = rpc_id(data['job_id'])
            else:
                submission = Submission(**data)
    except (KeyError, IndexError, TypeError, ValueError):
        return error(-32602, 'Invalid params')

    try:
        if task_method:
            result = as_task((detail if method == 'tasks/get' else cancel)(uid))
        elif agent == 'repro':
            evidence = workflow.reproduce(job_id)
            result = dict(kind='task', id=uid, contextId=uid,
                          status={'state': 'completed' if evidence['matches'] else 'input-required'},
                          artifacts=[artifact(uid, evidence)])
        else:
            job = submit(submission, 'a2a:' + uid)
            if method == 'message/stream':
                return StreamingResponse(stream(job['id'], envelope), media_type='text/event-stream')
            result = as_task(job)
        return {**envelope, 'result': result}
    except HTTPException as exc:
        if exc.status_code == 404:
            return error(-32001, 'Task not found')
        if exc.status_code == 422:
            return error(-32602, 'Invalid params')
        return error(-32603, 'Internal error')
    except Exception:
        return error(-32603, 'Internal error')


def rpc_id(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 116:
        raise ValueError('Invalid identifier')
    return value


if (DIST/'assets').is_dir():
    app.mount('/assets',StaticFiles(directory=DIST/'assets'))


@app.get('/{path:path}',include_in_schema=False)
def frontend(path:str):
    if path.startswith(('api/','a2a/')):
        raise HTTPException(404)
    if not (DIST/'index.html').is_file():
        return PlainTextResponse('请先执行 npm --prefix web ci 和 npm --prefix web run build',503)
    return FileResponse(DIST/'index.html')


if __name__=='__main__':
    uvicorn.run(app,host='127.0.0.1',port=workflow.PORT)
