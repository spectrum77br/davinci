<script setup lang="ts">
// M-413 (Harry 03/12/2026, pedido do dono: "Colocar o nome cadastro em cima do cabeçalho. Usar
// enquadramento e estética da tabela de preços. Tirar nomes secundários e descrições…"): o topo
// das telas do grupo Cadastros, no enquadramento da Tabela de Preços (pages/pricing/[tab].vue).
// De cima para baixo:
//   1. o título "Cadastros", o primeiro da página: 22px/600, linha 27,5px, −0,55px (no telefone, o
//      tamanho de hoje do PageHeader: 20px; deitado e baixo, 18px). Sem símbolo e sem contagem. O
//      nome da sub-aba não se repete embaixo (a fileira já diz qual é). Ao lado, a ajuda "?" da
//      tela, se houver (slot `ajuda`);
//   2. a 1ª fileira (<RouteTabs :tabs="TABS_CADASTROS" />), 20px abaixo do título (no telefone, 16px,
//      como hoje);
//   3. as outras fileiras (slot padrão — ex.: <CadastrosSubAbas />), 16px entre elas;
//   4. a barra da tela (slot `barra`), 16px abaixo da última fileira: numa linha, da esquerda, 8px
//      entre os itens; sem caber, quebra a linha.
// Os espaços são daqui (flex + gap), então não somam com o space-y da página: a página que usa este
// topo não põe mais RouteTabs nem PageHeader, e o que vem embaixo (a moldura da tabela) fica 13px
// abaixo da barra (space-y-[13px] na raiz da página).
// RouteTabs, CadastrosSubAbas, PageHeader e o .abas-padrao do globals.css NÃO mudam: cada fileira
// segue mostrando só as abas que a pessoa vê e some com uma só.
import { TABS_CADASTROS } from '~/lib/navGroups'
</script>

<template>
  <div class="cadastros-topo flex flex-col gap-4" data-cadastros-topo>
    <div class="cadastros-topo-linha flex min-w-0 items-center gap-2 sm:mb-1">
      <h1 class="cadastros-topo-titulo text-xl sm:text-[22px] font-semibold tracking-tight leading-tight">Cadastros</h1>
      <slot name="ajuda" />
    </div>
    <RouteTabs :tabs="TABS_CADASTROS" />
    <slot />
    <div v-if="$slots.barra" class="flex min-w-0 flex-wrap items-center gap-2" data-cadastros-barra>
      <slot name="barra" />
    </div>
  </div>
</template>

<style scoped>
/* Telefone deitado (baixo): o mesmo aperto do PageHeader de hoje. */
@media (max-width: 1023px) and (max-height: 500px) and (orientation: landscape) {
  .cadastros-topo { gap: 0.75rem; }
  .cadastros-topo-linha { margin-bottom: 0; }
  .cadastros-topo-titulo { font-size: 1.125rem; }
}
</style>
