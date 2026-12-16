<script setup lang="ts">
// M-974 (16/12/2026): sem o middleware do administrador aqui. Pagar e Receber também são dos grupos (financeiro_pagar e
// financeiro_receber); quem entra é conferido na Contas (pages/financeiro/contas.vue), como no consorcio.vue.
definePageMeta({
  middleware: [
    to => navigateTo({ path: '/financeiro/contas/pagar', query: to.query, hash: to.hash }, { replace: true }),
  ],
})
</script>

<template>
  <div />
</template>
