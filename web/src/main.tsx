import {useEffect, useState, type FormEvent} from 'react'
import {createRoot} from 'react-dom/client'
import {demo, formatTime, labels, message, ongoing, request, type Agent, type Job, type Settings} from './api'
import {Brand, Badge, Circuit, Empty, Icon} from './ui'
import {Detail} from './Detail'
import './styles.css'

const pages = {jobs: '任务工作台', metrics: '评测概览', agents: 'Agent 目录', settings: '运行设置'}
const routes = Object.keys(pages) as (keyof typeof pages)[]

function useResource<T>(path: string, poll = false) {
  const [data, setData] = useState<T>()
  const [error, setError] = useState('')
  const [version, setVersion] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      try {
        const result = await request<T>(path, undefined, controller.signal)
        setData(result); setError('')
      } catch (e) {
        if (!controller.signal.aborted) setError(message(e))
      } finally {
        if (poll && !controller.signal.aborted) timer = window.setTimeout(load, 6000)
      }
    }
    load()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [path, version, poll])
  return {data, error, refresh: () => setVersion(v => v+1)}
}

function CreateJob() {
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState('')
  async function create(body: object) {
    setBusy(true); setError('')
    try {
      const job = await request<Job>('/jobs', body)
      location.hash = 'jobs/' + encodeURIComponent(job.id)
    } catch (e) { setError(message(e)) }
    finally { setBusy(false) }
  }
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = new FormData(e.currentTarget)
    create({issue_url: String(data.get('url')).trim(), commit: String(data.get('commit')).trim()})
  }
  return <section className="panel create"><Circuit/>
    <h2>新建修复任务</h2><p>从 GitHub Issue 开始，复现问题、生成补丁并运行测试。</p>
    <form onSubmit={submit}>
      <label>Issue 链接<span className="field"><Icon name="link"/><input required name="url" type="url" placeholder="https://github.com/owner/repo/issues/123"/></span></label>
      <label>Commit <small>可选</small><span className="field"><Icon name="commit"/><input name="commit" pattern="[0-9a-fA-F]{7,40}" title="请输入 7 到 40 位十六进制提交哈希" placeholder="默认 HEAD"/></span></label>
      <button className="primary" disabled={busy}>{busy ? '提交中…' : '开始修复'}<Icon name="arrow"/></button>
    </form>
    <button className="link" disabled={busy} onClick={() => create({demo:true})}><Icon name="play" size={14}/>运行示例任务</button>
    {error && <div role="alert">{error}</div>}
  </section>
}

function List({jobs}: {jobs: Job[]}) {
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('')
  const filtered = jobs.filter(j => (!status || (status === 'active' ? ongoing(j) : j.status === status)) &&
    [j.repo,j.title,j.id,j.issue_url,j.commit].join(' ').toLowerCase().includes(query.trim().toLowerCase()))
  return <section className="panel">
    <div className="toolbar"><h2>最近任务 <small>{jobs.length}</small></h2>
      <span className="field"><Icon name="search"/><input aria-label="搜索任务" type="search" value={query} placeholder="搜索仓库、标题或 ID" onChange={e => setQuery(e.target.value)}/></span>
      <select aria-label="状态筛选" value={status} onChange={e => setStatus(e.target.value)}>
        <option value="">全部状态</option><option value="active">进行中</option>
        {Object.entries(labels).map(([key,value]) => <option key={key} value={key}>{value}</option>)}
      </select>
    </div>
    <div className="grid header"><span>任务 / 仓库</span><span>状态</span><span>Commit</span><span>创建时间</span></div>
    {filtered.map(j => <a key={j.id} href={'#jobs/'+encodeURIComponent(j.id)} className="grid job">
      <div><strong>{j.title || j.issue_url || j.id}</strong><small>{demo(j) && '演示 · '}{j.repo} · {j.id.slice(0,8)}</small></div>
      <Badge job={j}/><code>{j.commit?.slice(0,8) || '—'}</code><time>{formatTime(j.created_at)}</time><Icon name="arrow" size={16}/>
    </a>)}
    {!filtered.length && <Empty text={jobs.length ? '没有符合条件的任务' : '还没有任务，提交 Issue 或运行示例即可开始。'}/>}
  </section>
}

function Metrics({jobs}: {jobs: Job[]}) {
  const real = jobs.filter(j => !demo(j))
  const done = real.filter(j => ['SUCCEEDED','FAILED'].includes(j.status))
  const success = done.filter(j => j.status === 'SUCCEEDED').length
  const stats = {'任务总量':real.length, '成功率':done.length ? (100 * success / done.length).toFixed(1) + '%' : '—', '平均尝试次数':done.length ? (done.reduce((n,j) => n+j.attempts,0)/done.length).toFixed(1) : '—', '累计 Tokens':real.reduce((n,j) => n+j.tokens,0).toLocaleString()}
  return <>
    <div className="cards">{Object.entries(stats).map(([name,value]) => <section className="panel" key={name}>{name}<strong>{value}</strong></section>)}</div>
    <section className="panel body"><h2>任务状态分布</h2>
      <p>统计最近返回的 {jobs.length} 条任务，已排除 {jobs.length-real.length} 条演示。成功率和平均尝试次数仅统计已成功或已失败的任务。</p>
      {real.length ? Object.entries(labels).map(([key,label]) => {
        const count = real.filter(j => j.status === key).length
        return count ? <div key={key} className="bar">{label}<progress value={count} max={real.length}/><code>{count}</code></div> : null
      }) : <Empty text="暂无可评测任务"/>}
    </section>
  </>
}

function Config({data}: {data: Settings}) {
  const fields = {'模型':data.model || '未配置', '模型 API':data.api_ready ? '已就绪' : '未就绪', 'Docker':data.docker ? '可用' : '不可用', '诊断来源':data.diagnosis || '未配置', '最大步数':data.max_steps, '最大尝试次数':data.max_attempts, '超时时间（秒）':data.timeout}
  return <section className="panel body"><h2>后端配置</h2><p>只读视图。请在服务端修改运行参数。</p>
    <dl>{Object.entries(fields).map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
  </section>
}

function Overview({page}: {page: keyof typeof pages}) {
  const jobs = page === 'jobs' || page === 'metrics'
  const {data,error,refresh} = useResource<Job[] | Agent[] | Settings>(jobs ? '/jobs' : '/' + page, jobs)
  return <>
    <div className="heading"><h1>{pages[page]}</h1><button onClick={refresh}><Icon name="refresh" size={16}/>刷新</button></div>
    {page === 'jobs' && <CreateJob/>}
    {error && <div role="alert">{error}{data ? ' 当前显示上次读取的数据。' : ''}</div>}
    {!data && !error && <p>正在加载…</p>}
    {data && (page === 'jobs' ? <List jobs={data as Job[]}/> : page === 'metrics' ? <Metrics jobs={data as Job[]}/> : page === 'settings' ? <Config data={data as Settings}/> :
      <section className="panel body"><h2>Agent 服务</h2><p>由后端提供的服务地址与技能。</p>
        {(data as Agent[]).map(a => <article key={a.name + a.url}><Icon name="agents" size={26}/><div><b>{a.name}</b><p>{a.url}</p></div><code>{a.skill}</code></article>)}
        {!(data as Agent[]).length && <Empty text="暂无 Agent 服务"/>}
      </section>)}
  </>
}

function App() {
  const [hash,setHash] = useState(location.hash)
  useEffect(() => {
    const route = () => { setHash(location.hash); window.scrollTo(0,0) }
    window.addEventListener('hashchange',route)
    return () => window.removeEventListener('hashchange',route)
  }, [])
  const [key,id] = hash.slice(1).split('/')
  const page = routes.find(r => r === key) || 'jobs'
  const detail = key === 'jobs' && id && /^[a-zA-Z0-9_-]+$/.test(id)
  return <>
    <aside><Brand/><small>控制台</small>
      <nav>{routes.map(r => <a key={r} href={'#'+r} aria-current={r === page ? 'page' : undefined}><Icon name={r}/>{pages[r]}</a>)}</nav>
      <div className="sideFoot"><Icon name="commit"/>ReproPatch · Web</div>
    </aside>
    <main><header><Icon name="repo"/>开发空间<span>/</span>{detail ? '任务详情' : pages[page]}</header>
      <div className="wrap">{detail ? <Detail id={id} key={id}/> : <Overview page={page} key={page}/>}</div>
    </main>
  </>
}
createRoot(document.getElementById('root')!).render(<App/>)
