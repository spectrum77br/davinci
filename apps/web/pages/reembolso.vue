<script setup lang="ts">
// Retirar › Reembolso SAIU (M-1036, 17/12/2026, aprovado pelo dono): a tela antiga e as rotas dela foram embora.
// O endereço antigo (/reembolso: favoritos e links) só leva para Pedidos › Reembolsos; quem decide o que a pessoa
// vê lá é o middleware da tela Pedidos (middleware/erp.ts e ErpTelas.vue). A tabela `refunds` e as colunas ficam.
definePageMeta({
  path: '/reembolso',
  redirect: { path: '/erp-pedidos', query: { subaba: 'reembolsos' } },
})
</script>

<template>
  <div />
</template>
