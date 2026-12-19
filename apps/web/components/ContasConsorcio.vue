<script setup lang="ts">
// Financeiro › Contas › Consórcio — planilha editável inline com auto-save (debounce 500ms).
// M-805 (11/12/2026, pedido do dono; Prévia 147): até aqui era a página /financeiro/consorcio, com
// o título "Consórcio" e item próprio no menu. Virou a aba Consórcio da Contas
// (pages/financeiro/contas.vue, /financeiro/contas/consorcio): o arquivo foi movido para cá, sem
// cópia, e sem o título (o da página é "Contas", como nas outras abas). A permissão é a de sempre
// (financeiro_consorcio; a página da Contas confere). Nada mais mudou nela com a M-805.
// M-806 (11/12/2026, pedido do dono: "Junte as colunas imposto numa só e coloque um campo em filtro
// para preencher o valor do imposto. Ele muda de acordo com o campo"; "Sim, um % só"): as colunas
// Imposto 7% e Imposto 1% viraram uma só, "Imposto", no lugar da 7% e só de leitura. A conta é feita
// aqui com o % gravado no servidor (GET/PUT /api/financeiro/consorcio/imposto, M-804; um só para
// todas as cotas): Imposto = crédito × % ÷ 100, ao centavo com metade para cima, só com lance maior
// que 0; Crédito líquido = crédito − lance − Imposto. O imposto1_manual (o 1% digitado) fica no banco
// e o servidor continua devolvendo, mas não entra mais na conta. O % aparece e muda no quadro
// "Imposto [7] %" da barra, depois do Incluir. Sem o % (a leitura falhou), o quadro fica vazio e as
// duas colunas ficam "—" (nunca supor 7). O Fundo de reserva aparece com vírgula ("5,3%").
// M-401 a M-405 (03/12/2026): no enquadramento da Tabela de Preços, com busca por
// extenso, Layout ▾ (colunas e "Filtrar") e a coluna Banco. Toda célula é texto
// simples (valores com R$, datas em dd/mm/aaaa) e o campo só aparece no foco;
// campos calculados (Imposto, Devedor, Finalizado, Crédito líquido) ficam
// read-only.
// M-447 (04/12/2026): o Banco é escolhido entre os da aba Banco, não mais digitado.
// M-470 (04/12/2026): a ordem das colunas muda arrastando a linha no Layout ▾ (peça comum).
// M-576 (06/12/2026, pedido do dono; regra 18): incluir e excluir como Estoque › Produtos, com a
// peça comum da M-550 (composables/useSelecaoLote.ts, components/SelecaoLote*.vue). Saiu a coluna
// Ações (a lixeira de cada linha): na 1ª coluna, a caixinha de seleção (cabeçalho vazio, fora do
// Layout; o clique nela só marca, não edita nem grava). Na barra: Buscar | Layout | Atualizar |
// + Incluir (branco, no lugar do "Nova linha": a mesma linha em branco, gravada do mesmo jeito) e,
// à direita, a peça: Selecionar todos | lixeira | "62 linhas · 0 selecionadas" ×. A lixeira abre
// "Excluir selecionadas" com cada linha como Empresa · Grupo · Cota · Crédito · Observação (vazio
// = "(em branco)") e o aviso de que elas saem do banco de vez; sem detalhe do servidor, o Excluir
// liga logo. A rota é POST /api/financeiro/consorcio/excluir-varios: cada linha pela exclusão de
// hoje (física; mesma permissão). As recusadas continuam marcadas, com o motivo no aviso do fim.
// Busca, filtros do Layout e Atualizar limpam a seleção; nunca vai ao servidor linha escondida.
// Quem inclui e quem exclui não mudou: + Incluir com "editar" (ou "excluir") desta tela; caixinhas
// e lixeira com "excluir" (sem ela, desligadas com a dica). A edição na célula continua.
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ChevronDown, Plus, RefreshCw, Search } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { apiErrMsg } from '~/lib/apiError'
import { EM_BRANCO, ROTULO_EM_BRANCO, caixasLigado, chaveNome, nomeEscondido, opcoesDeNomes, passaBusca, passaCaixas, semAcento, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { numeroLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'

const { api } = useApi()
const auth = useAuthStore()
const canEdit = computed(() => {
  if (auth.isAdmin) return true
  const p = auth.user?.permissions?.financeiro_consorcio
  return Boolean(p?.edit || p?.delete)
})
const canDelete = computed(() => {
  if (auth.isAdmin) return true
  return Boolean(auth.user?.permissions?.financeiro_consorcio?.delete)
})

type Row = {
  id: string
  banco_id: string | null
  banco_nome: string | null
  banco_empresa: string | null
  credito: number | null
  emp: string | null
  grupo: number | null
  cota: number | null
  alienacao: string | null
  nf: string | null
  parc_a_pagar: number | null
  lance: number | null
  valor_parc: number | null
  atualizado: string | null  // YYYY-MM-DD
  fundo_reserva: string | null
  obs: string | null
  // O 1% digitado de antes (0447). M-806: o servidor continua devolvendo, mas a tela não usa mais.
  imposto1_manual: number | null
}

// ── Colunas ───────────────────────────────────────────────────────────
// Na ordem de fábrica (a do "Ordem original"). `largura` é a mínima (px): a coluna cresce com o valor, menos a que
// `corta` o texto comprido. `tipo` = editável (sem ele, calculada); a chave das editáveis é
// o campo que vai para o servidor (menos a do Banco: ver o bloco dele). `filtro` = o quadro
// do "Filtrar" no Layout ▾.
type Coluna = {
  chave: string
  rotulo: string
  largura: number
  tipo?: 'texto' | 'numero' | 'reais' | 'data' | 'lista' | 'banco'
  filtro?: 'caixas' | 'numero' | 'data'
  corta?: boolean
  dica?: string
}
const COLUNAS: Coluna[] = [
  { chave: 'banco', rotulo: 'Banco', largura: 72, tipo: 'banco', corta: true },
  { chave: 'credito', rotulo: 'Crédito', largura: 96, tipo: 'reais' },
  { chave: 'emp', rotulo: 'Empresa', largura: 72, tipo: 'texto', filtro: 'caixas' },
  { chave: 'grupo', rotulo: 'Grupo', largura: 52, tipo: 'numero', filtro: 'caixas' },
  { chave: 'cota', rotulo: 'Cota', largura: 52, tipo: 'numero', filtro: 'caixas' },
  { chave: 'alienacao', rotulo: 'Alienação', largura: 88, tipo: 'lista', filtro: 'caixas' },
  { chave: 'nf', rotulo: 'NF', largura: 92, tipo: 'texto' },
  { chave: 'parc_a_pagar', rotulo: 'Parcela a pagar', largura: 64, tipo: 'numero', filtro: 'numero' },
  { chave: 'lance', rotulo: 'Lance', largura: 92, tipo: 'reais' },
  // M-806: "Imposto" (o % da barra), no lugar da Imposto 7%; saiu a Imposto 1%. A chave continua
  // 'imposto7': o Layout guardado neste navegador (consorcio.colunasOcultas e consorcio.colunasOrdem)
  // vale para ela como valia para a 7%, e o 'imposto1_manual' guardado é ignorado (coluna que não
  // existe sai da leitura).
  { chave: 'imposto7', rotulo: 'Imposto', largura: 84 },
  { chave: 'valor_parc', rotulo: 'Valor parc.', largura: 84, tipo: 'reais' },
  { chave: 'devedor', rotulo: 'Devedor', largura: 96, filtro: 'numero' },
  { chave: 'atualizado', rotulo: 'Atualizado', largura: 80, tipo: 'data', filtro: 'data' },
  { chave: 'finalizado', rotulo: 'Finalizado', largura: 80, filtro: 'data' },
  { chave: 'credito_liquido', rotulo: 'Crédito líquido', largura: 96, filtro: 'numero' },
  { chave: 'fundo_reserva', rotulo: 'Fundo de reserva', largura: 64, tipo: 'texto', filtro: 'caixas' },
  { chave: 'obs', rotulo: 'Observação', largura: 190, tipo: 'texto', filtro: 'caixas', corta: true },
]

// As colunas escondidas ficam neste navegador (guarda as ESCONDIDAS: coluna nova nasce à vista).
const CHAVE_COLUNAS_OCULTAS = 'consorcio.colunasOcultas'
function lerColunasOcultas(texto: string | null): string[] {
  return (texto ?? '').split(',').filter((chave) => COLUNAS.some((c) => c.chave === chave))
}
const colunasOcultas = ref<string[]>([])
function mostrarColuna(chave: string, sim: boolean) {
  const resto = colunasOcultas.value.filter((c) => c !== chave)
  colunasOcultas.value = sim ? resto : [...resto, chave]
}
function marcarColunas(sim: boolean) {
  colunasOcultas.value = sim ? [] : COLUNAS.map((c) => c.chave)
}

// M-470: a ordem das colunas (marcadas ou não), arrastando a linha no Layout ▾; fica neste
// navegador, numa chave junto da das escondidas. Marcar e desmarcar não mexem nela.
const CHAVE_COLUNAS_ORDEM = 'consorcio.colunasOrdem'
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(COLUNAS, { chave: CHAVE_COLUNAS_ORDEM })
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))

// M-805: a moldura desconta a altura de verdade da barra. Com o quadro do % (M-806) ela quebra em 2
// linhas em tela de 1366px com o menu aberto; sem isso, a página rolaria junto com a tabela.
const barraEl = ref<HTMLElement | null>(null)
const alturaBarra = ref(28)
let observaBarra: ResizeObserver | null = null
onMounted(() => {
  if (typeof ResizeObserver === 'undefined' || !barraEl.value) return
  observaBarra = new ResizeObserver(() => {
    alturaBarra.value = Math.round(barraEl.value?.getBoundingClientRect().height ?? 28) || 28
  })
  observaBarra.observe(barraEl.value)
})
onBeforeUnmount(() => observaBarra?.disconnect())

// Lido só depois de montar (no servidor não há localStorage).
onMounted(() => {
  try {
    colunasOcultas.value = lerColunasOcultas(localStorage.getItem(CHAVE_COLUNAS_OCULTAS))
  } catch { /* navegador sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_COLUNAS_OCULTAS, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
  window.addEventListener('pagehide', gravarAntesDeSair)
})
onBeforeUnmount(() => {
  window.removeEventListener('pagehide', gravarAntesDeSair)
  gravarAntesDeSair()
})

// ── Leitura e gravação ────────────────────────────────────────────────
const rows = ref<Row[]>([])
const loading = ref(false)
const errorText = ref<string | null>(null)
// id -> timer pendente do auto-save. Permite cancelar quando o user
// digita rápido na mesma célula.
const saveTimers: Record<string, ReturnType<typeof setTimeout>> = {}
// id -> campos editados que ainda não foram salvos. O PATCH leva todos: antes
// só ia o último, e editar o Crédito e logo em seguida o Lance perdia o Crédito.
const camposPendentes: Record<string, Set<keyof Row>> = {}
// id -> gravação em andamento. Uma por vez em cada linha: a mais velha nunca
// chega depois da mais nova.
const gravacoes: Record<string, Promise<void>> = {}
// id -> campos editados desde o último Atualizar (a espera das gravações conta): a
// resposta dele é mais velha que eles e não os troca.
let editadosNaLeitura: Record<string, Set<keyof Row>> = {}

const ALIENACAO_OPTIONS = ['', 'a contemplar', 'ag. repasse', 'pago']

async function load() {
  loading.value = true
  errorText.value = null
  editadosNaLeitura = {}
  for (const row of rows.value) void persist(row)
  // M-806: o % do imposto é relido junto (o Atualizar também relê).
  const lendoImposto = lerImposto()
  await Promise.all(Object.values(gravacoes))
  try {
    const r = await api<Row[]>('/api/financeiro/consorcio')
    const naTela = new Map(rows.value.map((row) => [row.id, row]))
    // Coerce alienacao null → '' so the <select v-model> matches the
    // empty-string option ("—") explicitly. Without this, the select
    // would render the first option visually but row.alienacao would
    // stay null — and the SSR-rendered HTML for `<select :value=>` had
    // no way to encode the selected option, so on F5 the dropdown
    // appeared empty until the user re-clicked it.
    rows.value = r.map((row) => ({
      ...row,
      alienacao: row.alienacao ?? '',
      ...Object.fromEntries([...(editadosNaLeitura[row.id] ?? [])].map((c) => [c, naTela.get(row.id)?.[c]])),
    }))
  } catch (e: any) {
    // As linhas que já estavam na tela ficam (podem ter uma célula sendo digitada).
    errorText.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    aplicarFiltros()
    // A linha em que se digita fica à vista, com o campo aberto.
    if (digitando.value) idsVisiveis.value.add(digitando.value.id)
    loading.value = false
  }
  await lendoImposto
}

function marcarEditado(row: Row, field: keyof Row) {
  ;(camposPendentes[row.id] ??= new Set()).add(field)
  ;(editadosNaLeitura[row.id] ??= new Set()).add(field)
}

function scheduleSave(row: Row, field: keyof Row, value: any) {
  ;(row as any)[field] = value
  marcarEditado(row, field)
  if (saveTimers[row.id]) clearTimeout(saveTimers[row.id])
  saveTimers[row.id] = setTimeout(() => {
    void persist(row)
  }, 500)
}

// Salva os campos pendentes da linha (e `field`, quando vem do select da
// alienação, que salva na hora) num PATCH só.
async function persist(row: Row, field?: keyof Row) {
  if (field) marcarEditado(row, field)
  gravacoes[row.id] = (gravacoes[row.id] ?? Promise.resolve()).then(() => enviar(row.id))
  await gravacoes[row.id]
}

function tirarPendentes(id: string): Set<keyof Row> | undefined {
  clearTimeout(saveTimers[id])
  delete saveTimers[id]
  const campos = camposPendentes[id]
  delete camposPendentes[id]
  return campos
}

// Os campos só saem dos pendentes aqui, na vez deles: o gravarAntesDeSair acha os que ainda
// esperam a gravação anterior. A linha é a de agora (o Atualizar troca os objetos).
// keepalive: a gravação termina mesmo se a aba for fechada no meio.
async function enviar(id: string) {
  const campos = tirarPendentes(id)
  const row = rows.value.find((r) => r.id === id)
  if (!campos || !row) return
  const body = Object.fromEntries([...campos].map((c) => [c, row[c]]))
  try {
    await api(`/api/financeiro/consorcio/${id}`, { method: 'PATCH', body, keepalive: true })
  } catch (e: any) {
    errorText.value = `Falha ao salvar ${Object.keys(body).join(', ')}: ${e?.data?.detail?.code || 'erro'}`
  }
}

// Fechar a aba, recarregar ou ir para outra tela antes dos 0,5 s: salva na hora.
// Sai do campo primeiro: a data apagada no teclado só é lida no blur.
function gravarAntesDeSair() {
  if (digitando.value) (document.activeElement as HTMLElement | null)?.blur()
  for (const row of rows.value) void enviar(row.id)
  // M-806: o % digitado e ainda no campo (F5, fechar a aba, outra aba da Contas) também vai.
  if (editandoImposto.value) void gravarImposto()
}

async function addRow() {
  try {
    const r = await api<Row>('/api/financeiro/consorcio', {
      method: 'POST',
      body: { emp: '', alienacao: '' },
    })
    rows.value = [r, ...rows.value]
    // A linha nova aparece mesmo com filtro ligado (ainda está em branco).
    idsVisiveis.value.add(r.id)
  } catch (e: any) {
    errorText.value = e?.data?.detail?.code || 'erro_create'
  }
}

// ── Banco (M-447) ─────────────────────────────────────────────────────
// O menu de caixinhas da célula, escolha única. A rota da lista e os campos da linha são os
// do servidor (M-439 e M-441); a lista é lida a cada abertura, só para o menu aberto.
const ROTA_BANCOS = '/api/bancos/opcoes?para=consorcio'
const CAMPOS_BANCO = ['banco_id', 'banco_nome', 'banco_empresa'] as const
type OpcaoBanco = { id: string | null, rotulo: string }
const menuBanco = ref<{ linha: string, opcoes: OpcaoBanco[], aviso: string } | null>(null)
// As linhas com o banco sendo gravado: o menu espera, para a escolha mais velha não vencer.
const bancosGravando = reactive(new Set<string>())
// Sem mensagem do servidor (queda, erro 500), a do $fetch é técnica e em inglês.
const erroDoServidor = (e: any) => apiErrMsg({ data: e?.data, message: 'O servidor não respondeu, tente de novo' })

async function abrirBanco(row: Row, abrir: boolean) {
  const semBanco = { id: null, rotulo: VAZIO }
  menuBanco.value = abrir && !bancosGravando.has(row.id) ? { linha: row.id, opcoes: [], aviso: 'Carregando...' } : null
  const menu = menuBanco.value
  if (!menu) return
  try {
    const bancos = await api<{ id: string, banco: string, empresa: string }[]>(ROTA_BANCOS)
    menu.opcoes = [semBanco, ...bancos.map((b) => ({ id: b.id, rotulo: `${b.banco} · ${b.empresa}` }))]
    // M-1119: a aba Banco virou Cadastros › Financeiro › Conta financeira (o aviso diz onde cadastrar).
    menu.aviso = bancos.length ? '' : 'Nenhum banco cadastrado em Conta financeira'
  } catch (e) {
    menu.opcoes = [semBanco]
    menu.aviso = erroDoServidor(e)
  }
}

// O menu abre sem caixinha (a lista está sendo lida): o foco vai para ele, senão o Tab não entra.
function focarMenuBanco(e: Event) {
  (e.target as HTMLElement).querySelector<HTMLElement>('[data-menu-banco]')?.focus({ preventScroll: true })
}
// Rolar a tabela fecha o menu, que ficaria solto, longe da cota. O foco volta antes, sem rolar:
// senão o menu o devolve ao fechar e a tabela pula de volta para a célula.
function fecharAoRolar(e: Event) {
  (e.target as HTMLElement).querySelector<HTMLElement>('[data-acao="banco"][data-state="open"]')?.focus({ preventScroll: true })
  menuBanco.value = null
}
// Duplo clique na caixinha: o menu fecha no 1º e o 2º cairia no campo de outra cota.
function ignorarSegundoClique(e: MouseEvent) {
  if (e.detail > 1 && (e.target as HTMLElement).matches('.cell-input:not(:focus)')) e.preventDefault()
}

// Vai num PATCH só dele: a recusa do banco não derruba o que se digitou nas outras células.
async function escolherBanco(row: Row, escolhido: string | null) {
  menuBanco.value = null
  const banco_id = escolhido === row.banco_id ? null : escolhido // clicar no marcado desmarca
  if (banco_id === row.banco_id) return
  bancosGravando.add(row.id)
  try {
    const gravada = await api<Row>(`/api/financeiro/consorcio/${row.id}`, { method: 'PATCH', body: { banco_id }, keepalive: true })
    // O Atualizar pode ter trocado a linha, ou estar lendo a de antes desta gravação.
    const naTela = rows.value.find((r) => r.id === row.id)
    for (const campo of CAMPOS_BANCO) {
      if (naTela) naTela[campo] = gravada[campo]
      ;(editadosNaLeitura[row.id] ??= new Set()).add(campo)
    }
  } catch (e) {
    errorText.value = `Falha ao salvar banco: ${erroDoServidor(e)}`
  } finally {
    bancosGravando.delete(row.id)
  }
}

// ── Calculadas ────────────────────────────────────────────────────────
function numOrZero(v: number | null | undefined): number {
  return v == null || isNaN(Number(v)) ? 0 : Number(v)
}

// Em centavos inteiros ("131042.96" → 13104296): as contas sem o erro da vírgula flutuante.
function centavosDe(v: number | string | null | undefined): number {
  return Math.round(numOrZero(v as number | null) * 100)
}

// ── O % do imposto (M-806) ────────────────────────────────────────────
// Um só para todas as cotas, gravado no servidor (M-804). null = sem o % (a leitura falhou ou ainda
// não chegou): o quadro da barra fica vazio e Imposto e Crédito líquido ficam "—" (nunca supor 7).
const ROTA_IMPOSTO = '/api/financeiro/consorcio/imposto'
const percentual = ref<number | null>(null)
// O que está no quadro: o % gravado com vírgula ("7,5") ou, no foco, o que se digita.
const textoImposto = ref('')
const editandoImposto = ref(false)
// As gravações do % vão uma depois da outra, e a releitura (Atualizar) espera a que estiver indo.
let gravandoImposto: Promise<unknown> = Promise.resolve()
// O último % mandado ao servidor enquanto a gravação ainda vai (o "mudou?" compara com ele, não com o
// gravado: 7 → 8 → 7 rápido manda os dois) e quantos já foram mandados (uma leitura que começou antes
// de uma gravação não troca o que ela gravou).
let pedidoImposto: number | null = null
let gravacoesImposto = 0

// 7.5 → "7,5"; sem o %, vazio.
function percentualNaTela(n: number | null): string {
  return n == null ? '' : String(n).replace('.', ',')
}
// "7", "7,5" ou "7.5": de 0 a 100, até 2 casas. O resto (vazio, texto, negativo, 3 casas) = undefined.
function lerPercentual(texto: string): number | undefined {
  const m = /^\s*(\d{1,3})(?:[.,](\d{1,2}))?\s*$/.exec(texto)
  if (!m) return undefined
  const n = Number(`${m[1]}.${m[2] ?? '0'}`)
  return n <= 100 ? n : undefined
}
function mostrarPercentual() {
  if (!editandoImposto.value) textoImposto.value = percentualNaTela(percentual.value)
}
async function lerImposto() {
  await gravandoImposto
  const antes = gravacoesImposto
  try {
    const r = await api<{ percentual: number }>(ROTA_IMPOSTO)
    if (gravacoesImposto !== antes) return
    const n = Number(r?.percentual)
    if (r?.percentual == null || !Number.isFinite(n)) throw new Error('sem o % do imposto')
    percentual.value = n
  } catch (e: any) {
    if (gravacoesImposto !== antes) return
    percentual.value = null
    // O aviso de erro de sempre, embaixo da barra.
    errorText.value ??= e?.data?.detail?.code || e?.message || 'erro'
  }
  mostrarPercentual()
}
// Enter ou sair do quadro grava (PUT) só se mudou; gravado, as duas colunas mudam na hora, em todas as
// cotas com lance. Inválido, vazio ou erro na gravação: o quadro volta ao gravado.
async function gravarImposto() {
  editandoImposto.value = false
  const n = lerPercentual(textoImposto.value)
  if (!canEdit.value || percentual.value == null || n === undefined || n === (pedidoImposto ?? percentual.value)) {
    mostrarPercentual()
    return
  }
  textoImposto.value = percentualNaTela(n)
  pedidoImposto = n
  const minha = ++gravacoesImposto
  // keepalive: a gravação termina mesmo se a aba for fechada no meio (como as das células).
  const gravando = gravandoImposto.then(() => api<{ percentual: number }>(ROTA_IMPOSTO, { method: 'PUT', body: { percentual: n }, keepalive: true }))
  gravandoImposto = gravando.catch(() => {})
  try {
    const r = await gravando
    const gravado = Number(r?.percentual)
    percentual.value = r?.percentual != null && Number.isFinite(gravado) ? gravado : n
  } catch (e) {
    errorText.value = `Falha ao salvar o % do imposto: ${erroDoServidor(e)}`
  } finally {
    if (minha === gravacoesImposto) pedidoImposto = null
  }
  mostrarPercentual()
}
function soltarImposto(e: KeyboardEvent, voltar: boolean) {
  if (voltar) {
    editandoImposto.value = false
    mostrarPercentual()
  }
  ;(e.target as HTMLInputElement).blur()
}

// Imposto = crédito × % ÷ 100, ao centavo com metade para cima, só com lance maior que 0. Em centavos
// inteiros (BigInt: crédito grande não perde centavo).
function imposto(row: Row): number | null {
  if (percentual.value == null || !row.lance || numOrZero(row.lance) <= 0) return null
  const produto = BigInt(centavosDe(row.credito)) * BigInt(Math.round(percentual.value * 100))
  const negativo = produto < BigInt(0)
  const centavos = ((negativo ? -produto : produto) + BigInt(5000)) / BigInt(10000)
  return Number(negativo ? -centavos : centavos) / 100
}
function devedor(row: Row): number {
  return numOrZero(row.parc_a_pagar) * numOrZero(row.valor_parc)
}
function finalizado(row: Row): string | null {
  if (!row.atualizado || !row.parc_a_pagar) return null
  const [y, m, d] = row.atualizado.split('-').map(Number)
  if (!y || !m || !d) return null
  const dt = new Date(y, m - 1, d)
  dt.setDate(dt.getDate() + row.parc_a_pagar * 30)
  return dt.toLocaleDateString('pt-BR')
}
// Crédito líquido = crédito − lance − Imposto (M-806: sem o 1%); sem lance, ou sem o %, "—".
function creditoLiquido(row: Row): number | null {
  const i = imposto(row)
  if (i == null) return null
  return (centavosDe(row.credito) - centavosDe(row.lance) - centavosDe(i)) / 100
}

// ── O que a célula mostra ─────────────────────────────────────────────
const VAZIO = '—'
const REAIS = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })
function fmtMoney(n: number | string | null | undefined): string {
  return n == null || n === '' ? '' : REAIS.format(Number(n))
}

const CALCULADAS: Record<string, (row: Row) => string | null> = {
  imposto7: (row) => fmtMoney(imposto(row)),
  devedor: (row) => fmtMoney(devedor(row)),
  finalizado,
  credito_liquido: (row) => fmtMoney(creditoLiquido(row)),
}
function valorDaCelula(row: Row, c: Coluna): string {
  return String(row[c.tipo === 'banco' ? 'banco_nome' : c.chave as keyof Row] ?? '')
}
function textoDaCelula(row: Row, c: Coluna): string {
  const calculada = CALCULADAS[c.chave]
  if (calculada) return calculada(row) || VAZIO
  const valor = valorDaCelula(row, c)
  if (c.tipo === 'reais') return fmtMoney(valor) || VAZIO
  if (c.tipo === 'data') return valor.split('-').reverse().join('/') || VAZIO
  if (c.chave === 'fundo_reserva') return comVirgula(valor.trim()) || VAZIO
  return valor.trim() || VAZIO
}
// M-806: o Fundo de reserva aparece com vírgula ("5.3%" → "5,3%"), na célula e no Filtrar; a edição
// e o texto gravado não mudam. Só texto com "%": um valor em reais escrito ali ("R$ 1.500") fica igual.
function comVirgula(texto: string): string {
  return texto.includes('%') ? texto.replace(/(\d)\.(\d)/g, '$1,$2') : texto
}
// O texto cortado aparece inteiro com o mouse em cima.
function dicaDaCelula(row: Row, c: Coluna): string | undefined {
  return (c.corta && valorDaCelula(row, c).trim()) || undefined
}

// ── O que se digita ───────────────────────────────────────────────────
// "R$ 131.042,96", "131042.96" e "131.042" viram número (em centavos inteiros, como o
// servidor guarda). Vazio = null; o que não é número = undefined. Sem vírgula, um ponto só
// com 1 ou 2 algarismos depois é decimal; nos outros casos o ponto é milhar.
function lerNumero(texto: string): number | null | undefined {
  if (!texto.trim()) return null
  let t = texto.replace(/R\$|\s/gi, '')
  if (/^[^,]*,[^,.]*$/.test(t)) t = t.replace(/\./g, '').replace(',', '.')
  else if (!/^-?\d*\.\d{1,2}$/.test(t)) t = t.replace(/\./g, '')
  return /^-?(\d{1,12}(\.\d*)?|\.\d+)$/.test(t) ? Number(`${Math.round(Number(`${t}e2`))}e-2`) : undefined
}
// Data pela metade no teclado ("0002-04-13", ainda no começo do ano) não é data.
function dataCompleta(texto: string): boolean {
  return texto >= '1900'
}
// O valor que a célula grava; undefined = ainda não é um valor, não grava. `badInput`: número
// ou data incompletos, em que o navegador dá valor vazio (salvar ali apagava a célula e
// "500.00" virava 5000: achado na revisão de 03/11).
function lerCelula(c: Coluna, campo: HTMLInputElement): string | number | null | undefined {
  if (campo.validity?.badInput) return undefined
  const texto = campo.value
  if (c.tipo === 'numero') return Number(texto) || null
  if (c.tipo === 'data') return texto === '' ? null : dataCompleta(texto) ? texto : undefined
  if (c.tipo !== 'reais') return texto
  return lerNumero(texto)
}

// A célula em que se digita: até sair dela, o campo fica com o texto como foi digitado
// (nem a resposta do servidor o troca). `antes` = o valor que ela tinha.
const digitando = ref<{ id: string, chave: string, texto: string, antes: any } | null>(null)
function digitandoEm(row: Row, c: Coluna) {
  const d = digitando.value
  return d?.id === row.id && d.chave === c.chave ? d : null
}
function textoParaDigitar(row: Row, c: Coluna): string {
  const valor = valorDaCelula(row, c)
  return c.tipo === 'reais' ? valor.replace('.', ',') : valor
}
function aoDigitar(row: Row, c: Coluna, e: Event) {
  const campo = e.target as HTMLInputElement
  const chave = c.chave as keyof Row
  const d = digitandoEm(row, c)
  const antes = d ? d.antes : row[chave]
  digitando.value = { id: row.id, chave: c.chave, texto: campo.value, antes }
  // O que não é um valor não grava: a célula volta ao que tinha antes de se digitar nela.
  const lido = lerCelula(c, campo)
  const valor = lido === undefined ? antes : lido
  // Digitar de novo o mesmo valor grava de novo (a gravação anterior pode ter falhado).
  if (valor !== row[chave] || (lido !== undefined && e.type === 'input')) scheduleSave(row, chave, valor)
}
function aoSair(row: Row, c: Coluna, e: Event) {
  // Relê o campo: apagar a data parte por parte só avisa na primeira (ainda incompleta).
  if (digitandoEm(row, c)) aoDigitar(row, c, e)
  digitando.value = null
  ;(e.target as HTMLInputElement).value = textoParaDigitar(row, c)
}
// Rolar a tabela com o mouse em cima do campo de número trocava o número: sai do campo antes.
function soltarNaRodinha(c: Coluna, e: Event) {
  if (c.tipo === 'numero') (e.target as HTMLElement).blur()
}

// ── Busca e filtros ───────────────────────────────────────────────────
const busca = ref('')
const CAMPOS_DA_BUSCA = ['banco_nome', 'emp', 'grupo', 'cota', 'alienacao', 'nf', 'obs'] as const

// "1654/566" é o grupo 1654 com a cota começando por 566, e "1654/", o grupo 1654;
// o resto procura o texto em qualquer posição de cada campo.
function passaNaBusca(row: Row, texto: string): boolean {
  const grupoCota = /^\s*(\d+)\s*\/\s*(\d*)\s*$/.exec(texto)
  if (grupoCota) return String(row.grupo ?? '') === grupoCota[1] && String(row.cota ?? '').startsWith(grupoCota[2]!)
  return passaBusca(CAMPOS_DA_BUSCA.map((c) => row[c]), texto)
}

// "Kia", "KIA" e "Kia " são a mesma empresa.
function empresaDaLinha(emp: string | null | undefined): string {
  return (emp ?? '').trim().toUpperCase()
}

// O "Filtrar" de cada coluna. Caixas: guarda as desmarcadas (tudo marcado = sem filtro; valor
// novo entra marcado). Número e data: os campos preenchidos valem juntos; `vazio` = só as
// linhas sem o valor. Não ficam guardados: recarregar a página limpa.
const filtros = reactive(Object.fromEntries(COLUNAS.filter((c) => c.filtro).map((c) => [c.chave, {
  desmarcadas: [] as string[], igual: '', maior: '', menor: '', de: '', ate: '', vazio: false,
}])))
const COMPARACOES = [['igual', 'Igual a'], ['maior', 'Maior que'], ['menor', 'Menor que']] as const
const PERIODO = [['de', 'De'], ['ate', 'Até']] as const

function chaveDaCaixa(row: Row, c: Coluna): string {
  return c.chave === 'emp' ? empresaDaLinha(row.emp) : chaveNome(row[c.chave as keyof Row])
}
// Os valores de todas as linhas, A–Z e "(em branco)" por último; Grupo, Cota e Fundo de
// reserva ("2.5%") pelo número.
const opcoes = computed<Record<string, OpcaoFiltro[]>>(() => Object.fromEntries(
  COLUNAS.filter((c) => c.filtro === 'caixas').map((c) => {
    const lista = opcoesDeNomes(rows.value.map((row) => chaveDaCaixa(row, c)))
    if (!['grupo', 'cota', 'fundo_reserva'].includes(c.chave)) return [c.chave, lista]
    const numero = (o: OpcaoFiltro) => {
      const n = Number.parseFloat(o.valor.replace(',', '.'))
      return Number.isNaN(n) ? (o.valor === EM_BRANCO ? 2e9 : 1e9) : n
    }
    const ordenada = lista.sort((a, b) => numero(a) - numero(b))
    return [c.chave, c.chave === 'fundo_reserva' ? ordenada.map((o) => ({ ...o, rotulo: comVirgula(o.rotulo) })) : ordenada]
  }),
))

function filtroLigado(c: Coluna): boolean {
  const f = filtros[c.chave]
  if (!f) return false
  if (c.filtro === 'caixas') return caixasLigado(f.desmarcadas, opcoes.value[c.chave]!)
  return f.vazio || [f.igual, f.maior, f.menor].some((t) => lerNumero(t) != null) || [f.de, f.ate].some(dataCompleta)
}
const layoutLigado = computed(() => COLUNAS.some(filtroLigado))

// Número e data filtram pelo que a célula mostra (calculados também, até os centavos).
function passaNoFiltro(row: Row, c: Coluna): boolean {
  const f = filtros[c.chave]!
  if (c.filtro === 'caixas') return passaCaixas(chaveDaCaixa(row, c), f.desmarcadas, opcoes.value[c.chave]!)
  const texto = textoDaCelula(row, c)
  if (f.vazio || texto === VAZIO) return f.vazio && texto === VAZIO
  if (c.filtro === 'data') {
    const dia = texto.split('/').reverse().join('-')
    return (!dataCompleta(f.de) || dia >= f.de) && (!dataCompleta(f.ate) || dia <= f.ate)
  }
  const valor = lerNumero(texto)!
  const [igual, maior, menor] = [f.igual, f.maior, f.menor].map(lerNumero)
  return (igual == null || valor === igual) && (maior == null || valor > maior) && (menor == null || valor < menor)
}

// Quem aparece é decidido quando a busca ou um filtro muda (ou ao atualizar), não a cada
// tecla: trocar a empresa ou a alienação de uma linha não a faz sumir da tela.
const idsVisiveis = ref(new Set<string>())
function aplicarFiltros() {
  const ligados = COLUNAS.filter(filtroLigado)
  idsVisiveis.value = new Set(rows.value
    .filter((row) => passaNaBusca(row, busca.value) && ligados.every((c) => passaNoFiltro(row, c)))
    .map((row) => row.id))
}
watch(() => JSON.stringify([semAcento(busca.value), filtros]), aplicarFiltros)
const linhasVisiveis = computed(() => rows.value.filter((r) => idsVisiveis.value.has(r.id)))

// Quadros do "Filtrar" abertos no Layout ▾ (vários de uma vez): chave -> a busca de dentro dele.
const quadros = reactive<Record<string, string>>({})
function alternarQuadro(chave: string) {
  if (chave in quadros) delete quadros[chave]
  else quadros[chave] = ''
}
const VALORES_SEM_BUSCA = 12
function temBusca(chave: string): boolean {
  return opcoes.value[chave]!.filter((o) => o.valor !== EM_BRANCO).length > VALORES_SEM_BUSCA
}
function marcarValor(chave: string, valor: string, sim: boolean) {
  const f = filtros[chave]!
  const resto = f.desmarcadas.filter((v) => v !== valor)
  f.desmarcadas = sim ? resto : [...resto, valor]
}
function marcarValores(chave: string, sim: boolean) {
  filtros[chave]!.desmarcadas = sim ? [] : opcoes.value[chave]!.map((o) => o.valor)
}

// ── Excluir várias (M-576, a peça da M-550) ───────────────────────────
// O nome da linha na janela e nos recusados: Empresa · Grupo · Cota · Crédito · Observação, como
// a tela mostra ("KIA · 1513 · 143 · R$ 131.042,96 · contemplada"); vazio = "(em branco)". O
// mesmo do servidor (routers/financeiro.nome_consorcio).
function nomeDaLinha(row: Row): string {
  const partes = [
    (row.emp ?? '').trim(),
    row.grupo == null ? '' : String(row.grupo),
    row.cota == null ? '' : String(row.cota),
    fmtMoney(row.credito),
    (row.obs ?? '').trim(),
  ]
  return partes.map((p) => p || ROTULO_EM_BRANCO).join(' · ')
}
// A pergunta da lixeira de hoje ("Excluir esta linha?"); com várias, a lista vem embaixo.
function fraseExcluir(itens: Row[]): string {
  return itens.length === 1 ? 'Excluir esta linha?' : `Excluir as ${numeroLote(itens.length)} linhas marcadas?`
}
// NOVO na janela (M-576): a exclusão é física, como a de hoje.
function avisoExclusao(n: number): string {
  return n === 1
    ? 'Esta linha será apagada de vez do banco. Não dá para desfazer.'
    : 'Estas linhas serão apagadas de vez do banco. Não dá para desfazer.'
}

const rotaExcluir = rotaDeLote<Row>({ api, url: '/api/financeiro/consorcio/excluir-varios', idDe: (r) => r.id })
// A busca e os filtros do Layout como a pessoa deixou: só a troca de verdade limpa a seleção
// ("Marcar todas" com tudo já marcado não troca nada).
const buscaEFiltros = computed(() => JSON.stringify([busca.value, filtros]))
// As linhas da peça são as da tela (busca e filtros de agora): "62 linhas · 0 selecionadas".
// Sem guardar entre páginas (não há páginas): a busca e os filtros limpam a seleção.
const selecao = useSelecaoLote<Row>({
  itens: linhasVisiveis,
  idDe: (r) => r.id,
  nomeDe: nomeDaLinha,
  singular: 'linha',
  plural: 'linhas',
  genero: 'a',
  limparAo: [buscaEFiltros],
  excluir: {
    pode: canDelete,
    dica: 'Sem permissão para excluir',
    lote: rotaExcluir.lote,
    frase: fraseExcluir,
  },
  // As excluídas saem da tela na hora (mesmo se a releitura cair) e a edição que esperava a vez
  // delas não vai mais ao servidor (como a lixeira de hoje); depois, a releitura (as recusadas
  // continuam marcadas).
  aoTerminar: (r) => {
    const sairam = new Set(r.feitos)
    for (const id of sairam) tirarPendentes(id)
    if (sairam.size) rows.value = rows.value.filter((row) => !sairam.has(row.id))
    return load()
  },
})
// O Atualizar limpa a seleção (a releitura depois do Excluir não).
function atualizar() {
  selecao.limpar()
  return load()
}

// Depois dos filtros: o load() já aplica o filtro nas linhas que chegam.
await load()
</script>

<template>
  <!-- M-401 (03/12/2026): no enquadramento da Tabela de Preços. M-805: sem o título (o da página
       é "Contas", com as abas em cima). -->
  <div>
    <!-- Barra (28px): busca | Layout ▾ | Atualizar | + Incluir | Imposto [7] %. Tela estreita: quebra a
         linha. M-576: "+ Incluir" branco no lugar do "Nova linha" (a mesma linha em branco) e, à
         direita, a peça da M-550: Selecionar todos | lixeira | "62 linhas · 0 selecionadas" ×. -->
    <div ref="barraEl" class="flex flex-wrap items-center gap-2" data-barra-consorcio>
      <div class="relative w-[384px] max-w-full">
        <Search class="absolute left-2 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
        <input
          v-model="busca"
          autocomplete="off"
          placeholder="Buscar por grupo, cota, empresa, NF ou observação..."
          aria-label="Buscar por grupo, cota, empresa, NF ou observação"
          data-busca
          class="h-7 w-full rounded border bg-background py-0 pl-7 pr-1 text-sm"
        />
      </div>
      <!-- Layout ▾ (M-404): as caixinhas das colunas (lembradas neste navegador) e o "Filtrar"
           de 11 delas, com o quadro logo abaixo. Filtro ligado: botão cheio na cor do tema.
           M-470: arrastar a linha muda a ordem das colunas; "Ordem original" volta a de fábrica. -->
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="layoutLigado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"
            data-acao="layout"
            :title="layoutLigado ? 'Escolher as colunas e filtrar as linhas (há filtro ligado)' : 'Escolher as colunas e filtrar as linhas'"
          >
            Layout
            <ChevronDown class="ml-1 h-3 w-3" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-layout
            class="z-[70] w-64 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
            style="max-height: min(max(160px, calc(100vh - 290px)), var(--reka-popover-content-available-height))"
          >
            <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
              <button type="button" class="text-primary hover:underline" data-acao="layout-marcar-todas" @click="marcarColunas(true)">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-limpar" @click="marcarColunas(false)">Limpar</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-ordem-original" @click="ordemOriginal()">Ordem original</button>
            </div>
            <!-- M-470: a lista na ordem da tabela; arrastar a linha (pela alça ou pelo nome) muda a
                 ordem. A caixa aberta do Filtrar anda junto com a linha (o mesmo bloco). -->
            <div class="border-t pt-1">
              <div
                v-for="c in colunasOrdenadas"
                :key="c.chave"
                :class="classeDaColuna(c.chave)"
                :style="estiloDaColuna(c.chave)"
                :data-ordem-item="c.chave"
              >
                <div class="ordem-linha flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" :data-layout-item="c.chave" @pointerdown="pegarColuna(c.chave, $event)">
                  <span class="ordem-alca" :title="dicaDaAlca" aria-hidden="true"></span>
                  <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                    <input
                      type="checkbox"
                      class="size-4 shrink-0 accent-primary"
                      :checked="!colunasOcultas.includes(c.chave)"
                      @change="mostrarColuna(c.chave, ($event.target as HTMLInputElement).checked)"
                    />
                    <span class="truncate">{{ c.rotulo }}</span>
                  </label>
                  <button
                    v-if="c.filtro"
                    type="button"
                    class="ml-auto shrink-0 text-[11px] text-primary hover:underline"
                    :class="filtroLigado(c) ? 'font-bold' : 'font-medium'"
                    :aria-expanded="c.chave in quadros"
                    :aria-label="`${filtroLigado(c) ? 'Filtro ligado' : 'Filtrar'}: ${c.rotulo}`"
                    @click="alternarQuadro(c.chave)"
                  >
                    {{ filtroLigado(c) ? 'Filtro ligado' : 'Filtrar' }}
                  </button>
                </div>
                <div
                  v-if="c.filtro && c.chave in quadros"
                  class="mx-1 mb-1 rounded border-[0.75px] bg-gray-50 px-1.5 py-1 text-xs"
                  :data-quadro="c.chave"
                >
                  <template v-if="c.filtro === 'caixas'">
                    <input
                      v-if="temBusca(c.chave)"
                      v-model="quadros[c.chave]"
                      type="text"
                      autocomplete="off"
                      placeholder="Buscar..."
                      :aria-label="`Buscar em ${c.rotulo}`"
                      class="h-6 w-full rounded border bg-background px-1.5 text-xs"
                    />
                    <div class="flex h-6 items-center gap-2">
                      <button type="button" class="text-primary hover:underline" @click="marcarValores(c.chave, true)">Marcar todas</button>
                      <span class="text-muted-foreground">·</span>
                      <button type="button" class="text-primary hover:underline" @click="marcarValores(c.chave, false)">Limpar</button>
                    </div>
                    <div class="max-h-[132px] overflow-y-auto">
                      <label
                        v-for="o in opcoes[c.chave]"
                        v-show="!nomeEscondido(o, quadros[c.chave] ?? '')"
                        :key="o.valor"
                        class="flex h-6 cursor-pointer items-center gap-2"
                        :title="o.rotulo"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="!filtros[c.chave]!.desmarcadas.includes(o.valor)"
                          @change="marcarValor(c.chave, o.valor, ($event.target as HTMLInputElement).checked)"
                        />
                        <span class="truncate">{{ o.rotulo }}</span>
                      </label>
                    </div>
                  </template>
                  <template v-else>
                    <label
                      v-for="[campo, nome] in (c.filtro === 'data' ? PERIODO : COMPARACOES)"
                      :key="campo"
                      class="flex h-7 items-center justify-between gap-2"
                    >
                      {{ nome }}
                      <input
                        v-model="filtros[c.chave]![campo]"
                        :type="c.filtro === 'data' ? 'date' : 'text'"
                        :inputmode="c.filtro === 'data' ? undefined : 'decimal'"
                        :max="c.filtro === 'data' ? '9999-12-31' : undefined"
                        autocomplete="off"
                        :disabled="filtros[c.chave]!.vazio"
                        class="h-6 rounded border bg-background px-1.5 text-xs disabled:opacity-50"
                        :class="c.filtro === 'data' ? 'w-[10.4em]' : 'w-[124px]'"
                      />
                    </label>
                    <label class="flex h-6 cursor-pointer items-center gap-2">
                      <input v-model="filtros[c.chave]!.vazio" type="checkbox" class="size-4 shrink-0 accent-primary" />
                      Sem preenchimento
                    </label>
                  </template>
                </div>
              </div>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <button type="button" class="btn btn-sm btn-primary h-7 gap-1.5 py-0" :disabled="loading" data-acao="atualizar" @click="atualizar">
        <RefreshCw class="size-3.5" :class="{ 'animate-spin': loading }" />
        Atualizar
      </button>
      <button v-if="canEdit" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="addRow">
        <Plus class="size-4 mr-1" /> Incluir
      </button>
      <!-- M-806 (foto 1 da Prévia 147): o % do imposto de todas as cotas, num quadro com borda da altura
           dos botões (28px): "Imposto" e "%" em 12px, a caixinha de 36×20px com o número em 14px.
           Quem edita as células muda o número; os outros só veem. -->
      <label
        class="flex h-7 shrink-0 items-center gap-1 rounded-md border border-input bg-background px-2"
        data-imposto
        :title="canEdit ? 'O % do imposto de todas as cotas com lance. Enter ou sair do campo grava.' : 'O % do imposto de todas as cotas com lance'"
      >
        <span class="text-xs">Imposto</span>
        <!-- min-h-0: abaixo de 1024px o tema põe 40px em todo campo (globals.css) e este vazaria
             da caixa de 28px; a letra lá continua 16px (sem o zoom do Safari). -->
        <input
          v-model="textoImposto"
          type="text"
          inputmode="decimal"
          autocomplete="off"
          aria-label="% do imposto"
          class="h-5 min-h-0 w-9 rounded border border-input bg-background px-0.5 text-center text-sm read-only:border-transparent"
          :readonly="!canEdit || percentual == null"
          data-imposto-campo
          @focus="editandoImposto = canEdit && percentual != null"
          @blur="gravarImposto"
          @keydown.enter.prevent="soltarImposto($event, false)"
          @keydown.esc.prevent="soltarImposto($event, true)"
        />
        <span class="text-xs">%</span>
      </label>
      <SelecaoLoteBarra :selecao="selecao">
        <!-- Na janela, depois da lista: o aviso novo (M-576), em destaque. -->
        <template #janela="{ itens }">
          <p
            class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs font-medium text-destructive"
            data-aviso="apaga-de-vez"
          >{{ avisoExclusao(itens.length) }}</p>
        </template>
      </SelecaoLoteBarra>
    </div>

    <div v-if="errorText" class="mt-2 text-sm text-destructive">erro: {{ errorText }}</div>
    <!-- M-576: o fim da lixeira — "3 excluídas" ou "2 excluídas; 1 recusada:" com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" class="mt-2" />

    <!-- M-239/M-402: tabela no padrão do tema (.tabela-padrao), UMA moldura (a de fora). No computador
         ela rola por dentro, com o cabeçalho preso; as larguras são mínimas e a sobra se reparte.
         M-805: a altura desconta também o título "Contas", a fileira de abas e a altura de verdade da
         barra (28px numa linha; mais, quando ela quebra): sem rolagem dupla. -->
    <div class="mt-[13px] overflow-auto rounded border-[0.75px] scroll-pt-10 lg:max-h-[max(240px,calc(100vh-218px-var(--barra-consorcio,28px)))]" :style="{ '--barra-consorcio': `${alturaBarra}px` }" data-moldura @scroll.passive="fecharAoRolar" @mousedown="ignorarSegundoClique">
      <table class="tabela-padrao w-full border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <!-- M-576: a caixinha de seleção na 1ª coluna (32px, cabeçalho vazio; fora do Layout). -->
            <th class="h-[34px] w-8 min-w-8 px-2 py-0" aria-label="Seleção" data-coluna="selecao"></th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] px-1.5 py-[5px]"
              :class="c.chave === 'obs' ? 'text-left' : 'text-center'"
              :style="{ width: `${c.largura}px`, minWidth: `${c.largura}px` }"
              :title="c.dica"
              :data-coluna="c.chave"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!linhasVisiveis.length">
            <td :colspan="colunasVisiveis.length + 1" class="py-6 text-center text-muted-foreground">
              {{ loading ? 'Carregando...' : 'Nenhuma linha' }}
            </td>
          </tr>
          <tr v-for="row in linhasVisiveis" :key="row.id">
            <!-- M-576: a caixinha só marca (o clique nela não chega à célula: não edita nem grava). -->
            <td class="h-[34px] px-2 py-0 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="row" />
            </td>
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="relative h-[34px] px-1.5 py-0"
              :class="[c.chave === 'obs' ? 'text-left' : 'text-center', c.corta ? 'max-w-0' : 'whitespace-nowrap']"
              :title="dicaDaCelula(row, c)"
              :data-celula="c.chave"
            >
              <!-- O Banco sendo gravado fica mais claro. -->
              <span
                class="block truncate"
                :class="{ 'opacity-50': c.tipo === 'banco' && bancosGravando.has(row.id) }"
              >{{ textoDaCelula(row, c) }}</span>
              <!-- O campo está sempre aqui, por cima do texto; só aparece no foco (.cell-input). -->
              <template v-if="canEdit && c.tipo">
                <!-- v-model (instead of :value+@change) so SSR renders
                     <option selected> correctly. The previous :value
                     binding only set the DOM property after hydration,
                     making the dropdown appear empty until the user
                     interacted with it. -->
                <select
                  v-if="c.tipo === 'lista'"
                  v-model="row.alienacao"
                  class="cell-input"
                  :aria-label="c.rotulo"
                  @change="persist(row, 'alienacao')"
                >
                  <option v-for="o in ALIENACAO_OPTIONS" :key="o" :value="o">{{ o || VAZIO }}</option>
                </select>
                <PopoverRoot v-else-if="c.tipo === 'banco'" :open="menuBanco?.linha === row.id" @update:open="abrirBanco(row, $event)">
                  <!-- O 2º clique do duplo não vale: fechava o menu, ou abria o de outra cota. -->
                  <PopoverTrigger
                    class="absolute inset-0 size-full"
                    :aria-label="c.rotulo"
                    data-acao="banco"
                    @click.capture="$event.detail > 1 && $event.stopPropagation()"
                  />
                  <PopoverPortal>
                    <!-- Até meia janela: assim sempre cabe inteiro acima ou abaixo da célula. -->
                    <PopoverContent
                      side="bottom"
                      align="start"
                      :side-offset="4"
                      :collision-padding="8"
                      data-menu-banco
                      class="z-[70] max-h-[min(288px,calc(50dvh-29px))] w-64 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 text-xs shadow-lg"
                      @open-auto-focus="focarMenuBanco"
                    >
                      <label
                        v-for="o in menuBanco?.opcoes"
                        :key="o.id ?? ''"
                        class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                        :title="o.rotulo"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="o.id === row.banco_id"
                          @change="escolherBanco(row, o.id)"
                        />
                        <span class="truncate">{{ o.rotulo }}</span>
                      </label>
                      <p v-if="menuBanco?.aviso" class="break-words px-1 py-1 text-muted-foreground">{{ menuBanco.aviso }}</p>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
                <input
                  v-else
                  class="cell-input"
                  :type="c.tipo === 'numero' ? 'number' : c.tipo === 'data' ? 'date' : 'text'"
                  :inputmode="c.tipo === 'reais' ? 'decimal' : undefined"
                  :max="c.tipo === 'data' ? '9999-12-31' : undefined"
                  autocomplete="off"
                  :aria-label="c.rotulo"
                  :value="digitandoEm(row, c)?.texto ?? textoParaDigitar(row, c)"
                  @input="aoDigitar(row, c, $event)"
                  @blur="aoSair(row, c, $event)"
                  @wheel.passive="soltarNaRodinha(c, $event)"
                />
              </template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
/* M-403 (03/12/2026): fora do foco a célula é só texto; o campo fica por cima dela, invisível
   (clicar na célula e Tab caem nele), e no foco vira a caixinha. */
.cell-input {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  padding: 0 4px;
  opacity: 0;
  font-size: 12px;
  text-align: inherit;
  appearance: none;
  -moz-appearance: textfield;
  cursor: text;
}
.cell-input:focus {
  z-index: 1;
  inset: 4.5px 2px;
  width: calc(100% - 4px);
  height: 24px;
  border: 0.75px solid hsl(var(--ring));
  border-radius: 4px;
  outline: none;
  background: #fff;
  opacity: 1;
}
/* A data inteira e o calendário não cabem na coluna: a caixinha passa um pouco para os lados. */
.cell-input[type='date']:focus {
  inset: 4.5px auto auto 50%;
  width: 9.4em;
  max-width: none;
  transform: translateX(-50%);
}
.cell-input::-webkit-inner-spin-button,
.cell-input::-webkit-outer-spin-button {
  -webkit-appearance: none;
  margin: 0;
}
</style>
