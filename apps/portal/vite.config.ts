import { defineConfig } from "vite";

// JSX is compiled by the bundler from tsconfig ("jsx": "react-jsx").
// In development the api is proxied under /api, as nginx does in the image.
export default defineConfig({
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: process.env.API_PROXY_TARGET ?? "http://localhost:8000",
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
});
