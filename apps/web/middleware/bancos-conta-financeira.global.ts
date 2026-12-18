// M-1068 (Financeiro fase 1, 17/12/2026): a aba Banco (/bancos) saiu da primeira fileira de Cadastros
// e virou a aba Conta financeira de Cadastros › Cadastros › Financeiro. Quem abrir o endereço antigo
// (favorito, link) vai para lá, sem página de erro; a permissão é a mesma (middleware `admin` da
// página). Como o vue-router casava a página: sem diferença de maiúsculas e com ou sem a barra no fim.
export default defineNuxtRouteMiddleware((to) => {
  if (to.path.toLowerCase().replace(/\/+$/, '') !== '/bancos') return
  return navigateTo('/cadastros/financeiro-conta-financeira', { replace: true })
})
