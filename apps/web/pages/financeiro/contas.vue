<script setup lang="ts">
// M-727 (Prévia 137, 10/12/2026): Financeiro › Contas — um item só do menu, no lugar de Contas a
// pagar e Contas a receber, com as abas Pagar | Receber. Cada aba é a mesma tabela
// (components/ContasTabela.vue), trocando Fornecedor por Cliente. Os endereços antigos
// (/financeiro/contas-a-pagar, /financeiro/contas-a-receber e /faturas) levam à aba certa, e
// /financeiro/contas leva à Pagar. Só administrador, como o item do menu, e sem a senha extra das
// telas de antes (decisão do Eduardo, 10/12/2026; o Valuation continua com a dele).
//
// M-728 (10/12/2026): + a aba Gerente depois de Receber (/financeiro/contas/gerente), com as
// sub-abas Tarefas | Resumo da Vendas › Gerente (components/GerenteArea.vue) e a lista PRÓPRIA da
// Contas (area = 'contas'). Só administrador, como a Contas inteira. A sub-aba fica no endereço
// (?gerente=tarefas|resumo; sem ele, Tarefas; o link do sino abre o Resumo) e acompanha o endereço
// com a página aberta (o clique no sino de quem já está no Gerente). Fora do Gerente o ?gerente= sai.
import { computed, onMounted, watch } from 'vue'
import { TABS_CONTAS } from '~/lib/navGroups'
import type { TipoConta } from '~/lib/financeiroContas'

definePageMeta({
  path: '/financeiro/contas/:aba(pagar|receber|gerente)?',
  middleware: [
    'admin',
    (to) => {
      if (!to.params.aba) return navigateTo({ path: '/financeiro/contas/pagar', query: to.query, hash: to.hash }, { replace: true })
    },
  ],
})

const route = useRoute()
const router = useRouter()
// M-728: a aba Gerente; Pagar e Receber continuam a tabela de sempre.
const ehGerente = computed(() => route.params.aba === 'gerente')
const aba = computed<TipoConta>(() => (route.params.aba === 'receber' ? 'receber' : 'pagar'))
// M-728: a sub-aba do Gerente é a do endereço (o F5, o sino e o sino com a página já aberta);
// escolher outra grava no endereço.
const gerenteAba = computed<'tarefas' | 'resumo'>({
  get: () => (route.query.gerente === 'resumo' ? 'resumo' : 'tarefas'),
  set: (g) => {
    if (route.query.gerente !== g) void router.replace({ query: { ...route.query, gerente: g } })
  },
})
// Fora do Gerente, o ?gerente= sai (as abas já levam sem ele). Também ao montar: o Nuxt monta a
// página de novo a cada aba (a chave da página é o caminho), então quem chega à Pagar ou à Receber
// já com ?gerente= (ex.: /financeiro/contas?gerente=resumo → /financeiro/contas/pagar) também perde
// o dele. No onMounted, e não no `immediate`: só no navegador, nunca na montagem do servidor (SSR).
function tirarOGerente(g: boolean) {
  if (g || !('gerente' in route.query)) return
  const query = { ...route.query }
  delete query.gerente
  void router.replace({ query })
}
watch(ehGerente, tirarOGerente)
onMounted(() => tirarOGerente(ehGerente.value))
</script>

<template>
  <div class="space-y-4">
    <h1 class="text-[22px] font-semibold tracking-[-0.55px]">Contas</h1>
    <RouteTabs :tabs="TABS_CONTAS" />
    <!-- M-728: o Gerente (Tarefas | Resumo, a lista da Contas); Pagar e Receber, a tabela. -->
    <GerenteArea v-if="ehGerente" v-model:aba="gerenteAba" area="contas" />
    <ContasTabela v-else :key="aba" :tipo="aba" />
  </div>
</template>
