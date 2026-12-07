/** 项目外壳：取项目信息，供子页面共用；项目不存在时给出明确出口。 */
import { Outlet, useLocation, useParams } from 'react-router-dom'
import { api } from '../api'
import { useAsync } from '../components/useAsync'
import { ErrorNote } from '../components/ui'
import { Shell } from '../components/shell'

export default function ProjectLayout() {
  const { projectId = '' } = useParams()
  const { pathname } = useLocation()
  const { data, error, loading } = useAsync(() => api.getProject(projectId), [projectId])
  // 对话页占满整屏，其余页面用外壳的内边距
  const flush = pathname === `/projects/${projectId}`

  if (loading && !data) {
    return (
      <Shell flush={flush}>
        <p className="empty">载入中…</p>
      </Shell>
    )
  }

  if (error) {
    return (
      <Shell flush={flush}>
        <ErrorNote error={error} />
      </Shell>
    )
  }

  return (
    <Shell projectName={data?.name} flush={flush}>
      <Outlet context={data} />
    </Shell>
  )
}
