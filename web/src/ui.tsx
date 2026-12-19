import {labels, ongoing, type Job} from './api'

const paths = {
  jobs: 'M3 4h7v7H3zM14 4h7v4h-7zM3 15h7v5H3zM14 12h7v8h-7z',
  metrics: 'M4 20V10m8 10V4m8 16v-7',
  agents: 'M12 4v4M9 3h6M4 10q0-2 2-2h12q2 0 2 2v8q0 2-2 2H6q-2 0-2-2zM9 13v2m6-2v2M1 13v2m22-2v2',
  settings: 'M3 6h8m4 0h6M3 12h2m4 0h12M3 18h10m4 0h4M15 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0M9 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  refresh: 'M21 4v6h-6M3 20v-6h6M4 9a8.5 8.5 0 0 1 16-1l1 2m-18 4 1 2a8.5 8.5 0 0 0 16-1',
  link: 'M9 8l3-3a5 5 0 1 1 7 7l-3 3m-1 1-3 3a5 5 0 0 1-7-7l3-3m1 6 6-6',
  commit: 'M2 12h5m10 0h5M7 12a5 5 0 1 0 10 0 5 5 0 1 0-10 0',
  play: 'M6 4l13 8-13 8z', arrow: 'M4 12h16m-6-6 6 6-6 6', back: 'M20 12H4m6-6-6 6 6 6',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6',
  empty: 'M3 14l4-9h10l4 9v6H3zM3 14h5l2 3h4l2-3h5',
  file: 'M5 3h9l5 5v13H5zM14 3v5h5M9 12h6m-6 4h4',
  copy: 'M8 8h12v13H8zM4 16V3h12', check: 'M4 12l5 5L20 6',
  repo: 'M5 19V6q0-3 3-3h11v18H7a2 2 0 0 1 0-4h12M9 7h6',
}
export function Icon({name, size = 18}: {name: keyof typeof paths; size?: number}) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]}/></svg>
}
export function Brand() {
  return <a href="#jobs" className="brand"><svg width="34" height="34" viewBox="0 0 36 36" fill="none" aria-hidden="true">
    <path d="M4 11 18 3l14 8-14 8z" fill="#56e7ce"/><path d="M4 15l12 7v11L4 26z" fill="#1baea2"/><path d="M20 22l12-7v11l-12 7z" fill="#a4ffea"/>
  </svg>Repro<span>Patch</span></a>
}
export function Circuit() {
  return <svg className="circuit" viewBox="0 0 320 94" fill="none" aria-hidden="true">
    <defs><pattern id="dot" width="12" height="12" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1" fill="#9bdacf"/></pattern></defs>
    <rect width="320" height="94" fill="url(#dot)"/>
    <g stroke="#81cbbf" strokeWidth="1.5"><path d="M12 50h81l31-31h64l27 27h95M62 68h69l23-23h47l29 29h74"/><path d="M165 19h49l15-15h66" strokeDasharray="4 4"/>
    {[ [50,50],[98,68],[143,19],[264,46],[282,74] ].map(([x,y]) => <circle key={x} cx={x} cy={y} r="4" fill="white"/>)}</g>
    <g transform="translate(200 43)"><path d="M-28-14 0-29 28-14V16L0 32-28 16Z" fill="#128f85"/><path d="M-28-14 0 1 28-14 0-29Z" fill="#6cdaca"/><path d="M0 1v31l28-16v-30Z" fill="#22b4a6"/><path d="M-11-14h22M0-20v12" stroke="white" strokeWidth="3"/></g>
  </svg>
}
export function Badge({job}: {job: Job}) {
  return <span className={'badge ' + (ongoing(job) ? 'running' : job.status)}><i/>{labels[job.status] || job.status}</span>
}
export function Empty({text}: {text: string}) {
  return <div className="empty"><Icon name="empty" size={32}/>{text}</div>
}
