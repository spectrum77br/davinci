<script setup lang="ts">
// Pedidos 2 (23/11/2026, Marco): a tela do DaVinci ERP aparece pelo components/ErpTelas.vue, no layout,
// para ficar carregada entre um clique e outro no menu. Esta página só guarda o endereço e o acesso.
// 09/12/2026: sem o 'admin' — o middleware erp deixa entrar o completo (só administrador liberado) e quem
// tem o Pedidos só para consultar (erp_pedidos, a permissão dos grupos).
definePageMeta({ middleware: ['erp'] })
</script>

<template>
  <div />
</template>
