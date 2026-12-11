import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 开发时把 /api 转给本机后端，前端代码里不用写死端口
// 端口可用环境变量覆盖（SPINDLE_FRONT_PORT / SPINDLE_API_PORT），供 QA 沙盒等隔离场景用；
// 不设时保持主区默认 5173 / 8765 不变。
const frontPort = Number(process.env.SPINDLE_FRONT_PORT ?? 5173)
const apiPort = process.env.SPINDLE_API_PORT ?? '8765'

export default defineConfig({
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
})
