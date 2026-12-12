<script setup lang="ts">
definePageMeta({
  middleware: [
    'permission',
    // M-797 (11/12/2026, regra do dono: "o Gerente é a 1ª aba e é ela que abre ao entrar"): /pricing
    // abre no Gerente — nas Tarefas para quem as vê (administrador, ou tabela_precos +
    // tabela_precos_tarefas, o verTarefas de [tab].vue) e, senão, no Resumo. Quem não tem
    // tabela_precos continua desviado pelo middleware de [tab].vue (Faturamento, senão Conferência).
    // Com ?dept= (ou outra query) é o link de Vendas de antes: vai para /pricing/tabela levando a
    // query. O desvio TROCA a entrada (replace), como pages/cadastros/index.vue: o menu Vendas
    // aponta para /pricing, e o Voltar do navegador não pode cair de novo aqui.
    (to) => {
      const u = useAuthStore().user
      const pode = (r: 'tabela_precos' | 'tabela_precos_tarefas') => u?.permissions?.[r]?.view === true
      const path = Object.keys(to.query).length
        ? '/pricing/tabela'
        : u?.role === 'admin' || (pode('tabela_precos') && pode('tabela_precos_tarefas'))
          ? '/pricing/tarefas'
          : '/pricing/resumo'
      return navigateTo({ path, query: to.query, hash: to.hash }, { replace: true })
    },
  ],
  // Igual a /pricing/[tab] (13/11/2026): quem só tem Faturamento também
  // passa, e o redirecionamento acima o leva ao Faturamento pelo middleware
  // de [tab].vue. 04/12/2026: o mesmo para quem só tem a Conferência
  // (`marketing`), que vai para /pricing/conferencia.
  permissionAny: [
    { resource: 'tabela_precos', action: 'view' },
    { resource: 'faturamento', action: 'view' },
    { resource: 'marketing', action: 'view' },
  ],
})
</script>

<template><div /></template>
