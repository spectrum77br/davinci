<script setup lang="ts">
// Cadastros › Pedidos transições (M-172, Harry 29/11/2026): o quadro de transições de situação dos
// pedidos de venda — uma linha por par "Situação de origem → Situação de destino", com as três
// ações (Estornar contas, Estornar estoque, Lançar estoque) e o Status (Ativa / Inativa). Nasce com
// as 38 transições usadas hoje (migration 0532), entre elas a nova Aguardando Cancelamento → Em
// aberto. Em paralelo ao sistema de hoje: a tabela não recusa troca nem mexe em estoque ou contas —
// as ações são só o desenho (valem quando cada conta sair do sistema de hoje).
// Molde: a sub-aba Categoria de venda (pages/cadastro-produtos.vue) — título = nome da sub-aba, sem
// frase; barra Layout | Excel | Atualizar | + Novo cadastro (btn btn-sm h-7 py-0); Layout que só
// filtra linhas (caixinhas por coluna, "Marcar todas · Limpar", borda azul com filtro ligado); Excel
// com todas as linhas no .csv do molde; lápis e lixeira (sempre com confirmação).
// Quem vê: `cadastro_produtos` (view), a mesma das outras sub-abas de produtos de Cadastros.
// Criar, editar e excluir: só administrador — o `pode_editar` do GET (sem ele, o papel da pessoa);
// para os outros, lápis, lixeira e "+ Novo cadastro" nem aparecem (o servidor recusa do mesmo jeito).
// Rotas (routers/pedido_transicoes.py, contrato M-172…M-182 §4.2): GET /api/pedido-transicoes (a
// lista, em A–Z por origem e destino, e o `pode_editar`), GET /api/pedido-transicoes/situacoes (as
// situações ativas em A–Z: as caixinhas de escolha única da janela), POST, PUT /{id} e DELETE /{id}.
// A frase cinza "Escolha a situação de origem e a de destino." é da tela (nada vai ao servidor);
// as vermelhas ("Escolha situações diferentes.", "Essa transição já existe.", …) vêm do servidor
// (detail.message). O Histórico (Sistema › Histórico) registra cada mudança sozinho.
// Letras do padrão (M-172 item 8): título 22px/600 (PageHeader); botões 12px/500, 28px; cabeçalho
// 11px/600 em cinza-claro; célula 12px; linha 32px; caixinha 16px; moldura a do molde; janela:
// título 16px/600, rótulos 11px/600, campos 28px; menu do campo 256px.
// M-413 (Harry 03/12/2026): o topo é o de Cadastros (components/CadastrosTopo.vue): título
// "Cadastros", as duas fileiras e a barra Layout | Excel | Atualizar | + Novo cadastro, da esquerda
// (Atualizar e Novo cadastro cheios na cor do tema; o menu do Layout abre alinhado à esquerda do
// botão). Saiu o título "Pedidos transições". A tabela é a de antes; só a moldura muda.
// M-541 (Harry 06/12/2026): coluna "Reserva" entre Lançar estoque e Status, só leitura, calculada
// na hora pela própria linha (nada novo gravado): o que a transição faz com a reserva de estoque do
// pedido (Ativa / Desativar / Fica como está). Entra no Layout, no Excel e na ajuda da tela; na
// janela de edição aparece embaixo das Ações e muda junto com as caixinhas e o destino.
import { isoToday } from '~/lib/date'
import { AlertCircle, ChevronDown, Download, Loader2, Pencil, Plus, RefreshCw, Trash2, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'

definePageMeta({
  path: '/cadastros/pedidos-transicoes',
  middleware: ['permission'],
  permission: { resource: 'cadastro_produtos', action: 'view' },
})

type Situacao = { id: number; nome: string }
// A dica "Usada N vezes de … a …" (pelo histórico de situação dos pedidos; nula sem uso).
type Usos = { vezes: number; primeira: string; ultima: string }
type Transicao = {
  id: string
  origem: Situacao
  destino: Situacao
  estornar_contas: boolean
  estornar_estoque: boolean
  lancar_estoque: boolean
  ativa: boolean
  usos?: Usos | null
  criado_em?: string
  atualizado_em?: string
}
type CampoAcao = 'estornar_contas' | 'estornar_estoque' | 'lancar_estoque'
type CampoSituacao = 'origem' | 'destino'

// As três ações, na ordem das colunas (e das caixinhas da janela).
const ACOES: { campo: CampoAcao; titulo: string }[] = [
  { campo: 'estornar_contas', titulo: 'Estornar contas' },
  { campo: 'estornar_estoque', titulo: 'Estornar estoque' },
  { campo: 'lancar_estoque', titulo: 'Lançar estoque' },
]
const CAMPOS_SITUACAO: { campo: CampoSituacao; rotulo: string }[] = [
  { campo: 'origem', rotulo: 'Situação de origem *' },
  { campo: 'destino', rotulo: 'Situação de destino *' },
]

// A–Z em português, sem olhar acento nem maiúscula (como o servidor).
const az = (a: string, b: string) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })

// A ajuda da tela (o "?" do topo).
useAjuda({
  titulo: 'Cadastros',
  conteudo: [
    {
      titulo: 'Como ler a tabela',
      itens: [
        { termo: 'Situação de origem e Situação de destino', texto: 'a troca de situação do pedido (de → para).' },
        { termo: 'Estornar contas, Estornar estoque e Lançar estoque', texto: 'as ações marcadas na transição.' },
        { termo: 'Reserva', texto: 'O que a transição faz com a reserva de estoque do pedido: Ativa (o pedido passa a reservar), Desativar (a reserva sai) ou Fica como está.' },
        { termo: 'Status', texto: 'Ativa ou Inativa.' },
      ],
    },
  ],
})

const { api } = useApi()
const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'admin')

const transicoes = ref<Transicao[]>([])
// O `pode_editar` do GET; até ele chegar (ou se a leitura falhar), vale o papel da pessoa.
const podeEditarApi = ref<boolean | null>(null)
const podeEditar = computed(() => podeEditarApi.value ?? isAdmin.value)
const loading = ref(false)
const error = ref<string | null>(null)

// As frases das recusas (as mesmas do servidor): valem quando a resposta não traz a `message`.
const FRASES: Record<string, string> = {
  campos_vazios: 'Escolha a situação de origem e a de destino.',
  mesma_situacao: 'Escolha situações diferentes.',
  situacao_invalida: 'Escolha uma situação da lista.',
  transicao_repetida: 'Essa transição já existe.',
  nao_encontrada: 'Transição não encontrada.',
  admin_only: 'Só o administrador cria, edita ou exclui transições.',
  forbidden: 'Você não tem permissão para esta tela.',
}

// A frase que o servidor manda (detail.message) é frase de gente; o resto vira a frase do código.
function msgErro(e: any): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object' && !Array.isArray(d)) {
    if (d.message) return String(d.message)
    if (d.mensagem) return String(d.mensagem)
    if (d.code) return FRASES[d.code] || String(d.code)
  }
  if (typeof d === 'string') return FRASES[d] || d
  if (Array.isArray(d)) return 'Confira os campos e tente de novo.'
  return e?.message || 'erro'
}

async function load() {
  loading.value = true
  error.value = null
  try {
    const r = await api<{ transicoes: Transicao[]; pode_editar?: boolean }>('/api/pedido-transicoes')
    transicoes.value = r?.transicoes ?? []
    podeEditarApi.value = typeof r?.pode_editar === 'boolean' ? r.pode_editar : null
  } catch (e: any) {
    error.value = msgErro(e)
  } finally {
    loading.value = false
  }
}

await load()

// As linhas em A–Z pela origem e, dentro dela, pelo destino. O servidor já manda assim; a tela só
// garante (a lista que veio fica como veio).
const linhas = computed<Transicao[]>(() =>
  [...transicoes.value].sort((a, b) => az(a.origem.nome, b.origem.nome) || az(a.destino.nome, b.destino.nome)),
)

// O texto de cada célula (o mesmo no Layout e no Excel).
const simNao = (v: boolean) => (v ? 'Sim' : 'Não')
const statusTexto = (t: Transicao) => (t.ativa ? 'Ativa' : 'Inativa')

// M-541: a Reserva — o que a transição faz com a reserva de estoque do pedido, calculada na hora
// (nada gravado). Destino Em aberto: "Ativa" (o pedido passa a reservar, com ou sem caixinha);
// senão, com Estornar estoque ou Lançar estoque marcado: "Desativar" (a reserva sai); senão:
// "Fica como está". Vale para linha Ativa e Inativa.
const SITUACAO_EM_ABERTO = 6 // o id da situação "Em aberto"
const RESERVAS = ['Ativa', 'Desativar', 'Fica como está'] as const
type Reserva = (typeof RESERVAS)[number]
function reservaDe(destinoId: number | null | undefined, estornarEstoque: boolean, lancarEstoque: boolean): Reserva {
  if (destinoId === SITUACAO_EM_ABERTO) return 'Ativa'
  if (estornarEstoque || lancarEstoque) return 'Desativar'
  return 'Fica como está'
}
const reservaTexto = (t: Transicao): Reserva => reservaDe(t.destino?.id, t.estornar_estoque, t.lancar_estoque)

function numero(n: number): string {
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, '.')
}

// A dica da linha: quantas vezes a troca aconteceu e quando (sem uso, sem dica).
function dicaUsos(t: Transicao): string | undefined {
  const u = t.usos
  if (!u || !u.vezes) return undefined
  if (u.vezes === 1) return `Usada 1 vez, em ${u.primeira}`
  if (u.primeira === u.ultima) return `Usada ${numero(u.vezes)} vezes em ${u.primeira}`
  return `Usada ${numero(u.vezes)} vezes de ${u.primeira} a ${u.ultima}`
}

// ---------------------------------------------------------------- Excel (molde M-105)
// Todas as linhas (com ou sem filtro do Layout), na ordem da tela, com o texto da tela em cada
// célula; a coluna Ações não vai.
function linhasExcel(): string[][] {
  return [
    ['Situação de origem', 'Situação de destino', 'Estornar contas', 'Estornar estoque', 'Lançar estoque', 'Reserva', 'Status'],
    ...linhas.value.map((t) => [
      t.origem.nome,
      t.destino.nome,
      simNao(t.estornar_contas),
      simNao(t.estornar_estoque),
      simNao(t.lancar_estoque),
      reservaTexto(t),
      statusTexto(t),
    ]),
  ]
}

// O mesmo arquivo do Excel do molde: .csv com vírgula, tudo entre aspas e o BOM para o Excel abrir
// os acentos certos.
function baixarExcel() {
  if (!linhas.value.length) return
  const csv = linhasExcel().map(r => r.map(v => `"${String(v).replace(/"/g, '""')}"`).join(',')).join('\n')
  const blob = new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `cadastros-pedidos-transicoes-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

// ---------------------------------------------------------------- Layout ▾ (molde M-106): filtros de linha
// Um filtro por coluna (menos Ações): as duas situações (os nomes das linhas, em A–Z), as três ações
// ("Não" / "Sim"), a Reserva ("Ativa" / "Desativar" / "Fica como está", M-541) e o Status
// ("Ativa" / "Inativa"). A linha aparece quando os valores dela estão marcados em todos ao mesmo
// tempo. Começa tudo marcado; vale só para a tela (não grava; o Atualizar mantém o que está marcado).
type CampoFiltro = CampoSituacao | CampoAcao | 'reserva' | 'status'
type Filtro = { campo: CampoFiltro; titulo: string; largura: string }
const FILTROS_LAYOUT: Filtro[] = [
  { campo: 'origem', titulo: 'Situação de origem', largura: 'sm:w-[200px]' },
  { campo: 'destino', titulo: 'Situação de destino', largura: 'sm:w-[200px]' },
  // 144px: "Marcar todas · Limpar" numa linha só.
  ...ACOES.map((a) => ({ campo: a.campo, titulo: a.titulo, largura: 'sm:w-[144px]' })),
  { campo: 'reserva', titulo: 'Reserva', largura: 'sm:w-[144px]' },
  { campo: 'status', titulo: 'Status', largura: 'sm:w-[144px]' },
]
// As opções fixas: as três ações e o Status têm sempre as duas; a Reserva, as três.
const OPCOES_FIXAS: Partial<Record<CampoFiltro, string[]>> = {
  estornar_contas: ['Não', 'Sim'],
  estornar_estoque: ['Não', 'Sim'],
  lancar_estoque: ['Não', 'Sim'],
  reserva: [...RESERVAS],
  status: ['Ativa', 'Inativa'],
}

// O valor da linha em cada filtro (o mesmo texto da célula).
function valorDoFiltro(t: Transicao, campo: CampoFiltro): string {
  if (campo === 'origem') return t.origem.nome
  if (campo === 'destino') return t.destino.nome
  if (campo === 'reserva') return reservaTexto(t)
  if (campo === 'status') return statusTexto(t)
  return simNao(t[campo])
}

const semDesmarcadas = (): Record<CampoFiltro, string[]> => ({
  origem: [], destino: [], estornar_contas: [], estornar_estoque: [], lancar_estoque: [], reserva: [], status: [],
})
// Guarda as DESMARCADAS: vazio = tudo marcado (o começo). Assim uma situação nova, de linha
// cadastrada depois, já entra marcada.
const filtrosDesmarcados = ref<Record<CampoFiltro, string[]>>(semDesmarcadas())
// As opções de cada filtro (não dependem do que está marcado nos outros filtros).
const opcoesFiltro = computed<Record<CampoFiltro, string[]>>(() => {
  const r = semDesmarcadas()
  for (const f of FILTROS_LAYOUT) {
    r[f.campo] = OPCOES_FIXAS[f.campo] ?? [...new Set(linhas.value.map((t) => valorDoFiltro(t, f.campo)))].sort(az)
  }
  return r
})

function marcado(campo: CampoFiltro, valor: string): boolean {
  return !filtrosDesmarcados.value[campo].includes(valor)
}

function alternarFiltro(campo: CampoFiltro, valor: string, marcar: boolean) {
  const lista = filtrosDesmarcados.value[campo].filter((v) => v !== valor)
  if (!marcar) lista.push(valor)
  filtrosDesmarcados.value = { ...filtrosDesmarcados.value, [campo]: lista }
}

// "Marcar todas" / "Limpar" de um filtro só.
function marcarFiltro(campo: CampoFiltro, marcar: boolean) {
  filtrosDesmarcados.value = { ...filtrosDesmarcados.value, [campo]: marcar ? [] : [...opcoesFiltro.value[campo]] }
}

// Algum filtro ligado (alguma caixinha desmarcada): o botão Layout fica com a borda azul.
const filtroLigado = computed(() =>
  FILTROS_LAYOUT.some((f) => opcoesFiltro.value[f.campo].some((v) => !marcado(f.campo, v))),
)

// As linhas da tela: as que passam em todos os filtros ao mesmo tempo.
const transicoesVisiveis = computed(() =>
  linhas.value.filter((t) => FILTROS_LAYOUT.every((f) => marcado(f.campo, valorDoFiltro(t, f.campo)))),
)

// ---------------------------------------------------------------- + Novo cadastro / lápis
// Janela "Novo cadastro" / "Editar cadastro": as duas situações (campo sem seta, "—" vazio; o
// clique abre as caixinhas de escolha única com as situações ativas em A–Z), as três ações e o
// Status (caixinha "Ativa", marcada no novo).
const cadAberto = ref(false)
const cadEditando = ref<Transicao | null>(null)
const cadOrigem = ref<number | null>(null)
const cadDestino = ref<number | null>(null)
const cadAcoes = ref<Record<CampoAcao, boolean>>({ estornar_contas: false, estornar_estoque: false, lancar_estoque: false })
const cadAtiva = ref(true)
// M-541: a Reserva da janela, calculada na hora pelo destino e pelas caixinhas (nada vai ao servidor).
const cadReserva = computed<Reserva>(() =>
  reservaDe(cadDestino.value, cadAcoes.value.estornar_estoque, cadAcoes.value.lancar_estoque),
)
const cadAviso = ref<string | null>(null) // cinza: falta escolher (da tela, antes de enviar)
const cadErro = ref<string | null>(null) // vermelho: a recusa do servidor
const cadSalvando = ref(false)
// O menu aberto (um por vez): o da origem ou o do destino.
const menuAberto = ref<CampoSituacao | null>(null)

// As situações ativas (GET /situacoes, A–Z), lidas a cada abertura da janela.
const situacoes = ref<Situacao[]>([])
const situacoesCarregando = ref(false)
const situacoesErro = ref<string | null>(null)

async function carregarSituacoes() {
  situacoesCarregando.value = true
  situacoesErro.value = null
  try {
    const r = await api<{ situacoes: Situacao[] }>('/api/pedido-transicoes/situacoes')
    situacoes.value = r?.situacoes ?? []
  } catch (e: any) {
    situacoesErro.value = msgErro(e)
  } finally {
    situacoesCarregando.value = false
  }
}

// As opções das caixinhas: as situações ativas; no Editar, mais as da linha que não vieram (a
// situação ficou inativa depois — ela continua valendo nesta linha).
const opcoesSituacao = computed<Situacao[]>(() => {
  const lista = [...situacoes.value]
  const e = cadEditando.value
  if (e) {
    for (const s of [e.origem, e.destino]) if (!lista.some((x) => x.id === s.id)) lista.push(s)
  }
  return lista.sort((a, b) => az(a.nome, b.nome))
})

function valorDoCampo(campo: CampoSituacao): number | null {
  return campo === 'origem' ? cadOrigem.value : cadDestino.value
}

// O nome no campo (null = vazio, a tela mostra "—").
function nomeDoCampo(campo: CampoSituacao): string | null {
  const id = valorDoCampo(campo)
  if (id == null) return null
  return opcoesSituacao.value.find((s) => s.id === id)?.nome ?? `Situação ${id}`
}

// Escolha única: marcar uma troca a do campo e fecha o menu; clicar na marcada esvazia o campo.
function escolherSituacao(campo: CampoSituacao, id: number) {
  const novo = valorDoCampo(campo) === id ? null : id
  if (campo === 'origem') cadOrigem.value = novo
  else cadDestino.value = novo
  menuAberto.value = null
  cadAviso.value = null
  cadErro.value = null
}

function abrirMenu(campo: CampoSituacao, aberto: boolean) {
  if (aberto) menuAberto.value = campo
  else if (menuAberto.value === campo) menuAberto.value = null
}

function abrirCadastro(t: Transicao | null = null) {
  cadEditando.value = t
  cadOrigem.value = t ? t.origem.id : null
  cadDestino.value = t ? t.destino.id : null
  cadAcoes.value = {
    estornar_contas: !!t?.estornar_contas,
    estornar_estoque: !!t?.estornar_estoque,
    lancar_estoque: !!t?.lancar_estoque,
  }
  cadAtiva.value = t ? t.ativa : true
  cadAviso.value = null
  cadErro.value = null
  menuAberto.value = null
  cadAberto.value = true
  return carregarSituacoes()
}

function fecharCadastro() {
  cadAberto.value = false
  cadEditando.value = null
  menuAberto.value = null
}

async function salvarCadastro() {
  if (cadSalvando.value) return
  cadErro.value = null
  if (cadOrigem.value == null || cadDestino.value == null) {
    cadAviso.value = FRASES.campos_vazios
    return
  }
  cadAviso.value = null
  cadSalvando.value = true
  const body = {
    origem_id: cadOrigem.value,
    destino_id: cadDestino.value,
    estornar_contas: cadAcoes.value.estornar_contas,
    estornar_estoque: cadAcoes.value.estornar_estoque,
    lancar_estoque: cadAcoes.value.lancar_estoque,
    ativa: cadAtiva.value,
  }
  try {
    if (cadEditando.value) {
      await api(`/api/pedido-transicoes/${cadEditando.value.id}`, { method: 'PUT', body })
    } else {
      await api('/api/pedido-transicoes', { method: 'POST', body })
    }
    fecharCadastro()
    await load()
  } catch (e: any) {
    cadErro.value = msgErro(e)
  } finally {
    cadSalvando.value = false
  }
}

// ---------------------------------------------------------------- lixeira (sempre com confirmação)
const excluindo = ref<Transicao | null>(null)
const excluirErro = ref<string | null>(null)
const excluirCarregando = ref(false)

const textoExclusao = computed(() =>
  excluindo.value ? `Excluir a transição ${excluindo.value.origem.nome} → ${excluindo.value.destino.nome}?` : '',
)

function pedirExclusao(t: Transicao) {
  excluindo.value = t
  excluirErro.value = null
}

function fecharExclusao() {
  excluindo.value = null
  excluirErro.value = null
}

async function confirmarExclusao() {
  if (!excluindo.value || excluirCarregando.value) return
  excluirCarregando.value = true
  excluirErro.value = null
  try {
    await api(`/api/pedido-transicoes/${excluindo.value.id}`, { method: 'DELETE' })
    fecharExclusao()
    await load()
  } catch (e: any) {
    excluirErro.value = msgErro(e)
  } finally {
    excluirCarregando.value = false
  }
}
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- M-413 (03/12/2026): o topo de Cadastros (components/CadastrosTopo.vue): o título
         "Cadastros", as duas fileiras e a barra. Saiu o título "Pedidos transições" (a fileira já
         diz qual é). -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <!-- Layout | Excel | Atualizar | + Novo cadastro, no tamanho da barra do molde (btn btn-sm
           h-7 py-0: 12px, peso 500, 28px). O menu do Layout só filtra linhas. M-413: a barra da
           esquerda; Atualizar e Novo cadastro cheios na cor do tema; o menu abre alinhado à
           esquerda do botão (sem âncora: o próprio botão), sem sair da tela. -->
      <template #barra>
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="{ 'border-primary bg-primary text-primary-foreground hover:bg-primary/90 hover:text-primary-foreground': filtroLigado }"
              data-acao="layout"
            >
              Layout
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <button
            class="btn btn-sm h-7 py-0"
            :disabled="!linhas.length"
            title="Baixar todas as informações desta tabela"
            data-acao="excel"
            @click="baixarExcel"
          >
            <Download class="h-4 w-4 mr-1" /> Excel
          </button>
          <button class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="load">
            <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': loading }" /> Atualizar
          </button>
          <button v-if="podeEditar" class="btn btn-sm btn-primary h-7 py-0" data-acao="novo-cadastro" @click="abrirCadastro()">
            <Plus class="size-4 mr-1" /> Novo cadastro
          </button>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-layout
              class="z-[70] max-w-[calc(100vw-16px)] max-h-[var(--reka-popover-content-available-height)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
            >
              <!-- Sem largura para os sete filtros lado a lado, eles descem para a linha de baixo
                   (no celular, um embaixo do outro). -->
              <div class="flex flex-col gap-3 sm:flex-row sm:flex-wrap">
                <div
                  v-for="f in FILTROS_LAYOUT"
                  :key="f.campo"
                  class="min-w-0"
                  :class="f.largura"
                  :data-filtro="f.campo"
                >
                  <div class="px-1 pb-1 text-[11px] font-semibold">{{ f.titulo }}</div>
                  <div class="flex items-center gap-2 px-1 pb-1 text-[11px]">
                    <button
                      type="button"
                      class="text-primary hover:underline"
                      :data-acao="`${f.campo}-marcar-todas`"
                      @click="marcarFiltro(f.campo, true)"
                    >Marcar todas</button>
                    <span class="text-muted-foreground">·</span>
                    <button
                      type="button"
                      class="text-primary hover:underline"
                      :data-acao="`${f.campo}-limpar`"
                      @click="marcarFiltro(f.campo, false)"
                    >Limpar</button>
                  </div>
                  <div class="max-h-60 overflow-y-auto border-t pt-1">
                    <label
                      v-for="v in opcoesFiltro[f.campo]"
                      :key="v"
                      class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-xs font-normal hover:bg-muted/50"
                    >
                      <input
                        type="checkbox"
                        class="size-4 shrink-0 accent-primary"
                        :checked="marcado(f.campo, v)"
                        :data-valor="v"
                        @change="alternarFiltro(f.campo, v, !marcado(f.campo, v))"
                      />
                      <span class="truncate">{{ v }}</span>
                    </label>
                  </div>
                </div>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
      </template>
    </CadastrosTopo>

    <div v-if="error" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2">
      <AlertCircle class="h-4 w-4" /> {{ error }}
    </div>

    <!-- Linhas da mesma altura (h-8 = 32px). Simetria (table-fixed + colgroup): as duas
         situações dividem o resto em partes iguais; as três ações têm a mesma largura (112px), com
         a caixinha de 16px no meio. A caixinha é só de ver, mas com a cor de sempre (a "disabled"
         fica apagada demais para ler a tabela): não recebe clique nem foco. A tabela não encolhe
         abaixo de 840px (cada situação com pelo menos 176px; em tela estreita, rola dentro da
         moldura).
         M-241 (02/12/2026): tabela no padrão do tema (.tabela-padrao, globals.css): cabeçalho e
         linha com o mouse na cor do tema, células brancas 12px/400 pretas, tudo no centro e só a
         Situação de origem à esquerda, sem linha vertical; uma moldura só, a de fora (0,75px, raio
         4px); as caixinhas na cor do tema (accent-primary). Saíram a borda, o fundo cinza, o
         hover e o alinhamento próprios das células, que venciam os comuns.
         M-413 (03/12/2026): só a moldura muda — 13px abaixo da barra; a partir de 1024px rola por
         dentro com o cabeçalho parado, até calc(100vh − 290px) e nunca menos de 240px; abaixo
         disso a página rola (aqui só a rolagem de lado dos 840px).
         M-541 (06/12/2026): a coluna Reserva (112px, como as ações) entre Lançar estoque e Status:
         texto simples, sem cor, no centro (a célula comum da .tabela-padrao, 12px); a tabela não
         encolhe abaixo de 952px (os 840px + 112px). -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-290px))] max-w-5xl" data-tabela-transicoes>
      <table class="tabela-padrao w-full min-w-[952px] table-fixed text-sm border-collapse">
        <colgroup>
          <col data-coluna="origem" />
          <col data-coluna="destino" />
          <col class="w-[112px]" data-coluna="acao" />
          <col class="w-[112px]" data-coluna="acao" />
          <col class="w-[112px]" data-coluna="acao" />
          <col class="w-[112px]" data-coluna="reserva" />
          <col class="w-[80px]" data-coluna="status" />
          <col class="w-20" data-coluna="acoes" />
        </colgroup>
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="px-2 py-2">Situação de origem</th>
            <th class="px-2 py-2">Situação de destino</th>
            <th class="px-2 py-2">Estornar contas</th>
            <th class="px-2 py-2">Estornar estoque</th>
            <th class="px-2 py-2">Lançar estoque</th>
            <th class="px-2 py-2">Reserva</th>
            <th class="px-2 py-2">Status</th>
            <th class="px-2 py-2">Ações</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading && !linhas.length">
            <td colspan="8" class="text-center py-6 text-xs text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-else-if="!linhas.length">
            <td colspan="8" class="text-center py-6 text-xs text-muted-foreground">Nenhuma transição.</td>
          </tr>
          <!-- Nenhuma linha passou nos filtros do Layout. -->
          <tr v-else-if="!transicoesVisiveis.length" data-aviso="sem-linhas-filtro">
            <td colspan="8" class="text-center py-6 text-xs text-muted-foreground">Nenhuma transição com estes filtros.</td>
          </tr>
          <!-- A dica da linha: "Usada N vezes de … a …" (pelo histórico; sem uso, sem dica). -->
          <tr
            v-for="t in transicoesVisiveis"
            :key="t.id"
            class="h-8"
            :title="dicaUsos(t)"
            :data-transicao="`${t.origem.nome} → ${t.destino.nome}`"
          >
            <td class="px-2 py-1 truncate" data-coluna="origem">{{ t.origem.nome }}</td>
            <td class="px-2 py-1 truncate" data-coluna="destino">{{ t.destino.nome }}</td>
            <td class="px-2 py-1" data-coluna="estornar_contas">
              <input
                type="checkbox"
                class="size-4 align-middle pointer-events-none accent-primary"
                :checked="t.estornar_contas"
                tabindex="-1"
                aria-disabled="true"
                :aria-label="`Estornar contas: ${simNao(t.estornar_contas)}`"
                @click.prevent
              />
            </td>
            <td class="px-2 py-1" data-coluna="estornar_estoque">
              <input
                type="checkbox"
                class="size-4 align-middle pointer-events-none accent-primary"
                :checked="t.estornar_estoque"
                tabindex="-1"
                aria-disabled="true"
                :aria-label="`Estornar estoque: ${simNao(t.estornar_estoque)}`"
                @click.prevent
              />
            </td>
            <td class="px-2 py-1" data-coluna="lancar_estoque">
              <input
                type="checkbox"
                class="size-4 align-middle pointer-events-none accent-primary"
                :checked="t.lancar_estoque"
                tabindex="-1"
                aria-disabled="true"
                :aria-label="`Lançar estoque: ${simNao(t.lancar_estoque)}`"
                @click.prevent
              />
            </td>
            <td class="px-2 py-1" data-coluna="reserva">{{ reservaTexto(t) }}</td>
            <td
              class="px-2 py-1"
              :class="{ 'text-muted-foreground': !t.ativa }"
              data-coluna="status"
            >{{ statusTexto(t) }}</td>
            <td class="px-1 py-1">
              <div v-if="podeEditar" class="flex gap-0.5 justify-center">
                <button
                  class="p-1 text-muted-foreground hover:text-foreground hover:bg-muted rounded"
                  title="Editar"
                  data-acao="editar"
                  @click="abrirCadastro(t)"
                >
                  <Pencil class="h-3.5 w-3.5" />
                </button>
                <button
                  class="p-1 text-destructive hover:bg-destructive/10 rounded"
                  title="Excluir"
                  data-acao="excluir"
                  @click="pedirExclusao(t)"
                >
                  <Trash2 class="h-3.5 w-3.5" />
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Novo cadastro / Editar cadastro (Fechar no canto). As situações: campo sem seta ("—"
         vazio); o clique abre logo abaixo o menu de 256px (vai para o <body>: a janela não o
         corta) com as caixinhas de escolha única. -->
    <div
      v-if="cadAberto"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="cadastro"
      @click.self="fecharCadastro"
    >
      <div class="w-full max-w-sm rounded-lg border border-border bg-background p-4 shadow-xl space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="text-base font-semibold">{{ cadEditando ? 'Editar cadastro' : 'Novo cadastro' }}</h3>
          <button type="button" class="p-1 hover:bg-muted rounded" title="Fechar" data-acao="fechar" @click="fecharCadastro"><X class="h-4 w-4" /></button>
        </div>
        <div v-for="c in CAMPOS_SITUACAO" :key="c.campo" :data-campo="c.campo">
          <div class="text-[11px] font-semibold leading-[14px]">{{ c.rotulo }}</div>
          <PopoverRoot :open="menuAberto === c.campo" @update:open="(v) => abrirMenu(c.campo, v)">
            <PopoverTrigger as-child>
              <button
                type="button"
                class="mt-1 flex h-7 w-full items-center rounded border border-input bg-background px-2 text-left text-sm"
                :class="{ 'text-muted-foreground': valorDoCampo(c.campo) == null }"
                :aria-label="c.rotulo"
                :data-acao="`campo-${c.campo}`"
              >
                <span class="truncate">{{ nomeDoCampo(c.campo) ?? '—' }}</span>
              </button>
            </PopoverTrigger>
            <PopoverPortal>
              <PopoverContent
                side="bottom"
                align="start"
                :side-offset="4"
                :collision-padding="8"
                :data-menu-situacao="c.campo"
                class="z-[70] w-64 max-w-[calc(100vw-16px)] max-h-72 overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
              >
                <p v-if="situacoesErro" class="px-1 text-xs leading-6 text-destructive">{{ situacoesErro }}</p>
                <p v-else-if="situacoesCarregando && !opcoesSituacao.length" class="px-1 text-xs leading-6 text-muted-foreground">carregando situações…</p>
                <label
                  v-for="s in opcoesSituacao"
                  :key="s.id"
                  class="flex cursor-pointer items-center gap-2 rounded px-1 text-xs font-normal leading-6 text-foreground hover:bg-muted/50"
                >
                  <input
                    type="checkbox"
                    class="size-4 shrink-0"
                    :checked="valorDoCampo(c.campo) === s.id"
                    :data-situacao="s.id"
                    @change="escolherSituacao(c.campo, s.id)"
                  />
                  <span class="truncate">{{ s.nome }}</span>
                </label>
              </PopoverContent>
            </PopoverPortal>
          </PopoverRoot>
        </div>
        <div data-campo="acoes">
          <div class="text-[11px] font-semibold leading-[14px]">Ações</div>
          <div class="mt-1 space-y-1">
            <label v-for="a in ACOES" :key="a.campo" class="flex cursor-pointer items-center gap-2 text-xs">
              <input v-model="cadAcoes[a.campo]" type="checkbox" class="size-4 shrink-0" :data-acao-campo="a.campo" />
              {{ a.titulo }}
            </label>
          </div>
        </div>
        <!-- M-541: a Reserva, só de ver; muda na hora com o destino e as caixinhas. -->
        <div data-campo="reserva">
          <div class="text-[11px] font-semibold leading-[14px]">Reserva</div>
          <p class="mt-1 text-xs" data-reserva-cadastro>{{ cadReserva }}</p>
        </div>
        <div data-campo="status">
          <div class="text-[11px] font-semibold leading-[14px]">Status</div>
          <label class="mt-1 flex cursor-pointer items-center gap-2 text-xs">
            <input v-model="cadAtiva" type="checkbox" class="size-4 shrink-0" data-campo="ativa" />
            Ativa
          </label>
        </div>
        <!-- Falta escolher: em cinza, da tela. Recusa do servidor: em vermelho. -->
        <p v-if="cadAviso" class="text-xs text-muted-foreground" data-aviso="campos-vazios">{{ cadAviso }}</p>
        <div
          v-if="cadErro"
          class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2"
          data-aviso="recusa"
        >
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ cadErro }}
        </div>
        <div class="flex justify-end gap-2">
          <button type="button" class="btn btn-sm btn-ghost h-7 py-0" data-acao="cancelar" @click="fecharCadastro">Cancelar</button>
          <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="cadSalvando" data-acao="salvar-cadastro" @click="salvarCadastro">
            <Loader2 v-if="cadSalvando" class="size-4 mr-1 animate-spin" /> Salvar
          </button>
        </div>
      </div>
    </div>

    <!-- Lixeira: sempre pergunta antes. -->
    <div
      v-if="excluindo"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="excluir"
      @click.self="fecharExclusao"
    >
      <div class="w-full max-w-sm rounded-lg border border-border bg-background p-4 shadow-xl space-y-3">
        <h3 class="text-base font-semibold">Excluir cadastro</h3>
        <p class="text-xs" data-texto="excluir">{{ textoExclusao }}</p>
        <div
          v-if="excluirErro"
          class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2"
          data-aviso="recusa"
        >
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ excluirErro }}
        </div>
        <div class="flex justify-end gap-2">
          <button type="button" class="btn btn-sm btn-ghost h-7 py-0" data-acao="cancelar-exclusao" @click="fecharExclusao">Cancelar</button>
          <button
            type="button"
            class="btn btn-sm btn-destructive h-7 py-0"
            :disabled="excluirCarregando"
            data-acao="confirmar-exclusao"
            @click="confirmarExclusao"
          >
            Excluir
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
