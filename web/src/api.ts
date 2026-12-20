export const labels = {
  QUEUED: '排队中', SNAPSHOT: '获取快照', INDEXING: '建立索引', REPRODUCING: '复现问题',
  PATCHING: '生成补丁', VERIFYING: '验证修复', DIAGNOSING: '诊断中', SUCCEEDED: '已成功',
  FAILED: '已失败', NEEDS_INFO: '待补充', CANCELLED: '已取消',
}
export interface Job {
  id: string; repo: string; issue_url: string; title: string; commit: string
  status: keyof typeof labels; created_at: string; error: string | null
  steps: {name: string; detail: string; at: string}[]
  patch: string; repro?: string; report: string; tests: {name: string; exit_code: number; log: string}[]
  diagnosis: object | null; a2a: object | null; tokens: number; attempts: number
}
export interface Settings {
  base_url: string; model: string; api_key: string; api_ready: boolean
  diag_base_url: string; diag_model: string; docker: boolean; diagnosis: string
  max_steps: number; max_attempts: number; timeout: number
}
export interface Agent {name: string; url: string; skill: string}
export const ongoing = (job: Job) => !['SUCCEEDED','FAILED','NEEDS_INFO','CANCELLED'].includes(job.status)
export const demo = (job: Job) => job.repo === 'demo/tinycalc'
export const jobPath = (id: string) => '/jobs/' + encodeURIComponent(id)
export const formatTime = (date: string) => new Date(date).toLocaleString('zh-CN', {
  month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
})
export async function request<T>(path: string, body?: object, signal?: AbortSignal, method = body ? 'POST' : 'GET'): Promise<T> {
  const response = await fetch('/api' + path, {
    signal, cache: 'no-store',
    ...(body && {method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}),
  })
  const data = await response.json().catch(() => null)
  if (!response.ok || data === null) {
    const detail = data?.detail || data?.error
    throw new Error(typeof detail === 'string' ? detail : `服务响应异常（HTTP ${response.status}），请检查接口配置。`)
  }
  return data as T
}
export function message(error: unknown) {
  return error instanceof TypeError ? '无法连接后端，请确认服务已启动。' : String(error instanceof Error ? error.message : error)
}
