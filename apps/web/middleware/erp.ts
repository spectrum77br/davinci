// O ERP completo e a consulta operacional de Pedidos têm autorizações distintas no servidor.
export const ERP_SO_MOVIMENTACAO = ['/erp-produtos']
export const ERP_SO_PEDIDOS = ['/erp-pedidos']

// 09/12/2026 (Marco: "retire daí, não faz sentido"): a Operação saiu de dentro de Pedidos e é só a tela
// Controle de Estoque. O link antigo (?aba=operacao&subaba=…&data_inicio=…&data_fim=…&pedido=…) vira o
// atalho que ela já lia (?aba=pedidos|envios, com as mesmas datas e o mesmo pedido).
export function controleDoLinkAntigo(query: Record<string, unknown> = {}) {
  const sub = query.subaba === 'estoque' || query.subaba === 'envios' ? query.subaba : 'pedidos'
  const saida: Record<string, string> = sub === 'estoque' ? {} : { aba: sub }
  for (const chave of ['data_inicio', 'data_fim', 'pedido']) {
    const valor = query[chave]
    if (typeof valor === 'string' && valor) saida[chave] = valor
  }
  return { path: '/controle-estoque', query: saida }
}

// 10/12/2026 (Eduardo: "controle de estoque vamos tirar, vai ficar so pedidos"): o pessoal de estoque que não é
// administrador e já vem com erp_pedidos (Controle de Estoque "ver" + tag; services/erp_acesso.ve_pedidos) trabalha
// na tela Pedidos do ERP e não tem mais o Controle de Estoque. Enquanto o servidor não manda erp_pedidos, nada muda.
export function pedidosNoLugarDoControle(u: any) {
  return u?.status === 'active' && u.role !== 'admin' && u.erp_pedidos === true
    && u.permissions?.controle_estoque?.view === true
}

export default defineNuxtRouteMiddleware((to) => {
  const auth = useAuthStore()
  const u = auth.user
  if (!u) return navigateTo('/login')
  if (u.status !== 'active') return navigateTo('/403')
  const host = typeof useRequestURL === 'function' ? useRequestURL().hostname : ''
  const portalEstoque = /^(?:www\.)?gestaoestoque\.com$/i.test(host)
  if (to.path === '/erp-pedidos') {
    const opera = u.role === 'admin' || u.permissions?.controle_estoque?.view === true
    const novaTela = pedidosNoLugarDoControle(u)
    // 10/12/2026: quem já está na tela nova abre o Pedidos mesmo com o link antigo da aba Operação.
    if (opera && !novaTela && to.query?.aba === 'operacao') return navigateTo(controleDoLinkAntigo(to.query))
    // Quem tem tabela em Pedidos: o completo (fora do portal de estoque), a equipe de estoque e a consulta.
    if ((u.erp === true && !portalEstoque) || u.erp_pedidos_estoque === true || novaTela) return
    // M-959 (16/12/2026): e quem tem só a subaba Devolução (a linha Devoluções dos grupos). M-1015 (17/12/2026): ou só a
    // subaba Manutenção (a linha Manutenção dos grupos).
    if (!portalEstoque && (u.erp_pedidos === true || u.erp_devolucao === true || u.erp_manutencao === true) && ERP_SO_PEDIDOS.includes(to.path)) return
    // Sem tabela aqui (o administrador fora do ERP, o operador sem tag): a tela dele é o Controle de Estoque.
    return navigateTo(opera ? '/controle-estoque' : '/403')
  }
  if (u.erp === true) return
  if ((u.erp_movimentacao === true || u.erp_produtos === true || u.erp_anuncios === true) && ERP_SO_MOVIMENTACAO.includes(to.path)) return
  return navigateTo('/403')
})
