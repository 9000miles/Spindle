/** 首页：项目卡片列表。无刷新按钮，窗口聚焦自动更新；搜索与排序在前端完成。 */
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, type Project } from '../api'
import { useAsync } from '../components/useAsync'
import { Button, ErrorNote } from '../components/ui'
import { Shell } from '../components/shell'
import AddProjectDialog from '../components/AddProjectDialog'
import './projects.css'

const FRAMEWORK_HINT: Record<string, string> = {
  missing: '尚未设计组织',
  valid: '组织已就绪',
  invalid: '框架校验未通过',
}

type SortKey = 'activity' | 'name' | 'created' | 'path'
const SORTS: { key: SortKey; label: string }[] = [
  { key: 'activity', label: '排序：最近活动' },
  { key: 'name', label: '排序：按名称' },
  { key: 'created', label: '排序：按创建时间' },
  { key: 'path', label: '排序：按路径' },
]

export default function ProjectsPage() {
  const navigate = useNavigate()
  const { data, error, loading, reload } = useAsync(() => api.listProjects(), [])
  const [adding, setAdding] = useState(false)
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState<SortKey>('activity')

  // 无刷新按钮：窗口重新聚焦时拉取一次，用户从对话页回来就能看到最新状态。
  useEffect(() => {
    const onFocus = () => reload()
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [reload])

  const projects = useMemo(() => {
    const list = data?.projects ?? []
    const q = query.trim().toLowerCase()
    const filtered = q
      ? list.filter(
          (p) => p.name.toLowerCase().includes(q) || p.path.toLowerCase().includes(q),
        )
      : [...list]
    return filtered.sort((a, b) => {
      switch (sort) {
        case 'name':
          return a.name.localeCompare(b.name, 'zh')
        case 'path':
          return a.path.localeCompare(b.path, 'zh')
        case 'created':
          // 后端返回真实登记时间；旧登记 created_at 为空，统一排到最后。
          return (b.created_at || '').localeCompare(a.created_at || '')
        default:
          return (b.last_activity ?? '').localeCompare(a.last_activity ?? '')
      }
    })
  }, [data, query, sort])

  return (
    <Shell>
      <header className="page-head">
        <div>
          <span className="label">项目</span>
          <h1 className="page-title">全部项目</h1>
          <p className="page-sub">每个项目拥有独立的角色、工件与记忆</p>
        </div>
        <div className="page-actions">
          <Button variant="primary" onClick={() => setAdding(true)}>
            ＋ 添加项目
          </Button>
        </div>
      </header>

      {error ? <ErrorNote error={error} /> : null}

      <div className="project-tools">
        <input
          className="tool-search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="搜索名称或路径…"
          aria-label="搜索项目"
        />
        <select
          className="tool-select"
          value={sort}
          onChange={(e) => setSort(e.target.value as SortKey)}
          aria-label="排序方式"
        >
          {SORTS.map((s) => (
            <option key={s.key} value={s.key}>
              {s.label}
            </option>
          ))}
        </select>
        <span className="tool-hint">窗口聚焦自动更新</span>
      </div>

      {loading && !data ? (
        <p className="empty">载入中…</p>
      ) : error && !data ? null : projects.length === 0 ? (
        <div className="blank">
          <p>{query ? '没有匹配的项目。' : '还没有项目。'}</p>
          <p className="empty">
            添加一个：打开已有目录，或在一个空目录里从零开始——Spindle 会在原目录生成组织，不移动文件。
          </p>
        </div>
      ) : (
        <ul className="cards">
          {projects.map((project) => (
            <ProjectCard key={project.id} project={project} />
          ))}
        </ul>
      )}

      {adding ? (
        <AddProjectDialog
          onClose={() => setAdding(false)}
          onDone={(project) => {
            setAdding(false)
            // 新建/接入成功后直接进入该项目对话页，让第一次用的人知道下一步在哪（Issue #6）。
            navigate(`/projects/${project.id}`)
          }}
        />
      ) : null}
    </Shell>
  )
}

function ProjectCard({ project }: { project: Project }) {
  const blocked = !project.available
  const tone = blocked
    ? 'bad'
    : project.framework === 'valid'
      ? 'ok'
      : project.framework === 'invalid'
        ? 'warn'
        : ''
  return (
    <li>
      <Link
        to={blocked ? `/projects/${project.id}/settings` : `/projects/${project.id}`}
        className={`card ${tone}`}
      >
        <h2>{project.name}</h2>
        <p className="card-path mono">{project.path}</p>
        <div className="card-foot">
          <span>
            {blocked ? '目录不可用' : FRAMEWORK_HINT[project.framework]} · {project.role_count} 角色 ·{' '}
            {project.task_count} 任务
          </span>
          <span>{relativeTime(project.last_activity)}</span>
        </div>
      </Link>
    </li>
  )
}

/** 相对时间：够用的粗粒度展示，避免前端引日期库。 */
function relativeTime(iso: string | null): string {
  if (!iso) return '暂无活动'
  const diff = Date.now() - new Date(iso).getTime()
  if (Number.isNaN(diff) || diff < 0) return '暂无活动'
  const min = Math.floor(diff / 60000)
  if (min < 1) return '刚刚'
  if (min < 60) return `${min} 分钟前`
  const hour = Math.floor(min / 60)
  if (hour < 24) return `${hour} 小时前`
  const day = Math.floor(hour / 24)
  if (day < 30) return `${day} 天前`
  return new Date(iso).toLocaleDateString('zh-CN')
}
