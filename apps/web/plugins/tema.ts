// Tema de cada usuário (M-235, 02/12/2026): põe a cor no <html data-tema="id"> já no HTML do
// servidor (sem piscar), pelo cookie davinci_tema; o usuário vem do middleware auth.global, e
// o atributo é calculado na hora de desenhar (computed), depois dele. No navegador, logado,
// depois de hidratar e ao entrar, o GET /api/settings confirma e corrige. Login, tela pública,
// cookie inválido ou de outro usuário: Azul. Ver composables/useTema.ts.
//
// "Depois de hidratar" é o app:suspense:resolve, não o app:mounted: o app:mounted vem logo
// depois do mount, com o layout (componente assíncrono) ainda hidratando. Se o GET voltasse
// antes do pedaço do layout chegar (cache frio, rede lenta), o tema mudaria no meio da
// hidratação, e em produção o Vue não corrige a class: o `dark` do servidor ficava (ou
// faltava) no menu e na barra, com a engrenagem e o cookie marcando o outro valor.
//
// O <html> nunca recebe `dark` (a lua de antes saiu): o Noite escurece só o menu lateral e a
// barra de cima (layouts/default.vue). A preferência velha `theme` do navegador não vira Noite.
import { watch } from 'vue'

export default defineNuxtPlugin((nuxtApp) => {
  const tema = useTema()
  if (import.meta.server) {
    tema.iniciar(useCookie<string | null>(TEMA_COOKIE, { decode: (v) => v, readonly: true }).value)
  }
  useHead({ htmlAttrs: { 'data-tema': tema.cor } })

  if (import.meta.client) {
    try {
      localStorage.removeItem('theme')
    } catch {
      // Navegador sem localStorage: não tinha nada guardado.
    }
    const auth = useAuthStore()
    let hidratado = false
    nuxtApp.hooks.hookOnce('app:suspense:resolve', () => {
      hidratado = true
      void tema.confirmar()
    })
    // "Ao entrar": o login troca o usuário sem recarregar a página.
    watch(
      () => (auth.user?.status === 'active' ? auth.user.id : null),
      (id, antes) => {
        if (hidratado && id && id !== antes) void tema.confirmar()
      },
    )
  }
})
