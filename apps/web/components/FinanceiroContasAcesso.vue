<script setup lang="ts">
import { provide } from 'vue'
import { ACESSO_CONTAS, useAcessoValuation } from '~/composables/useAcessoValuation'

defineProps<{ titulo: string }>()
const acesso = useAcessoValuation()
provide(ACESSO_CONTAS, acesso)
</script>

<template>
  <SenhaExtraTrava v-if="!acesso.token.value" :titulo="titulo" :trava="acesso" />
  <slot v-else />
</template>
