<script setup lang="ts">
// Suprimentos — certificações (Anatel/Inmetro/Anvisa). Auto-save inline, mesmo
// padrão da página Consórcio. (Até a M-610 a linha ficava âmbar faltando < 30
// dias para a Validade e vermelha depois de vencida; saiu.)
// Desde 05/11/2026 é componente: aba "Certificações" da Importação (no
// lugar da antiga aba Kit) e a rota antiga /financeiro/suprimentos, que
// saiu do menu.
// `embutido` tira o recuo da página quando vem dentro da Importação.
// M-67 (25/11/2026): barra com Layout ▾ (mostra/esconde Modelo, Número, Valor
// e Situação oficial) e Excel (.xlsx), no lugar do "Baixar tabela em PDF".
// M-66 (26/11/2026): topo limpo, no padrão da Tabela de Preços. Saíram a
// contagem de itens, a legenda de cores, os blocos Anatel/Inmetro, a frase de
// edição e os botões Recarregar / Atualizar agora / Atualizar Inmetro: tudo
// virou o botão azul "Atualizar ▾" com as caixas Anatel e Inmetro. A Anvisa
// fica fora do menu: não existe consulta de Anvisa no sistema.
// M-68 (26/11/2026): sai a coluna Início (o dado continua guardado); Fim virou
// Validade; o Certificado mostra só o nome, centralizado, e abre caixas
// Inmetro / Anatel / Anvisa / Isento (Anvisa é nova e só manual); a Situação
// oficial mostra só órgão + situação e abre a janela dos dados da fonte (o
// "Ver" saiu); os avisos por linha viraram selos laranja curtos.
// M-69 (26/11/2026): coluna SKU entre Produto e Modelo. É a ligação do
// certificado com os produtos (Tabela de Preços e Produtos 2): vários SKUs por
// certificação, sem a tag ("dg019" vale para dg019.ra, dg019.sp…). Salva ao
// sair do campo; SKU que já está em outra certificação não grava e avisa onde
// está; SKU que não existe em produto nenhum grava e avisa.
// M-144 (28/11/2026): saem da tela e do Excel a coluna SKU, a Garantia (meses)
// e a frase laranja de falha da consulta automática. O vínculo continua
// guardado (financeiro_suprimento_skus) e valendo; desde a M-142 ele é
// escolhido no cadastro do produto (Produtos 2 › Certificado). A tela ainda
// recebe os códigos (row.skus), só para o aviso da lixeira, e não manda `skus`
// em chamada nenhuma: gravar outro campo nunca mexe nos códigos ligados. A
// garantia continua guardada e a regra que a passa aos produtos não muda. A
// tabela (não os cartões) ganhou as letras da Tabela de Preços.
// M-207 (01/12/2026): a tabela ficou no visual da sub-aba Tabela de Preços (sem
// linhas verticais, cabeçalho branco, tudo centralizado menos Produto) e as
// células viraram texto simples; clicar abre o campo, que grava ao dar Enter ou
// sair (Esc desiste) e só quando o valor mudou. O que é gravado não mudou.
// M-412 (03/12/2026): dentro da Importação (`embutido`), sem o título, a barra toda
// da esquerda e a tabela rolando por dentro. Em Suprimentos, tudo como era.
// M-475 (04/12/2026): a ordem das 4 colunas do Layout muda arrastando a linha no
// menu, com a peça comum (composables/useOrdemColunas.ts). As outras ficam paradas.
// M-610 (07/12/2026): só os nomes mudam (tabela, cartão, Layout e Excel):
// "Certificado" → "Certificadora", "Situação oficial" → "Status" e "PDF do
// certificado" → "Certificado"; as chaves guardadas continuam. O Status diz só
// Ativo / Inativo (em branco sem situação), em texto preto. Saem as cores da
// linha pela Validade (decisão do dono). O PDF virou o selo de Importação › Lotes:
// "+ PDF" escolhe o arquivo; "PDF" abre Baixar / Substituir (quem só vê baixa).
// M-611 (07/12/2026): o Layout ▾ ficou igual ao de Importação › Produtos: as 9
// colunas na ordem da tabela, "Marcar todas · Limpar · Ordem original" no alto e
// "Filtrar" em cada linha (as caixas são o ImportacaoCaixas e as regras, as de
// lib/importacaoFiltros.ts). Com filtro ligado, o botão Layout fica cheio na cor
// do tema; tabela, cartões e Excel mostram só as linhas que passam. Colunas
// escondidas e filtros ficam guardados no navegador.
// M-612 (07/12/2026, pedido do dono; regra 18): incluir e excluir como Estoque ›
// Produtos, com a peça comum da M-550 (composables/useSelecaoLote.ts,
// components/SelecaoLote*.vue). Saiu a última coluna (a lixeira das linhas manuais e o
// "—" das ligadas à Anatel/Inmetro) e o confirm() do navegador; a caixinha fica na 1ª
// coluna (cabeçalho vazio) e no canto do cartão do celular (o clique nela só marca, não
// edita). Na barra: Layout | Excel | Atualizar | + Incluir (branco, a mesma linha em
// branco do antigo "+ Nova certificação", que saiu) e, à direita, Selecionar todos |
// lixeira | "28 certificações · 0 selecionadas" × (as linhas que passam no filtro do
// Layout). A lixeira abre "Excluir selecionadas": cada uma como "Produto (Modelo)", "ligada
// a N produtos" (os códigos dela, como o aviso de antes) e "será recusada" nas ligadas à
// Anatel/Inmetro, e o aviso de que a exclusão é definitiva nos 3 departamentos. A rota é
// POST /api/financeiro/suprimentos/excluir-varios: cada marcada pela exclusão do DELETE
// de hoje (a ligada volta recusada com a frase e segue marcada). Filtro do Layout, troca
// de departamento (Celular/Eletro/Mala) e Atualizar limpam a seleção; nunca vai ao
// servidor linha escondida. Permissões de hoje: + Incluir com "editar"; caixinhas,
// Selecionar todos e lixeira com "excluir" (sem ela, desligados).
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ChevronDown, Download, ExternalLink, Loader2, Paperclip, Plus, RefreshCw, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { createCertificacoesAutosave } from '~/utils/certificacoesAutosave'
import { gerarXlsx, TIPO_XLSX, type CelulaPlanilha } from '~/lib/planilhaXlsx'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { caixasLigado, chaveNome, COMPARACOES, EM_BRANCO, numeroLigado, opcoesDeNomes, passaCaixas, passaNumero, ROTULO_EM_BRANCO, type Comparacao, type FiltroNumero, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { numeroLote, rotaDeLote, useSelecaoLote, type ContextoLote, type DetalhesLote, type RespostaLote } from '~/composables/useSelecaoLote'

// `departamento` (M-612): o Celular/Eletro/Mala aberto na Importação (a lista é a mesma
// nos 3); trocar limpa a seleção. Em Suprimentos não vem.
const props = defineProps<{ embutido?: boolean; departamento?: string }>()

const { api, url } = useApi()
const auth = useAuthStore()
const canEdit = computed(() => {
  if (auth.isAdmin) return true
  const p = auth.user?.permissions?.financeiro_suprimentos
  return Boolean(p?.edit)
})
const canDelete = computed(() => {
  if (auth.isAdmin) return true
  return Boolean(auth.user?.permissions?.financeiro_suprimentos?.delete)
})

type AnatelRecord = {
  numero: string
  cnpj: string
  nome_empresa: string
  produto: string | null
  modelos: string[]
  nomes_comerciais: string[]
  tipos_produto: string[]
  fabricantes: string[]
  certificados: string[]
  inicio: string | null
  fim: string | null
  situacao_certificado: string | null
  situacao_requerimento: string | null
  alertas: string[]
}
type InmetroRecord = {
  chave: string
  cnpj: string
  nome_empresa: string
  certificador: string | null
  numero: string
  modelo: string
  marca: string | null
  descricao: string | null
  produto: string | null
  inicio: string | null
  fim: string | null
  situacao_certificado: string | null
  alertas: string[]
  campos_confirmados: string[]
}
type AnatelStatus = {
  cnpj: string
  nome_empresa: string
  automatico: boolean
  periodicidade: string
  ultimo_sucesso_em: string | null
  ultima_tentativa_em: string | null
  proxima_tentativa_em: string | null
  erro: string | null
  source_updated_at: string | null
  fonte_url: string
}
type SyncResult = {
  status: 'ok' | 'busy' | 'error'
  criados: number
  atualizados: number
  nao_localizados: number
  conflitos: number
  erro?: string | null
}
type Row = {
  id: string
  produto: string | null
  modelo: string | null
  nome_comercial: string | null
  certificado: string | null
  numero: string | null
  valor: number | string | null
  inicio: string | null  // YYYY-MM-DD
  fim: string | null
  tem_pdf: boolean
  pdf_nome: string | null
  campos_manuais: string[] | null
  anatel_numero: string | null
  anatel_dados: AnatelRecord | null
  anatel_consultado_em: string | null
  anatel_encontrado: boolean | null
  inmetro_chave: string | null
  inmetro_dados: InmetroRecord | null
  inmetro_consultado_em: string | null
  inmetro_encontrado: boolean | null
  // Garantia (meses) do certificado (06/11/2026): vale para todos os produtos
  // dele na Tabela de Preços. null = não define; 0 = sem garantia. Desde a
  // M-144 fora da tela (o dado e a regra continuam no servidor).
  garantia_meses: number | null
  // Os códigos ligados, sem a tag, em ordem ("dg017", "dg018"). Desde a M-144
  // só para o aviso da lixeira ("ligada a N produtos"; desde a M-612, na janela
  // "Excluir selecionadas"); nunca volta ao servidor.
  skus?: string[]
}

const rows = ref<Row[]>([])
const mobileTableMode = ref(false)
const loading = ref(false)
const errorText = ref<string | null>(null)
const exporting = ref(false)
const adding = ref(false)
const synchronizing = ref(false)
const anatelStatus = ref<AnatelStatus | null>(null)
const syncMessage = ref<string | null>(null)
const synchronizingInmetro = ref(false)
const inmetroStatus = ref<AnatelStatus | null>(null)
const inmetroSyncMessage = ref<string | null>(null)
const inmetroSyncError = ref<string | null>(null)
const selectedRow = ref<Row | null>(null)
const detailsDialog = ref<HTMLDialogElement | null>(null)
const rowBusy = reactive<Record<string, boolean>>({})
const busy = computed(() => loading.value || exporting.value || adding.value || synchronizing.value || synchronizingInmetro.value)
// PDF anexando/baixando ou linha excluindo: aí os botões da barra travam.
// (M-144: com a coluna SKU saiu a espera do SKU gravando; só sobra isto.)
const linhaOcupada = computed(() => Object.values(rowBusy).some(Boolean))
const canAttach = computed(() => auth.isAdmin || Boolean(auth.user?.permissions?.financeiro_suprimentos?.edit))
const autosave = createCertificacoesAutosave(
  (id, patch) => api(`/api/financeiro/suprimentos/${id}`, { method: 'PATCH', body: patch }),
  () => { errorText.value = 'Não foi possível salvar as alterações. Tente novamente antes de atualizar ou baixar o Excel.' },
)
onBeforeUnmount(() => { void autosave.flush().catch(() => {}) })

// Layout ▾ (M-67): caixas para mostrar ou esconder colunas da tabela, como o
// Layout da Tabela de Preços (marcada = aparece; tudo marcado no começo;
// lembrado neste navegador). Até a M-611, Produto, Nome comercial, Certificadora,
// Validade e Certificado (o PDF) ficavam sempre à mostra (M-144: SKU e Garantia saíram).
// O menu mostra só a caixa e o nome. O Excel leva só as colunas à mostra.
// M-206: "Modelo" passa a se chamar "Modelo do certificado" (tabela, Layout,
// Excel e cartão do celular); a chave continua 'modelo' (a escolha guardada vale).
// M-610: "Situação" passa a se chamar "Status"; a chave continua 'situacao'.
// M-611: o menu tem as 9 colunas, na ordem da tabela; todas escondem, menos o
// Produto (caixinha sempre marcada). O PDF (título "Certificado") tem a chave
// 'pdf'. As chaves de antes continuam (o que cada um escondeu vale).
const COLUNAS_LAYOUT = [
  { chave: 'produto', rotulo: 'Produto' },
  { chave: 'modelo', rotulo: 'Modelo do certificado' },
  { chave: 'nome_comercial', rotulo: 'Nome comercial' },
  { chave: 'certificado', rotulo: 'Certificadora' },
  { chave: 'numero', rotulo: 'Número' },
  { chave: 'valor', rotulo: 'Valor' },
  { chave: 'fim', rotulo: 'Validade' },
  { chave: 'situacao', rotulo: 'Status' },
  { chave: 'pdf', rotulo: 'Certificado' },
]
// A coluna que não esconde.
const COLUNA_FIXA = 'produto'
const CHAVE_COLUNAS_OCULTAS = 'certificacoes.colunasOcultas'
// Guarda as DESMARCADAS: vazio = tudo à mostra.
const colunasOcultas = ref<string[]>([])

function mostraColuna(chave: string): boolean {
  return chave === COLUNA_FIXA || !colunasOcultas.value.includes(chave)
}

function alternarColuna(chave: string) {
  if (chave === COLUNA_FIXA) return
  colunasOcultas.value = mostraColuna(chave)
    ? [...colunasOcultas.value, chave]
    : colunasOcultas.value.filter((c) => c !== chave)
}

// "Marcar todas · Limpar" do alto do menu: só as caixinhas das colunas (o Produto fica).
function marcarColunasLayout(sim: boolean) {
  colunasOcultas.value = sim ? [] : COLUNAS_LAYOUT.map((c) => c.chave).filter((c) => c !== COLUNA_FIXA)
}

// O que veio do navegador ("modelo,valor"): só as chaves que existem (o Produto não).
function lerColunasOcultas(texto: string | null): string[] {
  const validas = new Set(COLUNAS_LAYOUT.map((c) => c.chave).filter((c) => c !== COLUNA_FIXA))
  return [...new Set((texto || '').split(',').map((s) => s.trim()).filter((s) => validas.has(s)))]
}

// M-475: as colunas entre o Produto (sempre a 1ª) e o PDF do certificado, na ordem
// de fábrica (a do "Ordem original"). Até a M-611, Nome comercial, Certificado e
// Validade não estavam no menu (ficavam paradas, mas na lista).
// M-610: os títulos "Certificadora" (chave 'certificado') e "Status" (chave 'situacao').
// M-611: as 7 estão no menu e todas arrastam.
const COLUNAS_MEIO = [
  { chave: 'modelo', rotulo: 'Modelo do certificado', largura: 'min-w-[110px]' },
  { chave: 'nome_comercial', rotulo: 'Nome comercial', largura: 'min-w-[160px]' },
  { chave: 'certificado', rotulo: 'Certificadora' },
  { chave: 'numero', rotulo: 'Número', largura: 'min-w-[140px]' },
  { chave: 'valor', rotulo: 'Valor', largura: 'min-w-[92px]' },
  { chave: 'fim', rotulo: 'Validade' },
  { chave: 'situacao', rotulo: 'Status' },
]
// A ordem (das marcadas ou não) fica neste navegador, uma chave só para as 2 rotas
// e os 3 departamentos. As caixinhas não mexem nela.
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(COLUNAS_MEIO, { chave: 'certificacoes.colunasOrdem' })
// O menu (M-611): as 9 na ordem da tabela. Produto (a 1ª) e Certificado (o PDF, a
// última) ficam paradas, como na tabela; as 7 do meio arrastam.
const ehMovel = (chave: string) => COLUNAS_MEIO.some((c) => c.chave === chave)
const itensLayout = computed(() => [
  ...COLUNAS_LAYOUT.filter((c) => c.chave === COLUNA_FIXA),
  ...colunasOrdenadas.value.flatMap((c) => COLUNAS_LAYOUT.filter((l) => l.chave === c.chave)),
  ...COLUNAS_LAYOUT.filter((c) => c.chave === 'pdf'),
])
// Cabeçalho e células saem daqui.
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => mostraColuna(c.chave)))

// Colunas da tabela (o colspan da linha "Nenhuma certificação"): a caixinha de
// seleção (M-612, no lugar da última coluna, a da lixeira), o Produto, as do meio à
// mostra e o PDF (se à mostra).
const totalColunas = computed(() =>
  1 + 1 + colunasVisiveis.value.length + (mostraColuna('pdf') ? 1 : 0))

// ── Filtros do Layout ▾ (M-611) ─────────────────────────────────────────
// O "Filtrar" de cada coluna, com as regras de Importação › Produtos
// (lib/importacaoFiltros.ts): as caixas guardam as DESMARCADAS (tudo marcado =
// sem filtro; nada marcado = nenhuma linha; nome novo entra marcado). Produto,
// Modelo do certificado, Nome comercial e Número: os nomes da lista em A–Z, com
// a busca; Certificadora, Status e Certificado (o PDF): caixas fixas; Validade:
// as 4 faixas na ordem do tempo; Valor: Igual a / Maior que / Menor que (linha
// sem valor não passa). Filtros juntos (e), mesmo com a coluna escondida.
const FILTROS_CAIXAS: readonly string[] = ['produto', 'modelo', 'nome_comercial', 'certificado', 'numero', 'fim', 'situacao', 'pdf']
const FILTROS_NOMES: readonly string[] = ['produto', 'modelo', 'nome_comercial', 'numero']
const PLACEHOLDER_FILTRO: Record<string, string> = {
  produto: 'Buscar produto…',
  modelo: 'Buscar modelo…',
  nome_comercial: 'Buscar nome…',
  numero: 'Buscar número…',
}
const OPCOES_VALIDADE: OpcaoFiltro[] = [
  { valor: 'vencida', rotulo: 'Vencida' },
  { valor: 'vence_30', rotulo: 'Vence em até 30 dias' },
  { valor: 'em_dia', rotulo: 'Em dia (mais de 30 dias)' },
  { valor: 'sem_data', rotulo: 'Sem data' },
]
const OPCOES_STATUS: OpcaoFiltro[] = [
  { valor: 'ativo', rotulo: 'Ativo' },
  { valor: 'inativo', rotulo: 'Inativo' },
  { valor: EM_BRANCO, rotulo: ROTULO_EM_BRANCO },
]
const OPCOES_PDF: OpcaoFiltro[] = [
  { valor: 'com', rotulo: 'Com PDF' },
  { valor: 'sem', rotulo: 'Sem PDF' },
]
const CHAVE_FILTROS = 'certificacoes.filtros'
const filtroValorVazio = (): FiltroNumero => ({ op: 'eq', texto: '' })
const filtrosCaixas = ref<Record<string, string[]>>({})
const filtroValor = ref<FiltroNumero>(filtroValorVazio())
// Vários "Filtrar" podem ficar abertos ao mesmo tempo (isto não fica guardado).
const filtrosAbertos = ref<string[]>([])

// Certificadora: Anatel, Anvisa e Inmetro (e um valor antigo que esteja na
// lista, como 'isento') em A–Z e "(em branco)" no fim.
function opcoesCertificadora(): OpcaoFiltro[] {
  const nomes = new Map<string, string>(CERT_OPTIONS.map((o) => [o.valor, o.rotulo] as [string, string]))
  for (const r of rows.value) {
    const v = valorCertificado(r)
    if (v && !nomes.has(v)) nomes.set(v, rotuloCertificado(v))
  }
  const az = [...nomes].map(([valor, rotulo]) => ({ valor, rotulo })).sort((a, b) => a.rotulo.localeCompare(b.rotulo, 'pt-BR'))
  return [...az, { valor: EM_BRANCO, rotulo: ROTULO_EM_BRANCO }]
}
// As caixas de cada filtro (os nomes vêm de todas as linhas, não só das à vista).
const opcoesFiltro = computed<Record<string, OpcaoFiltro[]>>(() => ({
  produto: opcoesDeNomes(rows.value.map((r) => r.produto)),
  modelo: opcoesDeNomes(rows.value.map((r) => r.modelo)),
  nome_comercial: opcoesDeNomes(rows.value.map((r) => r.nome_comercial)),
  numero: opcoesDeNomes(rows.value.map((r) => r.numero)),
  certificado: opcoesCertificadora(),
  fim: OPCOES_VALIDADE,
  situacao: OPCOES_STATUS,
  pdf: OPCOES_PDF,
}))
function opcoesDoFiltro(f: string): OpcaoFiltro[] {
  return opcoesFiltro.value[f] || []
}
function desmarcadasDe(f: string): string[] {
  return filtrosCaixas.value[f] || []
}
function definirDesmarcadas(f: string, valores: string[]) {
  filtrosCaixas.value = { ...filtrosCaixas.value, [f]: valores }
}
function placeholderDe(f: string): string | undefined {
  return FILTROS_NOMES.includes(f) ? PLACEHOLDER_FILTRO[f] : undefined
}
function filtroLigado(f: string): boolean {
  if (f === 'valor') return numeroLigado(filtroValor.value)
  return caixasLigado(desmarcadasDe(f), opcoesDoFiltro(f))
}
// Botão Layout cheio na cor do tema: algum filtro ligado.
const layoutLigado = computed(() => COLUNAS_LAYOUT.some((c) => filtroLigado(c.chave)))
function filtroAberto(f: string): boolean {
  return filtrosAbertos.value.includes(f)
}
function alternarFiltroAberto(f: string) {
  filtrosAbertos.value = filtroAberto(f) ? filtrosAbertos.value.filter((x) => x !== f) : [...filtrosAbertos.value, f]
}
function definirComparacao(op: Comparacao) {
  filtroValor.value = { ...filtroValor.value, op }
}
function definirValor(texto: string) {
  filtroValor.value = { ...filtroValor.value, texto }
}

// Validade: a faixa da data (aaaa-mm-dd) contada a partir de hoje. Vencida =
// antes de hoje; o próprio dia ainda vale (Vence em até 30 dias).
function chaveValidade(fim: string | null | undefined, hoje: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(fim ?? '').trim().slice(0, 10))
  const h = /^(\d{4})-(\d{2})-(\d{2})$/.exec(hoje)
  if (!m || !h) return 'sem_data'
  const dias = Math.round((Date.UTC(+m[1], +m[2] - 1, +m[3]) - Date.UTC(+h[1], +h[2] - 1, +h[3])) / 86_400_000)
  if (!Number.isFinite(dias)) return 'sem_data'
  return dias < 0 ? 'vencida' : dias <= 30 ? 'vence_30' : 'em_dia'
}
// Em que caixa a linha cai em cada filtro.
function chaveDaLinha(row: Row, f: string, hoje: string): string {
  if (f === 'certificado') return valorCertificado(row)
  if (f === 'situacao') return statusCertificacao(row).toLowerCase()
  if (f === 'pdf') return row.tem_pdf ? 'com' : 'sem'
  if (f === 'fim') return chaveValidade(row.fim, hoje)
  return chaveNome(row[f as 'produto' | 'modelo' | 'nome_comercial' | 'numero'])
}
function valorDaLinha(row: Row): number | null {
  if (row.valor == null || String(row.valor).trim() === '') return null
  const n = Number(row.valor)
  return Number.isFinite(n) ? n : null
}
// As linhas que passam: a tabela, os cartões do celular e o Excel saem daqui.
// O Valor compara em centavos, como a tela mostra.
const linhasFiltradas = computed(() => {
  const ligados = FILTROS_CAIXAS.filter((f) => filtroLigado(f))
  const valorLigado = numeroLigado(filtroValor.value)
  if (!ligados.length && !valorLigado) return rows.value
  const hoje = hojeIso()
  return rows.value.filter((row) =>
    ligados.every((f) => passaCaixas(chaveDaLinha(row, f, hoje), desmarcadasDe(f), opcoesDoFiltro(f)))
    && (!valorLigado || passaNumero(valorDaLinha(row), filtroValor.value, 2)))
})

// Os filtros guardados ({"caixas": {...}, "valor": {"op", "texto"}}): só o que
// existe; estragado ou de outro formato = sem filtro.
function lerFiltros(texto: string | null): { caixas: Record<string, string[]>; valor: FiltroNumero } {
  const lidos = { caixas: {} as Record<string, string[]>, valor: filtroValorVazio() }
  let dado: any
  try {
    dado = JSON.parse(texto || '')
  } catch {
    return lidos
  }
  if (!dado || typeof dado !== 'object') return lidos
  for (const f of FILTROS_CAIXAS) {
    const v = dado.caixas?.[f]
    if (Array.isArray(v)) lidos.caixas[f] = [...new Set(v.filter((s: unknown): s is string => typeof s === 'string'))]
  }
  const op = dado.valor?.op
  const t = dado.valor?.texto
  if ((op === 'eq' || op === 'gt' || op === 'lt') && typeof t === 'string') lidos.valor = { op, texto: t.slice(0, 12) }
  return lidos
}

// Lidas só depois de montar (no servidor não há localStorage).
function lerPreferencia(chave: string): string | null {
  try {
    return localStorage.getItem(chave)
  } catch {
    return null
  }
}
function gravarPreferencia(chave: string, valor: string) {
  try {
    localStorage.setItem(chave, valor)
  } catch {
    /* navegador sem armazenamento: vale só nesta visita */
  }
}
onMounted(() => {
  colunasOcultas.value = lerColunasOcultas(lerPreferencia(CHAVE_COLUNAS_OCULTAS))
  watch(colunasOcultas, (v) => gravarPreferencia(CHAVE_COLUNAS_OCULTAS, v.join(',')))
  // M-611: os filtros também ficam (uma chave só para as 2 rotas).
  const filtros = lerFiltros(lerPreferencia(CHAVE_FILTROS))
  filtrosCaixas.value = filtros.caixas
  filtroValor.value = filtros.valor
  watch([filtrosCaixas, filtroValor], ([caixas, valor]) =>
    gravarPreferencia(CHAVE_FILTROS, JSON.stringify({ caixas, valor })))
})

// Certificado (M-68): a célula mostra só o nome; clicar abre as caixas nesta
// ordem. Uma marcada por vez; desmarcar a marcada deixa vazio. Grava em
// minúsculas no mesmo campo (as consultas comparam 'anatel'/'inmetro').
// Anvisa é só manual: não existe consulta de Anvisa.
// M-603 (07/12/2026): sai o Isento. Produto isento não entra nesta tabela; quem
// não tem certificado desmarca o Certificado no cadastro do produto (Produtos 2).
const CERT_OPTIONS = [
  { valor: 'inmetro', rotulo: 'Inmetro' },
  { valor: 'anatel', rotulo: 'Anatel' },
  { valor: 'anvisa', rotulo: 'Anvisa' },
]
function valorCertificado(row: Row): string {
  return (row.certificado || '').trim().toLowerCase()
}
// O nome na tela: "Inmetro", "Anatel", "Anvisa"; vazio = ''. Valor antigo fora
// da lista (ex.: 'isento') aparece com a primeira letra maiúscula.
function rotuloCertificado(valor: string | null | undefined): string {
  const v = (valor || '').trim().toLowerCase()
  if (!v) return ''
  return CERT_OPTIONS.find((o) => o.valor === v)?.rotulo ?? v.charAt(0).toUpperCase() + v.slice(1)
}
// Id da linha com o menu do Certificado aberto (um por vez).
const menuCertificado = ref<string | null>(null)
function abrirMenuCertificado(row: Row, aberto: boolean) {
  if (aberto) menuCertificado.value = row.id
  else if (menuCertificado.value === row.id) menuCertificado.value = null
}
function escolherCertificado(row: Row, valor: string, marcado: boolean) {
  menuCertificado.value = null
  const atual = valorCertificado(row)
  // Desmarcar só vale para a caixa marcada (a do valor atual).
  const novo = marcado ? valor : atual === valor ? '' : atual
  if (atual === novo) return
  scheduleSave(row, 'certificado', novo)
}
const ANATEL_SOURCE_URL = 'https://www.anatel.gov.br/dadosabertos/paineis_de_dados/certificacao_de_produtos/produtos_certificados.zip'
const INMETRO_SOURCE_URL = 'http://www.inmetro.gov.br/prodcert/'
const OFFICIAL_FIELDS = new Set<keyof Row>(['modelo', 'nome_comercial', 'certificado', 'numero', 'inicio', 'fim'])
const INMETRO_IDENTITY_FIELDS = new Set<keyof Row>(['modelo', 'certificado', 'numero'])

// A situação da consulta automática (rota /status): a janela dos dados da
// fonte usa a empresa e o CNPJ dela. M-144: a frase laranja de falha saiu da
// tela, nas duas variações (a consulta falhou / não deu para ler a situação);
// sem resposta, fica a situação lida antes. O registro da falha no servidor
// (log, certificacoes_sync_state e /status) continua.
async function loadAnatelStatus() {
  try {
    anatelStatus.value = await api<AnatelStatus>('/api/financeiro/suprimentos/anatel/status')
  } catch {
    /* fica a situação lida antes */
  }
}

async function loadInmetroStatus() {
  try {
    inmetroStatus.value = await api<AnatelStatus>('/api/financeiro/suprimentos/inmetro/status')
  } catch {
    /* fica a situação lida antes */
  }
}

async function reloadData(source?: 'anatel' | 'inmetro') {
  const [result] = await Promise.allSettled([
    api<Row[]>('/api/financeiro/suprimentos'),
    ...(!source || source === 'anatel' ? [loadAnatelStatus()] : []),
    ...(!source || source === 'inmetro' ? [loadInmetroStatus()] : []),
  ])
  if (result.status === 'fulfilled') {
    rows.value = result.value
  } else {
    errorText.value = 'Não foi possível reler a lista de certificações. Os dados exibidos foram preservados. Tente novamente.'
  }
}

// `limparAviso = false` (M-66): o Atualizar ▾ relê a lista depois das
// consultas sem apagar o aviso de erro que uma consulta deixou.
async function load(limparAviso = true) {
  if (busy.value || linhaOcupada.value) return
  loading.value = true
  if (limparAviso) errorText.value = null
  try {
    await autosave.flush()
    await reloadData()
  } catch {
    errorText.value = 'Não foi possível salvar as alterações. Tente atualizar novamente.'
  } finally {
    loading.value = false
  }
}
await load()

function scheduleSave(row: Row, field: keyof Row, value: any) {
  if (!canEdit.value || busy.value || rowBusy[row.id]) return
  if (row[field] !== value) row.campos_manuais = [...new Set([...(row.campos_manuais || []), field])]
  ;(row as any)[field] = value
  autosave.schedule(row.id, field, value)
}

// ── Clique para editar (M-207, 01/12/2026) ─────────────────────────────
// A tabela mostra texto simples (sem caixinha). Clicar na célula abre o campo
// dela, já com o cursor (o mesmo comportamento da sub-aba Produtos da Tabela
// de Preços). Enter ou sair do campo grava; Esc desiste e volta o valor de
// antes. Só grava (e só marca campos_manuais) quando o valor mudou de verdade
// (10000 e 10000.00 são o mesmo valor). O Certificado segue no menu dele.
type CampoEditavel = 'produto' | 'modelo' | 'nome_comercial' | 'numero' | 'valor' | 'fim'
const editando = ref<{ id: string; campo: CampoEditavel } | null>(null)
const valorEditado = ref<string | number>('')
// O <input> aberto (para dar o foco e conferir data/número incompleto).
let campoEdicao: HTMLInputElement | null = null

function estaEditando(row: Row, campo: CampoEditavel): boolean {
  return editando.value?.id === row.id && editando.value?.campo === campo
}

function podeEditarLinha(row: Row): boolean {
  return canEdit.value && !busy.value && !rowBusy[row.id]
}

// Classe da célula: anel azul com o campo aberto; mãozinha para quem edita.
function classeCelula(row: Row, campo: CampoEditavel): string {
  if (estaEditando(row, campo)) return 'ring-2 ring-blue-500 ring-inset bg-background'
  return podeEditarLinha(row) ? 'cursor-pointer' : ''
}

// O campo abre com o valor guardado, sem a formatação (vazio abre vazio).
function abrirEdicao(row: Row, campo: CampoEditavel) {
  if (!podeEditarLinha(row) || estaEditando(row, campo)) return
  if (editando.value) gravarEdicao()
  editando.value = { id: row.id, campo }
  const atual = row[campo]
  valorEditado.value = atual == null ? '' : String(atual)
}

// Ref do <input> aberto: dá o foco e seleciona o texto uma vez, quando ele
// aparece (o Vue chama de novo a cada letra; aí não mexe).
function guardarCampo(el: unknown) {
  const campo = (el as HTMLInputElement | null) || null
  if (campo && campo !== campoEdicao) {
    campo.focus?.()
    try {
      campo.select?.()
    } catch {
      /* data: sem seleção de texto */
    }
  }
  campoEdicao = campo
}

function cancelarEdicao() {
  editando.value = null
  valorEditado.value = ''
}

// O que vai para o PATCH, igual a antes: Valor vazio = null, senão número;
// Validade vazia = null; texto como foi digitado.
function valorDoCampo(campo: CampoEditavel, texto: string): unknown {
  if (campo === 'valor') return texto.trim() === '' ? null : Number(texto)
  if (campo === 'fim') return texto || null
  return texto
}

function mesmoValor(campo: CampoEditavel, antes: unknown, depois: unknown): boolean {
  if (campo === 'valor') {
    const a = antes == null || antes === '' ? null : Number(antes)
    return a === depois
  }
  return (antes ?? '') === (depois ?? '')
}

function gravarEdicao() {
  const aberta = editando.value
  if (!aberta) return
  const texto = String(valorEditado.value ?? '')
  // Data incompleta (ou que não existe) e número inválido chegam como "":
  // não apaga o que está guardado.
  const invalido = Boolean(campoEdicao?.validity?.badInput)
  cancelarEdicao()
  const row = rows.value.find((r) => r.id === aberta.id)
  if (!row) return
  if (invalido) {
    errorText.value = aberta.campo === 'fim'
      ? 'Data incompleta ou inválida: a Validade não foi alterada.'
      : 'Número inválido: o Valor não foi alterado.'
    return
  }
  const novo = valorDoCampo(aberta.campo, texto)
  if (mesmoValor(aberta.campo, row[aberta.campo], novo)) return
  scheduleSave(row, aberta.campo, novo)
}

// Texto das células (M-207): vazio = "—"; Valor 10.000,00; Validade dd/mm/aaaa.
function vazio(valor: unknown): boolean {
  return valor == null || String(valor).trim() === ''
}

function textoCelula(valor: string | null | undefined): string {
  return vazio(valor) ? '—' : String(valor)
}

function formatValor(valor: number | string | null | undefined): string {
  if (vazio(valor)) return '—'
  const n = Number(valor)
  if (!Number.isFinite(n)) return String(valor)
  return n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

// Na tabela a Validade vazia é "—" (o formatDate dá "Não informada").
function formatValidade(valor: string | null | undefined): string {
  return vazio(valor) ? '—' : formatDate(valor)
}

// Devolve false quando não deu para salvar as edições pendentes (o Atualizar ▾
// para aí, para não reler a lista por cima delas). `recarregar = false`: quem
// chamou relê a lista inteira no fim (Atualizar ▾).
async function syncAnatel(recarregar = true): Promise<boolean> {
  if (!canAttach.value || busy.value || linhaOcupada.value) return false
  synchronizing.value = true
  errorText.value = null
  syncMessage.value = null
  try {
    try {
      await autosave.flush()
    } catch {
      errorText.value = 'As alterações não foram salvas. Tente atualizar novamente para preservar suas edições.'
      return false
    }
    const result = await api<SyncResult>('/api/financeiro/suprimentos/anatel/sincronizar', { method: 'POST' })
    if (result.status === 'ok') {
      syncMessage.value = `Consulta concluída: ${result.criados} novos registros e ${result.atualizados} atualizados.`
      if (result.nao_localizados) syncMessage.value += ` ${result.nao_localizados} não localizados na última consulta; dados anteriores preservados.`
      if (result.conflitos) syncMessage.value += ` ${result.conflitos} registros precisam de conferência antes do vínculo automático.`
      if (recarregar) await reloadData('anatel')
    } else if (result.status === 'busy') {
      syncMessage.value = 'Uma consulta à Anatel já está em andamento. Atualize em instantes para ver o resultado.'
      await loadAnatelStatus()
    } else {
      errorText.value = 'Não foi possível concluir a consulta à Anatel. Os dados anteriores foram preservados; o sistema tentará novamente automaticamente.'
      await loadAnatelStatus()
    }
  } catch {
    errorText.value = 'Não foi possível concluir a consulta à Anatel. Os dados anteriores foram preservados. Tente atualizar novamente em instantes.'
    await loadAnatelStatus()
  } finally {
    synchronizing.value = false
  }
  return true
}

function isLinked(row: Row) {
  return Boolean(row.anatel_numero || row.inmetro_chave)
}

function isOfficialField(row: Row, field: keyof Row) {
  if (row.anatel_numero) return OFFICIAL_FIELDS.has(field)
  if (!row.inmetro_chave) return false
  if (INMETRO_IDENTITY_FIELDS.has(field)) return true
  return Boolean((field === 'inicio' || field === 'fim') && row.inmetro_dados?.campos_confirmados?.includes(field) && row.inmetro_dados[field])
}

function hasManualOfficialFields(row: Row) {
  return Boolean(row.campos_manuais?.some(field => isOfficialField(row, field as keyof Row)))
}

function officialSource(row: Row) {
  return row.anatel_numero ? 'Anatel' : row.inmetro_chave ? 'Inmetro' : ''
}

function officialData(row: Row) {
  return row.anatel_numero ? row.anatel_dados : row.inmetro_dados
}

function isMissingSource(row: Row) {
  return row.anatel_numero ? row.anatel_encontrado === false : Boolean(row.inmetro_chave && row.inmetro_encontrado === false)
}

function officialAlerts(row: Row) {
  return officialData(row)?.alertas || []
}

function fieldSourceTitle(row: Row, field: keyof Row) {
  if (isOfficialField(row, field)) return `Dados de ${officialSource(row)}; suas edições serão preservadas.`
  if (row.inmetro_chave && (field === 'inicio' || field === 'fim')) return 'Data preenchida manualmente; não informada pelo ProdCert.'
  return ''
}

// A situação como veio da fonte, sem o órgão: Anatel = situação do
// requerimento ("Homologação Emitida"); Inmetro = situação do certificado
// ("Ativo"). Linha manual (sem ligação com a Anatel ou o Inmetro) = ''.
function situacaoDaFonte(row: Row): string {
  if (!isLinked(row)) return ''
  const situation = row.anatel_numero ? row.anatel_dados?.situacao_requerimento : row.inmetro_dados?.situacao_certificado
  return (situation || '').trim()
}

// Status (M-610; antes "Situação oficial", M-68): "Ativo" quando alguma parte
// da situação (texto juntado com ";" é lido parte por parte; sem diferenciar
// maiúscula; sem espaços nas pontas) é "Ativo" (Inmetro) ou "Homologação
// Emitida" (Anatel); "Inativo" para qualquer outra (Expirado, Suspenso, Em
// Análise…); em branco sem situação (manual, Anvisa, sem número). Linha com o
// cadastro editado usa a situação que veio da fonte. Clicar no texto abre a
// janela dos dados da fonte.
const SITUACOES_ATIVAS = new Set(['ativo', 'homologação emitida'])
function statusCertificacao(row: Row): '' | 'Ativo' | 'Inativo' {
  const situacao = situacaoDaFonte(row)
  if (!situacao) return ''
  const partes = situacao.split(';').map((p) => p.normalize('NFC').trim().toLocaleLowerCase('pt-BR')).filter(Boolean)
  if (!partes.length) return ''
  return partes.some((p) => SITUACOES_ATIVAS.has(p)) ? 'Ativo' : 'Inativo'
}

// O balão do Status. Cadastro editado à mão: a situação é a da fonte, então o
// balão explica. (M-610: o texto é preto, sem cor; saiu o officialSituationClass.)
function officialSituationTitle(row: Row) {
  if (hasManualOfficialFields(row)) return `Cadastro editado à mão: esta é a situação da fonte (${officialSource(row)}). Clique para ver os dados.`
  return `Clique para ver os dados de ${officialSource(row)}.`
}

// Mesmo contrato do syncAnatel (devolve false se as edições não foram salvas).
async function syncInmetro(recarregar = true): Promise<boolean> {
  if (!canAttach.value || busy.value || linhaOcupada.value) return false
  synchronizingInmetro.value = true
  inmetroSyncError.value = null
  inmetroSyncMessage.value = null
  try {
    try {
      await autosave.flush()
    } catch {
      inmetroSyncError.value = 'As alterações não foram salvas. Tente atualizar o Inmetro novamente para preservar suas edições.'
      return false
    }
    const result = await api<SyncResult>('/api/financeiro/suprimentos/inmetro/sincronizar', { method: 'POST' })
    if (result.status === 'ok') {
      inmetroSyncMessage.value = `Consulta ao Inmetro concluída: ${result.criados} novos registros e ${result.atualizados} atualizados.`
      if (result.nao_localizados) inmetroSyncMessage.value += ` ${result.nao_localizados} não localizados na última consulta; dados anteriores preservados.`
      if (result.conflitos) inmetroSyncMessage.value += ` ${result.conflitos} registros precisam de conferência antes do vínculo automático.`
      if (recarregar) await reloadData('inmetro')
    } else if (result.status === 'busy') {
      inmetroSyncMessage.value = 'Uma consulta ao Inmetro já está em andamento. Atualize em instantes para ver o resultado.'
      await loadInmetroStatus()
    } else {
      inmetroSyncError.value = 'Não foi possível concluir a consulta ao Inmetro. Os dados anteriores foram preservados; o sistema tentará novamente automaticamente.'
      await loadInmetroStatus()
    }
  } catch {
    inmetroSyncError.value = 'Não foi possível concluir a consulta ao Inmetro. Os dados anteriores foram preservados. Tente atualizar novamente em instantes.'
    await loadInmetroStatus()
  } finally {
    synchronizingInmetro.value = false
  }
  return true
}

// ── Atualizar ▾ (M-66) ─────────────────────────────────────────────────
// No padrão do Atualizar da Tabela de Preços: o menu tem as caixas Anatel e
// Inmetro (as duas marcadas toda vez que abre) e o botão azul "Atualizar".
// Confirmar faz, para cada órgão marcado, o que faziam os antigos "Atualizar
// agora" (Anatel) e "Atualizar Inmetro" e, no fim, o que fazia o Recarregar:
// salva as edições pendentes e relê a lista e a situação das duas consultas.
// Quem só vê não tem o menu: o Atualizar só relê a lista.
// Anvisa: fica fora até existir uma consulta de Anvisa no sistema.
const menuAtualizarAberto = ref(false)
const atualizarAnatel = ref(true)
const atualizarInmetro = ref(true)
const atualizandoAlgo = computed(() => loading.value || synchronizing.value || synchronizingInmetro.value)
const rotuloAtualizar = computed(() =>
  synchronizing.value ? 'Consultando Anatel...'
    : synchronizingInmetro.value ? 'Consultando Inmetro...'
      : loading.value ? 'Atualizando...' : 'Atualizar')

function abrirMenuAtualizar(aberto: boolean) {
  menuAtualizarAberto.value = aberto
  if (aberto) {
    atualizarAnatel.value = true
    atualizarInmetro.value = true
  }
}

async function executarAtualizar() {
  if (busy.value || linhaOcupada.value) return
  // M-612: o Atualizar limpa a seleção (a releitura depois do Excluir não).
  selecao.limpar()
  menuAtualizarAberto.value = false
  const anatel = canAttach.value && atualizarAnatel.value
  const inmetro = canAttach.value && atualizarInmetro.value
  // As mensagens da vez anterior saem; as desta vez ficam até a próxima.
  errorText.value = null
  syncMessage.value = null
  inmetroSyncMessage.value = null
  inmetroSyncError.value = null
  if (anatel && !(await syncAnatel(false))) return
  if (inmetro && !(await syncInmetro(false))) return
  await load(false)
}

function formatTimestamp(value: string | null | undefined) {
  if (!value) return 'Ainda não realizada'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Data não informada'
  return date.toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short', timeZone: 'America/Sao_Paulo' })
}

function formatDate(value: string | null | undefined) {
  if (!value) return 'Não informada'
  const parts = value.split('-')
  return parts.length === 3 ? parts.reverse().join('/') : value
}

function formatCnpj(value: string | null | undefined) {
  const digits = value?.replace(/\D/g, '') || ''
  return digits.length === 14 ? digits.replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, '$1.$2.$3/$4-$5') : value || 'Não informado'
}

function openDetails(row: Row) {
  selectedRow.value = row
  detailsDialog.value?.showModal()
}

// "+ Incluir" (M-612; antes "+ Nova certificação"): a mesma linha em branco, gravada
// na hora e posta no topo. Só quem edita.
async function addRow() {
  if (!canEdit.value || busy.value) return
  adding.value = true
  try {
    const r = await api<Row>('/api/financeiro/suprimentos', {
      method: 'POST',
      body: { certificado: '' },
    })
    rows.value = [r, ...rows.value]
  } catch (e: any) {
    errorText.value = e?.data?.detail?.code || 'erro_create'
  } finally {
    adding.value = false
  }
}

// ── Excluir várias (M-612, a peça da M-550) ───────────────────────────
// O nome na janela e nos recusados: "Produto (Modelo)"; sem produto, "(sem nome)".
// Quando o nome repete na lista, vem o Nome comercial e, se ainda repetir, o Número.
const SEM_NOME = '(sem nome)'
function nomeBase(row: Row): string {
  const produto = (row.produto ?? '').trim() || SEM_NOME
  const modelo = (row.modelo ?? '').trim()
  return modelo ? `${produto} (${modelo})` : produto
}
function contarNomes(nomes: string[]): Map<string, number> {
  const n = new Map<string, number>()
  for (const nome of nomes) n.set(nome, (n.get(nome) ?? 0) + 1)
  return n
}
const nomesRepetidos = computed(() => {
  const base = contarNomes(rows.value.map(nomeBase))
  const comNome = (r: Row) => [nomeBase(r), (r.nome_comercial ?? '').trim()].filter(Boolean).join(' · ')
  const segundo = contarNomes(rows.value.filter((r) => (base.get(nomeBase(r)) ?? 0) > 1).map(comNome))
  return { base, segundo, comNome }
})
function nomeDaCertificacao(row: Row): string {
  const { base, segundo, comNome } = nomesRepetidos.value
  const nome = nomeBase(row)
  if ((base.get(nome) ?? 0) < 2) return nome
  const comercial = (row.nome_comercial ?? '').trim()
  const numero = (row.numero ?? '').trim()
  const partes = [nome]
  if (comercial) partes.push(comercial)
  if ((!comercial || (segundo.get(comNome(row)) ?? 0) > 1) && numero) partes.push(`Nº ${numero}`)
  return partes.join(' · ')
}
// Ao lado do nome, na janela: a quantos produtos está ligada (os códigos dela, o mesmo
// número do aviso da lixeira de antes) e, na ligada à Anatel/Inmetro, que será recusada.
function detalheDaCertificacao(row: Row): string {
  const n = row.skus?.length ?? 0
  const partes: string[] = []
  if (n) partes.push(`ligada a ${numeroLote(n)} ${n === 1 ? 'produto' : 'produtos'}`)
  if (isLinked(row)) partes.push(`será recusada: atualizada ${row.anatel_numero ? 'pela Anatel' : 'pelo Inmetro'}`)
  return partes.join(' · ')
}
// A pergunta da lixeira de antes ("Excluir esta certificação?"); com várias, a lista vem embaixo.
function fraseExcluir(itens: Row[]): string {
  return itens.length === 1 ? 'Excluir esta certificação?' : `Excluir as ${numeroLote(itens.length)} certificações marcadas?`
}
const AVISO_EXCLUSAO = 'A exclusão é definitiva e vale para Celular, Eletro e Mala: apaga o PDF e os códigos ligados, e os produtos ficam sem este certificado. Certificação atualizada automaticamente pela Anatel ou Inmetro é recusada e continua na lista.'

const rotaExcluir = rotaDeLote<Row>({ api, url: '/api/financeiro/suprimentos/excluir-varios', idDe: (r) => r.id })
// 07/12/2026 (M-612): antes de mandar, as edições que esperam a vez destas linhas vão ao
// servidor (como a lixeira de antes); enquanto exclui, elas ficam ocupadas (sem edição, e
// Excel e Atualizar esperam). Como a lixeira de antes, não exclui com a tela ocupada
// (Atualizar, Excel, Anatel/Inmetro) nem a linha com PDF indo ou vindo: essas voltam
// recusadas com a frase e seguem marcadas. A linha cuja edição não salva volta recusada
// sozinha; as outras seguem.
const MOTIVO_TELA_OCUPADA = 'A tela está ocupada (atualizando ou baixando o Excel). Tente de novo em instantes.'
const MOTIVO_LINHA_OCUPADA = 'O PDF desta linha está sendo enviado ou baixado. Tente de novo em instantes.'
const MOTIVO_JA_SAIU = 'Certificação não encontrada (já tinha saído).'
const MOTIVO_EDICAO = 'Não foi possível salvar a alteração desta linha antes de excluir. Tente de novo.'
function statusDoErro(e: unknown): number | undefined {
  const x = e as { status?: number; statusCode?: number; response?: { status?: number } } | null
  return x?.status ?? x?.statusCode ?? x?.response?.status
}
async function excluirNoServidor(ids: string[], ctx: ContextoLote): Promise<RespostaLote> {
  if (busy.value) return { feitos: [], recusados: ids.map((id) => ({ id, motivo: MOTIVO_TELA_OCUPADA })) }
  const recusados: { id: string; motivo: string }[] = ids.filter((id) => rowBusy[id]).map((id) => ({ id, motivo: MOTIVO_LINHA_OCUPADA }))
  const minhas = ids.filter((id) => !rowBusy[id])
  for (const id of minhas) rowBusy[id] = true
  try {
    const prontas: string[] = []
    for (const id of minhas) {
      try {
        await autosave.flushRow(id)
        prontas.push(id)
      } catch (e) {
        recusados.push({ id, motivo: statusDoErro(e) === 404 ? MOTIVO_JA_SAIU : MOTIVO_EDICAO })
      }
    }
    if (!prontas.length) return { feitos: [], recusados }
    const r = (await rotaExcluir.lote(prontas, { ...ctx, confirmados: ctx.confirmados.filter((id) => prontas.includes(id)) })) ?? {}
    return { ...r, recusados: [...(Array.isArray(r.recusados) ? r.recusados : []), ...recusados] }
  } finally {
    // Só solta as linhas que esta exclusão ocupou (o PDF de outra linha continua esperando).
    for (const id of minhas) delete rowBusy[id]
  }
}
// O filtro do Layout como a pessoa deixou: só a troca de verdade limpa a seleção.
const filtrosDoLayout = computed(() => JSON.stringify([filtrosCaixas.value, filtroValor.value]))
// As linhas da peça são as que passam no filtro do Layout: "28 certificações · 0
// selecionadas". Sem páginas: o filtro, o departamento e o Atualizar limpam a seleção.
const selecao = useSelecaoLote<Row>({
  itens: linhasFiltradas,
  idDe: (r) => r.id,
  nomeDe: nomeDaCertificacao,
  singular: 'certificação',
  plural: 'certificações',
  genero: 'a',
  limparAo: [filtrosDoLayout, () => props.departamento],
  excluir: {
    pode: canDelete,
    dica: 'Sem permissão para excluir',
    // O que a janela mostra ao lado de cada nome vem da própria linha (sem consulta).
    detalhe: async (itens: Row[]): Promise<DetalhesLote> =>
      Object.fromEntries(itens.map((r) => [r.id, detalheDaCertificacao(r)])),
    lote: excluirNoServidor,
    frase: fraseExcluir,
  },
  // As excluídas saem da tela na hora (mesmo se a releitura cair); depois, a releitura
  // (as recusadas continuam marcadas).
  aoTerminar: (r) => {
    const sairam = new Set(r.feitos)
    if (sairam.size) rows.value = rows.value.filter((row) => !sairam.has(row.id))
    return load()
  },
})

function baixarBlob(blob: Blob, filename: string) {
  const objectUrl = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = objectUrl
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000)
}

async function downloadPdf(path: string, filename: string) {
  const response = await fetch(url(path), { credentials: 'include' })
  if (!response.ok) throw new Error('Não foi possível baixar o PDF. Tente novamente.')
  baixarBlob(await response.blob(), filename)
}

// Excel (M-67, no lugar do "Baixar tabela em PDF"): todas as linhas da lista,
// na ordem da tela, com as colunas à mostra (Layout), sempre na ordem de fábrica.
// Validade vai como data; Valor como número; vazio fica em branco. "PDF do
// certificado" leva o nome do arquivo anexado. M-68: o Início saiu (não está
// mais na tela), Fim virou Validade e o Certificado sai com o nome da tela
// ("Anatel"). M-144: saíram o SKU e a Garantia (meses), como na tela.
// M-610: os títulos da tela ("Certificadora", "Status", "Certificado"); o Status
// sai Ativo / Inativo / vazio e o Certificado escreve "PDF" quando há arquivo.
// M-611: todas as colunas do Layout podem sair (menos o Produto) e só vão as
// linhas que passam nos filtros, como a tabela.
function linhasExcel(): CelulaPlanilha[][] {
  const numero = (v: unknown): number | '' => {
    if (v == null || v === '') return ''
    const n = Number(v)
    return Number.isFinite(n) ? n : ''
  }
  const data = (v: string | null): CelulaPlanilha => (v ? { data: v } : '')
  const todas: Array<[string, string, (row: Row) => CelulaPlanilha]> = [
    ['produto', 'Produto', (row) => row.produto ?? ''],
    ['modelo', 'Modelo do certificado', (row) => row.modelo ?? ''],
    ['nome_comercial', 'Nome comercial', (row) => row.nome_comercial ?? ''],
    ['certificado', 'Certificadora', (row) => rotuloCertificado(row.certificado)],
    ['numero', 'Número', (row) => row.numero ?? ''],
    ['valor', 'Valor', (row) => numero(row.valor)],
    ['fim', 'Validade', (row) => data(row.fim)],
    ['situacao', 'Status', (row) => statusCertificacao(row)],
    ['pdf', 'Certificado', (row) => (row.tem_pdf ? 'PDF' : '')],
  ]
  const colunas = todas.filter(([chave]) => mostraColuna(chave))
  const linhas: CelulaPlanilha[][] = [colunas.map(([, titulo]) => titulo)]
  for (const row of linhasFiltradas.value) {
    linhas.push(colunas.map(([, , valor]) => valor(row)))
  }
  return linhas
}

function hojeIso(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

// Antes de baixar, salva as edições pendentes (a planilha sai com o que está na tela).
async function exportTable() {
  if (busy.value || linhaOcupada.value) return
  exporting.value = true
  errorText.value = null
  try {
    try {
      await autosave.flush()
    } catch {
      throw new Error('As alterações não foram salvas. Tente baixar o Excel novamente.')
    }
    const bytes = gerarXlsx(linhasExcel(), 'Certificações')
    baixarBlob(new Blob([bytes as BlobPart], { type: TIPO_XLSX }), `certificacoes-${hojeIso()}.xlsx`)
  } catch (e: any) {
    errorText.value = e?.message || 'Não foi possível gerar o Excel.'
  } finally {
    exporting.value = false
  }
}

async function downloadCertificate(row: Row) {
  if (busy.value || rowBusy[row.id]) return
  rowBusy[row.id] = true
  errorText.value = null
  try {
    await downloadPdf(`/api/financeiro/suprimentos/${row.id}/pdf`, row.pdf_nome || 'certificado.pdf')
  } catch (e: any) {
    errorText.value = e?.message || 'Não foi possível baixar o certificado.'
  } finally {
    delete rowBusy[row.id]
  }
}

async function attachPdf(row: Row, event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || busy.value || rowBusy[row.id]) return
  if (file.size > 8 * 1024 * 1024) {
    errorText.value = 'O PDF deve ter no máximo 8 MB.'
    return
  }
  rowBusy[row.id] = true
  errorText.value = null
  try {
    const body = new FormData()
    body.append('file', file)
    const updated = await api<Row>(`/api/financeiro/suprimentos/${row.id}/pdf`, { method: 'POST', body })
    // Preserve edits still waiting for inline autosave.
    row.tem_pdf = updated.tem_pdf
    row.pdf_nome = updated.pdf_nome
  } catch (e: any) {
    const code = e?.data?.detail?.code
    errorText.value = code === 'pdf_too_large' ? 'O PDF deve ter no máximo 8 MB.'
      : code === 'invalid_pdf' ? 'Selecione um arquivo PDF válido e não vazio.'
        : code === 'pdf_encrypted' ? 'Selecione um PDF sem senha.'
          : 'Não foi possível anexar o PDF. Tente novamente.'
  } finally {
    delete rowBusy[row.id]
  }
}

// ── Coluna Certificado (o PDF), M-610 ─────────────────────────────────
// O selo de Importação › Lotes (.selo-pdf / .selo-pdf-vazio, no globals.css).
// Sem PDF: "+ PDF" abre a escolha do arquivo (o antigo Anexar). Com PDF: "PDF"
// abre o menu Baixar / Substituir; quem só vê baixa direto. A escolha do
// arquivo é um <input type="file"> escondido na célula (fora do menu, para o
// menu poder fechar sem perder o arquivo); attachPdf segue igual (8 MB etc.).
const menuPdf = ref<string | null>(null)
const arquivosPdf: Record<string, HTMLInputElement | null> = {}

function guardarArquivoPdf(id: string, el: unknown) {
  arquivosPdf[id] = (el as HTMLInputElement | null) || null
}

function abrirMenuPdf(row: Row, aberto: boolean) {
  if (aberto) menuPdf.value = row.id
  else if (menuPdf.value === row.id) menuPdf.value = null
}

function escolherPdf(row: Row) {
  menuPdf.value = null
  if (!canAttach.value || busy.value || rowBusy[row.id]) return
  arquivosPdf[row.id]?.click()
}

function baixarDoMenu(row: Row) {
  menuPdf.value = null
  void downloadCertificate(row)
}
</script>

<template>
  <div class="space-y-3" :class="embutido ? 'lg:space-y-[13px]' : 'p-4'">
    <!-- Barra no padrão da Tabela de Preços (M-66/M-67): título, Layout ▾,
         Excel, Atualizar ▾, + Incluir e, à direita, a seleção (M-612). -->
    <div class="flex flex-wrap items-center gap-2" data-barra-certificacoes>
      <h1 v-if="!embutido" class="mr-1 text-xl font-semibold">Certificações</h1>
      <!-- Layout ▾ (M-611, igual ao de Importação › Produtos): no alto "Marcar
           todas · Limpar · Ordem original"; uma linha por coluna, na ordem da
           tabela, com a caixinha (mostra/esconde; a do Produto fica marcada) e o
           "Filtrar" à direita ("Filtro ligado" em negrito). A caixa do filtro abre
           logo abaixo e anda junto no arrasto; várias podem ficar abertas (o menu
           rola por dentro). Produto e Certificado (o PDF) não arrastam.
           Com filtro ligado, o botão fica cheio na cor do tema. -->
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="layoutLigado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"
            data-acao="layout-certificacoes"
            :data-filtro-ligado="layoutLigado ? '1' : undefined"
            :title="layoutLigado ? 'Escolher as colunas e filtrar as linhas (há filtro ligado)' : 'Escolher as colunas e filtrar as linhas'"
          >
            Layout
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-layout-certificacoes
            class="z-[70] w-64 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
            style="max-height: max(240px, var(--reka-popover-content-available-height))"
          >
            <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
              <button type="button" class="text-primary hover:underline" data-acao="layout-certificacoes-marcar-todas" @click="marcarColunasLayout(true)">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-certificacoes-limpar" @click="marcarColunasLayout(false)">Limpar</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-certificacoes-ordem-original" @click="ordemOriginal()">Ordem original</button>
            </div>
            <div class="border-t pt-1">
              <div
                v-for="c in itensLayout"
                :key="c.chave"
                :class="ehMovel(c.chave) ? classeDaColuna(c.chave) : undefined"
                :style="ehMovel(c.chave) ? estiloDaColuna(c.chave) : undefined"
                :data-ordem-item="ehMovel(c.chave) ? c.chave : undefined"
              >
                <div
                  class="flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50"
                  :class="{ 'ordem-linha': ehMovel(c.chave) }"
                  :data-layout-item="c.chave"
                  @pointerdown="ehMovel(c.chave) && pegarColuna(c.chave, $event)"
                >
                  <span v-if="ehMovel(c.chave)" class="ordem-alca" :title="dicaDaAlca" aria-hidden="true"></span>
                  <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                    <input
                      type="checkbox"
                      class="size-4 shrink-0 accent-primary"
                      :checked="mostraColuna(c.chave)"
                      :disabled="c.chave === COLUNA_FIXA"
                      :data-campo="`layout-certificacoes-${c.chave}`"
                      @change="alternarColuna(c.chave)"
                    />
                    <span class="truncate">{{ c.rotulo }}</span>
                  </label>
                  <button
                    type="button"
                    class="ml-auto shrink-0 text-[11px] text-primary hover:underline"
                    :class="filtroLigado(c.chave) ? 'font-bold' : 'font-medium'"
                    :data-filtrar="c.chave"
                    :aria-expanded="filtroAberto(c.chave) ? 'true' : 'false'"
                    @click="alternarFiltroAberto(c.chave)"
                  >
                    {{ filtroLigado(c.chave) ? 'Filtro ligado' : 'Filtrar' }}
                  </button>
                </div>
                <div
                  v-if="filtroAberto(c.chave)"
                  class="mb-1.5 ml-7 mr-1 mt-0.5 rounded border-[0.75px] p-1.5 bg-muted/40"
                  :data-caixa-filtro="c.chave"
                >
                  <ImportacaoCaixas
                    v-if="c.chave !== 'valor'"
                    :chave="c.chave"
                    :opcoes="opcoesDoFiltro(c.chave)"
                    :desmarcadas="desmarcadasDe(c.chave)"
                    :placeholder-busca="placeholderDe(c.chave)"
                    @update:desmarcadas="(v) => definirDesmarcadas(c.chave, v)"
                  />
                  <!-- Valor: Igual a (já marcado), Maior que ou Menor que e o valor
                       em R$. Vazio ou inválido = sem filtro; vírgula é decimal,
                       ponto é milhar; linha sem valor não passa. -->
                  <template v-else>
                    <div role="radiogroup" aria-label="Comparar Valor">
                      <label
                        v-for="o in COMPARACOES"
                        :key="o.valor"
                        class="flex h-6 cursor-pointer items-center gap-2 px-1 text-xs"
                      >
                        <input
                          type="radio"
                          class="size-4 shrink-0 accent-primary"
                          name="certificacoes-comparar-valor"
                          :value="o.valor"
                          :checked="filtroValor.op === o.valor"
                          :data-comparacao="`valor:${o.valor}`"
                          @change="definirComparacao(o.valor)"
                        />
                        {{ o.rotulo }}
                      </label>
                    </div>
                    <label class="mt-1 flex items-center gap-2 px-1 text-xs">
                      <span>R$</span>
                      <input
                        type="text"
                        inputmode="decimal"
                        autocomplete="off"
                        maxlength="12"
                        class="h-7 w-[88px] rounded border bg-background px-1.5 text-xs"
                        placeholder="0,00"
                        :value="filtroValor.texto"
                        aria-label="Valor: R$"
                        data-campo="filtro-valor-valor"
                        @input="(e) => definirValor((e.target as HTMLInputElement).value)"
                      />
                    </label>
                  </template>
                </div>
              </div>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <button class="btn btn-sm h-7 py-0" :disabled="busy || linhaOcupada" data-acao="excel-certificacoes" @click="exportTable">
        <Download class="h-4 w-4 mr-1" /> {{ exporting ? 'Gerando...' : 'Excel' }}
      </button>
      <!-- Atualizar ▾ (M-66; no lugar do Recarregar e dos botões das consultas).
           Toda vez que abre: Anatel e Inmetro marcadas. Anvisa não entra: não
           existe consulta de Anvisa. Quem só vê: o botão só relê a lista. -->
      <PopoverRoot v-if="canAttach" :open="menuAtualizarAberto" @update:open="abrirMenuAtualizar">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0 bg-primary text-primary-foreground hover:bg-primary/90 hover:text-primary-foreground"
            data-acao="atualizar"
            :disabled="busy || linhaOcupada"
            title="Consultar a Anatel e o Inmetro e reler a lista"
          >
            <Loader2 v-if="atualizandoAlgo" class="h-4 w-4 mr-1 animate-spin" />
            <RefreshCw v-else class="h-4 w-4 mr-1" />
            {{ rotuloAtualizar }}
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-atualizar
            class="z-[70] w-56 max-w-[calc(100vw-16px)] rounded-md border bg-background py-1 shadow-lg"
          >
            <div class="flex h-[26px] items-center px-3 text-[11px] font-semibold text-muted-foreground">
              O que consultar
            </div>
            <label class="flex h-[26px] cursor-pointer items-center gap-2 px-3 text-sm hover:bg-muted/50">
              <input v-model="atualizarAnatel" type="checkbox" class="size-4 shrink-0" data-campo="atualizar-anatel" />
              Anatel
            </label>
            <label class="flex h-[26px] cursor-pointer items-center gap-2 px-3 text-sm hover:bg-muted/50">
              <input v-model="atualizarInmetro" type="checkbox" class="size-4 shrink-0" data-campo="atualizar-inmetro" />
              Inmetro
            </label>
            <div class="mt-1 border-t px-3 pb-1 pt-2">
              <button
                type="button"
                class="btn btn-sm h-7 w-full py-0 bg-primary text-primary-foreground hover:bg-primary/90 hover:text-primary-foreground"
                data-acao="atualizar-executar"
                :disabled="busy || linhaOcupada"
                title="Consulta os órgãos marcados e relê a lista"
                @click="executarAtualizar"
              >
                <RefreshCw class="h-4 w-4 mr-1" /> Atualizar
              </button>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <button
        v-else
        type="button"
        class="btn btn-sm h-7 py-0 bg-primary text-primary-foreground hover:bg-primary/90 hover:text-primary-foreground"
        data-acao="atualizar"
        :disabled="busy || linhaOcupada"
        title="Reler a lista"
        @click="executarAtualizar"
      >
        <Loader2 v-if="atualizandoAlgo" class="h-4 w-4 mr-1 animate-spin" />
        <RefreshCw v-else class="h-4 w-4 mr-1" />
        {{ rotuloAtualizar }}
      </button>
      <!-- M-612: "+ Incluir" (branco) no lugar do botão azul de criar linha: a mesma linha
           em branco no topo. Só quem edita (sem "editar", desligado). -->
      <button
        type="button"
        class="btn btn-sm h-7 py-0"
        data-acao="incluir"
        :disabled="!canEdit || busy"
        :title="canEdit ? 'Incluir uma certificação em branco no topo' : 'Sem permissão para incluir'"
        @click="addRow"
      >
        <Plus class="size-4 mr-1" /> Incluir
      </button>
      <!-- M-612 (a peça da M-550): à direita, Selecionar todos | lixeira | "28
           certificações · 0 selecionadas" ×, com a janela "Excluir selecionadas". -->
      <SelecaoLoteBarra :selecao="selecao">
        <!-- Na janela, depois da lista: o aviso de que a exclusão é definitiva, em destaque. -->
        <template #janela>
          <p
            class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs font-medium text-destructive"
            data-aviso="exclusao-definitiva"
          >{{ AVISO_EXCLUSAO }}</p>
        </template>
      </SelecaoLoteBarra>
    </div>

    <!-- M-144: saiu a frase laranja de falha da consulta automática (M-66).
         Ficam o resultado e os erros do Atualizar. -->
    <p v-if="syncMessage" role="status" class="text-xs text-muted-foreground">{{ syncMessage }}</p>
    <p v-if="inmetroSyncMessage" role="status" class="text-xs text-muted-foreground">{{ inmetroSyncMessage }}</p>
    <p v-if="inmetroSyncError" role="alert" class="text-sm text-destructive">{{ inmetroSyncError }}</p>
    <div v-if="errorText" role="alert" class="text-sm text-destructive">{{ errorText }}</div>
    <!-- M-612: o fim da lixeira — "2 excluídas" ou "1 excluída; 1 recusada:" com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" />

    <div class="flex justify-end lg:hidden">
      <button class="rounded-lg border px-3 py-2 text-xs" :aria-pressed="mobileTableMode" @click="mobileTableMode = !mobileTableMode">{{ mobileTableMode ? 'Ver cartões' : 'Ver tabela' }}</button>
    </div>
    <section v-if="!mobileTableMode" class="grid gap-3 sm:grid-cols-2 lg:hidden" aria-label="Certificações por produto">
      <!-- M-612: a caixinha de seleção no canto do cartão (só marca). -->
      <article v-for="row in linhasFiltradas" :key="row.id" class="relative min-w-0 rounded-xl border p-3" data-cartao-certificacao>
        <SelecaoLoteCaixa :selecao="selecao" :item="row" canto />
        <div class="flex flex-wrap items-start justify-between gap-2 pl-6">
          <div class="min-w-0"><h2 class="break-words text-sm font-semibold">{{ row.produto || 'Produto não informado' }}</h2><p class="mt-1 break-words text-xs text-muted-foreground">{{ row.modelo || 'Modelo do certificado não informado' }}</p></div>
          <span class="rounded-md bg-muted px-2 py-1 text-xs">{{ rotuloCertificado(row.certificado) || 'Não informado' }}</span>
        </div>
        <dl class="mt-3 space-y-2 text-xs">
          <div class="flex justify-between gap-3"><dt class="text-muted-foreground">Validade</dt><dd class="text-right font-medium">{{ formatDate(row.fim) }}</dd></div>
          <div v-if="statusCertificacao(row)" class="flex justify-between gap-3"><dt class="text-muted-foreground">Status</dt><dd class="text-right">{{ statusCertificacao(row) }}</dd></div>
        </dl>
        <p v-if="isMissingSource(row)" class="mt-2 text-xs text-amber-700 dark:text-amber-400">Não localizado na última consulta · dados anteriores</p>
        <details class="mt-3 border-t pt-2 text-xs">
          <summary class="cursor-pointer py-2 text-muted-foreground">Mais detalhes</summary>
          <dl class="space-y-2 pt-2">
            <div><dt class="text-muted-foreground">Nome comercial</dt><dd class="break-words">{{ row.nome_comercial || '—' }}</dd></div>
            <div><dt class="text-muted-foreground">Número</dt><dd class="break-all">{{ row.numero || '—' }}</dd></div>
            <div><dt class="text-muted-foreground">Valor</dt><dd>{{ row.valor == null ? '—' : Number(row.valor).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' }) }}</dd></div>
          </dl>
          <p v-if="officialAlerts(row).length" class="mt-2 text-amber-700 dark:text-amber-400">Confira as observações nos dados oficiais.</p>
        </details>
        <div class="mt-2 flex flex-wrap items-center gap-2">
          <button v-if="isLinked(row)" class="rounded-lg border px-3 py-2 text-xs" @click="openDetails(row)">Dados oficiais</button>
          <button v-if="row.tem_pdf" class="inline-flex items-center gap-1 rounded-lg border px-3 py-2 text-xs" :disabled="busy || rowBusy[row.id]" @click="downloadCertificate(row)"><Download class="size-3.5" /> Baixar PDF</button>
          <span v-else class="text-xs text-muted-foreground">Sem PDF</span>
          <button v-if="canEdit" class="rounded-lg px-3 py-2 text-xs text-primary" @click="mobileTableMode = true">Editar na tabela</button>
        </div>
      </article>
      <p v-if="!loading && !rows.length" class="py-6 text-center text-sm text-muted-foreground" data-sem-certificacoes>Nenhuma certificação. Clique em Incluir para começar.</p>
      <p v-else-if="!loading && !linhasFiltradas.length" class="py-6 text-center text-sm text-muted-foreground" data-sem-linhas-filtro>Nenhuma certificação passa nos filtros do Layout.</p>
    </section>
    <div class="border-[0.75px] rounded overflow-x-auto" :class="[mobileTableMode ? '' : 'hidden lg:block', { 'moldura-embutida': embutido }]">
      <!-- M-144: letras da Tabela de Preços só nesta tabela (os cartões ficam
           como estavam); larguras mínimas em Produto, Modelo, Nome comercial,
           Número e Valor (sem espaço, a tabela rola para o lado).
           M-207 (01/12/2026): sem linha vertical entre as colunas; cabeçalho de
           24px, centralizado; linhas de 34px; tudo centralizado menos Produto.
           As células mostram texto simples (vazio = "—"); a caixinha só aparece
           ao clicar para editar.
           M-240 (02/12/2026): no padrão do tema (.tabela-padrao, globals.css):
           cabeçalho na cor do tema, 11px/700; célula branca 12px/400; só o traço
           de baixo rgb(229,231,235); linha com o mouse na cor do cabeçalho.
           M-610: as linhas não têm mais cor pela Validade (vermelha/âmbar).
           Uma moldura só, a de fora (0,75px, raio 4px). -->
      <table class="tabela-padrao grid-table w-full text-xs border-collapse">
        <thead>
          <tr>
            <!-- M-612: a caixinha de seleção na 1ª coluna (32px, cabeçalho vazio; fora do Layout).
                 Saiu a última coluna (a lixeira das manuais e o "—" das ligadas). -->
            <th class="h-6 w-8 min-w-8 px-2 py-0" aria-label="Seleção" data-coluna="selecao"></th>
            <th class="h-6 px-2 py-0 align-middle text-left whitespace-nowrap min-w-[150px]">Produto</th>
            <th v-for="c in colunasVisiveis" :key="c.chave" class="h-6 px-1 py-0 align-middle text-center whitespace-nowrap" :class="c.largura" v-bind="cabecalhoDaColuna(c.chave)">{{ c.rotulo }}</th>
            <th v-if="mostraColuna('pdf')" class="h-6 px-1 py-0 align-middle text-center whitespace-nowrap">Certificado</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!loading && rows.length === 0">
            <td :colspan="totalColunas" class="px-2 py-6 text-center text-muted-foreground" data-sem-certificacoes>
              Nenhuma certificação. Clique em Incluir para começar.
            </td>
          </tr>
          <tr v-else-if="!loading && !linhasFiltradas.length">
            <td :colspan="totalColunas" class="px-2 py-6 text-center text-muted-foreground" data-sem-linhas-filtro>
              Nenhuma certificação passa nos filtros do Layout.
            </td>
          </tr>
          <!-- M-610: sem cor de fundo pela Validade (a data continua na coluna).
               M-611: só as linhas que passam nos filtros do Layout. -->
          <tr v-for="row in linhasFiltradas" :key="row.id"
            class="h-[34px]">
            <!-- M-612: a caixinha só marca (o clique nela não chega à célula: não edita nem grava). -->
            <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="row" />
            </td>
            <!-- M-207: clicar na célula abre o campo (Enter ou sair grava; Esc desiste). -->
            <td class="px-2 py-1 text-left" :class="classeCelula(row, 'produto')" data-celula="produto"
              @click="abrirEdicao(row, 'produto')">
              <input v-if="estaEditando(row, 'produto')" :ref="guardarCampo" v-model="valorEditado" type="text"
                class="w-full bg-transparent text-xs outline-none" aria-label="Produto"
                @blur="gravarEdicao" @keydown.enter.prevent="gravarEdicao" @keydown.escape.prevent="cancelarEdicao" />
              <span v-else :class="{ 'text-muted-foreground': vazio(row.produto) }">{{ textoCelula(row.produto) }}</span>
            </td>
            <!-- M-475: as do meio na ordem do Layout, cada célula embaixo do título dela.
                 Nome comercial comprido: numa linha, cortado com "…"; o nome inteiro no balão. -->
            <template v-for="c in colunasVisiveis" :key="c.chave">
              <td v-if="c.chave === 'modelo'" class="px-1 py-1 text-center" :class="classeCelula(row, 'modelo')" data-celula="modelo"
                :title="row.modelo || undefined" @click="abrirEdicao(row, 'modelo')">
                <input v-if="estaEditando(row, 'modelo')" :ref="guardarCampo" v-model="valorEditado" type="text"
                  class="w-full bg-transparent text-center text-xs outline-none" aria-label="Modelo"
                  @blur="gravarEdicao" @keydown.enter.prevent="gravarEdicao" @keydown.escape.prevent="cancelarEdicao" />
                <span v-else :class="{ 'text-muted-foreground': vazio(row.modelo) }">{{ textoCelula(row.modelo) }}</span>
              </td>
              <td v-else-if="c.chave === 'nome_comercial'" class="px-1 py-1 text-center" :class="classeCelula(row, 'nome_comercial')" data-celula="nome_comercial"
                @click="abrirEdicao(row, 'nome_comercial')">
                <input v-if="estaEditando(row, 'nome_comercial')" :ref="guardarCampo" v-model="valorEditado" type="text"
                  class="w-full bg-transparent text-center text-xs outline-none" aria-label="Nome comercial"
                  @blur="gravarEdicao" @keydown.enter.prevent="gravarEdicao" @keydown.escape.prevent="cancelarEdicao" />
                <span v-else class="mx-auto block max-w-[240px] truncate" :class="{ 'text-muted-foreground': vazio(row.nome_comercial) }"
                  :title="row.nome_comercial || undefined">{{ textoCelula(row.nome_comercial) }}</span>
              </td>
              <td v-else-if="c.chave === 'certificado'" class="px-1 py-1 text-center">
                <!-- Certificado (M-68): só o nome; clicar abre as caixas (uma por vez). -->
                <PopoverRoot v-if="canEdit" :open="menuCertificado === row.id" @update:open="(aberto) => abrirMenuCertificado(row, aberto)">
                  <PopoverTrigger as-child>
                    <button type="button" class="cert-cell" data-cert-certificado :disabled="busy || rowBusy[row.id]"
                      :aria-label="`Certificado de ${row.produto || 'certificação'}: ${rotuloCertificado(row.certificado) || 'nenhum'}`">
                      <span v-if="rotuloCertificado(row.certificado)">{{ rotuloCertificado(row.certificado) }}</span>
                      <span v-else class="text-muted-foreground">—</span>
                    </button>
                  </PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent
                      side="bottom"
                      align="center"
                      :side-offset="2"
                      :collision-padding="8"
                      data-menu-certificado
                      class="z-[70] w-36 rounded-md border bg-background p-1 shadow-lg"
                    >
                      <label v-for="o in CERT_OPTIONS" :key="o.valor"
                        class="flex cursor-pointer items-center gap-2 rounded px-2 py-1 text-sm hover:bg-muted/50">
                        <input type="checkbox" class="size-4" :checked="valorCertificado(row) === o.valor" :data-campo="`certificado-${o.valor}`"
                          @change="(e) => escolherCertificado(row, o.valor, (e.target as HTMLInputElement).checked)" />
                        {{ o.rotulo }}
                      </label>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
                <span v-else class="cert-cell" data-cert-certificado>
                  <span v-if="rotuloCertificado(row.certificado)">{{ rotuloCertificado(row.certificado) }}</span>
                  <span v-else class="text-muted-foreground">—</span>
                </span>
              </td>
              <td v-else-if="c.chave === 'numero'" class="px-1 py-1 text-center" :class="classeCelula(row, 'numero')" data-celula="numero"
                :title="fieldSourceTitle(row, 'numero') || undefined" @click="abrirEdicao(row, 'numero')">
                <input v-if="estaEditando(row, 'numero')" :ref="guardarCampo" v-model="valorEditado" type="text"
                  class="w-full bg-transparent text-center text-xs outline-none" aria-label="Número"
                  @blur="gravarEdicao" @keydown.enter.prevent="gravarEdicao" @keydown.escape.prevent="cancelarEdicao" />
                <span v-else :class="{ 'text-muted-foreground': vazio(row.numero) }">{{ textoCelula(row.numero) }}</span>
              </td>
              <td v-else-if="c.chave === 'valor'" class="px-1 py-1 text-center" :class="classeCelula(row, 'valor')" data-celula="valor"
                @click="abrirEdicao(row, 'valor')">
                <input v-if="estaEditando(row, 'valor')" :ref="guardarCampo" v-model="valorEditado" type="number" step="0.01"
                  class="w-full bg-transparent text-center text-xs outline-none" aria-label="Valor"
                  @blur="gravarEdicao" @keydown.enter.prevent="gravarEdicao" @keydown.escape.prevent="cancelarEdicao" />
                <span v-else :class="{ 'text-muted-foreground': vazio(row.valor) }">{{ formatValor(row.valor) }}</span>
              </td>
              <td v-else-if="c.chave === 'fim'" class="px-1 py-1 text-center" :class="classeCelula(row, 'fim')" data-celula="fim"
                :title="fieldSourceTitle(row, 'fim') || undefined" @click="abrirEdicao(row, 'fim')">
                <input v-if="estaEditando(row, 'fim')" :ref="guardarCampo" v-model="valorEditado" type="date"
                  class="w-full bg-transparent text-center text-xs outline-none" aria-label="Validade"
                  @blur="gravarEdicao" @keydown.enter.prevent="gravarEdicao" @keydown.escape.prevent="cancelarEdicao" />
                <span v-else :class="{ 'text-muted-foreground': vazio(row.fim) }">{{ formatValidade(row.fim) }}</span>
              </td>
              <td v-else-if="c.chave === 'situacao'" class="official-status-cell px-1 py-1 text-center">
                <!-- M-68: clicar abre os dados da fonte. Os avisos da linha viraram
                     selos curtos (texto completo no title). M-144: tudo numa linha só.
                     M-207: centralizada. M-610: Status = Ativo / Inativo, texto
                     preto sem cor; sem situação, em branco. -->
                <div class="flex flex-nowrap items-center justify-center gap-1.5">
                  <button v-if="statusCertificacao(row)" type="button" class="situacao-link"
                    data-situacao-oficial :title="officialSituationTitle(row)"
                    :aria-label="`Ver dados de ${officialSource(row)} de ${row.produto || row.numero}`"
                    @click="openDetails(row)">{{ statusCertificacao(row) }}</button>
                  <button v-if="isMissingSource(row)" type="button" class="selo-aviso" data-selo-aviso="nao-localizado"
                    title="Não localizado na última consulta. Os dados são da consulta anterior."
                    @click="openDetails(row)">não localizado</button>
                  <button v-else-if="officialAlerts(row).length" type="button" class="selo-aviso" data-selo-aviso="observacoes"
                    title="Confira as observações da fonte."
                    @click="openDetails(row)">observações</button>
                </div>
              </td>
            </template>
            <!-- Certificado (o PDF), M-610: o selo de Importação › Lotes. "+ PDF"
                 (tracejado) escolhe o arquivo; "PDF" (azul) abre Baixar / Substituir;
                 quem só vê baixa direto; sem permissão e sem PDF, "—". -->
            <td v-if="mostraColuna('pdf')" class="px-1 py-1 text-center" data-celula-pdf>
              <template v-if="row.tem_pdf">
                <PopoverRoot v-if="canAttach" :open="menuPdf === row.id" @update:open="(aberto) => abrirMenuPdf(row, aberto)">
                  <PopoverTrigger as-child>
                    <button type="button" class="selo-pdf disabled:opacity-50" data-pdf="certificado"
                      :disabled="busy || rowBusy[row.id]" :title="row.pdf_nome || 'Baixar ou substituir o PDF'"
                      :aria-label="`PDF de ${row.produto || 'certificado'}: baixar ou substituir`">{{ rowBusy[row.id] ? 'Aguarde...' : 'PDF' }}</button>
                  </PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent
                      side="bottom"
                      align="center"
                      :side-offset="2"
                      :collision-padding="8"
                      data-menu-pdf
                      class="z-[70] w-36 rounded-md border bg-background p-1 shadow-lg"
                    >
                      <button type="button" class="flex w-full items-center gap-2 rounded px-2 py-1 text-sm hover:bg-muted/50"
                        data-acao="pdf-baixar" :aria-label="`Baixar PDF de ${row.produto || 'certificado'}`" @click="baixarDoMenu(row)">
                        <Download class="size-3.5" /> Baixar
                      </button>
                      <button type="button" class="flex w-full items-center gap-2 rounded px-2 py-1 text-sm hover:bg-muted/50"
                        data-acao="pdf-substituir" title="Substituir o PDF anexado (até 8 MB)" @click="escolherPdf(row)">
                        <Paperclip class="size-3.5" /> Substituir
                      </button>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
                <button v-else type="button" class="selo-pdf disabled:opacity-50" data-pdf="certificado"
                  :disabled="busy || rowBusy[row.id]" :title="row.pdf_nome || 'Baixar certificado'"
                  :aria-label="`Baixar PDF de ${row.produto || 'certificado'}`" @click="downloadCertificate(row)">{{ rowBusy[row.id] ? 'Aguarde...' : 'PDF' }}</button>
              </template>
              <button v-else-if="canAttach" type="button" class="selo-pdf-vazio disabled:opacity-50" data-pdf="certificado"
                :disabled="busy || rowBusy[row.id]" title="Anexar PDF (até 8 MB)"
                :aria-label="`Anexar PDF de ${row.produto || 'certificado'}`" @click="escolherPdf(row)">{{ rowBusy[row.id] ? 'Aguarde...' : '+ PDF' }}</button>
              <span v-else class="text-muted-foreground" data-pdf-vazio="certificado">—</span>
              <input v-if="canAttach" :ref="(el) => guardarArquivoPdf(row.id, el)" type="file" accept=".pdf,application/pdf" class="hidden"
                :aria-label="`${row.tem_pdf ? 'Substituir' : 'Anexar'} PDF de ${row.produto || 'certificado'}`"
                :disabled="busy || rowBusy[row.id]" @change="attachPdf(row, $event)" />
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <dialog ref="detailsDialog" class="certification-dialog rounded-lg border bg-background p-0 text-foreground shadow-xl"
      aria-labelledby="certification-details-title" @close="selectedRow = null"
      @click="($event.target === $event.currentTarget) && detailsDialog?.close()">
      <div v-if="selectedRow" class="space-y-4 p-5">
        <div class="flex items-start justify-between gap-4">
          <div>
            <h2 id="certification-details-title" class="text-lg font-semibold">Dados da fonte original · {{ officialSource(selectedRow) }}</h2>
            <p class="text-sm text-muted-foreground">{{ officialData(selectedRow)?.produto || 'Certificação' }} · {{ officialData(selectedRow)?.numero || selectedRow.anatel_numero || 'Número não informado na fonte' }}</p>
          </div>
          <button class="rounded p-1 hover:bg-muted" aria-label="Fechar dados oficiais" @click="detailsDialog?.close()"><X class="size-4" /></button>
        </div>
        <p v-if="hasManualOfficialFields(selectedRow)" class="text-sm text-muted-foreground">O cadastro contém alterações manuais. A situação abaixo se refere aos dados originais da fonte.</p>
        <p v-if="isMissingSource(selectedRow)" class="rounded bg-amber-50 p-3 text-sm text-amber-800 dark:bg-amber-950/30 dark:text-amber-300">
          Este registro não foi localizado na última consulta. Os dados abaixo são da consulta anterior; isso não confirma cancelamento ou irregularidade.
        </p>
        <dl v-if="selectedRow.anatel_numero" class="details-grid grid grid-cols-1 gap-x-5 gap-y-3 text-sm sm:grid-cols-2">
          <div><dt>Empresa</dt><dd>{{ selectedRow.anatel_dados?.nome_empresa || anatelStatus?.nome_empresa || 'Makisa Trading LTDA' }}</dd></div>
          <div><dt>CNPJ</dt><dd>{{ formatCnpj(selectedRow.anatel_dados?.cnpj || anatelStatus?.cnpj) }}</dd></div>
          <div><dt>Situação do requerimento</dt><dd>{{ selectedRow.anatel_dados?.situacao_requerimento || 'Não informada na fonte' }}</dd></div>
          <div><dt>Situação do certificado</dt><dd>{{ selectedRow.anatel_dados?.situacao_certificado || 'Não informada na fonte' }}</dd></div>
          <div><dt>Início do certificado</dt><dd>{{ formatDate(selectedRow.anatel_dados?.inicio) }}</dd></div>
          <div><dt>Validade do certificado</dt><dd>{{ formatDate(selectedRow.anatel_dados?.fim) }}</dd></div>
          <div class="sm:col-span-2"><dt>Produto na fonte</dt><dd>{{ selectedRow.anatel_dados?.produto || 'Não informado' }}</dd></div>
          <div><dt>Modelos</dt><dd>{{ selectedRow.anatel_dados?.modelos?.join(', ') || 'Não informados' }}</dd></div>
          <div><dt>Nomes comerciais</dt><dd>{{ selectedRow.anatel_dados?.nomes_comerciais?.join(', ') || 'Não informados' }}</dd></div>
          <div><dt>Tipos de produto</dt><dd>{{ selectedRow.anatel_dados?.tipos_produto?.join(', ') || 'Não informados' }}</dd></div>
          <div><dt>Fabricantes</dt><dd>{{ selectedRow.anatel_dados?.fabricantes?.join(', ') || 'Não informados' }}</dd></div>
          <div class="sm:col-span-2"><dt>Certificados</dt><dd>{{ selectedRow.anatel_dados?.certificados?.join(', ') || 'Não informados' }}</dd></div>
          <div><dt>Consulta deste registro</dt><dd>{{ formatTimestamp(selectedRow.anatel_consultado_em) }}</dd></div>
        </dl>
        <dl v-else class="details-grid grid grid-cols-1 gap-x-5 gap-y-3 text-sm sm:grid-cols-2">
          <div><dt>Empresa</dt><dd>{{ selectedRow.inmetro_dados?.nome_empresa || inmetroStatus?.nome_empresa || 'Makisa Trading LTDA' }}</dd></div>
          <div><dt>CNPJ</dt><dd>{{ formatCnpj(selectedRow.inmetro_dados?.cnpj || inmetroStatus?.cnpj) }}</dd></div>
          <div><dt>Organismo certificador</dt><dd>{{ selectedRow.inmetro_dados?.certificador || 'Não informado na fonte' }}</dd></div>
          <div><dt>Situação do certificado</dt><dd>{{ selectedRow.inmetro_dados?.situacao_certificado || 'Não informada na fonte' }}</dd></div>
          <div><dt>Número do certificado</dt><dd>{{ selectedRow.inmetro_dados?.numero || 'Não informado na fonte' }}</dd></div>
          <div><dt>Modelo</dt><dd>{{ selectedRow.inmetro_dados?.modelo || 'Não informado na fonte' }}</dd></div>
          <div><dt>Marca</dt><dd>{{ selectedRow.inmetro_dados?.marca || 'Não informada na fonte' }}</dd></div>
          <div><dt>Produto na fonte</dt><dd>{{ selectedRow.inmetro_dados?.produto || 'Não informado na fonte' }}</dd></div>
          <div><dt>Emissão do certificado</dt><dd>{{ selectedRow.inmetro_dados?.inicio ? formatDate(selectedRow.inmetro_dados.inicio) : 'Não informada pelo ProdCert' }}</dd></div>
          <div><dt>Validade do certificado</dt><dd>{{ selectedRow.inmetro_dados?.fim ? formatDate(selectedRow.inmetro_dados.fim) : 'Não informada pelo ProdCert' }}</dd></div>
          <div class="sm:col-span-2"><dt>Descrição na fonte</dt><dd>{{ selectedRow.inmetro_dados?.descricao || 'Não informada na fonte' }}</dd></div>
          <div><dt>Consulta deste registro</dt><dd>{{ formatTimestamp(selectedRow.inmetro_consultado_em) }}</dd></div>
        </dl>
        <div v-if="officialAlerts(selectedRow).length" class="rounded border border-amber-300/60 p-3 text-sm">
          <p class="mb-1 font-medium">Observações da fonte</p>
          <ul class="list-disc space-y-1 pl-4"><li v-for="(alerta, index) in officialAlerts(selectedRow)" :key="index">{{ alerta }}</li></ul>
        </div>
        <div class="flex flex-wrap items-center justify-between gap-3 border-t pt-3 text-xs text-muted-foreground">
          <span>A validade por data é independente da situação informada pela fonte.</span>
          <a :href="selectedRow.anatel_numero ? ANATEL_SOURCE_URL : INMETRO_SOURCE_URL" target="_blank" rel="noopener noreferrer" class="inline-flex items-center gap-1 text-primary hover:underline">
            {{ selectedRow.anatel_numero ? 'Base oficial da Anatel' : 'Consulta oficial do Inmetro · ProdCert' }} <ExternalLink class="size-3" />
          </a>
        </div>
      </div>
    </dialog>
  </div>
</template>

<style scoped>
/* M-207 (01/12/2026): saíram as caixinhas de cada campo: a célula mostra
   texto e o campo só aparece ao clicar para editar. Recuos e alinhamento vêm
   das classes de cada th/td.
   M-240 (02/12/2026): borda, fundo, letra e hover vêm da .tabela-padrao (só o
   traço de baixo, sem linha vertical); aqui fica só a linha única. */
.grid-table th,
.grid-table td {
  white-space: nowrap;
}
/* M-412 (03/12/2026): só dentro da Importação, a partir de 1024px de largura: rola por dentro, com o
   cabeçalho parado, na altura das outras tabelas da página. */
@media (min-width: 1024px) {
  .moldura-embutida {
    max-height: max(240px, calc(100vh - 290px));
  }
  .moldura-embutida thead {
    position: sticky;
    top: 0;
    z-index: 20;
  }
}
/* Situação oficial: numa linha só (M-144); sem espaço, a tabela rola para o lado. */
.grid-table .official-status-cell {
  min-width: 170px;
}
/* Certificado (M-68): só o nome, centralizado; clicar abre as caixas.
   M-207: sem borda e sem fundo (texto simples, como as outras células). */
.cert-cell {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 24px;
  padding: 0 4px;
  font-size: 12px;
  color: inherit;
}
button.cert-cell {
  cursor: pointer;
}
button.cert-cell:disabled {
  cursor: not-allowed;
  opacity: 0.7;
}
/* Situação oficial (M-68): o texto abre os dados da fonte. */
.situacao-link {
  cursor: pointer;
  text-align: left;
}
.situacao-link:hover {
  text-decoration: underline;
}
.selo-aviso {
  cursor: pointer;
  flex-shrink: 0;
  border-radius: 4px;
  padding: 0 4px;
  font-size: 10px;
  line-height: 16px;
  background: rgb(254 243 199);
  color: rgb(146 64 14);
}
.dark .selo-aviso {
  background: rgb(120 53 15 / 0.4);
  color: rgb(252 211 77);
}
.certification-dialog {
  width: min(720px, calc(100vw - 32px));
  max-height: calc(100vh - 48px);
}
.certification-dialog::backdrop {
  background: rgb(0 0 0 / 0.45);
}
.details-grid dt {
  color: hsl(var(--muted-foreground));
  font-size: 12px;
}
.details-grid dd {
  overflow-wrap: anywhere;
}
</style>
