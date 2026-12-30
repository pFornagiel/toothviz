import { defineConfig, externalizeDepsPlugin } from "electron-vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import path from "path";
import { thirdPartyNotices } from "../frontend/thirdPartyNotices";

const frontendRoot = path.resolve(__dirname, "../frontend");
// Dev proxy fallback only. Electron uses window.desktop.backendBaseUrl (free port).
const backendPort = process.env.TOOTH_BACKEND_PORT ?? "17890";

export default defineConfig({
  main: {
    plugins: [externalizeDepsPlugin(), thirdPartyNotices()],
    build: {
      rollupOptions: {
        input: path.resolve(__dirname, "electron/main/index.ts"),
      },
    },
  },
  preload: {
    plugins: [externalizeDepsPlugin()],
    build: {
      rollupOptions: {
        input: path.resolve(__dirname, "electron/preload/index.ts"),
        // Sandboxed preloads must be CommonJS: an ESM build fails to run
        // ("sandboxed_renderer.bundle.js script failed to run") and
        // window.desktop never appears.
        output: {
          format: "cjs",
          entryFileNames: "[name].cjs",
        },
      },
    },
  },
  renderer: {
    root: frontendRoot,
    plugins: [react(), tailwindcss(), thirdPartyNotices()],
    resolve: {
      alias: {
        "@": path.resolve(frontendRoot, "src"),
      },
    },
    assetsInclude: ["**/*.svg", "**/*.csv"],
    server: {
      proxy: {
        "/storage": {
          target: `http://127.0.0.1:${backendPort}`,
          changeOrigin: true,
        },
        "/ws": {
          target: `ws://127.0.0.1:${backendPort}`,
          ws: true,
        },
      },
    },
    build: {
      outDir: path.resolve(frontendRoot, "dist"),
      emptyOutDir: true,
      rollupOptions: {
        input: path.resolve(frontendRoot, "index.html"),
      },
    },
  },
});
