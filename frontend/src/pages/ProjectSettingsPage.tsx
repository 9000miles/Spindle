/** 项目设置：模型覆盖（M0 只读）、目录与元信息。 */
import { useState } from 'react'
import { useOutletContext, useParams } from 'react-router-dom'
import { api, type ModelTestResult, type Project } from '../api'
import { useAsync } from '../components/useAsync'
import { Button, ErrorNote, Field, Panel, StatusDot } from '../components/ui'
import './project-settings.css'

export default function ProjectSettingsPage() {
  const project = useOutletContext<Project>()
  const { projectId = '' } = useParams()
  const [test, setTest] = useState<ModelTestResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)

  const models = useAsync(() => api.getModels(), [])

  async function runTest() {
    setBusy(true)
    setError(null)
    try {
      setTest(await api.testProjectModel(projectId))
    } catch (cause) {
      setError(cause)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <header className="page-head">
        <div>
          <span className="label">项目 · 设置</span>
          <h1 className="page-title">{project.name}</h1>
        </div>
        <div className="page-actions">
          <StatusDot status={project.framework} />
        </div>
      </header>

      <ErrorNote error={error ?? models.error} />
      {test ? (
        <p className={test.ok ? 'note note-ok' : 'note note-bad'}>
          {test.ok
            ? `连通正常（${test.provider} / ${test.model}，${test.elapsed_ms} ms）`
            : `连接失败：${test.error ?? '未知原因'}`}
        </p>
      ) : null}

      <Panel title="基本信息">
        <dl className="kv">
          <dt className="label">id</dt>
          <dd className="mono">{project.id}</dd>
          <dt className="label">路径</dt>
          <dd className="mono">{project.path}</dd>
          <dt className="label">来源</dt>
          <dd className="mono">{project.managed ? '工作区托管' : '外部目录'}</dd>
        </dl>
      </Panel>

      <Panel title="模型覆盖">
        <p className="hint">
          角色级 &gt; 项目级 &gt; 全局级；<code className="mono">inherit</code> 表示跟随上层。
          项目与角色的覆盖写在 <code className="mono">project.yaml</code> / <code className="mono">role.yaml</code>，
          改它们要走提案。
        </p>
        <dl className="kv">
          <dt className="label">当前生效</dt>
          <dd className="mono">
            {models.error
              ? '读取失败'
              : models.data
                ? `${models.data.default.provider} / ${models.data.default.model}`
                : '读取中…'}
          </dd>
        </dl>
        <div className="inline-actions">
          <Button onClick={runTest} disabled={busy}>
            {busy ? '测试中…' : '测试本项目模型'}
          </Button>
        </div>
      </Panel>

      <Panel title="运行">
        <fieldset className="disabled-set" disabled>
          <div className="row3">
            <Field label="最大并行运行" hint="M1 可用">
              <input value="2" readOnly />
            </Field>
            <Field label="锁超时（秒）" hint="M1 可用">
              <input value="600" readOnly />
            </Field>
            <Field label="返工上限" hint="M1 可用">
              <input value="3" readOnly />
            </Field>
          </div>
        </fieldset>
        <p className="hint disabled-hint">M0 没有调度器，这三项现在改了也不会生效，等 M1。</p>
      </Panel>
    </>
  )
}
