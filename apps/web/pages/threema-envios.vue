<script setup lang="ts">
// Cadastros › Threema › Envios (M-968, 16/12/2026): todas as mensagens que o DaVinci mandou pelo Threema.
// Era a visão "Envios Threema" de Integrações › Histórico, que saiu; a lista é a mesma
// (components/HistoricoEnviosThreema.vue, GET /api/historico/threema). Só para quem está na lista "Quem
// pode ver" (a chave `historico_threema` do /me): ter o Histórico pelo grupo não abre esta. O endereço
// aceita ?chave=<envio>&dias=180 (o "Ver todos os envios" da gaveta de Cadastros › Threema).
import { TABS_THREEMA } from '~/lib/navGroups'

definePageMeta({
  middleware: [
    (to) => {
      const auth = useAuthStore()
      if (auth.user?.historico_threema !== true) {
        // Mesma mensagem do Nuxt para rota inexistente.
        return abortNavigation(
          createError({ statusCode: 404, statusMessage: `Page not found: ${to.fullPath}`, fatal: true }),
        )
      }
    },
  ],
})
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <CadastrosTopo>
      <RouteTabs :tabs="TABS_THREEMA" sub mesmo-com-uma />
    </CadastrosTopo>
    <HistoricoEnviosThreema />
  </div>
</template>
