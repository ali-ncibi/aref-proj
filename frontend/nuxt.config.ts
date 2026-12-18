declare const process: { env: Record<string, string | undefined> }

const missing: string[] = []

function read(name: string): string {
  const value = process.env[name] ?? ''
  if (!value) missing.push(name)
  return value
}

export default defineNuxtConfig({
  compatibilityDate: '2026-12-01',

  ssr: false,

  modules: ['@nuxt/ui'],

  css: ['~/assets/css/main.css'],

  devtools: { enabled: false },

  runtimeConfig: {
    public: {
      citationMaxNumber: Number(read('CITATION_MAX_NUMBER')),
      signedInCookie: read('SIGNED_IN_COOKIE'),
      pageSize: Number(read('PAGE_SIZE')),
      workerHealthInterval: Number(read('WORKER_HEALTH_INTERVAL')),
      pollInterval: Number(read('POLL_INTERVAL')),
      ingestPollInterval: Number(read('INGEST_POLL_INTERVAL')),
      agentDefaults: {
        temperature: Number(read('DEFAULT_TEMPERATURE')),
        maxTokens: Number(read('MAX_OUTPUT_TOKENS')),
        stepCap: Number(read('DEFAULT_STEP_CAP')),
      },
    },
  },

  hooks: {
    'nitro:build:before': () => {
      if (!missing.length) return
      throw new Error(
        `Missing ${missing.join(', ')} for the UI build. ` +
          'Copy .env.example to .env at the project root and set them.',
      )
    },
  },

  app: {
    head: {
      title: 'Aref',
      htmlAttrs: { lang: 'en' },
      meta: [{ name: 'viewport', content: 'width=device-width, initial-scale=1' }],
      link: [{ rel: 'icon', type: 'image/svg+xml', href: '/aref-icon.svg' }],
    },
  },

  nitro: {
    devProxy: {
      '/api': {
        target: 'http://127.0.0.1:8000/api',
        changeOrigin: true,
      },
    },
  },

  typescript: { strict: true },
})
