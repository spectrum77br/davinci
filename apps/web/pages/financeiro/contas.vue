<script setup lang="ts">
// M-727 (Prévia 137, 10/12/2026): Financeiro › Contas — um item só do menu, no lugar de Contas a
// pagar e Contas a receber, com as abas Pagar | Receber (o Gerente é a M-728). Cada aba é a mesma
// tabela (components/ContasTabela.vue), trocando Fornecedor por Cliente. Os endereços antigos
// (/financeiro/contas-a-pagar, /financeiro/contas-a-receber e /faturas) levam à aba certa, e
// /financeiro/contas leva à Pagar. Só administrador, como o item do menu, e sem a senha extra das
// telas de antes (decisão do Eduardo, 10/12/2026; o Valuation continua com a dele).
import { computed } from 'vue'
import { TABS_CONTAS } from '~/lib/navGroups'
import type { TipoConta } from '~/lib/financeiroContas'

definePageMeta({
  path: '/financeiro/contas/:aba(pagar|receber)?',
  middleware: [
    'admin',
    (to) => {
      if (!to.params.aba) return navigateTo({ path: '/financeiro/contas/pagar', query: to.query, hash: to.hash }, { replace: true })
    },
  ],
})

const route = useRoute()
const aba = computed<TipoConta>(() => (route.params.aba === 'receber' ? 'receber' : 'pagar'))
</script>

<template>
  <div class="space-y-4">
    <h1 class="text-[22px] font-semibold tracking-[-0.55px]">Contas</h1>
    <RouteTabs :tabs="TABS_CONTAS" />
    <ContasTabela :key="aba" :tipo="aba" />
  </div>
</template>
