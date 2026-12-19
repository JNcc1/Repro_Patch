import json
import os
import secrets
import threading
import uuid

import httpx

import demo
import model
import repository
import runner
import store

PORT = int(os.getenv('REPRO_PORT','8000'))
ORIGIN = f'http://127.0.0.1:{PORT}'
INTERNAL = secrets.token_urlsafe(32)
contexts = {}


def sources(files, paths):
    remaining = 16000
    result = {}
    for path in paths:
        if path not in files or path in result or len(files[path]) > remaining:
            continue
        result[path] = files[path].decode('utf8','replace')
        remaining -= len(files[path])
    return result


def run_test(uid,files,repro,name):
    job=store.update(uid)
    code,log=runner.run(files,repro,90)
    log, marker, digest = log.rstrip().rpartition('REPROPATCH_PASSED=')
    if not marker:
        log, digest = digest, ''
    log=model.redact(log[-5000:])
    store.update(uid,tests=job['tests']+[dict(name=name,exit_code=code,log=log,passed_digest=digest)])
    if code in (0,1) and (not marker or len(digest)!=64):
        raise RuntimeError(f'{name} 缺少有效的用例执行证据，请检查镜像版本和日志')
    if code==0 and repro is None and job['tests'] and digest!=job['tests'][0]['passed_digest']:
        raise RuntimeError('补丁前后通过的原有测试集合不一致，无法确认回归结果')
    if code not in (0,1):
        raise RuntimeError(f'{name} 未正常完成，pytest 退出码 {code}，请查看日志或检查依赖')
    return code,log


def reproduce(uid):
    files,issue,paths = contexts.pop(uid)
    result=model.ask(uid,'Write a minimal standalone pytest function test_repro for the described behavior. Import existing code. No fixtures, external resources or mocks. Return {"test":"full Python source"}.',dict(issue=issue,files=sources(files,paths)))
    test=result.get('test')
    if not isinstance(test,str) or 'def test_repro(' not in test or len(test)>6000:
        raise ValueError('未生成可运行的复现测试')
    code,log=run_test(uid,files,test,'Base · 复现')
    match=False
    if code==1:
        verdict=model.ask(uid,'Check if this test failure matches the reported bug rather than an environment or generated test error. Return {"matches":true/false}.',dict(issue=issue,test=test,log=log),150)
        match=verdict.get('matches') is True
    return {'test':test,'log':log,'exit_code':code,'matches':match}


def delegate(uid,files,issue,paths):
    task_id=uuid.uuid4().hex
    contexts[uid]=(files,issue,paths)
    message={'kind':'message','role':'user','messageId':task_id,'parts':[{'kind':'data','data':{'job_id':uid}}]}
    try:
        response=httpx.post(ORIGIN+'/a2a/repro',headers={'Authorization':'Bearer '+INTERNAL},json={'jsonrpc':'2.0','id':1,'method':'message/send','params':{'message':message}},timeout=260,trust_env=False)
        body=response.raise_for_status().json()
        if 'error' in body:
            raise RuntimeError(body['error']['message'])
        task=body['result']
        evidence=task['artifacts'][0]['parts'][0]['data']
        store.update(uid,a2a={'skill':'reproduce-issue','task_id':task['id'],'state':task['status']['state']},repro=evidence['test'])
        return evidence
    finally:
        contexts.pop(uid,None)


def execute(job):
    uid=job['id']
    if not job['issue_url']:
        return demo.replay(uid)
    if not model.KEY or not model.MODEL:
        raise ValueError('请配置 LLM_API_KEY 和 LLM_MODEL 后重启服务')
    store.update(uid,'SNAPSHOT','读取公开 Issue 与固定提交')
    repo,number=repository.parse(job['issue_url'])
    title,body,sha,files=repository.snapshot(repo,number,job['commit'])
    issue=title+'\n'+body
    store.update(uid,'INDEXING','AST 符号与 FTS5 检索',title=title,commit=sha)
    paths=repository.rank(files,issue)
    if not paths:
        raise ValueError('无可索引的 Python 源码')
    store.update(uid,'REPRODUCING','先验证原有测试，再通过 A2A 委派复现',candidates=paths)
    if run_test(uid,files,None,'Base · 原有测试')[0]:
        raise RuntimeError('原有测试基线未通过，无法进行可靠回归验证')
    evidence=delegate(uid,files,issue,paths)
    if not evidence['matches']:
        store.update(uid,'NEEDS_INFO','未复现对应错误',error='请核对提交版本或补充 Issue 中的复现步骤')
        return
    log=evidence['log']
    diagnosis={}
    previous=''
    for attempt in (1,2):
        store.update(uid,'PATCHING',f'生成第 {attempt} 版补丁',attempts=attempt)
        context=sources(files,diagnosis.get('suspect_files',[])+paths)
        payload=dict(issue=issue,files=context,repro=evidence['test'],failure=log,diagnosis=diagnosis,previous=previous[:3500])
        answer=model.ask(uid,'Fix the underlying issue in existing source files only. Return {"changes":{"path.py":"complete replacement file content"}} against the original snapshot. No tests, config, test-specific behavior or unrelated changes.',payload,4000)
        changes=answer.get('changes')
        if not isinstance(changes,dict) or not changes or not all(path in context and isinstance(content,str) for path,content in changes.items()):
            raise ValueError('模型未返回合法的源码改动')
        patched,previous=runner.apply(files,changes)
        store.update(uid,'VERIFYING','从干净快照复核复现测试与回归测试',patch=previous)
        code,log=run_test(uid,patched,evidence['test'],f'F2P · {attempt}')
        if not code:
            code,log=run_test(uid,patched,None,f'P2P · {attempt}')
        if not code:
            report=f'{repo}@{sha}\n原有测试基线通过。复现测试在修复前失败、修复后通过；原有测试重新运行通过。\n尝试次数：{attempt}\n改动文件：'+', '.join(changes)+'\n测试通过不代表修复完全正确，请人工审查差异。'
            store.update(uid,'SUCCEEDED','验证通过',report=report)
            return
        if attempt==1:
            store.update(uid,'DIAGNOSING','分析失败日志与候选文件')
            diagnosis=model.diagnose(uid,issue,log,paths,list(changes))
            store.update(uid,diagnosis=diagnosis)
    raise RuntimeError('两轮补丁均未通过验证')


def describe(exc):
    if isinstance(exc,httpx.HTTPStatusError):
        return f'上游服务 {exc.request.url.host} 返回 HTTP {exc.response.status_code}'
    if isinstance(exc,httpx.HTTPError):
        return '网络访问失败：'+type(exc).__name__
    if isinstance(exc,(RuntimeError,ValueError)):
        return model.redact(str(exc))[:500]
    return '执行异常：'+type(exc).__name__


def archive(job):
    folder=store.DATA/'artifacts'/job['id']
    folder.mkdir(parents=True,exist_ok=True)
    for key,name in [('patch','changes.patch'),('report','report.txt'),('repro','repro_test.py.txt')]:
        if job.get(key):
            (folder/name).write_text(job[key],encoding='utf8',newline='\n')
    (folder/'tests.json').write_text(json.dumps(job['tests'],ensure_ascii=False),encoding='utf8')


def worker(stop: threading.Event):
    while not stop.is_set():
        jobs=store.listing(True)
        if not jobs:
            store.wake.wait(2)
            store.wake.clear()
            continue
        job=jobs[0]
        try:
            execute(job)
        except Exception as exc:
            try:
                store.update(job['id'],'FAILED','任务停止',error=describe(exc))
            except store.Stopped:
                pass
        try:
            archive(store.get(job['id']))
        except OSError:
            import logging
            logging.exception('产物导出失败，记录仍保留在 SQLite')
