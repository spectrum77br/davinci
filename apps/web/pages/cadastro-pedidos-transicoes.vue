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
// para os outros, "+ Incluir", a seleção e a lixeira nem aparecem (o servidor recusa do mesmo jeito).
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
// M-543 (Harry 06/12/2026, pedido do dono): saiu a coluna "Reserva" de texto da M-541. No lugar,
// três caixinhas novas IGUAIS às de Estornar estoque e Lançar estoque (mesmo desenho, mesma gravação
// pelo POST/PUT de sempre, só administrador; na tabela só de ver, na janela de mexer): Lançar contas
// (depois de Estornar contas; ainda sem efeito, será usada pela Conciliação), Retornar reserva e
// Lançar reserva (depois de Lançar estoque). Campos `lancar_contas`, `retornar_reserva` e
// `lancar_reserva`; a API que ainda não manda o campo = caixinha vazia. Entram no Layout, no Excel
// e na ajuda, na ordem das colunas.
// Incluir e excluir como Estoque › Produtos (o padrão do dono, regra 18): sem a coluna Ações (lápis
// e lixeira por linha); caixinha de seleção na frente de cada linha; na barra, "+ Incluir" (branco,
// no lugar do "+ Novo cadastro": abre a mesma janela); à direita, "Selecionar todos", a lixeira das
// marcadas e "38 transições · 0 selecionadas" (× limpa a seleção). Editar = clicar na linha (a
// janela do lápis); a caixinha de seleção e as das ações não abrem a janela. A seleção é só do que
// está na tela: linha que sai pelo filtro do Layout ou é excluída sai da seleção (voltar o filtro
// não a marca de novo), e a lixeira leva exatamente as marcadas. A API exclui uma por vez: uma
// atrás da outra; no fim relê a lista e diz quantas saíram e quais foram recusadas (o motivo é o
// do servidor); as recusadas continuam marcadas. Quem não é administrador não vê + Incluir, as
// caixinhas de seleção nem a lixeira (como o lápis e a lixeira de antes), e clicar na linha não abre.
import { isoToday } from '~/lib/date'
import { AlertCircle, ChevronDown, Download, Loader2, Plus, RefreshCw, Trash2, X } from 'lucide-vue-next'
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
  // M-543: as três novas são opcionais — sem o campo (API de antes), a caixinha fica vazia.
  lancar_contas?: boolean | null
  estornar_estoque: boolean
  lancar_estoque: boolean
  retornar_reserva?: boolean | null
  lancar_reserva?: boolean | null
  ativa: boolean
  usos?: Usos | null
  criado_em?: string
  atualizado_em?: string
}
type CampoAcao = 'estornar_contas' | 'lancar_contas' | 'estornar_estoque' | 'lancar_estoque' | 'retornar_reserva' | 'lancar_reserva'
type CampoSituacao = 'origem' | 'destino'

// As seis ações, na ordem das colunas (e das caixinhas da janela, do Layout e do Excel). M-543:
// Lançar contas depois de Estornar contas; Retornar reserva e Lançar reserva depois de Lançar estoque.
const ACOES: { campo: CampoAcao; titulo: string }[] = [
  { campo: 'estornar_contas', titulo: 'Estornar contas' },
  { campo: 'lancar_contas', titulo: 'Lançar contas' },
  { campo: 'estornar_estoque', titulo: 'Estornar estoque' },
  { campo: 'lancar_estoque', titulo: 'Lançar estoque' },
  { campo: 'retornar_reserva', titulo: 'Retornar reserva' },
  { campo: 'lancar_reserva', titulo: 'Lançar reserva' },
]
// A caixinha da ação na linha: marcada só com `true` (sem o campo ou nulo = vazia).
const acaoMarcada = (t: Transicao, campo: CampoAcao): boolean => t[campo] === true
// As seis caixinhas da janela: as da linha (Editar) ou todas vazias (+ Incluir).
const acoesDe = (t: Transicao | null) =>
  Object.fromEntries(ACOES.map((a) => [a.campo, !!t && acaoMarcada(t, a.campo)])) as Record<CampoAcao, boolean>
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
        { termo: 'Lançar contas', texto: 'Ainda sem efeito; será usada pela Conciliação.' },
        { termo: 'Retornar reserva', texto: 'A transição tira a reserva de estoque do pedido.' },
        { termo: 'Lançar reserva', texto: 'A transição faz o pedido reservar o estoque.' },
        { termo: 'Status', texto: 'Ativa ou Inativa.' },
      ],
    },
    {
      titulo: 'Incluir, editar e excluir',
      itens: [
        { termo: '+ Incluir', texto: 'abre a janela para cadastrar uma transição nova. Só administrador.' },
        { termo: 'Editar', texto: 'clique na linha para abrir a janela da transição. A caixinha da frente e as das ações não abrem a janela. Só administrador.' },
        { termo: 'Selecionar todos', texto: 'marca as linhas que estão na tela (as que passam nos filtros do Layout). A linha que o filtro tira da tela sai da seleção.' },
        { termo: 'Lixeira', texto: 'exclui as transições marcadas, depois de confirmar. As que não puderem ser excluídas continuam marcadas, com o motivo. Só administrador.' },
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
  // M-543: linha que sumiu da lista (ou que a releitura tirou da tela) sai da seleção.
  podarSelecao()
}

// As linhas em A–Z pela origem e, dentro dela, pelo destino. O servidor já manda assim; a tela só
// garante (a lista que veio fica como veio).
const linhas = computed<Transicao[]>(() =>
  [...transicoes.value].sort((a, b) => az(a.origem.nome, b.origem.nome) || az(a.destino.nome, b.destino.nome)),
)

// O texto de cada célula (o mesmo no Layout e no Excel).
const simNao = (v: boolean) => (v ? 'Sim' : 'Não')
const statusTexto = (t: Transicao) => (t.ativa ? 'Ativa' : 'Inativa')

// "Origem → Destino" (a linha na confirmação da lixeira e no resultado).
const par = (t: Transicao) => `${t.origem.nome} → ${t.destino.nome}`

function numero(n: number): string {
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, '.')
}
// "1 transição", "38 transições".
const plural = (n: number, um: string, varios: string) => `${numero(n)} ${n === 1 ? um : varios}`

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
// célula; as seis ações na ordem das colunas (M-543); a caixinha de seleção não vai.
function linhasExcel(): string[][] {
  return [
    ['Situação de origem', 'Situação de destino', ...ACOES.map((a) => a.titulo), 'Status'],
    ...linhas.value.map((t) => [
      t.origem.nome,
      t.destino.nome,
      ...ACOES.map((a) => simNao(acaoMarcada(t, a.campo))),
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
// Um filtro por coluna (menos a da seleção): as duas situações (os nomes das linhas, em A–Z), as
// seis ações ("Não" / "Sim") e o Status ("Ativa" / "Inativa"). A linha aparece quando os valores
// dela estão marcados em todos ao mesmo tempo. Começa tudo marcado; vale só para a tela (não grava;
// o Atualizar mantém o que está marcado).
type CampoFiltro = CampoSituacao | CampoAcao | 'status'
type Filtro = { campo: CampoFiltro; titulo: string; largura: string }
const FILTROS_LAYOUT: Filtro[] = [
  { campo: 'origem', titulo: 'Situação de origem', largura: 'sm:w-[200px]' },
  { campo: 'destino', titulo: 'Situação de destino', largura: 'sm:w-[200px]' },
  // 144px: "Marcar todas · Limpar" numa linha só.
  ...ACOES.map((a) => ({ campo: a.campo, titulo: a.titulo, largura: 'sm:w-[144px]' })),
  { campo: 'status', titulo: 'Status', largura: 'sm:w-[144px]' },
]
// As opções fixas: as seis ações e o Status têm sempre as duas.
const OPCOES_FIXAS: Partial<Record<CampoFiltro, string[]>> = {
  ...Object.fromEntries(ACOES.map((a) => [a.campo, ['Não', 'Sim']])),
  status: ['Ativa', 'Inativa'],
}

// O valor da linha em cada filtro (o mesmo texto da célula).
function valorDoFiltro(t: Transicao, campo: CampoFiltro): string {
  if (campo === 'origem') return t.origem.nome
  if (campo === 'destino') return t.destino.nome
  if (campo === 'status') return statusTexto(t)
  return simNao(acaoMarcada(t, campo))
}

const semDesmarcadas = () =>
  Object.fromEntries(FILTROS_LAYOUT.map((f) => [f.campo, [] as string[]])) as Record<CampoFiltro, string[]>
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
  podarSelecao()
}

// "Marcar todas" / "Limpar" de um filtro só.
function marcarFiltro(campo: CampoFiltro, marcar: boolean) {
  filtrosDesmarcados.value = { ...filtrosDesmarcados.value, [campo]: marcar ? [] : [...opcoesFiltro.value[campo]] }
  podarSelecao()
}

// Algum filtro ligado (alguma caixinha desmarcada): o botão Layout fica com a borda azul.
const filtroLigado = computed(() =>
  FILTROS_LAYOUT.some((f) => opcoesFiltro.value[f.campo].some((v) => !marcado(f.campo, v))),
)

// As linhas da tela: as que passam em todos os filtros ao mesmo tempo.
const transicoesVisiveis = computed(() =>
  linhas.value.filter((t) => FILTROS_LAYOUT.every((f) => marcado(f.campo, valorDoFiltro(t, f.campo)))),
)

// ---------------------------------------------------------------- seleção (M-543, como Estoque › Produtos)
// A caixinha da frente de cada linha, "Selecionar todos" e o contador. Guarda os ids marcados; vale
// só o que está na tela: o filtro do Layout que tira a linha da tela tira também da seleção (e
// voltar o filtro não a marca de novo); a linha excluída sai sozinha. Assim a lixeira leva
// exatamente as marcadas que a pessoa vê. Não grava nada.
const selecao = ref<Set<string>>(new Set())
// As marcadas, na ordem da tela.
const selecionadas = computed(() => transicoesVisiveis.value.filter((t) => selecao.value.has(t.id)))
const todasSelecionadas = computed(
  () => transicoesVisiveis.value.length > 0 && selecionadas.value.length === transicoesVisiveis.value.length,
)
const selecionada = (t: Transicao) => selecao.value.has(t.id)

function alternarSelecao(t: Transicao) {
  const s = new Set(selecao.value)
  if (s.has(t.id)) s.delete(t.id)
  else s.add(t.id)
  selecao.value = s
}

// "Selecionar todos": marca as linhas da tela; com todas marcadas, desmarca.
function alternarTodas() {
  selecao.value = todasSelecionadas.value ? new Set() : new Set(transicoesVisiveis.value.map((t) => t.id))
}

// O × do contador.
function limparSelecao() {
  selecao.value = new Set()
}

// Tira da seleção o que não está mais na tela (filtro do Layout, linha excluída).
function podarSelecao() {
  if (!selecao.value.size) return
  const naTela = new Set(transicoesVisiveis.value.map((t) => t.id))
  const s = new Set([...selecao.value].filter((id) => naTela.has(id)))
  if (s.size !== selecao.value.size) selecao.value = s
}

// "38 transições · 0 selecionadas" (as linhas da tela); quem não mexe vê só as linhas.
const contador = computed(() => {
  const n = plural(transicoesVisiveis.value.length, 'transição', 'transições')
  return podeEditar.value ? `${n} · ${plural(selecionadas.value.length, 'selecionada', 'selecionadas')}` : n
})
// As colunas da tabela (para as linhas de aviso): a da seleção só para quem mexe.
const nColunas = computed(() => (podeEditar.value ? 1 : 0) + 2 + ACOES.length + 1)

// ---------------------------------------------------------------- + Incluir / clique na linha
// Janela "Novo cadastro" / "Editar cadastro": as duas situações (campo sem seta, "—" vazio; o
// clique abre as caixinhas de escolha única com as situações ativas em A–Z), as seis ações (M-543:
// todas vazias no novo) e o Status (caixinha "Ativa", marcada no novo).
const cadAberto = ref(false)
const cadEditando = ref<Transicao | null>(null)
const cadOrigem = ref<number | null>(null)
const cadDestino = ref<number | null>(null)
const cadAcoes = ref<Record<CampoAcao, boolean>>(acoesDe(null))
const cadAtiva = ref(true)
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
  cadAcoes.value = acoesDe(t)
  cadAtiva.value = t ? t.ativa : true
  cadAviso.value = null
  cadErro.value = null
  menuAberto.value = null
  cadAberto.value = true
  return carregarSituacoes()
}

// M-543: clicar na linha abre a janela da transição (a do lápis de antes); só para quem mexe. A
// caixinha de seleção e as das ações param o clique antes de chegar aqui.
function abrirLinha(t: Transicao) {
  if (!podeEditar.value) return
  return abrirCadastro(t)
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
    // As seis caixinhas (M-543: lancar_contas, retornar_reserva e lancar_reserva também).
    ...Object.fromEntries(ACOES.map((a) => [a.campo, cadAcoes.value[a.campo]])),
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

// ---------------------------------------------------------------- lixeira das marcadas (sempre com confirmação)
// M-543: a lixeira da barra, no lugar da de cada linha. Desligada sem seleção; com seleção, a mesma
// janela e o mesmo texto de antes ("Excluir a transição X → Y?"; com várias, a lista delas). Leva
// exatamente as da janela. A API exclui uma por vez (DELETE /{id}, só administrador): uma atrás da
// outra; a recusa de uma não para as outras. No fim, as que saíram somem já, a lista é relida e o
// aviso diz quantas saíram e quais foram recusadas, com a frase do servidor; as recusadas que ainda
// existem continuam marcadas.
type Recusa = { id: string; par: string; motivo: string }
const excluindo = ref<Transicao[] | null>(null)
const excluirCarregando = ref(false)
const excluirFeitas = ref(0) // quantas já foram (o "Excluindo 2 de 5…")
const resultadoExclusao = ref<{ excluidas: number; recusadas: Recusa[] } | null>(null)

const textoExclusao = computed(() => {
  const l = excluindo.value
  if (!l?.length) return ''
  return l.length === 1 ? `Excluir a transição ${par(l[0])}?` : `Excluir as ${numero(l.length)} transições marcadas?`
})

const textoResultado = computed(() => {
  const r = resultadoExclusao.value
  if (!r) return ''
  const saiu = r.excluidas ? plural(r.excluidas, 'transição excluída', 'transições excluídas') : 'Nenhuma transição excluída'
  if (!r.recusadas.length) return `${saiu}.`
  return `${saiu}; ${plural(r.recusadas.length, 'recusada', 'recusadas')}:`
})

function pedirExclusao() {
  if (!podeEditar.value || !selecionadas.value.length) return
  excluindo.value = [...selecionadas.value]
  excluirFeitas.value = 0
  resultadoExclusao.value = null
}

function fecharResultado() {
  resultadoExclusao.value = null
}

function fecharExclusao() {
  if (excluirCarregando.value) return
  excluindo.value = null
}

async function confirmarExclusao() {
  const lista = excluindo.value
  if (!lista?.length || excluirCarregando.value) return
  excluirCarregando.value = true
  excluirFeitas.value = 0
  const sairam = new Set<string>()
  const recusadas: Recusa[] = []
  for (const t of lista) {
    try {
      await api(`/api/pedido-transicoes/${t.id}`, { method: 'DELETE' })
      sairam.add(t.id)
    } catch (e: any) {
      recusadas.push({ id: t.id, par: par(t), motivo: msgErro(e) })
    }
    excluirFeitas.value++
  }
  excluirCarregando.value = false
  excluindo.value = null
  // As que saíram somem já (mesmo que a releitura falhe); depois, a lista do servidor.
  if (sairam.size) transicoes.value = transicoes.value.filter((t) => !sairam.has(t.id))
  resultadoExclusao.value = { excluidas: sairam.size, recusadas }
  await load()
}

// A lista, ao abrir a tela. M-543: no fim do setup (o load já mexe na seleção, declarada acima).
await load()
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- M-413 (03/12/2026): o topo de Cadastros (components/CadastrosTopo.vue): o título
         "Cadastros", as duas fileiras e a barra. Saiu o título "Pedidos transições" (a fileira já
         diz qual é). -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <!-- Layout | Excel | Atualizar | + Incluir, no tamanho da barra do molde (btn btn-sm h-7
           py-0: 12px, peso 500, 28px). O menu do Layout só filtra linhas. M-413: a barra da
           esquerda; Atualizar cheio na cor do tema; o menu abre alinhado à esquerda do botão (sem
           âncora: o próprio botão), sem sair da tela. M-543: "+ Incluir" branco no lugar do
           "+ Novo cadastro" (a mesma janela) e, à direita, Selecionar todos | lixeira | contador,
           como Estoque › Produtos. -->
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
          <button v-if="podeEditar" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="abrirCadastro()">
            <Plus class="size-4 mr-1" /> Incluir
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
              <!-- Sem largura para os nove filtros lado a lado, eles descem para a linha de baixo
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
        <!-- M-543: à direita da barra (como Estoque › Produtos): "Selecionar todos" (as linhas da
             tela), a lixeira das marcadas (desligada sem seleção) e o contador, com o × que limpa
             a seleção. Quem não mexe vê só o contador das linhas. O grupo termina na borda direita
             da tabela (a moldura vai até 72rem = 1152px): em tela larga, a margem da direita é o
             que sobra além dos 72rem; abaixo disso, zero. A lixeira é quadrada (28px; no celular,
             40px, a altura dos botões lá), como a do modelo. -->
        <div class="ml-auto mr-[max(0px,calc(100%_-_72rem))] flex items-center gap-2" data-selecao>
          <template v-if="podeEditar">
            <label class="flex cursor-pointer items-center gap-1.5 whitespace-nowrap text-xs font-medium">
              <input
                type="checkbox"
                class="size-4 shrink-0 accent-primary"
                :checked="todasSelecionadas"
                :disabled="!transicoesVisiveis.length"
                data-acao="selecionar-todos"
                @change="alternarTodas"
              />
              Selecionar todos
            </label>
            <button
              type="button"
              class="btn btn-sm h-7 w-7 p-0 max-lg:w-10"
              :disabled="!selecionadas.length"
              title="Excluir selecionadas"
              aria-label="Excluir selecionadas"
              data-acao="excluir-selecionadas"
              @click="pedirExclusao"
            >
              <Trash2 class="size-4" />
            </button>
          </template>
          <span class="flex items-center gap-1 whitespace-nowrap text-xs text-muted-foreground" data-contador>
            {{ contador }}
            <button
              v-if="selecionadas.length"
              type="button"
              class="inline-flex size-5 items-center justify-center rounded text-sm leading-none hover:bg-muted"
              title="Limpar seleção"
              aria-label="Limpar seleção"
              data-acao="limpar-selecao"
              @click="limparSelecao"
            >×</button>
          </span>
        </div>
      </template>
    </CadastrosTopo>

    <div v-if="error" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2">
      <AlertCircle class="h-4 w-4" /> {{ error }}
    </div>

    <!-- M-543: o fim da lixeira — quantas saíram e, em vermelho, as recusadas com o motivo (a
         frase do servidor). Fica até o × ou a próxima exclusão. -->
    <div
      v-if="resultadoExclusao"
      class="max-w-6xl rounded border px-3 py-2 text-xs flex items-start gap-2"
      :class="resultadoExclusao.recusadas.length ? 'border-destructive/50 bg-destructive/10 text-destructive' : 'border-border bg-muted/40'"
      role="status"
      data-aviso="resultado-exclusao"
    >
      <div class="min-w-0 flex-1">
        <p>{{ textoResultado }}</p>
        <ul v-if="resultadoExclusao.recusadas.length" class="mt-1 list-disc space-y-0.5 pl-4">
          <li v-for="r in resultadoExclusao.recusadas" :key="r.id">{{ r.par }}: {{ r.motivo }}</li>
        </ul>
      </div>
      <button type="button" class="p-0.5 rounded hover:bg-muted" title="Fechar" data-acao="fechar-resultado" @click="fecharResultado">
        <X class="h-3.5 w-3.5" />
      </button>
    </div>

    <!-- Linhas da mesma altura (h-8 = 32px). Simetria (table-fixed + colgroup): as duas
         situações dividem o resto em partes iguais; as ações têm a mesma largura (112px), com
         a caixinha de 16px no meio. A caixinha é só de ver, mas com a cor de sempre (a "disabled"
         fica apagada demais para ler a tabela): não recebe clique nem foco.
         M-241 (02/12/2026): tabela no padrão do tema (.tabela-padrao, globals.css): cabeçalho e
         linha com o mouse na cor do tema, células brancas 12px/400 pretas, tudo no centro e só a
         Situação de origem à esquerda, sem linha vertical; uma moldura só, a de fora (0,75px, raio
         4px); as caixinhas na cor do tema (accent-primary). Saíram a borda, o fundo cinza, o
         hover e o alinhamento próprios das células, que venciam os comuns.
         M-413 (03/12/2026): só a moldura muda — 13px abaixo da barra; a partir de 1024px rola por
         dentro com o cabeçalho parado, até calc(100vh − 340px; 290 até a M-692, que trouxe a 3ª fileira) e nunca menos de 240px; abaixo
         disso a página rola (aqui só a rolagem de lado).
         M-543 (06/12/2026): sem a coluna Ações e sem a Reserva de texto; na frente, a caixinha de
         seleção (32px, só para quem mexe; o clique nela não abre a janela); as seis ações de
         112px (Lançar contas, Retornar reserva e Lançar reserva iguais às de estoque; o clique
         nelas também não abre a janela); o resto da linha abre a janela da transição. A
         Situação de origem fica à esquerda com text-left (não é mais a 1ª coluna). A tabela não
         encolhe abaixo de 1136px (32 + 2 × 176 + 6 × 112 + 80) e a moldura vai até 1152px. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))] max-w-6xl" data-tabela-transicoes>
      <table class="tabela-padrao w-full min-w-[1136px] table-fixed text-sm border-collapse">
        <colgroup>
          <col v-if="podeEditar" class="w-8" data-coluna="selecao" />
          <col data-coluna="origem" />
          <col data-coluna="destino" />
          <col v-for="a in ACOES" :key="a.campo" class="w-[112px]" data-coluna="acao" />
          <col class="w-[80px]" data-coluna="status" />
        </colgroup>
        <thead class="sticky top-0 z-10">
          <tr>
            <th v-if="podeEditar" class="px-2 py-2" aria-label="Seleção"></th>
            <th class="px-2 py-2 text-left">Situação de origem</th>
            <th class="px-2 py-2">Situação de destino</th>
            <th v-for="a in ACOES" :key="a.campo" class="px-2 py-2">{{ a.titulo }}</th>
            <th class="px-2 py-2">Status</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading && !linhas.length">
            <td :colspan="nColunas" class="text-center py-6 text-xs text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-else-if="!linhas.length">
            <td :colspan="nColunas" class="text-center py-6 text-xs text-muted-foreground">Nenhuma transição.</td>
          </tr>
          <!-- Nenhuma linha passou nos filtros do Layout. -->
          <tr v-else-if="!transicoesVisiveis.length" data-aviso="sem-linhas-filtro">
            <td :colspan="nColunas" class="text-center py-6 text-xs text-muted-foreground">Nenhuma transição com estes filtros.</td>
          </tr>
          <!-- A dica da linha: "Usada N vezes de … a …" (pelo histórico; sem uso, sem dica). M-543:
               clicar na linha abre a janela (só para quem mexe); pelo teclado, Tab até a linha e
               Enter (o lápis de antes também era de teclado). -->
          <tr
            v-for="t in transicoesVisiveis"
            :key="t.id"
            class="h-8"
            :class="{ 'cursor-pointer': podeEditar }"
            :title="dicaUsos(t)"
            :data-transicao="par(t)"
            :tabindex="podeEditar ? 0 : undefined"
            @click="abrirLinha(t)"
            @keydown.enter.self="abrirLinha(t)"
          >
            <td v-if="podeEditar" class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <input
                type="checkbox"
                class="size-4 align-middle cursor-pointer accent-primary"
                :checked="selecionada(t)"
                :aria-label="`Selecionar ${par(t)}`"
                data-selecionar
                @change="alternarSelecao(t)"
              />
            </td>
            <td class="px-2 py-1 truncate text-left" data-coluna="origem">{{ t.origem.nome }}</td>
            <td class="px-2 py-1 truncate" data-coluna="destino">{{ t.destino.nome }}</td>
            <!-- As seis do mesmo jeito: só de ver; o span segura o clique (não abre a janela). -->
            <td v-for="a in ACOES" :key="a.campo" class="px-2 py-1" :data-coluna="a.campo">
              <span class="inline-flex align-middle" data-caixinha-acao @click.stop>
                <input
                  type="checkbox"
                  class="size-4 pointer-events-none accent-primary"
                  :checked="acaoMarcada(t, a.campo)"
                  tabindex="-1"
                  aria-disabled="true"
                  :aria-label="`${a.titulo}: ${simNao(acaoMarcada(t, a.campo))}`"
                  @click.prevent
                />
              </span>
            </td>
            <td
              class="px-2 py-1"
              :class="{ 'text-muted-foreground': !t.ativa }"
              data-coluna="status"
            >{{ statusTexto(t) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Novo cadastro (+ Incluir) / Editar cadastro (clique na linha), Fechar no canto. As
         situações: campo sem seta ("—" vazio); o clique abre logo abaixo o menu de 256px (vai para
         o <body>: a janela não o corta) com as caixinhas de escolha única. M-543: as seis ações. -->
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

    <!-- Lixeira das marcadas: sempre pergunta antes, com a lista do que vai sair. Enquanto
         exclui, a janela não fecha. -->
    <div
      v-if="excluindo"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="excluir"
      @click.self="fecharExclusao"
    >
      <div class="w-full max-w-sm rounded-lg border border-border bg-background p-4 shadow-xl space-y-3">
        <h3 class="text-base font-semibold">{{ excluindo.length === 1 ? 'Excluir cadastro' : 'Excluir cadastros' }}</h3>
        <p class="text-xs" data-texto="excluir">{{ textoExclusao }}</p>
        <ul v-if="excluindo.length > 1" class="max-h-48 overflow-y-auto list-disc pl-4 text-xs space-y-0.5" data-lista-excluir>
          <li v-for="t in excluindo" :key="t.id">{{ par(t) }}</li>
        </ul>
        <div class="flex justify-end gap-2">
          <button
            type="button"
            class="btn btn-sm btn-ghost h-7 py-0"
            :disabled="excluirCarregando"
            data-acao="cancelar-exclusao"
            @click="fecharExclusao"
          >Cancelar</button>
          <button
            type="button"
            class="btn btn-sm btn-destructive h-7 py-0"
            :disabled="excluirCarregando"
            data-acao="confirmar-exclusao"
            @click="confirmarExclusao"
          >
            <template v-if="excluirCarregando">
              <Loader2 class="size-4 mr-1 animate-spin" /> Excluindo {{ Math.min(excluirFeitas + 1, excluindo.length) }} de {{ excluindo.length }}…
            </template>
            <template v-else>Excluir</template>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
