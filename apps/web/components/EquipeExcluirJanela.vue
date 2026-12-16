<script setup lang="ts">
// M-919 (Prévia 165, 15/12/2026): o conteúdo próprio da janela "Excluir N equipes" de Cadastros ›
// Venda › Equipe — o slot `janela` da SelecaoLoteBarra (a peça da M-550). A lista com o uso de cada
// uma ("17 contas · 3 usuários · 4 respostas prontas" ou "sem uso", do servidor) é da peça; aqui fica
// o destino: com alguma em uso, "Passar para" é obrigatório e só tem as equipes que não vão sair (nada
// de "Sem equipe": quem fica sem equipe vê as contas de todas). Sem outra equipe, a janela explica e o
// Excluir não liga. O destino vai no v-model (o id em texto; '' = nenhum); a página manda no lote
// (`transferir_para`).
import { computed, watch, type PropType } from 'vue'
import type { DetalhesLote } from '~/composables/useSelecaoLote'

type Linha = { id: number; nome: string }

const props = defineProps({
  itens: { type: Array as PropType<Linha[]>, required: true }, // as que vão sair
  equipes: { type: Array as PropType<Linha[]>, required: true }, // todas, em A–Z (também as fora do filtro)
  detalhes: { type: Object as PropType<DetalhesLote | null>, default: null },
  modelValue: { type: String, default: '' },
})
const emit = defineEmits<{ 'update:modelValue': [valor: string] }>()

const emUso = computed(() =>
  props.itens.some((t) => {
    const d = props.detalhes?.[String(t.id)]
    return !!d && typeof d === 'object' && d.em_uso === true
  }),
)
const opcoes = computed<Linha[]>(() => {
  const marcadas = new Set(props.itens.map((t) => t.id))
  return props.equipes.filter((e) => !marcadas.has(e.id))
})
// O destino que saiu do menu volta para o "—".
watch(
  opcoes,
  (lista) => {
    if (props.modelValue && !lista.some((e) => String(e.id) === props.modelValue)) emit('update:modelValue', '')
  },
  { immediate: true },
)
</script>

<template>
  <div v-if="emUso" class="space-y-1" data-janela-equipe>
    <p v-if="!opcoes.length" class="text-xs text-destructive" data-aviso="sem-outra">
      Não há outra equipe para receber as contas. Deixe pelo menos uma equipe sem marcar.
    </p>
    <template v-else>
      <label class="block text-xs text-muted-foreground">
        Passar para
        <select
          :value="modelValue"
          class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
          data-campo="passar-para"
          @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value)"
        >
          <option value="">—</option>
          <option v-for="e in opcoes" :key="e.id" :value="String(e.id)">{{ e.nome }}</option>
        </select>
      </label>
      <p class="text-[11px] text-muted-foreground" data-aviso="passar-para">
        As contas, as pessoas e as respostas prontas da equipe excluída passam para a equipe escolhida. O Atendimento é por pessoa e não muda.
      </p>
    </template>
  </div>
</template>
