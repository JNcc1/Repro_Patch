import {useEffect, useState} from 'react'
import {demo, formatTime, jobPath, labels, message, ongoing, request, type Job} from './api'
import {Badge, Empty, Icon} from './ui'

const tabs = ['时间线', '复现测试', '补丁 Diff', '测试', '诊断', 'A2A', '报告'] as const

function Artifact({text, diff = false}: {text: string; diff?: boolean}) {
  const [copied, setCopied] = useState('复制')
  async function copy() {
    try { await navigator.clipboard.writeText(text); setCopied('已复制') }
    catch { setCopied('请手动复制') }
    setTimeout(() => setCopied('复制'), 2000)
  }
  return <div className="artifact">
    <button onClick={copy}><Icon name={copied === '已复制' ? 'check' : 'copy'} size={14}/>{copied}</button>
    <pre>{diff ? text.split('\n').map((line,i) => <span key={i} className={line.startsWith('+') ? 'add' : line.startsWith('-') ? 'del' : line.startsWith('@@') ? 'hunk' : ''}>{line}{'\n'}</span>) : text}</pre>
  </div>
}

function Content({job, tab}: {job: Job; tab: typeof tabs[number]}) {
  if (tab === '时间线') return job.steps.length ? <ol className="timeline">
    {job.steps.map((step, i) => <li key={i}><time>{formatTime(step.at)}</time><b>{labels[step.name as Job['status']] || step.name}</b><p>{step.detail}</p></li>)}
  </ol> : <Empty text="暂无步骤记录"/>
  if (tab === '测试') return job.tests.length ? <div className="tests">{job.tests.map((test,i) =>
    <details key={i} open><summary>{test.name} <code>exit {test.exit_code}</code></summary><pre>{test.log || '无日志输出'}</pre></details>
  )}</div> : <Empty text="暂无测试记录"/>
  const data = tab === '复现测试' ? job.repro : tab === '补丁 Diff' ? job.patch : tab === '诊断' ? job.diagnosis : tab === 'A2A' ? job.a2a : job.report
  return data ? <Artifact key={tab} text={typeof data === 'string' ? data : JSON.stringify(data,null,2)} diff={tab === '补丁 Diff'}/> : <Empty text={`暂无${tab}内容`}/>
}

export function Detail({id}: {id: string}) {
  const [job, setJob] = useState<Job>()
  const [tab, setTab] = useState<typeof tabs[number]>('时间线')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [reload, setReload] = useState(0)
  const [stream, setStream] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    const path = jobPath(id)
    let source: EventSource | undefined
    let timer: number | undefined
    const update = (next: Job) => {
      if (controller.signal.aborted) return
      setJob(next)
      if (!ongoing(next)) {
        source?.close(); clearInterval(timer); setStream('')
      }
    }
    async function read() {
      const next = await request<Job>(path, undefined, controller.signal)
      update(next)
      return next
    }
    setError(''); setStream('')
    read().then(next => {
      if (!ongoing(next) || controller.signal.aborted) return
      source = new EventSource('/api' + path + '/events')
      source.onopen = () => setStream('实时更新')
      source.onmessage = e => {
        try { update(JSON.parse(e.data)) } catch { fallback() }
      }
      function fallback() {
        source?.close()
        setStream('定时刷新')
        timer = window.setInterval(() => read().then(() => setError('')).catch(e => {
          if (!controller.signal.aborted) setError(message(e))
        }), 4000)
      }
      source.onerror = fallback
    }).catch(e => { if (!controller.signal.aborted) setError(message(e)) })
    return () => { controller.abort(); source?.close(); clearInterval(timer) }
  }, [id, reload])

  async function action(kind: 'retry' | 'cancel') {
    if (kind === 'cancel' && !window.confirm('确认取消当前任务？')) return
    setBusy(true); setError('')
    try {
      const next = await request<Job>(jobPath(id) + '/' + kind, {})
      if (next.id !== id) location.hash = 'jobs/' + encodeURIComponent(next.id)
      else { setJob(next); setReload(n => n + 1) }
    } catch (e) { setError(message(e)) }
    finally { setBusy(false) }
  }
  return <>
    <div className="heading"><a href="#jobs" className="inline"><Icon name="back"/>返回工作台</a>
      <button onClick={() => setReload(n => n + 1)}><Icon name="refresh"/>刷新</button></div>
    {error && <div role="alert">{error}</div>}
    {job ? <>
      <section className="panel summary">
        <div className="row"><Badge job={job}/>{demo(job) && <small>演示</small>}<code>{job.id}</code><small>{stream}</small></div>
        <h1>{job.title || job.repo || job.issue_url}</h1>
        <div className="row"><Icon name="repo"/>{job.repo || '—'}<Icon name="commit"/><code>{job.commit || '—'}</code>
          {/^https?:\/\//i.test(job.issue_url) && <a href={job.issue_url} target="_blank" rel="noreferrer">查看 Issue ↗</a>}
        </div>
        <div className="footer row"><span>创建于 {formatTime(job.created_at)}</span><span>尝试 {job.attempts ?? '—'} 次</span><span>{job.tokens ?? '—'} tokens</span>
          {job.patch && <a href={'/api' + jobPath(id) + '/patch'} download>下载补丁</a>}
          <button disabled={busy} onClick={() => action(ongoing(job) ? 'cancel' : 'retry')}>{ongoing(job) ? '取消任务' : '重新运行'}</button>
        </div>
        {job.error && <div role="alert">{job.error}</div>}
      </section>
      <section className="panel"><div className="tabs">{tabs.map(t => <button key={t} aria-pressed={tab === t} onClick={() => setTab(t)}>{t}{t === '测试' && ` (${job.tests.length})`}</button>)}</div>
        <Content tab={tab} job={job}/>
      </section>
    </> : !error && <p>正在读取任务…</p>}
  </>
}
