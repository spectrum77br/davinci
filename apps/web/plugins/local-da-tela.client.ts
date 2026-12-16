// M-967 (16/12/2026): cada pedido à API diz de qual tela saiu (X-DaVinci-Local: menu › aba › subaba),
// para o Local do Histórico. O useApi põe o cabeçalho; aqui, a tela aberta é ligada a ele e os
// pedidos feitos direto no `fetch` também passam a levá-lo.
import { localDaTela } from '~/lib/localDaTela'
import { fetchComLocal, usarLocal } from '~/lib/localNoPedido'

export default defineNuxtPlugin(() => {
  const auth = useAuthStore()
  const router = useRouter()
  // O endereço do roteador, e não o useRoute: um pedido feito depois de um await não tem mais o Nuxt à mão.
  usarLocal(() => localDaTela(router.currentRoute.value, auth.user))
  window.fetch = fetchComLocal(window.fetch.bind(window), window.location.origin)
})
