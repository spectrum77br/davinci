export default defineNuxtRouteMiddleware(async (to) => {
  const auth = useAuthStore()
  if (!auth.fetched) {
    await auth.fetchMe()
  }

  const publicRoutes = ['/login', '/pending-approval', '/privacidade', '/exclusao-de-dados']
  const isPublic = publicRoutes.includes(to.path)

  if (!auth.isAuthenticated && !isPublic) {
    return navigateTo(`/login?next=${encodeURIComponent(to.fullPath)}`)
  }

  if (auth.isAuthenticated && to.path === '/login') {
    return navigateTo('/')
  }

  if (auth.isAuthenticated && auth.user?.status === 'pending' && to.path !== '/pending-approval') {
    return navigateTo('/pending-approval')
  }

  if (auth.isAuthenticated && auth.user?.status === 'active' && to.path === '/pending-approval') {
    return navigateTo('/')
  }

  // Operadores sem outros módulos começam pela sua tela de trabalho.
  const perms = (auth.user?.permissions ?? {}) as Record<string, { view?: boolean; edit?: boolean; delete?: boolean } | undefined>
  const hasOtherGrant = Object.entries(perms).some(
    ([key, val]) =>
      // estoque_produtos (05/12/2026) é só mais uma aba do Estoque: não vira supervisor.
      // erp_pedidos (09/12/2026), o Pedidos de consulta do pessoal de estoque, também não. Nem a Manutenção dele, que
      // tinha a mesma chave até a M-1015 (17/12/2026: pedidos_manutencao).
      // estoque_gerente (Eduardo 12/12/2026), a aba Gerente do Estoque, também não.
      // tabela_precos_tarefas (M-823, 13/12/2026): saiu do cadastro de grupos e não abre mais nada
      // (o Gerente é só do administrador); gravada e escondida, não pode tirar ninguém do operador.
      key !== 'controle_estoque' && key !== 'estoque_produtos' && key !== 'erp_pedidos' && key !== 'pedidos_manutencao' && key !== 'estoque_gerente'
      && key !== 'tabela_precos_tarefas'
      // M-959 e M-962: as subabas do Atendimento pelo grupo, também não.
      && !/^atendimento_(caixa|metricas|redes|zap)$/.test(key)
      && Boolean(val?.view || val?.edit || val?.delete),
  )
  const temControle = perms.controle_estoque?.view === true
  const temEstoque = auth.user?.erp_movimentacao === true || auth.user?.erp_produtos === true
  const temOperacao = auth.user?.status === 'active' && (auth.user.role === 'admin' || temControle)
  const host = typeof useRequestURL === 'function' ? useRequestURL().hostname : ''
  const portalEstoque = /^(?:www\.)?gestaoestoque\.com$/i.test(host)
  // M-724: o Pedidos de consulta (erp_pedidos) abre a tela Pedidos (o Gerente dela é só do administrador desde a M-823).
  // M-959: ou só a subaba Devolução dela (erp_devolucao). M-1015: ou só a subaba Manutenção (erp_manutencao).
  const temPedidosConsulta = !portalEstoque && (auth.user?.erp_pedidos === true || auth.user?.erp_devolucao === true || auth.user?.erp_manutencao === true)
  const temPedidos = temOperacao || temPedidosConsulta
  // 10/12/2026 (Eduardo: "controle de estoque vamos tirar, vai ficar so pedidos"; "para amanha ja trabalharem no
  // sistema novo"): o pessoal de estoque que já vem com erp_pedidos (não administrador, Controle de Estoque "ver" +
  // tag; services/erp_acesso.ve_pedidos) trabalha na tela Pedidos do ERP. O Controle de Estoque sai para ele em
  // qualquer domínio, mesmo para quem tem outros módulos (o favorito antigo abre o Pedidos). Sem erp_pedidos no /me
  // (o servidor de antes), tudo como era.
  const novaTela = auth.user?.status === 'active' && auth.user.role !== 'admin' && temControle
    && auth.user?.erp_pedidos === true
  if (auth.isAuthenticated && novaTela && /^\/controle-estoque\/?$/i.test(to.path)) {
    return navigateTo('/erp-pedidos')
  }
  const telaDoOperador = novaTela ? '/erp-pedidos' : temOperacao ? '/controle-estoque' : temEstoque ? '/erp-produtos' : temPedidos ? '/erp-pedidos' : '/403'
  if (
    auth.isAuthenticated
    && auth.user?.status === 'active'
    && auth.user.role !== 'admin'
    && (auth.user.stock_tags?.length ?? 0) > 0
    && !hasOtherGrant
    && !/^\/controle-estoque\/?$/i.test(to.path)
    // 11/12/2026 (Eduardo: "está aparecendo faturador para os estoques"): saiu daqui a exceção do /nf-cadastros
    // (o Upload NF de quem só tem o Controle de Estoque). O Faturador é do administrador e de quem tem a tela
    // liberada no grupo (nf_faturador), e essa pessoa já não cai neste desvio (hasOtherGrant).
    // M-258: quem tem a aba Movimentação (erp_movimentacao) ou a Produtos (erp_produtos) também abre o Estoque.
    && !(temEstoque && to.path === '/erp-produtos')
    // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador. Saiu daqui a exceção do /gerente (o quadro do
    // Gerente do Estoque com a caixinha e o da Pedidos do Pedidos de consulta, M-718/M-724): quem não é
    // administrador e abre /gerente vai para a tela dele, como qualquer outro endereço.
    && !(temPedidos && to.path === '/erp-pedidos')
    && !(!temControle && to.path === '/403')
    && !to.path.startsWith('/login')
  ) {
    return navigateTo(telaDoOperador)
  }

  // 27/11/2026 (M-118): saiu o desvio de primeiro acesso para /onboarding
  // (e a consulta ao Dashboard que ele fazia). A página / agora só redireciona para
  // /tarefas (pages/index.vue), depois das regras acima.
})
