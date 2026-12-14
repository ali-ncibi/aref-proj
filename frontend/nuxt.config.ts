// The UI is a static build, so it cannot read the root .env at run time.
// `--dotenv ../.env` in the scripts puts that file in process.env before this
// file loads, and a Docker build passes the same values as build args. So the
// root .env stays the one source of the values the UI shares with the API.
declare const process: { env: Record<string, string | undefined> }

// The keys the UI shares with the API that have no value yet.
const missing: string[] = []

function read(name: string): string {
  const value = process.env[name] ?? ''
  if (!value) missing.push(name)
  return value
}

export default defineNuxtConfig({
  compatibilityDate: '2026-12-01',

  // The browser never talks to a Node server: nuxt generate writes plain files.
  ssr: false,

  modules: ['@nuxt/ui'],

  css: ['~/assets/css/main.css'],

  devtools: { enabled: false },

  runtimeConfig: {
    public: {
      // The largest number the model can put in a [n] citation.
      citationMaxNumber: Number(read('CITATION_MAX_NUMBER')),
      // The readable cookie the API sets after sign-in.
      signedInCookie: read('SIGNED_IN_COOKIE'),
      // Rows in one page of the admin lists.
      pageSize: Number(read('PAGE_SIZE')),
      // The health page polls as often as the worker writes its heartbeat.
      workerHealthInterval: Number(read('WORKER_HEALTH_INTERVAL')),
      // How often the UI asks again while a job runs, in milliseconds.
      pollInterval: Number(read('POLL_INTERVAL')),
      ingestPollInterval: Number(read('INGEST_POLL_INTERVAL')),
      // Values of a new agent version, as the API makes them.
      agentDefaults: {
        model: read('DEFAULT_MODEL'),
        temperature: Number(read('DEFAULT_TEMPERATURE')),
        maxTokens: Number(read('MAX_OUTPUT_TOKENS')),
        stepCap: Number(read('DEFAULT_STEP_CAP')),
      },
    },
  },

  hooks: {
    // Only a real build reaches this hook. `nuxt prepare` runs on install,
    // where a fresh clone has no root .env yet, so it must stay safe.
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

  // Same origin in production: the proxy serves /api. In development Nitro forwards it.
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
