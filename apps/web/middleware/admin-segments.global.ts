// M-496 (05/12/2026): a aba Segmentos saiu de Cadastros e a página dela foi apagada (a tabela
// segments fica: é o cadastro de Categoria de venda). Quem abrir o endereço antigo (favorito,
// link) vai para Cadastros › Cadastros › Categoria de venda, sem página de erro; sem permissão
// para ela, o 403 de sempre (middleware `permission` da página).
// Como o vue-router casava a página: sem diferença de maiúsculas e com ou sem a barra no fim.
export default defineNuxtRouteMiddleware((to) => {
  if (to.path.toLowerCase().replace(/\/+$/, '') !== '/admin/segments') return
  return navigateTo('/cadastros/categoria-venda', { replace: true })
})
