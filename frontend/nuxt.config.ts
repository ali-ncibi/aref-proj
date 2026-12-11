export default defineNuxtConfig({
  compatibilityDate: '2026-12-01',

  // The browser never talks to a Node server: nuxt generate writes plain files.
  ssr: false,

  modules: ['@nuxt/ui'],

  css: ['~/assets/css/main.css'],

  devtools: { enabled: false },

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
