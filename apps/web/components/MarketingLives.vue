<script setup lang="ts">
/**
 * Marketing › Lives (Eduardo, 03/11/2026).
 *
 * "gravar as lives que pessoas reais vão fazer, para medir o padrão de uma boa
 * live" — e, mais tarde, virar persona de IA. Aqui se CADASTRA: alguém cola
 * o link de compartilhar da live (Shopee ou TikTok). O robô
 * do Mac mini (~/Desktop/lives-gravador) pega as que estão aguardando, grava
 * o stream inteiro e devolve o caminho do vídeo, os números (espectadores,
 * curtidas...) e o link do vídeo no MEGA — o vídeo fica no Mac.
 *
 * Só o robô muda o status. A tela recarrega sozinha a cada 30 s enquanto
 * houver live aguardando ou gravando.
 *
 * M-562 (Harry 06/12/2026, pedido do dono; regra 18 do PADRAO-ESTETICO):
 * incluir e excluir como Estoque › Produtos, com a peça comum da M-550
 * (composables/useSelecaoLote.ts, components/SelecaoLote*.vue). A lixeira abre
 * "Excluir selecionadas" com cada live marcada (gravada e gravando com "não
 * sai") e o aviso do pagamento; o servidor (POST …/excluir-varios) faz em cada
 * uma a exclusão do DELETE de uma só.
 *
 * M-998 (Prévia 177, 17/12/2026, aprovada pelo dono): de cartões para TABELA, no
 * padrão das tabelas novas (molde Financeiro › Contas):
 *  - Título "Lives", sem símbolo e sem a frase; sai a linha "0 gravando · …".
 *  - Barra: Buscar live… | Plataforma ▾ | Conta ▾ | Usuário ▾ (as caixinhas
 *    A–Z, "Marcar todas · Limpar"; o mesmo filtro do "Filtrar" do Layout) |
 *    Layout ▾ (colunas, Filtrar e ordem) | Excel (só as linhas e colunas à
 *    vista) | Atualizar (limpa a seleção e relê) | + Incluir e, à direita, a
 *    seleção da M-562.
 *  - Tabela: a caixinha na 1ª coluna; clicar na linha abre o Editar. Início mais
 *    novo primeiro. As colunas e o texto de cada uma: utils/lives.ts.
 *  - Janela Incluir/Editar: Link da live*, Conta*, Usuário, Descrição (os
 *    produtos Simples do Estoque, buscando pela Descrição ou pelo código), Live
 *    (o link do MEGA: vem do gravador; enquanto não veio, dá para colar),
 *    NÚMEROS DA LIVE (Início, Fim, espectadores, seguidores e o Tempo calculado;
 *    o que veio da plataforma fica travado) e Observação. Na live com erro, o
 *    "Tentar de novo" fica dentro da janela. O servidor (M-997) confere tudo.
 *
 * M-1034 (Prévia 184, 17/12/2026, aprovada pelo dono): "Quem apresenta" virou
 * "Usuário" (a caixa de escolha com os usuários ativos de
 * GET /api/marketing/lives/usuarios; no Incluir já vem quem está logado, no
 * Editar o usuário da live) e saiu de tudo; a coluna e o filtro Usuário mostram o
 * nome que o servidor devolve. Saíram os textos de ajuda da janela (as travas
 * continuam iguais).
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { AlertCircle, Download, Loader2, Plus, RefreshCw, RotateCcw, Search, X } from 'lucide-vue-next'
import { apiErrMsg } from '~/lib/apiError'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { caixasLigado, opcoesDeNomes, passaBusca, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { erroLinkMega } from '~/lib/linkMega'
import { gerarXlsx, TIPO_XLSX } from '~/lib/planilhaXlsx'
import {
  COLUNAS_LIVES,
  ERROS_LIVES,
  FILTROS_LIVES,
  ROTULO_PLATAFORMA_LIVE,
  ROTULO_STATUS_LIVE,
  VAZIO_LIVE,
  campoDataHoraSP,
  dataHoraSP,
  lerColunasOcultasLives,
  linhasExcelLives,
  minutosDaLive,
  minutosEntre,
  minutosSemSinal,
  nomeArquivoExcelLives,
  numeroDaJanela,
  ordenarLives,
  plataformaDoLink,
  textoDaColuna,
  valorDoFiltroLive,
  type ChaveColunaLive,
  type Live,
  type LojaLive,
  type ProdutoLive,
  type UsuarioLive,
} from '~/utils/lives'

const { api } = useApi()
const toasts = useToasts()
// Cadastra quem edita Criativos OU tem a permissão só de Lives (03/12/2026).
const canEditCriativos = useCan('marketing_criativos', 'edit')
const canEditLives = useCan('marketing_lives', 'edit')
const canEdit = computed(() => canEditCriativos.value || canEditLives.value)
const SEM_PERMISSAO = 'Sem permissão'

const lives = ref<Live[]>([])
const lojas = ref<LojaLive[]>([])
// M-1034: as opções do campo Usuário (os ativos, A–Z) e quem está logado (o Usuário do Incluir).
const usuarios = ref<UsuarioLive[]>([])
const auth = useAuthStore()
const carregando = ref(false)
const carregou = ref(false)
const erro = ref<string | null>(null)
const agora = ref(Date.now())

const errMsg = (e: any) => apiErrMsg(e, ERROS_LIVES)

async function carregar() {
  carregando.value = true
  try {
    lives.value = ordenarLives(await api<Live[]>('/api/marketing/lives'))
    erro.value = null
  } catch (e: any) {
    erro.value = errMsg(e)
  } finally {
    carregando.value = false
    carregou.value = true
    agora.value = Date.now()
  }
}

async function carregarLojas() {
  try {
    lojas.value = await api<LojaLive[]>('/api/marketing/lives/lojas')
  } catch {
    lojas.value = []
  }
}

async function carregarUsuarios() {
  try {
    usuarios.value = await api<UsuarioLive[]>('/api/marketing/lives/usuarios')
  } catch {
    usuarios.value = []
  }
}

// Recarrega sozinho só enquanto tem algo andando.
let timer: ReturnType<typeof setInterval> | null = null
onMounted(async () => {
  await Promise.all([carregar(), carregarLojas(), carregarUsuarios()])
  timer = setInterval(() => {
    if (lives.value.some((l) => l.status === 'aguardando' || l.status === 'gravando')) void carregar()
    else agora.value = Date.now()
  }, 30000)
})
onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
})

// ── Layout ▾: colunas à vista, ordem e Filtrar ──────────────────────────────────
const ordem = useOrdemColunas(COLUNAS_LIVES, { chave: 'marketing.lives.colunas' })
const colunasOrdenadas = ordem.lista
// As escondidas ficam neste navegador (guarda as ESCONDIDAS); a 1ª vez, as de fábrica.
const CHAVE_OCULTAS = 'marketing.lives.colunasOcultas'
const colunasOcultas = ref<string[]>(lerColunasOcultasLives(null))
onMounted(() => {
  try {
    colunasOcultas.value = lerColunasOcultasLives(localStorage.getItem(CHAVE_OCULTAS))
  } catch { /* sem armazenamento: as de fábrica */ }
  watch(colunasOcultas, (v) => {
    try { localStorage.setItem(CHAVE_OCULTAS, v.join(',')) } catch { /* só nesta visita */ }
  })
})
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))

// O filtro de cada coluna guarda as caixas DESMARCADAS (tudo marcado = sem filtro). Plataforma, Conta
// e Usuário da barra mexem no mesmo filtro do "Filtrar" da coluna no Layout.
const filtros = reactive<Record<string, string[]>>({})
function opcoesDaColuna(chave: ChaveColunaLive): OpcaoFiltro[] {
  if (chave === 'plataforma') {
    return [...new Set(lives.value.map((l) => l.plataforma))]
      .map((p) => ({ valor: p, rotulo: ROTULO_PLATAFORMA_LIVE[p] || p }))
      .sort((a, b) => a.rotulo.localeCompare(b.rotulo, 'pt-BR'))
  }
  return opcoesDeNomes(lives.value.map((l) => valorDoFiltroLive(l, chave)))
}
const opcoes = computed(() => Object.fromEntries(FILTROS_LIVES.map((c) => [c, opcoesDaColuna(c)])) as Record<string, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = [...new Set(desmarcados)]
}
const ligado = (coluna: string) => caixasLigado(filtros[coluna], opcoes.value[coluna] ?? [])
const busca = ref('')
const naTela = computed(() => lives.value.filter((l) =>
  passaBusca(COLUNAS_LIVES.map((c) => textoDaColuna(l, c.chave, agora.value)), busca.value)
  && FILTROS_LIVES.every((c) => !ligado(c) || !(filtros[c] ?? []).includes(valorDoFiltroLive(l, c)))))
const algumFiltro = computed(() => !!busca.value.trim() || FILTROS_LIVES.some(ligado))

// ── Excel: só as linhas e as colunas à vista ────────────────────────────────────
function hojeIso(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
function exportarExcel() {
  if (!naTela.value.length) return
  const bytes = gerarXlsx(linhasExcelLives(naTela.value, colunasVisiveis.value, agora.value), 'Lives')
  const url = URL.createObjectURL(new Blob([bytes as BlobPart], { type: TIPO_XLSX }))
  const a = document.createElement('a')
  a.href = url
  a.download = nomeArquivoExcelLives(hojeIso())
  a.click()
  URL.revokeObjectURL(url)
}

// ── A linha ─────────────────────────────────────────────────────────────────────
/** Gravando e o robô sem dar sinal há mais de 3 min: algo parou no Mac. */
function roboSumiu(l: Live): number | null {
  if (l.status !== 'gravando') return null
  const m = minutosSemSinal(l.robo_visto_em, agora.value)
  return m != null && m >= 3 ? m : null
}
// O aviso da linha (passando o mouse): o erro da live ou o robô parado.
function dicaDaLinha(l: Live): string | undefined {
  if (l.status === 'erro' && l.erro) return l.erro
  const m = roboSumiu(l)
  if (m != null) return `O robô do Mac não dá sinal há ${m} min. Confira se o gravador está ligado no Mac mini.`
  return undefined
}
// Clicar na linha abre o Editar; a caixinha e os links ("Abrir") não.
function abrirDaLinha(l: Live, e?: Event) {
  if (!canEdit.value) return
  const alvo = e?.target as HTMLElement | null
  if (alvo?.closest?.('a, button, input, label, select, textarea, [data-caixa-selecao]')) return
  if (e && window.getSelection?.()?.toString()) return
  abrirEditar(l)
}

// ── M-562: incluir e excluir várias (a peça da M-550) ───────────────────────────
// Cada live como a janela mostra: "Gravada · TikTok · Live das malas · Barbosa · 03/11/2026 20:00".
const tituloDaLive = (l: Live) => l.titulo || l.canal || 'Live sem título ainda'
const linhaDaLive = (l: Live) =>
  [ROTULO_STATUS_LIVE[l.status], ROTULO_PLATAFORMA_LIVE[l.plataforma], tituloDaLive(l), l.loja || VAZIO_LIVE, dataHoraSP(l.inicio_em)].join(' · ')
// Gravando: o robô ainda está nela. Gravada: a base do pagamento. O servidor recusa as duas.
const naoSai = (l: Live) => l.status === 'gravando' || l.status === 'gravada'
// Na janela aberta, cada live como está agora (a recarga de 30 s pode ter mudado o status).
const agoraDa = (l: Live) => lives.value.find((x) => x.id === l.id) ?? l
const rotaLote = rotaDeLote<Live>({ api, url: '/api/marketing/lives/excluir-varios', idDe: (l) => l.id })
const selecao = useSelecaoLote<Live>({
  itens: naTela,
  idDe: (l) => l.id,
  nomeDe: linhaDaLive,
  singular: 'live',
  plural: 'lives',
  genero: 'a',
  // Trocar a busca ou um filtro limpa a seleção (o Atualizar também; a recarga de 30 s, não).
  limparAo: [() => busca.value, () => JSON.stringify(filtros)],
  excluir: {
    pode: canEdit, // a permissão de hoje (Lives ou Criativos), não "só administrador"
    frase: () => 'Apagar esta live da lista?', // a pergunta de antes
    lista: false, // a lista da janela é a da tela (com o "não sai")
    lote: rotaLote.lote,
  },
  aoTerminar: () => carregar(),
})
function atualizar() {
  selecao.limpar()
  return carregar()
}

// ── Janela Incluir / Editar ─────────────────────────────────────────────────────
type Form = {
  link: string
  integration_id: string
  usuario_id: string // M-1034: o Usuário da live (created_by)
  produtos: ProdutoLive[]
  link_mega: string
  inicio_em: string // aaaa-mm-ddThh:mm (São Paulo)
  fim_em: string
  espectadores_media: string
  total_espectadores: string
  seguidores_ganhos: string
  observacao: string
}
const vazio = (): Form => ({
  link: '', integration_id: '', usuario_id: '', produtos: [], link_mega: '', inicio_em: '', fim_em: '',
  espectadores_media: '', total_espectadores: '', seguidores_ganhos: '', observacao: '',
})
const HORARIOS = ['inicio_em', 'fim_em'] as const
const NUMEROS = ['espectadores_media', 'total_espectadores', 'seguidores_ganhos'] as const
type CampoNumero = (typeof NUMEROS)[number]
const ROTULO_NUMERO: Record<CampoNumero, string> = {
  espectadores_media: 'Espectadores média',
  total_espectadores: 'Espectadores total',
  seguidores_ganhos: 'Seguidores',
}
const form = reactive<Form>(vazio())
// O formulário como abriu (o PATCH leva só o que mudou).
const antes = shallowRef<Form>(vazio())
const editando = ref<Live | null>(null)
const modalAberto = ref(false)
const salvando = ref(false)
const erroJanela = ref<string | null>(null)

const plataformaForm = computed(() => plataformaDoLink(form.link))
const lojasDoForm = computed(() =>
  plataformaForm.value ? lojas.value.filter((l) => l.plataforma === plataformaForm.value) : lojas.value,
)
const linkTravado = computed(() => !!editando.value && editando.value.status !== 'aguardando')
// O que veio da plataforma (ou o link do MEGA que veio do gravador): travado na janela.
const travado = (campo: string) => !!editando.value?.da_plataforma?.includes(campo)

function formDe(l: Live): Form {
  const n = (k: CampoNumero) => {
    const v = (l.metricas as Record<string, unknown> | null)?.[k]
    return typeof v === 'number' && Number.isFinite(v) ? String(Math.round(v)) : ''
  }
  return {
    link: l.link,
    integration_id: l.integration_id || '',
    usuario_id: l.created_by || '',
    produtos: (l.produtos_lista || []).map((p) => ({ ...p })),
    link_mega: l.link_mega || '',
    inicio_em: campoDataHoraSP(l.inicio_em),
    fim_em: campoDataHoraSP(l.fim_em),
    espectadores_media: n('espectadores_media'),
    total_espectadores: n('total_espectadores'),
    seguidores_ganhos: n('seguidores_ganhos'),
    observacao: l.observacao || '',
  }
}
function abrirJanela(l: Live | null) {
  if (!canEdit.value) return
  editando.value = l
  // No Incluir, o Usuário já vem com quem está logado.
  Object.assign(form, l ? formDe(l) : { ...vazio(), usuario_id: auth.user?.id || '' })
  antes.value = { ...form, produtos: [...form.produtos] }
  erroJanela.value = null
  esquecerBuscaProduto()
  modalAberto.value = true
}
const abrirNova = () => abrirJanela(null)
const abrirEditar = (l: Live) => abrirJanela(l)
function fechar() {
  if (salvando.value) return
  modalAberto.value = false
  esquecerBuscaProduto()
}

// O que ainda não deixa salvar (a mensagem embaixo do campo; o servidor confere de novo).
const erroLinkMegaForm = computed(() => (!travado('link_mega') && form.link_mega.trim() ? erroLinkMega(form.link_mega) : null))
const erroNumero = (k: CampoNumero) => (Number.isNaN(numeroDaJanela(form[k])) ? 'Só número inteiro (ex.: 1.500)' : null)
const fimAntes = computed(() => !!form.inicio_em && !!form.fim_em && form.fim_em < form.inicio_em)
// Conta*: na live antiga cuja conta saiu da lista (arquivada ou apagada), fica a de antes.
const contaDeAntes = computed(() => !!editando.value?.loja && form.integration_id === antes.value.integration_id)
const contaForaDaLista = computed(() => !!editando.value && !!antes.value.integration_id
  && !lojas.value.some((o) => o.id === antes.value.integration_id))
const faltaConta = computed(() => !form.integration_id && !contaDeAntes.value)
// Usuário: na live cujo usuário não está entre os ativos (saiu da empresa), fica o de antes.
const usuarioForaDaLista = computed(() => !!antes.value.usuario_id
  && !usuarios.value.some((u) => u.id === antes.value.usuario_id))
const nomeUsuarioDeAntes = computed(() => editando.value?.created_by_nome
  || (antes.value.usuario_id === auth.user?.id ? auth.user?.name : '') || 'Usuário inativo')
const camposOk = computed(() => !erroLinkMegaForm.value && !fimAntes.value && NUMEROS.every((k) => !erroNumero(k)))
// Tempo (min), só leitura: a duração que o robô deu; senão, do Início ao Fim da janela; gravando, até agora.
const tempoJanela = computed(() => {
  const l = editando.value
  if (l && travado('duracao_s')) return minutosDaLive(l, agora.value)
  const m = minutosEntre(form.inicio_em, form.fim_em)
  if (m != null) return m
  return l && !form.fim_em && l.status === 'gravando' ? minutosDaLive({ ...l, duracao_s: null }, agora.value) : null
})

// O corpo do POST (tudo que tem valor) ou do PATCH (só o que mudou; o travado nunca vai).
function corpoDaJanela(): Record<string, unknown> {
  const novo = !editando.value
  const corpo: Record<string, unknown> = {}
  const mudou = (k: keyof Form) => novo || JSON.stringify(form[k]) !== JSON.stringify(antes.value[k])
  if (novo || form.link.trim() !== antes.value.link.trim()) corpo.link = form.link.trim()
  if (mudou('integration_id')) corpo.integration_id = form.integration_id || null
  // M-1034: o Usuário só vai quando mudou (no Incluir, sem mudar, o servidor põe quem está logado).
  if (form.usuario_id && form.usuario_id !== antes.value.usuario_id) corpo.usuario_id = form.usuario_id
  if (mudou('observacao')) corpo.observacao = form.observacao
  if (mudou('produtos') && (!novo || form.produtos.length)) corpo.produtos_codigos = form.produtos.map((p) => p.codigo)
  if (!travado('link_mega') && mudou('link_mega') && (!novo || form.link_mega.trim())) corpo.link_mega = form.link_mega.trim() || null
  for (const k of HORARIOS) {
    if (!travado(k) && mudou(k) && (!novo || form[k])) corpo[k] = form[k] ? `${form[k]}:00` : null
  }
  for (const k of NUMEROS) {
    if (!travado(k) && mudou(k) && (!novo || form[k].trim())) corpo[k] = numeroDaJanela(form[k])
  }
  return corpo
}

async function salvar() {
  if (salvando.value) return
  if (!plataformaForm.value) {
    erroJanela.value = ERROS_LIVES.link_invalido
    return
  }
  if (faltaConta.value) {
    erroJanela.value = 'Escolha a conta da live.'
    return
  }
  if (!camposOk.value) {
    erroJanela.value = 'Confira os campos em vermelho.'
    return
  }
  // Conta de outra plataforma (trocou o link depois de escolher): limpa.
  if (form.integration_id && !lojasDoForm.value.some((l) => l.id === form.integration_id) && !contaDeAntes.value) {
    form.integration_id = ''
    erroJanela.value = 'A conta escolhida é de outra plataforma. Escolha de novo.'
    return
  }
  const corpo = corpoDaJanela()
  salvando.value = true
  erroJanela.value = null
  try {
    if (editando.value) {
      const atual = editando.value
      const r = Object.keys(corpo).length
        ? await api<Live>(`/api/marketing/lives/${atual.id}`, { method: 'PATCH', body: corpo })
        : atual
      lives.value = ordenarLives(lives.value.map((x) => (x.id === r.id ? r : x)))
      toasts.success('Live atualizada')
    } else {
      const r = await api<Live>('/api/marketing/lives', { method: 'POST', body: corpo })
      lives.value = ordenarLives([r, ...lives.value])
      toasts.success('Live cadastrada', 'O robô do Mac vai gravar quando ela estiver no ar.')
    }
    salvando.value = false
    fechar()
  } catch (e: any) {
    erroJanela.value = errMsg(e)
  } finally {
    salvando.value = false
  }
}

// Live com erro: "Tentar de novo" (de dentro da janela) põe de volta na fila do robô.
const regravando = ref(false)
async function regravar() {
  const l = editando.value
  if (!l || regravando.value) return
  regravando.value = true
  erroJanela.value = null
  try {
    const r = await api<Live>(`/api/marketing/lives/${l.id}/regravar`, { method: 'POST' })
    lives.value = ordenarLives(lives.value.map((x) => (x.id === r.id ? r : x)))
    editando.value = r
    toasts.success('Live de volta na fila', 'O robô do Mac tenta gravar de novo.')
  } catch (e: any) {
    erroJanela.value = errMsg(e)
  } finally {
    regravando.value = false
  }
}

// ── Descrição: escolher produtos do Estoque ─────────────────────────────────────
const buscaProduto = ref('')
const sugestoes = ref<ProdutoLive[]>([])
const sugestaoAtiva = ref(0)
const listaAberta = ref(false)
const buscandoProduto = ref(false)
const erroProduto = ref<string | null>(null)
let relogioProduto: ReturnType<typeof setTimeout> | undefined
let pedidoProduto = 0
function esquecerBuscaProduto() {
  clearTimeout(relogioProduto)
  pedidoProduto++
  buscaProduto.value = ''
  sugestoes.value = []
  listaAberta.value = false
  buscandoProduto.value = false
  erroProduto.value = null
}
watch(buscaProduto, (q) => {
  clearTimeout(relogioProduto)
  if (!q.trim()) {
    pedidoProduto++
    sugestoes.value = []
    listaAberta.value = false
    buscandoProduto.value = false
    return
  }
  relogioProduto = setTimeout(() => { void buscarProdutos(q) }, 250)
})
async function buscarProdutos(q: string) {
  const n = ++pedidoProduto
  buscandoProduto.value = true
  try {
    const r = await api<ProdutoLive[]>('/api/marketing/lives/produtos', { query: { q: q.trim() } })
    if (n !== pedidoProduto) return
    sugestoes.value = (r || []).filter((p) => !form.produtos.some((x) => x.codigo === p.codigo))
    sugestaoAtiva.value = 0
    listaAberta.value = true
    erroProduto.value = null
  } catch (e: any) {
    if (n !== pedidoProduto) return
    sugestoes.value = []
    listaAberta.value = false
    erroProduto.value = errMsg(e)
  } finally {
    if (n === pedidoProduto) buscandoProduto.value = false
  }
}
function escolherProduto(p: ProdutoLive) {
  if (!form.produtos.some((x) => x.codigo === p.codigo)) form.produtos = [...form.produtos, { ...p }]
  esquecerBuscaProduto()
}
function tirarProduto(codigo: string) {
  form.produtos = form.produtos.filter((p) => p.codigo !== codigo)
}
function teclaProduto(e: KeyboardEvent) {
  if (!listaAberta.value) return
  // Esc fecha só a lista (mesmo a de "Nenhum produto…"), não a janela.
  if (e.key === 'Escape') {
    e.stopPropagation()
    listaAberta.value = false
    return
  }
  if (!sugestoes.value.length) return
  if (e.key === 'ArrowDown') {
    e.preventDefault()
    sugestaoAtiva.value = (sugestaoAtiva.value + 1) % sugestoes.value.length
  } else if (e.key === 'ArrowUp') {
    e.preventDefault()
    sugestaoAtiva.value = (sugestaoAtiva.value - 1 + sugestoes.value.length) % sugestoes.value.length
  } else if (e.key === 'Enter') {
    e.preventDefault()
    escolherProduto(sugestoes.value[sugestaoAtiva.value])
  }
}
</script>

<template>
  <div class="space-y-3">
    <h2 class="text-lg font-semibold">Lives</h2>

    <!-- M-998: Buscar | Plataforma | Conta | Usuário | Layout | Excel | Atualizar | + Incluir … seleção (M-562). -->
    <div class="flex flex-wrap items-center gap-2" data-barra="lives">
      <div class="relative min-w-[200px] max-w-sm flex-1">
        <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
        <input
          v-model="busca"
          type="text"
          autocomplete="off"
          placeholder="Buscar live…"
          aria-label="Buscar live"
          class="h-7 w-full rounded border border-input bg-background py-0 pl-7 pr-2 text-sm"
          data-campo="busca-lives"
        />
      </div>
      <AtendimentoCaixaFiltroBotao
        baixo
        rotulo="Plataforma"
        acao="lives-plataforma"
        dica="Marcar quais plataformas aparecem"
        :opcoes="opcoes.plataforma"
        :desmarcados="filtros.plataforma ?? []"
        @update:desmarcados="(v: string[]) => filtrar('plataforma', v)"
      >
        <template #opcao="{ opcao }">
          <PlataformaSimbolo :plataforma="opcao.valor" :tamanho="16" decorativo />
          <span class="truncate">{{ opcao.rotulo }}</span>
        </template>
      </AtendimentoCaixaFiltroBotao>
      <AtendimentoCaixaFiltroBotao
        baixo
        rotulo="Conta"
        acao="lives-conta"
        dica="Marcar quais contas aparecem"
        :opcoes="opcoes.conta"
        :desmarcados="filtros.conta ?? []"
        @update:desmarcados="(v: string[]) => filtrar('conta', v)"
      />
      <AtendimentoCaixaFiltroBotao
        baixo
        rotulo="Usuário"
        acao="lives-usuario"
        dica="Marcar de quais usuários (quem cadastrou) as lives aparecem"
        :opcoes="opcoes.usuario"
        :desmarcados="filtros.usuario ?? []"
        @update:desmarcados="(v: string[]) => filtrar('usuario', v)"
      />
      <LayoutColunasMenu
        v-model:ocultas="colunasOcultas"
        :colunas="colunasOrdenadas"
        :filtros="filtros"
        :opcoes="opcoes"
        :ordem="ordem"
        @filtrar="filtrar"
      />
      <button type="button" class="btn btn-sm h-7 py-0" :disabled="!naTela.length" title="Baixar as linhas e as colunas que estão na tela" data-acao="excel" @click="exportarExcel">
        <Download class="mr-1 h-4 w-4" /> Excel
      </button>
      <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
        <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> Atualizar
      </button>
      <button
        type="button"
        class="btn btn-sm h-7 py-0"
        :disabled="!canEdit"
        :title="canEdit ? undefined : SEM_PERMISSAO"
        data-acao="incluir"
        @click="abrirNova"
      >
        <Plus class="mr-1 size-4" /> Incluir
      </button>
      <SelecaoLoteBarra :selecao="selecao">
        <template #janela="{ itens }">
          <ul class="max-h-48 overflow-y-auto list-disc pl-4 text-xs space-y-0.5" data-lista-selecao>
            <li v-for="l in itens" :key="l.id">
              {{ linhaDaLive(agoraDa(l)) }}<span v-if="naoSai(agoraDa(l))" class="text-destructive" data-nao-sai> — não sai</span>
            </li>
          </ul>
          <p
            class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs font-medium text-destructive"
            data-aviso="pagamento"
          >Estas lives são a base do pagamento das lives gravadas. Excluir tira a live do pagamento.</p>
        </template>
      </SelecaoLoteBarra>
    </div>
    <SelecaoLoteResultado :selecao="selecao" />

    <div v-if="erro" role="alert" class="flex items-center gap-2 rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>

    <!-- A tabela no padrão do tema, uma moldura só; a partir de 1024px rola por dentro com o cabeçalho preso. -->
    <div class="overflow-x-auto scroll-pt-10 rounded border-[0.75px] lg:max-h-[max(240px,calc(100vh-260px))] lg:overflow-auto">
      <table class="tabela-padrao w-full border-collapse" data-tabela="lives">
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-[5px]"
              :class="c.esquerda ? 'text-left' : 'text-center'"
              v-bind="ordem.cabecalho(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!naTela.length">
            <td :colspan="colunasVisiveis.length + 1" class="py-6 text-center text-muted-foreground" data-vazio>
              {{ carregando && !carregou ? 'Carregando lives…' : algumFiltro ? 'Nenhuma live com este filtro.' : 'Nenhuma live cadastrada.' }}
            </td>
          </tr>
          <tr
            v-for="l in naTela"
            :key="l.id"
            :class="{ 'cursor-pointer': canEdit }"
            :tabindex="canEdit ? 0 : undefined"
            :title="dicaDaLinha(l)"
            :data-live="l.id"
            :data-status="l.status"
            @click="abrirDaLinha(l, $event)"
            @keydown.enter.self="abrirDaLinha(l)"
          >
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="l" />
            </td>
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] px-2 py-1"
              :class="c.esquerda ? 'min-w-[12rem] max-w-[28rem] text-left' : 'whitespace-nowrap text-center'"
              :data-celula="c.chave"
            >
              <span v-if="c.chave === 'plataforma'" class="inline-flex align-middle" :title="ROTULO_PLATAFORMA_LIVE[l.plataforma] || l.plataforma">
                <PlataformaSimbolo :plataforma="l.plataforma" :tamanho="16" decorativo />
              </span>
              <a
                v-else-if="(c.chave === 'live' && l.link_mega) || (c.chave === 'link' && l.link)"
                :href="(c.chave === 'live' ? l.link_mega : l.link) || undefined"
                target="_blank"
                rel="noopener noreferrer"
                class="text-primary hover:underline"
                :data-abrir="c.chave"
              >Abrir</a>
              <span v-else-if="c.esquerda" class="whitespace-pre-line">{{ textoDaColuna(l, c.chave, agora) }}</span>
              <template v-else>{{ textoDaColuna(l, c.chave, agora) }}</template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- ============================================== janela Incluir / Editar -->
    <div
      v-if="modalAberto"
      class="fixed inset-0 !mt-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="live"
      @click.self="fechar"
      @keydown.esc="fechar"
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="live-titulo"
        class="w-full max-w-lg max-h-[calc(100vh-32px)] overflow-y-auto rounded-lg border border-border bg-background p-4 shadow-xl space-y-3"
      >
        <div class="flex items-center justify-between">
          <h3 id="live-titulo" class="text-sm font-semibold">{{ editando ? 'Editar live' : 'Incluir live' }}</h3>
          <button type="button" class="rounded p-1 hover:bg-muted" title="Fechar" aria-label="Fechar" :disabled="salvando" data-acao="fechar" @click="fechar">
            <X class="h-4 w-4" />
          </button>
        </div>
        <div v-if="erroJanela" class="flex items-center gap-2 rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive" role="alert" data-erro-janela>
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ erroJanela }}
        </div>
        <!-- Live com erro: o motivo e o "Tentar de novo" (antes, no cartão). -->
        <div v-if="editando?.status === 'erro'" class="flex items-start gap-2 rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive" data-erro-live>
          <span class="flex-1">{{ editando.erro || 'A gravação deu erro.' }}</span>
          <button type="button" class="btn btn-sm h-6 shrink-0 py-0 text-xs text-foreground" :disabled="regravando || salvando" data-acao="regravar" @click="regravar">
            <RotateCcw class="mr-1 h-3.5 w-3.5" /> Tentar de novo
          </button>
        </div>

        <label class="block text-xs text-muted-foreground">
          Link da live *
          <input
            id="live-link"
            v-model="form.link"
            type="text"
            autocomplete="off"
            class="mt-1 h-8 w-full rounded border bg-background px-2 text-sm text-foreground disabled:bg-muted"
            :disabled="linkTravado || salvando"
            placeholder="https://live.shopee.com.br/share?… ou https://www.tiktok.com/@conta/live"
            data-campo="link"
          />
        </label>
        <p v-if="form.link && plataformaForm" class="-mt-2 flex items-center gap-1 text-xs text-muted-foreground" data-plataforma-form>
          <PlataformaSimbolo :plataforma="plataformaForm" :tamanho="16" decorativo /> {{ ROTULO_PLATAFORMA_LIVE[plataformaForm] }}
        </p>
        <p v-else-if="form.link" class="-mt-2 text-xs text-destructive">{{ ERROS_LIVES.link_invalido }}</p>

        <div class="grid grid-cols-2 gap-2">
          <label class="block text-xs text-muted-foreground">
            Conta *
            <select id="live-loja" v-model="form.integration_id" :disabled="salvando" class="mt-1 h-8 w-full rounded border bg-background px-2 text-sm text-foreground" data-campo="conta">
              <option value="">{{ !antes.integration_id && contaDeAntes && editando?.loja ? editando.loja : '—' }}</option>
              <option v-if="contaForaDaLista" :value="antes.integration_id">{{ editando?.loja || 'Conta arquivada' }}</option>
              <option v-for="o in lojasDoForm" :key="o.id" :value="o.id">{{ o.nome }}</option>
            </select>
          </label>
          <!-- M-1034: o Usuário da live (no lugar de "Quem apresenta"), a mesma caixa da Conta. -->
          <label class="block text-xs text-muted-foreground">
            Usuário
            <select id="live-usuario" v-model="form.usuario_id" :disabled="salvando" class="mt-1 h-8 w-full rounded border bg-background px-2 text-sm text-foreground" data-campo="usuario">
              <option v-if="!antes.usuario_id" value="">—</option>
              <option v-if="usuarioForaDaLista" :value="antes.usuario_id">{{ nomeUsuarioDeAntes }}</option>
              <option v-for="u in usuarios" :key="u.id" :value="u.id">{{ u.nome }}</option>
            </select>
          </label>
        </div>

        <!-- Descrição: os produtos Simples do Estoque (digita o código ou a descrição e escolhe; vários). -->
        <div class="text-xs text-muted-foreground" data-campo="produtos">
          <label for="live-produto">Descrição</label>
          <div v-if="form.produtos.length" class="mt-1 flex flex-wrap gap-1" data-produtos-escolhidos>
            <span
              v-for="p in form.produtos"
              :key="p.codigo"
              class="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 text-xs text-foreground"
              :title="p.codigo"
              :data-produto="p.codigo"
            >
              {{ p.descricao }}
              <button type="button" class="rounded hover:bg-background" :aria-label="`Tirar ${p.descricao}`" :disabled="salvando" data-acao="tirar-produto" @click="tirarProduto(p.codigo)">
                <X class="h-3 w-3" />
              </button>
            </span>
          </div>
          <div class="relative mt-1">
            <input
              id="live-produto"
              v-model="buscaProduto"
              type="text"
              autocomplete="off"
              placeholder="Digite o código ou a descrição"
              class="h-8 w-full rounded border bg-background px-2 text-sm text-foreground"
              :disabled="salvando"
              role="combobox"
              :aria-expanded="listaAberta"
              data-campo="busca-produto"
              @keydown="teclaProduto"
              @blur="listaAberta = false"
              @focus="listaAberta = !!buscaProduto.trim() && sugestoes.length > 0"
            />
            <Loader2 v-if="buscandoProduto" class="absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 animate-spin" />
            <ul
              v-if="listaAberta"
              class="absolute left-0 right-0 z-20 mt-1 max-h-64 overflow-y-auto rounded-md border bg-background py-1 text-xs text-foreground shadow-lg"
              role="listbox"
              data-lista-produtos
              @mousedown.prevent
            >
              <li v-if="!sugestoes.length" class="px-2 py-1 text-muted-foreground">Nenhum produto Simples com esse texto.</li>
              <li
                v-for="(p, i) in sugestoes"
                :key="p.codigo"
                role="option"
                :aria-selected="i === sugestaoAtiva"
                class="flex cursor-pointer items-center justify-between gap-3 px-2 py-1"
                :class="i === sugestaoAtiva ? '' : 'hover:bg-muted/50'"
                :style="i === sugestaoAtiva ? { backgroundColor: 'hsl(var(--tema-cabecalho))', color: 'hsl(var(--tema-cabecalho-texto))' } : undefined"
                :data-sugestao="p.codigo"
                @mousedown.prevent="escolherProduto(p)"
                @mouseenter="sugestaoAtiva = i"
              >
                <span class="min-w-0 truncate">{{ p.descricao }}</span>
                <span class="shrink-0 text-muted-foreground">{{ p.codigo }}</span>
              </li>
            </ul>
          </div>
          <p v-if="erroProduto" class="mt-1 text-destructive" data-erro-produto>{{ erroProduto }}</p>
        </div>

        <label class="block text-xs text-muted-foreground">
          Live (link do MEGA)
          <input
            v-model="form.link_mega"
            type="text"
            autocomplete="off"
            class="mt-1 h-8 w-full rounded border bg-background px-2 text-sm text-foreground disabled:bg-muted"
            :disabled="travado('link_mega') || salvando"
            placeholder="Vem sozinho do gravador; enquanto não veio, dá para colar"
            data-campo="link_mega"
          />
        </label>
        <p v-if="travado('link_mega')" class="-mt-2 text-xs text-muted-foreground" data-veio="link_mega">veio do gravador</p>
        <p v-else-if="erroLinkMegaForm" class="-mt-2 text-xs text-destructive" data-erro-campo="link_mega">{{ erroLinkMegaForm }}</p>

        <fieldset class="space-y-2 border-t pt-2" data-grupo="numeros">
          <legend class="pr-2 text-[11px] font-bold uppercase tracking-wide text-muted-foreground">Números da live</legend>
          <div class="grid grid-cols-2 gap-2">
            <label v-for="k in HORARIOS" :key="k" class="block text-xs text-muted-foreground">
              {{ k === 'inicio_em' ? 'Início' : 'Fim' }}
              <input
                v-model="form[k]"
                type="datetime-local"
                class="mt-1 h-8 w-full rounded border bg-background px-2 text-sm text-foreground disabled:bg-muted"
                :disabled="travado(k) || salvando"
                :data-campo="k"
              />
            </label>
            <label v-for="k in NUMEROS" :key="k" class="block text-xs text-muted-foreground">
              {{ ROTULO_NUMERO[k] }}
              <input
                v-model="form[k]"
                type="text"
                inputmode="numeric"
                autocomplete="off"
                class="mt-1 h-8 w-full rounded border bg-background px-2 text-sm text-foreground disabled:bg-muted"
                :disabled="travado(k) || salvando"
                :data-campo="k"
              />
              <span v-if="erroNumero(k)" class="mt-0.5 block text-destructive" :data-erro-campo="k">{{ erroNumero(k) }}</span>
            </label>
            <label class="block text-xs text-muted-foreground">
              Tempo (min)
              <input
                :value="tempoJanela == null ? '' : tempoJanela.toLocaleString('pt-BR')"
                type="text"
                readonly
                tabindex="-1"
                class="mt-1 h-8 w-full rounded border bg-muted px-2 text-sm text-foreground"
                data-campo="tempo"
              />
            </label>
          </div>
          <p v-if="fimAntes" class="text-xs text-destructive" data-erro-campo="fim_em">{{ ERROS_LIVES.fim_antes_do_inicio }}</p>
        </fieldset>

        <label class="block text-xs text-muted-foreground">
          Observação
          <textarea id="live-obs" v-model="form.observacao" rows="2" :disabled="salvando" class="mt-1 w-full resize-y rounded border bg-background px-2 py-1 text-sm text-foreground" placeholder="Ex.: começa às 20h, cupom LIVE10" data-campo="observacao" />
        </label>

        <div class="flex justify-end gap-2 pt-1">
          <button type="button" class="btn btn-sm h-7 py-0" :disabled="salvando" data-acao="cancelar" @click="fechar">Cancelar</button>
          <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="salvando || !plataformaForm" data-acao="salvar" @click="salvar">
            <Loader2 v-if="salvando" class="mr-1 h-3.5 w-3.5 animate-spin" />
            {{ editando ? 'Salvar' : 'Cadastrar' }}
          </button>
        </div>
      </section>
    </div>
  </div>
</template>
