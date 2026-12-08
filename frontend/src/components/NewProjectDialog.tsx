/** 新建项目对话框：只收集名字，目录由后端在工作区下创建。 */
import { useEffect, useState } from 'react'
import { api, type Project } from '../api'
import { Button, ErrorNote, Field } from './ui'
import './dialog.css'

export default function NewProjectDialog({
  onClose,
  onDone,
}: {
  onClose: () => void
  onDone: (project: Project) => void
}) {
  const [name, setName] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  // 监听 document 而非弹窗节点，焦点在弹窗外也能用 Escape 关闭。
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [onClose])

  async function submit() {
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
        className="dialog"
        onClick={(event) => event.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label="新建项目"
      >
        <header>
          <span className="label">新建项目</span>
          <button className="dialog-x" onClick={onClose} aria-label="关闭">
            ×
          </button>
        </header>
        <form
          onSubmit={(event) => {
            event.preventDefault()
            void submit()
          }}
        >
          <Field label="项目名称" hint="目录名会由名称推导，之后可以在项目设置里改目录。">
            <input
              autoFocus
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="例如：产品文档站"
              maxLength={64}
            />
          </Field>
          <ErrorNote error={error} />
          <footer>
            <Button onClick={onClose}>取消</Button>
            <Button type="submit" variant="primary" disabled={busy || !name.trim()}>
              {busy ? '创建中…' : '创建'}
            </Button>
          </footer>
        </form>
      </div>
    </div>
  )
}
