export default defineNuxtConfig({
  compatibilityDate: '2026-05-05',
  devtools: { enabled: false },
  modules: [
    '@pinia/nuxt',
    '@vueuse/nuxt',
    '@nuxtjs/tailwindcss',
    '@nuxtjs/turnstile',
  ],
  css: ['~/assets/css/globals.css'],
  components: [
    { path: '~/components', pathPrefix: false, extensions: ['vue'] },
  ],
  typescript: {
    strict: true,
    typeCheck: false,
  },
  runtimeConfig: {
    // Server-only (SSR, middleware fetches). In prod set this to
    // http://api:8000 so SSR talks to the api container directly,
    // bypassing Traefik. In dev defaults to public apiUrl.
    apiUrlInternal: process.env.API_URL_INTERNAL || 'http://127.0.0.1:8000',
    turnstile: {
      secretKey: process.env.TURNSTILE_SECRET_KEY || '',
    },
    public: {
      // Client-visible. In prod set absolute origin (https://app.hadken.com).
      // In dev leave empty so $fetch hits same-origin and the routeRules proxy
      // forwards /api/** to the FastAPI backend (no CORS, no PNA).
      apiUrl: process.env.API_URL_PUBLIC ?? '',
      // Marketing module gate. Set NUXT_PUBLIC_ENABLE_MARKETING=true to show
      // the sidebar link. Default off so prod ignores it until the backend
      // (alembic + ENABLE_MARKETING) is also turned on.
      enableMarketing: process.env.NUXT_PUBLIC_ENABLE_MARKETING === 'true',
      turnstile: {
        siteKey: process.env.TURNSTILE_SITE_KEY || '',
      },
    },
  },
  turnstile: {
    siteKey: process.env.TURNSTILE_SITE_KEY || '',
  },
  nitro: {
    preset: 'node-server',
    devProxy: {
      '/api': {
        target: (process.env.API_URL_INTERNAL || 'http://127.0.0.1:8000') + '/api',
        changeOrigin: true,
      },
    },
  },
  routeRules: {
    '/api/**': { proxy: (process.env.API_URL_INTERNAL || 'http://127.0.0.1:8000') + '/api/**' },
    // 16/11/2026: o painel novo de Devoluções ficou algumas horas em
    // /devolucoes-novo antes de virar o /devolucoes — quem guardou o endereço
    // provisório cai no definitivo.
    '/devolucoes-novo': { redirect: '/devolucoes' },
    // M-148 (28/11/2026): Cadastros virou grupo de sub-abas, cada uma em /cadastros/<sub-aba>
    // (lib/navGroups, TABS_CADASTROS_GRUPO). Os endereços antigos levam à sub-aba; ao abrir o
    // endereço (favorito, link de fora) a query vai junto — a volta do login da Shopee cai em
    // /redes-sociais?shopee=… e chega a /cadastros/redes-sociais?shopee=…. /cadastros puro depende
    // de quem entra (a primeira sub-aba que a pessoa vê): é a página pages/cadastros/index.vue.
    '/marcas': { redirect: '/cadastros/marcas' },
    // M-857 (Prévia 152, 13/12/2026): a subaba E-mails do Cadastros › Atendimento saiu; o que ela
    // fazia está na janela do e-mail da Marcas x sites.
    '/email-padroes': { redirect: '/cadastros/marcas' },
    '/redes-sociais': { redirect: '/cadastros/redes-sociais' },
    '/cadastro-centro-custo': { redirect: '/cadastros/centro-custo' },
    '/cadastro-produtos': { redirect: '/cadastros/produtos-categoria' },
    // 08/12/2026: Configurações › Usuários e Permissões viraram Cadastros › Usuários e Usuários
    // grupos. /users/<id> (a página da pessoa) abre o Editar dela: pages/users/[id].vue.
    '/users': { redirect: '/usuarios' },
    '/permissoes': { redirect: '/usuarios-grupos' },
    // As duas ficaram umas horas (08/12/2026) como sub-abas do grupo Cadastros, nestes endereços.
    '/cadastros/usuarios': { redirect: '/usuarios' },
    '/cadastros/usuarios-grupos': { redirect: '/usuarios-grupos' },
    // M-968 (16/12/2026): Integrações › Histórico virou Cadastros › Usuários › Histórico. O antigo
    // /historico?ver=threema chega lá com a query e a página leva aos Envios (pages/usuarios-historico.vue).
    '/historico': { redirect: '/usuarios-historico' },
  },
  app: {
    head: {
      title: 'DaVinci',
      meta: [
        { charset: 'utf-8' },
        { name: 'viewport', content: 'width=device-width, initial-scale=1, viewport-fit=cover' },
      ],
      link: [
        { rel: 'icon', type: 'image/x-icon', href: '/favicon.ico' },
        { rel: 'icon', type: 'image/png', sizes: '32x32', href: '/icon-32.png' },
        { rel: 'icon', type: 'image/png', sizes: '16x16', href: '/icon-16.png' },
        { rel: 'apple-touch-icon', sizes: '180x180', href: '/icon-180.png' },
      ],
      htmlAttrs: { class: '' },
    },
  },
  tailwindcss: {
    cssPath: '~/assets/css/globals.css',
  },
})
