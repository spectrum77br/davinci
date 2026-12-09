<script setup lang="ts">
// App Uranyx › Smart Cooking: os problemas de uma receita nossa (contrato 2,
// seção 5): erros (vermelho: barram pôr em teste ou publicar) e avisos
// (âmbar: nunca barram), com o caminho do campo ("Passo 3 › Temperatura"; o
// índice da API começa em 0, a tela soma 1) e o link que leva até ele (`ir`).
// `compacto`: só as frases, embaixo do próprio campo.
import { AlertTriangle, CircleAlert } from 'lucide-vue-next'
import { campoLabel, type ProblemaReceitaMaquina } from '~/lib/appUranyx'

const props = withDefaults(defineProps<{
  lista?: ProblemaReceitaMaquina[] | null
  compacto?: boolean
}>(), { lista: () => [], compacto: false })
const emit = defineEmits<{ (e: 'ir', campo: string): void }>()
// No template, `$props.compacto`: `compacto` sozinho é também um auto-import
// (utils/desempenho) e o vue-tsc o confunde com a prop.

const erros = computed(() => (props.lista ?? []).filter((p) => p.nivel === 'erro'))
const avisos = computed(() => (props.lista ?? []).filter((p) => p.nivel !== 'erro'))
</script>

<template>
  <div v-if="$props.compacto && lista?.length" class="space-y-0.5">
    <p
      v-for="(p, i) in lista"
      :key="i"
      class="text-xs"
      :class="p.nivel === 'erro' ? 'text-red-600 dark:text-red-400' : 'text-amber-700 dark:text-amber-400'"
    >
      {{ p.mensagem }}
    </p>
  </div>

  <section v-else-if="!$props.compacto" class="space-y-2 rounded-xl border bg-card p-4" aria-label="Problemas da receita">
    <h2 class="flex flex-wrap items-center gap-2 text-sm font-semibold">
      Problemas
      <span v-if="erros.length" class="pill-danger">{{ erros.length }} {{ erros.length === 1 ? 'erro' : 'erros' }}</span>
      <span v-if="avisos.length" class="pill-warning">{{ avisos.length }} {{ avisos.length === 1 ? 'aviso' : 'avisos' }}</span>
    </h2>
    <p v-if="!lista?.length" class="text-xs text-muted-foreground">Nenhum: a receita pode ir para teste e ser publicada.</p>
    <p v-else-if="erros.length" class="text-xs text-muted-foreground">
      O rascunho salva com erros; para pôr em teste ou publicar, corrija os erros. Avisos não barram nada.
    </p>
    <ul class="space-y-1 text-sm">
      <li v-for="(p, i) in [...erros, ...avisos]" :key="i" class="flex items-start gap-1.5">
        <CircleAlert v-if="p.nivel === 'erro'" class="mt-0.5 size-4 shrink-0 text-red-600 dark:text-red-400" aria-hidden="true" />
        <AlertTriangle v-else class="mt-0.5 size-4 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden="true" />
        <span :class="p.nivel === 'erro' ? 'text-red-700 dark:text-red-300' : 'text-amber-800 dark:text-amber-300'">
          <button type="button" class="font-medium underline underline-offset-2" @click="emit('ir', p.campo)">{{ campoLabel(p.campo) }}</button>:
          {{ p.mensagem }}
        </span>
      </li>
    </ul>
  </section>
</template>
