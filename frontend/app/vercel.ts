import { routes, type VercelConfig } from '@vercel/config/v1';

const backendOrigin = (process.env['FLOWDESK_BACKEND_URL'] || 'https://backend-pendiente.invalid')
  .trim()
  .replace(/\/+$/, '');

export const config: VercelConfig = {
  buildCommand: 'npm run build',
  outputDirectory: 'dist/app/browser',
  headers: [
    routes.header('/administracion-flowdesk/(.*)', [
      { key: 'X-Robots-Tag', value: 'noindex, nofollow, noarchive' },
    ]),
    routes.header('/(.*)', [
      {
        key: 'Content-Security-Policy',
        value:
          "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
      },
      { key: 'X-Frame-Options', value: 'DENY' },
      { key: 'X-Content-Type-Options', value: 'nosniff' },
      { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
      { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=()' },
      { key: 'Strict-Transport-Security', value: 'max-age=31536000; includeSubDomains' },
    ]),
  ],
  rewrites: [
    routes.rewrite('/health', `${backendOrigin}/health`),
    routes.rewrite('/api/:path*', `${backendOrigin}/api/:path*`),
    routes.rewrite('/:path*', '/index.html'),
  ],
};
