<script setup lang="ts">
import {
  AlertCircle,
  Bot,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Download,
  ExternalLink,
  ImagePlus,
  Loader2,
  Mail,
  Paperclip,
  Plus,
  RotateCcw,
  Search,
  Send,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  Undo2,
  X,
} from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import type { RevisaoCampos } from '~/lib/chamadosRevisao'
import {
  COLUNAS,
  OPCOES_DATA,
  STATUS_AO_ABRIR,
  STATUS_TELA,
  STATUS_TODOS,
  erroDeVerificacao,
  intervaloDaData,
  linhasExcel,
  mostrarDoStatus,
  nomeArquivoExcel,
  opcoesDaColuna,
  passaData,
  passaFiltro,
  rotuloStatus,
  statusDaLinha,
  statusFiltraNaPagina,
  textoAtualizacao,
  textoDaColuna,
  lerValorDigitado,
  valorParaCampo,
  type ChaveColuna,
  type EscolhaData,
  type Rotulos,
  type StatusTela,
} from '~/lib/chamadosTela'
import { hojeISO } from '~/lib/conciliacao'
import { podeVerGerente } from '~/lib/gerentes'
import { caixasLigado, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { gerarXlsx, TIPO_XLSX } from '~/lib/planilhaXlsx'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { usePlataformas } from '~/composables/usePlataformas'
import { detalheTextoLote, erroLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import type { ContextoLote, DetalhesLote, RecusaLote, RespostaLote } from '~/composables/useSelecaoLote'
import type { ComputedRef } from 'vue'

// 30/09/2026: a tela virou componente; a página /chamados só embrulha isto.
// M-821 (12/12/2026, dono pelo Harry): a tela NOVA. Saíram as abas de plataforma, os cartões, a
// Revisão inteira (barra, coluna, filtro, no histórico), o "Mostrar" com Concluídos, o "Onde agir
// hoje"/Fixos, os Meses e o modo/janela do Jurídico (ninguém montava). Ficaram a aba IA de Chamado
// com o "quem recebe o aviso", o histórico (pelo Msgs) e a lixeira em lote. A barra é a da
// Financeiro › Contas: Busca | Plataforma ▾ | Contas ▾ | Origem ▾ | Status ▾ | Data ▾ | Layout ▾ |
// Excel | Atualizar | + Incluir e, à direita, Selecionar todos | lixeira. 11 colunas sem cores; o
// clique na linha abre a conversa inteira (ChamadoConversa.vue) no lugar do Raio-X.
// Para o Gerente (M-823): `origens` = lista fixa (manda origens=a,b; sem o Origem ▾; com uma só, a
// coluna Origem sai); `modo="gerente"` = sem o cabeçalho e sem a aba IA; `origensAbrir` = as
// origens do "+ Incluir" (uma = fixa; várias = só elas).
const props = defineProps<{
  origens?: string[]
  modo?: 'gerente'
  origensAbrir?: string[]
}>()
const ehGerente = computed(() => props.modo === 'gerente')

// Aba "Chamados" (Pós-venda): centraliza os chamados abertos nas plataformas.
// O sim/não "monitoramento" saiu em 15/09 (Eduardo): o robô acompanha TODO
// chamado de API do ML e fecha sozinho quando o claim encerra — nada a marcar.
// 19/09 (Vinicius, Chamados v2): o Status diz QUEM está com a bola. M-821: Humano, Robô,
// Plataforma e Encerrado (lib/chamadosTela.ts); "Concluído" não aparece mais — o fechado de vez
// também é "Encerrado". No histórico ficou a "instrução pro robô": recado que não vai pra
// plataforma — o robô lê na próxima passada.

type Origem =
  | 'margem' | 'logistica' | 'devolucao' | 'vendas' | 'melhor_envio'
  | 'atendimento' | 'estoque' | 'conciliacao' | 'contas' | 'marketing' | 'juridico'
type Canal = 'api' | 'robo' | 'manual'

// As origens que uma PESSOA escolhe ao abrir o chamado (models.chamado.ORIGENS_MANUAIS).
// M-819 (12/12/2026): + Atendimento, Estoque, Conciliação, Contas, Marketing e Jurídico.
const ORIGENS: { value: Origem; label: string }[] = [
  { value: 'margem', label: 'Margem' },
  { value: 'logistica', label: 'Logística' },
  { value: 'devolucao', label: 'Devolução' },
  { value: 'vendas', label: 'Vendas' },
  { value: 'atendimento', label: 'Atendimento' },
  { value: 'estoque', label: 'Estoque' },
  { value: 'conciliacao', label: 'Conciliação' },
  { value: 'contas', label: 'Contas' },
  { value: 'marketing', label: 'Marketing' },
  { value: 'juridico', label: 'Jurídico' },
]
// 13/11: atendimento do Melhor Envio entra sozinho (leitura pela API) — aparece no
// filtro e no rótulo, mas não é origem de chamado criado à mão.
const ORIGENS_TODAS: { value: Origem; label: string }[] = [...ORIGENS, { value: 'melhor_envio', label: 'Melhor Envio' }]
const CANAIS: { value: Canal; label: string; hint: string }[] = [
  { value: 'manual', label: 'manual', hint: 'só registra no histórico' },
  // 17/09: era "API ML" — aparecia assim em linha de TikTok/Shopee e confundia.
  { value: 'api', label: 'API', hint: 'mediação/disputa pela API da plataforma (ML, Shopee, TikTok)' },
  { value: 'robo', label: 'robô', hint: 'formulário/protocolo — fila do robô' },
]
// Ao encerrar: Logística → Resolvido ou Perdimento (célula M2 da planilha) aparecem primeiro.
const FECHAMENTO: Partial<Record<Origem, string[]>> = { logistica: ['Resolvido', 'Perdimento'] }
// O porquê do status (`status_aba_motivo`) fica só na dica da célula.
function statusTitle(row: ChamadoRow): string {
  const s = STATUS_TELA.find((x) => x.valor === statusDaLinha(row))
  const rotulo = rotuloStatus(row)
  return row.status_aba_motivo ? `${rotulo} — ${row.status_aba_motivo}` : s ? `${rotulo} — ${s.dica}` : rotulo
}
// 28/09 (Vinicius): "ml" e "mercado livre" são a mesma plataforma — a coluna
// guarda como cada caminho gravou; a tela mostra um nome só (o filtro também).
// M-771 (11/12/2026): a chave é o CÓDIGO do cadastro de Plataforma (Cadastros › Contas) — a mesma
// do servidor (services/chamados.py, plataforma_canonica): o código, os apelidos de hoje e o Nome do
// cadastro. Não reconhecido: como antes (minúsculas, sem os espaços das pontas, com os do meio:
// 'melhor envio'). O que APARECE é o Nome do cadastro (`rotuloPlataforma`); nada gravado muda.
const cadastroPlataformas = usePlataformas()
const APELIDOS_PLATAFORMA: Record<string, string> = {
  'mercado livre': 'ml', mercadolivre: 'ml', meli: 'ml',
  'tik tok': 'tiktok', 'tiktok shop': 'tiktok',
}
const chavePlataforma = (t: string) => t.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().split(/\s+/).filter(Boolean).join(' ')
function nomePlataforma(p: string | null | undefined): string {
  const k = (p || '').trim().toLowerCase()
  if (!k) return k
  const lista = cadastroPlataformas.lista()
  if (lista.some((x) => x.codigo === k)) return k
  if (APELIDOS_PLATAFORMA[k]) return APELIDOS_PLATAFORMA[k]
  const chave = chavePlataforma(k)
  return lista.find((x) => chavePlataforma(x.codigo) === chave || chavePlataforma(x.nome) === chave)?.codigo ?? k
}
// O que aparece: o Nome do cadastro; fora dele, o texto de hoje ('Melhor Envio' não é marketplace e
// fica fixo; o resto, a chave como vinha).
const FORA_DO_CADASTRO: Record<string, string> = { 'melhor envio': 'Melhor Envio' }
function rotuloPlataforma(p: string | null | undefined): string {
  const k = nomePlataforma(p)
  if (!k) return k
  return cadastroPlataformas.nome(k, FORA_DO_CADASTRO[k] ?? k)
}
// M-1028 (Prévia 180, 17/12/2026): o Bling está saindo — o pedido aparece pelo nº NA PLATAFORMA,
// com o símbolo da plataforma na tela. Em texto puro (confirm, aviso), o Nome do cadastro no lugar
// do símbolo: "Shopee 2612162AWPSD54". Sem o nº da plataforma, o nº de hoje ("314711"), sem a
// palavra Bling. As chaves (rotas, POST, comparações, agrupamentos) seguem pelo nº do Bling.
type PedidoDoChamado = { pedido_bling: string | null; pedido_marketplace: string | null; plataforma: string | null }
function pedidoEmTexto(r: PedidoDoChamado): string {
  const mkt = (r.pedido_marketplace || '').trim()
  if (mkt) return [rotuloPlataforma(r.plataforma), mkt].filter(Boolean).join(' ')
  return (r.pedido_bling || '').trim()
}
// Quem falou por último, pra coluna Última ação: "nós · robô" / "plataforma · Shopee".
function quemRespondeu(row: ChamadoRow): string {
  return quemFalou(row, row.ultima_resposta_direcao, row.ultima_resposta_autor)
}
function quemFalou(row: ChamadoRow, direcao: string | null | undefined, autorNome: string | null | undefined): string {
  const autor = (autorNome || '').trim()
  if (direcao === 'recebida') {
    const plat = autor && autor !== 'monitor' ? autor : (rotuloPlataforma(row.plataforma) || 'plataforma').toUpperCase()
    return `plataforma · ${plat}`
  }
  // 24/09: o cérebro virou "IA de Chamado" (a resposta que ela decide sai assinada "cérebro")
  const nos = autor === 'cérebro' || autor === 'IA de Chamado' ? 'IA de Chamado' : autor.startsWith('robô') ? 'robô' : autor === 'sistema' ? 'automático' : autor || 'nós'
  return `nós · ${nos}`
}

type Anexo = { id: string; mensagem_id: string | null; filename: string; content_type: string; size_bytes: number; created_at: string }
type Mensagem = {
  id: string
  chamado_id: string
  direcao: 'enviada' | 'recebida' | 'sistema'
  tipo: string
  texto: string
  canal: string
  status: 'registrada' | 'pendente' | 'enviada' | 'falhou'
  erro: string | null
  autor_nome: string | null
  enviada_at: string | null
  created_at: string
  anexos: Anexo[]
  // 24/09: decisão da IA de Chamado — recebe ✓/✗ no próprio histórico
  da_ia?: boolean
  avaliacao_ia?: AvaliacaoIa | null
  // M-821 item 6 (servidor, M-819): quem falou (plataforma | robo | humano) e se é fala da
  // conversa (a mesma regra da coluna Msgs) — o painel da conversa mostra só essas.
  quem?: 'plataforma' | 'robo' | 'humano' | null
  na_conversa?: boolean
}
type AvaliacaoIa = { certo: boolean; correcao: string | null; autor: string | null; quando: string }
type ChamadoRow = {
  id: string
  data: string | null
  pedido_bling: string | null
  pedido_marketplace: string | null
  plataforma: string | null
  conta: string | null
  produto: string | null
  sku: string | null
  status_bling: string | null
  status_bling_atual: string | null
  origem: Origem
  origem_ref: string | null
  chamado: string | null
  chamado_url: string | null
  // 25/09 (294571): consulta aberta à mão no Portal de Atendimento da Shopee — o
  // executor de leitura lê lá também (além da devolução em `chamado`).
  consulta_portal?: string | null
  canal: Canal
  // 22/09: o protocolo veio da TELA (o robô abriu no Seller Center) — nenhuma API
  // responde por ele; quem lê é o robô de leitura.
  chamado_de_tela: boolean
  leitura_robo_at: string | null
  alterar_status_bling: string | null
  // Resultado do chamado em R$ — coluna "Valor" do Controle: positivo = lucro,
  // negativo = prejuízo (Eduardo 15/09). Obrigatório ao resolver.
  valor_recuperado: number | null
  auto_ligada: boolean
  auto_dias: number | null
  auto_mensagem: string | null
  auto_ultimo_envio_at: string | null
  auto_proximo_envio_at: string | null
  resolvido: boolean
  resolvido_at: string | null
  observacao: string | null
  // 09/11: equipes de vendas que veem o chamado (Londres / Israel / Marrocos).
  equipes?: string[]
  created_at: string
  updated_at: string
  mensagens_total: number
  ultima_mensagem_at: string | null
  // Coluna Status: código (STATUS_ABA) + desde quando; oficial da API ou derivado do histórico.
  status_plataforma: string | null
  status_plataforma_at: string | null
  status_aba: string | null
  status_aba_at: string | null
  status_aba_motivo?: string | null
  // 19/09 (Chamados v2): custo do produto (soma preco_custo × qtd do pedido no
  // Bling) só pra ver na janela Resolver; sugestão de resultado do robô/plataforma
  // (o humano confirma ao fechar); instrução pendente pro robô (texto).
  custo_produto?: number | string | null
  custo_detalhe?: string | null
  valor_sugerido?: number | string | null
  instrucao_pendente?: string | null
  // Última FALA real (nossa ou da plataforma) — a Revisão usa.
  ultima_resposta_at: string | null
  ultima_resposta_direcao: 'enviada' | 'recebida' | null
  ultima_resposta_autor: string | null
  // 09/11/2026: coluna Última ação — a fala, a instrução de pessoa ou o que a IA de
  // Chamado FEZ na tela (abrir SAFE-T, responder…); a conferência sem novidade não conta.
  ultima_acao_at?: string | null
  ultima_acao_tipo?: 'plataforma' | 'nos' | 'ia' | 'instrucao' | null
  ultima_acao_autor?: string | null
  ultima_acao_resumo?: string | null
  // M-819 (servidor, 12/12/2026): o cliente do pedido, as falas da conversa (coluna Msgs), quem
  // fez a última ação (coluna Atualização) e a conta como está em Cadastros › Contas.
  cliente?: string | null
  mensagens_conversa?: number
  ultima_acao_quem?: 'plataforma' | 'robo' | 'humano' | null
  conta_nome?: string | null
  conta_arquivada?: boolean
  anexos_auto: Anexo[]
} & RevisaoCampos
type Page = { items: ChamadoRow[]; total: number; limit: number; offset: number; plataformas: string[]; contas: string[]; plataforma_totais?: Record<string, number>; pode_encerrar?: boolean }
type Lookup = {
  data: string | null
  pedido_bling: string | null
  pedido_marketplace: string | null
  plataforma: string | null
  conta: string | null
  produto: string | null
  sku: string | null
  status_bling: string | null
}
type Draft = Lookup & { origem: Origem | ''; canal: Canal; chamado: string; chamado_url: string; observacao: string }

// 21/09 (Vinicius): janela "Excluir chamado" — a prévia do que vai junto (desde a M-564,
// 06/12/2026, o "só conferir" de POST /api/chamados/excluir-varios: a mesma prévia de hoje).
type ExclusaoLancamento = {
  id: string
  sku: string | null
  produtos: string | null
  condicao_produto: string | null
  motivo_devolucao: string | null
  data_devolvido_estoque: string | null
  // Resultado da entrada no Bling (15/10): ok | falhou | conferindo | sem_confirmacao | null.
  estoque_status?: string | null
  // estoque_mov_sku preenchido e não revertido → ao excluir o back dá a saída no Bling sozinho.
  estoque_estornavel: boolean
  estoque_mov_sku: string | null
  estoque_mov_qty: number | null
  // motivo dos que abrem chamado (Não recebido, Extraviado…) → já vem marcado.
  marcado_padrao: boolean
  // passou por Manutenção (e saiu): a exclusão leva junto o débito do conserto.
  manutencao?: boolean
}
type ExclusaoPreview = {
  chamado_id: string
  pedido_bling: string | null
  plataforma: string | null
  status_bling_atual: string | null
  exige_situacao: boolean
  // a disputa/revisão JÁ foi aberta na plataforma — excluir aqui não cancela lá.
  abertura_enviada: boolean
  pode_excluir_lancamentos: boolean
  lancamentos: ExclusaoLancamento[]
}

// M-821: 500 por página (o máximo da rota). Status, Data, a caixinha dos marcados e o Filtrar do
// Layout valem na página carregada; com mais páginas, a tela avisa.
const PAGE_SIZE = 500

const { api } = useApi()
const toasts = useToasts()
const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'admin')
const canEdit = useCan('chamados', 'edit')
// 30/09: aviso da IA de Chamado parada em "não sou robô"/login vai pro Cairo —
// ele também vê quem recebe. Desde a tarefa 16 (F2/C9d) o botão é atalho de
// Cadastros › Envios Threema: escolher quem recebe, só admin, lá. Espelho do
// backend: _EMAILS_EXTRAS["chamados_ia"] em routers/informar.py (a porta do
// "quem recebe" leve).
const AVISO_IA_USERS = ['sa.geral@tutamail.com']
const podeAvisoIa = computed(() => {
  const email = (auth.user?.email || '').trim().toLowerCase()
  return isAdmin.value || (!!email && AVISO_IA_USERS.includes(email))
})
const avisoIaCfgOpen = ref(false)
const canDelete = useCan('chamados', 'delete')
// 16/12/2026: a subaba IA de Chamado tem a caixinha dela no grupo (antes ia junto com Chamados).
const veIa = useCan('chamados_ia', 'view')
const editaIa = useCan('chamados_ia', 'edit')
// 11/11/2026 (Vinicius): "somente eu consigo encerrar". Vem da lista (`pode_encerrar`:
// edita e vê todas as lojas). M-821: sem ele, o painel não mostra o Encerrar.
const podeEncerrar = ref(false)
const canConciliacao = useCan('conciliacao', 'view')

const items = ref<ChamadoRow[]>([])
const total = ref(0)
const plataformas = ref<string[]>([])
const plataformaTotais = ref<Record<string, number>>({})
const contas = ref<string[]>([])
const situacoes = ref<string[]>([])
const page = ref(1)
const loading = ref(false)
const error = ref<string | null>(null)

const search = ref('')
// Origem ▾ (vai ao servidor em `origens=a,b`): as DESMARCADAS (nada desmarcado = todas). Com a
// lista fixa do Gerente (`origens`), o botão não aparece e vale a lista dele.
const origensDesmarcadas = ref<Origem[]>([])
const plataformaFilter = ref<'all' | string>('all')
// Filtro por conta (Eduardo 15/09: "ex. ML Aguiar 2") — a lista segue a plataforma.
const contaFilter = ref<'all' | string>('all')
// Status ▾: os marcados. Abre com Humano, Robô e Plataforma; com Encerrado, a lista pede também os
// fechados de vez (mostrar=todos).
const statusMarcados = ref<StatusTela[]>([...STATUS_AO_ABRIR])
const mostrar = computed(() => mostrarDoStatus(statusMarcados.value))
// Data ▾ (uma escolha) — na página carregada, pela coluna Data.
const escolhaData = ref<EscolhaData>('todas')
const periodoDe = ref<string>(`${hojeISO().slice(0, 7)}-01`)
const periodoAte = ref<string>(hojeISO())
const periodoInvalido = computed(() => escolhaData.value === 'periodo' && (!periodoDe.value || !periodoAte.value || periodoDe.value > periodoAte.value))
const intervaloData = computed(() => intervaloDaData(escolhaData.value, hojeISO(), periodoDe.value, periodoAte.value))
function escolherData(e: EscolhaData, ev?: Event) {
  // A caixa marcada não desmarca sozinha: sempre há uma escolha.
  if (ev?.target) (ev.target as HTMLInputElement).checked = true
  escolhaData.value = e
}
// Só administrador: os chamados que a equipe marcou "Encerrar" na Revisão antiga (revisao_tipo
// 'encerrar'). Só lê — ninguém marca de novo; a caixinha some quando não sobra nenhum.
const soMarcadosEncerrar = ref(false)
const marcadosEncerrar = computed(() => items.value.filter((r) => !r.resolvido && r.revisao_tipo === 'encerrar'))
watch(() => marcadosEncerrar.value.length, (n) => { if (!n) soMarcadosEncerrar.value = false })
// A conversa aberta no painel da direita (por id, sobrevive ao replaceRow).
const conversaId = ref<string | null>(null)
// Aba IA de Chamado (24/09, Vinicius): `?tab=ia` abre nela. No Gerente não há a aba.
const rota = useRoute()
// M-830 (13/12/2026, Prévia 151): + a aba "Gerente" — Tarefas | Resumo da área 'chamados' (a lista PRÓPRIA, que
// começa vazia), a PRIMEIRA da fileira e só do administrador (lib/gerentes.ts, podeVerGerente; o servidor confere
// de novo). A tela continua abrindo na lista; ?tab=gerente (o link do sino: &gerente=resumo) abre no Gerente. No
// modo 'gerente' (a sub-aba Chamados dos outros Gerentes) não há fileira, nem esta aba.
type AbaChamados = 'gerente' | 'chamados' | 'ia'
const veGerente = computed(() => !ehGerente.value && podeVerGerente(auth.user, 'chamados'))
function tabDaRota(): AbaChamados {
  if (ehGerente.value) return 'chamados'
  if (rota.query.tab === 'ia' && veIa.value) return 'ia'
  if (rota.query.tab === 'gerente' && veGerente.value) return 'gerente'
  return 'chamados'
}
const tab = ref<AbaChamados>(tabDaRota())
// Marco 14/12/2026: o Gerente da Chamados abre em "Casos" (o que o Gerente de Chamados responderia).
const gerenteAba = ref(typeof rota.query.gerente === 'string' ? rota.query.gerente : 'casos')
// M-830: a aba vai para o endereço (?tab=, e o ?gerente= com o Gerente aberto, para quem o vê), para o F5 e o link do
// sino voltarem ao lugar, como no Jurídico. M-966 (16/12/2026): para todos, porque o Local do Histórico sai do endereço.
const roteador = useRouter()
watch([tab, gerenteAba], ([t, g]) => {
  if (ehGerente.value) return
  const query: Record<string, any> = { ...rota.query }
  if (t === 'chamados') delete query.tab
  else query.tab = t
  if (t === 'gerente') query.gerente = g
  else delete query.gerente
  if (query.tab === rota.query.tab && query.gerente === rota.query.gerente) return
  void roteador.replace({ query })
})
// O endereço muda com a tela aberta (o sino do Resumo da Chamados): abre a aba e a sub-aba pedidas.
watch(() => [rota.query.tab, rota.query.gerente], ([t, g]) => {
  if (ehGerente.value) return
  if (t === 'gerente') {
    if (!veGerente.value) return
    tab.value = 'gerente'
    if (typeof g === 'string') gerenteAba.value = g
  } else if (t === 'ia') { if (veIa.value) tab.value = 'ia' }
  else if (t === undefined) tab.value = 'chamados'
})
// M-827 (13/12/2026): a fileira de subabas embaixo do título, num lugar só; a M-830 põe o "Gerente" na frente.
const ABAS_CHAMADOS = computed<ReadonlyArray<{ chave: AbaChamados; rotulo: string }>>(() => [
  ...(veGerente.value ? [{ chave: 'gerente' as const, rotulo: 'Gerente' }] : []),
  { chave: 'chamados', rotulo: 'Chamados' },
  ...(veIa.value ? [{ chave: 'ia' as const, rotulo: 'IA de Chamado' }] : []),
])

// Chegando com ?search=... (link da coluna Chamado em Devoluções): abre já
// filtrado pelo pedido e com os 4 Status — sem isso um chamado encerrado
// ficaria escondido.
const _searchQuery = ehGerente.value ? undefined : rota.query.search
if (typeof _searchQuery === 'string' && _searchQuery.trim()) {
  search.value = _searchQuery.trim()
  statusMarcados.value = [...STATUS_TODOS]
}
// Marco 14/12/2026: o link do pedido na "Casos" do Gerente aponta para esta mesma página (?search=), que não
// monta de novo: o endereço mudando com a tela aberta filtra igual a quem chega de fora e vai para a aba Chamados.
watch(() => rota.query.search, (s) => {
  if (ehGerente.value || typeof s !== 'string' || !s.trim()) return
  search.value = s.trim()
  statusMarcados.value = [...STATUS_TODOS]
  tab.value = 'chamados'
})

const addOpen = ref(false)
const lookupPedido = ref('')
const lookupLoading = ref(false)
const lookupError = ref<string | null>(null)
const draft = ref<Draft | null>(null)
const creating = ref(false)

const busy = ref<Set<string>>(new Set())
const rowSaveQueue = new Map<string, Promise<void>>()

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))

// ----------------------------------------------------------------- origens (Origem ▾ e Incluir)
const MANUAIS = new Set<string>(ORIGENS.map((o) => o.value))
const TODAS_ORIGENS = new Set<string>(ORIGENS_TODAS.map((o) => o.value))
// As origens que vão ao servidor: a lista fixa do Gerente (nunca "todas" quando nenhuma vale) ou as
// marcadas no Origem ▾; null = sem filtro.
const origensDaLista = computed<string | null>(() => {
  if (props.origens) return props.origens.filter((o) => TODAS_ORIGENS.has(o)).join(',')
  if (!origensDesmarcadas.value.length) return null
  return ORIGENS_TODAS.filter((o) => !origensDesmarcadas.value.includes(o.value)).map((o) => o.value).join(',')
})
function marcarOrigem(o: Origem, sim: boolean) {
  const resto = origensDesmarcadas.value.filter((x) => x !== o)
  origensDesmarcadas.value = sim ? resto : [...resto, o]
}
// "+ Incluir": as origens que a pessoa escolhe aqui (Gerente: só as da área; uma = fixa).
const origensDoIncluir = computed(() => {
  if (!props.origensAbrir) return ORIGENS
  return ORIGENS.filter((o) => props.origensAbrir!.includes(o.value))
})
const origemFixaDoIncluir = computed<Origem | ''>(() => (origensDoIncluir.value.length === 1 ? origensDoIncluir.value[0].value : ''))
const podeIncluir = computed(() => canEdit.value && origensDoIncluir.value.length > 0)

// ----------------------------------------------------------------- Plataforma ▾ e Contas ▾
// M-771 (11/12/2026): a chave é o código (o servidor manda as opções e os totais por código); o
// rótulo é o Nome do cadastro. Ordem: a do cadastro, depois o Melhor Envio, depois o que está fora.
const plataformaOpcoes = computed(() => {
  const totais = plataformaTotais.value
  const posicao = (p: string): [number, number] => {
    const k = nomePlataforma(p)
    const ordem = cadastroPlataformas.ordem(k)
    return ordem < 9999 ? [0, ordem] : k === 'melhor envio' ? [1, 0] : [2, 0]
  }
  return plataformas.value
    .filter((p) => (totais[p] || 0) > 0 || p === plataformaFilter.value)
    .map((p) => ({ value: p, label: rotuloPlataforma(p), n: totais[p] || 0 }))
    .sort((a, b) => { const [fa, oa] = posicao(a.value); const [fb, ob] = posicao(b.value); return fa - fb || oa - ob })
})
const plataformaTotal = computed(() => Object.values(plataformaTotais.value).reduce((s, n) => s + n, 0))
// Contas ▾: as contas que o servidor mandou, com o "procurar" do menu.
const contaBusca = ref('')
const contasDoMenu = computed(() => {
  const q = contaBusca.value.trim().toLowerCase()
  return q ? contas.value.filter((c) => c.toLowerCase().includes(q)) : contas.value
})
// O botão do menu fica azul quando o filtro dele está ligado (o molde da Financeiro › Contas).
const CLS_FILTRO_LIGADO = 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground'

// ----------------------------------------------------------------- Status ▾
function marcarStatus(s: StatusTela, sim: boolean) {
  const resto = statusMarcados.value.filter((x) => x !== s)
  statusMarcados.value = sim ? STATUS_TODOS.filter((x) => resto.includes(x) || x === s) : resto
}
const statusLigado = computed(() => statusFiltraNaPagina(statusMarcados.value))
// Os 3 de quando a tela abre (Humano, Robô, Plataforma): o botão não acende.
const statusNoPadrao = computed(() => statusMarcados.value.length === STATUS_AO_ABRIR.length && STATUS_AO_ABRIR.every((s) => statusMarcados.value.includes(s)))

// ----------------------------------------------------------------- Layout ▾ (colunas, ordem, Filtrar)
function origemLabel(o: string | null | undefined): string {
  return ORIGENS_TODAS.find((x) => x.value === o)?.label || o || ''
}
const ROTULOS: Rotulos = { plataforma: (p) => rotuloPlataforma(p), origem: (o) => origemLabel(o) }
// No Gerente com uma origem só, a coluna Origem sai (todas as linhas teriam a mesma).
const colunasDaTela = computed(() => (props.origens && props.origens.length === 1 ? COLUNAS.filter((c) => c.chave !== 'origem') : COLUNAS))
const ordem = useOrdemColunas(colunasDaTela, { chave: ehGerente.value ? null : 'chamados.colunasOrdem' })
const colunasOrdenadas = ordem.lista
const colunasOcultas = ref<string[]>([])
const CHAVE_OCULTAS = 'chamados.colunasOcultas'
onMounted(() => {
  if (ehGerente.value) return
  try {
    const guardadas = (localStorage.getItem(CHAVE_OCULTAS) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
  } catch { /* sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try { localStorage.setItem(CHAVE_OCULTAS, v.join(',')) } catch { /* só nesta visita */ }
  })
})
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))
// O Filtrar guarda as caixas DESMARCADAS de cada coluna (tudo marcado = sem filtro).
const filtros = reactive<Record<string, string[]>>({})
const opcoesLayout = computed(() => Object.fromEntries(
  colunasDaTela.value.map((c) => [c.chave, opcoesDaColuna(items.value, c.chave, ROTULOS)]),
) as Record<string, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
const filtroLayoutLigado = computed(() => colunasDaTela.value.some((c) => caixasLigado(filtros[c.chave], opcoesLayout.value[c.chave] ?? [])))

// As linhas à vista: Status (ou a caixinha dos marcados para encerrar, que mostra todos eles),
// Data e o Filtrar de cada coluna — tudo na página carregada.
const visiveis = computed(() => {
  const i = intervaloData.value
  return items.value.filter((r) => {
    if (soMarcadosEncerrar.value) {
      if (r.resolvido || r.revisao_tipo !== 'encerrar') return false
    } else {
      const s = statusDaLinha(r)
      if (!s || !statusMarcados.value.includes(s)) return false
    }
    if (!passaData(r.data, i)) return false
    return colunasDaTela.value.every((c) => passaFiltro(r, c.chave, filtros[c.chave], ROTULOS))
  })
})
// Os filtros que valem só na página carregada (o total do servidor não sabe deles).
const filtroNaPagina = computed(() => statusLigado.value || soMarcadosEncerrar.value || escolhaData.value !== 'todas' || filtroLayoutLigado.value)
function limparFiltros() {
  search.value = ''
  origensDesmarcadas.value = []
  plataformaFilter.value = 'all'
  contaFilter.value = 'all'
  statusMarcados.value = [...STATUS_AO_ABRIR]
  escolhaData.value = 'todas'
  soMarcadosEncerrar.value = false
  for (const k of Object.keys(filtros)) delete filtros[k]
}

// ----------------------------------------------------------------- Excel
function exportarExcel() {
  if (!visiveis.value.length) return
  const bytes = gerarXlsx(linhasExcel(visiveis.value, colunasVisiveis.value, ROTULOS), 'Chamados')
  const url = URL.createObjectURL(new Blob([bytes as BlobPart], { type: TIPO_XLSX }))
  const a = document.createElement('a')
  a.href = url
  a.download = nomeArquivoExcel(hojeISO())
  a.click()
  URL.revokeObjectURL(url)
}

// ----------------------------------------------------------------- copiar o pedido marketplace
// Cairo 06/11: usam esse número pra procurar. O ícone é o "copiar" do ERP (chrome.js).
const ICONE_COPIAR = 'M9 9h11v11H9zM5 15H4V4h11v1'
async function copiarPedido(row: ChamadoRow) {
  const numero = (row.pedido_marketplace || '').trim()
  if (!numero) return
  try {
    await navigator.clipboard.writeText(numero)
    toasts.success('Pedido copiado', numero)
  } catch {
    window.prompt('Pedido marketplace', numero)
  }
}

// ----------------------------------------------------------------- a conversa (painel da direita)
const conversaRow = computed(() => items.value.find((r) => r.id === conversaId.value) || null)
// M-1029 (Prévia 180): a Conversa recebe a plataforma já pelo CÓDIGO (o símbolo no título).
const conversaLinha = computed(() => (conversaRow.value ? { ...conversaRow.value, plataforma: nomePlataforma(conversaRow.value.plataforma) } : null))
const conversa = reactive({ id: null as string | null, mensagens: [] as Mensagem[], carregando: false, erro: null as string | null })
async function carregarConversa(id: string) {
  conversa.id = id
  conversa.carregando = true
  conversa.erro = null
  try {
    const msgs = await api<Mensagem[]>(`/api/chamados/${id}/mensagens`)
    if (conversa.id === id) conversa.mensagens = msgs
  } catch (e: any) {
    if (conversa.id === id) { conversa.mensagens = []; conversa.erro = apiError(e) }
  } finally {
    if (conversa.id === id) conversa.carregando = false
  }
}
function abrirConversa(row: ChamadoRow) {
  if (conversaId.value === row.id) {
    conversaId.value = null
    return
  }
  conversaId.value = row.id
  conversa.mensagens = []
  void carregarConversa(row.id)
}
function resumoDaConversa(row: ChamadoRow): string {
  return [rotuloPlataforma(row.plataforma), row.conta_nome || row.conta, origemLabel(row.origem), rotuloStatus(row)].filter(Boolean).join(' · ')
}

// ----------------------------------------------------------------- botão Atualizar
// 09/11/2026 (Vinicius): o Recarregar "não fazia nada" (só relia a lista, sem aviso)
// e virou Atualizar: pede às plataformas, pela API, a leitura de todos os chamados (a
// passada que o robô faz de hora em hora no :25), espera terminar, recarrega a lista
// e diz ao lado o que mudou. Uma leitura a cada 15 min pra empresa inteira: quem clica
// nesse tempo acompanha a que já foi pedida. Casos de TELA ficam com o robô de leitura
// (abrir dezenas de sessões de loja seguidas é risco de bloqueio da conta).
type AtualizarPedido = { enfileirado: boolean; job_id: string | null; pedido_em: string | null; por: string | null; pode_atualizar_em: string | null }
type AtualizarAndamento = { status: string; resumo?: Record<string, number> | null }
const atualizando = ref(false)
const atualizadoTexto = ref('')
let atualizarTimer: ReturnType<typeof setTimeout> | null = null
onBeforeUnmount(() => { if (atualizarTimer) clearTimeout(atualizarTimer) })

function horaSP(d: Date | string | null | undefined): string {
  if (!d) return ''
  return new Date(d).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit', timeZone: 'America/Sao_Paulo' })
}
function qtd(n: number, um: string, varios: string): string {
  return `${n} ${n === 1 ? um : varios}`
}
async function recarregarLista() {
  await load()
}
async function esperarLeitura(jobId: string): Promise<AtualizarAndamento> {
  const limite = Date.now() + 20 * 60_000
  while (Date.now() < limite) {
    try {
      const st = await api<AtualizarAndamento>(`/api/chamados/atualizar/${encodeURIComponent(jobId)}`)
      if (['complete', 'failed', 'not_found'].includes(st.status)) return st
    } catch {
      // uma consulta que falhou não encerra a espera
    }
    await new Promise<void>((ok) => { atualizarTimer = setTimeout(ok, 3000) })
  }
  return { status: 'demorou' }
}
function textoDaLeitura(p: AtualizarPedido, st: AtualizarAndamento | null): string {
  const agora = `atualizado às ${horaSP(new Date())}`
  const outra = p.enfileirado ? '' : ` · leitura pedida por ${p.por || 'alguém'} às ${horaSP(p.pedido_em)}`
  const proxima = !p.enfileirado && p.pode_atualizar_em ? ` · próxima leitura a partir das ${horaSP(p.pode_atualizar_em)}` : ''
  if (!st || st.status === 'not_found') return `${agora}${outra}${proxima}`
  if (st.status === 'failed') return `${agora} · a leitura das plataformas deu erro (a lista foi recarregada)`
  if (st.status === 'demorou') return `${agora} · a leitura das plataformas ainda não terminou`
  const r = st.resumo || {}
  if (r.pulado_ja_rodando) return `${agora} · o robô do :25 estava lendo agora mesmo`
  const partes = [
    qtd(r.verificados || 0, 'chamado lido na plataforma', 'chamados lidos na plataforma'),
    qtd(r.novos || 0, 'mensagem nova', 'mensagens novas'),
    qtd(r.encerrados || 0, 'encerrado', 'encerrados'),
  ]
  if (r.falhas) partes.push(qtd(r.falhas, 'com erro', 'com erro'))
  // 13/11: atendimentos do Melhor Envio (lidos na mesma passada).
  if (r.me_lidos || r.me_novos) {
    const falas = r.me_falas ? ` (${qtd(r.me_falas, 'mensagem nova', 'mensagens novas')})` : ''
    partes.push(`Melhor Envio: ${qtd(r.me_lidos || 0, 'atendimento lido', 'atendimentos lidos')}${falas}`)
  }
  return `${agora} · ${partes.join(' · ')}${outra}${proxima}`
}
async function atualizarTudo() {
  if (atualizando.value) return
  // M-564: o Atualizar limpa a seleção (a releitura depois de excluir não limpa).
  selecao.limpar()
  atualizando.value = true
  atualizadoTexto.value = ''
  try {
    if (!canEdit.value) {
      await recarregarLista()
      atualizadoTexto.value = `atualizado às ${horaSP(new Date())}`
      return
    }
    let pedido: AtualizarPedido
    try {
      pedido = await api<AtualizarPedido>('/api/chamados/atualizar', { method: 'POST' })
    } catch (e: any) {
      await recarregarLista()
      atualizadoTexto.value = `lista recarregada às ${horaSP(new Date())} · não consegui pedir a leitura às plataformas (${apiError(e)})`
      return
    }
    atualizadoTexto.value = 'lendo as plataformas…'
    const st = pedido.job_id ? await esperarLeitura(pedido.job_id) : null
    await recarregarLista()
    atualizadoTexto.value = textoDaLeitura(pedido, st)
  } finally {
    atualizando.value = false
  }
}

// Botão Conciliação do histórico (05/11): a Conciliação acha o pedido em todas as lojas
// da aba e vai pra loja dele — o nome da loja no chamado não é o mesmo de lá.
// M-771: a chave é o código e a aba da Conciliação é o próprio código; continuam só as 5 que têm
// aba lá.
const ABA_CONCILIACAO = new Set(['ml', 'shopee', 'tiktok', 'amazon', 'temu'])
function linkConciliacao(row: ChamadoRow) {
  const codigo = nomePlataforma(row.plataforma)
  const aba = ABA_CONCILIACAO.has(codigo) ? codigo : null
  if (!aba || !row.pedido_bling || !canConciliacao.value) return null
  return { path: '/conciliacao', query: { visao: 'pedidos', tab: aba, loja: 'todas', q: row.pedido_bling } }
}

// 09/11/2026 (era a coluna "Última ação"; M-821: a coluna Atualização mostra "dd/mm hh:mm |
// Robô/Humano/Plataforma" e isto vai na dica dela): a última coisa FEITA no caso — a plataforma
// ou nós falando, a instrução de uma pessoa ou a IA de Chamado agindo na tela.
// A coluna é estreita: "Mercado Livre" no texto (o autor gravado, ex. "Mercado Livre" ou "Bruna ·
// atendente Mercado Livre") vira o Nome do ml no cadastro (hoje "ML", como antes), na caixa em que
// veio. M-771: o Nome vem do cadastro, então renomear o ml muda a coluna junto com as abas.
function abreviarMercadoLivre(t: string): string {
  return t.replace(/mercado livre/i, (m) => {
    const nome = cadastroPlataformas.nome('ml')
    return m === m.toUpperCase() ? nome.toUpperCase() : nome
  })
}
function ultimaTexto(row: ChamadoRow): string {
  const at = row.ultima_acao_at
  if (at) {
    const quando = fmtCurto(at)
    // curto: a coluna tem ~170 px; o que a IA fez vai no balão
    if (row.ultima_acao_tipo === 'ia') return `${quando} · nós · IA`
    if (row.ultima_acao_tipo === 'instrucao') return `${quando} · instrução · ${(row.ultima_acao_autor || '').trim() || 'equipe'}`
    const direcao = row.ultima_acao_tipo === 'plataforma' ? 'recebida' : 'enviada'
    return `${quando} · ${abreviarMercadoLivre(quemFalou(row, direcao, row.ultima_acao_autor))}`
  }
  if (row.ultima_resposta_at) return `${fmtCurto(row.ultima_resposta_at)} · ${abreviarMercadoLivre(quemRespondeu(row))}`
  return textoAtualizacao(row) || '—'
}
// A dica da coluna Atualização: quem e o que foi feito (o começo do texto da IA ou da instrução).
function ultimaTitulo(row: ChamadoRow): string {
  const base = ultimaTexto(row)
  const resumo = (row.ultima_acao_resumo || '').trim()
  return resumo ? `${base}\n${resumo}` : base
}

const sheetInputClass = 'h-7 w-full rounded-none border-0 bg-transparent px-1 text-xs focus:bg-background focus:outline-none focus:ring-1 focus:ring-primary disabled:cursor-default disabled:opacity-70'
const sheetSelectClass = `${sheetInputClass} cursor-pointer`

const ERROS: Record<string, string> = {
  estoque_conferindo: 'a entrada no estoque de um desses lançamentos ainda está sendo conferida — espere até 10 min',
  estoque_estorno_sem_confirmacao: 'o estorno de um desses lançamentos pode já ter saído do estoque — confira o extrato e use "Estorno já saiu" em Devoluções antes de excluir',
  chamado_not_found: 'chamado não encontrado',
  chamado_pedido_nao_encontrado: 'pedido não encontrado no DaVinci',
  chamado_mensagem_vazia: 'digite a mensagem',
  chamado_anexo_tipo_invalido: 'anexo precisa ser imagem (png/jpg/webp/gif)',
  chamado_anexo_muito_grande: 'imagem acima de 8 MB',
  chamado_sem_numero: 'informe o nº do chamado antes de enviar pela API',
  chamado_nao_ml: 'fora da devolução, a réplica pela API só existe no Mercado Livre — em Shopee/TikTok responda pelo Seller Center (canal robô ou manual)',
  chamado_sem_integracao_ml: 'conta sem integração ML no DaVinci',
  chamado_encerrado: 'o chamado já está encerrado no Mercado Livre',
  chamado_sem_acao: 'o ML não permite mensagem nesse chamado agora',
  chamado_sem_pedido_bling: 'linha sem número do pedido',
  chamado_pedido_bling_nao_achado: 'pedido não encontrado no DaVinci',
  chamado_status_bling_desconhecido: 'situação do pedido desconhecida',
  chamado_sem_integracao_bling: 'sem integração para mudar a situação do pedido',
  chamado_status_bling_erro: 'a mudança da situação do pedido foi recusada',
  // M-820: valor e situação são opcionais ao encerrar; os códigos ficam para o servidor de antes.
  chamado_valor_obrigatorio: 'informe o valor do chamado (lucro ou prejuízo)',
  chamado_situacao_obrigatoria: 'escolha a nova situação do pedido',
  // 11/11 (Vinicius): quem tem equipe não encerra; quem vê todas as lojas encerra.
  chamado_encerrar_so_sem_equipe: 'Só quem não tem equipe encerra o chamado',
  // 19/09: instrução não entra em chamado encerrado de vez — a pessoa reabre antes.
  chamado_concluido: 'chamado encerrado — reabra para instruir o robô',
  chamado_mensagem_abertura: 'a abertura do chamado não pode sair do histórico — sem ela o sistema para de acompanhar',
  chamado_mensagem_na_fila: 'o robô está enviando essa mensagem agora — espere terminar',
  chamado_mensagem_not_found: 'essa mensagem já tinha sido excluída',
  // 21/09 (Vinicius): janela "Excluir chamado" (chamado + lançamentos de devolução).
  devolucoes_delete_forbidden: 'sem permissão pra excluir lançamentos de devolução',
  devolucao_fora_do_pedido: 'lançamento escolhido não é deste pedido — feche e abra a janela de novo',
  // abertura automática de devolução no ML (services/chamados_devolucao)
  devolucao_sem_foto: 'aguardando foto na tela Devoluções',
  return_review_indisponivel: 'ML ainda não liberou a revisão da devolução (tenta a cada hora)',
  devolucao_sem_claim: 'sem devolução aberta no ML pra esse pedido (tenta a cada hora)',
  devolucao_sem_return: 'o comprador não abriu devolução na plataforma pra esse pedido (tenta a cada hora)',
  devolucao_sem_pedido_marketplace: 'devolução sem nº do pedido do ML',
  devolucao_prazo_esgotado: 'ficou 45 dias pendente — abrir na mão',
  devolucao_nao_encontrada: 'lançamento da devolução não encontrado',
  tiktok_aguardando_pacote: 'TikTok ainda não liberou a recusa do pacote (tenta a cada hora)',
  tiktok_recusa_bloqueada: 'TikTok ainda não aceita recusar o pacote (em trânsito) — o robô tenta a cada hora; perto do prazo, recusar ou pedir prorrogação na Central do Vendedor',
  tiktok_arbitragem: 'em arbitragem na TikTok',
  tiktok_quick_refund: 'TikTok já reembolsou (quick refund) — só apelação no Seller Center',
  tiktok_ja_recusada: 'já recusada na TikTok (recusa feita no Seller Center — veja o histórico)',
  tiktok_devolucao_encerrada: 'devolução já encerrada na TikTok (reembolsada/decidida) — nada mais a abrir pela API',
  ml_claim_encerrada: 'reclamação já encerrada no ML — nada mais a abrir pela API (veja o histórico)',
  tiktok_motivo_indisponivel: 'TikTok não aceita esse motivo nesse estado',
  tiktok_reembolso_ja_contestado: 'só reembolso já contestado na TikTok — foto/vídeo agora só pela Central do Vendedor (apelação / quando ela pedir prova)',
  tiktok_reembolso_nao_pendente: 'o só reembolso já saiu de pendente na TikTok (veja o desfecho no histórico)',
  tiktok_reembolso_nao_encontrado: 'pedido de só reembolso não encontrado na TikTok',
  shopee_aguardando_pacote: 'Shopee ainda não liberou a disputa (tenta a cada hora)',
  shopee_ja_contestada: 'já contestada na Shopee (disputa feita no Seller Center — veja o histórico)',
  shopee_devolucao_encerrada: 'devolução já encerrada na Shopee',
  shopee_motivo_indisponivel: 'Shopee não oferece esse motivo pra essa devolução',
  shopee_sem_email: 'sem e-mail do operador pra Shopee (DEVOLUCAO_DISPUTE_EMAIL)',
  shopee_prazo_contestacao_esgotado: 'prazo da Shopee pra contestar venceu (validação do vendedor, ~3 dias após receber o pacote)',
  devolucao_motivo_sem_chamado: 'esse motivo de devolução não abre chamado (Item Incorreto saiu da lista em 07/09)',
  plataforma_sem_api_replica: 'nenhum caso esperando a nossa resposta pela API (disputa não tem API) — ficou só no histórico; responda pelo Seller Center',
  plataforma_sem_api: 'plataforma sem API — abrir na mão',
  chamado_sem_integracao_tiktok: 'conta sem integração TikTok no DaVinci',
  chamado_sem_integracao_shopee: 'conta sem integração Shopee no DaVinci',
  // 19/09: a plataforma não liberava pela API e o robô assumiu por outro caminho (Seller Center)
  substituida_pelo_robo: 'o robô assumiu por outro caminho',
  chamado_instrucao_vazia: 'digite a instrução',
  // 13/11: réplica do atendimento do Melhor Envio
  melhor_envio_sem_token: 'sem o token do Melhor Envio no DaVinci (Conciliação › Amazon › Melhor Envio)',
  melhor_envio_atendimento_encerrado: 'o atendimento já foi resolvido no Melhor Envio — abra outro no site, se precisar',
}

function apiError(e: any) {
  const detail = e?.data?.detail
  if (detail && typeof detail === 'object') {
    const code = detail.code as string | undefined
    const base = (code && ERROS[code]) || detail.message || code || e?.message || 'erro'
    return detail.erro ? `${base}: ${detail.erro}` : base
  }
  return detail || e?.message || 'erro'
}

function fmtDate(v: string | null) {
  if (!v) return '—'
  const [y, m, d] = v.split('-')
  return y && m && d ? `${d}/${m}/${y.slice(2)}` : v
}

function fmtBRL(v: number | string | null | undefined) {
  if (v === null || v === undefined || v === '') return '—'
  const n = Number(v)
  if (Number.isNaN(n)) return '—'
  return n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
}

// Coluna "Valor": positivo = lucro, negativo = prejuízo (Eduardo 15/09).
function resultadoTexto(v: number | string | null | undefined) {
  if (v === null || v === undefined || v === '') return ''
  const n = Number(v)
  if (Number.isNaN(n)) return ''
  if (n > 0) return `lucro de ${fmtBRL(n)}`
  if (n < 0) return `prejuízo de ${fmtBRL(Math.abs(n))}`
  return 'sem lucro nem prejuízo (R$ 0,00)'
}

// ─────────────────────────────────────────────────────────── conversa (chat)
// Eduardo 10/09: "coloque organizado, para ficar de fácil entendimento como se
// fosse um whatsapp". O texto que o monitor grava traz a THREAD INTEIRA colada
// (o ML repete todo o histórico a cada e-mail), então uma única mensagem virava
// um paredão ilegível. Aqui a thread é quebrada de volta em falas e cada uma
// vira um balão; falas repetidas em mensagens seguintes aparecem uma vez só.
type Bolha = {
  chave: string
  // 19/09: 'instrucao' = recado de uma pessoa pro robô (não foi pra plataforma).
  // 24/09: 'ia' = decisão da IA de Chamado (com ✓/✗).
  lado: 'nos' | 'eles' | 'sistema' | 'instrucao' | 'ia'
  autor: string
  quando: string
  texto: string
  meta: string
  status: Mensagem['status'] | null
  erro: string | null
  anexos: Anexo[]
  mensagemId?: string
  avaliacao?: AvaliacaoIa | null
  // 25/09 (lixeirinha): a mensagem de onde o balão saiu — uma mensagem com a
  // conversa colada vira vários balões, e excluir leva todos.
  origem?: { id: string; tipo: string; status: Mensagem['status']; direcao: Mensagem['direcao'] }
  // 07/10: evento que pôs o chamado em Encerrado — destacado, com a data à vista.
  encerramento?: boolean
}

// 07/10 (Vinicius, 296512: "consegue colocar no histórico 'encerrado, thatcher tirou
// o motivo'?"): os eventos de Encerrado saíam em cinza miúdo e passavam batido.
// Textos novos começam com "Encerrado: "; os outros são os já gravados.
const RE_ENCERRAMENTO = /^(Encerrado: |Motivo da devolução retirado |Plataforma encerrou o caso|Monitor: plataforma encerrou)|— chamado encerrado;/
// 13/11/2026: nota com a conversa da IA na tela (`chamados_leitura.nota_da_conversa_da_tela`)
const RE_NOTA_CONVERSA = /^Conversa n[ao] /

// "Mercado Livre" / "Você" seguido da data, do jeito que o ML escreve na página
// do caso e no corpo do e-mail.
const RE_FALA = /^[ \t]*(Você|Mercado Livre|Mercado Pago)[ \t]*\n[ \t]*(\d{1,2} de [a-zç]+(?: de \d{4})?)[ \t]*$/gim

function partirThread(texto: string): { quem: string; quando: string; corpo: string }[] {
  const t = (texto || '').replace(/\r/g, '')
  const marcas = [...t.matchAll(RE_FALA)]
  if (marcas.length < 2) return []
  const out: { quem: string; quando: string; corpo: string }[] = []
  marcas.forEach((m, i) => {
    const ini = (m.index ?? 0) + m[0].length
    const fim = i + 1 < marcas.length ? (marcas[i + 1].index ?? t.length) : t.length
    const corpo = t.slice(ini, fim).trim()
    if (corpo) out.push({ quem: m[1], quando: m[2], corpo })
  })
  return out
}

function rotuloTipo(m: Mensagem): string {
  if (m.direcao === 'sistema') return 'sistema'
  if (m.direcao === 'recebida') return m.tipo === 'analise' ? 'análise do robô' : 'plataforma'
  if (m.tipo === 'replica_auto') return 'réplica automática'
  // 17/09 (Amazon "não tem nem nexo"): nota de plataforma sem API não foi enviada a
  // ninguém — é tarefa pra equipe, não abertura.
  if (m.tipo === 'abertura' && m.erro === 'plataforma_sem_api') return 'tarefa da equipe (sem API)'
  if (m.tipo === 'abertura') return 'abertura na plataforma'
  return 'réplica'
}


function fmtDateTime(v: string | null) {
  if (!v) return '—'
  const d = new Date(v)
  if (Number.isNaN(d.getTime())) return v
  return d.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' })
}

// dd/mm hh:mm — só pra célula Status, que precisa ser estreita.
function fmtCurto(v: string | null) {
  if (!v) return ''
  const d = new Date(v)
  if (Number.isNaN(d.getTime())) return v
  const dd = String(d.getDate()).padStart(2, '0')
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const hh = String(d.getHours()).padStart(2, '0')
  const mi = String(d.getMinutes()).padStart(2, '0')
  return `${dd}/${mm} ${hh}:${mi}`
}

function anexoUrl(id: string) {
  // Relativo → o cookie de sessão vai junto no <img src>.
  return `/api/chamados/anexos/${id}`
}

function setBusy(id: string, on: boolean) {
  const s = new Set(busy.value)
  if (on) s.add(id)
  else s.delete(id)
  busy.value = s
}

function replaceRow(updated: ChamadoRow) {
  const i = items.value.findIndex((r) => r.id === updated.id)
  if (i >= 0) items.value[i] = updated
}

async function load() {
  loading.value = true
  error.value = null
  try {
    const params = new URLSearchParams()
    params.set('limit', String(PAGE_SIZE))
    params.set('offset', String((page.value - 1) * PAGE_SIZE))
    params.set('mostrar', mostrar.value)
    if (search.value.trim()) params.set('search', search.value.trim())
    if (origensDaLista.value !== null) params.set('origens', origensDaLista.value)
    if (plataformaFilter.value !== 'all') params.set('plataforma', plataformaFilter.value)
    if (contaFilter.value !== 'all') params.set('conta', contaFilter.value)
    const res = await api<Page>(`/api/chamados?${params.toString()}`)
    items.value = res.items
    total.value = res.total
    plataformas.value = res.plataformas
    plataformaTotais.value = res.plataforma_totais || {}
    contas.value = res.contas || []
    podeEncerrar.value = !!res.pode_encerrar
    // A conversa aberta acompanha a lista (Atualizar, troca de página): relê as falas.
    if (conversaId.value && res.items.some((r) => r.id === conversaId.value)) void carregarConversa(conversaId.value)
  } catch (e: any) {
    error.value = apiError(e)
  } finally {
    loading.value = false
  }
}

async function loadSituacoes() {
  try {
    const res = await api<{ nomes: string[] }>('/api/chamados/situacoes')
    situacoes.value = res.nomes
  } catch {
    situacoes.value = []
  }
}

await Promise.all([load(), loadSituacoes()])

let searchTimer: ReturnType<typeof setTimeout> | null = null
watch(search, () => {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    page.value = 1
    load()
  }, 300)
})
// Trocou a plataforma → a lista de contas muda; volta pra "todas contas".
// Registrado ANTES do watch geral pra rodar primeiro no mesmo flush (um load só).
watch(plataformaFilter, () => { contaFilter.value = 'all' })
watch([origensDaLista, plataformaFilter, contaFilter, mostrar], () => {
  page.value = 1
  load()
})
watch(page, () => load())

watch(tab, (t) => { if (t !== 'chamados') return; page.value = 1; load() })

// ----------------------------------------------------------------- novo chamado

function openAdd() {
  addOpen.value = true
  lookupPedido.value = ''
  lookupError.value = null
  draft.value = null
}

function closeAdd() {
  addOpen.value = false
  lookupPedido.value = ''
  lookupError.value = null
  draft.value = null
}

async function lookupOrder() {
  const pedido = lookupPedido.value.trim()
  if (!pedido) return
  lookupLoading.value = true
  lookupError.value = null
  draft.value = null
  try {
    const res = await api<Lookup>(`/api/chamados/pedido-lookup?${new URLSearchParams({ pedido })}`)
    draft.value = { ...res, origem: origemFixaDoIncluir.value, canal: 'manual', chamado: '', chamado_url: '', observacao: '' }
  } catch (e: any) {
    if (e?.status === 404 || e?.statusCode === 404) {
      // Não está no espelho: deixa criar na mão com o número digitado. M-1028: o nº do Bling é só
      // dígitos; com letra (ex.: 2612162AWPSD54), é o nº do pedido na plataforma.
      const soDigitos = /^\d+$/.test(pedido)
      draft.value = {
        data: null, pedido_bling: soDigitos ? pedido : null, pedido_marketplace: soDigitos ? null : pedido, plataforma: null, conta: null,
        produto: null, sku: null, status_bling: null, origem: origemFixaDoIncluir.value, canal: 'manual', chamado: '', chamado_url: '', observacao: '',
      }
      lookupError.value = 'pedido não encontrado no DaVinci — preencha os dados à mão'
    } else {
      lookupError.value = apiError(e)
    }
  } finally {
    lookupLoading.value = false
  }
}

async function createChamado() {
  const d = draft.value
  if (!d || !podeIncluir.value) return
  if (!d.origem || !origensDoIncluir.value.some((o) => o.value === d.origem)) {
    lookupError.value = 'Selecione a origem.'
    return
  }
  creating.value = true
  lookupError.value = null
  try {
    const created = await api<ChamadoRow>('/api/chamados', {
      method: 'POST',
      body: {
        origem: d.origem,
        data: d.data,
        pedido_bling: d.pedido_bling,
        pedido_marketplace: d.pedido_marketplace,
        plataforma: d.plataforma,
        conta: d.conta,
        produto: d.produto,
        sku: d.sku,
        status_bling: d.status_bling,
        canal: d.canal,
        chamado: d.chamado || null,
        chamado_url: d.chamado_url || null,
        observacao: d.observacao || null,
      },
    })
    if (page.value === 1) items.value = [created, ...items.value].slice(0, PAGE_SIZE)
    total.value += 1
    closeAdd()
    toasts.success('Chamado registrado', `Pedido ${pedidoEmTexto(created)}`)
  } catch (e: any) {
    lookupError.value = apiError(e)
  } finally {
    creating.value = false
  }
}

// ----------------------------------------------------------------- edição inline

function setRowText(row: ChamadoRow, field: 'chamado' | 'observacao', value: string) {
  row[field] = value || null
}

// `soEstes`: manda só `extra` (o servidor grava só o que veio) — o painel da conversa não mostra
// Observação/Valor/situação, então não regrava o que outra pessoa mudou nesses campos.
async function saveRow(row: ChamadoRow, extra: Record<string, unknown> = {}, soEstes = false): Promise<void> {
  if (!canEdit.value) return
  const id = row.id
  const prev = rowSaveQueue.get(id) ?? Promise.resolve()
  const next = prev
    .catch(() => undefined)
    .then(async () => {
      try {
        const updated = await api<ChamadoRow>(`/api/chamados/${encodeURIComponent(id)}`, {
          method: 'PATCH',
          body: soEstes ? extra : {
            chamado: row.chamado || null,
            canal: row.canal,
            alterar_status_bling: row.alterar_status_bling || null,
            observacao: row.observacao || null,
            valor_recuperado: row.valor_recuperado ?? null,
            ...extra,
          },
        })
        replaceRow(updated)
        error.value = null
      } catch (e: any) {
        error.value = apiError(e)
      }
    })
    .finally(() => {
      if (rowSaveQueue.get(id) === next) rowSaveQueue.delete(id)
    })
  rowSaveQueue.set(id, next)
  await next
}

// O Protocolo e o Canal do painel da conversa (o lugar onde se corrige depois de criado).
function salvarConversa(row: ChamadoRow, campos: Record<string, unknown>) {
  Object.assign(row, campos)
  saveRow(row, campos, true)
}

// Instrução pelo painel da conversa (M-821): só registra a instrução — a marca "Revisar" saiu
// com a Revisão (marcar apagaria a "encerrar" e religaria o lembrete). Devolve o erro pro campo.
async function instruir(row: ChamadoRow, texto: string): Promise<string | null> {
  try {
    const updated = await api<ChamadoRow>(`/api/chamados/${row.id}/instrucao`, { method: 'POST', body: { texto } })
    replaceRow(updated)
    toasts.success('Instrução registrada', 'O robô lê na próxima passada.')
    if (conversaId.value === row.id) void carregarConversa(row.id)
    return null
  } catch (e: any) {
    return apiError(e)
  }
}

// ----------------------------------------------------------------- histórico + réplica

const hist = reactive({
  open: false,
  row: null as ChamadoRow | null,
  loading: false,
  mensagens: [] as Mensagem[],
  texto: '',
  files: [] as File[],
  sending: false,
  erro: null as string | null,
  // 19/09: instrução pro robô — separada da réplica porque NÃO vai pra plataforma.
  instrucao: '',
  instrucaoSending: false,
  instrucaoErro: null as string | null,
})

// 15/09 (Eduardo: "preciso de todo o contexto da conversa"): a conversa COMPLETA
// da página do caso (desde a abertura na plataforma) chega numa mensagem
// `historico`. Cada fala entra na linha do tempo pela data dela, junto das notas
// e análises do DaVinci; a mensagem solta igual a uma fala (última resposta do ML,
// réplica já enviada) não aparece de novo.
const normTxt = (t: string) => (t || '').replace(/\s+/g, ' ').trim().toLowerCase()
const MESES: Record<string, number> = {
  janeiro: 0, fevereiro: 1, 'março': 2, marco: 2, abril: 3, maio: 4, junho: 5,
  julho: 6, agosto: 7, setembro: 8, outubro: 9, novembro: 10, dezembro: 11,
}
function dataDaFala(quando: string, ref: Date): number {
  const m = /(\d{1,2}) de ([a-zç]+)(?: de (\d{4}))?/i.exec(quando || '')
  const mes = m ? MESES[m[2].toLowerCase()] : undefined
  if (!m || mes === undefined) return ref.getTime()
  let ano = m[3] ? Number(m[3]) : ref.getFullYear()
  if (!m[3] && mes > ref.getMonth()) ano -= 1
  return new Date(ano, mes, Number(m[1])).getTime()
}
const RE_CAB_FALA = /^\s*(Mercado Livre|Mercado Pago|Você)\s+\d{1,2} de [a-zç]+(?: de \d{4})?\s*/i

const origemDe = (m: Mensagem): Bolha['origem'] => ({ id: m.id, tipo: m.tipo, status: m.status, direcao: m.direcao })

const bolhas = computed<Bolha[]>(() => {
  const itens: { t: number; ord: number; b: Bolha }[] = []
  const vistas = new Set<string>()
  const corposHist = new Set<string>()
  const hoje = new Date()
  let ord = 0
  const pushFala = (m: Mensagem, f: { quem: string; quando: string; corpo: string }, i: number, ultima: boolean) => {
    const chave = `${f.quem}|${f.quando}|${normTxt(f.corpo).slice(0, 120)}`
    if (vistas.has(chave)) return
    vistas.add(chave)
    itens.push({
      t: dataDaFala(f.quando, hoje),
      ord: ord++,
      b: {
        chave: `${m.id}-${i}`,
        lado: f.quem === 'Você' ? 'nos' : 'eles',
        autor: f.quem === 'Você' ? 'nós' : f.quem,
        quando: f.quando,
        texto: f.corpo,
        meta: m.tipo === 'historico' ? 'conversa na plataforma' : '',
        status: ultima ? m.status : null,
        erro: ultima ? m.erro : null,
        anexos: ultima ? m.anexos : [],
        origem: origemDe(m),
      },
    })
  }
  // 1º o histórico completo: as falas dele viram a referência de "já mostrado"
  const falasHistInteiras: string[] = []
  for (const m of hist.mensagens) {
    if (m.tipo !== 'historico') continue
    const falas = partirThread(m.texto)
    falas.forEach((f, i) => {
      corposHist.add(normTxt(f.corpo).slice(0, 100))
      falasHistInteiras.push(normTxt(f.corpo))
      pushFala(m, f, i, false)
    })
  }
  for (const m of hist.mensagens) {
    if (m.tipo === 'historico') continue
    const t = new Date(m.enviada_at || m.created_at).getTime()
    if (m.tipo === 'instrucao') {
      itens.push({
        t, ord: ord++,
        b: {
          chave: m.id, lado: 'instrucao', autor: m.autor_nome || 'nós',
          quando: fmtDateTime(m.created_at), texto: m.texto, meta: 'instrução pra IA de Chamado',
          status: null, erro: null, anexos: m.anexos, origem: origemDe(m),
        },
      })
      continue
    }
    if (m.da_ia) {
      itens.push({
        t, ord: ord++,
        b: {
          chave: m.id, lado: 'ia', autor: m.autor_nome || 'IA de Chamado',
          quando: fmtDateTime(m.created_at), texto: m.texto, meta: 'decisão',
          status: null, erro: null, anexos: m.anexos,
          mensagemId: m.id, avaliacao: m.avaliacao_ia ?? null, origem: origemDe(m),
        },
      })
      continue
    }
    if (m.direcao === 'sistema') {
      itens.push({
        t, ord: ord++,
        b: {
          chave: m.id, lado: 'sistema', autor: m.autor_nome || 'sistema',
          quando: fmtDateTime(m.created_at), texto: m.texto, meta: 'sistema',
          status: null, erro: null, anexos: m.anexos, origem: origemDe(m),
          encerramento: RE_ENCERRAMENTO.test(m.texto),
        },
      })
      continue
    }
    const falas = partirThread(m.texto)
    if (!falas.length) {
      // 15/09: resposta do ML gravada pelo e-mail vem sem o cumprimento (começa no
      // meio da fala: "Sobre o pedido de protocolo…") — conta como já mostrada se
      // o começo dela está DENTRO de alguma fala da conversa completa.
      const inicio = normTxt(m.texto.replace(RE_CAB_FALA, ''))
      const trecho = inicio.slice(0, 60)
      const jaNaConversa = corposHist.size > 0
        && m.tipo !== 'analise'
        && (m.direcao === 'recebida' || m.status === 'enviada')
        && (corposHist.has(inicio.slice(0, 100))
          || (trecho.length >= 30 && falasHistInteiras.some(c => c.includes(trecho))))
      if (jaNaConversa) continue
      itens.push({
        t, ord: ord++,
        b: {
          chave: m.id,
          lado: m.direcao === 'recebida' ? 'eles' : 'nos',
          autor: m.autor_nome || (m.direcao === 'recebida' ? 'plataforma' : 'nós'),
          quando: fmtDateTime(m.enviada_at || m.created_at),
          texto: m.texto, meta: rotuloTipo(m), status: m.status, erro: m.erro, anexos: m.anexos,
          origem: origemDe(m),
        },
      })
      continue
    }
    falas.forEach((f, i) => pushFala(m, f, i, i === falas.length - 1))
  }
  itens.sort((a, b) => a.t - b.t || a.ord - b.ord)
  return itens.map(x => x.b)
})

// 09/11/2026 (dono, pelo Vinicius): o histórico em duas colunas — à esquerda a conversa
// com a plataforma (o problema, ela, nós e os avisos), à direita tudo da IA de Chamado
// (decisões, o que ela fez, instruções da equipe e os avisos dela, tipo "parou no
// captcha"). As duas na ordem de data, a mais nova embaixo, e abrem lá embaixo.
function daColunaIa(b: Bolha): boolean {
  if (b.lado === 'ia' || b.lado === 'instrucao') return true
  if (b.lado !== 'sistema') return false
  return b.origem?.tipo === 'analise' || /^IA de Chamado\b/i.test((b.texto || '').trim())
}
const colunasHist = computed(() => {
  const conversa: Bolha[] = []
  const ia: Bolha[] = []
  for (const b of bolhas.value) (daColunaIa(b) ? ia : conversa).push(b)
  return [
    { chave: 'conversa', titulo: 'Conversa com a plataforma', vazio: 'sem mensagens ainda', bolhas: conversa },
    { chave: 'ia', titulo: 'IA de Chamado', vazio: 'a IA ainda não analisou este caso', bolhas: ia },
  ]
})
const colunaHistEls: Record<string, HTMLElement | null> = {}
function rolarHistoricoProFim() {
  nextTick(() => {
    for (const el of Object.values(colunaHistEls)) if (el) el.scrollTop = el.scrollHeight
  })
}
// Abriu, carregou ou chegou mensagem nova (réplica, instrução, Atualizar): os dois lados
// vão pra mais nova.
watch(() => [hist.open, hist.loading, hist.row?.id, bolhas.value.length], () => {
  if (hist.open && !hist.loading) rolarHistoricoProFim()
})

async function openHistorico(row: ChamadoRow, focoReplica = false) {
  hist.open = true
  hist.row = row
  hist.texto = ''
  hist.files = []
  hist.erro = null
  hist.instrucao = ''
  hist.instrucaoErro = null
  hist.mensagens = []
  hist.loading = true
  try {
    hist.mensagens = await api<Mensagem[]>(`/api/chamados/${row.id}/mensagens`)
  } catch (e: any) {
    hist.erro = apiError(e)
  } finally {
    hist.loading = false
  }
  if (focoReplica) {
    // 19/09: a réplica agora vive num balão — "focar" é abrir o balão.
    await nextTick()
    replicaBalao.value = true
  }
}

// 21/10/2026 (Pós-venda × e-mail, decisão 3 do Eduardo): bloco NOVO, só leitura, com os
// e-mails ligados ao chamado — de uma pasta com a categoria "Chamado (Pós-venda)" ou
// ligados à mão. Não mexe no histórico nem em nada da aba (regra do dono: só acrescentar).
// O texto protegido (links de acesso fora, código mascarado; texto puro, nenhum link
// clicável) vem de GET /api/chamados/{id}/emails, só pra quem lê aquele e-mail no
// Atendimento (loja no escopo da equipe); os outros veem a data, a pasta e a loja.
type EmailAnexo = { id: string; filename?: string; content_type?: string; tamanho: number }
type EmailLigado = {
  id: string
  chamado_id: string | null
  recebido_em: string | null
  pasta: string | null
  loja: string | null
  plataforma: string | null
  pedido: string | null
  pode_ler: boolean
  // o remetente que imita a plataforma (o mesmo aviso do cartão do Atendimento)
  suspeito?: boolean
  suspeito_motivos?: string[]
  de?: string
  de_nome?: string
  assunto?: string
  texto?: string
  links_removidos?: number
  codigo_mascarado?: boolean
  anexos?: EmailAnexo[]
}
const emailsLigados = reactive({ chamadoId: null as string | null, itens: [] as EmailLigado[], ocultos: 0 })

async function carregarEmailsLigados(chamadoId: string | null) {
  emailsLigados.chamadoId = chamadoId
  emailsLigados.itens = []
  emailsLigados.ocultos = 0
  if (!chamadoId) return
  try {
    const r = await api<{ itens: EmailLigado[]; ocultos: number }>(`/api/chamados/${chamadoId}/emails`)
    // o modal pode ter trocado de chamado enquanto carregava
    if (emailsLigados.chamadoId !== chamadoId) return
    emailsLigados.itens = r.itens || []
    emailsLigados.ocultos = r.ocultos || 0
  } catch {
    // sem os e-mails o histórico continua igual: o bloco só não aparece
  }
}

// Abriu (ou trocou) o histórico de um chamado → carrega os e-mails dele; fechou → limpa.
watch(
  () => (hist.open && hist.row ? hist.row.id : null),
  (id) => { void carregarEmailsLigados(id) },
)

function emailAnexoUrl(id: string) {
  return `/api/chamados/emails/anexos/${id}`
}

function protecaoDoEmail(e: EmailLigado): string {
  const partes: string[] = []
  if (e.codigo_mascarado) partes.push('código mascarado')
  if (e.links_removidos) partes.push(`${e.links_removidos} link(s) de acesso removido(s)`)
  return partes.join(' · ')
}

// 23/09 (Vinicius): a Observação da coluna também dentro do histórico — mesmo
// campo, mesmo balão (ObservacaoPopover) e mesmo PATCH da linha. Depois de salvar,
// o histórico passa a apontar pra linha nova da tabela (o replaceRow troca o
// objeto), senão a próxima edição sairia de uma cópia velha.
async function salvarObservacaoHist() {
  const row = hist.row
  if (!row) return
  await saveRow(row)
  const atual = items.value.find(r => r.id === row.id)
  if (atual && hist.row?.id === row.id) hist.row = atual
}

function closeHistorico() {
  hist.open = false
  hist.row = null
  replicaBalao.value = false
  instrucaoBalao.value = false
}

function onReplicaFiles(ev: Event) {
  const input = ev.target as HTMLInputElement
  const list = Array.from(input.files || [])
  input.value = ''
  hist.files = [...hist.files, ...list]
}

function removeReplicaFile(i: number) {
  hist.files = hist.files.filter((_, idx) => idx !== i)
}

async function enviarReplica() {
  const row = hist.row
  if (!row || !canEdit.value) return
  const texto = hist.texto.trim()
  if (!texto) {
    hist.erro = 'digite a mensagem'
    return
  }
  hist.sending = true
  hist.erro = null
  try {
    const fd = new FormData()
    fd.append('texto', texto)
    for (const f of hist.files) fd.append('files', f)
    const m = await api<Mensagem>(`/api/chamados/${row.id}/mensagens`, { method: 'POST', body: fd })
    hist.mensagens = [...hist.mensagens, m]
    hist.texto = ''
    hist.files = []
    row.mensagens_total += 1
    row.ultima_mensagem_at = m.created_at
    if (m.status === 'enviada' || m.status === 'registrada') {
      row.ultima_resposta_at = m.enviada_at || m.created_at
      row.ultima_resposta_direcao = 'enviada'
      row.ultima_resposta_autor = m.autor_nome
    }
    // Atualiza a coluna Status sem recarregar (19/09, códigos novos): na fila do robô →
    // Análise Robô; falhou na hora → Análise Humano; saiu/registrada → Aguard. Plataforma.
    // Encerrado/Concluído não mudam por uma réplica — a decisão da plataforma manda.
    // 18/12/2026: falhou por captcha → Verificação (como o servidor).
    if (!row.resolvido && ['analise_humano', 'verificacao', 'analise_robo', 'aguard_plataforma'].includes(row.status_aba || '')) {
      const deGente = erroDeVerificacao(m.erro) ? 'verificacao' : 'analise_humano'
      row.status_aba = m.status === 'pendente' ? 'analise_robo' : m.status === 'falhou' ? deGente : 'aguard_plataforma'
      row.status_aba_motivo = m.status === 'pendente' ? 'na fila do robô' : m.status === 'falhou' ? `envio falhou: ${ERROS[m.erro || ''] || m.erro || ''}` : null
      row.status_aba_at = m.enviada_at || m.created_at
    }
    if (m.status === 'falhou') toasts.warning('Réplica registrada, mas o envio falhou', ERROS[m.erro || ''] || m.erro || '')
    else if (m.status === 'pendente') toasts.info('Réplica na fila do robô', 'Será enviada na próxima passada.')
    else if (m.status === 'enviada') toasts.success('Réplica enviada', 'Mensagem entregue na plataforma.')
    else toasts.success('Réplica registrada', 'Canal manual: só no histórico.')
  } catch (e: any) {
    hist.erro = apiError(e)
  } finally {
    hist.sending = false
  }
}

// 19/09: instrução pro robô. Não vai pra plataforma — vira mensagem tipo `instrucao`
// no histórico e o chamado cai em Análise Robô até o robô passar e responder aqui.
const relendo = ref(false)
// "Reler agora" (22/09): o cron relê a plataforma de hora em hora, no minuto 25.
// Quando a TikTok está com prazo correndo ("sem resposta, aprova o reembolso
// sozinha"), esperar a próxima janela é caro — este botão lê na hora.
// ----------------------------------------------- consulta do Portal (25/09)

const consultaDraft = ref('')
const consultaErro = ref<string | null>(null)
const salvandoConsulta = ref(false)
watch(
  () => [hist.row?.id, hist.row?.consulta_portal],
  () => {
    consultaDraft.value = hist.row?.consulta_portal || ''
    consultaErro.value = null
  },
)

function ehShopee(row: ChamadoRow): boolean {
  return /shopee/i.test(row.plataforma || '')
}
// 11/11/2026 (Vinicius, 297650): o chamado do ML (mediação pela API) também liga a
// consulta do Fale conosco — a conversa com o atendente fica lá. Mesmo apelido do
// `chamados_svc.PLATAFORMA_ML`.
function ehMl(row: ChamadoRow): boolean {
  return ['ml', 'mercado livre', 'mercadolivre', 'meli'].includes((row.plataforma || '').trim().toLowerCase())
}
function linkDaConsulta(row: ChamadoRow): string {
  return ehMl(row)
    ? `https://www.mercadolivre.com.br/cases/detail/${row.consulta_portal}`
    : `https://seller-service.cs.shopee.com.br/detail/${row.consulta_portal}`
}

async function salvarConsulta() {
  const row = hist.row
  if (!row || !canEdit.value || salvandoConsulta.value) return
  const valor = consultaDraft.value.trim()
  if (valor === (row.consulta_portal || '')) return
  salvandoConsulta.value = true
  consultaErro.value = null
  try {
    const updated = await api<ChamadoRow>(`/api/chamados/${row.id}`, {
      method: 'PATCH',
      body: { consulta_portal: valor },
    })
    replaceRow(updated)
    hist.row = updated
    if (updated.consulta_portal) {
      toasts.success('Consulta ligada ao chamado', 'O robô de leitura passa a ler essa consulta na plataforma e traz a conversa pra cá.')
    }
  } catch (e: any) {
    consultaErro.value = 'cole o link ou o número da consulta'
  } finally {
    salvandoConsulta.value = false
  }
}

// Caso do suporte da Amazon: mesma régua de `chamados_leitura.e_caso_amazon`.
function casoAmazon(row: ChamadoRow): boolean {
  return (row.plataforma ?? '').trim().toLowerCase() === 'amazon'
    && /^\d{9,14}$/.test((row.chamado ?? '').trim())
}

async function relerAgora() {
  const row = hist.row
  if (!row || !canEdit.value || relendo.value) return
  relendo.value = true
  try {
    const updated = await api<ChamadoRow>(`/api/chamados/${row.id}/reler`, { method: 'POST' })
    replaceRow(updated)
    hist.row = updated
    hist.mensagens = await api<Mensagem[]>(`/api/chamados/${updated.id}/mensagens`)
    // Caso aberto na tela não tem API pra consultar: aqui o botão só fura a fila
    // do robô de leitura. Dizer "relido" seria mentira — nada foi lido ainda.
    if (updated.chamado_de_tela) {
      toasts.success('Pus este caso na frente da fila', 'O robô lê a tela da plataforma na próxima passada e o que ele achar aparece aqui.')
    } else if (updated.consulta_portal) {
      toasts.success('Caso relido na plataforma', 'E a consulta do Portal foi pra frente da fila do robô de leitura — o que ele achar aparece aqui.')
    } else {
      toasts.success('Caso relido na plataforma', 'O que chegou de novo está no histórico abaixo.')
    }
  } catch (e: any) {
    toasts.error('Não consegui reler o caso', apiError(e))
  } finally {
    relendo.value = false
  }
}

async function enviarInstrucao() {
  const row = hist.row
  if (!row || !canEdit.value) return
  const texto = hist.instrucao.trim()
  if (!texto) {
    hist.instrucaoErro = ERROS.chamado_instrucao_vazia
    return
  }
  hist.instrucaoSending = true
  hist.instrucaoErro = null
  try {
    const updated = await api<ChamadoRow>(`/api/chamados/${row.id}/instrucao`, { method: 'POST', body: { texto } })
    replaceRow(updated)
    hist.row = updated
    hist.instrucao = ''
    // A instrução entra na linha do tempo pelo próprio histórico (tipo `instrucao`).
    hist.mensagens = await api<Mensagem[]>(`/api/chamados/${updated.id}/mensagens`)
    toasts.success('Instrução registrada', 'O robô lê na próxima passada e responde aqui no histórico.')
  } catch (e: any) {
    hist.instrucaoErro = apiError(e)
  } finally {
    hist.instrucaoSending = false
  }
}

// 19/09 (Vinicius): "réplica manual muito grande; campo pequeno que abre o balão,
// igual às observações; histórico aproveita o espaço". O rodapé do histórico virou
// uma faixa em duas colunas (réplica | instrução), cada uma com um campo de UMA
// linha que só mostra o começo do rascunho; clicar abre um balão (mesmo padrão do
// ObservacaoPopover) com a textarea grande. O rascunho é o mesmo hist.texto /
// hist.instrucao — fechar o balão não apaga nada. Enter não envia: só os botões.
const replicaBalao = ref(false)
const instrucaoBalao = ref(false)
const replicaCaixa = ref<HTMLTextAreaElement | null>(null)
const instrucaoCaixa = ref<HTMLTextAreaElement | null>(null)
// Foco na caixa com o cursor no fim (o padrão deixava no começo).
function focarCaixa(e: Event, el: HTMLTextAreaElement | null) {
  e.preventDefault()
  if (!el) return
  el.focus()
  const fim = el.value.length
  el.setSelectionRange(fim, fim)
}
// Enviar de dentro do balão: deu certo (rascunho limpo, sem erro) → o balão fecha.
async function enviarReplicaDoBalao() {
  await enviarReplica()
  if (!hist.erro) replicaBalao.value = false
}
async function enviarInstrucaoDoBalao() {
  await enviarInstrucao()
  if (!hist.instrucaoErro) instrucaoBalao.value = false
}

// Links dentro da fala viram clicáveis (22/09): a TikTok manda o vídeo e as
// fotos do comprador como URL no meio do texto, e copiar e colar à mão numa
// tela de atendimento é pedir pra ninguém abrir. Nada de v-html — o texto vem
// da plataforma, então ele é sempre renderizado como texto; só a URL vira <a>.
const RE_URL = /(https?:\/\/[^\s|]+)/g
function partesComLink(texto: string): { t: 'txt' | 'url'; v: string }[] {
  const out: { t: 'txt' | 'url'; v: string }[] = []
  let ultimo = 0
  for (const m of (texto || '').matchAll(RE_URL)) {
    const i = m.index ?? 0
    if (i > ultimo) out.push({ t: 'txt', v: texto.slice(ultimo, i) })
    out.push({ t: 'url', v: m[0] })
    ultimo = i + m[0].length
  }
  if (ultimo < (texto || '').length) out.push({ t: 'txt', v: texto.slice(ultimo) })
  return out
}

function statusMensagemClass(s: Mensagem['status']) {
  return {
    registrada: 'bg-muted text-muted-foreground',
    pendente: 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
    enviada: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300',
    falhou: 'bg-red-500/15 text-red-600 dark:text-red-300',
  }[s]
}

// ----------------------------------------------------------------- encerrar (janela)
// M-821 (12/12/2026): a janela do antigo "Resolver/Concluir" virou "Encerrar chamado". O valor
// vem do sugerido (robô/plataforma) e, como a situação do pedido, é OPCIONAL (M-820: o servidor
// aceita sem os dois; sem valor, nada é gravado no valor).

const resolver = reactive({
  open: false,
  row: null as ChamadoRow | null,
  situacao: '' as string,
  // Lucro ou prejuízo + quanto (opcional desde a M-820).
  tipo: 'lucro' as 'lucro' | 'prejuizo',
  valor: '' as string,
  // 23/09 (Vinicius): a MESMA observação da coluna — vem preenchida e grava de volta;
  // o texto também fica no evento "resolvido" do histórico, pra analisar depois.
  observacao: '' as string,
  // 19/09: veio da sugestão do robô/plataforma (valor_sugerido), não da coluna Valor.
  sugerido: false,
  saving: false,
  erro: null as string | null,
  // 24/09 (Vinicius: "vou fechar o chamado e quero colocar se a IA acertou ou errou"):
  // a última decisão da IA neste chamado e a avaliação escolhida na janela.
  ia: null as Mensagem | null,
  iaAval: '' as '' | 'certo' | 'errado',
  iaCorrecao: '',
})

// Valor assinado que vai pra API (negativo = prejuízo); null = vazio (encerra sem valor).
const resolverValor = computed<number | null>(() => {
  const n = lerValorDigitado(resolver.valor)
  if (n === null || Number.isNaN(n)) return null
  return resolver.tipo === 'prejuizo' ? -n : n
})
// Valor digitado que não é número (ou negativo): a janela avisa em vez de mandar sem valor.
const resolverValorInvalido = computed(() => String(resolver.valor ?? '').trim() !== '' && resolverValor.value === null)
// Com número do pedido dá para trocar a situação dele junto (opcional: "não alterar"); sem
// número, o select nem aparece.
const resolverTemPedido = computed(() => !!resolver.row?.pedido_bling)
// A situação atual do pedido pra pessoa ver de onde está saindo: a viva (lookup) ou a
// gravada no chamado.
const resolverSituacaoAtual = computed(() => resolver.row?.status_bling_atual || resolver.row?.status_bling || '—')

function opcoesFechamento(row: ChamadoRow): string[] {
  return FECHAMENTO[row.origem] || []
}

function openResolver(row: ChamadoRow) {
  resolver.open = true
  resolver.row = row
  resolver.situacao = ''
  resolver.observacao = row.observacao || ''
  resolver.erro = null
  // Pré-preenche com o que já está na coluna Valor (negativo = prejuízo). Coluna vazia
  // e o robô/plataforma sugeriu um resultado (19/09) → entra a sugestão; a pessoa confirma.
  let atual = row.valor_recuperado === null || row.valor_recuperado === undefined ? NaN : Number(row.valor_recuperado)
  resolver.sugerido = false
  if (Number.isNaN(atual) && row.valor_sugerido !== null && row.valor_sugerido !== undefined && row.valor_sugerido !== '') {
    const sug = Number(row.valor_sugerido)
    if (!Number.isNaN(sug)) { atual = sug; resolver.sugerido = true }
  }
  resolver.tipo = !Number.isNaN(atual) && atual < 0 ? 'prejuizo' : 'lucro'
  resolver.valor = Number.isNaN(atual) ? '' : valorParaCampo(Math.abs(atual))
  resolver.ia = null
  resolver.iaAval = ''
  resolver.iaCorrecao = ''
  carregarDecisaoDaIa(row)
  nextTick(() => (document.getElementById('resolver-valor') as HTMLInputElement | null)?.focus())
}

// 24/09: a última decisão da IA neste chamado (do histórico já aberto, ou busca).
async function carregarDecisaoDaIa(row: ChamadoRow) {
  try {
    const msgs = hist.open && hist.row?.id === row.id
      ? hist.mensagens
      : await api<Mensagem[]>(`/api/chamados/${row.id}/mensagens`)
    if (resolver.row?.id !== row.id) return
    const ultima = [...msgs].reverse().find(m => m.da_ia) || null
    resolver.ia = ultima
    if (ultima?.avaliacao_ia) {
      resolver.iaAval = ultima.avaliacao_ia.certo ? 'certo' : 'errado'
      resolver.iaCorrecao = ultima.avaliacao_ia.correcao || ''
    }
  } catch { /* sem a decisão da IA a janela funciona igual */ }
}

// Texto curto da decisão: sem o "Análise da IA de Chamado [classe]:" do começo.
function resumoDaIa(texto: string) {
  return texto.replace(/^Análise d[aoe] [^[]*\[[^\]]*\]:\s*/, '')
}

// ✓/✗ numa decisão da IA. `refazer`: no histórico (chamado aberto) o ✗ manda a IA
// refazer; ao fechar pela janela Resolver, fica só o aprendizado.
async function avaliarIa(mensagemId: string, certo: boolean, correcao: string, refazer: boolean) {
  await api(`/api/chamados/ia/decisoes/${mensagemId}/avaliacao`, {
    method: 'PUT',
    body: certo ? { certo: true } : { certo: false, correcao, refazer },
  })
}
const histIa = reactive({ corrigindo: null as string | null, correcao: '', salvando: null as string | null, erro: null as string | null })
async function avaliarNoHistorico(b: Bolha, certo: boolean) {
  if (!b.mensagemId || !hist.row) return
  if (!certo && !histIa.correcao.trim()) return
  histIa.salvando = b.mensagemId
  histIa.erro = null
  try {
    await avaliarIa(b.mensagemId, certo, histIa.correcao.trim(), true)
    histIa.corrigindo = null
    histIa.correcao = ''
    hist.mensagens = await api<Mensagem[]>(`/api/chamados/${hist.row.id}/mensagens`)
  } catch (e: any) {
    histIa.erro = apiError(e)
  } finally {
    histIa.salvando = null
  }
}
// 25/09 (Vinicius: "quero excluir uma mensagem do histórico"): a lixeirinha
// ESCONDE — some da tela e da IA de Chamado; a linha fica no banco pra fala da
// plataforma não voltar na próxima leitura e o robô não repetir resposta. A
// abertura e mensagem nossa que o robô está postando agora (enviando) não têm
// lixeira (a API recusa também). 30/09 (298394): a réplica ainda PENDENTE tem — a
// lixeira a cancela (o robô não manda), pra trocar o texto antes de sair.
const histExcluindo = ref<string | null>(null)
function podeLixeira(b: Bolha): boolean {
  const o = b.origem
  if (!canDelete.value || !o || o.tipo === 'abertura') return false
  return !(o.direcao === 'enviada' && (o.status as string) === 'enviando')
}
async function excluirMensagem(b: Bolha) {
  const o = b.origem
  if (!o || !hist.row || histExcluindo.value) return
  const juntas = bolhas.value.filter(x => x.origem?.id === o.id).length
  const naFila = o.direcao === 'enviada' && o.status === 'pendente'
  const aviso = naFila
    ? [
        'Cancelar esta réplica?',
        'Ela ainda não saiu: o robô não vai mandar. Para trocar o texto, escreva a nova réplica depois de cancelar.',
      ].join('\n\n')
    : [
        'Excluir esta mensagem do histórico?',
        juntas > 1 ? `Ela chegou junto com outras ${juntas - 1} fala(s) na mesma leitura — todas somem juntas.` : '',
        'Some da tela e a IA de Chamado não lê mais. O que já foi pra plataforma não é desfeito.',
      ].filter(Boolean).join('\n\n')
  if (!confirm(aviso)) return
  histExcluindo.value = o.id
  try {
    await api(`/api/chamados/mensagens/${o.id}`, { method: 'DELETE' })
    hist.mensagens = await api<Mensagem[]>(`/api/chamados/${hist.row.id}/mensagens`)
    toasts.success(naFila ? 'Réplica cancelada — não vai sair' : 'Mensagem excluída do histórico')
  } catch (e: any) {
    toasts.error('Não consegui excluir a mensagem', apiError(e))
  } finally {
    histExcluindo.value = null
  }
}
async function desfazerNoHistorico(b: Bolha) {
  if (!b.mensagemId || !hist.row) return
  histIa.salvando = b.mensagemId
  try {
    await api(`/api/chamados/ia/decisoes/${b.mensagemId}/avaliacao`, { method: 'DELETE' })
    hist.mensagens = await api<Mensagem[]>(`/api/chamados/${hist.row.id}/mensagens`)
  } catch (e: any) {
    histIa.erro = apiError(e)
  } finally {
    histIa.salvando = null
  }
}

function closeResolver() {
  resolver.open = false
  resolver.row = null
}

async function confirmarResolver() {
  const row = resolver.row
  if (!row || !canEdit.value) return
  const valor = resolverValor.value
  if (resolverValorInvalido.value) {
    resolver.erro = 'o valor precisa ser um número (ou deixe em branco para encerrar sem valor)'
    return
  }
  if (resolver.iaAval === 'errado' && !resolver.iaCorrecao.trim()) {
    resolver.erro = 'Diga o que era o certo pra IA aprender (ou deixe sem avaliar).'
    return
  }
  resolver.saving = true
  resolver.erro = null
  const ia = resolver.ia
  const iaAval = resolver.iaAval
  const iaCorrecao = resolver.iaCorrecao.trim()
  try {
    // O /resolver só grava o valor quando vem um: campo apagado num chamado que já tinha valor
    // (reaberto) apaga o de antes, só esse campo, antes de encerrar — senão o aviso diria "sem
    // valor" e o Recebido da Devoluções seguiria contando o valor velho.
    const tinhaValor = row.valor_recuperado !== null && row.valor_recuperado !== undefined && String(row.valor_recuperado) !== ''
    if (valor === null && tinhaValor) {
      await api<ChamadoRow>(`/api/chamados/${row.id}`, { method: 'PATCH', body: { valor_recuperado: null } })
    }
    const updated = await api<ChamadoRow>(`/api/chamados/${row.id}/resolver`, {
      method: 'POST',
      body: {
        resolvido: true,
        situacao: resolver.situacao || null,
        valor_recuperado: valor,
        observacao: resolver.observacao.trim() || null,
      },
    })
    if (mostrar.value === 'abertos') {
      items.value = items.value.filter((r) => r.id !== row.id)
      total.value = Math.max(0, total.value - 1)
      if (conversaId.value === row.id) conversaId.value = null
    } else {
      replaceRow(updated)
      if (conversaId.value === row.id) void carregarConversa(row.id)
    }
    toasts.success(
      'Chamado encerrado',
      [valor === null ? 'sem valor' : resultadoTexto(valor), resolver.situacao ? `situação do pedido → ${resolver.situacao}` : ''].filter(Boolean).join(' · '),
    )
    // 24/09: avaliação da IA dada ao fechar — só aprendizado (o chamado acabou de fechar)
    const jaIgual = ia?.avaliacao_ia
      && (ia.avaliacao_ia.certo ? 'certo' : 'errado') === iaAval
      && (iaAval === 'certo' || (ia.avaliacao_ia.correcao || '') === iaCorrecao)
    if (ia && iaAval && !jaIgual) {
      avaliarIa(ia.id, iaAval === 'certo', iaCorrecao, false)
        .catch(() => toasts.error('Avaliação da IA não foi salva', 'O chamado foi encerrado; marque acertou/errou pela aba IA de Chamado.'))
    }
    closeResolver()
    // 19/09: encerrado de dentro do histórico → o histórico fecha junto.
    if (hist.open && hist.row?.id === row.id) closeHistorico()
  } catch (e: any) {
    resolver.erro = apiError(e)
  } finally {
    resolver.saving = false
  }
}

async function reabrir(row: ChamadoRow) {
  if (!confirm(`Reabrir o chamado do pedido ${pedidoEmTexto(row)}?`)) return
  setBusy(row.id, true)
  try {
    const updated = await api<ChamadoRow>(`/api/chamados/${row.id}/resolver`, { method: 'POST', body: { resolvido: false } })
    replaceRow(updated)
    if (hist.row?.id === row.id) hist.row = updated
    if (conversaId.value === row.id) void carregarConversa(row.id)
  } catch (e: any) {
    toasts.error('Erro ao reabrir', apiError(e))
  } finally {
    setBusy(row.id, false)
  }
}

// ----------------------------------------------------------------- excluir vários (M-564)

// M-564 (06/12/2026, pedido do dono, regra 18): a lixeira saiu do Raio-X e da conversa e a
// aba usa a peça comum de seleção (M-550, composables/useSelecaoLote.ts): caixinha na frente
// de cada linha, "+ Incluir" na barra e, à direita, Selecionar todos | lixeira | "73 chamados ·
// 0 selecionados" ×. A janela da lixeira é a de hoje (21/09, Vinicius) para vários de uma vez:
// no topo a nova situação do pedido (vale para todos, sem padrão; a linha pode trocar), uma
// linha por pedido com os chamados dele, a situação atual e os lançamentos de devolução com
// caixinha e os avisos de hoje; o chamado sem pedido no Bling é uma linha só dele, sem
// situação nem lançamentos. O que pode ou não (situação obrigatória, permissão dos
// lançamentos, o que já vem marcado) é a prévia de hoje que diz, pelo "só conferir" da rota
// nova (POST /api/chamados/excluir-varios, a mesma URL). O Excluir chama a rota UMA LINHA POR
// VEZ ("Excluindo 2 de 4…"): o servidor confere as travas de hoje em cada chamado, troca a
// situação uma vez por pedido, tira cada lançamento uma vez e só então apaga os chamados da
// linha; recusa no meio = os chamados da linha ficam marcados, com o mesmo motivo e os passos
// já feitos (nada é desfeito).
type PrejuizoMantido = { tipo: string | null; prejuizo: number | null; reembolso: number | null; valor?: number | null; motivo: string | null }
type LinhaExclusao = {
  chave: string
  pedido: string | null // o pedido Bling da linha (null: chamado sem pedido, linha só dele)
  chamados: ChamadoRow[]
  falhas: string[] // a prévia que não carregou (o motivo de cada chamado)
  exigeSituacao: boolean
  situacaoAtual: string
  podeLancamentos: boolean
  lancamentos: ExclusaoLancamento[]
  padrao: Set<string> // os lançamentos que a prévia de hoje já marca
  aberturaEnviada: boolean
  plataforma: string | null
  fechamento: string[] // as situações de fechamento da origem (Logística → Resolvido, Perdimento)
}
const URL_EXCLUIR_VARIOS = '/api/chamados/excluir-varios'
const MOTIVO_SEM_PREVIA = 'A prévia deste chamado não carregou.'

// "pedido Shopee 2612162AWPSD54 · chamado 2612090DEN4XHYN" — o mesmo nome que o servidor dá nas
// recusas (M-1026/M-1029, Prévia 180: o nº da plataforma primeiro; sem ele, "pedido 294263 · …").
function nomeDoChamado(r: ChamadoRow): string {
  const pedido = pedidoEmTexto(r)
  const protocolo = (r.chamado || '').trim()
  return `${pedido ? `pedido ${pedido}` : 'sem pedido'} · ${protocolo ? `chamado ${protocolo}` : 'chamado sem nº'}`
}

// A prévia de hoje de um chamado (o detalhe do "só conferir"); null se não carregou.
function previaDe(detalhes: DetalhesLote | null, id: string): ExclusaoPreview | null {
  const d = detalhes?.[id]
  if (!d || typeof d !== 'object' || d.falhou === true || !Array.isArray((d as any).lancamentos)) return null
  return d as unknown as ExclusaoPreview
}

// As linhas da janela: os chamados marcados juntos por pedido Bling (o da prévia; antes dela, o
// da lista); o chamado sem pedido fica numa linha só dele. A janela e o Excluir usam a MESMA
// conta, então cada linha da janela é uma chamada à rota.
function agruparLinhas(itens: ChamadoRow[], detalhes: DetalhesLote | null): LinhaExclusao[] {
  const linhas = new Map<string, LinhaExclusao>()
  const previas = new Map<string, ExclusaoPreview[]>()
  for (const r of itens) {
    const p = previaDe(detalhes, r.id)
    const pedido = ((p ? p.pedido_bling : r.pedido_bling) || '').trim() || null
    const chave = pedido ? `pedido:${pedido}` : `chamado:${r.id}`
    let l = linhas.get(chave)
    if (!l) {
      l = {
        chave, pedido, chamados: [], falhas: [], exigeSituacao: false, situacaoAtual: '—', podeLancamentos: false,
        lancamentos: [], padrao: new Set(), aberturaEnviada: false, plataforma: null, fechamento: [],
      }
      linhas.set(chave, l)
      previas.set(chave, [])
    }
    l.chamados.push(r)
    if (p) previas.get(chave)!.push(p)
    else if (detalhes) l.falhas.push(`${nomeDoChamado(r)}: ${detalheTextoLote(detalhes[r.id]) || MOTIVO_SEM_PREVIA}`)
  }
  for (const l of linhas.values()) {
    const ps = previas.get(l.chave)!
    const primeiro = l.chamados[0]
    // Antes da prévia (ou sem ela) vale a regra do resolver: tem pedido Bling → exige.
    l.exigeSituacao = ps.length ? ps.some((p) => p.exige_situacao) : !!l.pedido
    l.situacaoAtual = ps.find((p) => p.status_bling_atual)?.status_bling_atual || primeiro.status_bling_atual || primeiro.status_bling || '—'
    // Os lançamentos só com a prévia de TODOS os chamados da linha (o servidor recusa sem ela).
    l.podeLancamentos = !!l.pedido && !l.falhas.length && ps.length > 0 && ps.every((p) => p.pode_excluir_lancamentos)
    const porId = new Map<string, ExclusaoLancamento>()
    for (const p of ps) for (const x of p.lancamentos) if (!porId.has(x.id)) porId.set(x.id, x)
    l.lancamentos = l.pedido ? [...porId.values()] : []
    l.padrao = new Set(ps.flatMap((p) => p.lancamentos.filter((x) => x.marcado_padrao).map((x) => x.id)))
    l.aberturaEnviada = ps.some((p) => p.abertura_enviada)
    l.plataforma = ps.find((p) => p.plataforma)?.plataforma || primeiro.plataforma
    l.fechamento = [...new Set(l.chamados.flatMap((c) => opcoesFechamento(c)))]
  }
  return [...linhas.values()]
}

// O que a janela guarda enquanto está aberta (zera a cada janela nova).
const loteJanela = reactive({
  situacao: '', // o topo: vale para todas as linhas com pedido
  situacaoLinha: {} as Record<string, string>, // a troca numa linha
  marcados: {} as Record<string, string[]>, // linha → lançamentos marcados
})
function situacaoDaLinha(l: LinhaExclusao): string {
  return loteJanela.situacaoLinha[l.chave] || loteJanela.situacao
}
function trocarSituacaoLinha(l: LinhaExclusao, valor: string) {
  loteJanela.situacaoLinha = { ...loteJanela.situacaoLinha, [l.chave]: valor }
}
function lancamentoMarcado(l: LinhaExclusao, id: string): boolean {
  return (loteJanela.marcados[l.chave] || []).includes(id)
}
function toggleLancamentoLinha(l: LinhaExclusao, id: string) {
  const atual = loteJanela.marcados[l.chave] || []
  loteJanela.marcados = { ...loteJanela.marcados, [l.chave]: atual.includes(id) ? atual.filter((x) => x !== id) : [...atual, id] }
}

// Cada linha da janela, uma por vez: a resposta de cada chamado volta para a peça (excluído com
// o que foi feito, ou recusado com o motivo). Erro de uma linha = os chamados dela recusados
// (seguem marcados); as outras linhas continuam.
async function excluirLinhas(itens: ChamadoRow[], ctx: ContextoLote): Promise<RespostaLote> {
  const linhas = agruparLinhas(itens, ctx.detalhes)
  const confirmados = new Set(ctx.confirmados)
  const excluidos: string[] = []
  const recusados: RecusaLote[] = []
  const notas: RecusaLote[] = []
  const mantidos: PrejuizoMantido[] = []
  ctx.aoAndar(0, linhas.length)
  for (const [i, l] of linhas.entries()) {
    const ids = l.chamados.map((c) => c.id)
    const daLinha = new Set(ids)
    const nome = new Map(l.chamados.map((c) => [c.id, nomeDoChamado(c)]))
    try {
      const doPedido = new Set(l.lancamentos.map((x) => x.id))
      const r = await api<RespostaLote & { prejuizos_mantidos?: PrejuizoMantido[] }>(URL_EXCLUIR_VARIOS, {
        method: 'POST',
        body: {
          ids,
          situacao: l.exigeSituacao ? situacaoDaLinha(l) || null : null,
          devolucoes: l.podeLancamentos ? (loteJanela.marcados[l.chave] || []).filter((id) => doPedido.has(id)) : [],
          confirmados: ids.filter((id) => confirmados.has(id)),
          vistos: Object.fromEntries(ids.filter((id) => id in ctx.vistos).map((id) => [id, ctx.vistos[id]])),
        },
      })
      for (const id of (r?.excluidos || []).map(String)) if (daLinha.has(id)) excluidos.push(id)
      for (const x of r?.recusados || []) {
        const id = String(x?.id)
        if (daLinha.has(id)) recusados.push({ id, nome: nome.get(id) || id, motivo: String(x.motivo || erroLote(null)) })
      }
      for (const x of r?.notas || []) {
        const id = String(x?.id)
        if (daLinha.has(id) && x.motivo) notas.push({ id, nome: nome.get(id) || id, motivo: String(x.motivo) })
      }
      mantidos.push(...(r?.prejuizos_mantidos || []))
    } catch (e) {
      for (const c of l.chamados) recusados.push({ id: c.id, nome: nomeDoChamado(c), motivo: erroLote(e) })
    }
    ctx.aoAndar(i + 1, linhas.length)
  }
  // Prejuízo que alguém já tinha mexido (valor lançado, conferido, protocolo) fica — aviso até fechar.
  if (mantidos.length) {
    toasts.push({
      kind: 'warning',
      title: 'Prejuízos que ficaram na tela Reembolso',
      lines: mantidos.map((m) => {
        const valor = m.valor ?? m.prejuizo
        return `${m.tipo || ''}${valor != null ? ` de ${fmtBRL(valor)}` : ''}: ${m.motivo || 'alguém mexeu nele'}`
      }),
    }, 0)
  }
  return { excluidos, recusados, notas }
}

// Os totais com os filtros: Status, Data, a caixinha dos marcados e o Filtrar do Layout filtram
// a página carregada (as linhas à vista); os outros já vêm no total do servidor.
const rotaExclusao = rotaDeLote<ChamadoRow>({ api, url: URL_EXCLUIR_VARIOS, idDe: (r) => r.id })
const selecao = useSelecaoLote<ChamadoRow>({
  itens: visiveis,
  idDe: (r) => r.id,
  nomeDe: nomeDoChamado,
  singular: 'chamado',
  plural: 'chamados',
  genero: 'o', // "73 chamados · 0 selecionados"
  total: () => (filtroNaPagina.value ? visiveis.value.length : total.value),
  // Os filtros da barra, o Filtrar do Layout, a página e a aba.
  limparAo: [search, origensDaLista, plataformaFilter, contaFilter, () => statusMarcados.value.join(','), escolhaData, soMarcadosEncerrar, () => JSON.stringify(filtros), page, tab],
  excluir: {
    // A de hoje: excluir chamado (chamados.delete), não "Só administrador".
    pode: canDelete,
    dica: 'Sem permissão para excluir chamados',
    titulo: 'Excluir chamados selecionados',
    frase: (itens) => {
      const n = itens.length
      const m = linhasJanela.value.length
      const somem = n === 1 ? 'O chamado e o histórico dele somem' : 'Os chamados e o histórico deles somem'
      return `${n === 1 ? '1 chamado' : `${n} chamados`} em ${m === 1 ? '1 linha' : `${m} linhas`} (uma por pedido). ${somem} da aba. Esta ação não pode ser desfeita.`
    },
    lista: false,
    andamento: true,
    detalhe: rotaExclusao.detalhe,
    // Com pedido no Bling, a nova situação é obrigatória (a do topo ou a da linha).
    podeConfirmar: (): boolean => linhasJanela.value.length > 0 && linhasJanela.value.every((l) => !l.exigeSituacao || !!situacaoDaLinha(l)),
    aoAbrir: () => {
      loteJanela.situacao = ''
      loteJanela.situacaoLinha = {}
      loteJanela.marcados = {}
    },
    executar: excluirLinhas,
  },
  aoTerminar: async (r) => {
    if (conversaId.value && r.feitos.includes(conversaId.value)) conversaId.value = null
    await recarregarLista()
  },
})
// (o tipo escrito: a peça e as linhas da janela se citam)
const linhasJanela: ComputedRef<LinhaExclusao[]> = computed(() => (selecao.janelaAcao ? agruparLinhas(selecao.janelaItens, selecao.detalhes) : []))
// A prévia chegou: os lançamentos que ela marca vêm marcados (como hoje), linha por linha.
watch(() => selecao.detalhes, (d) => {
  if (!d) return
  const marcados: Record<string, string[]> = {}
  for (const l of linhasJanela.value) marcados[l.chave] = l.podeLancamentos ? l.lancamentos.filter((x) => l.padrao.has(x.id)).map((x) => x.id) : []
  loteJanela.marcados = marcados
})
// As situações do topo: as de fechamento das origens marcadas primeiro, depois as outras.
const fechamentoJanela = computed(() => [...new Set(linhasJanela.value.filter((l) => l.exigeSituacao).flatMap((l) => l.fechamento))])
const algumaExigeSituacao = computed(() => linhasJanela.value.some((l) => l.exigeSituacao))
// M-1029 (Prévia 180): o título da linha com o nº do pedido na plataforma vai como símbolo + nº
// (`pedidoDaLinha` + `simboloDaLinha`, no template); sem ele, "Pedido 314711". O agrupamento segue
// pelo nº do Bling.
function pedidoDaLinha(l: LinhaExclusao): string {
  return (l.chamados[0]?.pedido_marketplace || '').trim()
}
function simboloDaLinha(l: LinhaExclusao): string {
  return nomePlataforma(l.plataforma || l.chamados[0]?.plataforma)
}
function tituloLinha(l: LinhaExclusao): string {
  if (l.pedido) return pedidoDaLinha(l) ? '' : `Pedido ${l.pedido}`
  return pedidoDaLinha(l) ? 'Sem pedido no sistema · ' : 'Sem pedido'
}
function subtituloLinha(l: LinhaExclusao): string {
  const c = l.chamados[0]
  return [c.conta || '', c.produto || ''].filter(Boolean).join(' · ')
}

// Nome da plataforma pro aviso ("na Shopee", não "na SHOPEE"). M-771: o Nome do cadastro, com o
// artigo de hoje por código ("no ML", "na Shopee"); do cadastro sem artigo fixo, "na <Nome>";
// "no Melhor Envio" fixo; fora do cadastro, "na plataforma" como antes.
const ARTIGO_PLATAFORMA: Record<string, string> = { ml: 'no', shopee: 'na', tiktok: 'na', amazon: 'na', temu: 'na' }
function plataformaNa(p: string | null | undefined): string {
  const k = nomePlataforma(p)
  if (k === 'melhor envio') return 'no Melhor Envio'
  if (!k || cadastroPlataformas.ordem(k) >= 9999) return 'na plataforma'
  return `${ARTIGO_PLATAFORMA[k] ?? 'na'} ${cadastroPlataformas.nome(k)}`
}

function lancamentoTexto(l: ExclusaoLancamento) {
  const produto = [l.sku, l.produtos].filter(Boolean).join(' · ')
  const estado = [l.condicao_produto, l.motivo_devolucao].filter(Boolean).join(' / ')
  return [produto, estado].filter(Boolean).join(' · ') || '(lançamento sem produto)'
}

// 26/10 (caso 300978): linhas com prejuízo automático na tela Reembolso — ao
// excluir, o DaVinci apaga o que ele lançou (se ninguém mexeu).
const CONDICOES_COM_PREJUIZO = ['Extraviado', 'Sucata', 'Manutenção']

// Linha embaixo da caixinha: o que acontece com o estoque desse lançamento ao excluir.
function estoqueTexto(l: ExclusaoLancamento): { texto: string; alerta: boolean } {
  if (!l.data_devolvido_estoque) return { texto: 'estoque não devolvido', alerta: false }
  const quando = fmtDateTime(l.data_devolvido_estoque)
  // A data é do pedido; o resultado da entrada no estoque (Bling) vem em estoque_status (15/10).
  // Estorno anterior que pode ter saído: não dá para excluir daqui ainda.
  if (l.estoque_status === 'sem_confirmacao' && l.estoque_estornavel) {
    return { texto: 'o estorno anterior pode ter saído no estoque — confira o extrato e use "Estorno já saiu" em Devoluções; não dá para excluir daqui ainda', alerta: true }
  }
  // Entrada anterior ainda não estornada vale primeiro (o estorno sai ao excluir).
  if (l.estoque_status && l.estoque_status !== 'ok' && l.estoque_estornavel) {
    return {
      texto: `há uma entrada anterior de ${l.estoque_mov_qty ?? '?'} un. de ${l.estoque_mov_sku || l.sku || '?'} — ao excluir, o estoque recebe a saída automaticamente`,
      alerta: true,
    }
  }
  if (l.estoque_status === 'falhou') return { texto: `a entrada no estoque falhou (pedida em ${quando}) — nada a estornar`, alerta: false }
  if (l.estoque_status === 'conferindo') return { texto: 'a entrada no estoque ainda está sendo conferida — espere até 10 min para excluir', alerta: true }
  if (l.estoque_status === 'sem_confirmacao') return { texto: `a entrada no estoque não foi confirmada (pedida em ${quando}) — confira o extrato; se entrou, ajuste direto no estoque`, alerta: true }
  if (l.estoque_estornavel) {
    const qty = l.estoque_mov_qty ?? '?'
    const sku = l.estoque_mov_sku || l.sku || '?'
    return {
      texto: `estoque devolvido em ${quando} — ao excluir, o estoque recebe a saída de ${qty} un. de ${sku} automaticamente`,
      alerta: true,
    }
  }
  if (l.estoque_mov_sku) {
    // Movimento registrado e já estornado (a pessoa desligou "devolver estoque" antes).
    return { texto: `estoque devolvido em ${quando} e já estornado no estoque — nada a fazer`, alerta: false }
  }
  return { texto: `estoque devolvido em ${quando}, sem registro do movimento — não dá pra estornar daqui`, alerta: true }
}
</script>

<template>
  <div class="chamados-panel min-w-0 space-y-2.5">
    <!-- M-827 (13/12/2026): o título e, EMBAIXO dele, a fileira Chamados | IA de Chamado, no molde da
         Financeiro › Contas e do Jurídico. 16px entre título, fileira e barra (o pb-1.5 + os 10px do
         space-y-2.5); o resto do painel segue a 10px. No Gerente, nada: a tela de lá tem o seu. As abas
         de plataforma viraram o Plataforma ▾ da barra (M-821). -->
    <div v-if="!ehGerente" class="space-y-4 pb-1.5" data-cabecalho-chamados>
      <h1 class="text-[22px] font-semibold tracking-[-0.55px]">Chamados</h1>
      <div class="flex max-w-full">
        <div class="abas-padrao" data-abas-chamados>
          <button
            v-for="a in ABAS_CHAMADOS"
            :key="a.chave"
            type="button"
            class="aba-padrao"
            :class="tab === a.chave && 'aba-ativa'"
            :data-aba="a.chave"
            @click="tab = a.chave"
          >{{ a.rotulo }}</button>
        </div>
      </div>
    </div>

    <div v-if="tab === 'ia' && podeAvisoIa" class="flex flex-wrap items-center justify-end gap-2">
      <span class="text-xs text-muted-foreground">Se a IA parar num "não sou robô" ou login, avisa no Threema.</span>
      <Button size="sm" variant="outline" @click="avisoIaCfgOpen = true">quem recebe o aviso</Button>
    </div>

    <div v-if="error" class="flex items-center gap-2 rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-400">
      <AlertCircle class="size-4" />
      {{ error }}
    </div>

    <ChamadosIa v-if="tab === 'ia' && veIa" :can-edit="editaIa" />
    <!-- M-830: o Gerente da Chamados (Tarefas | Resumo; sem a sub-aba Chamados), só do administrador. -->
    <GerenteArea v-if="tab === 'gerente'" v-model:aba="gerenteAba" area="chamados" data-gerente-da-chamados />

    <template v-if="tab === 'chamados'">
    <!-- M-821: a barra no molde da Financeiro › Contas (ContasTabela.vue): Busca | Plataforma ▾ |
         Contas ▾ | Origem ▾ | Status ▾ | Data ▾ | Layout ▾ | Excel | Atualizar | + Incluir e, à
         direita, a peça comum da seleção (Selecionar todos | lixeira | "N chamados · 0 selecionados"). -->
    <div class="flex flex-wrap items-center gap-2" data-barra-chamados>
      <div class="relative min-w-[200px] max-w-sm flex-1">
        <Search class="absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
        <input
          v-model="search"
          placeholder="Buscar pedido, cliente, conta, produto, protocolo…"
          class="h-7 w-full rounded border bg-background py-0 pl-7 pr-2 text-sm"
          data-campo="busca-chamados"
        />
      </div>

      <!-- Plataforma ▾: uma escolha (o servidor filtra por uma); o número é o total dela. -->
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button type="button" class="btn btn-sm h-7 py-0" :class="{ [CLS_FILTRO_LIGADO]: plataformaFilter !== 'all' }" data-filtro-plataforma>
            {{ plataformaFilter === 'all' ? 'Plataforma' : rotuloPlataforma(plataformaFilter) }}
            <ChevronDown class="ml-1 h-3 w-3" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-plataforma class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg">
            <p class="px-1 pb-1 text-[11px] text-muted-foreground">Escolha uma.</p>
            <div class="max-h-72 overflow-y-auto border-t pt-1">
              <label class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50">
                <input type="checkbox" class="size-4 accent-primary" :checked="plataformaFilter === 'all'" data-plataforma="all" @change="($event.target as HTMLInputElement).checked = true; plataformaFilter = 'all'" />
                <span class="flex-1">Todas</span>
                <span class="text-xs text-muted-foreground">{{ plataformaTotal }}</span>
              </label>
              <label v-for="p in plataformaOpcoes" :key="p.value" class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50">
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="plataformaFilter === p.value"
                  :data-plataforma="p.value"
                  @change="plataformaFilter = ($event.target as HTMLInputElement).checked ? p.value : 'all'"
                />
                <AtendimentoIconePlataforma :plataforma="nomePlataforma(p.value)" :tamanho="14" decorativo />
                <span class="flex-1 truncate">{{ p.label }}</span>
                <span class="text-xs text-muted-foreground">{{ p.n }}</span>
              </label>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>

      <!-- Contas ▾: uma escolha; as contas que o servidor achou (da plataforma escolhida). -->
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button type="button" class="btn btn-sm h-7 py-0" :class="{ [CLS_FILTRO_LIGADO]: contaFilter !== 'all' }" data-filtro-conta>
            <span class="max-w-[160px] truncate">{{ contaFilter === 'all' ? 'Contas' : contaFilter }}</span>
            <ChevronDown class="ml-1 h-3 w-3" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-conta class="z-[70] w-72 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg">
            <input v-model="contaBusca" placeholder="Procurar conta…" class="mb-1 h-7 w-full rounded border bg-background px-2 text-sm" data-campo="busca-conta" />
            <div class="max-h-72 overflow-y-auto border-t pt-1">
              <label class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50">
                <input type="checkbox" class="size-4 accent-primary" :checked="contaFilter === 'all'" data-conta="all" @change="($event.target as HTMLInputElement).checked = true; contaFilter = 'all'" />
                Todas
              </label>
              <label v-for="c in contasDoMenu" :key="c" class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50">
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="contaFilter === c"
                  :data-conta="c"
                  @change="contaFilter = ($event.target as HTMLInputElement).checked ? c : 'all'"
                />
                <span class="truncate">{{ c }}</span>
              </label>
              <p v-if="!contasDoMenu.length" class="px-1 py-1 text-xs text-muted-foreground">Nenhuma conta.</p>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>

      <!-- Origem ▾: caixinhas (tudo marcado = sem filtro); vai ao servidor como origens=. No
           Gerente a lista é fixa e o menu não aparece. -->
      <PopoverRoot v-if="!origens">
        <PopoverTrigger as-child>
          <button type="button" class="btn btn-sm h-7 py-0" :class="{ [CLS_FILTRO_LIGADO]: origensDesmarcadas.length }" data-filtro-origem>
            Origem
            <ChevronDown class="ml-1 h-3 w-3" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-origem class="z-[70] w-60 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg">
            <div class="flex items-center gap-2 px-1 pb-1 text-xs">
              <button type="button" class="text-primary hover:underline" @click="origensDesmarcadas = []">Marcar todos</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" @click="origensDesmarcadas = ORIGENS_TODAS.map((o) => o.value)">Limpar</button>
            </div>
            <div class="max-h-72 overflow-y-auto border-t pt-1">
              <label v-for="o in ORIGENS_TODAS" :key="o.value" class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50">
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="!origensDesmarcadas.includes(o.value)"
                  :data-origem="o.value"
                  @change="marcarOrigem(o.value, ($event.target as HTMLInputElement).checked)"
                />
                {{ o.label }}
              </label>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>

      <!-- Status ▾: Humano, Robô, Plataforma e Encerrado. Abre com os 3 primeiros; marcar Encerrado
           traz também os fechados do servidor (mostrar=todos). -->
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button type="button" class="btn btn-sm h-7 py-0" :class="{ [CLS_FILTRO_LIGADO]: !statusNoPadrao }" data-filtro-status>
            Status
            <ChevronDown class="ml-1 h-3 w-3" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-status class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg">
            <div class="flex items-center gap-2 px-1 pb-1 text-xs">
              <button type="button" class="text-primary hover:underline" @click="statusMarcados = [...STATUS_TODOS]">Marcar todos</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" @click="statusMarcados = [...STATUS_AO_ABRIR]">Só os abertos</button>
            </div>
            <div class="border-t pt-1">
              <label v-for="s in STATUS_TELA" :key="s.valor" class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50" :title="s.dica">
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="statusMarcados.includes(s.valor)"
                  :data-status="s.valor"
                  @change="marcarStatus(s.valor, ($event.target as HTMLInputElement).checked)"
                />
                {{ s.rotulo }}
              </label>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>

      <!-- Data ▾ (data do pedido): uma escolha, no molde da Precificação › Resumo. -->
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button type="button" class="btn btn-sm h-7 py-0" :class="{ [CLS_FILTRO_LIGADO]: escolhaData !== 'todas' }" data-filtro-data>
            Data
            <ChevronDown class="ml-1 h-3 w-3" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-data class="z-[70] w-72 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg">
            <p class="px-1 pb-1 text-[11px] text-muted-foreground">Data do pedido. Escolha uma.</p>
            <div class="border-t pt-1">
              <template v-for="o in OPCOES_DATA" :key="o.valor">
                <label class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50">
                  <input type="checkbox" class="size-4 accent-primary" :checked="escolhaData === o.valor" :data-data="o.valor" @change="escolherData(o.valor, $event)" />
                  {{ o.rotulo }}
                </label>
                <div v-if="o.valor === 'periodo'" class="flex flex-wrap items-center gap-1 pl-7 text-xs" :class="{ 'opacity-50': escolhaData !== 'periodo' }">
                  <span class="text-muted-foreground">de</span>
                  <input v-model="periodoDe" type="date" aria-label="Data inicial" class="h-7 rounded border bg-background px-1 text-xs" data-campo="periodo-de" @change="escolhaData = 'periodo'" />
                  <span class="text-muted-foreground">até</span>
                  <input v-model="periodoAte" type="date" aria-label="Data final" class="h-7 rounded border bg-background px-1 text-xs" data-campo="periodo-ate" @change="escolhaData = 'periodo'" />
                </div>
              </template>
            </div>
            <p v-if="periodoInvalido" class="px-1 pt-1 text-[11px] text-destructive">A data inicial precisa ser antes da final.</p>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>

      <LayoutColunasMenu
        v-model:ocultas="colunasOcultas"
        :colunas="colunasOrdenadas"
        :filtros="filtros"
        :opcoes="opcoesLayout"
        :ordem="ordem"
        @filtrar="filtrar"
      />
      <button type="button" class="btn btn-sm h-7 py-0" :disabled="!visiveis.length" data-acao="excel" @click="exportarExcel">
        <Download class="mr-1 h-4 w-4" /> Excel
      </button>
      <button
        type="button"
        class="btn btn-sm btn-primary h-7 py-0"
        :disabled="loading || atualizando"
        :title="canEdit
          ? 'Lê agora, pela API, os chamados da Shopee, TikTok e Mercado Livre (o robô faz isso sozinho de hora em hora, no :25) e recarrega a lista. Os casos lidos pela tela (abertos no Seller Center, Amazon, consulta do Portal) seguem com o robô de leitura: pra um deles, use o Atualizar do histórico.'
          : 'Recarrega a lista'"
        data-acao="atualizar"
        @click="atualizarTudo"
      >
        <RotateCcw class="mr-1 size-4" :class="{ 'animate-spin': loading || atualizando }" /> Atualizar
      </button>
      <!-- M-564: "+ Incluir" (branco, depois do Atualizar): a busca pelo pedido, com a permissão de
           editar chamados. M-821: no Gerente, só com as origens da área. -->
      <button type="button" class="btn btn-sm h-7 py-0" :disabled="!podeIncluir" data-acao="incluir" @click="openAdd">
        <Plus class="mr-1 size-4" /> Incluir
      </button>
      <!-- Só admin: os que a Revisão antiga marcou "encerrar" (ninguém marca de novo); some no 0. -->
      <label
        v-if="isAdmin && marcadosEncerrar.length"
        class="inline-flex h-7 cursor-pointer items-center gap-1.5 rounded border px-2 text-xs"
        title="Os chamados que a Revisão antiga marcou para encerrar. Marcada, a lista mostra só eles (de qualquer status)."
        data-caixinha-encerrar
      >
        <input v-model="soMarcadosEncerrar" type="checkbox" class="size-4 accent-primary" />
        Marcados para encerrar ({{ marcadosEncerrar.length }})
      </label>
      <button type="button" class="text-xs text-muted-foreground underline" data-acao="limpar-filtros" @click="limparFiltros">limpar</button>
      <span v-if="atualizadoTexto" class="max-w-[420px] truncate text-[11px] text-muted-foreground" :title="atualizadoTexto">{{ atualizadoTexto }}</span>
      <!-- M-564: à direita, a peça comum (M-550): Selecionar todos | lixeira | "73 chamados · 0
           selecionados" ×. A janela da lixeira: a nova situação no topo e uma linha por pedido. -->
      <SelecaoLoteBarra :selecao="selecao" class="ml-auto">
        <template #janela>
          <div v-if="selecao.detalhes" class="max-h-[55vh] space-y-2 overflow-y-auto text-xs" data-janela-chamados>
            <label v-if="algumaExigeSituacao" class="block space-y-1">
              <span class="font-medium">Nova situação do pedido (vale para todos) <span class="text-red-500">*</span></span>
              <select v-model="loteJanela.situacao" :disabled="selecao.rodando" class="h-8 w-full rounded-md border bg-background px-2 text-xs" data-situacao-topo>
                <option value="" disabled>escolha…</option>
                <template v-if="fechamentoJanela.length">
                  <option v-for="s in fechamentoJanela" :key="s" :value="s">{{ s }}</option>
                  <option disabled>──────</option>
                </template>
                <option v-for="s in situacoes.filter((x) => !fechamentoJanela.includes(x))" :key="s" :value="s">{{ s }}</option>
              </select>
            </label>
            <div v-for="l in linhasJanela" :key="l.chave" class="space-y-1 rounded border px-2 py-1.5" :data-linha-exclusao="l.chave">
              <div class="flex flex-wrap items-baseline gap-x-1.5">
                <b class="inline-flex items-center gap-1" data-titulo-linha>
                  <template v-if="tituloLinha(l)">{{ tituloLinha(l) }}</template>
                  <template v-if="pedidoDaLinha(l)"><PlataformaSimbolo v-if="simboloDaLinha(l)" :plataforma="simboloDaLinha(l)" :tamanho="13" />{{ pedidoDaLinha(l) }}</template>
                </b>
                <span v-if="l.chamados.length > 1" class="font-semibold text-amber-700 dark:text-amber-300" data-aviso="mesmo-pedido">{{ l.chamados.length }} chamados deste pedido</span>
              </div>
              <div class="text-[11px] text-muted-foreground">{{ subtituloLinha(l) }}</div>
              <div class="text-[11px]">Chamado{{ l.chamados.length > 1 ? 's' : '' }}: {{ l.chamados.map((c) => c.chamado || '(sem nº)').join(', ') }}</div>
              <div v-for="f in l.falhas" :key="f" class="text-[11px] text-red-600 dark:text-red-400" data-aviso="previa-falhou">{{ f }}</div>
              <div v-if="l.aberturaEnviada" class="rounded border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-[11px] text-amber-700 dark:text-amber-300">
                A disputa/revisão já foi aberta {{ plataformaNa(l.plataforma) }} — excluir aqui não cancela lá; feche na plataforma também.
              </div>
              <div v-if="l.exigeSituacao" class="flex flex-wrap items-center gap-1.5">
                <span class="text-muted-foreground">Situação do pedido:</span>
                <b>{{ l.situacaoAtual }}</b>
                <span class="text-muted-foreground">→</span>
                <select
                  :value="loteJanela.situacaoLinha[l.chave] || ''"
                  :disabled="selecao.rodando"
                  class="h-7 min-w-0 flex-1 rounded-md border bg-background px-1.5 text-xs"
                  :class="situacaoDaLinha(l) ? '' : 'ring-1 ring-red-500/60'"
                  data-situacao-linha
                  @change="(e) => trocarSituacaoLinha(l, (e.target as HTMLSelectElement).value)"
                >
                  <option value="">{{ loteJanela.situacao ? `${loteJanela.situacao} (a do topo)` : 'escolha…' }}</option>
                  <template v-if="l.fechamento.length">
                    <option v-for="s in l.fechamento" :key="s" :value="s">{{ s }}</option>
                    <option disabled>──────</option>
                  </template>
                  <option v-for="s in situacoes.filter((x) => !l.fechamento.includes(x))" :key="s" :value="s">{{ s }}</option>
                </select>
              </div>
              <div v-else class="text-[11px] text-muted-foreground" data-sem-situacao>{{ l.pedido ? 'Nada a trocar no pedido.' : 'Sem pedido no sistema: sem situação nem lançamentos.' }}</div>
              <template v-if="l.pedido">
                <div class="font-medium">
                  Lançamentos de devolução deste pedido
                  <span v-if="l.falhas.length" class="font-normal text-amber-700 dark:text-amber-300">— sem a prévia, os lançamentos ficam</span>
                  <span v-else-if="!l.podeLancamentos" class="font-normal text-amber-700 dark:text-amber-300">— sem permissão pra excluir lançamentos</span>
                </div>
                <div v-if="!l.lancamentos.length" class="text-[11px] text-muted-foreground">{{ l.falhas.length ? 'não deu pra carregar os lançamentos deste pedido' : 'nenhum lançamento de devolução neste pedido' }}</div>
                <label
                  v-for="x in l.lancamentos"
                  :key="x.id"
                  class="flex items-start gap-2 rounded border px-2 py-1.5"
                  :class="l.podeLancamentos && !selecao.rodando ? 'cursor-pointer hover:bg-muted/40' : 'cursor-default opacity-60'"
                  :data-lancamento="x.id"
                >
                  <input
                    type="checkbox"
                    class="mt-0.5 size-3.5 shrink-0 accent-primary"
                    :checked="lancamentoMarcado(l, x.id)"
                    :disabled="!l.podeLancamentos || selecao.rodando"
                    @change="toggleLancamentoLinha(l, x.id)"
                  />
                  <div class="min-w-0 space-y-0.5">
                    <div class="text-xs">{{ lancamentoTexto(x) }}</div>
                    <div class="text-[11px]" :class="estoqueTexto(x).alerta ? 'text-amber-700 dark:text-amber-300' : 'text-muted-foreground'">{{ estoqueTexto(x).texto }}</div>
                    <div v-if="CONDICOES_COM_PREJUIZO.includes(x.condicao_produto || '')" class="text-[11px] text-muted-foreground">
                      leva junto o prejuízo {{ x.condicao_produto }} que o DaVinci lançou na tela Reembolso ({{ x.condicao_produto === 'Manutenção' ? 'se o valor ainda for só o débito do conserto e ninguém conferiu' : 'se ninguém lançou reembolso, conferiu, anotou protocolo ou observação' }})
                    </div>
                    <div v-if="x.manutencao && x.condicao_produto !== 'Manutenção'" class="text-[11px] text-muted-foreground">
                      leva junto o débito do conserto (Manutenção) que o DaVinci lançou para esta linha, se ninguém mexeu nele
                    </div>
                  </div>
                </label>
              </template>
            </div>
          </div>
        </template>
      </SelecaoLoteBarra>
    </div>
    <!-- M-564: o fim da exclusão — "5 excluídos" ou os recusados com o motivo (seguem marcados). -->
    <SelecaoLoteResultado :selecao="selecao" />

    <!-- novo chamado (o "+ Incluir"): a busca pelo pedido de hoje -->
    <div v-if="addOpen" class="rounded-md border bg-background" data-incluir>
      <div class="flex flex-wrap items-end gap-3 border-b px-3 py-3">
        <label class="min-w-0 w-full sm:w-auto space-y-1">
          <span class="text-[11px] font-medium text-muted-foreground">Pedido</span>
          <div class="relative">
            <Search class="absolute left-2.5 top-1/2 -translate-y-1/2 size-4 text-muted-foreground" />
            <input
              v-model="lookupPedido"
              class="h-9 w-full sm:w-72 rounded-md border bg-background pl-8 pr-3 text-sm"
              placeholder="nº do pedido na plataforma (ex.: 2612162AWPSD54)"
              @keydown.enter.prevent="lookupOrder"
            />
          </div>
        </label>
        <Button size="sm" :disabled="lookupLoading || !lookupPedido.trim()" @click="lookupOrder">
          <Loader2 v-if="lookupLoading" class="size-4 mr-1.5 animate-spin" />
          <Search v-else class="size-4 mr-1.5" />
          buscar
        </Button>
        <Button size="sm" variant="ghost" @click="closeAdd">
          <X class="size-4 mr-1.5" />
          fechar
        </Button>
        <span v-if="lookupError" class="text-sm text-amber-600 dark:text-amber-400">{{ lookupError }}</span>
      </div>

      <div v-if="draft" class="overflow-auto">
        <table class="min-w-[1500px] w-full text-xs border-collapse">
          <thead class="bg-background">
            <tr>
              <th class="px-2 py-1 text-left text-[11px] font-semibold border-b" colspan="6">Identificação (do DaVinci)</th>
              <th class="px-2 py-1 text-center text-[11px] font-semibold border-b border-l-[3px] border-gray-400 dark:border-gray-600 bg-amber-50 dark:bg-amber-900/20" colspan="4">Chamado</th>
              <th class="px-2 py-1 text-right text-[11px] font-semibold border-b border-l-[3px] border-gray-400 dark:border-gray-600" colspan="1">Ação</th>
            </tr>
            <tr>
              <th class="px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap">Data</th>
              <th class="px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap">Pedido</th>
              <th class="px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[220px]">Produto</th>
              <th class="px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap">SKU</th>
              <th class="px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap">Conta</th>
              <th class="px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap">Situação do pedido</th>
              <th class="px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[130px] bg-amber-50 dark:bg-amber-900/20 border-l-[3px] border-gray-400 dark:border-gray-600">Origem</th>
              <th class="px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[130px] bg-amber-50 dark:bg-amber-900/20">Canal</th>
              <th class="px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[140px] bg-amber-50 dark:bg-amber-900/20">Nº chamado</th>
              <th class="px-2 py-1 text-left font-semibold text-[11px] text-muted-foreground whitespace-nowrap min-w-[200px] bg-amber-50 dark:bg-amber-900/20">Observação</th>
              <th class="px-2 py-1 text-right font-semibold text-[11px] text-muted-foreground whitespace-nowrap border-l-[3px] border-gray-400 dark:border-gray-600"></th>
            </tr>
          </thead>
          <tbody>
            <tr class="border-t">
              <td class="px-2 py-1 whitespace-nowrap text-muted-foreground">{{ fmtDate(draft.data) }}</td>
              <!-- M-1028: símbolo da plataforma + nº do pedido na plataforma; sem ele, o nº de hoje. -->
              <td class="px-2 py-1 font-mono whitespace-nowrap" data-incluir-pedido>
                <span v-if="(draft.pedido_marketplace || '').trim()" class="inline-flex items-center gap-1">
                  <PlataformaSimbolo v-if="nomePlataforma(draft.plataforma)" :plataforma="nomePlataforma(draft.plataforma)" :tamanho="14" />{{ draft.pedido_marketplace }}
                </span>
                <template v-else>{{ draft.pedido_bling || '—' }}</template>
              </td>
              <td class="px-2 py-1 max-w-[320px] truncate" :title="draft.produto || ''">{{ draft.produto || '—' }}</td>
              <td class="px-2 py-1 font-mono">{{ draft.sku || '—' }}</td>
              <td class="px-2 py-1">{{ draft.conta || '—' }}</td>
              <td class="px-2 py-1 text-muted-foreground">{{ draft.status_bling || '—' }}</td>
              <td class="px-1 py-0.5 bg-amber-50/40 dark:bg-amber-900/10 border-l-[3px] border-gray-400 dark:border-gray-600">
                <!-- M-821: no Gerente, só as origens da área (uma só = já marcada e fixa). -->
                <select v-model="draft.origem" :disabled="!!origemFixaDoIncluir" :class="[sheetSelectClass, !draft.origem ? 'ring-1 ring-red-500/60' : '']" data-campo="origem-incluir">
                  <option value="">— obrigatório</option>
                  <option v-for="o in origensDoIncluir" :key="o.value" :value="o.value">{{ o.label }}</option>
                </select>
              </td>
              <td class="px-1 py-0.5 bg-amber-50/40 dark:bg-amber-900/10">
                <select v-model="draft.canal" :class="sheetSelectClass">
                  <option v-for="c in CANAIS" :key="c.value" :value="c.value" :title="c.hint">{{ c.label }}</option>
                </select>
              </td>
              <td class="px-1 py-0.5 bg-amber-50/40 dark:bg-amber-900/10">
                <input v-model="draft.chamado" :class="sheetInputClass" placeholder="protocolo / claim" />
              </td>
              <td class="px-1 py-0.5 bg-amber-50/40 dark:bg-amber-900/10">
                <input v-model="draft.observacao" :class="sheetInputClass" />
              </td>
              <td class="px-2 py-1 text-right border-l-[3px] border-gray-400 dark:border-gray-600">
                <Button size="sm" :disabled="creating || !podeIncluir || !draft.origem" @click="createChamado">
                  <Loader2 v-if="creating" class="size-4 mr-1.5 animate-spin" />
                  <Plus v-else class="size-4 mr-1.5" />
                  adicionar
                </Button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- A lista vem em páginas de 500: Status, Data, a caixinha e o Filtrar valem só na página. -->
    <div v-if="total > PAGE_SIZE" class="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-800 dark:text-amber-300" data-aviso-paginas>
      São {{ total }} chamados nesta busca e a lista vem em páginas de {{ PAGE_SIZE }}: Status, Data, a caixinha e o Filtrar do Layout valem só para a página {{ page }} de {{ totalPages }} (as setas ficam embaixo da tabela).
    </div>

    <div class="grid items-start gap-3" :class="conversaRow ? 'xl:grid-cols-[minmax(0,1fr)_400px]' : ''">
      <div class="flex min-w-0 flex-col rounded-md border bg-card">
        <!-- M-827: o título de 22px e a fileira embaixo dele descem a tabela ~47px: o limite acompanha
             (no Gerente, sem título e sem fileira, fica como antes). -->
        <div class="min-h-[200px] overflow-auto focus:outline-none" :class="ehGerente ? 'max-h-[calc(100vh-220px)]' : 'max-h-[calc(100vh-267px)]'" tabindex="0">
          <!-- M-821: 11 colunas, nesta ordem e sem cores (o Layout ▾ esconde, reordena e filtra). A
               caixinha de seleção na frente (M-564); a linha abre a conversa, a caixinha não. -->
          <!-- M-827: no padrão das tabelas (.tabela-padrao): cabeçalho na cor do tema, corpo 12px
               centralizado e a linha inteira na cor do cabeçalho com o mouse. -->
          <table class="tabela-padrao w-full border-collapse" data-tabela-chamados>
            <thead class="sticky top-0 z-10">
              <tr>
                <th class="w-8 border-b px-1.5 py-1.5" aria-label="Seleção" data-coluna="selecao"></th>
                <th
                  v-for="c in colunasVisiveis"
                  :key="c.chave"
                  class="whitespace-nowrap border-b px-2 py-1.5"
                  :class="c.chave === 'pedido_marketplace' && 'text-left'"
                  :data-coluna="c.chave"
                  v-bind="ordem.cabecalho(c.chave)"
                >{{ c.rotulo }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="loading && !items.length">
                <td :colspan="colunasVisiveis.length + 1" class="py-8 text-center text-muted-foreground">
                  <Loader2 class="size-4 inline animate-spin mr-1.5" />
                  carregando…
                </td>
              </tr>
              <tr v-else-if="!visiveis.length">
                <td :colspan="colunasVisiveis.length + 1" class="py-8 text-center text-muted-foreground" data-vazio>{{ items.length ? 'nenhum chamado com esse filtro nesta página' : 'sem chamados' }}</td>
              </tr>
              <tr
                v-for="row in visiveis"
                :id="`chamado-${row.id}`"
                :key="row.id"
                class="h-9 cursor-pointer"
                :class="row.id === conversaId ? 'bg-muted/60 shadow-[inset_3px_0_0_hsl(var(--primary))]' : ''"
                :aria-selected="row.id === conversaId ? 'true' : undefined"
                :data-chamado="row.id"
                @click="abrirConversa(row)"
              >
                <td class="px-1.5 text-center" data-coluna="selecao" @click.stop>
                  <SelecaoLoteCaixa :selecao="selecao" :item="row" />
                </td>
                <td v-for="c in colunasVisiveis" :key="c.chave" class="px-2 py-1" :class="c.chave === 'pedido_marketplace' && 'text-left'" :data-coluna="c.chave">
                  <!-- Cairo 06/11: usam esse número pra procurar — largura fixa e o copiar ao lado. -->
                  <span v-if="c.chave === 'pedido_marketplace'" class="flex w-[175px] items-center gap-1">
                    <span class="min-w-0 flex-1 cursor-text select-all truncate font-mono" :title="row.pedido_marketplace || ''" @click.stop>{{ row.pedido_marketplace || '—' }}</span>
                    <button
                      v-if="row.pedido_marketplace"
                      type="button"
                      class="shrink-0 rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
                      title="copiar o pedido marketplace"
                      data-acao="copiar-pedido"
                      @click.stop="copiarPedido(row)"
                    >
                      <svg viewBox="0 0 24 24" class="size-3.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="ICONE_COPIAR" /></svg>
                    </button>
                  </span>
                  <span v-else-if="c.chave === 'plataforma'" class="inline-flex items-center" :title="rotuloPlataforma(row.plataforma)">
                    <AtendimentoIconePlataforma :plataforma="nomePlataforma(row.plataforma)" :tamanho="16" />
                  </span>
                  <span v-else-if="c.chave === 'conta'" class="mx-auto block max-w-[200px] truncate" :title="textoDaColuna(row, 'conta', ROTULOS)">
                    {{ textoDaColuna(row, 'conta', ROTULOS) || '—' }}<span v-if="row.conta_arquivada" class="ml-1 text-muted-foreground" data-arquivada>arquivada</span>
                  </span>
                  <button
                    v-else-if="c.chave === 'msgs'"
                    type="button"
                    class="inline-flex min-w-8 items-center justify-center rounded border px-1.5 py-px text-[10.5px] text-muted-foreground hover:bg-muted"
                    title="histórico completo do chamado e resposta à plataforma"
                    data-acao="msgs"
                    @click.stop="openHistorico(row)"
                  >{{ row.mensagens_conversa ?? 0 }}</button>
                  <span v-else-if="c.chave === 'protocolo'" class="mx-auto block max-w-[160px] truncate" :title="row.chamado || ''">
                    <a v-if="row.chamado && row.chamado_url" :href="row.chamado_url" target="_blank" rel="noopener" class="hover:underline" title="abrir na plataforma" @click.stop>{{ row.chamado }}</a>
                    <template v-else>{{ row.chamado || '—' }}</template>
                  </span>
                  <span v-else-if="c.chave === 'status'" class="whitespace-nowrap" :title="statusTitle(row)">{{ rotuloStatus(row) }}</span>
                  <span v-else-if="c.chave === 'atualizacao'" class="whitespace-nowrap text-muted-foreground" :title="ultimaTitulo(row)">{{ textoAtualizacao(row) || '—' }}</span>
                  <span v-else class="mx-auto block max-w-[220px] truncate" :class="{ 'whitespace-nowrap': c.chave === 'data' }" :title="textoDaColuna(row, c.chave, ROTULOS)">{{ textoDaColuna(row, c.chave, ROTULOS) || '—' }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="mt-auto border-t px-3 py-1.5 text-center text-[11px] text-muted-foreground">Clique na linha para ver a conversa à direita. O número em Msgs abre o histórico completo.</div>
      </div>

      <!-- M-821: a conversa INTEIRA no lugar do Raio-X (só as falas, a mais nova em cima). -->
      <ChamadoConversa
        v-if="conversaRow && conversaLinha"
        :row="conversaLinha"
        :can-edit="canEdit"
        :pode-encerrar="podeEncerrar"
        :busy="busy.has(conversaRow.id)"
        :resumo="resumoDaConversa(conversaRow)"
        :canais="CANAIS"
        :mensagens="conversa.id === conversaRow.id ? conversa.mensagens : []"
        :carregando="conversa.carregando"
        :erro="conversa.erro"
        :instruir="(texto: string) => instruir(conversaRow!, texto)"
        class="xl:sticky xl:top-2 xl:max-h-[calc(100vh-120px)]"
        @fechar="conversaId = null"
        @historico="openHistorico(conversaRow)"
        @salvar="(c: Record<string, unknown>) => salvarConversa(conversaRow!, c)"
        @encerrar="openResolver(conversaRow)"
        @reabrir="reabrir(conversaRow)"
      />
    </div>

    <div v-if="total > PAGE_SIZE" class="flex flex-wrap sm:flex-nowrap items-center justify-between gap-2" data-paginas>
      <span class="text-xs text-muted-foreground">página {{ page }} de {{ totalPages }} · {{ PAGE_SIZE }}/página</span>
      <div class="flex items-center gap-1">
        <Button size="sm" variant="outline" :disabled="page <= 1 || loading" @click="page = 1">«</Button>
        <Button size="sm" variant="outline" :disabled="page <= 1 || loading" @click="page = page - 1"><ChevronLeft class="size-4" /></Button>
        <input v-model.number="page" type="number" :min="1" :max="totalPages" class="w-16 rounded-md border bg-background px-2 py-1 text-center text-sm" @change="page = Math.min(Math.max(1, page), totalPages)" />
        <Button size="sm" variant="outline" :disabled="page >= totalPages || loading" @click="page = page + 1"><ChevronRight class="size-4" /></Button>
        <Button size="sm" variant="outline" :disabled="page >= totalPages || loading" @click="page = totalPages">»</Button>
      </div>
    </div>

    </template>

    <!-- Atalho de Cadastros › Envios Threema (tarefa 16, F2/C9d): quem recebe se escolhe lá, só
         admin; aqui só os nomes. -->
    <InformarThreemaModal :open="avisoIaCfgOpen" contexto="chamados_ia" chave="chamados.ia_parada" somente-cadastro descricao="Avisa no Threema quando a IA de Chamado para na tela da conta num 'não sou robô' (captcha/quebra-cabeça) ou num login: qual pedido, onde parou e o link do chamado. A conta fica aberta nessa tela no Mac mini da Makisa — resolva lá e mande a instrução 'continua' no chamado." @close="avisoIaCfgOpen = false" />

    <!-- modal: histórico + réplica -->
    <div v-if="hist.open && hist.row" class="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" @click.self="closeHistorico">
      <!-- 09/11/2026 (dono, pelo Vinicius): "deixa o histórico maior, quase tela toda; de um
           lado a conversa com o marketplace, do outro a IA". Antes: max-w-3xl (768 px). -->
      <div class="chamado-dialog flex h-[94vh] w-[96vw] max-w-[1800px] flex-col rounded-lg border bg-background shadow-xl">
        <div class="shrink-0 flex items-start justify-between gap-3 border-b px-4 py-3">
          <div>
            <!-- 21/09 (Vinicius): o pedido do marketplace — é o número que a pessoa procura na
                 plataforma. M-1028 (Prévia 180): só ele, com o símbolo da plataforma (sai o nº do
                 Bling); sem ele, o nº de hoje. -->
            <div class="text-sm font-semibold" data-titulo-historico>
              Chamado {{ hist.row.chamado || '(sem nº)' }} ·
              <span v-if="(hist.row.pedido_marketplace || '').trim()" class="inline-flex items-center gap-1 align-middle">
                <PlataformaSimbolo v-if="nomePlataforma(hist.row.plataforma)" :plataforma="nomePlataforma(hist.row.plataforma)" :tamanho="14" />{{ hist.row.pedido_marketplace }}
              </span>
              <template v-else>pedido {{ hist.row.pedido_bling }}</template>
            </div>
            <div class="text-xs text-muted-foreground">
              {{ origemLabel(hist.row.origem) }} · {{ rotuloPlataforma(hist.row.plataforma).toUpperCase() }} {{ hist.row.conta || '' }} · canal {{ hist.row.canal }}
              <a v-if="hist.row.chamado_url" :href="hist.row.chamado_url" target="_blank" rel="noopener" class="ml-1 underline">abrir na plataforma</a>
            </div>
            <!-- 25/09 (294571): consulta aberta à mão no Portal de Atendimento — o
                 robô de leitura passa a ler lá também. Aceita o link ou o número. -->
            <div v-if="(ehShopee(hist.row) || ehMl(hist.row)) && !hist.row.chamado_de_tela" class="mt-1 flex flex-wrap items-center gap-1.5 text-xs">
              <span class="text-muted-foreground">{{ ehMl(hist.row) ? 'Consulta no Fale conosco:' : 'Consulta no Portal:' }}</span>
              <input
                v-model="consultaDraft"
                :disabled="!canEdit || salvandoConsulta"
                placeholder="cole o link ou o nº da consulta"
                class="h-6 w-60 rounded border bg-background px-1.5 text-xs"
                @keydown.enter.prevent="salvarConsulta"
                @blur="salvarConsulta"
              />
              <a v-if="hist.row.consulta_portal" :href="linkDaConsulta(hist.row)" target="_blank" rel="noopener" class="underline">abrir</a>
              <span v-if="consultaErro" class="text-red-600">{{ consultaErro }}</span>
            </div>
          </div>
          <div class="flex items-center gap-2">
            <!-- 09/11 (Vinicius): abre o perfil da loja no AdsPower DESTE computador, já na
                 página do chamado (cada um no seu). -->
            <ChamadoServidor :chamado-id="hist.row.id" :destino="hist.row.chamado_url" />
            <!-- 07/10 (Vinicius): atalho pra Devoluções numa aba nova, já neste
                 pedido (é lá que fica o motivo). 16/11: no painel novo o atalho
                 abre a janela do pedido, mesmo que ele já tenha saído da lista. -->
            <NuxtLink
              v-if="hist.row.origem === 'devolucao' && (hist.row.pedido_bling || hist.row.pedido_marketplace)"
              :to="{ path: '/devolucoes', query: { search: hist.row.pedido_bling || hist.row.pedido_marketplace } }"
              target="_blank"
              class="inline-flex h-7 items-center whitespace-nowrap rounded-md border border-input bg-background px-2 text-sm font-medium hover:bg-accent hover:text-accent-foreground"
              title="Abrir a Devoluções numa aba nova, já na janela deste pedido"
            >
              <ExternalLink class="size-3.5 mr-1" />
              Devoluções
            </NuxtLink>
            <!-- 05/11/2026 (Vinicius): conferir se caiu o valor que a loja informou. -->
            <NuxtLink
              v-if="linkConciliacao(hist.row)"
              :to="linkConciliacao(hist.row)!"
              target="_blank"
              class="inline-flex h-7 items-center whitespace-nowrap rounded-md border border-input bg-background px-2 text-sm font-medium hover:bg-accent hover:text-accent-foreground"
              title="Abrir a Conciliação numa aba nova, na conta deste pedido, com o Raio-X aberto"
            >
              <ExternalLink class="size-3.5 mr-1" />
              Conciliação
            </NuxtLink>
            <Button
              v-if="hist.row.canal === 'api' || hist.row.chamado_de_tela || casoAmazon(hist.row)"
              size="sm"
              variant="outline"
              class="h-7 px-2"
              :disabled="!canEdit || relendo"
              :title="hist.row.chamado_de_tela || casoAmazon(hist.row)
                ? 'Pôr este caso na frente da fila do robô de leitura (ele abre a tela da plataforma)'
                : 'Ler o caso na plataforma agora (o robô faz isso de hora em hora, no minuto 25)'"
              @click="relerAgora"
            >
              <Loader2 v-if="relendo" class="size-3.5 mr-1 animate-spin" />
              {{ relendo ? 'Atualizando…' : 'Atualizar' }}
            </Button>
            <button type="button" class="rounded p-1 hover:bg-muted" @click="closeHistorico"><X class="size-4" /></button>
          </div>
        </div>

        <!-- 21/10/2026 (Pós-venda × e-mail): bloco NOVO, só leitura — os e-mails ligados ao
             chamado. Não entra no histórico (que fica como era); recolhe quando são muitos. -->
        <details
          v-if="emailsLigados.itens.length"
          class="shrink-0 border-b px-4 py-2"
          :open="emailsLigados.itens.length <= 3"
        >
          <summary class="cursor-pointer select-none text-xs font-medium">
            <Mail class="mr-1 inline size-3.5 text-teal-600 dark:text-teal-400" />
            E-mails ligados ({{ emailsLigados.itens.length }})
            <span v-if="emailsLigados.ocultos" class="font-normal text-muted-foreground">· {{ emailsLigados.ocultos }} sem acesso ao texto</span>
          </summary>
          <div class="mt-2 max-h-56 space-y-2 overflow-y-auto pr-1">
            <div
              v-for="e in emailsLigados.itens"
              :key="e.id"
              class="rounded-xl border border-teal-200/70 bg-teal-50/60 px-3 py-2 dark:border-teal-800/60 dark:bg-teal-900/15"
            >
              <div class="flex flex-wrap items-center gap-x-2 text-[11px]">
                <span class="inline-flex items-center gap-1 font-medium text-teal-700 dark:text-teal-300"><Mail class="size-3" /> {{ e.pode_ler ? (e.de_nome || e.de || 'e-mail') : 'e-mail' }}</span>
                <span v-if="e.pasta" class="text-muted-foreground">· pasta «{{ e.pasta }}»</span>
                <span v-if="e.loja" class="text-muted-foreground">· {{ e.loja }}</span>
                <span
                  v-if="e.suspeito"
                  class="rounded bg-red-500/15 px-1.5 py-px font-medium text-red-700 dark:text-red-300"
                  :title="(e.suspeito_motivos || []).join(' · ') || 'remetente suspeito: confira antes de confiar no e-mail'"
                  data-email-suspeito
                >remetente suspeito</span>
                <span class="ml-auto text-muted-foreground">{{ fmtDateTime(e.recebido_em) }}</span>
              </div>
              <template v-if="e.pode_ler">
                <div v-if="e.assunto" class="mt-1 break-words text-sm font-medium">{{ e.assunto }}</div>
                <div class="mt-1 whitespace-pre-wrap break-words text-sm leading-relaxed">{{ e.texto }}</div>
                <div v-if="protecaoDoEmail(e)" class="mt-1 text-[10px] text-muted-foreground">{{ protecaoDoEmail(e) }}</div>
                <div v-if="e.anexos?.length" class="mt-2 flex flex-wrap gap-1.5">
                  <a
                    v-for="a in e.anexos"
                    :key="a.id"
                    :href="emailAnexoUrl(a.id)"
                    class="inline-flex max-w-[220px] items-center gap-1 rounded border bg-background px-1.5 py-0.5 text-[11px] hover:bg-muted"
                    :title="`baixar ${a.filename || 'anexo'}`"
                  ><Paperclip class="size-3 shrink-0" /><span class="truncate">{{ a.filename || 'anexo' }}</span></a>
                </div>
              </template>
              <div v-else class="mt-1 text-[11px] italic text-muted-foreground">sem acesso ao texto — só quem vê o Atendimento desta conta</div>
            </div>
          </div>
        </details>

        <!-- 09/11/2026: duas colunas, cada uma rola sozinha e abre na mais nova (embaixo):
             à esquerda a conversa com a plataforma (o problema, ela, nós); à direita tudo da
             IA de Chamado (decisões, o que ela fez, as instruções da equipe). Mesma ordem de
             data nas duas — a última de cada lado é a de baixo. -->
        <div class="grid min-h-0 flex-1 grid-rows-2 md:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)] md:grid-rows-1">
         <div
          v-for="col in colunasHist"
          :key="col.chave"
          class="flex min-h-0 flex-col"
          :class="col.chave === 'ia' ? 'border-t bg-muted/30 md:border-l md:border-t-0' : ''"
         >
          <div class="shrink-0 border-b px-4 py-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{{ col.titulo }}</div>
        <div :ref="(el) => { colunaHistEls[col.chave] = el as HTMLElement | null }" class="flex-1 min-h-0 overflow-y-auto px-4 py-3 space-y-3">
          <div v-if="hist.loading" class="text-sm text-muted-foreground"><Loader2 class="size-4 inline animate-spin mr-1.5" />carregando histórico…</div>
          <div v-else-if="!col.bolhas.length" class="text-sm text-muted-foreground">{{ col.vazio }}</div>
          <!-- Conversa em balões (Eduardo 10/09: "como se fosse um whatsapp"):
               nossas falas à direita, plataforma à esquerda, sistema no meio. -->
          <div
            v-for="b in col.bolhas"
            :key="b.chave"
            class="group flex"
            :class="{
              'justify-end': b.lado === 'nos' || b.lado === 'instrucao',
              'justify-start': b.lado === 'eles',
              'justify-center': b.lado === 'sistema',
            }"
          >
            <div
              v-if="b.lado === 'sistema' && b.encerramento"
              class="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl border border-amber-300/70 bg-amber-50 px-3 py-1.5 text-center text-xs text-amber-800 dark:border-amber-800/60 dark:bg-amber-900/20 dark:text-amber-200"
            ><span class="font-semibold">{{ b.quando }}</span> · {{ b.texto }}</div>
            <!-- 13/11/2026 (297587): a conversa da IA com o assistente do ML vem como
                 nota de várias linhas ("13/11 10:37 · nós: …") — centralizada não se lê. -->
            <div
              v-else-if="b.lado === 'sistema'"
              class="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl bg-muted px-3 py-1 text-[11px] italic text-muted-foreground"
              :class="RE_NOTA_CONVERSA.test(b.texto) ? 'text-left' : 'text-center'"
              :title="b.quando"
            >{{ b.texto }}</div>

            <!-- 24/09: decisão da IA de Chamado, no meio da conversa, com ✓/✗ -->
            <div
              v-else-if="b.lado === 'ia'"
              class="w-full rounded-xl border border-violet-300/60 bg-violet-50/60 px-3 py-2 dark:border-violet-800/60 dark:bg-violet-900/15"
            >
              <div class="flex flex-wrap items-center gap-x-2 text-[11px]">
                <span class="inline-flex items-center gap-1 font-medium text-violet-700 dark:text-violet-300"><Bot class="size-3" /> {{ b.autor }} · decisão</span>
                <span class="text-muted-foreground">{{ b.quando }}</span>
                <span
                  v-if="b.avaliacao"
                  class="ml-auto inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-medium"
                  :class="b.avaliacao.certo ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300' : 'bg-red-500/15 text-red-700 dark:text-red-300'"
                >
                  <component :is="b.avaliacao.certo ? ThumbsUp : ThumbsDown" class="size-3" />
                  {{ b.avaliacao.certo ? 'acertou' : 'errou' }}<template v-if="b.avaliacao.autor"> · {{ b.avaliacao.autor }}</template>
                  <button v-if="canEdit" type="button" class="ml-1 opacity-70 hover:opacity-100" title="desfazer a avaliação" :disabled="histIa.salvando === b.mensagemId" @click="desfazerNoHistorico(b)"><Undo2 class="size-3" /></button>
                </span>
              </div>
              <div class="mt-1 whitespace-pre-wrap break-words text-sm leading-relaxed">{{ resumoDaIa(b.texto) }}</div>
              <div v-if="b.avaliacao && !b.avaliacao.certo" class="mt-1.5 rounded border border-red-500/30 bg-red-500/5 px-2 py-1 text-xs">
                <span class="font-semibold text-red-700 dark:text-red-300">O certo era:</span> {{ b.avaliacao.correcao }}
              </div>
              <template v-if="!b.avaliacao && canEdit">
                <div v-if="histIa.corrigindo !== b.mensagemId" class="mt-1.5 flex items-center justify-end gap-1">
                  <Loader2 v-if="histIa.salvando === b.mensagemId" class="size-4 animate-spin text-muted-foreground" />
                  <template v-else>
                    <Button size="sm" variant="outline" class="h-7 px-2 text-xs text-emerald-700 dark:text-emerald-300" @click="avaliarNoHistorico(b, true)"><ThumbsUp class="size-3.5 mr-1" /> acertou</Button>
                    <Button size="sm" variant="outline" class="h-7 px-2 text-xs text-red-700 dark:text-red-300" @click="histIa.corrigindo = b.mensagemId || null; histIa.correcao = ''"><ThumbsDown class="size-3.5 mr-1" /> errou</Button>
                  </template>
                </div>
                <div v-else class="mt-1.5 space-y-1">
                  <textarea v-model="histIa.correcao" rows="3" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm" placeholder="o que era o certo? — ela refaz este chamado na próxima passada (1 a 2 min) e guarda como aprendizado" />
                  <div class="flex items-center justify-end gap-1">
                    <span v-if="histIa.erro" class="mr-auto text-[11px] text-red-500">{{ histIa.erro }}</span>
                    <Button size="sm" variant="ghost" class="h-7" @click="histIa.corrigindo = null"><X class="size-3.5" /></Button>
                    <Button size="sm" class="h-7" :disabled="!histIa.correcao.trim() || histIa.salvando === b.mensagemId" @click="avaliarNoHistorico(b, false)"><Check class="size-3.5 mr-1" /> salvar correção</Button>
                  </div>
                </div>
              </template>
            </div>

            <!-- 19/09: instrução pro robô — do nosso lado, mas em índigo pra não confundir
                 com réplica (não foi pra plataforma). -->
            <div
              v-else-if="b.lado === 'instrucao'"
              class="max-w-[78%] rounded-2xl rounded-br-sm px-3 py-2 shadow-sm bg-indigo-50 dark:bg-indigo-900/25 border border-indigo-200/70 dark:border-indigo-800/60"
            >
              <div class="flex flex-wrap items-center gap-x-2 text-[11px]">
                <span class="font-medium text-indigo-700 dark:text-indigo-300 inline-flex items-center gap-1"><Bot class="size-3" /> Instrução pra IA de Chamado · {{ b.autor }}</span>
              </div>
              <div class="mt-1 whitespace-pre-wrap break-words text-sm leading-relaxed">{{ b.texto }}</div>
              <div class="mt-1 text-right text-[10px] text-muted-foreground">{{ b.quando }}</div>
            </div>

            <div
              v-else
              class="max-w-[78%] rounded-2xl px-3 py-2 shadow-sm"
              :class="b.lado === 'nos'
                ? 'rounded-br-sm bg-emerald-50 dark:bg-emerald-900/25 border border-emerald-200/70 dark:border-emerald-800/60'
                : 'rounded-bl-sm bg-background border'"
            >
              <div class="flex flex-wrap items-center gap-x-2 text-[11px]">
                <span class="font-medium" :class="b.lado === 'nos' ? 'text-emerald-700 dark:text-emerald-300' : 'text-orange-600 dark:text-orange-400'">{{ b.autor }}</span>
                <span v-if="b.meta" class="text-muted-foreground">· {{ b.meta }}</span>
                <span v-if="b.status" class="rounded px-1.5 py-0.5" :class="statusMensagemClass(b.status)">{{ b.status }}<template v-if="b.erro"> — {{ ERROS[b.erro] || b.erro }}</template></span>
              </div>
              <div class="mt-1 whitespace-pre-wrap break-words text-sm leading-relaxed"><template v-for="(p, i) in partesComLink(b.texto)" :key="i"><a v-if="p.t === 'url'" :href="p.v" target="_blank" rel="noopener" class="underline break-all">{{ p.v }}</a><template v-else>{{ p.v }}</template></template></div>
              <div v-if="b.anexos.length" class="mt-2 flex flex-wrap gap-2">
                <a v-for="a in b.anexos" :key="a.id" :href="anexoUrl(a.id)" target="_blank" rel="noopener" :title="a.filename">
                  <img :src="anexoUrl(a.id)" :alt="a.filename" class="h-20 w-20 rounded border object-cover" />
                </a>
              </div>
              <div class="mt-1 text-right text-[10px] text-muted-foreground">{{ b.quando }}</div>
            </div>
            <!-- 25/09: lixeirinha — aparece ao passar o mouse (no toque, fica sempre à vista);
                 do lado de dentro do balão: à esquerda dos nossos, à direita dos outros. -->
            <button
              v-if="podeLixeira(b)"
              type="button"
              class="shrink-0 rounded p-1 text-muted-foreground opacity-0 transition-opacity hover:bg-red-500/10 hover:text-red-600 focus:opacity-100 group-hover:opacity-100 disabled:opacity-40 [@media(hover:none)]:opacity-60"
              :class="[
                b.lado === 'nos' || b.lado === 'instrucao' ? 'order-first mr-1' : 'ml-1',
                b.lado === 'sistema' ? 'self-center' : 'self-start mt-1',
              ]"
              :disabled="histExcluindo === b.origem?.id"
              :title="b.origem?.direcao === 'enviada' && b.origem?.status === 'pendente' ? 'cancelar réplica (ainda não saiu)' : 'excluir mensagem do histórico'"
              aria-label="excluir mensagem do histórico"
              @click="excluirMensagem(b)"
            >
              <Loader2 v-if="histExcluindo === b.origem?.id" class="size-3.5 animate-spin" />
              <Trash2 v-else class="size-3.5" />
            </button>
          </div>
        </div>
         </div>
        </div>

        <!-- 19/09 (Vinicius): "réplica manual muito grande; campo pequeno que abre o
             balão, igual às observações; histórico aproveita o espaço". Rodapé em UMA
             faixa de duas colunas: à esquerda a réplica manual (vai pra plataforma pelo
             canal), à direita a instrução pro robô (NÃO vai pra plataforma: o robô lê na
             próxima passada, mesmo em Encerrado, e responde aqui). Cada coluna tem um
             campo de uma linha que mostra o começo do rascunho; clicar abre o balão com
             a textarea grande — o rascunho é o mesmo hist.texto / hist.instrucao, fechar
             o balão não apaga. Os dois botões de enviar são iguais (azul). Encerrado de vez
             (resolvido; a API devolve 422 chamado_concluido) — a réplica some e fica só o
             aviso pra reabrir. -->
        <div v-if="hist.row.resolvido" class="shrink-0 grid gap-4 border-t px-4 py-3 md:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
          <div class="min-w-0">
            <!-- 23/09 (Vinicius): a Observação da coluna, aqui também. -->
            <div class="flex items-center gap-2 min-w-0">
              <span class="shrink-0 text-xs font-medium">Observação</span>
              <div class="min-w-0 flex-1 rounded-md border bg-amber-50/40 dark:bg-amber-900/10">
                <ObservacaoPopover
                  :model-value="hist.row.observacao"
                  :disabled="!canEdit"
                  placeholder="clique pra escrever"
                  :titulo="`Observação · ${hist.row.pedido_marketplace || hist.row.pedido_bling || 'chamado'}`"
                  :plataforma="hist.row.pedido_marketplace ? nomePlataforma(hist.row.plataforma) : ''"
                  @update:model-value="(v) => { if (hist.row) setRowText(hist.row, 'observacao', v) }"
                  @save="salvarObservacaoHist"
                />
              </div>
            </div>
          </div>
          <div class="text-xs text-muted-foreground inline-flex items-center gap-1.5">
            <Bot class="size-3.5 text-indigo-600 dark:text-indigo-400" />
            Chamado encerrado — reabra pra instruir.
          </div>
        </div>
        <div v-else class="shrink-0 grid gap-4 border-t px-4 py-3 md:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
          <!-- coluna esquerda: réplica manual -->
          <div class="space-y-2 min-w-0">
            <!-- 13/11 (passo 3): a réplica do atendimento do Melhor Envio sai daqui pro ME. -->
            <div v-if="hist.row.origem === 'melhor_envio'" class="text-xs font-medium truncate">Réplica <span class="text-muted-foreground font-normal">— vai para o atendimento <b>{{ hist.row.chamado }}</b> no Melhor Envio</span></div>
            <div v-else class="text-xs font-medium truncate">Réplica manual <span class="text-muted-foreground font-normal">— resposta à plataforma pelo canal <b>{{ hist.row.canal }}</b></span></div>
            <PopoverRoot :open="replicaBalao" @update:open="replicaBalao = $event">
              <PopoverTrigger as-child>
                <button
                  id="replica-texto"
                  type="button"
                  :disabled="!canEdit"
                  class="flex h-9 w-full items-center truncate rounded-md border bg-background px-3 text-left text-sm hover:bg-muted/40 focus:outline-none focus:ring-1 focus:ring-primary disabled:cursor-default disabled:opacity-60"
                  :title="hist.texto || 'clique pra escrever a réplica'"
                >
                  <span v-if="hist.texto" class="truncate">{{ hist.texto }}</span>
                  <span v-else class="text-muted-foreground/60">digite aqui…</span>
                </button>
              </PopoverTrigger>
              <PopoverPortal>
                <PopoverContent
                  side="top"
                  align="start"
                  :side-offset="4"
                  :collision-padding="8"
                  class="z-[70] w-[440px] max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
                  @open-auto-focus="focarCaixa($event, replicaCaixa)"
                >
                  <div class="mb-1 text-[11px] font-medium text-muted-foreground">{{ hist.row.origem === 'melhor_envio' ? `Réplica — vai para o atendimento ${hist.row.chamado} no Melhor Envio` : `Réplica manual — canal ${hist.row.canal}` }}</div>
                  <textarea
                    ref="replicaCaixa"
                    v-model="hist.texto"
                    rows="6"
                    :disabled="!canEdit"
                    class="w-full resize-y rounded-md border bg-background px-2 py-1.5 text-sm disabled:opacity-60"
                    placeholder="digite a mensagem…"
                  />
                  <div class="mt-1 flex flex-wrap items-center gap-2">
                    <span v-if="hist.files.length" class="text-[11px] text-muted-foreground">{{ hist.files.length }} foto{{ hist.files.length > 1 ? 's' : '' }} anexada{{ hist.files.length > 1 ? 's' : '' }}</span>
                    <span v-if="hist.erro" class="text-[11px] text-red-500">{{ hist.erro }}</span>
                    <Button size="sm" variant="outline" class="ml-auto" @click="replicaBalao = false">Fechar</Button>
                    <Button size="sm" :disabled="!canEdit || hist.sending || !hist.texto.trim()" @click="enviarReplicaDoBalao">
                      <Loader2 v-if="hist.sending" class="size-4 mr-1.5 animate-spin" />
                      <Send v-else class="size-4 mr-1.5" />
                      {{ hist.row.canal === 'manual' ? 'Registrar' : hist.row.canal === 'robo' ? 'Enfileirar pro robô' : 'Enviar' }}
                    </Button>
                  </div>
                </PopoverContent>
              </PopoverPortal>
            </PopoverRoot>
            <div class="flex flex-wrap items-center gap-2">
              <label class="inline-flex items-center gap-1 rounded border px-2 py-1 text-xs" :class="canEdit ? 'cursor-pointer hover:bg-muted' : 'cursor-default opacity-60'">
                <ImagePlus class="size-3.5" />
                Anexar foto
                <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" multiple class="hidden" :disabled="!canEdit" @change="onReplicaFiles" />
              </label>
              <span v-for="(f, i) in hist.files" :key="`${f.name}-${i}`" class="inline-flex max-w-[160px] items-center gap-1 rounded bg-muted px-2 py-0.5 text-[11px]" :title="f.name">
                <span class="truncate">{{ f.name }}</span>
                <button type="button" class="shrink-0 hover:text-red-500" @click="removeReplicaFile(i)"><X class="size-3" /></button>
              </span>
              <span v-if="hist.erro" class="text-xs text-red-500">{{ hist.erro }}</span>
              <!-- 19/09 (Vinicius): encerrar sem sair do histórico — abre a MESMA janela por
                   cima; ao confirmar, a linha sai dos abertos e este modal fecha. -->
              <span v-if="!podeEncerrar" class="ml-auto" />
              <Button v-else size="sm" variant="outline" class="ml-auto" :disabled="!canEdit || busy.has(hist.row.id)" title="encerrar o chamado (valor e situação do pedido, se quiser)" data-acao="encerrar-historico" @click="openResolver(hist.row)">
                <CheckCircle2 class="size-4 mr-1.5" />
                Encerrar
              </Button>
              <!-- M-564 (06/12/2026): a lixeira do chamado saiu daqui (e do Raio-X) — excluir é
                   pela caixinha da linha e a lixeira da barra, com a mesma janela. -->
              <Button size="sm" :disabled="!canEdit || hist.sending || !hist.texto.trim()" @click="enviarReplica">
                <Loader2 v-if="hist.sending" class="size-4 mr-1.5 animate-spin" />
                <Send v-else class="size-4 mr-1.5" />
                {{ hist.row.canal === 'manual' ? 'Registrar' : hist.row.canal === 'robo' ? 'Enfileirar pro robô' : 'Enviar' }}
              </Button>
            </div>
            <!-- 23/09 (Vinicius): a Observação da coluna, aqui também. -->
            <div class="flex items-center gap-2 min-w-0">
              <span class="shrink-0 text-xs font-medium">Observação</span>
              <div class="min-w-0 flex-1 rounded-md border bg-amber-50/40 dark:bg-amber-900/10">
                <ObservacaoPopover
                  :model-value="hist.row.observacao"
                  :disabled="!canEdit"
                  placeholder="clique pra escrever"
                  :titulo="`Observação · ${hist.row.pedido_marketplace || hist.row.pedido_bling || 'chamado'}`"
                  :plataforma="hist.row.pedido_marketplace ? nomePlataforma(hist.row.plataforma) : ''"
                  @update:model-value="(v) => { if (hist.row) setRowText(hist.row, 'observacao', v) }"
                  @save="salvarObservacaoHist"
                />
              </div>
            </div>
          </div>

          <!-- coluna direita: instrução pro robô -->
          <div class="space-y-2 min-w-0 rounded-md bg-indigo-50/40 dark:bg-indigo-900/10 px-2 py-2 -mx-2">
            <!-- 21/09 (Vinicius): a explicação cortava com "…" e não dava pra ler —
                 agora quebra linha. -->
            <div class="text-xs font-medium flex items-start gap-1.5 min-w-0">
              <Bot class="size-3.5 shrink-0 mt-0.5 text-indigo-600 dark:text-indigo-400" />
              <span class="min-w-0">Instrução pra IA de Chamado <span class="text-muted-foreground font-normal">— não vai pra plataforma; a IA lê na próxima passada e responde aqui</span></span>
            </div>
            <div v-if="hist.row.instrucao_pendente" class="truncate rounded border border-indigo-500/30 bg-indigo-500/5 px-2 py-1 text-xs" :title="hist.row.instrucao_pendente">
              <span class="font-medium text-indigo-700 dark:text-indigo-300">Instrução pendente:</span> {{ hist.row.instrucao_pendente }}
            </div>
            <PopoverRoot :open="instrucaoBalao" @update:open="instrucaoBalao = $event">
              <PopoverTrigger as-child>
                <button
                  type="button"
                  :disabled="!canEdit"
                  class="flex h-9 w-full items-center truncate rounded-md border bg-background px-3 text-left text-sm hover:bg-muted/40 focus:outline-none focus:ring-1 focus:ring-primary disabled:cursor-default disabled:opacity-60"
                  :title="hist.instrucao || 'clique pra escrever a instrução'"
                >
                  <span v-if="hist.instrucao" class="truncate">{{ hist.instrucao }}</span>
                  <span v-else class="text-muted-foreground/60">digite aqui…</span>
                </button>
              </PopoverTrigger>
              <PopoverPortal>
                <PopoverContent
                  side="top"
                  align="start"
                  :side-offset="4"
                  :collision-padding="8"
                  class="z-[70] w-[440px] max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
                  @open-auto-focus="focarCaixa($event, instrucaoCaixa)"
                >
                  <div class="mb-1 text-[11px] font-medium text-muted-foreground inline-flex items-center gap-1"><Bot class="size-3 text-indigo-600 dark:text-indigo-400" /> Instrução pra IA de Chamado — não vai pra plataforma</div>
                  <textarea
                    ref="instrucaoCaixa"
                    v-model="hist.instrucao"
                    rows="6"
                    :disabled="!canEdit"
                    class="w-full resize-y rounded-md border bg-background px-2 py-1.5 text-sm disabled:opacity-60"
                    placeholder="ex.: contesta de novo citando a foto do pacote; se a plataforma negar, pede prorrogação"
                  />
                  <div class="mt-1 flex flex-wrap items-center gap-2">
                    <span v-if="hist.instrucaoErro" class="text-[11px] text-red-500">{{ hist.instrucaoErro }}</span>
                    <Button size="sm" variant="outline" class="ml-auto" @click="instrucaoBalao = false">Fechar</Button>
                    <Button size="sm" :disabled="!canEdit || hist.instrucaoSending || !hist.instrucao.trim()" @click="enviarInstrucaoDoBalao">
                      <Loader2 v-if="hist.instrucaoSending" class="size-4 mr-1.5 animate-spin" />
                      <Bot v-else class="size-4 mr-1.5" />
                      Enviar instrução
                    </Button>
                  </div>
                </PopoverContent>
              </PopoverPortal>
            </PopoverRoot>
            <div class="flex flex-wrap items-center gap-2">
              <span v-if="hist.instrucaoErro" class="text-xs text-red-500">{{ hist.instrucaoErro }}</span>
              <Button size="sm" class="ml-auto" :disabled="!canEdit || hist.instrucaoSending || !hist.instrucao.trim()" @click="enviarInstrucao">
                <Loader2 v-if="hist.instrucaoSending" class="size-4 mr-1.5 animate-spin" />
                <Bot v-else class="size-4 mr-1.5" />
                Enviar instrução
              </Button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- modal: encerrar (z-[60]: 19/09 também abre por cima do histórico, que é z-50). M-821:
         era o "Resolver"; valor e situação do pedido viraram opcionais (M-820). -->
    <div v-if="resolver.open && resolver.row" class="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-4" data-janela-encerrar @click.self="closeResolver">
      <div class="chamado-dialog w-full max-w-md rounded-lg border bg-background shadow-xl">
        <div class="flex items-start justify-between gap-3 border-b px-4 py-3">
          <div>
            <!-- M-1028 (Prévia 180): símbolo + nº do pedido na plataforma; sem ele, o nº de hoje. -->
            <div class="text-sm font-semibold" data-titulo-encerrar>
              Encerrar chamado ·
              <span v-if="(resolver.row.pedido_marketplace || '').trim()" class="inline-flex items-center gap-1 align-middle">
                <PlataformaSimbolo v-if="nomePlataforma(resolver.row.plataforma)" :plataforma="nomePlataforma(resolver.row.plataforma)" :tamanho="14" />{{ resolver.row.pedido_marketplace }}
              </span>
              <template v-else>pedido {{ resolver.row.pedido_bling }}</template>
            </div>
            <!-- 19/09: a plataforma já encerrou (ganhamos/perdemos/sem decisão) — a pessoa só confirma o resultado.
                 07/10: ou alguém tirou o motivo na Devoluções — aí o motivo diz quem. -->
            <div v-if="resolver.row.status_aba === 'encerrado'" class="text-xs text-amber-700 dark:text-amber-300">
              Encerrado: {{ resolver.row.status_aba_motivo || 'plataforma encerrou sem decisão' }}
            </div>
            <!-- 21/09 (Vinicius): a sugestão do robô fica só aqui em cima (o valor já
                 vem preenchido no campo); sem a linha repetida embaixo do Valor. -->
            <div v-else-if="resolver.sugerido" class="text-xs text-indigo-700 dark:text-indigo-300 inline-flex items-center gap-1">
              <Bot class="size-3" /> robô sugere {{ resultadoTexto(resolver.row.valor_sugerido) }}
            </div>
          </div>
          <button type="button" class="rounded p-1 hover:bg-muted" @click="closeResolver"><X class="size-4" /></button>
        </div>
        <div class="space-y-3 px-4 py-3 text-sm">
          <p class="text-muted-foreground">O chamado fica encerrado de vez. Valor e situação do pedido são opcionais.</p>
          <!-- 19/09 (Vinicius): de onde está saindo e pra onde vai. M-821: opcional ("não
               alterar"); sem número do pedido não há o que trocar. -->
          <template v-if="resolverTemPedido">
            <div class="text-xs">
              <span class="text-muted-foreground">Situação atual do pedido:</span>
              <b class="ml-1">{{ resolverSituacaoAtual }}</b>
            </div>
            <label class="block space-y-1">
              <span class="text-xs font-medium">Nova situação do pedido</span>
              <select v-model="resolver.situacao" class="h-9 w-full rounded-md border bg-background px-2 text-sm" data-campo="situacao-encerrar">
                <option value="">— não alterar</option>
                <template v-if="opcoesFechamento(resolver.row).length">
                  <option v-for="s in opcoesFechamento(resolver.row)" :key="s" :value="s">{{ s }}</option>
                  <option disabled>──────</option>
                </template>
                <option v-for="s in situacoes.filter((x) => !opcoesFechamento(resolver.row!).includes(x))" :key="s" :value="s">{{ s }}</option>
              </select>
            </label>
          </template>
          <div v-else class="text-[11px] text-muted-foreground">Sem número do pedido — nada a trocar no pedido.</div>
          <!-- Eduardo 15/09: "encerrou com prejuízo ou com lucro? ex. 100 reais ganhamos".
               M-821/M-820: opcional — em branco, encerra sem valor. -->
          <div class="space-y-1">
            <span class="block text-xs font-medium">
              Valor
              <span class="font-normal text-muted-foreground">— o chamado encerrou com lucro ou prejuízo? (opcional)</span>
            </span>
            <div class="flex items-center gap-2">
              <div class="inline-flex shrink-0 overflow-hidden rounded-md border">
                <button
                  type="button"
                  class="px-3 py-1.5 text-xs"
                  :class="resolver.tipo === 'lucro' ? 'bg-emerald-600 text-white' : 'hover:bg-muted'"
                  @click="resolver.tipo = 'lucro'"
                >lucro</button>
                <button
                  type="button"
                  class="border-l px-3 py-1.5 text-xs"
                  :class="resolver.tipo === 'prejuizo' ? 'bg-red-600 text-white' : 'hover:bg-muted'"
                  @click="resolver.tipo = 'prejuizo'"
                >prejuízo</button>
              </div>
              <div class="relative flex-1">
                <span class="absolute left-2.5 top-1/2 -translate-y-1/2 text-xs text-muted-foreground">R$</span>
                <input
                  id="resolver-valor"
                  v-model="resolver.valor"
                  type="text"
                  inputmode="decimal"
                  autocomplete="off"
                  placeholder="0,00"
                  class="h-9 w-full rounded-md border bg-background pl-8 pr-2 text-right text-sm tabular-nums"
                  data-campo="valor-encerrar"
                  @keydown.enter.prevent="confirmarResolver"
                />
              </div>
            </div>
            <!-- 19/09: custo do produto (Bling), só pra ver — ajuda a decidir o tamanho do prejuízo. -->
            <div v-if="resolver.row.custo_produto !== null && resolver.row.custo_produto !== undefined" class="text-[11px] text-muted-foreground" :title="resolver.row.custo_detalhe || ''">
              Custo do produto: <b class="text-foreground">{{ fmtBRL(resolver.row.custo_produto) }}</b><template v-if="resolver.row.custo_detalhe"> · {{ resolver.row.custo_detalhe }}</template>
            </div>
          </div>
          <!-- 23/09 (Vinicius, pedido 294554): o que aconteceu, pra analisar depois. É a
               mesma Observação da coluna (vem preenchida); o texto fica também no
               evento "resolvido" do histórico. -->
          <label class="block space-y-1">
            <span class="block text-xs font-medium">Observação</span>
            <textarea
              v-model="resolver.observacao"
              rows="3"
              placeholder="o que aconteceu? ex.: abrimos 2 disputas e a Shopee recusou as duas"
              class="w-full resize-y rounded-md border bg-background px-2 py-1.5 text-sm"
            />
          </label>
          <!-- 24/09 (Vinicius): ao fechar, dizer se a IA acertou — vira aprendizado dela -->
          <div v-if="resolver.ia" class="space-y-1.5 rounded-md border border-violet-300/60 bg-violet-50/50 px-3 py-2 dark:border-violet-800/60 dark:bg-violet-900/15">
            <div class="flex items-center gap-1.5 text-xs font-medium text-violet-700 dark:text-violet-300"><Bot class="size-3.5" /> A IA de Chamado acertou?</div>
            <div class="line-clamp-3 text-xs text-muted-foreground" :title="resumoDaIa(resolver.ia.texto)">{{ resumoDaIa(resolver.ia.texto) }}</div>
            <div class="flex flex-wrap items-center gap-1.5">
              <Button size="sm" :variant="resolver.iaAval === 'certo' ? 'default' : 'outline'" class="h-7 px-2 text-xs" @click="resolver.iaAval = resolver.iaAval === 'certo' ? '' : 'certo'"><ThumbsUp class="size-3.5 mr-1" /> acertou</Button>
              <Button size="sm" :variant="resolver.iaAval === 'errado' ? 'destructive' : 'outline'" class="h-7 px-2 text-xs" @click="resolver.iaAval = resolver.iaAval === 'errado' ? '' : 'errado'"><ThumbsDown class="size-3.5 mr-1" /> errou</Button>
              <span v-if="!resolver.iaAval" class="text-[11px] text-muted-foreground">(opcional)</span>
            </div>
            <textarea
              v-if="resolver.iaAval === 'errado'"
              v-model="resolver.iaCorrecao"
              rows="2"
              placeholder="o que era o certo? — fica de aprendizado pra IA (o chamado fecha, ela não refaz)"
              class="w-full resize-y rounded-md border bg-background px-2 py-1.5 text-sm"
            />
          </div>
          <div v-if="resolver.erro" class="text-xs text-red-500">{{ resolver.erro }}</div>
        </div>
        <div class="flex items-center justify-end gap-2 border-t px-4 py-3">
          <Button size="sm" variant="ghost" @click="closeResolver">Cancelar</Button>
          <Button size="sm" :disabled="!canEdit || resolver.saving" data-acao="confirmar-encerrar" @click="confirmarResolver">
            <Loader2 v-if="resolver.saving" class="size-4 mr-1.5 animate-spin" />
            <CheckCircle2 v-else class="size-4 mr-1.5" />
            Encerrar
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
@media (max-width: 639px) {
  .chamado-dialog { max-height: calc(100dvh - 2rem); overflow-y: auto; }
  .chamado-dialog > .border-t { flex-wrap: wrap; }
  .chamado-dialog > div:first-child > div { min-width: 0; overflow-wrap: anywhere; }
}
</style>
