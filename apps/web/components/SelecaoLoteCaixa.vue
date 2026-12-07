<script setup lang="ts">
// M-550: a caixinha de seleção da peça (composables/useSelecaoLote.ts) numa linha da tabela, num
// item de lista ou no canto de um cartão. Só marca: o clique nela (e em volta dela) não chega à
// linha nem ao cartão, que abrem a edição. Sem permissão, desligada com a dica da tela. Caixinha
// de 16px na cor do tema, como a de Pedidos transições (M-543).
//
//   Tabela (1ª coluna, cabeçalho vazio):
//     <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
//       <SelecaoLoteCaixa :selecao="selecao" :item="t" />
//     </td>
//   Cartão (o cartão com `relative`): <SelecaoLoteCaixa :selecao="selecao" :item="c" canto />
//   Lista: <SelecaoLoteCaixa :selecao="selecao" :item="r" /> antes do texto da linha.
import type { PropType } from 'vue'
import type { SelecaoLote } from '~/composables/useSelecaoLote'

defineProps({
  selecao: { type: Object as PropType<SelecaoLote>, required: true },
  item: { type: null as unknown as PropType<any>, required: true },
  // No canto de cima à esquerda do cartão (o cartão precisa de `relative`).
  canto: { type: Boolean, default: false },
})
</script>

<template>
  <span
    :class="canto ? 'absolute left-2 top-2 z-10 inline-flex' : 'inline-flex align-middle'"
    :title="selecao.podeMarcar ? undefined : selecao.dicaMarcar"
    data-caixa-selecao
    @click.stop
    @keydown.enter.stop
  >
    <input
      type="checkbox"
      class="size-4 align-middle accent-primary"
      :class="selecao.podeMarcar ? 'cursor-pointer' : 'cursor-not-allowed'"
      :checked="selecao.marcado(item)"
      :disabled="!selecao.podeMarcar"
      :aria-label="`Selecionar ${selecao.nomeDe(item)}`"
      data-selecionar
      @change="selecao.alternar(item)"
    />
  </span>
</template>
