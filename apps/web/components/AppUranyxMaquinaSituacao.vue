<script setup lang="ts">
// App Uranyx › Smart Cooking: o seletor de situação de uma linha da receita da
// máquina (contrato 2, seção 3.1): Rascunho (ninguém recebe; na do fornecedor,
// "Oculta"), Em teste (só as máquinas de teste) e Publicada (todas). Só
// avisa a escolha (`escolher`): quem chama faz o PUT maquina/receitas/{id}/
// situacao com a revisão (no editor e na gaveta da receita do fornecedor).
import { Loader2 } from 'lucide-vue-next'
import {
  rotuloSituacaoLinhaMaquina, SITUACOES_LINHA_MAQUINA, type SituacaoLinhaMaquina,
} from '~/lib/appUranyx'

const props = withDefaults(defineProps<{
  valor: SituacaoLinhaMaquina
  editavel?: boolean
  ocupado?: boolean
  desabilitado?: boolean
}>(), { editavel: true, ocupado: false, desabilitado: false })
const emit = defineEmits<{ (e: 'escolher', v: SituacaoLinhaMaquina): void }>()

const DICA: Record<SituacaoLinhaMaquina, string> = {
  rascunho: 'Nenhuma máquina recebe.',
  teste: 'Só as máquinas de teste recebem.',
  publicada: 'Todas as máquinas recebem.',
}

const COR_ATIVA: Record<SituacaoLinhaMaquina, string> = {
  rascunho: 'bg-muted text-foreground ring-1 ring-border',
  teste: 'bg-amber-100 text-amber-900 ring-1 ring-amber-300 dark:bg-amber-950/60 dark:text-amber-200 dark:ring-amber-800',
  publicada: 'bg-emerald-100 text-emerald-900 ring-1 ring-emerald-300 dark:bg-emerald-950/60 dark:text-emerald-200 dark:ring-emerald-800',
}

function escolher(s: SituacaoLinhaMaquina) {
  if (s === props.valor || props.ocupado || props.desabilitado) return
  emit('escolher', s)
}
</script>

<template>
  <div class="inline-flex items-center gap-1 rounded-md border bg-background p-0.5" role="radiogroup" aria-label="Situação">
    <button
      v-for="s in SITUACOES_LINHA_MAQUINA"
      :key="s"
      type="button"
      role="radio"
      :aria-checked="s === valor"
      :title="DICA[s]"
      :disabled="desabilitado || (ocupado && s !== valor)"
      class="inline-flex items-center gap-1 rounded px-2.5 py-1 text-xs font-medium transition-colors disabled:opacity-60"
      :class="s === valor ? COR_ATIVA[s] : 'text-muted-foreground hover:text-foreground'"
      @click="escolher(s)"
    >
      <Loader2 v-if="ocupado && s === valor" class="size-3 animate-spin" />
      {{ rotuloSituacaoLinhaMaquina(s, editavel) }}
    </button>
  </div>
</template>
