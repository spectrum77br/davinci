<script setup lang="ts">
// Um botão de caixinhas do cabeçalho da Caixa por origem (M-860): Plataforma, Conta ou Equipe.
// Abre a lista em A–Z com "Marcar todas · Limpar" e (mais de 12 opções) o "Buscar...". Guarda o que
// está DESMARCADO (tudo marcado = sem filtro; valor novo entra marcado). Com filtro ligado, o botão
// fica cheio na cor do tema (como o Layout). Vale só para o bloco Contas; o Plataforma (M-879) vale
// também para as conversas — a `dica` dele diz.
import { computed, ref } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { caixasLigado, nomeEscondido, type OpcaoFiltro } from '~/lib/importacaoFiltros'

// `baixo` (M-998): o botão na altura h-7 das barras de tabela (Marketing › Lives); sem ele, h-8 como antes.
const props = defineProps<{ rotulo: string; opcoes: readonly OpcaoFiltro[]; desmarcados: readonly string[]; acao: string; dica?: string; baixo?: boolean }>()
const emit = defineEmits<{ (e: 'update:desmarcados', v: string[]): void }>()

const ligado = computed(() => caixasLigado(props.desmarcados as string[], props.opcoes))
const busca = ref('')
const VALORES_SEM_BUSCA = 12
function marcar(valor: string, sim: boolean) {
  const resto = props.desmarcados.filter((v) => v !== valor)
  emit('update:desmarcados', sim ? resto : [...resto, valor])
}
function marcarTodas(sim: boolean) {
  emit('update:desmarcados', sim ? [] : props.opcoes.map((o) => o.valor))
}
</script>

<template>
  <PopoverRoot>
    <PopoverTrigger as-child>
      <button
        type="button"
        class="inline-flex items-center gap-1 rounded-md border px-2 text-xs"
        :class="[baixo ? 'h-7' : 'h-8', ligado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary' : 'text-muted-foreground hover:bg-muted']"
        :data-acao="acao"
        :title="dica || (ligado ? `${rotulo}: há filtro ligado (vale só para o bloco Contas)` : `${rotulo}: marcar quais aparecem no bloco Contas`)"
      >
        {{ rotulo }}
        <ChevronDown class="h-3 w-3" />
      </button>
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        side="bottom"
        align="start"
        :side-offset="4"
        :collision-padding="8"
        :data-menu-filtro="acao"
        class="z-[70] max-h-[var(--reka-popover-content-available-height)] w-60 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 text-xs shadow-lg"
      >
        <input
          v-if="opcoes.length > VALORES_SEM_BUSCA"
          v-model="busca"
          type="text"
          autocomplete="off"
          placeholder="Buscar..."
          :aria-label="`Buscar em ${rotulo}`"
          class="mb-1 h-6 w-full rounded border bg-background px-1.5 text-xs"
        />
        <div class="flex h-6 items-center gap-[6px] px-1">
          <button type="button" class="text-primary hover:underline" data-acao="filtro-marcar-todas" @click="marcarTodas(true)">Marcar todas</button>
          <span class="text-muted-foreground">·</span>
          <button type="button" class="text-primary hover:underline" data-acao="filtro-limpar" @click="marcarTodas(false)">Limpar</button>
        </div>
        <div class="border-t pt-1">
          <p v-if="!opcoes.length" class="px-1 py-1 text-muted-foreground">Nenhuma opção</p>
          <label
            v-for="o in opcoes"
            v-show="!nomeEscondido(o, busca)"
            :key="o.valor"
            class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
            :title="o.rotulo"
            :data-opcao="o.valor"
          >
            <input
              type="checkbox"
              class="size-4 shrink-0 accent-primary"
              :checked="!desmarcados.includes(o.valor)"
              @change="marcar(o.valor, ($event.target as HTMLInputElement).checked)"
            />
            <!-- M-998: quem usa pode pôr algo ao lado do nome (Marketing › Lives: o símbolo da plataforma). -->
            <slot name="opcao" :opcao="o"><span class="truncate">{{ o.rotulo }}</span></slot>
          </label>
        </div>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>
