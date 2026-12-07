import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 开发时把 /api 转给本机后端，前端代码里不用写死端口
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8765',
        changeOrigin: false,
      },
    },
  },
})
