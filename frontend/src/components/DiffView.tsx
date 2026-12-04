export default function DiffView({ diff }: { diff: string }) {
  if (!diff.trim()) {
    return (
      <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-500">
        没有文件差异。
      </div>
    )
  }

  return (
    <pre className="max-h-[32rem] overflow-auto rounded-xl border border-slate-800 bg-slate-950 p-4 text-xs leading-6 text-slate-200">
      {diff.split('\n').map((line, index) => {
        let className = 'text-slate-300'
        if (line.startsWith('+++') || line.startsWith('---')) {
          className = 'text-slate-400'
        } else if (line.startsWith('@@')) {
          className = 'text-cyan-300'
        } else if (line.startsWith('+')) {
          className = 'text-emerald-300'
        } else if (line.startsWith('-')) {
          className = 'text-rose-300'
        }
        return (
          <div key={`${index}-${line.slice(0, 12)}`} className={className}>
            {line || ' '}
          </div>
        )
      })}
    </pre>
  )
}
