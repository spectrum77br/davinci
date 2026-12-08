// O ERP completo e a consulta operacional de Pedidos têm autorizações distintas no servidor.
export const ERP_SO_MOVIMENTACAO = ['/erp-produtos']

export default defineNuxtRouteMiddleware((to) => {
  const auth = useAuthStore()
  const u = auth.user
  if (!u) return navigateTo('/login')
  if (u.status !== 'active') return navigateTo('/403')
  if (u.erp === true) return
  if (to.path === '/erp-pedidos' && (u.role === 'admin' || u.permissions?.controle_estoque?.view === true)) return
  if ((u.erp_movimentacao === true || u.erp_produtos === true) && ERP_SO_MOVIMENTACAO.includes(to.path)) return
  return navigateTo('/403')
})
