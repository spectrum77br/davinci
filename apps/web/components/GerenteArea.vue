<script setup lang="ts">
// Gerentes (M-718, 10/12/2026, Prévia 132): a aba "Gerente" fora da Vendas, com as sub-abas
// Tarefas | Resumo da Vendas (a mesma tela: PrecosTarefas e PrecosResumo) e a lista PRÓPRIA da área
// (`area` nas rotas). Quem vê: lib/gerentes.ts (M-823: só o administrador; o servidor confere de
// novo). Incluir, editar e excluir: só o administrador, como na Vendas (os componentes).
// M-823 (Eduardo 12/12/2026): + a sub-aba "Chamados" depois de Tarefas | Resumo, nas áreas do mapa
// (lib/gerentes.ts, ORIGENS_DO_GERENTE): a tabela da tela Chamados (ChamadosPainel, modo 'gerente')
// só com as origens da área, e o "+ Abrir chamado" com a origem da área já marcada.
import { computed, ref, watch } from 'vue'
import {
  fraseResumoVazio,
  fraseTarefasVazia,
  origensDoGerente,
  origensParaAbrir,
  podeVerResumo,
  podeVerTarefas,
  temChamados,
  type AreaGerente,
} from '~/lib/gerentes'

type SubAba = 'tarefas' | 'resumo' | 'chamados'

const props = defineProps<{
  area: AreaGerente
  // A sub-aba pedida ('tarefas', 'resumo' ou 'chamados'; o link do sino abre o Resumo).
  aba?: string
}>()

const auth = useAuthStore()
const verTarefas = computed(() => podeVerTarefas(auth.user, props.area))
const verResumo = computed(() => podeVerResumo(auth.user, props.area))
// A sub-aba Chamados: quem vê o Gerente (o administrador) e só nas áreas do mapa.
const verChamados = computed(() => (verTarefas.value || verResumo.value) && temChamados(props.area))
const origens = computed(() => origensDoGerente(props.area))
const origensAbrir = computed(() => origensParaAbrir(props.area))

// M-723: a sub-aba escolhida volta para quem usa (v-model:aba), para o endereço acompanhar (o F5
// da Conciliação volta ao Resumo do Gerente). Quem não liga o v-model não muda nada.
const emit = defineEmits<{ (e: 'update:aba', v: SubAba): void }>()

const ehSubAba = (v: unknown): v is SubAba => v === 'tarefas' || v === 'resumo' || v === 'chamados'
const escolhida = ref<SubAba>(ehSubAba(props.aba) ? props.aba : 'tarefas')
watch(() => props.aba, (v) => {
  if (ehSubAba(v)) escolhida.value = v
})
watch(escolhida, (v) => {
  if (v !== props.aba) emit('update:aba', v)
})
// A sub-aba da tela: a escolhida, se a pessoa a vê; senão, a primeira que ela vê.
const aba = computed<SubAba | ''>(() => {
  if (escolhida.value === 'resumo' && verResumo.value) return 'resumo'
  if (escolhida.value === 'chamados' && verChamados.value) return 'chamados'
  if (verTarefas.value) return 'tarefas'
  if (verResumo.value) return 'resumo'
  return ''
})

// M-722: a Marketing não tem centro (a lista e o Resumo dela não usam os centros). M-728: nem a
// Contas (o Centro de custo dela é o do cadastro de centros, que vem nas opções da lista). M-801: nem
// a Valuation e a Compras. M-825: nem o Jurídico. São as AREAS_SEM_CENTRO_WEB de lib/gerentes.ts, escritas aqui por
// extenso (sem nome novo no import, que os testes das telas dublam; tests/gerentes-m718.cjs confere cada área).
const centros = useCentrosDasTarefas(
  props.area !== 'marketing' && props.area !== 'contas' && props.area !== 'valuation' && props.area !== 'compras'
  && props.area !== 'juridico',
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
      <button
        v-if="verChamados"
        type="button"
        class="aba-padrao"
        :class="aba === 'chamados' ? 'aba-ativa' : ''"
        data-subaba-chamados
        @click="escolhida = 'chamados'"
      >
        Chamados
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
    <ChamadosPainel
      v-else-if="aba === 'chamados'"
      :key="`chamados-${area}`"
      :origens="origens"
      modo="gerente"
      :origens-abrir="origensAbrir"
      data-gerente-chamados
    />
  </div>
</template>
