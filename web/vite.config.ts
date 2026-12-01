import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the dashboard calls /api/*, which Vite forwards to the Express server.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    proxy: { "/api": process.env.API_PROXY ?? "http://127.0.0.1:4000" },
  },
});
