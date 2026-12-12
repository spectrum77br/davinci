<script setup lang="ts">
// M-805 (11/12/2026, pedido do dono): o Consórcio virou a aba Consórcio de Financeiro › Contas
// (/financeiro/contas/consorcio; a tela está em components/ContasConsorcio.vue). O endereço antigo
// (favorito, link) leva para lá com a query e o hash, sem ficar no histórico do navegador (o Voltar
// não cai em laço). A permissão é conferida lá (financeiro_consorcio, como aqui antes).
definePageMeta({
  middleware: [
    to => navigateTo({ path: '/financeiro/contas/consorcio', query: to.query, hash: to.hash }, { replace: true }),
  ],
})
</script>

<template>
  <div />
</template>
