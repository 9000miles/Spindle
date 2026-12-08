/** 统一添加项目弹窗：一个入口覆盖「载入已有 / 空目录新建 / 按现有内容接入 / 按名称新建」。 */
import { useEffect, useState } from 'react'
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
  const [draft, setDraft] = useState(START)
  const [name, setName] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [attaching, setAttaching] = useState<string | null>(null)

  // 监听 document 而非弹窗节点，焦点在弹窗外也能用 Escape 关闭。
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [onClose])

  const registered = useAsync(() => api.listProjects(), [])
  const registeredPaths = (registered.data?.projects ?? []).map((p) => p.path)
  const listing = useAsync<DirListing>(
    () => api.listDirectories(path, registeredPaths),
    [path, registeredPaths.join('|')],
  )

  // 只有显式跳转才更新 path：draft 逐字符变化不触发查询，避免无效路径闪烁。
  function goTo(target: string): void {
    const next = target.trim() || START
    setDraft(next)
    setPath(next)
  }

  async function attach(target: string) {
    setBusy(true)
    setAttaching(target)
    setError(null)
    try {
      onDone(await api.attachProject(target))
    } catch (cause) {
      setError(cause)
      setBusy(false)
      setAttaching(null)
    }
  }

  async function create() {
    const trimmed = name.trim()
    if (!trimmed) return
    if (trimmed.includes('/') || trimmed.includes('\\')) {
      setError(new Error('项目名称不能包含路径分隔符（/ 或 \\）'))
      return
    }
    setBusy(true)
    setError(null)
    try {
      onDone(await api.createProject(trimmed))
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
              autoFocus
              className="mono"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') goTo((e.target as HTMLInputElement).value)
              }}
              aria-label="目录路径"
              spellCheck={false}
            />
            <Button
              variant="ghost"
              disabled={!listing.data?.parent}
              onClick={() => listing.data?.parent && goTo(listing.data.parent)}
            >
              ↑ 上级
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
                    <button className="add-dir" onClick={() => goTo(entry.path)}>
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
                      {entry.registered ? '已接入' : attaching === entry.path ? '接入中…' : '进入'}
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
