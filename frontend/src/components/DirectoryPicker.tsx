import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, errorMessage } from '../api'
import type { DirectoryListing } from '../types'

interface Props {
  title?: string
  onSelect: (path: string) => void
  onClose: () => void
}

export default function DirectoryPicker({ title = '选择项目目录', onSelect, onClose }: Props) {
  const [path, setPath] = useState<string | null>(null)
  const query = useQuery({
    queryKey: ['directories', path],
    queryFn: () => {
      const suffix = path ? `?path=${encodeURIComponent(path)}` : ''
      return api<DirectoryListing>(`/fs/directories${suffix}`)
    },
  })

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/40 p-4"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div className="flex max-h-[80vh] w-full max-w-2xl flex-col rounded-2xl bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">{title}</h2>
            <p className="mt-0.5 text-xs text-slate-500">只显示目录，不读取文件内容。</p>
          </div>
          <button
            type="button"
            className="rounded-lg px-3 py-1.5 text-sm text-slate-500 hover:bg-slate-100"
            onClick={onClose}
          >
            关闭
          </button>
        </div>

        <div className="border-b border-slate-100 px-5 py-3">
          <div className="flex flex-wrap items-center gap-2">
            {query.data?.roots.map((root) => (
              <button
                key={root}
                type="button"
                className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-50"
                onClick={() => setPath(root)}
              >
                {root}
              </button>
            ))}
            {query.data?.parent && (
              <button
                type="button"
                className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-50"
                onClick={() => setPath(query.data?.parent ?? null)}
              >
                上一级
              </button>
            )}
          </div>
          <div className="mt-3 truncate rounded-lg bg-slate-50 px-3 py-2 font-mono text-xs text-slate-600">
            {query.data?.path ?? '正在读取…'}
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-auto px-3 py-3">
          {query.isPending && <p className="px-2 py-4 text-sm text-slate-500">正在读取目录…</p>}
          {query.isError && (
            <p className="px-2 py-4 text-sm text-rose-600">{errorMessage(query.error)}</p>
          )}
          {query.data && query.data.directories.length === 0 && (
            <p className="px-2 py-4 text-sm text-slate-500">当前目录没有可进入的子目录。</p>
          )}
          <ul className="space-y-1">
            {query.data?.directories.map((entry) => (
              <li key={entry.path}>
                <button
                  type="button"
                  className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm text-slate-700 hover:bg-slate-100"
                  onClick={() => setPath(entry.path)}
                >
                  <span className="truncate">{entry.name}</span>
                  <span className="ml-3 text-xs text-slate-400">进入</span>
                </button>
              </li>
            ))}
          </ul>
        </div>

        <div className="flex items-center justify-between border-t border-slate-200 px-5 py-4">
          <p className="text-xs text-slate-500">选择后只登记路径，不移动项目文件。</p>
          <button
            type="button"
            className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-40"
            disabled={!query.data}
            onClick={() => {
              if (query.data) onSelect(query.data.path)
            }}
          >
            使用当前目录
          </button>
        </div>
      </div>
    </div>
  )
}
