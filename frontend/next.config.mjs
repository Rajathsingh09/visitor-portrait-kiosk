const apiOrigin = (process.env.KIOSK_API_ORIGIN || "http://127.0.0.1:8801").replace(/\/$/, "");
const uploadOrigin = (process.env.KIOSK_UPLOAD_ORIGIN || "http://127.0.0.1:3100").replace(/\/$/, "");

export default {
  distDir: process.env.KIOSK_NEXT_DIST_DIR || ".next",
  devIndicators: false,
  // NetworkManager may need time to associate, acquire an address, or restore the previous network.
  experimental: { proxyTimeout: 75000 },
  async rewrites() {
    return [
      { source: "/api/kiosk/:path*", destination: `${apiOrigin}/api/kiosk/:path*` },
      { source: "/api/upload/:path*", destination: `${uploadOrigin}/:path*` },
    ];
  },
};
