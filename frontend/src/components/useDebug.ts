/** 通用调试开关：localStorage 持久化，模块级订阅让设置页一勾选对话页立刻生效。 */
import { useEffect, useState } from 'react'

const KEY = 'spindle.debug'

function read(): boolean {
  // SSR/隐私模式读不到 localStorage 时按关闭处理
  if (typeof window === 'undefined') return false
  return window.localStorage.getItem(KEY) === '1'
}

let current = read()
const listeners = new Set<() => void>()

function emit() {
  for (const listener of listeners) listener()
}

function setDebug(value: boolean) {
  if (value === current) return
  current = value
  // 浏览器禁用存储时仍保留内存值，本次会话内开关依然可用
  if (typeof window !== 'undefined') {
    try { window.localStorage.setItem(KEY, value ? '1' : '0') } catch { /* 存储不可用只影响刷新后保留 */ }
  }
  emit()
}

export function useDebug() {
  const [debug, setLocal] = useState(current)
  useEffect(() => {
    setLocal(current)
    // 包一层箭头函数：React 的 Dispatch 签名带参数，不能直接当无参 listener 用
    const listener = () => setLocal(current)
    listeners.add(listener)
    return () => { listeners.delete(listener) }
  }, [])
  return {
    debug,
    setDebug,
    toggle: () => setDebug(!current),
  }
}
