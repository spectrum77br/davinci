<script setup lang="ts">
// M-148 (Harry 28/11/2026): Cadastros virou grupo de sub-abas e /cadastros puro não é mais tela.
// O endereço antigo (favoritos, links) abre como o clique em "Cadastros": na primeira sub-aba
// que a pessoa vê (lib/navGroups, TABS_CADASTROS_GRUPO, em A–Z; administrador: Categoria de
// venda), mantendo a query. Quem não vê nenhuma cai no 403, como o middleware `permission`.
// A tela Cadastros de antes (fone, e-mail e servidor) é Lojas celular / e-mail / servidor
// (pages/cadastros/lojas.vue).
import { allowedTabs, TABS_CADASTROS_GRUPO } from '~/lib/navGroups'

definePageMeta({
  middleware: [
    (to) => {
      const primeira = allowedTabs(TABS_CADASTROS_GRUPO, useAuthStore().user as any)[0]
      if (!primeira) return navigateTo('/403')
      return navigateTo({ path: primeira.to, query: to.query, hash: to.hash }, { replace: true })
    },
  ],
})
</script>

<template>
  <div class="p-4 text-sm text-muted-foreground">abrindo Cadastros…</div>
</template>
