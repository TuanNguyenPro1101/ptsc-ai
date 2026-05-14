import path from 'path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const publicDemoBuild = String(process.env.VITE_PUBLIC_DEMO_MODE || '').trim().toLowerCase() === 'true'
const buildOutDir = String(process.env.VITE_BUILD_OUT_DIR || 'dist').trim() || 'dist'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    allowedHosts: ['.trycloudflare.com', 'localhost', '127.0.0.1'],
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8010',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: buildOutDir,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return;
          if (id.includes('recharts')) return 'vendor-recharts';
          return undefined;
        },
      },
    },
  },
  resolve: {
    alias: [
      { find: '@', replacement: path.resolve(__dirname, 'src') },
      ...(publicDemoBuild ? [
        {
          find: /^\.\/LogsViewEntry$/,
          replacement: path.resolve(__dirname, 'src/components/LogsViewEntry.public.tsx'),
        },
        {
          find: /^\.\/TaskCardEntry$/,
          replacement: path.resolve(__dirname, 'src/components/TaskCardEntry.public.tsx'),
        },
      ] : []),
    ],
  }
})
