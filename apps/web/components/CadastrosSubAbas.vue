<script setup lang="ts">
// M-148 (Harry 28/11/2026): a segunda fileira do grupo Cadastros — as 14 sub-abas (desde a M-208) de
// TABS_CADASTROS_GRUPO (lib/navGroups), em A–Z, logo abaixo da primeira fileira
// (<RouteTabs :tabs="TABS_CADASTROS" />) em cada tela do grupo. Mesmo desenho da primeira
// fileira (o RouteTabs sem `sub`; desde a M-241, 02/12/2026, as duas barras do RouteTabs são os
// botões do padrão do tema — .abas-padrao/.aba-padrao/.aba-ativa —, e com mais de 8 abas ficam a
// 4px uma da outra, com recuo de 11px). Cada pessoa vê só as sub-abas das telas que já via; com uma
// só, a fileira some (como toda barra de abas).
import { TABS_CADASTROS_GRUPO } from '~/lib/navGroups'
</script>

<template>
  <RouteTabs :tabs="TABS_CADASTROS_GRUPO" aria-label="Sub-abas de Cadastros" data-subabas-cadastros />
</template>
