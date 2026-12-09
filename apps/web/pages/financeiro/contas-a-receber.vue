<script setup lang="ts">
definePageMeta({ middleware: ['admin'] })
</script>

<template>
  <FinanceiroContasAcesso titulo="Contas a receber">
    <ContasAReceberTabela />
  </FinanceiroContasAcesso>
</template>
