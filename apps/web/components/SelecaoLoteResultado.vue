<script setup lang="ts">
// M-550: o fim da ação da peça de seleção (composables/useSelecaoLote.ts): "2 excluídas" (o verbo
// da tela: removidos, desabilitados, arquivadas…), a frase do servidor (se houver) e, em vermelho,
// os recusados com o motivo; as notas dos que passaram ("B: já estava inativa") em cinza. Fica até
// o × ou a próxima ação. A tela põe onde hoje fica o aviso (logo abaixo da barra); a largura da
// tela (ex. max-w-6xl) vai na raiz.
import type { PropType } from 'vue'
import { X } from 'lucide-vue-next'
import type { SelecaoLote } from '~/composables/useSelecaoLote'

defineProps({ selecao: { type: Object as PropType<SelecaoLote>, required: true } })
</script>

<template>
  <div
    v-if="selecao.resultado"
    class="rounded border px-3 py-2 text-xs flex items-start gap-2"
    :class="selecao.resultado.recusados.length ? 'border-destructive/50 bg-destructive/10 text-destructive' : 'border-border bg-muted/40'"
    role="status"
    data-aviso="resultado-selecao"
  >
    <div class="min-w-0 flex-1">
      <p data-texto="resultado">{{ selecao.textoResultado }}</p>
      <ul v-if="selecao.resultado.recusados.length" class="mt-1 list-disc space-y-0.5 pl-4" data-lista-recusados>
        <li v-for="r in selecao.resultado.recusados" :key="r.id">{{ r.nome }}: {{ r.motivo }}</li>
      </ul>
      <p v-if="selecao.resultado.mensagem" class="mt-1" data-texto="mensagem">{{ selecao.resultado.mensagem }}</p>
      <ul v-if="selecao.resultado.notas.length" class="mt-1 list-disc space-y-0.5 pl-4 text-muted-foreground" data-lista-notas>
        <li v-for="r in selecao.resultado.notas" :key="r.id">{{ r.nome }}: {{ r.motivo }}</li>
      </ul>
    </div>
    <button type="button" class="p-0.5 rounded hover:bg-muted" title="Fechar" data-acao="fechar-resultado" @click="selecao.fecharResultado()">
      <X class="h-3.5 w-3.5" />
    </button>
  </div>
</template>
