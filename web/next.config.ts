import type { NextConfig } from "next";

// The browser only talks to this site. Next passes /api on to the Python server, so the session cookie stays first-party.
const api = process.env.API_URL ?? "http://localhost:8000";

const config: NextConfig = {
  output: "standalone",
  outputFileTracingRoot: import.meta.dirname,
  poweredByHeader: false,
  compress: false, // compression would hold back the answer while it is being written
  // Next holds request bodies to 10 MB unless told otherwise. A little above the API's own limit, which gives the message.
  experimental: { proxyTimeout: 180_000, proxyClientMaxBodySize: `${Number(process.env.MAX_UPLOAD_MB ?? 100) + 5}mb` },
  rewrites: async () => [{ source: "/api/:path*", destination: `${api}/api/:path*` }],
  headers: async () => [
    {
      source: "/((?!api).*)",
      headers: [
        { key: "X-Frame-Options", value: "DENY" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "same-origin" },
      ],
    },
  ],
};
export default config;
