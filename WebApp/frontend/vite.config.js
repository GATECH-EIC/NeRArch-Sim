import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
// Relative base so the built assets load when served by FastAPI at "/".
export default defineConfig({
    plugins: [react()],
    base: "./",
    build: {
        outDir: "dist",
        emptyOutDir: true,
    },
    server: {
        port: 5173,
        proxy: {
            "/api": {
                target: "http://127.0.0.1:8000",
                changeOrigin: true,
                ws: true,
            },
        },
    },
});
