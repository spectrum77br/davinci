<script setup lang="ts">
// Cadastros › Marketing › Insumos (M-789, Prévia 145, 11/12/2026, pedido do dono: "crie um cadastro
// de insumos com as colunas: tipo, nome, vencimento, valor, obs"; avisa o vencimento como a Pagar).
// - Colunas: caixinha, Tipo (centro), Nome, Vencimento (dd/mm/aaaa, centro), Valor (1.234,56 à
//   direita; zero e negativo como estão) e Obs (quebra linha). Vazio = "—". Linhas em A–Z pelo Nome,
//   empate pelo Vencimento (lib/marketingInsumos.ordenarInsumos).
// - Barra: Layout (as colunas, a ordem e o Filtrar em Tipo e Nome: a peça comum
//   components/LayoutColunasMenu.vue) | Excel | Atualizar | + Incluir e, à direita, Selecionar todos |
//   lixeira (exclui de vez) | "N insumos · 0 selecionados" (a peça da M-550). Mudar o Filtrar ou o
//   Atualizar limpam a seleção (nunca se exclui linha escondida).
// - Clicar na linha abre a janela de editar. Incluir/editar: Tipo* (o menu com os Tipos de
//   /api/marketing-tipos, A–Z), Nome*, Vencimento, Valor (vazio, zero e negativo valem) e Obs (até
//   2000). O nome pode repetir (a hostinguer tem 10).
// - A bolinha vermelha da subaba Insumos (insumo vencido ou vencendo até amanhã) vem do AppSidebar
//   (/api/marketing-insumos/vencendo-count); salvar ou excluir aqui pede a contagem de novo.
// - Permissão: só administrador (a aba `adminOnly`, a página com o middleware `admin` e o servidor).
//   Os botões ainda conferem o isAdmin para quem deixa de ser administrador com a tela aberta.
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, Download, Loader2, Plus, RefreshCw, X } from 'lucide-vue-next'
import { caixasLigado, chaveNome, opcoesDeNomes, passaCaixas, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { isoToday } from '~/lib/date'
import {
  ALINHAMENTO, COLUNAS, COLUNAS_COM_FILTRO, NOME_INSUMO_MAX, OBS_MAX, VAZIO, corpoDo, csvInsumos, formularioDe,
  formularioVazio, msgErro, mudancas, ordenarInsumos, ordenarTipos, textoDaColuna,
  type ChaveColuna, type Formulario, type Insumo, type Tipo,
} from '~/lib/marketingInsumos'

definePageMeta({
  path: '/cadastros/marketing-insumos',
  middleware: ['admin'],
})

useAjuda({
  titulo: 'Cadastros',
  conteudo: [
    {
      titulo: 'Como ler a tabela',
      itens: [
        { termo: 'Insumos', texto: 'domínios, servidores, IAs… com o Tipo, o vencimento, o valor e a observação. Em A–Z pelo Nome.' },
        { termo: 'Bolinha vermelha', texto: 'na aba Insumos quando há insumo vencido ou vencendo até amanhã. Às 08:05 o sino avisa os que vencem hoje ou amanhã.' },
        { termo: 'Editar', texto: 'clique na linha.' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Layout', texto: 'escolhe as colunas, a ordem e filtra por Tipo e Nome. Com filtro ligado, o botão fica cheio.' },
        { termo: 'Excel', texto: 'baixa todos os insumos.' },
        { termo: 'Atualizar', texto: 'busca a lista de novo (e limpa a seleção).' },
        { termo: '+ Incluir', texto: 'insumo novo: Tipo e Nome são obrigatórios; o Valor aceita zero e negativo.' },
        { termo: 'Lixeira', texto: 'exclui de vez os insumos marcados.' },
      ],
    },
  ],
})

const ROTA = '/api/marketing-insumos'
const SO_ADMIN = 'Só administrador'

const { api } = useApi()
const isAdmin = useIsAdmin()
// A bolinha da subaba (o AppSidebar busca a cada 15 s; aqui, logo depois de mudar algo).
const pendentesInsumos = useState<number>('davinci.pendentes.insumos', () => 0)

const insumos = ref<Insumo[]>([])
const tipos = ref<Tipo[]>([])
const carregando = ref(false)
const erro = ref<string | null>(null)

let leitura = 0
async function carregar() {
  const atual = ++leitura
  carregando.value = true
  erro.value = null
  try {
    const lista = await api<Insumo[]>(ROTA)
    if (atual === leitura) insumos.value = ordenarInsumos(Array.isArray(lista) ? lista : [])
  } catch (e) {
    if (atual === leitura) erro.value = msgErro(e)
  } finally {
    if (atual === leitura) carregando.value = false
  }
}

let leituraTipos = 0
async function carregarTipos() {
  const atual = ++leituraTipos
  try {
    const r = await api<Tipo[]>('/api/marketing-tipos')
    if (atual === leituraTipos) tipos.value = ordenarTipos(Array.isArray(r) ? r : [])
  } catch (e) {
    // Sem a lista, o menu do Tipo fica vazio: o motivo na janela (e não só o "Escolha o Tipo.").
    // Resposta de uma abertura anterior da janela não conta.
    if (atual === leituraTipos && janela.value) erroJanela.value = `Não carregou os Tipos: ${msgErro(e)}`
  }
}

async function contarVencendo() {
  try {
    const r = await api<{ count: number }>(`${ROTA}/vencendo-count`)
    pendentesInsumos.value = r?.count ?? 0
  } catch {
    // O AppSidebar busca de novo em 15 s.
  }
}

// ── Layout ▾: colunas à vista, ordem e Filtrar (Tipo e Nome) ───────────
const ordem = useOrdemColunas(COLUNAS, { chave: 'cadastroMarketingInsumos.colunasOrdem' })
const colunasOrdenadas = ordem.lista
const colunasOcultas = ref<string[]>([])
const CHAVE_OCULTAS = 'cadastroMarketingInsumos.colunasOcultas'
onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(CHAVE_OCULTAS) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
  } catch { /* sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try { localStorage.setItem(CHAVE_OCULTAS, v.join(',')) } catch { /* só nesta visita */ }
  })
})
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))

// O Filtrar guarda as caixas DESMARCADAS de cada coluna (tudo marcado = sem filtro). Coluna sem
// opções não tem "Filtrar" (a peça): só Tipo e Nome têm.
const filtros = reactive<Record<string, string[]>>({})
const opcoes = computed(() => Object.fromEntries(
  COLUNAS.map((c) => [c.chave, COLUNAS_COM_FILTRO.includes(c.chave)
    ? opcoesDeNomes(insumos.value.map((i) => textoDaColuna(i, c.chave)))
    : []]),
) as Record<string, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
const visiveis = computed(() => insumos.value.filter((i) => COLUNAS_COM_FILTRO.every((chave) =>
  passaCaixas(chaveNome(textoDaColuna(i, chave)), filtros[chave], opcoes.value[chave]))))
const algumFiltro = computed(() => COLUNAS_COM_FILTRO.some((chave) => caixasLigado(filtros[chave], opcoes.value[chave])))

function celula(i: Insumo, chave: ChaveColuna): string {
  return textoDaColuna(i, chave) || VAZIO
}

// ── Selecionar e excluir vários (a peça da M-550) ──────────────────────
const rotaLote = rotaDeLote<Insumo>({ api, url: `${ROTA}/excluir-varios`, idDe: (i) => i.id })
const selecao = useSelecaoLote<Insumo>({
  itens: visiveis,
  idDe: (i) => i.id,
  nomeDe: (i) => (i.vencimento ? `${i.nome} · ${textoDaColuna(i, 'vencimento')}` : i.nome),
  singular: 'insumo',
  plural: 'insumos',
  genero: 'o',
  limparAo: [() => JSON.stringify(filtros)],
  excluir: {
    pode: isAdmin,
    dica: SO_ADMIN,
    lote: rotaLote.lote,
  },
  aoTerminar: async () => {
    await carregar()
    void contarVencendo()
  },
})

function atualizar() {
  selecao.limpar()
  void contarVencendo()
  return carregar()
}

// ── Excel (como o da Redes sociais: .csv) ──────────────────────────────
function baixarExcel() {
  if (!insumos.value.length) return
  const blob = new Blob(['﻿' + csvInsumos(insumos.value)], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `cadastros-marketing-insumos-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

// ── Incluir / editar ──────────────────────────────────────────────────
const janela = ref(false)
const editando = ref<Insumo | null>(null)
const form = ref<Formulario>(formularioVazio())
const salvando = ref(false)
const erroJanela = ref<string | null>(null)
// O tipo do insumo que não está mais no menu (não acontece: o tipo em uso não sai), por garantia.
const tiposDoMenu = computed(() => {
  const e = editando.value
  if (!e || tipos.value.some((t) => t.id === e.tipo_id)) return tipos.value
  return ordenarTipos([...tipos.value, { id: e.tipo_id, nome: e.tipo, insumos: 0 }])
})

function abrir(i: Insumo | null) {
  if (!isAdmin.value) return
  editando.value = i
  form.value = i ? formularioDe(i) : formularioVazio()
  erroJanela.value = null
  janela.value = true
  void carregarTipos()
}
function fechar() {
  if (!salvando.value) janela.value = false
}

async function salvar() {
  if (salvando.value) return
  const r = corpoDo(form.value)
  if ('erro' in r) {
    erroJanela.value = r.erro
    return
  }
  salvando.value = true
  erroJanela.value = null
  try {
    if (editando.value) {
      const mudou = mudancas(formularioDe(editando.value), form.value, r.corpo)
      if (Object.keys(mudou).length) await api(`${ROTA}/${editando.value.id}`, { method: 'PATCH', body: mudou })
    } else {
      await api(ROTA, { method: 'POST', body: r.corpo })
    }
    janela.value = false
    await carregar()
    void contarVencendo()
  } catch (e) {
    erroJanela.value = msgErro(e)
  } finally {
    salvando.value = false
  }
}

await carregar()
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <CadastrosTopo>
      <CadastrosSubAbas />
      <template #barra>
        <LayoutColunasMenu
          v-model:ocultas="colunasOcultas"
          :colunas="colunasOrdenadas"
          :filtros="filtros"
          :opcoes="opcoes"
          :ordem="ordem"
          @filtrar="filtrar"
        />
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!insumos.length"
          title="Baixar todas as informações desta tabela"
          data-acao="excel"
          @click="baixarExcel"
        >
          <Download class="h-4 w-4 mr-1" /> Excel
        </button>
        <button class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!isAdmin"
          :title="isAdmin ? undefined : SO_ADMIN"
          data-acao="incluir"
          @click="abrir(null)"
        >
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <SelecaoLoteBarra :selecao="selecao" class="ml-auto" />
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4" /> {{ erro }}
    </div>

    <SelecaoLoteResultado :selecao="selecao" />

    <!-- Moldura de três fileiras (CadastrosTopo): rola por dentro a partir de 1024px. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))]">
      <table class="tabela-padrao w-full min-w-[760px] border-collapse" data-tabela-insumos>
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="w-8 px-2 py-2" aria-label="Seleção" data-coluna="selecao"></th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="px-2 py-2 whitespace-nowrap"
              :class="ALINHAMENTO[c.chave]"
              v-bind="ordem.cabecalho(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="carregando && !insumos.length">
            <td :colspan="colunasVisiveis.length + 1" class="text-center py-6 text-xs text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-else-if="!visiveis.length">
            <td :colspan="colunasVisiveis.length + 1" class="text-center py-6 text-xs text-muted-foreground" data-vazio>
              {{ algumFiltro ? 'Nenhum insumo com este filtro.' : 'Nenhum insumo.' }}
            </td>
          </tr>
          <tr
            v-for="i in visiveis"
            :key="i.id"
            class="h-8"
            :class="{ 'cursor-pointer': isAdmin }"
            :tabindex="isAdmin ? 0 : undefined"
            :data-insumo="i.id"
            @click="abrir(i)"
            @keydown.enter.self="abrir(i)"
          >
            <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="i" />
            </td>
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="px-2 py-1"
              :class="[ALINHAMENTO[c.chave], c.chave === 'obs' ? 'whitespace-pre-line break-words min-w-[12rem]' : c.chave === 'nome' ? '' : 'whitespace-nowrap']"
              :data-coluna="c.chave"
            >{{ celula(i, c.chave) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Incluir / editar -->
    <div
      v-if="janela"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="insumo"
      @click.self="fechar"
    >
      <form class="w-full max-w-md max-h-[calc(100vh-2rem)] overflow-y-auto rounded-lg border border-border bg-background p-4 shadow-xl space-y-3" @submit.prevent="salvar">
        <div class="flex items-center justify-between">
          <h3 class="font-semibold text-sm">{{ editando ? 'Editar insumo' : 'Incluir insumo' }}</h3>
          <button type="button" class="p-1 hover:bg-muted rounded" title="Fechar" @click="fechar"><X class="h-4 w-4" /></button>
        </div>
        <div v-if="erroJanela" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2" role="alert" data-aviso="erro">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ erroJanela }}
        </div>
        <label class="block text-xs text-muted-foreground">
          Tipo *
          <select v-model="form.tipo_id" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="tipo_id">
            <option value="">—</option>
            <option v-for="t in tiposDoMenu" :key="t.id" :value="t.id">{{ t.nome }}</option>
          </select>
        </label>
        <label class="block text-xs text-muted-foreground">
          Nome *
          <input v-model="form.nome" type="text" :maxlength="NOME_INSUMO_MAX" placeholder="ex.: hostinguer" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="nome" />
        </label>
        <div class="grid grid-cols-2 gap-2">
          <label class="block text-xs text-muted-foreground">
            Vencimento
            <input v-model="form.vencimento" type="date" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="vencimento" />
          </label>
          <label class="block text-xs text-muted-foreground">
            Valor
            <input v-model="form.valor" type="text" inputmode="decimal" placeholder="1.234,56" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground text-right" data-campo="valor" />
          </label>
        </div>
        <label class="block text-xs text-muted-foreground">
          Obs
          <textarea v-model="form.obs" rows="4" :maxlength="OBS_MAX" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="obs"></textarea>
        </label>
        <p class="text-[11px] text-muted-foreground" data-nota="valor">O Valor pode ficar vazio, ser zero ou negativo.</p>
        <div class="flex justify-end gap-2">
          <Button type="button" size="sm" variant="ghost" :disabled="salvando" @click="fechar">Cancelar</Button>
          <Button type="submit" size="sm" :disabled="salvando" data-acao="salvar">
            <Loader2 v-if="salvando" class="size-4 mr-1 animate-spin" /> Salvar
          </Button>
        </div>
      </form>
    </div>
  </div>
</template>
