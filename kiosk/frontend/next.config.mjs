const apiOrigin = process.env.KIOSK_API_ORIGIN || "http://127.0.0.1:8791";

export default {
  distDir: process.env.KIOSK_NEXT_DIST_DIR || ".next",
  async rewrites() {
    return [
      { source: "/api/kiosk/:path*", destination: `${apiOrigin}/api/kiosk/:path*` },
    ];
  },
};
