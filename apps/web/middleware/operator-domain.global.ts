// Operator-portal domain lock.
//
// When the request host is gestaoestoque.com (or www.), every path
// outside the controle-estoque flow gets redirected to /controle-estoque.
// This is independent of the role-based operator lock in auth.global.ts:
//
//   * auth.global.ts locks non-admins-with-stock-tags to /controle-estoque
//     on ANY host. (existing behavior)
//   * operator-domain.global.ts locks EVERY user — including admin — to
//     /controle-estoque when the host is gestaoestoque.com.
//
// Caddy already redirects gestaoestoque.com/ → /controle-estoque to spare
// the SPA boot for the root URL; this middleware catches direct hits on
// other paths (typed URL, stale bookmark).
export default defineNuxtRouteMiddleware((to) => {
  const url = useRequestURL()
  const host = url.hostname.toLowerCase()
  if (!host.endsWith('gestaoestoque.com')) return

  // O Upload NF migrou para o Faturador; neste portal a página exibe só essa aba.
  if (to.path === '/nf-cadastros') {
    const { user } = useAuthStore()
    if (user?.role === 'admin' || user?.permissions?.controle_estoque?.view === true) return
  }

  // /403: quem não tem o Controle de Estoque para ali (sem ele, o desvio não teria fim).
  const allowedPrefixes = ['/controle-estoque', '/403', '/login', '/pending-approval', '/privacidade', '/exclusao-de-dados']
  if (allowedPrefixes.some((p) => to.path === p || to.path.startsWith(p + '/'))) return

  return navigateTo('/controle-estoque')
})
