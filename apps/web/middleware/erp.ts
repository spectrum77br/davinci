// Produtos 2 e Pedidos 2 (tabelas do DaVinci ERP dentro do DaVinci): só quem o /me devolve com
// `erp: true`, o mesmo portão do /erp (services/erp_acesso; 23/11/2026: thorfinn, heisenberg e
// harry potter). A API do ERP também recusa os outros no Caddy (forward_auth).
// M-258 (02/12/2026): o Estoque (/erp-produtos) também abre para quem vem com `erp_movimentacao: true`
// (só a aba Movimentação, das suas tags); o Pedidos (/erp-pedidos), não. 05/12/2026: e para quem vem com
// `erp_produtos: true` (a aba Produtos só para consultar, permissão estoque_produtos).
// 09/12/2026 (Marco, os grupos de Cadastros › Usuários grupos): o Pedidos (/erp-pedidos) também abre
// para quem vem com `erp_pedidos: true` (só consulta, a permissão erp_pedidos de quem não é administrador).
export const ERP_SO_MOVIMENTACAO = ['/erp-produtos']
export const ERP_SO_PEDIDOS = ['/erp-pedidos']

export default defineNuxtRouteMiddleware((to) => {
  const auth = useAuthStore()
  const u = auth.user
  if (!u) return navigateTo('/login')
  if (u.erp === true) return
  if ((u.erp_movimentacao === true || u.erp_produtos === true) && ERP_SO_MOVIMENTACAO.includes(to.path)) return
  if (u.erp_pedidos === true && ERP_SO_PEDIDOS.includes(to.path)) return
  return navigateTo('/403')
})
