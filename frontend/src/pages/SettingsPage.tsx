/** 全局设置：模型三级配置（M0 只读展示 + 连通性测试）。 */
import { useState } from 'react'
import { api, type ModelTestResult } from '../api'
import { useAsync } from '../components/useAsync'
import { useDebug } from '../components/useDebug'
import { Button, ErrorNote, Panel, StatusDot } from '../components/ui'
import { Shell } from '../components/shell'
import './settings.css'

export default function SettingsPage() {
  const { data, error, loading, reload } = useAsync(() => api.getModels(), [])
  const [test, setTest] = useState<ModelTestResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [testError, setTestError] = useState<unknown>(null)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<unknown>(null)
  const { debug, setDebug } = useDebug()

  // 供应商与模型都来自配置，前端不内置模型清单；切换只改全局 default。
  const availableModels: Array<{ provider: string; model: string }> = data
    ? data.providers.flatMap((provider) =>
        provider.models.map((model) => ({ provider: provider.name, model })),
      )
    : []

  async function switchModel(provider: string, model: string) {
    setSaving(true)
    setSaveError(null)
    try {
      await api.updateDefaultModel(provider, model)
      // 切换模型后旧测试结果不再对应当前模型，立即清掉避免误导
      setTest(null)
      setTestError(null)
      await reload()
    } catch (cause) {
      setSaveError(cause)
    } finally {
      setSaving(false)
    }
  }

  async function runTest() {
    setBusy(true)
    setTestError(null)
    try {
      setTest(await api.testModel())
    } catch (cause) {
      setTestError(cause)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Shell>
      <header className="page-head">
        <div>
          <span className="label">全局</span>
          <h1 className="page-title">设置</h1>
        </div>
        <div className="page-actions">
          <Button onClick={reload}>刷新</Button>
          <Button variant="primary" onClick={runTest} disabled={busy}>
            {busy ? '测试中…' : '测试默认模型'}
          </Button>
        </div>
      </header>

      <ErrorNote error={error ?? testError ?? saveError} />

      {test ? (
        <p className={test.ok ? 'note note-ok' : 'note note-bad'}>
          {test.ok
            ? `连通正常（${test.provider} / ${test.model}，${test.elapsed_ms} ms）`
            : `连接失败：${test.error ?? '未知原因'}`}
        </p>
      ) : null}

      {loading && !data ? (
        <p className="empty">载入中…</p>
      ) : data ? (
        <>
          <Panel title="默认模型">
            <p className="hint">
              当前：<code className="mono">{data.default.provider} / {data.default.model}</code>
            </p>
            <div className="model-switch">
              {availableModels.length === 0 ? (
                <p className="empty">工作区配置里没有可用模型</p>
              ) : (
                availableModels.map((item) => {
                  const active =
                    item.provider === data.default.provider && item.model === data.default.model
                  return (
                    <button
                      key={`${item.provider}/${item.model}`}
                      type="button"
                      className={`model-option${active ? ' active' : ''}`}
                      disabled={saving || active}
                      onClick={() => switchModel(item.provider, item.model)}
                    >
                      {item.model}
                    </button>
                  )
                })
              )}
            </div>
            <p className="hint disabled-hint">
              切换后新任务使用所选模型；已有任务不受影响。列表来自工作区配置。
            </p>
          </Panel>

          <Panel title="供应商" flush>
            <table className="table">
              <thead>
                <tr>
                  <th>名称</th>
                  <th>地址</th>
                  <th>可用模型</th>
                  <th>密钥</th>
                </tr>
              </thead>
              <tbody>
                {data.providers.map((provider) => (
                  <tr key={provider.name}>
                    <td className="mono">{provider.name}</td>
                    <td className="mono dim">{provider.base_url}</td>
                    <td className="mono dim">{provider.models.join(', ') || '—'}</td>
                    <td>
                      <StatusDot status={provider.has_key ? 'valid' : 'missing'} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Panel>

          <Panel title="工作区">
            <p className="hint">
              配置文件是工作区根下的 <code className="mono">settings.yaml</code>，已被 Git 忽略。
              密钥只存在这里，不写进代码、不打日志、不经接口返回。
            </p>
            <p className="hint disabled-hint">
              更改工作区根目录：启动时由 <code className="mono">SPINDLE_HOME</code> 决定，M1 再做运行时切换。
            </p>
          </Panel>

          <Panel title="界面">
            <label className="debug-toggle">
              <input
                type="checkbox"
                checked={debug}
                onChange={(event) => setDebug(event.target.checked)}
              />
              调试模式
            </label>
            <p className="hint disabled-hint">
              打开后显示仅调试可见的内容（如上下文压缩卡片）；只影响显示，不改动后台行为。
            </p>
          </Panel>
        </>
      ) : null}
    </Shell>
  )
}
