<script setup lang="ts">
// O cabeçalho da Caixa por origem (M-860): Plataforma | Conta | Equipe | Layout | Arquivadas. Sai o
// menu "PLATAFORMA [Todas]" (no celular, sem a coluna das origens, ele continua). Plataforma, Conta
// (nome repetido = uma opção) e Equipe (o Nome do cadastro, A–Z, e —): caixinhas A–Z. Conta e Equipe valem só
// para o bloco Contas; o Plataforma é o MESMO filtro do "Filtrar" do bloco Contas no Layout e, desde a
// M-879 (14/12/2026), filtra também as conversas (`filtroDasConversas`). Layout = a peça das tabelas novas (a da Vendas):
// "Marcar todas · Limpar · Ordem original", e por bloco a alça, a caixinha e o "Filtrar". Arquivadas
// desligado: só as contas ativas; ligado (cor do tema): SÓ as arquivadas; o número vermelho é a soma
// do vermelho da Caixa delas (nunca as não lidas da plataforma) e some no zero.
import { computed, onMounted, ref, watch } from 'vue'
import { Archive } from 'lucide-vue-next'
import {
  BLOCOS_DA_CAIXA,
  FILTRO_CONTA,
  FILTRO_EQUIPE,
  FILTRO_PLATAFORMA,
  contador,
  opcoesDeConta,
  opcoesDeEquipe,
  opcoesDePlataforma,
  opcoesDeRede,
  opcoesDeSite,
  opcoesDeZap,
  type LayoutCaixa,
  type RedeDoCadastro,
  type ResumoPorOrigem,
} from '~/components/AtendimentoCaixaOrigens.vue'
import { nomeDoGrupo, type Resumo } from '~/components/AtendimentoPlataforma.vue'
import type { OpcaoFiltro } from '~/lib/importacaoFiltros'

type Ordem = {
  lista: { value: readonly { chave: string; rotulo: string }[] }
  original: () => void
  pegar: (chave: string, e: PointerEvent) => void
  classe: (chave: string) => Record<string, boolean>
  estilo: (chave: string) => Record<string, string> | undefined
  dica: string
}
const props = defineProps<{ resumo: Resumo | null; ordem: Ordem }>()
const layout = defineModel<LayoutCaixa>('layout', { required: true })

const r = computed(() => props.resumo as ResumoPorOrigem | null)
const contas = computed(() => r.value?.contas || [])
const doEstado = computed(() => contas.value.filter((c) => (layout.value.arquivadas ? c.arquivada : !c.arquivada)))
const opPlataforma = computed(() => opcoesDePlataforma(contas.value, nomeDoGrupo))
const opConta = computed(() => opcoesDeConta(doEstado.value))
const opEquipe = computed(() => opcoesDeEquipe(contas.value))
// As redes do cadastro (as 6 de hoje), para o "Filtrar" das Redes sociais listar todas: lido uma vez,
// só quando o /resumo traz o bloco (administrador). Falhou: ficam as do /resumo.
const { api } = useApi()
const cadastroDeRedes = ref<RedeDoCadastro[]>([])
let pediuCadastro = false
async function lerCadastroDeRedes() {
  if (pediuCadastro || !(r.value?.redes || []).length) return
  pediuCadastro = true
  try {
    const lista = await api<unknown>('/api/redes-sociais-cadastro')
    if (Array.isArray(lista)) cadastroDeRedes.value = lista.filter((x): x is RedeDoCadastro => !!x && typeof (x as RedeDoCadastro).codigo === 'string')
  } catch {
    // sem o cadastro: as redes do /resumo
  }
}
onMounted(lerCadastroDeRedes)
watch(() => (r.value?.redes || []).length, () => { void lerCadastroDeRedes() })
const opcoesDoLayout = computed<Record<string, OpcaoFiltro[]>>(() => ({
  [FILTRO_PLATAFORMA]: opPlataforma.value,
  redes: opcoesDeRede(r.value?.redes || [], cadastroDeRedes.value),
  sites: opcoesDeSite(r.value?.sites || []),
  whatsapp: opcoesDeZap(r.value?.whatsapp || []),
}))
const colunas = computed(() => props.ordem.lista.value.map((b) => ({ chave: b.chave, rotulo: BLOCOS_DA_CAIXA.find((x) => x.chave === b.chave)?.rotulo || b.rotulo })))
// O vermelho das arquivadas: o /resumo manda a soma (M-855); a API sem ela, a soma das contas.
const naoLidasArquivadas = computed(() => {
  const n = r.value?.nao_lidas_arquivadas
  if (typeof n === 'number') return n
  return contas.value.filter((c) => c.arquivada).reduce((s, c) => s + (Number(c.nao_lidas_duoke) || 0), 0)
})

function desmarcados(filtro: string): string[] {
  return layout.value.filtros[filtro] || []
}
function filtrar(filtro: string, v: string[]) {
  layout.value = { ...layout.value, filtros: { ...layout.value.filtros, [filtro]: [...new Set(v)] } }
}
function ocultar(v: string[]) {
  layout.value = { ...layout.value, ocultos: [...new Set(v)] }
}
function alternarArquivadas() {
  layout.value = { ...layout.value, arquivadas: !layout.value.arquivadas }
}
</script>

<template>
  <div class="flex flex-wrap items-center gap-2" data-caixa-filtros>
    <AtendimentoCaixaFiltroBotao rotulo="Plataforma" acao="caixa-plataforma" :opcoes="opPlataforma" dica="Filtra o bloco Contas e as conversas" :desmarcados="desmarcados(FILTRO_PLATAFORMA)" @update:desmarcados="(v: string[]) => filtrar(FILTRO_PLATAFORMA, v)" />
    <AtendimentoCaixaFiltroBotao rotulo="Conta" acao="caixa-conta" :opcoes="opConta" :desmarcados="desmarcados(FILTRO_CONTA)" @update:desmarcados="(v: string[]) => filtrar(FILTRO_CONTA, v)" />
    <AtendimentoCaixaFiltroBotao rotulo="Equipe" acao="caixa-equipe" :opcoes="opEquipe" :desmarcados="desmarcados(FILTRO_EQUIPE)" @update:desmarcados="(v: string[]) => filtrar(FILTRO_EQUIPE, v)" />
    <LayoutColunasMenu
      :colunas="colunas"
      :ocultas="layout.ocultos"
      :filtros="layout.filtros"
      :opcoes="opcoesDoLayout"
      :ordem="ordem"
      @update:ocultas="ocultar"
      @filtrar="filtrar"
    />
    <button
      type="button"
      class="inline-flex h-8 items-center gap-1 rounded-md border px-2 text-xs"
      :class="layout.arquivadas ? 'border-primary bg-primary text-primary-foreground hover:bg-primary' : 'text-muted-foreground hover:bg-muted'"
      :aria-pressed="layout.arquivadas"
      :title="layout.arquivadas ? 'Mostrando SÓ as contas arquivadas (Redes, Sites e WhatsApp ficam). Clique para voltar às ativas.' : 'Mostrar só as contas arquivadas (Redes, Sites e WhatsApp ficam)'"
      data-acao="caixa-arquivadas"
      @click="alternarArquivadas"
    >
      <Archive class="h-3.5 w-3.5" />Arquivadas
      <span
        v-if="naoLidasArquivadas"
        class="ml-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-semibold leading-none text-white tabular-nums"
        :title="`${naoLidasArquivadas} mensagem(ns) não lida(s) do cliente nas contas arquivadas`"
        data-arquivadas-nao-lidas
      >{{ contador(naoLidasArquivadas) }}</span>
    </button>
  </div>
</template>
