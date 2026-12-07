/** 统一添加项目弹窗：一个入口覆盖「载入已有 / 空目录新建 / 按现有内容接入 / 按名称新建」。 */
import { useState } from 'react'
import { api, type DirListing, type Project } from '../api'
import { useAsync } from './useAsync'
import { Button, ErrorNote, StatusDot } from './ui'
import './dialog.css'

const START = '/'

/** 目录项的行为提示：三种状态最终都是「载入/接入」，只是后续动作不同。 */
function tagline(hasFramework: boolean, empty: boolean, entries: number): string {
  if (hasFramework) return '含 .spindle · 载入已有组织'
  if (empty) return '空目录 · 在此新建项目'
  return `含 ${entries} 项 · 按现有内容接入`
}

export default function AddProjectDialog({
  onClose,
  onDone,
}: {
  onClose: () => void
  onDone: (project: Project) => void
}) {
  const [path, setPath] = useState(START)
  const [name, setName] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const registered = useAsync(() => api.listProjects(), [])
  const registeredPaths = (registered.data?.projects ?? []).map((p) => p.path)
  const listing = useAsync<DirListing>(
    () => api.listDirectories(path, registeredPaths),
    [path, registeredPaths.join('|')],
  )

  async function attach(target: string) {
    setBusy(true)
    setError(null)
    try {
      onDone(await api.attachProject(target))
    } catch (cause) {
      setError(cause)
      setBusy(false)
    }
  }

  async function create() {
    if (!name.trim()) return
    setBusy(true)
    setError(null)
    try {
      onDone(await api.createProject(name.trim()))
    } catch (cause) {
      setError(cause)
      setBusy(false)
    }
  }

  return (
    <div className="backdrop" onClick={onClose} role="presentation">
      <div
        className="dialog dialog-wide"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label="添加项目"
      >
        <header>
          <span className="label">添加项目</span>
          <button className="dialog-x" onClick={onClose} aria-label="关闭">
            ×
          </button>
        </header>

        <div className="add-body">
          <p className="add-hint">选中目录后自动判断该做什么，不必分开点「新建」或「打开」。</p>
          <div className="add-pathbar">
            <input
              className="mono"
              value={path}
              onChange={(e) => setPath(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') setPath((e.target as HTMLInputElement).value.trim() || START)
              }}
              aria-label="目录路径"
              spellCheck={false}
            />
            <Button
              variant="ghost"
              disabled={!listing.data?.parent}
              onClick={() => listing.data?.parent && setPath(listing.data.parent)}
            >
              ↑ 上级
            </Button>
            <Button variant="ghost" disabled title="后续支持">
              新建文件夹
            </Button>
          </div>

          <ErrorNote error={error ?? listing.error} />

          <div className="add-dirlist">
            {listing.loading && !listing.data ? (
              <p className="empty">读取目录…</p>
            ) : listing.data?.entries.length ? (
              <ul>
                {listing.data.entries.map((entry) => (
                  <li key={entry.path}>
                    <button className="add-dir" onClick={() => setPath(entry.path)}>
                      <span className="mono">{entry.name}/</span>
                      <span className="tagline">
                        {entry.has_framework ? <StatusDot status="valid" /> : null}
                        {tagline(entry.has_framework, entry.empty, entry.entries)}
                      </span>
                    </button>
                    <Button
                      variant={entry.registered ? 'ghost' : 'primary'}
                      disabled={busy || entry.registered}
                      onClick={() => attach(entry.path)}
                    >
                      {entry.registered ? '已接入' : '进入'}
                    </Button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="empty">这个目录下没有可列出的子目录。</p>
            )}
          </div>

          <div className="add-create">
            <span className="label">或按名称新建</span>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="例如：产品文档站（建在工作区内）"
              maxLength={64}
              aria-label="新项目名称"
            />
            <Button variant="primary" disabled={busy || !name.trim()} onClick={create}>
              新建
            </Button>
          </div>
        </div>
      </div>
    </div>
  )
}
