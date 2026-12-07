/** 项目外壳：取项目信息，供子页面共用；项目不存在时给出明确出口。 */
import { Outlet, useParams } from 'react-router-dom'
import { api } from '../api'
import { useAsync } from '../components/useAsync'
import { ErrorNote } from '../components/ui'
import { Shell } from '../components/shell'

export default function ProjectLayout() {
  const { projectId = '' } = useParams()
  const { data, error, loading } = useAsync(() => api.getProject(projectId), [projectId])

  if (loading && !data) {
    return (
      <Shell>
        <p className="empty">载入中…</p>
      </Shell>
    )
  }

  if (error) {
    return (
      <Shell>
        <ErrorNote error={error} />
      </Shell>
    )
  }

  return (
    <Shell projectId={projectId}>
      <Outlet context={data} />
    </Shell>
  )
}
