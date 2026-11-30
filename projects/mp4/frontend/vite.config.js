import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const mp3Target = command === "serve" && /^https?:\/\//.test(env.VITE_API_BASE_URL ?? "")
    ? env.VITE_API_BASE_URL
    : null;
  return {
    define: mp3Target ? { "import.meta.env.VITE_API_BASE_URL": JSON.stringify("") } : {},
    server: {
      proxy: {
        ...(mp3Target ? { "/api/v1/": { target: mp3Target, changeOrigin: true } } : {}),
        "^/api/atelier$": {
          target: env.MP1_WORKSHOP_URL || "http://127.0.0.1:8090",
          changeOrigin: true,
          proxyTimeout: 4_000,
          rewrite: () => "/api/factory",
          bypass: (request) => request.method === "GET" ? undefined : false,
        },
      },
    },
  };
});
