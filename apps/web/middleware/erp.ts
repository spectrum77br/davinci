// O ERP completo e a consulta operacional de Pedidos têm autorizações distintas no servidor.
export const ERP_SO_MOVIMENTACAO = ['/erp-produtos']
export const ERP_SO_PEDIDOS = ['/erp-pedidos']

export default defineNuxtRouteMiddleware((to) => {
  const auth = useAuthStore()
  const u = auth.user
  if (!u) return navigateTo('/login')
  if (u.status !== 'active') return navigateTo('/403')
  if (u.erp === true) return
  if (to.path === '/erp-pedidos' && (u.role === 'admin' || u.permissions?.controle_estoque?.view === true)) return
  if ((u.erp_movimentacao === true || u.erp_produtos === true) && ERP_SO_MOVIMENTACAO.includes(to.path)) return
  const host = typeof useRequestURL === 'function' ? useRequestURL().hostname : ''
  const portalEstoque = /^(?:www\.)?gestaoestoque\.com$/i.test(host)
  if (!portalEstoque && u.erp_pedidos === true && ERP_SO_PEDIDOS.includes(to.path)) return
  return navigateTo('/403')
})
