export default defineNuxtRouteMiddleware((to) => {
  const url = useRequestURL()
  const host = url.hostname.toLowerCase()
  if (host !== 'gestaoestoque.com' && !host.endsWith('.gestaoestoque.com')) return

  const { user } = useAuthStore()
  const podeAbrirPedidos = user?.status === 'active' && (user.role === 'admin' || user.permissions?.controle_estoque?.view === true)
  if (to.path === '/erp-pedidos' && podeAbrirPedidos) return

  // O Upload NF migrou para o Faturador; neste portal a página exibe só essa aba.
  if (to.path === '/nf-cadastros') {
    if (user?.role === 'admin' || user?.permissions?.controle_estoque?.view === true) return
  }

  // /403: quem não tem o Controle de Estoque para ali (sem ele, o desvio não teria fim).
  const allowedPrefixes = ['/controle-estoque', '/403', '/login', '/pending-approval', '/privacidade', '/exclusao-de-dados']
  if (allowedPrefixes.some((p) => to.path === p || to.path.startsWith(p + '/'))) return

  return navigateTo(podeAbrirPedidos ? '/erp-pedidos' : '/403')
})
