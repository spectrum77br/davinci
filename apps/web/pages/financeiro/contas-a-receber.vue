<script setup lang="ts">
// M-727: a Contas a receber virou a aba Receber de Financeiro › Contas; o endereço antigo leva para lá.
definePageMeta({
  middleware: [
    'admin',
    to => navigateTo({ path: '/financeiro/contas/receber', query: to.query, hash: to.hash }, { replace: true }),
  ],
})
</script>

<template>
  <div />
</template>
