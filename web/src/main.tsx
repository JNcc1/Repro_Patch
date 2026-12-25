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

interface Summary {
  window:number; total:number; tokens:number; first:number; p50:number|null; timed:number
  stages:Record<string,number>; blocked:Record<string,number>
}

function Metrics({data}: {data: Summary}) {
  const {total, stages, blocked} = data
  const ratio = (n:number) => total ? `${(100*n/total).toFixed(1)}%` : '—'
  const stats = {'首次修复通过率':ratio(data.first), '最终通过率':ratio(stages['回归验证通过']), 'P50 耗时':data.p50 === null ? '—' : `${data.p50} s`, '累计 Tokens':data.tokens.toLocaleString()}
  const bar = (key:string,n:number) => <div key={key} className="bar">
    {key === 'PRECHECK' ? '任务预检' : labels[key as Job['status']] || key}
    <progress value={n} max={total}/><code>{n}/{total}</code></div>
  return <>
    <div className="cards">{Object.entries(stats).map(([name,value]) => <section className="panel" key={name}>{name}<strong>{value}</strong></section>)}</div>
    <section className="panel body"><div className="heading"><h2>修复漏斗</h2>
      <a download="repropatch-metrics.json" href={'data:application/json;charset=utf-8,'+encodeURIComponent(JSON.stringify(data,null,2))}>导出匿名统计 ↓</a></div>
      <p>最近 {data.window} 条记录中，{total} 个真实任务已结束（含待补充，排除取消与示例）。每次重试单独计数。P50 含排队时间，计时样本 {data.timed} 个。</p>
      {total ? Object.entries(stages).map(([key,n]) => bar(key,n)) : <Empty text="暂无可评测任务"/>}
    </section>
    <section className="panel body"><h2>未通过任务停在哪一步？</h2><p>按最后执行阶段统计，占全部有效任务的比例。具体原因见任务日志。</p>
      {Object.keys(blocked).length ? Object.entries(blocked).map(([key,n]) => bar(key,n)) : <Empty text="暂无未通过记录"/>}
    </section>
  </>
}

function Guide() {
  return <><section className="panel body guide"><h2>模型 API 获取指南</h2>
    <p>选择一个兼容 OpenAI Chat Completions 的服务商，在控制台创建 API Key，复制模型地址和模型名称到上面的配置表单。API Key 只保存在本机后端的 <code>data/model-config.json</code>，页面不会回显完整密钥。</p>
    <div className="guide-grid">
      <article><b>OpenAI 兼容服务</b><p>从服务商的 API 文档获取 Base URL，通常以 <code>/v1</code> 结尾；模型名以控制台列出的名称为准。不要把 Key 提交到 Git。</p></article>
      <article><b>本地模型服务</b><p>可填本机地址，例如 <code>http://127.0.0.1:11434/v1</code>。本机 HTTP 允许，远程 HTTP 会被后端拒绝；API Key 可按服务要求填写。</p></article>
      <article><b>推荐检查顺序</b><p>先点“测试连接”，成功后再保存；模型名必须支持 Chat Completions，并能返回 JSON。真实任务会产生模型调用费用。</p></article>
    </div>
  </section></>
}

function Config({data}: {data: Settings}) {
  const [form,setForm] = useState({base_url:data.base_url || 'https://api.openai.com/v1', model:data.model || '', api_key:'', diag_base_url:data.diag_base_url || '', diag_model:data.diag_model || 'repropatch-lora'})
  const keyHint = data.api_key ? `当前${data.api_key}；留空沿用，更换地址时需重新输入` : 'sk-...'
  const [busy,setBusy] = useState(''); const [notice,setNotice] = useState('')
  const set = (key: keyof typeof form, value: string) => setForm({...form,[key]:value})
  async function save(testOnly=false) {
    setBusy(testOnly ? 'test' : 'save'); setNotice('')
    try {
      const result = await request<{ok?:boolean;message?:string}>('/settings/model' + (testOnly ? '/test' : ''), form, undefined, testOnly ? 'POST' : 'PUT')
      setNotice(result.message || '已保存。新任务将使用新配置。')
    } catch (e) { setNotice(message(e)) } finally { setBusy('') }
  }
  return <><section className="panel body config"><h2>模型 API 配置</h2><p>配置保存在本机后端，不会写入前端代码或提交到仓库。API Key 已配置时只显示末四位。</p>
    <label>Base URL<span className="field"><input value={form.base_url} onChange={e => set('base_url',e.target.value)} placeholder="https://api.openai.com/v1"/></span></label>
    <label>模型名称<span className="field"><input value={form.model} onChange={e => set('model',e.target.value)} placeholder="例如 gpt-4o-mini"/></span></label>
    <label>API Key<span className="field"><input type="password" value={form.api_key} onChange={e => set('api_key',e.target.value)} placeholder={keyHint}/></span></label>
    <details><summary>可选：LoRA 诊断端点</summary><div className="config-sub"><label>诊断 Base URL<span className="field"><input value={form.diag_base_url} onChange={e => set('diag_base_url',e.target.value)} placeholder="留空则使用主模型回退"/></span></label><label>诊断模型名称<span className="field"><input value={form.diag_model} onChange={e => set('diag_model',e.target.value)}/></span></label></div></details>
    <div className="inline actions"><button disabled={!!busy} onClick={() => save(true)}>{busy === 'test' ? '测试中…' : '测试连接'}</button><button className="primary" disabled={!!busy} onClick={() => save(false)}>{busy === 'save' ? '保存中…' : '保存配置'}</button></div>{notice && <div className="notice">{notice}</div>}
  </section><section className="panel body"><h2>运行状态</h2><dl>{Object.entries({'模型 API':data.api_ready ? '已就绪' : '未就绪','Docker':data.docker ? '可用' : '不可用','诊断来源':data.diagnosis || '未配置','最大尝试次数':data.max_attempts,'沙箱超时（秒）':data.timeout}).map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl></section><Guide/></>
}

function Overview({page}: {page: keyof typeof pages}) {
  const path = page === 'metrics' ? '/evals/summary' : '/' + page
  const {data,error,refresh} = useResource<Job[] | Agent[] | Settings | Summary>(path, page === 'jobs' || page === 'metrics')
  return <>
    <div className="heading"><h1>{pages[page]}</h1><button onClick={refresh}><Icon name="refresh" size={16}/>刷新</button></div>
    {page === 'jobs' && <CreateJob/>}
    {error && <div role="alert">{error}{data ? ' 当前显示上次读取的数据。' : ''}</div>}
    {!data && !error && <p>正在加载…</p>}
    {data && (page === 'jobs' ? <List jobs={data as Job[]}/> : page === 'metrics' ? <Metrics data={data as Summary}/> : page === 'settings' ? <Config data={data as Settings}/> :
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
