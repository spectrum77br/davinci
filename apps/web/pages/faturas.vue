<script setup lang="ts">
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
