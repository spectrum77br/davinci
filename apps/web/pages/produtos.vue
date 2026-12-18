<script setup lang="ts">
// Retirar › Produtos SAIU (M-1037, 17/12/2026, aprovado pelo dono): a tela Produtos, a aba Anúncios dela e o
// Organizar foram embora. O endereço antigo (favoritos e links) abre Operação › Estoque (/erp-produtos), com a
// permissão de antes; quem não tem o Estoque (o administrador fora do ERP, só a permissão Produtos) cai no 403 do
// middleware da tela Estoque (middleware/erp.ts).
definePageMeta({
  middleware: ['permission', () => navigateTo('/erp-produtos', { replace: true })],
  permissionAny: [
    { resource: 'produtos', action: 'view' },
    { resource: 'anuncios', action: 'view' },
  ],
})
</script>

<template>
  <div />
</template>
