/** 首页：项目卡片列表 + 新建/打开入口。 */
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, type Project } from '../api'
import { useAsync } from '../components/useAsync'
import { Button, ErrorNote, StatusDot } from '../components/ui'
import { Shell } from '../components/shell'
import NewProjectDialog from '../components/NewProjectDialog'
import './projects.css'

const FRAMEWORK_HINT: Record<string, string> = {
  missing: '尚未设计组织',
  valid: '组织已就绪',
  invalid: '框架校验未通过',
}

export default function ProjectsPage() {
  const navigate = useNavigate()
  const { data, error, loading, reload } = useAsync(() => api.listProjects(), [])
  const [creating, setCreating] = useState(false)

  const projects = data?.projects ?? []

  return (
    <Shell>
      <header className="page-head">
        <div>
          <span className="label">项目</span>
          <h1 className="page-title">全部项目</h1>
        </div>
        <div className="page-actions">
          <Button onClick={() => navigate('/open')}>打开目录</Button>
          <Button variant="primary" onClick={() => setCreating(true)}>
            新建项目
          </Button>
        </div>
      </header>

      {error ? <ErrorNote error={error} /> : null}

      {loading && !data ? (
        <p className="empty">载入中…</p>
      ) : projects.length === 0 ? (
        <div className="blank">
          <p>还没有项目。</p>
          <p className="empty">新建一个，或者打开已有的目录——Spindle 会在原目录里生成组织，不移动任何文件。</p>
        </div>
      ) : (
        <ul className="cards">
          {projects.map((project) => (
            <ProjectCard key={project.id} project={project} />
          ))}
        </ul>
      )}

      {creating ? (
        <NewProjectDialog
          onClose={() => setCreating(false)}
          onDone={(project) => {
            setCreating(false)
            navigate(`/projects/${project.id}`)
          }}
        />
      ) : null}

      <footer className="page-foot">
        <span className="mono">{projects.length} 个项目</span>
        <button className="linklike" onClick={reload}>
          刷新
        </button>
      </footer>
    </Shell>
  )
}

function ProjectCard({ project }: { project: Project }) {
  const blocked = !project.available
  return (
    <li>
      <Link
        to={blocked ? `/projects/${project.id}/settings` : `/projects/${project.id}`}
        className={`card${blocked ? ' card-blocked' : ''}`}
      >
        <div className="card-top">
          <h2>{project.name}</h2>
          <StatusDot status={project.framework} />
        </div>
        <p className="card-path mono">{project.path}</p>
        <div className="card-foot">
          <span className="label">{blocked ? '目录不可用' : FRAMEWORK_HINT[project.framework]}</span>
          <span className="label">{project.managed ? '托管' : '外部'}</span>
        </div>
      </Link>
    </li>
  )
}
