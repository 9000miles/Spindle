/** 数据加载：一个极简的 useAsync，够用就好，不引入请求库。 */
import { useCallback, useEffect, useRef, useState } from 'react'

export interface AsyncState<T> {
  data: T | null
  error: unknown
  loading: boolean
  reload: () => void
}

export function useAsync<T>(loader: () => Promise<T>, deps: unknown[]): AsyncState<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [loading, setLoading] = useState(true)
  const [tick, setTick] = useState(0)

  const reload = useCallback(() => setTick((value) => value + 1), [])

  // 记录上次的依赖键：换依赖要清旧数据（防 A 顶着 B 的标题），同依赖 reload 保留旧数据（防闪空）。
  const depsKeyRef = useRef('')
  const depsKey = JSON.stringify(deps)

  useEffect(() => {
    let alive = true
    if (depsKeyRef.current !== depsKey) {
      setData(null)
      depsKeyRef.current = depsKey
    }
    setLoading(true)
    setError(null)
    loader()
      .then((value) => {
        if (alive) setData(value)
      })
      .catch((cause) => {
        if (alive) setError(cause)
      })
      .finally(() => {
        if (alive) setLoading(false)
      })
    return () => {
      alive = false
    }
    // loader 每次渲染都是新函数，只按调用方给的 deps 重跑；depsKeyRef 无需入依赖。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick, depsKey])

  return { data, error, loading, reload }
}
