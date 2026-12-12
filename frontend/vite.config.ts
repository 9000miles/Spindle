import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  // 用 loadEnv 而非 process.env：类型检查环境没有 Node 的 process 定义，且它同样读 shell 注入的 SPINDLE_* 变量
  const env = loadEnv(mode, '.', 'SPINDLE_')
  // 开发时把 /api 转给本机后端，前端代码里不用写死端口
  // 端口可用环境变量覆盖（SPINDLE_FRONT_PORT / SPINDLE_API_PORT），供 QA 沙盒等隔离场景用；
  // 不设时保持主区默认 5173 / 8765 不变。
  const frontPort = Number(env.SPINDLE_FRONT_PORT ?? 5173)
  const apiPort = env.SPINDLE_API_PORT ?? '8765'

  return {
    plugins: [react()],
    server: {
      port: frontPort,
      proxy: {
        '/api': {
          target: `http://127.0.0.1:${apiPort}`,
          changeOrigin: false,
        },
      },
    },
  }
})
