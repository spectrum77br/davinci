<script setup lang="ts">
// Cadastros › Pedidos › Reembolso SAIU (M-832, Devolução → Pedidos, parte A, 13/12/2026; o dono: "Não
// existe mais tipo de reembolso. A situação gera um reembolso."). O endereço antigo
// (/cadastros/pedidos-reembolso: favoritos, links e o Histórico antigo, historico/nomes.py) só leva para
// a aba nova, Cadastros › Pedidos › Serviços (pages/cadastro-pedidos-servicos.vue).
// NÃO saem: a tabela `reembolso_tipos` e o GET /api/reembolso-tipos (reembolsos.tipo_id aponta para ela,
// com RESTRICT; as linhas antigas têm tipo).
definePageMeta({
  path: '/cadastros/pedidos-reembolso',
  redirect: '/cadastros/pedidos-servicos',
})
</script>

<template>
  <div />
</template>
