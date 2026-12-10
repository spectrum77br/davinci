<script setup lang="ts">
import { computed } from 'vue'

// M-718: a /gerente é mostrada num iframe pelo DaVinci ERP (dentro do DaVinci).
const route = useRoute()
const paginaEmbutida = computed(() => route.path.replace(/\/+$/, '') === '/gerente')
</script>

<template>
  <NuxtLayout>
    <NuxtPage />
  </NuxtLayout>
  <!-- Global toast stack — populated via `useToasts()` from any page -->
  <AppToastStack />
  <!-- Pops a modal on the responsável's screen when an admin assigns
       (or reassigns) a tarefa. Polls /api/alerts every 10s.
       M-718: não na /gerente (a página que o ERP mostra num iframe, dentro do DaVinci que já
       tem o seu), para o aviso não sair duas vezes. -->
  <TarefaNotification v-if="!paginaEmbutida" />
</template>
