<script setup lang="ts">
// Gerentes (M-718, 10/12/2026, Prévia 132): a aba "Gerente" fora da Vendas, com as sub-abas
// Tarefas | Resumo da Vendas (a mesma tela: PrecosTarefas e PrecosResumo) e a lista PRÓPRIA da área
// (`area` nas rotas). Quem vê: lib/gerentes.ts (a permissão de cada pedido; o servidor confere de
// novo). Incluir, editar e excluir: só o administrador, como na Vendas (os componentes).
import { computed, ref, watch } from 'vue'
import {
  fraseResumoVazio,
  fraseTarefasVazia,
  podeVerResumo,
  podeVerTarefas,
  type AreaGerente,
} from '~/lib/gerentes'

const props = defineProps<{
  area: AreaGerente
  // A sub-aba pedida ('tarefas' ou 'resumo'; o link do sino abre o Resumo).
  aba?: string
}>()

const auth = useAuthStore()
const verTarefas = computed(() => podeVerTarefas(auth.user, props.area))
const verResumo = computed(() => podeVerResumo(auth.user, props.area))

// M-723: a sub-aba escolhida volta para quem usa (v-model:aba), para o endereço acompanhar (o F5
// da Conciliação volta ao Resumo do Gerente). Quem não liga o v-model não muda nada.
const emit = defineEmits<{ (e: 'update:aba', v: 'tarefas' | 'resumo'): void }>()

const escolhida = ref<'tarefas' | 'resumo'>(props.aba === 'resumo' ? 'resumo' : 'tarefas')
watch(() => props.aba, (v) => {
  if (v === 'resumo' || v === 'tarefas') escolhida.value = v
})
watch(escolhida, (v) => {
  if (v !== props.aba) emit('update:aba', v)
})
// A sub-aba da tela: a escolhida, se a pessoa a vê; senão, a outra.
const aba = computed<'tarefas' | 'resumo' | ''>(() => {
  if (escolhida.value === 'resumo' && verResumo.value) return 'resumo'
  if (verTarefas.value) return 'tarefas'
  if (verResumo.value) return 'resumo'
  return ''
})

// M-722: a Marketing não tem centro (a lista e o Resumo dela não usam os centros). M-728: nem a
// Contas (o Centro de custo dela é o do cadastro de centros, que vem nas opções da lista). M-801: nem
// a Valuation e a Compras. São as AREAS_SEM_CENTRO_WEB de lib/gerentes.ts, escritas aqui por extenso
// (sem nome novo no import, que os testes das telas dublam; tests/gerentes-m718.cjs confere cada área).
const centros = useCentrosDasTarefas(
  props.area !== 'marketing' && props.area !== 'contas' && props.area !== 'valuation' && props.area !== 'compras',
)
</script>

<template>
  <div class="space-y-3" data-gerente :data-area="area">
    <div v-if="aba" class="abas-padrao" data-subabas-gerente>
      <button
        v-if="verTarefas"
        type="button"
        class="aba-padrao"
        :class="aba === 'tarefas' ? 'aba-ativa' : ''"
        data-subaba-tarefas
        @click="escolhida = 'tarefas'"
      >
        Tarefas
      </button>
      <button
        v-if="verResumo"
        type="button"
        class="aba-padrao"
        :class="aba === 'resumo' ? 'aba-ativa' : ''"
        data-subaba-resumo
        @click="escolhida = 'resumo'"
      >
        Resumo
      </button>
    </div>
    <p v-else class="text-sm text-muted-foreground" data-gerente-sem-acesso>Sem acesso ao Gerente.</p>

    <PrecosTarefas
      v-if="aba === 'tarefas'"
      :key="`tarefas-${area}`"
      :area="area"
      :departamentos="centros"
      :vazio="fraseTarefasVazia(area)"
    />
    <PrecosResumo
      v-else-if="aba === 'resumo'"
      :key="`resumo-${area}`"
      :area="area"
      :departamentos="centros"
      :vazio="fraseResumoVazio(area)"
    />
  </div>
</template>
