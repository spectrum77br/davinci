// M-756 (achado da M-764, 12/12/2026): a lista de plataformas lida do cadastro só vale depois que o
// Vue termina de hidratar o HTML que veio do servidor (desenhado com a reserva). Antes disso o Vue
// não corrige `class` nem `title` e a aba marcada ou a dica ficariam erradas. Veja
// composables/usePlataformas.ts (esperarHidratacao). `enforce: 'pre'`: registra o gancho antes dos
// outros plugins, para um erro num deles não deixar a lista presa.
import { esperarHidratacao, hidratacaoTerminou } from '~/composables/usePlataformas'

export default defineNuxtPlugin({
  name: 'plataformas-hidratacao',
  enforce: 'pre',
  setup(nuxtApp) {
    // No Nuxt o navegador sempre começa hidratando; o `if` é só por segurança.
    if (!nuxtApp.isHydrating) return hidratacaoTerminou()
    const terminou = esperarHidratacao()
    nuxtApp.hooks.hookOnce('app:suspense:resolve', terminou)
    nuxtApp.hooks.hookOnce('app:error', terminou)
  },
})
