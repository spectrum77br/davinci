export default defineNuxtRouteMiddleware((to) => {
  const url = useRequestURL()
  const host = url.hostname.toLowerCase()
  if (host !== 'gestaoestoque.com' && !host.endsWith('.gestaoestoque.com')) return

  const { user } = useAuthStore()
  const temControle = user?.status === 'active' && (user.role === 'admin' || user.permissions?.controle_estoque?.view === true)
  // 10/12/2026 (Eduardo: "controle de estoque vamos tirar, vai ficar so pedidos"; "temos um dominio que o pessoal
  // entra so nele o gestaoestoque"): o pessoal de estoque que já vem com erp_pedidos (não administrador, Controle de
  // Estoque "ver" + tag) entra aqui na tela Pedidos do ERP (/erp-pedidos, a moldura /erp?embed=1#orders/store), e o
  // Controle de Estoque sai do portal para ele. O administrador continua com o Controle de Estoque aqui, como antes.
  const novaTela = temControle && user?.role !== 'admin' && user?.erp_pedidos === true
  const casa = novaTela ? '/erp-pedidos' : '/controle-estoque'
  if (to.path === '/erp-pedidos' && temControle) return
  // 11/12/2026 (Eduardo: "não aparece a conferência de estoque para eles, que creio eu que já está em Estoque"): o
  // Estoque do ERP (/erp-produtos, a moldura /erp?embed=1#products: as abas Movimentação e Conferência, nas tags da
  // pessoa) abre também aqui para quem vem com o nível dele no /me (erp_movimentacao ou erp_produtos; nunca o
  // administrador, que não monta o ERP no portal). Com ele, a aba Gerente do Estoque (a página /gerente?area=estoque
  // num quadro dentro da moldura, M-718), como no app.
  const temEstoque = temControle && user?.role !== 'admin' && (user?.erp_movimentacao === true || user?.erp_produtos === true)
  if (temEstoque && to.path === '/erp-produtos') return
  // Eduardo 12/12/2026 ("é pra aparecer só movimentação em estoque pra eles"): o quadro do Gerente só com a caixinha
  // "Estoque — aba Gerente" do grupo (a mesma regra de lib/gerentes.ts, veOGerenteDoEstoque); sem ela, a casa dela.
  if (temEstoque && user?.permissions?.estoque_gerente?.view === true && /^\/gerente\/?$/.test(to.path) && to.query?.area === 'estoque') return

  // A página do ERP (/erp e /erp/assets/*) é do Caddy (o @erp_tela do bloco do portal): se ela chegou ao site, a
  // rota do Caddy não está no ar. Para no /403 em vez de abrir o site dentro da moldura dele mesmo.
  if (to.path === '/erp' || to.path.startsWith('/erp/')) return navigateTo('/403')

  // O Upload NF migrou para o Faturador; neste portal a página exibe só essa aba.
  // 11/12/2026 (Eduardo: "está aparecendo faturador para os estoques"): só o administrador e quem tem a tela
  // Faturador liberada no grupo (nf_faturador "ver", Cadastros › Usuários grupos). Ter só o Controle de Estoque não
  // abre mais: a pessoa volta para a casa dela (o pessoal de armazém, /erp-pedidos).
  if (to.path === '/nf-cadastros' && temControle) {
    if (user?.role === 'admin' || user?.permissions?.nf_faturador?.view === true) return
  }

  // /403: quem não tem o Controle de Estoque para ali (sem ele, o desvio não teria fim).
  if (/^\/controle-estoque\/?$/i.test(to.path)) return novaTela ? navigateTo('/erp-pedidos') : undefined
  const allowedPrefixes = ['/403', '/login', '/pending-approval', '/privacidade', '/exclusao-de-dados']
  if (allowedPrefixes.some((p) => to.path === p || to.path.startsWith(p + '/'))) return

  return navigateTo(temControle ? casa : '/403')
})
