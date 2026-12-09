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

  // Operador de estoque: role != admin AND at least one stock_tag set
  // AND no other resource granted via permissions. The lock is meant
  // for "pure operators" — ground-floor users who only ever see the
  // /controle-estoque planilha. The moment the admin grants ANY other
  // permission (margem.view, tabela_precos.view, etc.) the user
  // becomes a supervisor and the lock no longer applies — they get
  // their tags inside /controle-estoque AND can navigate to the other
  // granted pages. The sidebar mirrors this decision so the menu also
  // expands for supervisors (see isOperator in AppSidebar.vue).
  const perms = (auth.user?.permissions ?? {}) as Record<string, { view?: boolean; edit?: boolean; delete?: boolean } | undefined>
  const hasOtherGrant = Object.entries(perms).some(
    ([key, val]) =>
      // estoque_produtos (05/12/2026) é só mais uma aba do Estoque: não vira supervisor.
      // erp_pedidos (09/12/2026), o Pedidos de consulta do pessoal de estoque, também não.
      key !== 'controle_estoque' && key !== 'estoque_produtos' && key !== 'erp_pedidos'
      && Boolean(val?.view || val?.edit || val?.delete),
  )
  // A tela do operador. 05/12/2026: com o Estoque e sem o Controle de Estoque, é o Estoque; e quem não tem o
  // Controle vê o /403 (antes o /403 voltava para o Controle, que mandava ao /403, sem fim).
  const temControle = perms.controle_estoque?.view === true
  const temEstoque = auth.user?.erp_movimentacao === true || auth.user?.erp_produtos === true
  // 09/12/2026: e quem só tem o Pedidos de consulta (erp_pedidos), o Pedidos.
  const temPedidos = auth.user?.erp_pedidos === true
  const telaDoOperador = temControle ? '/controle-estoque' : temEstoque ? '/erp-produtos' : temPedidos ? '/erp-pedidos' : '/controle-estoque'
  if (
    auth.isAuthenticated
    && auth.user?.status === 'active'
    && auth.user.role !== 'admin'
    && (auth.user.stock_tags?.length ?? 0) > 0
    && !hasOtherGrant
    && to.path !== '/controle-estoque'
    && !(temControle && to.path === '/nf-cadastros')
    // M-258: quem tem a aba Movimentação (erp_movimentacao) ou a Produtos (erp_produtos) também abre o Estoque.
    && !(temEstoque && to.path === '/erp-produtos')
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
