<script setup lang="ts">
// M-148 (Harry 28/11/2026): Cadastros virou grupo de sub-abas e /cadastros puro não é mais tela.
// O endereço antigo (favoritos, links) abre como o clique em "Cadastros" no menu lateral: na aba
// de entrada (lib/navGroups; Categoria de venda) ou, para quem não a vê, na primeira sub-aba que a
// pessoa vê, em A–Z, mantendo a query. Quem não vê nenhuma cai no 403, como o middleware `permission`.
// A tela Cadastros de antes (fone, e-mail e servidor) é Lojas celular / e-mail / servidor
// (pages/cadastros/lojas.vue).
import { destinoDoGrupo, TABS_CADASTROS_GRUPO } from '~/lib/navGroups'

definePageMeta({
  middleware: [
    (to) => {
      const path = destinoDoGrupo(TABS_CADASTROS_GRUPO, useAuthStore().user as any)
      if (!path) return navigateTo('/403')
      return navigateTo({ path, query: to.query, hash: to.hash }, { replace: true })
    },
  ],
})
</script>

<template>
  <div class="p-4 text-sm text-muted-foreground">abrindo Cadastros…</div>
</template>
