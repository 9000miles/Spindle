import { useEffect, type RefObject } from 'react'

/**
 * 浮层的通用关闭手势：Escape 键，以及（给了 root 时）点击 root 以外的位置。
 *
 * 监听 document 而非浮层节点本身，焦点在浮层外也能关；root 只用于判断「点在外面」。
 */
export function useDismiss(
  onDismiss: () => void,
  options: { active?: boolean; root?: RefObject<HTMLElement | null> } = {},
): void {
  const { active = true, root } = options

  useEffect(() => {
    if (!active) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onDismiss()
    }
    const onPointerDown = (event: MouseEvent) => {
      if (root && !root.current?.contains(event.target as Node)) onDismiss()
    }
    document.addEventListener('keydown', onKeyDown)
    if (root) document.addEventListener('mousedown', onPointerDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.removeEventListener('mousedown', onPointerDown)
    }
  }, [active, onDismiss, root])
}
