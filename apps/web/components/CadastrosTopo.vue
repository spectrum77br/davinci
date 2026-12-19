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
// Os espaços são daqui (flex + gap) e não somam com os das fileiras nem com o space-y da página. Na
// página que usa este topo (M-414 a M-417 também):
//   - ele é o primeiro da raiz, que é `space-y-4 lg:-mb-[3px]`; sem RouteTabs de TABS_CADASTROS, sem
//     PageHeader e sem h1. Com barra, o que vem embaixo fica a 13px dela (os 16 do space-y-4 menos 3
//     daqui); sem barra, a 16px das abas;
//   - as outras fileiras (nenhuma, uma ou mais) vão direto no slot padrão, sem margem própria;
//   - barra que depende de algo (da senha, por exemplo): `<template v-if="liberado" #barra>`;
//   - a moldura da tabela que rola por dentro: `rounded border-[0.75px] overflow-x-auto
//     lg:overflow-auto lg:max-h-[max(240px,calc(100vh-290px))]` (duas fileiras; com uma, 240px no
//     lugar dos 290; com três, 340 — cada fileira são 50px: a aba de 34 e os 16 até a próxima), com
//     o thead `sticky top-0 z-10`. O `lg:-mb-[3px]` da raiz é para a página não rolar 3px junto com a
//     tabela (a barra de rolagem dela roubaria 10px da 2ª fileira).
//   - M-692 (10/12/2026): nas telas das abas do grupo Cadastros (<CadastrosSubAbas />: a fileira dos
//     6 grupos e, embaixo, a das abas do grupo aberto) são três fileiras: 340px. Hoje: Centro de
//     custo, as três de Contas, as de Estoque e Venda › Categoria (cadastro-produtos.vue e
//     cadastro-origem-fiscal.vue), Marcas, Redes sociais e as duas de Pedidos.
//   - M-1116 (19/12/2026): com a QUARTA fileira (as subabas da aba aberta, CadastrosSubAbas; hoje
//     Financeiro › Contas: Categoria, Grupo e Tipo), a moldura desconta mais 50px: 390. M-1119: também
//     Financeiro › Conta financeira (Banco, Categoria e Conta financeira).
// RouteTabs, CadastrosSubAbas, PageHeader e o .abas-padrao do globals.css NÃO mudam: cada fileira
// segue mostrando só as abas que a pessoa vê e some com uma só.
import { TABS_CADASTROS } from '~/lib/navGroups'
</script>

<template>
  <div class="cadastros-topo flex flex-col gap-4" :class="{ '-mb-[3px]': $slots.barra }" data-cadastros-topo>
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
