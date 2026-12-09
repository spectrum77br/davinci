<script setup lang="ts">
// App Uranyx › Smart Cooking › editor da receita nossa: a lista de passos,
// numerada (a API do app numera de novo ao salvar): arrastar pela alça ou
// subir/descer, duplicar, tirar e "+ passo" (no modo Descrição). Cada passo é
// um AppUranyxMaquinaEditorPasso, com os campos do catálogo de modos.
import { GripVertical, Plus } from 'lucide-vue-next'
import {
  chaveItemMaquina, copiaProfunda, idCampoMaquina, LIMITES_RECEITA_LOCAL, moverItem, novoPassoMaquina, problemasDoCampo,
  type CatalogoModosMaquina, type ProblemaReceitaMaquina, type ReceitaLocalEntrada, type UtensilioMaquina,
} from '~/lib/appUranyx'

const props = withDefaults(defineProps<{
  receita: ReceitaLocalEntrada
  catalogo: CatalogoModosMaquina | null
  utensilios?: UtensilioMaquina[]
  porCampo?: Record<string, ProblemaReceitaMaquina[]>
}>(), { utensilios: () => [], porCampo: () => ({}) })

const passos = computed(() => props.receita.porcao.passos)
const chave = (o: object) => chaveItemMaquina(toRaw(o))

function mais() {
  if (passos.value.length >= LIMITES_RECEITA_LOCAL.passos) return
  passos.value.push(novoPassoMaquina(props.catalogo))
}

function duplicar(i: number) {
  if (passos.value.length >= LIMITES_RECEITA_LOCAL.passos) return
  passos.value.splice(i + 1, 0, copiaProfunda(toRaw(passos.value[i])))
}

function tirar(i: number) {
  const p = passos.value[i]
  if (p && (p.descricao.trim() || p.foto) && !window.confirm(`Tirar o passo ${i + 1}?`)) return
  passos.value.splice(i, 1)
}

// Arrastar: só pela alça (com o cartão inteiro arrastável, os campos de texto
// não deixariam selecionar).
const pegando = ref<number | null>(null)
const arrastando = ref<number | null>(null)
const sobre = ref<number | null>(null)

function iniciar(i: number, ev: DragEvent) {
  arrastando.value = i
  if (ev.dataTransfer) {
    ev.dataTransfer.effectAllowed = 'move'
    ev.dataTransfer.setData('text/plain', String(i))
  }
}

function soltar(i: number) {
  const de = arrastando.value
  arrastando.value = null
  sobre.value = null
  pegando.value = null
  if (de !== null) moverItem(passos.value, de, i)
}

function terminar() {
  arrastando.value = null
  sobre.value = null
  pegando.value = null
}
</script>

<template>
  <section :id="idCampoMaquina('porcao.passos')" class="space-y-3 rounded-xl border bg-card p-4" aria-label="Passos">
    <div class="flex flex-wrap items-center gap-2">
      <h2 class="text-sm font-semibold">Passos</h2>
      <span class="text-xs text-muted-foreground">{{ passos.length }} {{ passos.length === 1 ? 'passo' : 'passos' }}</span>
      <span v-if="!catalogo" class="text-xs text-red-600 dark:text-red-400">O catálogo de modos não carregou: os passos não se editam.</span>
    </div>
    <AppUranyxMaquinaProblemas compacto :lista="problemasDoCampo(porCampo, 'porcao.passos')" />

    <div
      v-for="(p, i) in passos"
      :key="chave(p)"
      class="flex gap-1.5 rounded-lg transition-colors"
      :class="{ 'opacity-50': arrastando === i, 'bg-primary/5 ring-2 ring-primary/40': sobre === i && arrastando !== null && arrastando !== i }"
      :draggable="pegando === i"
      @dragstart="iniciar(i, $event)"
      @dragenter.prevent="sobre = i"
      @dragover.prevent
      @drop.prevent="soltar(i)"
      @dragend="terminar"
    >
      <button
        type="button"
        class="mt-3 flex h-8 w-5 shrink-0 cursor-grab items-center justify-center text-muted-foreground hover:text-foreground"
        :aria-label="`Arrastar o passo ${i + 1}`"
        title="Arraste para mudar a ordem"
        @mousedown="pegando = i"
        @mouseup="pegando = null"
      >
        <GripVertical class="size-4" />
      </button>
      <AppUranyxMaquinaEditorPasso
        class="min-w-0 flex-1"
        :passo="p"
        :indice="i"
        :total="passos.length"
        :catalogo="catalogo"
        :utensilios="utensilios"
        :por-campo="porCampo"
        @subir="moverItem(passos, i, i - 1)"
        @descer="moverItem(passos, i, i + 1)"
        @duplicar="duplicar(i)"
        @tirar="tirar(i)"
      />
    </div>

    <p v-if="!passos.length" class="text-xs text-muted-foreground">Nenhum passo ainda.</p>
    <button
      type="button"
      class="inline-flex items-center gap-1 text-sm font-medium underline disabled:opacity-50"
      :disabled="!catalogo || passos.length >= LIMITES_RECEITA_LOCAL.passos"
      @click="mais"
    >
      <Plus class="size-4" /> passo
    </button>
  </section>
</template>
