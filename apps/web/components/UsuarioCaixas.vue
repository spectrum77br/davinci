<script setup lang="ts" generic="V extends string | number">
// O campo com setinha da janela do usuário (M-965, 16/12/2026): Grupos, Equipes, Tags de envio e
// Equipes de marketing. Fechado, mostra só os escolhidos, por vírgula: nenhum é "—" e todos é o
// `todas`. Aberto, "Marcar todas · Limpar" e as caixinhas, na ordem que vieram. Com `travado`, só esse
// texto. O que está em `modelValue` e não é opção não aparece e continua lá.
import { computed, ref } from 'vue'
import { ChevronDown, Plus } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'

const props = defineProps<{
  chave: string
  rotulo: string
  opcoes: readonly { valor: V, rotulo: string }[]
  modelValue: readonly V[]
  todas?: string
  travado?: string
  /** O tamanho máximo do nome novo: com ele, a lista termina no "+ adicionar". */
  adicionarAte?: number
}>()
const emit = defineEmits<{ 'update:modelValue': [valor: V[]], 'adicionar': [nome: string] }>()

const texto = computed(() => {
  if (props.travado) return props.travado
  const escolhidas = props.opcoes.filter((o) => props.modelValue.includes(o.valor))
  // Com uma opção só, o nome dela diz mais que "Todas".
  if (props.todas && escolhidas.length > 1 && escolhidas.length === props.opcoes.length) return props.todas
  return escolhidas.map((o) => o.rotulo).join(', ') || '—'
})

function marcar(valor: V, sim: boolean) {
  const resto = props.modelValue.filter((v) => v !== valor)
  emit('update:modelValue', sim ? [...resto, valor] : resto)
}
function marcarTodas(sim: boolean) {
  const valores = props.opcoes.map((o) => o.valor)
  const deFora = props.modelValue.filter((v) => !valores.includes(v))
  emit('update:modelValue', sim ? [...deFora, ...valores] : deFora)
}

const novo = ref('')
function adicionar() {
  const nome = novo.value.trim()
  novo.value = ''
  if (nome) emit('adicionar', nome)
}
</script>

<template>
  <!-- Fechar com um nome escrito no "+ adicionar" adiciona (senão ele se perdia no Salvar); o Esc desiste. -->
  <PopoverRoot @update:open="$event || adicionar()">
    <PopoverTrigger as-child>
      <button
        type="button"
        class="mt-1 flex min-h-8 w-full items-center justify-between gap-2 rounded border border-input bg-background px-2 py-1 text-left text-sm disabled:opacity-60"
        :disabled="!!travado"
        :aria-label="`${rotulo}: ${texto}`"
        :data-caixas="chave"
      >
        <span class="min-w-0 break-words">{{ texto }}</span>
        <ChevronDown class="size-4 shrink-0 text-muted-foreground" />
      </button>
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        side="bottom"
        align="start"
        :side-offset="4"
        :collision-padding="8"
        :aria-label="rotulo"
        :data-caixas-menu="chave"
        class="z-[70] w-72 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-sm shadow-lg"
        @escape-key-down="novo = ''"
      >
        <div class="flex items-center gap-2 px-1 pb-1 text-xs">
          <button type="button" class="text-primary hover:underline" data-acao="marcar-todas" @click="marcarTodas(true)">Marcar todas</button>
          <span class="text-muted-foreground">·</span>
          <button type="button" class="text-primary hover:underline" data-acao="limpar" @click="marcarTodas(false)">Limpar</button>
        </div>
        <div v-if="opcoes.length" class="max-h-60 overflow-y-auto border-t pt-1">
          <label v-for="o in opcoes" :key="o.valor" class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 hover:bg-muted/50" :data-opcao="o.valor">
            <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="modelValue.includes(o.valor)" @change="marcar(o.valor, ($event.target as HTMLInputElement).checked)" />
            <span class="min-w-0 break-words">{{ o.rotulo }}</span>
          </label>
        </div>
        <div v-if="adicionarAte" class="mt-1 flex items-center gap-1 border-t pt-2">
          <input v-model="novo" type="text" autocomplete="off" :maxlength="adicionarAte" placeholder="+ adicionar" :aria-label="`Adicionar em ${rotulo}`" class="h-7 min-w-0 flex-1 rounded border border-input bg-background px-2 text-sm" data-campo="adicionar" @keydown.enter.prevent="adicionar" />
          <button type="button" class="btn btn-sm h-7 px-2 py-0" :disabled="!novo.trim()" aria-label="Adicionar" data-acao="adicionar" @click="adicionar"><Plus class="size-4" /></button>
        </div>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>
