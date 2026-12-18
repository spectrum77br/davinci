<script setup lang="ts">
// Retirar › Produtos › Anúncios SAIU (M-1037, 17/12/2026): o endereço antigo abre Operação › Estoque
// (/erp-produtos), com a permissão de antes, como /produtos.
definePageMeta({
  middleware: ['permission', () => navigateTo('/erp-produtos', { replace: true })],
  permission: { resource: 'anuncios', action: 'view' },
})
</script>

<template>
  <div />
</template>
