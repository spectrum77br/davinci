<script setup lang="ts">
// M-727 (Prévia 137, 10/12/2026): Financeiro › Contas — um item só do menu, no lugar de Contas a
// pagar e Contas a receber, com as abas Pagar | Receber. Cada aba é a mesma tabela
// (components/ContasTabela.vue), trocando Fornecedor por Cliente. Os endereços antigos
// (/financeiro/contas-a-pagar, /financeiro/contas-a-receber e /faturas) levam à aba certa. Sem a
// senha extra das telas de antes (decisão do Eduardo, 10/12/2026; o Valuation continua com a dele).
//
// M-728 (10/12/2026): + a aba Gerente (/financeiro/contas/gerente), com as sub-abas Tarefas | Resumo
// da Vendas › Gerente (components/GerenteArea.vue) e a lista PRÓPRIA da Contas (area = 'contas'). A
// sub-aba fica no endereço (?gerente=tarefas|resumo; sem ele, Tarefas; o link do sino abre o Resumo)
// e acompanha o endereço com a página aberta (o clique no sino de quem já está no Gerente). Fora do
// Gerente o ?gerente= sai.
//
// M-800 (11/12/2026, regra do dono: em toda tela com Gerente, ele é a 1ª aba e é ela que abre): as
// abas ficam Gerente | Pagar | Receber, e /financeiro/contas sem aba leva ao Gerente (com a query e o
// hash: /financeiro/contas?gerente=resumo abre Gerente › Resumo).
// M-805 (11/12/2026, pedido do dono; Prévia 147): o Consórcio virou a aba Consórcio daqui
// (/financeiro/contas/consorcio, a tela de components/ContasConsorcio.vue), e a fileira ficou
// Gerente | Consórcio | Pagar | Receber (Gerente 1º, as outras em A–Z). Quem entra:
//  - administrador: todas as abas; sem aba, o Gerente;
//  - quem não é administrador e tem o Consórcio "ver" (financeiro_consorcio, a permissão do
//    /financeiro/consorcio de antes): só a aba Consórcio; /financeiro/contas, /gerente, /pagar e
//    /receber levam a ela (nada do Gerente, da Pagar ou da Receber é chamado);
//  - os outros: 403, como antes.
// M-974 (Prévia 172, 16/12/2026): Pagar e Receber também pelos grupos (financeiro_pagar e financeiro_receber, "Tudo
// liberado"). Quem não é administrador entra nas abas da fileira que vê (a regra da fileira: allowedTabs); sem a aba
// pedida (ou sem aba, ou no Gerente) vai para a primeira que vê, na ordem Consórcio, Pagar, Receber; sem nenhuma, 403.
import { computed, onMounted, watch } from 'vue'
import { allowedTabs, TABS_CONTAS } from '~/lib/navGroups'
import type { TipoConta } from '~/lib/financeiroContas'

definePageMeta({
  path: '/financeiro/contas/:aba(gerente|consorcio|pagar|receber)?',
  middleware: [
    (to) => {
      const u = useAuthStore().user
      const leva = (path: string) => navigateTo({ path, query: to.query, hash: to.hash }, { replace: true })
      if (u?.role === 'admin') return to.params.aba ? undefined : leva('/financeiro/contas/gerente')
      const abas = allowedTabs(TABS_CONTAS, u as any).map((t) => t.to)
      if (!abas.length) return navigateTo('/403')
      if (!abas.includes(`/financeiro/contas/${to.params.aba}`)) return leva(abas[0])
    },
  ],
})

const route = useRoute()
const router = useRouter()
// M-728: a aba Gerente; M-805: a aba Consórcio; Pagar e Receber continuam a tabela de sempre.
const ehGerente = computed(() => route.params.aba === 'gerente')
const ehConsorcio = computed(() => route.params.aba === 'consorcio')
const aba = computed<TipoConta>(() => (route.params.aba === 'receber' ? 'receber' : 'pagar'))
// M-728: a sub-aba do Gerente é a do endereço (o F5, o sino e o sino com a página já aberta);
// escolher outra grava no endereço.
// M-823: + a sub-aba Chamados (os chamados de origem Contas).
const gerenteAba = computed<'tarefas' | 'resumo' | 'chamados'>({
  get: () => (route.query.gerente === 'resumo' || route.query.gerente === 'chamados' ? route.query.gerente : 'tarefas'),
  set: (g) => {
    if (route.query.gerente !== g) void router.replace({ query: { ...route.query, gerente: g } })
  },
})
// Fora do Gerente, o ?gerente= sai (as abas já levam sem ele). Também ao montar: o Nuxt monta a
// página de novo a cada aba (a chave da página é o caminho), então quem chega à Pagar, à Receber ou
// ao Consórcio já com ?gerente= também perde o dele. No onMounted, e não no `immediate`: só no
// navegador, nunca na montagem do servidor (SSR).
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
    <!-- M-805: a fileira aparece mesmo com uma aba só (quem só vê o Consórcio sabe onde está). -->
    <RouteTabs :tabs="TABS_CONTAS" mesmo-com-uma />
    <!-- M-728: o Gerente (Tarefas | Resumo | Chamados, a lista da Contas); M-805: o Consórcio; Pagar e Receber,
         a tabela. -->
    <GerenteArea v-if="ehGerente" v-model:aba="gerenteAba" area="contas" />
    <ContasConsorcio v-else-if="ehConsorcio" />
    <ContasTabela v-else :key="aba" :tipo="aba" />
  </div>
</template>
