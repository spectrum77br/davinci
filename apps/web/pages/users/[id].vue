<script setup lang="ts">
// 08/12/2026: a página da pessoa (Configurações › Usuários, com a matriz de caixinhas) virou a
// janela "Editar" de Cadastros › Usuários. O endereço de antes (favoritos, links dos avisos) abre
// a lista com a janela daquela pessoa (?editar=<id>). A tela de lá é só de administrador.
definePageMeta({
  middleware: [
    (to) => navigateTo(
      { path: '/cadastros/usuarios', query: { editar: String(to.params.id) } },
      { replace: true },
    ),
  ],
})
</script>

<template>
  <div class="p-4 text-sm text-muted-foreground">abrindo Usuários…</div>
</template>
