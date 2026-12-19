<script setup lang="ts">
// M-727 (Prévia 137, 10/12/2026): a tabela de uma aba de Financeiro › Contas (Pagar ou Receber,
// pela prop `tipo`; a página pages/financeiro/contas.vue monta uma por aba). As duas abas são
// iguais; a Receber troca Fornecedor por Cliente (lib/financeiroContas.ts).
//
// - Colunas: caixinha, Centro de custo, Fornecedor/Cliente, Observação, Emissão, Vencimento, Valor e
//   Parcela. A coluna Status (dias) saiu de vez ("o planejamento é feito por data de vencimento");
//   o aviso de 1 dia antes do vencimento continua (worker + bolinha do menu).
// - Barra: Buscar conta… | Centro de custo ▾ | Layout ▾ (caixinha e "Filtrar" em todas as colunas,
//   a peça comum components/LayoutColunasMenu.vue; a Parcela com os tipos Frequência, Parcelamento
//   e Só conta) | Excel | Atualizar | + Incluir e, à direita, Selecionar todos | lixeira | "N contas ·
//   N selecionadas" (a peça da M-550). O "Centro de custo ▾" da barra mexe no mesmo filtro da
//   coluna Centro de custo do Layout.
// - Incluir ("Incluir conta a pagar" / "a receber"): Centro de custo, Fornecedor/Cliente (cadastro
//   Financeiro, M-726), Emissão, Vencimento ("1º vencimento" quando repete), Observação e Valor; a
//   "Repetição" (Frequência OU Parcelamento) e, antes de lançar, a lista das contas que serão
//   lançadas (Parcela, Vencimento, Valor), calculada pelo servidor (POST …/previa).
// - Clicar na linha edita aquela conta (a posição na parcela/frequência não muda).
// - Pagar, 15/12/2026 (Eduardo: o PIX não aparecia e não havia baixa): a coluna PIX / conta, com o copiar, vem do
//   cadastro do Fornecedor; embaixo da Observação, o motivo escrito no reembolso; e a baixa — Em aberto | Pagas |
//   Todas na barra e a coluna Pago (o botão abre components/ContaPagoJanela.vue). A conta paga não se edita nem se
//   exclui: o clique na linha abre a janela do Pago, com o Desfazer.
// - M-974 (Prévia 172, 16/12/2026, "Tudo liberado"): quem não é administrador e tem a caixinha da aba no grupo
//   (financeiro_pagar / financeiro_receber) usa a tabela inteira: Editar = Incluir, editar e o Pago (com o
//   Desfazer); Excluir = a lixeira. Sem a caixinha, os botões ficam apagados com a dica "Sem permissão".
// - M-1103 (Financeiro passo 3, 18/12/2026): a coluna, o filtro e o campo dizem "Parceiro" nas duas abas e o
//   link do "Nenhum parceiro cadastrado" leva a Cadastros › Financeiro › Parceiro (lib/financeiroContas.ts,
//   ABAS). A lista do campo não muda aqui (a M-1102 a troca pela /opcoes).
// - M-1102 (Financeiro passo 3, 18/12/2026, prévias 189/190): a conta completa.
//   - Colunas: Empresa | Categoria | Centro de custo | Parceiro | PIX / conta | Histórico (a Observação) | Nº do
//     documento | Emissão | Mês de referência | Vencimento | Valor | Parcela | Situação | Origem | Pago (a Receber
//     sem PIX / conta e sem Pago). A Origem leva à tela de onde a conta veio (lib/financeiroContas.ts,
//     TELA_DA_ORIGEM); o clique no link não abre o Editar, no celular também.
//   - Barra: Em aberto | Pagas (Receber: Recebidas) | Todas nas duas abas (as duas abrem em Em aberto) | Buscar |
//     Centro de custo | Empresa | Categoria | Situação (as mesmas caixas do Filtrar da coluna) | o resto igual.
//   - Janela em 2 colunas: Empresa* | Parceiro* (+); Categoria* | Centro de custo; Valor | Nº do documento; Emissão
//     (hoje, Brasília) | Mês de referência (segue a Emissão, sem ela o Vencimento, até ser mudado à mão);
//     Vencimento* | Conta financeira prevista (só as da Empresa); Histórico; Repetição. As listas vêm da
//     GET /api/financeiro/contas/opcoes (só ativos; a Categoria só as da aba). O Parceiro escolhido traz a Categoria
//     sugerida do Parceiro modelo, sem apagar a escolhida à mão. O (+) do Parceiro (só administrador) inclui pelo
//     nome e volta com ele escolhido. Empresa e Categoria obrigatórias só no Incluir; no Editar, o que a conta já
//     tem continua no campo mesmo inativo, e o PATCH leva só o que mudou.
// - M-1120 (Prévia 204, 19/12/2026), SÓ na Pagar (a Receber não muda):
//   - a conta sem Empresa, Categoria ou Centro de custo ganha, na coluna Empresa, o MESMO cartão vermelho da tela Vendas
//     (pages/pricing/[tab].vue), sem texto: o nome (ou "—") à esquerda e o cartão encostado na direita da coluna, no
//     mesmo lugar em todas as linhas. Ao passar o mouse (e no aria-label), o que falta ("Falta categoria"); no celular,
//     o texto vem escrito ao lado do cartão. O clique no cartão abre a conta, como o resto da linha.
//   - o Pago da conta com item faltando abre o Editar dela com o aviso "Para pagar, preencha: …" no alto e a borda
//     vermelha nos campos que faltam (somem conforme a pessoa preenche); a recusa "falta_obrigatorio" do servidor faz
//     o mesmo. O Salvar não obriga os três; salvou, volta para a lista.
//   - Empresa *, Categoria * e Centro de custo * na janela (no Incluir, o Centro de custo passa a ser obrigatório).
//   - sai a coluna Categoria (tabela, Layout, cartão do celular e Excel); o botão Categoria ▾ da barra e a busca pela
//     categoria continuam (lib/financeiroContas.ts, chavesDoFiltro).
//   - o copiar do PIX / conta encostado na direita da coluna, no mesmo lugar em todas as linhas.
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, ChevronDown, Download, Loader2, Plus, RefreshCw, Search, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { numeroLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { caixasLigado, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { gerarXlsx, TIPO_XLSX } from '~/lib/planilhaXlsx'
import {
  ABAS,
  FREQUENCIAS,
  NUMERO_DOCUMENTO_MAX,
  PARCELAS_MAX,
  apareceNa,
  avisoLibera,
  avisoPagas,
  avisoParaPagar,
  celula,
  chavesDoFiltro,
  codigoDoErro,
  colunasDa,
  competenciaPadrao,
  corpoDo,
  dataBr,
  estadosDa,
  faltaParaPagar,
  formularioDe,
  formularioVazio,
  hojeBrasilia,
  linkDaOrigem,
  linhasExcel,
  msgErro,
  mudancasDa,
  nomeArquivoExcel,
  opcoesDaColuna,
  passaBuscaConta,
  passaEstado,
  passaFiltro,
  rotuloDoPagamento,
  textoDoCartao,
  textoDoPagamento,
  totalDa,
  valorBr,
  vistoDa,
  type ChaveColuna,
  type Conta,
  type Estado,
  type Formulario,
  type Obrigatorio,
  type PreviaItem,
  type TipoConta,
} from '~/lib/financeiroContas'

const props = defineProps<{ tipo: TipoConta }>()
// A página monta uma tabela por aba (key = a aba): o tipo não muda depois de montar.
const tipo = props.tipo
const aba = ABAS[tipo]
const base = `/api/financeiro/contas/${tipo}`

const { api } = useApi()
const isAdmin = useIsAdmin()
// M-974: o que a caixinha da aba deixa (o administrador pode tudo). O servidor confere de novo.
const podeEditar = useCan(aba.chave, 'edit')
const podeExcluir = useCan(aba.chave, 'delete')
const SEM_PERMISSAO = 'Sem permissão'

// ── As contas ─────────────────────────────────────────────────────────────────────────────────
const contas = ref<Conta[]>([])
const carregando = ref(false)
const erro = ref<string | null>(null)
let leitura = 0

async function carregar() {
  const atual = ++leitura
  carregando.value = true
  erro.value = null
  try {
    const lista = await api<Conta[]>(base)
    if (atual === leitura) contas.value = lista
  } catch (e) {
    if (atual === leitura) erro.value = msgErro(e)
  } finally {
    if (atual === leitura) carregando.value = false
  }
}
onMounted(carregar)

// ── Layout ▾: colunas à vista, ordem e Filtrar ────────────────────────────────────────────────
const COLUNAS = colunasDa(tipo)
const ordem = useOrdemColunas(COLUNAS, { chave: `financeiro.contas.${tipo}.colunasOrdem` })
const colunasOrdenadas = ordem.lista
const colunasOcultas = ref<string[]>([])
const CHAVE_OCULTAS = `financeiro.contas.${tipo}.colunasOcultas`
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

// Em aberto | Pagas | Todas. M-1102 (4): nas duas abas, as duas abrem em Em aberto; a Receber diz "Recebidas" (vazio
// até a baixa da Receber, passo 4). Só a Pagar tem o Pago.
const temPago = tipo === 'pagar'
const ESTADOS = estadosDa(tipo)
const estado = ref<Estado>('abertas')
const doEstado = computed(() => contas.value.filter((c) => passaEstado(c, estado.value)))
const quantas = (e: Estado) => contas.value.filter((c) => passaEstado(c, e)).length

// O Filtrar guarda as caixas DESMARCADAS de cada coluna (tudo marcado = sem filtro). As caixas são as de todas as
// contas, não só as do estado: o mesmo filtro vale em Em aberto, Pagas e Todas. M-1120 (7): as chaves do filtro são
// as colunas e a Categoria, que na Pagar saiu da tabela mas segue no botão Categoria ▾ da barra.
const CHAVES_FILTRO = chavesDoFiltro(tipo)
const filtros = reactive<Record<string, string[]>>({})
const opcoes = computed(() => Object.fromEntries(
  CHAVES_FILTRO.map((chave) => [chave, opcoesDaColuna(contas.value, chave)]),
) as Record<ChaveColuna, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
const busca = ref('')
const visiveis = computed(() => doEstado.value.filter((c) =>
  passaBuscaConta(c, busca.value) && CHAVES_FILTRO.every((chave) => passaFiltro(c, chave, filtros[chave]))))
const algumFiltro = computed(() => !!busca.value.trim() || CHAVES_FILTRO.some((chave) => caixasLigado(filtros[chave], opcoes.value[chave])))

const vazio = computed(() => {
  if (algumFiltro.value) return 'Nenhuma conta com este filtro.'
  if (!contas.value.length || estado.value === 'todas') return 'Nenhuma conta.'
  if (estado.value === 'abertas') return 'Nenhuma conta em aberto.'
  return temPago ? 'Nenhuma conta paga.' : 'Nenhuma conta recebida.'
})

// O "Centro de custo ▾" da barra e (M-1102) "Empresa ▾", "Categoria ▾" e "Situação ▾": as mesmas caixas do Filtrar
// da coluna, na ordem do pedido.
const FILTROS_DA_BARRA: ReadonlyArray<{ chave: ChaveColuna; rotulo: string }> = [
  { chave: 'centro', rotulo: 'Centro de custo' },
  { chave: 'empresa', rotulo: 'Empresa' },
  { chave: 'categoria', rotulo: 'Categoria' },
  { chave: 'situacao', rotulo: 'Situação' },
]
const filtroLigado = (chave: ChaveColuna) => caixasLigado(filtros[chave], opcoes.value[chave])
const filtroCentro = computed(() => filtroLigado('centro'))
function marcarNaBarra(chave: ChaveColuna, valor: string, sim: boolean) {
  const resto = (filtros[chave] ?? []).filter((v) => v !== valor)
  filtros[chave] = sim ? resto : [...resto, valor]
}
function marcarCentro(valor: string, sim: boolean) {
  marcarNaBarra('centro', valor, sim)
}

// ── Selecionar e excluir vários (a peça da M-550) ─────────────────────────────────────────────
// O aviso da M-575 ("Atenção: faturas envolvem dinheiro. Confira serviço, valor e vencimento antes
// de excluir."), com conta no lugar de fatura e Fornecedor/Cliente no lugar de Serviço.
const AVISO_DINHEIRO = `Atenção: contas envolvem dinheiro. Confira ${aba.agente.toLowerCase()}, valor e vencimento antes de excluir.`
const SEM_DESFAZER = 'Não dá para desfazer.'
const nomeDaConta = (c: Conta) =>
  [c.agente || '—', c.parcela_tipo === 'so_conta' ? '' : c.parcela, dataBr(c.vencimento)].filter(Boolean).join(' · ')
const rotaLote = rotaDeLote<Conta>({ api, url: `${base}/excluir-varios`, idDe: (c) => c.id })
const selecao = useSelecaoLote<Conta>({
  itens: visiveis,
  idDe: (c) => c.id,
  nomeDe: nomeDaConta,
  singular: 'conta',
  plural: 'contas',
  genero: 'a', // "24 contas · 0 selecionadas"
  limparAo: [() => busca.value, () => JSON.stringify(filtros), () => estado.value],
  excluir: {
    pode: podeExcluir,
    dica: SEM_PERMISSAO,
    lote: rotaLote.lote,
    // A pergunta do "remover" de antes (M-575), com "conta" no lugar de "fatura".
    frase: (l) => (l.length === 1 ? 'Remover esta conta?' : `Remover as ${numeroLote(l.length)} contas selecionadas?`),
    lista: false, // a janela lista as marcadas com Fornecedor/Cliente, Parcela, Valor e Vencimento
  },
  aoTerminar: () => carregar(),
})
const totalJanela = computed(() => totalDa(selecao.janelaItens as Conta[]))
const pagasJanela = computed(() => avisoPagas(selecao.janelaItens as Conta[]))
// O aviso manda clicar em Pago: só na Pagar, que tem o botão.
const liberaJanela = computed(() => (temPago ? avisoLibera((selecao.janelaItens as Conta[]).filter((c) => !c.pago_em)) : ''))

// O Atualizar também limpa a seleção.
async function atualizar() {
  selecao.limpar()
  feito.value = null
  erroPago.value = null
  await carregar()
}

// ── Excel: as linhas e as colunas como estão na tela ──────────────────────────────────────────
function hojeIso(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
function exportarExcel() {
  if (!visiveis.value.length) return
  const bytes = gerarXlsx(linhasExcel(visiveis.value, colunasVisiveis.value), `Contas ${aba.aba}`)
  const url = URL.createObjectURL(new Blob([bytes as BlobPart], { type: TIPO_XLSX }))
  const a = document.createElement('a')
  a.href = url
  a.download = nomeArquivoExcel(tipo, hojeIso())
  a.click()
  URL.revokeObjectURL(url)
}

// ── A baixa: o botão Pago ─────────────────────────────────────────────────────────────────────
const pagando = ref<Conta | null>(null)
const gravandoPago = ref(false)
const erroPago = ref<string | null>(null)
// A conta some da lista Em aberto: o aviso diz o que foi feito e tem o Desfazer à mão.
const feito = ref<{ conta: Conta; texto: string } | null>(null)

// M-1120 (4): o que falta para pagar a conta (só a Pagar; a Receber não tem cartão nem Pago).
const faltamDa = (c: Conta): Obrigatorio[] => (temPago ? faltaParaPagar(c) : [])
function abrirPago(c: Conta) {
  if (!podeEditar.value || gravandoPago.value) return
  erroPago.value = null
  // A conta em aberto com item faltando: em vez da janela do Pago, o Editar com o aviso e as bordas.
  if (!c.pago_em && faltamDa(c).length) {
    abrir(c, { paraPagar: true })
    return
  }
  pagando.value = c
}
async function gravarPago(c: Conta, dia: string | null) {
  if (gravandoPago.value) return
  gravandoPago.value = true
  erroPago.value = null
  feito.value = null
  try {
    const url = `${base}/${c.id}/pago`
    const nova = dia
      ? await api<Conta>(url, { method: 'POST', body: { pago_em: dia, visto: vistoDa(c) } })
      : await api<Conta>(url, { method: 'DELETE' })
    contas.value = contas.value.map((x) => (x.id === nova.id ? nova : x))
    pagando.value = null
    // Relê: uma leitura que já estava a caminho traria a conta como era antes.
    void carregar()
    const oque = [nova.agente || '—', valorBr(nova.valor) && `R$ ${valorBr(nova.valor)}`].filter(Boolean).join(' · ')
    feito.value = { conta: nova, texto: nova.pago_em ? `${oque}: paga em ${dataBr(nova.pago_em)}.` : `${oque}: voltou para Em aberto.` }
  } catch (e) {
    // Outra pessoa já marcou (ou desfez, ou excluiu), ou a resposta se perdeu com a baixa gravada: relê, e a
    // janela passa a mostrar a conta como está agora. Se ela saiu, o erro fica na tela.
    const mensagem = msgErro(e)
    // M-1120 (4): o servidor recusou porque falta empresa, categoria ou centro de custo (alguém tirou com a janela
    // aberta): relê e abre o Editar da conta como ela está, com o aviso e as bordas, como o botão Pago faria.
    if (dia && codigoDoErro(e) === 'falta_obrigatorio') {
      await carregar()
      const agora = contas.value.find((x) => x.id === c.id)
      if (agora && !agora.pago_em) {
        pagando.value = null
        abrir(agora, { paraPagar: true })
        return
      }
    }
    await carregar()
    erroPago.value = mensagem
    if (pagando.value) pagando.value = contas.value.find((x) => x.id === c.id) ?? null
  } finally {
    gravandoPago.value = false
  }
}
// O clique na linha: a paga mostra o Pago (não se edita); a aberta, o editar de sempre.
function abrirLinha(c: Conta) {
  if (c.pago_em) abrirPago(c)
  else abrir(c)
}

// ── Incluir / editar ──────────────────────────────────────────────────────────────────────────
type Opcao = { id: string; nome: string }
type OpcaoCategoria = Opcao & { aparece_em: string; grupo_id: string | null }
type OpcaoContaFinanceira = Opcao & { company_id: string | null; empresa: string | null }
type OpcaoParceiro = Opcao & { modelo_categoria_id: string | null }
type Opcoes = { empresas?: Opcao[]; categorias?: OpcaoCategoria[]; contas_financeiras?: OpcaoContaFinanceira[]; parceiros?: OpcaoParceiro[] }
const centros = ref<Opcao[]>([])
const empresas = ref<Opcao[]>([])
const categorias = ref<OpcaoCategoria[]>([])
const contasFinanceiras = ref<OpcaoContaFinanceira[]>([])
const agentes = ref<OpcaoParceiro[]>([])
const erroCadastros = ref<string | null>(null)
// M-1102 (8): Empresa, Categoria, Conta financeira e Parceiro pela /opcoes (só os ativos, A–Z, sem PIX); a Categoria,
// só as do tipo da aba. O Centro de custo, pela lista dele (como antes).
async function carregarCadastros() {
  erroCadastros.value = null
  const [c, o] = await Promise.allSettled([
    api<Opcao[]>('/api/centros-custo'),
    api<Opcoes>('/api/financeiro/contas/opcoes'),
  ])
  if (c.status === 'fulfilled') centros.value = (c.value ?? []).map((x) => ({ id: x.id, nome: x.nome }))
  if (o.status === 'fulfilled') {
    const v: Opcoes = o.value ?? {}
    empresas.value = v.empresas ?? []
    categorias.value = (v.categorias ?? []).filter((x) => apareceNa(x.aparece_em, tipo))
    contasFinanceiras.value = v.contas_financeiras ?? []
    agentes.value = v.parceiros ?? []
  }
  if (c.status === 'rejected' || o.status === 'rejected') erroCadastros.value = 'Não deu para ler os cadastros. Feche e abra de novo.'
}

const janela = ref(false)
const editando = ref<Conta | null>(null)
const form = reactive<Formulario>(formularioVazio())
let antes: Formulario = formularioVazio()
const erroJanela = ref<string | null>(null)
const salvando = ref(false)

// M-1102 (5): o Mês de referência segue a Emissão (sem ela, o Vencimento) até ser mudado à mão; a Categoria recebe a
// sugerida do Parceiro modelo do parceiro escolhido, sem apagar a escolhida à mão.
let competenciaAMao = false
let categoriaAMao = false
let agenteVisto = ''
// M-1120 (4): o Editar aberto pelo Pago (ou pela recusa do servidor) mostra o aviso e as bordas do que falta.
const paraPagar = ref(false)
function abrir(c: Conta | null, { paraPagar: pelaBaixa = false }: { paraPagar?: boolean } = {}) {
  if (!podeEditar.value) return
  editando.value = c
  paraPagar.value = pelaBaixa && !!c
  const f = c ? formularioDe(c) : { ...formularioVazio(), emissao: hojeBrasilia() }
  // A conta antiga (sem Mês de referência) mostra o que o servidor calcularia; só vai no PATCH se mudar.
  if (!f.competencia) f.competencia = competenciaPadrao(f)
  Object.assign(form, f)
  antes = { ...form }
  competenciaAMao = !!c && form.competencia !== competenciaPadrao(form)
  categoriaAMao = !!form.categoria_id
  agenteVisto = form.agente_id
  erroJanela.value = null
  esquecerPrevia()
  janela.value = true
  void carregarCadastros()
}
watch(
  () => [form.emissao, form.vencimento],
  () => {
    if (janela.value && !competenciaAMao) form.competencia = competenciaPadrao(form)
  },
)
function mudarCompetencia(valor: string) {
  competenciaAMao = !!valor
  form.competencia = valor || competenciaPadrao(form)
}
watch(
  () => form.agente_id,
  (id) => {
    if (!janela.value || id === agenteVisto) return
    agenteVisto = id
    if (categoriaAMao) return
    const sugerida = agentes.value.find((a) => a.id === id)?.modelo_categoria_id ?? ''
    form.categoria_id = categorias.value.some((x) => x.id === sugerida) ? sugerida : ''
  },
)
function mudarCategoria(id: string) {
  form.categoria_id = id
  categoriaAMao = !!id
}
// A Conta financeira prevista é da Empresa da conta: trocou a Empresa, a de outra sai.
watch(
  () => form.company_id,
  () => {
    if (form.banco_id && !contasDaEmpresa.value.some((b) => b.id === form.banco_id)) form.banco_id = ''
  },
)

// No Editar, o que a conta já tem e não veio na lista (inativo ou de antes) continua no campo, com o nome dela.
function comAtual<T extends Opcao>(lista: T[], id: string | null | undefined, nome: string | null | undefined, extra: Omit<T, 'id' | 'nome'>): T[] {
  if (!id || lista.some((x) => x.id === id)) return lista
  return [...lista, { ...extra, id, nome: nome || '—' } as T]
}
const empresasDaJanela = computed(() => comAtual(empresas.value, editando.value?.company_id, editando.value?.empresa, {}))
const agentesDaJanela = computed(() => comAtual(agentes.value, editando.value?.agente_id, editando.value?.agente, { modelo_categoria_id: null }))
const categoriasDaJanela = computed(() => comAtual(categorias.value, editando.value?.categoria_id, editando.value?.categoria, { aparece_em: '', grupo_id: null }))
const contasDaEmpresa = computed(() => {
  const e = editando.value
  const lista = contasFinanceiras.value.filter((b) => !!form.company_id && b.company_id === form.company_id)
  return e?.company_id === form.company_id
    ? comAtual(lista, e?.banco_id, e?.conta_financeira, { company_id: e?.company_id ?? null, empresa: e?.empresa ?? null })
    : lista
})

// ── (+) do Parceiro: só o administrador; só o nome, em minúsculas (como o "+ Incluir parceiro" da Cotação). O
// parceiro novo entra na lista e já fica escolhido; o resto se completa em Cadastros › Financeiro › Parceiro.
const janelaParceiro = ref(false)
const nomeParceiro = ref('')
const erroParceiro = ref<string | null>(null)
const incluindoParceiro = ref(false)
const campoNomeParceiro = ref<HTMLInputElement | null>(null)
async function abrirIncluirParceiro() {
  if (!isAdmin.value || incluindoParceiro.value) return
  nomeParceiro.value = ''
  erroParceiro.value = null
  janelaParceiro.value = true
  await nextTick()
  campoNomeParceiro.value?.focus()
}
function fecharIncluirParceiro() {
  if (!incluindoParceiro.value) janelaParceiro.value = false
}
function digitarNomeParceiro(ev: Event) {
  const el = ev.target as HTMLInputElement
  const ini = el.selectionStart
  const fim = el.selectionEnd
  nomeParceiro.value = el.value.toLowerCase()
  el.value = nomeParceiro.value
  if (ini != null && fim != null) el.setSelectionRange(ini, fim)
}
async function incluirParceiro() {
  if (incluindoParceiro.value) return
  const nome = nomeParceiro.value.trim()
  if (!nome) {
    erroParceiro.value = 'Digite o nome do parceiro.'
    return
  }
  incluindoParceiro.value = true
  erroParceiro.value = null
  try {
    const novo = await api<{ id: string; nome: string }>('/api/financeiro/parceiros', { method: 'POST', body: { nome } })
    const ordem = new Intl.Collator('pt-BR', { sensitivity: 'base', numeric: true })
    agentes.value = [...agentes.value.filter((a) => a.id !== novo.id), { id: novo.id, nome: novo.nome, modelo_categoria_id: null }]
      .sort((a, b) => ordem.compare(a.nome, b.nome))
    form.agente_id = novo.id
    janelaParceiro.value = false
  } catch (e) {
    erroParceiro.value = msgErro(e)
  } finally {
    incluindoParceiro.value = false
  }
}
function fechar() {
  if (salvando.value || incluindoParceiro.value) return
  janelaParceiro.value = false
  janela.value = false
  editando.value = null
  paraPagar.value = false
  esquecerPrevia()
}
// M-1120 (4, 5): o aviso e as bordas, pelo que o formulário tem AGORA (somem conforme a pessoa preenche).
const faltamNoForm = computed<Obrigatorio[]>(() => (paraPagar.value && editando.value ? faltaParaPagar(form) : []))
const avisoPagar = computed(() => avisoParaPagar(faltamNoForm.value))
const bordaFalta = (campo: Obrigatorio) => (faltamNoForm.value.includes(campo) ? 'border-destructive ring-1 ring-destructive' : '')
// Empresa *, Categoria * e Centro de custo * na Pagar (no Editar também: são o que o Pago pede); na Receber, como era.
const asterisco = (campo: Obrigatorio) =>
  (temPago || (!editando.value && campo !== 'centro_custo_id') ? ' *' : '')
// Frequência e Parcelamento: um de cada vez (marcar um desmarca o outro).
function marcarRepeticao(r: 'frequencia' | 'parcelamento', sim: boolean) {
  form.repeticao = sim ? r : 'nenhuma'
}
const rotuloVencimento = computed(() => (form.repeticao === 'nenhuma' || editando.value ? 'Vencimento' : '1º vencimento'))

// A lista que será lançada, do servidor (as mesmas regras do lançar). Atualiza 300 ms depois de
// a pessoa parar de digitar; sem Fornecedor/Cliente ou vencimento, diz o que falta. `previaDe` =
// o formulário daquela lista: o Lançar só vale quando ela é a do formulário de agora (a pessoa
// sempre vê o que vai lançar; resposta velha, de antes de reabrir ou de mudar, não entra).
const previa = ref<PreviaItem[]>([])
const previaAviso = ref<string | null>(null)
const previaCarregando = ref(false)
const previaDe = ref<string | null>(null)
// A prévia que o servidor recusou ou que não chegou (erro, rede): o Lançar não grava às cegas,
// vira "Tentar de novo" e só pede a lista outra vez.
const previaFalhou = ref(false)
let previaN = 0
let relogio: ReturnType<typeof setTimeout> | undefined
const formAgora = computed(() => JSON.stringify(form))
const previaEmDia = computed(() => previaDe.value === formAgora.value && !previaCarregando.value)
watch(
  () => (janela.value && !editando.value ? formAgora.value : null),
  (v) => {
    clearTimeout(relogio)
    if (v != null) relogio = setTimeout(atualizarPrevia, 300)
  },
)
function esquecerPrevia() {
  clearTimeout(relogio)
  previaN++
  previa.value = []
  previaAviso.value = null
  previaCarregando.value = false
  previaDe.value = null
  previaFalhou.value = false
}
async function atualizarPrevia() {
  clearTimeout(relogio)
  const n = ++previaN
  const de = formAgora.value
  const r = corpoDo(form, tipo, { incluir: true })
  if ('erro' in r) {
    previa.value = []
    previaAviso.value = r.erro
    previaCarregando.value = false
    previaDe.value = de
    previaFalhou.value = false
    return
  }
  previaCarregando.value = true
  try {
    const lista = await api<PreviaItem[]>(`${base}/previa`, { method: 'POST', body: r.corpo })
    if (n === previaN) {
      previa.value = lista
      previaAviso.value = null
      previaDe.value = de
      previaFalhou.value = false
    }
  } catch (e) {
    if (n === previaN) {
      previa.value = []
      previaAviso.value = msgErro(e)
      previaDe.value = de
      previaFalhou.value = true
    }
  } finally {
    if (n === previaN) previaCarregando.value = false
  }
}
const totalPrevia = computed(() => totalDa(previa.value))

async function salvar() {
  if (salvando.value) return
  // Incluir com a lista de outro formulário (Enter logo depois de digitar) ou com a lista que
  // falhou: pede a lista de novo e espera a pessoa conferir e lançar; nunca grava sem ela.
  if (!editando.value && (!previaEmDia.value || previaFalhou.value)) {
    if (!previaCarregando.value) await atualizarPrevia()
    erroJanela.value = previaFalhou.value ? previaAviso.value : null
    return
  }
  // M-1102 (5): Empresa e Categoria obrigatórias só no Incluir.
  const r = corpoDo(form, tipo, { incluir: !editando.value })
  if ('erro' in r) {
    erroJanela.value = r.erro
    return
  }
  salvando.value = true
  erroJanela.value = null
  try {
    if (editando.value) {
      const m = mudancasDa(antes, form, r.corpo)
      if (Object.keys(m).length) await api(`${base}/${editando.value.id}`, { method: 'PATCH', body: m })
    } else {
      await api(base, { method: 'POST', body: r.corpo })
    }
    salvando.value = false
    fechar()
    await carregar()
  } catch (e) {
    erroJanela.value = msgErro(e)
  } finally {
    salvando.value = false
  }
}
</script>

<template>
  <div class="space-y-3">
    <div class="flex flex-wrap items-center gap-2" data-barra-contas>
      <div class="inline-flex overflow-hidden rounded border text-sm md:h-7" role="group" aria-label="Em aberto ou pagas" data-estado>
        <button
          v-for="e in ESTADOS"
          :key="e.valor"
          type="button"
          class="border-l px-2 first:border-l-0"
          :class="estado === e.valor ? 'bg-primary font-medium text-primary-foreground' : 'bg-background hover:bg-muted/50'"
          :aria-pressed="estado === e.valor"
          :data-estado-opcao="e.valor"
          @click="estado = e.valor"
        >{{ e.rotulo }}<span v-if="e.valor !== 'todas'" class="ml-1 tabular-nums opacity-80">{{ quantas(e.valor) }}</span></button>
      </div>
      <div class="relative flex-1 min-w-[200px] max-w-sm">
        <Search class="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
        <input
          v-model="busca"
          placeholder="Buscar conta…"
          class="h-7 border rounded pl-7 pr-2 py-0 text-sm bg-background w-full"
          data-campo="busca-contas"
        />
      </div>
      <!-- Centro de custo ▾ e (M-1102) Empresa ▾, Categoria ▾ e Situação ▾: as caixas do Filtrar da coluna. -->
      <PopoverRoot v-for="f in FILTROS_DA_BARRA" :key="f.chave">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': filtroLigado(f.chave) }"
            v-bind="{ [`data-filtro-${f.chave}`]: '' }"
          >
            {{ f.rotulo }}
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            v-bind="{ [`data-menu-${f.chave}`]: '' }"
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <div class="flex items-center gap-2 px-1 pb-1 text-xs">
              <button type="button" class="text-primary hover:underline" @click="filtros[f.chave] = []">Marcar todos</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" @click="filtros[f.chave] = opcoes[f.chave].map((o) => o.valor)">Limpar</button>
            </div>
            <div class="max-h-72 overflow-y-auto border-t pt-1">
              <label
                v-for="o in opcoes[f.chave]"
                :key="o.valor"
                class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
              >
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="!(filtros[f.chave] ?? []).includes(o.valor)"
                  @change="marcarNaBarra(f.chave, o.valor, ($event.target as HTMLInputElement).checked)"
                />
                <span class="truncate">{{ o.rotulo }}</span>
              </label>
              <p v-if="!opcoes[f.chave].length" class="px-1 py-1 text-xs text-muted-foreground">Nenhuma conta na lista.</p>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <LayoutColunasMenu
        v-model:ocultas="colunasOcultas"
        :colunas="colunasOrdenadas"
        :filtros="filtros"
        :opcoes="opcoes"
        :ordem="ordem"
        @filtrar="filtrar"
      />
      <button class="btn btn-sm h-7 py-0" :disabled="!visiveis.length" data-acao="excel" @click="exportarExcel">
        <Download class="h-4 w-4 mr-1" /> Excel
      </button>
      <button class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
        <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
      </button>
      <button
        type="button"
        class="btn btn-sm h-7 py-0"
        :disabled="!podeEditar"
        :title="podeEditar ? undefined : SEM_PERMISSAO"
        data-acao="incluir"
        @click="abrir(null)"
      >
        <Plus class="size-4 mr-1" /> Incluir
      </button>
      <SelecaoLoteBarra :selecao="selecao" class="ml-auto">
        <template #janela="{ itens }">
          <div class="max-h-48 overflow-y-auto rounded border" data-contas-janela>
            <table class="w-full text-xs">
              <thead class="sticky top-0 bg-background">
                <tr class="border-b text-left text-muted-foreground">
                  <th class="px-2 py-1 font-medium">{{ aba.agente }}</th>
                  <th class="px-2 py-1 font-medium">Parcela</th>
                  <th class="px-2 py-1 text-right font-medium">Valor</th>
                  <th class="px-2 py-1 font-medium">Vencimento</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="c in itens" :key="c.id" class="border-b last:border-b-0 align-top">
                  <td class="px-2 py-1 break-words">{{ c.agente || '—' }}</td>
                  <td class="px-2 py-1 break-words">{{ c.parcela }}</td>
                  <td class="px-2 py-1 text-right whitespace-nowrap">{{ valorBr(c.valor) || '—' }}</td>
                  <td class="px-2 py-1 whitespace-nowrap">{{ dataBr(c.vencimento) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p class="text-xs" data-texto="total">
            Total: <span class="font-semibold">{{ totalJanela.reais }}</span>
            <span v-if="totalJanela.semValor" class="text-muted-foreground"> · {{ numeroLote(totalJanela.semValor) }} sem valor</span>
          </p>
          <p
            class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs font-medium text-destructive"
            data-aviso="dinheiro"
          >{{ AVISO_DINHEIRO }}</p>
          <p
            v-if="pagasJanela"
            class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs font-medium text-destructive"
            data-aviso="pagas"
          >{{ pagasJanela }}</p>
          <p
            v-if="liberaJanela"
            class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs font-medium text-destructive"
            data-aviso="libera"
          >{{ liberaJanela }}</p>
          <p class="text-xs text-muted-foreground" data-aviso="sem-desfazer">{{ SEM_DESFAZER }}</p>
        </template>
      </SelecaoLoteBarra>
    </div>

    <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4" /> {{ erro }}
    </div>

    <div v-if="feito" class="flex items-center gap-2 rounded border bg-muted/40 px-3 py-2 text-sm" role="status" data-feito>
      <span>{{ feito.texto }}</span>
      <button v-if="feito.conta.pago_em" type="button" class="text-primary hover:underline disabled:opacity-50" :disabled="gravandoPago" data-acao="desfazer-aviso" @click="gravarPago(feito.conta, null)">Desfazer</button>
      <button type="button" class="ml-auto p-1 hover:bg-muted rounded" title="Fechar o aviso" @click="feito = null"><X class="h-3.5 w-3.5" /></button>
    </div>
    <div v-if="erroPago && !pagando" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert" data-erro-pago>
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erroPago }}
      <button type="button" class="ml-auto p-1 hover:bg-muted rounded" title="Fechar o aviso" @click="erroPago = null"><X class="h-3.5 w-3.5" /></button>
    </div>

    <SelecaoLoteResultado :selecao="selecao" />

    <div class="hidden md:block rounded border-[0.75px] overflow-x-auto">
      <table class="tabela-padrao w-full text-sm min-w-[700px] border-collapse" :data-tabela-contas="tipo">
        <thead>
          <tr>
            <th class="px-2 py-2 w-8 whitespace-nowrap" aria-label="Seleção" data-coluna="selecao"></th>
            <th v-for="coluna in colunasVisiveis" :key="coluna.chave" class="px-3 py-2 whitespace-nowrap" :class="{ 'text-left': coluna.esquerda }" v-bind="ordem.cabecalho(coluna.chave)">{{ coluna.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="carregando && !contas.length">
            <td :colspan="colunasVisiveis.length + 1" class="px-3 py-6 text-center text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-else-if="!visiveis.length">
            <td :colspan="colunasVisiveis.length + 1" class="px-3 py-6 text-center text-muted-foreground" data-vazio>
              {{ vazio }}
            </td>
          </tr>
          <tr
            v-for="c in visiveis"
            :key="c.id"
            :class="{ 'cursor-pointer': podeEditar }"
            :data-conta="c.id"
            @click="abrirLinha(c)"
          >
            <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="c" />
            </td>
            <td
              v-for="coluna in colunasVisiveis"
              :key="coluna.chave"
              class="px-3 py-2"
              :class="coluna.esquerda ? 'text-left' : 'whitespace-nowrap'"
              :data-coluna="coluna.chave"
            >
              <template v-if="coluna.chave === 'observacao'">
                <span class="whitespace-pre-line">{{ celula(c, 'observacao') }}</span>
                <span v-if="c.motivo" class="block whitespace-pre-line text-xs text-muted-foreground" data-motivo>{{ c.motivo }}</span>
              </template>
              <!-- M-1120 (3): na Pagar, o nome à esquerda e o cartão vermelho (o MESMO da tela Vendas) encostado na direita
                   da coluna, quando falta empresa, categoria ou centro de custo. O clique nele abre a conta, como a linha. -->
              <span v-else-if="coluna.chave === 'empresa' && temPago" class="flex items-center justify-between gap-2" data-empresa>
                <span class="min-w-0">{{ celula(c, 'empresa') }}</span>
                <span
                  v-if="faltamDa(c).length"
                  class="block h-[10px] w-[7px] shrink-0 rotate-12 rounded-[1px] bg-red-600 shadow-sm"
                  role="img"
                  :title="textoDoCartao(faltamDa(c))"
                  :aria-label="textoDoCartao(faltamDa(c))"
                  data-cartao-falta
                />
              </span>
              <!-- M-1120 (8): o número à esquerda e o copiar encostado na direita da coluna (o mesmo lugar em todas). -->
              <span v-else-if="coluna.chave === 'pagamento' && c.pagamento" class="flex items-center justify-between gap-2" data-pagamento>
                <span class="min-w-0">
                  <span class="block text-[11px] leading-tight text-muted-foreground">{{ rotuloDoPagamento(c.pagamento) }}</span>
                  <span class="[overflow-wrap:anywhere]">{{ textoDoPagamento(c.pagamento) }}</span>
                </span>
                <CopiarTexto :texto="textoDoPagamento(c.pagamento)" :rotulo="c.pagamento.forma === 'pix' ? 'Copiar a chave PIX' : 'Copiar os dados da conta'" />
              </span>
              <!-- M-1102 (3): a Origem leva à tela de onde a conta veio; o clique no link não abre o Editar. -->
              <span v-else-if="coluna.chave === 'origem' && linkDaOrigem(c)" @click.stop>
                <NuxtLink :to="linkDaOrigem(c) ?? ''" class="text-primary hover:underline" data-origem-link>{{ celula(c, 'origem') }}</NuxtLink>
              </span>
              <template v-else-if="coluna.chave === 'pago'">
                <span v-if="c.pago_em" :title="c.pago_por ? `Baixa de ${c.pago_por}` : undefined">{{ dataBr(c.pago_em) }}</span>
                <button v-else type="button" class="btn btn-sm h-6 px-2 py-0 text-xs" :disabled="!podeEditar" :title="podeEditar ? 'Já paguei: dar baixa' : SEM_PERMISSAO" data-acao="pago" @click.stop="abrirPago(c)">Pago</button>
              </template>
              <template v-else>{{ celula(c, coluna.chave) }}</template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Celular: um cartão por conta, com as mesmas colunas do Layout. -->
    <div class="md:hidden space-y-2">
      <div
        v-for="c in visiveis"
        :key="c.id"
        class="relative border rounded-md p-3 pl-8 hover:bg-muted/20"
        :class="{ 'cursor-pointer': podeEditar }"
        :data-cartao="c.id"
        @click="abrirLinha(c)"
      >
        <SelecaoLoteCaixa :selecao="selecao" :item="c" canto />
        <div class="grid grid-cols-2 gap-x-3 gap-y-1 text-xs" data-cartao-miolo>
          <div v-for="coluna in colunasVisiveis" :key="coluna.chave" :data-campo="coluna.chave" class="break-words" :class="{ 'col-span-2': coluna.esquerda }">
            <span class="mr-1 text-muted-foreground">{{ coluna.rotulo }}:</span>
            <button v-if="coluna.chave === 'pago' && !c.pago_em" type="button" class="btn btn-sm h-7 px-3 py-0" :disabled="!podeEditar" :title="podeEditar ? undefined : SEM_PERMISSAO" data-acao="pago" @click.stop="abrirPago(c)">Pago</button>
            <!-- M-1120 (3): no celular não há mouse: o cartão ao lado da empresa, com o que falta escrito. -->
            <span v-else-if="coluna.chave === 'empresa' && faltamDa(c).length" class="inline-flex flex-wrap items-center gap-x-1.5 align-middle" data-empresa>
              <span>{{ celula(c, 'empresa') }}</span>
              <span class="block h-[10px] w-[7px] shrink-0 rotate-12 rounded-[1px] bg-red-600 shadow-sm" aria-hidden="true" data-cartao-falta />
              <span class="text-red-600" data-cartao-texto>{{ textoDoCartao(faltamDa(c)) }}</span>
            </span>
            <span v-else-if="coluna.chave === 'pagamento' && c.pagamento" class="inline-flex items-center gap-1 align-middle">
              <span class="[overflow-wrap:anywhere]">{{ rotuloDoPagamento(c.pagamento) }} {{ textoDoPagamento(c.pagamento) }}</span>
              <CopiarTexto :texto="textoDoPagamento(c.pagamento)" :rotulo="c.pagamento.forma === 'pix' ? 'Copiar a chave PIX' : 'Copiar os dados da conta'" />
            </span>
            <span v-else-if="coluna.chave === 'origem' && linkDaOrigem(c)" @click.stop>
              <NuxtLink :to="linkDaOrigem(c) ?? ''" class="text-primary hover:underline" data-origem-link>{{ celula(c, 'origem') }}</NuxtLink>
            </span>
            <template v-else>
              <span class="whitespace-pre-line">{{ celula(c, coluna.chave) }}</span>
              <span v-if="coluna.chave === 'observacao' && c.motivo" class="block whitespace-pre-line text-muted-foreground" data-motivo>{{ c.motivo }}</span>
            </template>
          </div>
        </div>
      </div>
      <div v-if="!carregando && !visiveis.length" class="text-center text-sm text-muted-foreground py-6 border rounded-md">
        {{ vazio }}
      </div>
    </div>

    <ContaPagoJanela
      v-if="pagando"
      :conta="pagando"
      :hoje="hojeIso()"
      :gravando="gravandoPago"
      :erro="erroPago"
      @fechar="pagando = null; erroPago = null"
      @pagar="gravarPago(pagando, $event)"
      @desfazer="gravarPago(pagando, null)"
    />

    <!-- Incluir / editar -->
    <div
      v-if="janela"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="conta"
      @click.self="fechar"
    >
      <form class="w-full max-w-xl max-h-[calc(100vh-32px)] overflow-y-auto rounded-lg border border-border bg-background p-4 shadow-xl space-y-3" @submit.prevent="salvar">
        <div class="flex items-center justify-between">
          <h3 class="font-semibold text-sm">{{ editando ? aba.editar : aba.incluir }}</h3>
          <button type="button" class="p-1 hover:bg-muted rounded" title="Fechar" @click="fechar"><X class="h-4 w-4" /></button>
        </div>
        <!-- M-1120 (4): aberto pelo Pago, o que falta para pagar (some quando tudo estiver preenchido). -->
        <div v-if="avisoPagar" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs font-medium text-destructive flex items-center gap-2" role="alert" data-aviso="para-pagar">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ avisoPagar }}
        </div>
        <div v-if="erroJanela" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2" role="alert" data-erro-janela>
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ erroJanela }}
        </div>
        <p v-if="erroCadastros" class="text-xs text-destructive">{{ erroCadastros }}</p>

        <!-- M-1102 (5): 2 colunas — Empresa* | Parceiro* (+); Categoria* | Centro de custo; Valor | Nº do documento;
             Emissão | Mês de referência; Vencimento* | Conta financeira prevista; depois Histórico e Repetição. -->
        <div class="grid grid-cols-2 gap-2" data-campos-conta>
          <label class="block text-xs text-muted-foreground">
            Empresa{{ asterisco('company_id') }}
            <select v-model="form.company_id" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" :class="bordaFalta('company_id')" :aria-invalid="faltamNoForm.includes('company_id') || undefined" data-campo="company_id">
              <option value="">—</option>
              <option v-for="e in empresasDaJanela" :key="e.id" :value="e.id">{{ e.nome }}</option>
            </select>
          </label>
          <div class="block text-xs text-muted-foreground">
            <label for="conta-agente">{{ aba.agente }} *</label>
            <div class="mt-1 flex gap-1">
              <select id="conta-agente" v-model="form.agente_id" class="min-w-0 flex-1 h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="agente_id">
                <option value="">—</option>
                <option v-for="a in agentesDaJanela" :key="a.id" :value="a.id">{{ a.nome }}</option>
              </select>
              <button
                v-if="isAdmin"
                type="button"
                class="btn btn-sm h-8 w-8 shrink-0 p-0"
                title="Incluir parceiro"
                aria-label="Incluir parceiro"
                data-acao="incluir-parceiro"
                @click="abrirIncluirParceiro"
              ><Plus class="size-4" /></button>
            </div>
          </div>
          <label class="block text-xs text-muted-foreground">
            Categoria{{ asterisco('categoria_id') }}
            <select :value="form.categoria_id" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" :class="bordaFalta('categoria_id')" :aria-invalid="faltamNoForm.includes('categoria_id') || undefined" data-campo="categoria_id" @change="mudarCategoria(($event.target as HTMLSelectElement).value)">
              <option value="">—</option>
              <option v-for="c in categoriasDaJanela" :key="c.id" :value="c.id">{{ c.nome }}</option>
            </select>
          </label>
          <label class="block text-xs text-muted-foreground">
            Centro de custo{{ asterisco('centro_custo_id') }}
            <select v-model="form.centro_custo_id" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" :class="bordaFalta('centro_custo_id')" :aria-invalid="faltamNoForm.includes('centro_custo_id') || undefined" data-campo="centro_custo_id">
              <option value="">—</option>
              <option v-for="c in centros" :key="c.id" :value="c.id">{{ c.nome }}</option>
            </select>
          </label>
          <label class="block text-xs text-muted-foreground">
            Valor
            <input v-model="form.valor" type="text" inputmode="decimal" placeholder="ex: 1.500,00" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="valor" />
          </label>
          <label class="block text-xs text-muted-foreground">
            Nº do documento
            <input v-model="form.numero_documento" type="text" :maxlength="NUMERO_DOCUMENTO_MAX" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="numero_documento" />
          </label>
          <label class="block text-xs text-muted-foreground">
            Emissão
            <input v-model="form.emissao" type="date" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="emissao" />
          </label>
          <label class="block text-xs text-muted-foreground">
            Mês de referência
            <input :value="form.competencia" type="month" placeholder="mm/aaaa" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="competencia" @change="mudarCompetencia(($event.target as HTMLInputElement).value)" />
          </label>
          <label class="block text-xs text-muted-foreground">
            {{ rotuloVencimento }} *
            <input v-model="form.vencimento" type="date" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="vencimento" />
          </label>
          <label class="block text-xs text-muted-foreground">
            Conta financeira prevista
            <select v-model="form.banco_id" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground disabled:opacity-60" :disabled="!form.company_id" :title="form.company_id ? undefined : 'Escolha a empresa antes'" data-campo="banco_id">
              <option value="">—</option>
              <option v-for="b in contasDaEmpresa" :key="b.id" :value="b.id">{{ b.nome }}</option>
            </select>
          </label>
        </div>
        <p v-if="!erroCadastros && !agentes.length" class="text-xs text-muted-foreground" data-aviso="sem-agente">
          Nenhum {{ aba.agente.toLowerCase() }} cadastrado. Cadastre em
          <NuxtLink v-if="isAdmin" :to="aba.cadastro" class="text-primary hover:underline">Cadastros › Financeiro › {{ aba.agente }}</NuxtLink>
          <template v-else>Cadastros › Financeiro › {{ aba.agente }} (só o administrador)</template>.
        </p>
        <label class="block text-xs text-muted-foreground">
          Histórico
          <textarea v-model="form.observacao" rows="3" maxlength="2000" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground resize-y" data-campo="observacao" />
        </label>

        <!-- Editar: a posição fica como está. -->
        <p v-if="editando" class="text-xs text-muted-foreground" data-texto="parcela">
          Parcela: <span class="text-foreground">{{ editando.parcela }}</span>
        </p>

        <!-- Repetição: Frequência OU Parcelamento (só no Incluir). -->
        <fieldset v-else class="rounded border px-3 py-2 space-y-2" data-repeticao>
          <legend class="px-1 text-xs text-muted-foreground">Repetição</legend>
          <div class="flex gap-4 text-sm">
            <label class="flex items-center gap-1.5 cursor-pointer">
              <input type="checkbox" class="size-4 accent-primary" :checked="form.repeticao === 'frequencia'" data-repeticao-opcao="frequencia" @change="marcarRepeticao('frequencia', ($event.target as HTMLInputElement).checked)" />
              Frequência
            </label>
            <label class="flex items-center gap-1.5 cursor-pointer">
              <input type="checkbox" class="size-4 accent-primary" :checked="form.repeticao === 'parcelamento'" data-repeticao-opcao="parcelamento" @change="marcarRepeticao('parcelamento', ($event.target as HTMLInputElement).checked)" />
              Parcelamento
            </label>
          </div>
          <p v-if="form.repeticao === 'nenhuma'" class="text-xs text-muted-foreground">Sem marcar nenhuma: só uma conta, com Parcela “—”.</p>
          <label v-if="form.repeticao === 'frequencia'" class="block text-xs text-muted-foreground">
            Frequência (lança sempre 1 ano)
            <select v-model="form.frequencia" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="frequencia">
              <option v-for="f in FREQUENCIAS" :key="f.valor" :value="f.valor">{{ f.rotulo }} — {{ f.contas }} conta{{ f.contas === 1 ? '' : 's' }}</option>
            </select>
          </label>
          <div v-if="form.repeticao === 'parcelamento'" class="grid grid-cols-2 gap-2">
            <label class="block text-xs text-muted-foreground">
              Nº de parcelas
              <input v-model="form.parcelas" type="number" min="2" :max="PARCELAS_MAX" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="parcelas" />
            </label>
            <label class="block text-xs text-muted-foreground">
              Intervalo
              <select class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="intervalo">
                <option value="mensal" selected>Mensal</option>
              </select>
            </label>
            <fieldset class="col-span-2 text-xs text-muted-foreground">
              <legend>O valor é</legend>
              <div class="mt-1 flex gap-4 text-sm text-foreground">
                <label class="flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.valor_e" type="radio" value="total" class="accent-primary" data-valor-e="total" />
                  Total (divide nas parcelas)
                </label>
                <label class="flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.valor_e" type="radio" value="parcela" class="accent-primary" data-valor-e="parcela" />
                  De cada parcela
                </label>
              </div>
            </fieldset>
          </div>
        </fieldset>

        <!-- A lista que será lançada (do servidor), antes de lançar. -->
        <div v-if="!editando" class="space-y-1" data-previa>
          <p class="text-xs text-muted-foreground">
            Contas que serão lançadas
            <template v-if="previa.length">: <span class="text-foreground font-medium">{{ previa.length }}</span> · total {{ totalPrevia.reais }}</template>
            <Loader2 v-if="previaCarregando" class="inline h-3 w-3 animate-spin ml-1" />
          </p>
          <p v-if="previaAviso" class="text-xs text-muted-foreground" data-previa-aviso>{{ previaAviso }}</p>
          <div v-else-if="previa.length" class="max-h-48 overflow-y-auto rounded border">
            <table class="w-full text-xs">
              <thead class="sticky top-0 bg-background">
                <tr class="border-b text-left text-muted-foreground">
                  <th class="px-2 py-1 font-medium">Parcela</th>
                  <th class="px-2 py-1 font-medium">Vencimento</th>
                  <th class="px-2 py-1 text-right font-medium">Valor</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(p, i) in previa" :key="i" class="border-b last:border-b-0">
                  <td class="px-2 py-1">{{ p.parcela }}</td>
                  <td class="px-2 py-1 whitespace-nowrap">{{ dataBr(p.vencimento) }}</td>
                  <td class="px-2 py-1 text-right whitespace-nowrap">{{ valorBr(p.valor) || '—' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div class="flex justify-end gap-2 pt-1">
          <button type="button" class="btn btn-sm h-7 py-0" :disabled="salvando" @click="fechar">Cancelar</button>
          <button type="submit" class="btn btn-sm btn-primary h-7 py-0" :disabled="salvando || (!editando && !previaEmDia)" data-acao="salvar">
            <Loader2 v-if="salvando" class="h-3.5 w-3.5 mr-1 animate-spin" />
            {{ editando ? 'Salvar' : previaFalhou ? 'Tentar de novo' : previa.length > 1 ? `Lançar ${previa.length} contas` : 'Lançar' }}
          </button>
        </div>
      </form>
    </div>

    <!-- (+) do Parceiro: só o nome (o resto se completa em Cadastros › Financeiro › Parceiro). -->
    <div
      v-if="janelaParceiro"
      class="fixed inset-0 z-[60] flex items-center justify-center bg-black/40 p-4"
      data-janela="parceiro"
      @click.self="fecharIncluirParceiro"
      @keydown.esc="fecharIncluirParceiro"
    >
      <form role="dialog" aria-modal="true" aria-labelledby="conta-incluir-parceiro" class="w-full max-w-sm rounded-lg border border-border bg-background p-4 shadow-xl space-y-3" @submit.prevent="incluirParceiro">
        <div class="flex items-center justify-between">
          <h3 id="conta-incluir-parceiro" class="font-semibold text-sm">Incluir parceiro</h3>
          <button type="button" class="p-1 hover:bg-muted rounded" title="Fechar" :disabled="incluindoParceiro" @click="fecharIncluirParceiro"><X class="h-4 w-4" /></button>
        </div>
        <label class="block text-xs text-muted-foreground">
          Nome *
          <input
            ref="campoNomeParceiro"
            :value="nomeParceiro"
            type="text"
            autocomplete="off"
            class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground"
            :disabled="incluindoParceiro"
            data-campo="nome-parceiro"
            @input="digitarNomeParceiro"
          />
          <span class="mt-1 block text-[11px]">Fica em letras minúsculas. O resto se completa em Cadastros › Financeiro › Parceiro.</span>
        </label>
        <p v-if="erroParceiro" class="text-xs text-destructive" role="alert" data-erro-parceiro>{{ erroParceiro }}</p>
        <div class="flex justify-end gap-2">
          <button type="button" class="btn btn-sm h-7 py-0" :disabled="incluindoParceiro" @click="fecharIncluirParceiro">Cancelar</button>
          <button type="submit" class="btn btn-sm btn-primary h-7 py-0" :disabled="incluindoParceiro" data-acao="confirmar-parceiro">
            <Loader2 v-if="incluindoParceiro" class="h-3.5 w-3.5 mr-1 animate-spin" /> Incluir
          </button>
        </div>
      </form>
    </div>
  </div>
</template>
