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
      key !== 'controle_estoque'
      && Boolean(val?.view || val?.edit || val?.delete),
  )
  if (
    auth.isAuthenticated
    && auth.user?.status === 'active'
    && auth.user.role !== 'admin'
    && (auth.user.stock_tags?.length ?? 0) > 0
    && !hasOtherGrant
    && to.path !== '/controle-estoque'
    // M-258: quem tem a aba Movimentação (erp_movimentacao) também abre o Estoque.
    && !(auth.user.erp_movimentacao === true && to.path === '/erp-produtos')
    && !to.path.startsWith('/login')
  ) {
    return navigateTo('/controle-estoque')
  }

  // 27/11/2026 (M-118): saiu o desvio de primeiro acesso para /onboarding
  // (e a consulta ao Dashboard que ele fazia). A página / agora só redireciona para
  // /tarefas (pages/index.vue), depois das regras acima.
})
