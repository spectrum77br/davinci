<script setup lang="ts">
// M-148 (Harry 28/11/2026): Cadastros virou grupo de sub-abas e /cadastros puro não é mais tela.
// O endereço antigo (favoritos, links) abre como o clique em "Cadastros" no menu lateral: na aba
// de entrada (lib/navGroups; Categoria de venda) ou, para quem não a vê, na primeira sub-aba que a
// pessoa vê, em A–Z, mantendo a query. Quem não vê nenhuma cai no 403, como o middleware `permission`.
// A tela Cadastros de antes (fone, e-mail e servidor) é Lojas celular / e-mail / servidor
// (pages/cadastros/lojas.vue). M-755 (11/12/2026): elas subiram para a aba Contas
// (TABS_CADASTROS_CONTAS); quem não vê nenhuma tela do grupo vai à primeira da aba Contas que vê
// (o favorito /cadastros de quem só tinha `cadastro` continua abrindo Celular).
import { destinoDoGrupo, TABS_CADASTROS_CONTAS, TABS_CADASTROS_GRUPO } from '~/lib/navGroups'

definePageMeta({
  middleware: [
    (to) => {
      const user = useAuthStore().user as any
      const path = destinoDoGrupo(TABS_CADASTROS_GRUPO, user) ?? destinoDoGrupo(TABS_CADASTROS_CONTAS, user)
      if (!path) return navigateTo('/403')
      return navigateTo({ path, query: to.query, hash: to.hash }, { replace: true })
    },
  ],
})
</script>

<template>
  <div class="p-4 text-sm text-muted-foreground">abrindo Cadastros…</div>
</template>
