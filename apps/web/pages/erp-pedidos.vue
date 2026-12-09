<script setup lang="ts">
import { computed } from 'vue'

// Pedidos é só Pedidos (09/12/2026, Marco: "por que Estoque e Operação também estão aparecendo lá em Pedidos?
// Retire daí, não faz sentido"): saiu a fileira Pedidos | Estoque | Operação de 08/12. O completo e o Pedidos
// só para consultar (erp_pedidos) veem a tela do DaVinci ERP (components/ErpTelas.vue, no layout); a equipe
// de estoque (erp_pedidos_estoque), a tabela operacional. A Operação é a tela Controle de Estoque: o
// middleware erp leva para lá o link antigo (?aba=operacao) e quem não tem tabela em Pedidos.
definePageMeta({ middleware: ['erp'] })
const auth = useAuthStore()
const host = useRequestURL().hostname.toLowerCase()
const portalEstoque = host === 'gestaoestoque.com' || host === 'www.gestaoestoque.com'
const tabelaComercial = computed(() => auth.user?.erp === true && !portalEstoque)
const tabelaOperacional = computed(() => !tabelaComercial.value && auth.user?.erp_pedidos_estoque === true)
const escopo = computed(() => [
  auth.user?.id, JSON.stringify(auth.user?.stock_tags), JSON.stringify(auth.user?.sales_teams), JSON.stringify(auth.user?.video_trava_tags),
  auth.user?.erp_pedidos_estoque, JSON.stringify(auth.user?.permissions), JSON.stringify(auth.user?.colunas),
].join('|'))
</script>

<template>
  <section v-if="auth.user?.status === 'active' && tabelaOperacional" :key="escopo" class="space-y-3">
    <h1 class="text-xl font-semibold tracking-tight">Pedidos</h1>
    <PedidosEstoque :usuario-id="auth.user.id" />
  </section>
  <div v-else />
</template>
