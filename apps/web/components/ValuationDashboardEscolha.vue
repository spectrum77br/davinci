<script setup lang="ts">
// Um botão da barra da Valuation › Dashboard (M-1064) que abre a lista para marcar uma ou mais
// opções: Plataforma, Centro de custo, Produto (com busca), Indicadores e Comparar. O v-model é a
// lista marcada, na ordem em que foi marcada (o "Comparar: Produto + Plataforma" segue essa ordem).
// Clicar fora ou Esc fecha. Sem portal: a lista abre logo abaixo do botão.
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ChevronDown } from 'lucide-vue-next'

const props = withDefaults(defineProps<{
  modelValue: string[]
  opcoes: { valor: string; nome: string }[]
  rotulo: string
  titulo?: string
  dica?: string
  busca?: boolean
  limpar?: boolean
  // O botão fica com a borda da cor do tema quando a escolha muda o que se vê (sem ele: algo marcado).
  ativo?: boolean
}>(), { titulo: '', dica: '', busca: false, limpar: true, ativo: undefined })
const emit = defineEmits<{ (e: 'update:modelValue', v: string[]): void }>()

const aberto = ref(false)
const texto = ref('')
const raiz = ref<HTMLElement | null>(null)
const visiveis = computed(() => {
  const t = texto.value.trim().toLocaleLowerCase('pt-BR')
  return t ? props.opcoes.filter((o) => o.nome.toLocaleLowerCase('pt-BR').includes(t)) : props.opcoes
})
function alternar(valor: string) {
  const v = props.modelValue
  emit('update:modelValue', v.includes(valor) ? v.filter((x) => x !== valor) : [...v, valor])
}
function fora(e: Event) {
  if (raiz.value && !raiz.value.contains(e.target as Node)) aberto.value = false
}
function tecla(e: KeyboardEvent) {
  if (e.key === 'Escape') aberto.value = false
}
watch(aberto, (sim) => {
  if (sim) {
    document.addEventListener('pointerdown', fora)
    document.addEventListener('keydown', tecla)
  } else {
    texto.value = ''
    document.removeEventListener('pointerdown', fora)
    document.removeEventListener('keydown', tecla)
  }
})
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', fora)
  document.removeEventListener('keydown', tecla)
})
</script>

<template>
  <div ref="raiz" class="relative">
    <button
      type="button"
      class="btn btn-sm h-7 max-w-[260px] py-0"
      :class="(ativo ?? modelValue.length > 0) ? 'border-primary/60' : ''"
      :aria-expanded="aberto"
      :title="titulo || rotulo"
      @click="aberto = !aberto"
    >
      <span class="truncate">{{ rotulo }}</span>
      <ChevronDown class="ml-1 size-3.5 shrink-0" />
    </button>
    <div
      v-if="aberto"
      class="absolute left-0 top-full z-[70] mt-1 w-72 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
      data-lista-escolha
    >
      <div class="mb-1 flex items-center px-1 text-[11px] font-medium text-muted-foreground">
        {{ titulo || rotulo }}
        <button
          v-if="limpar && modelValue.length"
          type="button"
          class="ml-auto font-normal underline hover:text-foreground"
          data-acao="limpar"
          @click="emit('update:modelValue', [])"
        >limpar</button>
      </div>
      <input
        v-if="busca"
        v-model="texto"
        type="text"
        autocomplete="off"
        placeholder="Buscar…"
        class="mb-1 h-7 w-full rounded border border-input bg-background px-2 text-sm"
        data-campo="busca"
      />
      <p v-if="dica" class="px-1 pb-1 text-[11px] text-muted-foreground">{{ dica }}</p>
      <div class="max-h-72 overflow-y-auto">
        <label
          v-for="o in visiveis"
          :key="o.valor"
          class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
        >
          <input type="checkbox" class="size-4 shrink-0" :checked="modelValue.includes(o.valor)" :data-opcao="o.valor" @change="alternar(o.valor)" />
          <span class="truncate">{{ o.nome }}</span>
        </label>
        <p v-if="!visiveis.length" class="px-1 py-2 text-sm text-muted-foreground">Nada encontrado.</p>
      </div>
    </div>
  </div>
</template>
