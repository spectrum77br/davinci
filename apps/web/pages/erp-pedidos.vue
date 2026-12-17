<script setup lang="ts">
import { computed } from 'vue'

// Pedidos é só Pedidos (09/12/2026, Marco: "por que Estoque e Operação também estão aparecendo lá em Pedidos?
// Retire daí, não faz sentido"): saiu a fileira Pedidos | Estoque | Operação de 08/12. O completo e o Pedidos
// só para consultar (erp_pedidos) veem a tela do DaVinci ERP (components/ErpTelas.vue, no layout); a equipe
// de estoque (erp_pedidos_estoque), a tabela operacional. A Operação é a tela Controle de Estoque: o
// middleware erp leva para lá o link antigo (?aba=operacao) e quem não tem tabela em Pedidos.
// 10/12/2026 (Eduardo: "controle de estoque vamos tirar, vai ficar so pedidos"): o pessoal de estoque (Controle
// de Estoque "ver" + tag) passa a vir com erp_pedidos (o servidor: services/erp_acesso.ve_pedidos) e vê a tela do
// ERP, a mesma do completo, em qualquer domínio (também no gestaoestoque.com), na cerca das tags dele. A tabela
// operacional (PedidosEstoque) fica só para quem ainda vem com erp_pedidos_estoque SEM erp_pedidos (o servidor
// antigo): publicar o site antes da API não deixa ninguém sem a tela de sempre.
// M-959 (16/12/2026): quem tem só a linha Devoluções dos grupos (erp_devolucao) também entra, e vê só a subaba
// Devolução da tela do ERP. M-1015 (17/12/2026): e quem tem só a linha Manutenção (erp_manutencao), só a Manutenção.
definePageMeta({ middleware: ['erp'] })
const auth = useAuthStore()
const host = useRequestURL().hostname.toLowerCase()
const portalEstoque = host === 'gestaoestoque.com' || host === 'www.gestaoestoque.com'
const tabelaComercial = computed(() => auth.user?.erp === true && !portalEstoque)
const tabelaOperacional = computed(() => !tabelaComercial.value && auth.user?.erp_pedidos_estoque === true &&
  auth.user?.erp_pedidos !== true)
const escopo = computed(() => [
  auth.user?.id, JSON.stringify(auth.user?.stock_tags), JSON.stringify(auth.user?.sales_teams),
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
