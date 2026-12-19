<script setup lang="ts">
// M-148 (Harry 28/11/2026): a segunda fileira do grupo Cadastros, logo abaixo da primeira fileira
// (<RouteTabs :tabs="TABS_CADASTROS" />) em cada tela do grupo. Mesmo desenho da primeira fileira (o
// RouteTabs sem `sub`; desde a M-241, 02/12/2026, as barras do RouteTabs são os botões do padrão do
// tema — .abas-padrao/.aba-padrao/.aba-ativa —, e com mais de 8 abas ficam a 4px uma da outra, com
// recuo de 11px). Cada pessoa vê só as abas das telas que já via.
// M-692 (Harry 10/12/2026, pedido do dono na Prévia 129): as 15 sub-abas viraram 6 grupos. Aqui, duas
// fileiras no mesmo desenho:
//   - a segunda: os grupos de TABS_CADASTROS_GRUPO (lib/navGroups), em A–Z — Conciliação, Contas,
//     Estoque, Marketing, Pedidos, Venda —, com o da tela marcado; o clique leva à primeira aba do
//     grupo que a pessoa vê;
//   - a terceira, logo embaixo: as abas do grupo aberto (o da tela), em A–Z, com a da tela marcada.
// Sem contagem nem símbolo nos nomes; a cor é a do tema de cada usuário (nada escrito direto). As
// duas aparecem mesmo com uma aba só (`mesmo-com-uma`): a terceira diz qual tela é (Conciliação ›
// Centro de custo, Venda › Categoria), e a moldura das tabelas conta sempre as três fileiras
// (components/CadastrosTopo.vue). Fora de uma tela do grupo, só a segunda.
// M-1116 (Prévia 201, 19/12/2026): a QUARTA fileira, no mesmo desenho, logo abaixo da terceira: as subabas da
// aba aberta, quando ela tem abas dentro (Financeiro › Contas: Categoria | Grupo | Tipo), em A–Z, com a da
// tela marcada; também mesmo com uma só. Nas outras telas nada muda (três fileiras). Com quatro, a moldura
// da tabela desconta mais 50px (components/CadastrosTopo.vue).
import { computed } from 'vue'
import { grupoDaRota, TABS_CADASTROS_GRUPO } from '~/lib/navGroups'

const route = useRoute()
const grupo = computed(() => grupoDaRota(TABS_CADASTROS_GRUPO, route.path))
// A aba aberta da terceira fileira, se ela tem abas dentro (senão, nada: sem a quarta fileira).
const aba = computed(() => (grupo.value?.abas ? grupoDaRota(grupo.value.abas, route.path) : undefined))
</script>

<template>
  <RouteTabs :tabs="TABS_CADASTROS_GRUPO" mesmo-com-uma aria-label="Sub-abas de Cadastros" data-subabas-cadastros />
  <RouteTabs
    v-if="grupo?.abas"
    :tabs="grupo.abas"
    mesmo-com-uma
    :aria-label="`Abas de ${grupo.label}`"
    data-abas-grupo-cadastros
  />
  <RouteTabs
    v-if="aba?.abas"
    :tabs="aba.abas"
    mesmo-com-uma
    :aria-label="`Subabas de ${aba.label}`"
    data-subabas-aba-cadastros
  />
</template>
