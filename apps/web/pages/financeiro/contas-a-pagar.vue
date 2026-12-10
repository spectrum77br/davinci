<script setup lang="ts">
// M-727: a Contas a pagar virou a aba Pagar de Financeiro › Contas; o endereço antigo leva para lá.
definePageMeta({
  middleware: [
    'admin',
    to => navigateTo({ path: '/financeiro/contas/pagar', query: to.query, hash: to.hash }, { replace: true }),
  ],
})
</script>

<template>
  <div />
</template>
