import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// 화면 HTML은 Django(templates/app.html)가 내려주고, 여기서는 JS만 만든다.
export default defineConfig({
  plugins: [react()],
  base: '/static/',
  server: {
    host: true,
    port: 5173,
    strictPort: true,
    // Windows 폴더를 Docker에 연결하면 변경 알림이 오지 않아 직접 확인한다.
    watch: { usePolling: true, interval: 500 },
  },
  build: {
    outDir: 'dist',
    manifest: 'manifest.json',
    rollupOptions: { input: 'src/main.jsx' },
  },
});
