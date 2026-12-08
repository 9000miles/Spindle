/** 打开已有目录：逐层浏览，选中一个目录接入。 */
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, type DirListing } from '../api'
import { useAsync } from '../components/useAsync'
import { Button, Crumb, Empty, ErrorNote, Field, StatusDot } from '../components/ui'
import { Shell } from '../components/shell'
import './open.css'

/** 目录栏的起点：Windows 从盘符根开始，其他系统从 / 开始。 */
const START = '/'

/** 面包屑只做展示：路径栏本身可编辑，跳转由它承担。 */
function crumbs(path: string): { label: string }[] {
  const parts = path.split(/[\\/]/).filter(Boolean)
  return parts.length ? parts.map((part) => ({ label: part })) : [{ label: path }]
}

/** Windows 路径中永不合法的字符（冒号是盘符所需，故不在列）。 */
function hasIllegalChar(path: string): boolean {
  return /[<>"|?*\x00-\x1f]/.test(path)
}

export default function OpenDirectoryPage() {
  const navigate = useNavigate()
  const [path, setPath] = useState(START)
  const [draft, setDraft] = useState(START)
  const [manual, setManual] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [attaching, setAttaching] = useState<string | null>(null)

  const registered = useAsync(() => api.listProjects(), [])
  const registeredPaths = (registered.data?.projects ?? []).map((item) => item.path)

  const listing = useAsync<DirListing>(
    () => api.listDirectories(path, registeredPaths),
    [path, registeredPaths.join('|')],
  )

  const data = listing.data

  // 只有显式跳转才更新 path：draft 逐字符变化不触发查询，避免无效路径闪烁。
  function goTo(target: string): void {
    const next = target.trim() || START
    setDraft(next)
    setPath(next)
  }

  /** 直接输入路径时先做基本合法性校验，避免把明显非法路径交给后端。 */
  function jumpManual(): void {
    const trimmed = manual.trim()
    if (!trimmed) return
    if (hasIllegalChar(trimmed)) {
      setError(new Error('路径包含非法字符（< > " | ? * 或控制字符）'))
      return
    }
    setError(null)
    goTo(trimmed)
  }

  async function attach(target: string) {
    setBusy(true)
    setAttaching(target)
    setError(null)
    try {
      const project = await api.attachProject(target)
      navigate(`/projects/${project.id}`)
    } catch (cause) {
      setError(cause)
      setBusy(false)
      setAttaching(null)
    }
  }

  return (
    <Shell>
      <header className="page-head">
        <div>
          <span className="label">接入</span>
          <h1 className="page-title">打开已有目录</h1>
        </div>
        <div className="page-actions">
          <Button onClick={() => navigate('/')}>返回项目</Button>
        </div>
      </header>

      <p className="open-hint">
        Spindle 不复制、不移动任何文件，只在选中目录里生成 <code>.spindle/</code> 组织元数据。
      </p>

      <div className="open-bar">
        <Field label="当前路径">
          <input
            className="mono"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                const value = (event.target as HTMLInputElement).value
                if (hasIllegalChar(value)) {
                  setError(new Error('路径包含非法字符（< > " | ? * 或控制字符）'))
                  return
                }
                goTo(value)
              }
            }}
            spellCheck={false}
          />
        </Field>
        <Button variant="primary" disabled={busy || !data} onClick={() => data && attach(data.path)}>
          {busy ? '接入中…' : '接入此目录'}
        </Button>
      </div>

      {data ? <Crumb items={crumbs(data.path)} /> : null}

      <ErrorNote error={error ?? listing.error} />

      <div className="dirbar">
        <Button variant="ghost" disabled={!data?.parent} onClick={() => data?.parent && goTo(data.parent)}>
          ↑ 上级
        </Button>
        <span className="mono dirbar-path">{data?.path ?? path}</span>
      </div>

      {listing.loading && !data ? (
        <p className="empty">读取目录…</p>
      ) : !data ? null : data.entries.length === 0 ? (
        <Empty>这个目录下没有可接入的子目录。</Empty>
      ) : (
        <ul className="dirlist">
          {data.entries.map((entry) => (
            <li key={entry.path}>
              <button className="dirrow" onClick={() => goTo(entry.path)}>
                <span className="dirname mono">{entry.name}/</span>
                <span className="dirmeta">
                  {entry.has_framework ? <StatusDot status="valid" /> : null}
                  <span className="label">{entry.entries} 项</span>
                </span>
              </button>
              <Button
                variant={entry.registered ? 'ghost' : 'default'}
                disabled={busy || entry.registered}
                onClick={() => attach(entry.path)}
              >
                {entry.registered ? '已接入' : attaching === entry.path ? '接入中…' : '接入'}
              </Button>
            </li>
          ))}
        </ul>
      )}

      <footer className="page-foot">
        <Field label="直接输入路径">
          <input
            className="mono"
            value={manual}
            placeholder="D:\work\my-project"
            onChange={(event) => setManual(event.target.value)}
          />
        </Field>
        <Button disabled={!manual.trim()} onClick={jumpManual}>
          跳转
        </Button>
      </footer>
    </Shell>
  )
}
