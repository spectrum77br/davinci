<script setup lang="ts">
// Cadastros › Cadastros › Financeiro › Conta financeira (M-1068, Financeiro fase 1, 17/12/2026,
// prévia 187 aprovada pelo dono: "Pode enviar"). Era a aba Banco da primeira fileira (/bancos, M-443),
// que saiu: o endereço antigo leva para cá (middleware/bancos-conta-financeira.global.ts). A mesma
// permissão de hoje (só administrador: a aba, a página e o servidor) e a mesma rota do servidor
// (/api/bancos, que desde a M-1067 devolve a conta financeira: tipo, nome, saldo inicial, ativa,
// plataforma, a conta de marketplace da carteira, `saca_para` e `contas_marketplace`).
//   - Colunas: Nome | Tipo | Empresa | Banco / plataforma | Agência | Conta | Saldo inicial | Saca para
//     | Contas de marketplace | Ativa. "Banco / plataforma": o banco ou, na carteira, a plataforma.
//     "Saca para" (só carteira): o nome da conta financeira do banco ligado à conta de marketplace;
//     sem banco, "—". "Contas de marketplace" (só banco): o selo azul-claro "N contas" abre a lista
//     das contas de Cadastros › Contas ligadas ao banco; sem nenhuma, "—". Ativa: "Sim"/"Não".
//   - Linhas agrupadas (a linha de grupo do padrão): "BANCO · N CONTAS", "CAIXA · N CONTAS" (só
//     quando houver) e "CARTEIRA · N CONTAS", cada grupo em A–Z pelo Nome. Grupo sem linha à vista
//     (busca, Filtrar) não aparece.
//   - Barra: buscar (nome, empresa, banco) | Layout | Atualizar | + Incluir; à direita, a peça da
//     M-550: Selecionar todos | lixeira | "N contas financeiras · N selecionadas".
//   - Incluir: a linha do alto, como a de antes: Nome *, Tipo *, Empresa *, Banco *, Agência *, Conta *
//     (esses três só no tipo Banco; na carteira, a Plataforma; a empresa não é obrigatória na
//     carteira), Saldo inicial, Ativa (marcada), Salvar e Cancelar. O Nome sugerido é "empresa ·
//     banco" em minúsculas ao escolher a empresa e o banco (até a pessoa digitar o dela).
//   - Editar clicando na célula, como hoje (a célula grava ao sair dela; Tipo, Empresa e Ativa pelo
//     menu). O Saldo inicial pede a senha extra (a de Empresas e do Valuation) e o servidor registra
//     a mudança no Histórico; a carteira lida pela Conciliação não tem saldo inicial digitado.
// Herdado da M-554: a caixinha de seleção na 1ª coluna e o excluir vários (POST
// /api/bancos/excluir-varios: "só conferir" primeiro, cada uma pela exclusão do DELETE); a seleção
// não fica guardada (a busca, o Filtrar do Layout e o Atualizar limpam).
// M-1119 (Prévia 202, 19/12/2026): a subaba Conta financeira de Cadastros › Financeiro › Conta financeira
// (Banco | Categoria | Conta financeira, na quarta fileira; a moldura desconta 390px). A Categoria e o Banco
// vêm dos cadastros da M-1118 (pages/cadastro-conta-financeira-cadastros.vue):
//   - a coluna "Tipo" virou "Categoria" e "Banco / plataforma" virou "Banco" (Layout, Incluir e avisos); as
//     chaves 'tipo' e 'banco' ficam, para quem já guardou ordem ou colunas escondidas;
//   - Categoria: menu com as categorias ativas, A–Z. É o "O que a conta pede" dela (`funciona_como`) que
//     decide os campos: banco = empresa, banco, agência e conta; caixa = só a empresa; carteira = o banco
//     (opcional, como a plataforma de antes) e a empresa opcional;
//   - Banco: menu de escolha única com busca, como o da Empresa: só os ativos da categoria da linha, A–Z
//     ("Nenhum banco cadastrado nesta categoria" quando não há). No caixa, "—". No Incluir, trocar a
//     categoria limpa o banco que não serve;
//   - na linha gravada, trocar a categoria grava na hora quando não falta nada (o banco que não serve fica
//     vazio); se a nova pede dado que falta, a linha abre os campos dela com Salvar e Cancelar e tudo vai
//     numa gravação só;
//   - Empresa em minúsculas na tela (coluna, menus e Filtrar do Layout): só a exibição, o cadastro de
//     Empresas não muda;
//   - as linhas agrupadas pelas categorias do cadastro, A–Z (grupo sem linha não aparece). Em branco,
//     inativo ou já gravado: a linha mostra o que tem, sem erro.
// Vai para o servidor: `categoria_id` e `banco_cadastro_id`; o servidor preenche tipo, banco e plataforma.
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, ChevronDown, Plus, RefreshCw, Search } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { EM_BRANCO, caixasLigado, chaveNome, nomeEscondido, opcoesDeNomes, passaBusca, passaCaixas, semAcento, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { detalheTextoLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'

definePageMeta({
  path: '/cadastros/financeiro-conta-financeira',
  middleware: ['admin'],
})

const { api } = useApi()
const isAdmin = useIsAdmin()

// ── O que vem do servidor (M-1067) ────────────────────────────────────
const ROTA = '/api/bancos'
// M-1119: os cadastros da M-1118 (a categoria e o banco da conta financeira).
const ROTA_CATEGORIAS = '/api/financeiro/contas-financeiras/categorias'
const ROTA_BANCOS_CADASTRO = '/api/financeiro/contas-financeiras/bancos'
type Tipo = 'banco' | 'caixa' | 'carteira'
type ContaMarketplace = { id: string, nome: string, plataforma: string, arquivada: boolean }
// `empresa` é o apelido, só para mostrar; o que se grava é o company_id. O saldo vem em texto
// ("1500.00") ou número; vazio = null.
type Conta = {
  id: string
  company_id: string | null
  empresa: string | null
  banco: string | null
  agencia: string | null
  conta: string | null
  tipo: Tipo
  nome: string
  saldo_inicial: string | number | null
  ativa: boolean
  plataforma: string | null
  store_info_id: string | null
  saca_para: string | null
  contas_marketplace: ContaMarketplace[]
  // M-1118: a categoria (id, nome e o que ela pede) e o banco do cadastro.
  categoria_id?: string | null
  categoria?: string | null
  funciona_como?: Tipo | null
  banco_cadastro_id?: string | null
  // M-1119: a cópia da linha gravada que trocou de categoria e espera o Salvar (os campos que faltam).
  rascunho?: boolean
}
type Empresa = { id: string, apelido: string }
// M-1119: os cadastros. `ativa`/`ativo`: o inativo não se escolhe, mas quem já tem continua mostrando.
type Categoria = { id: string, nome: string, funciona_como: Tipo, ativa: boolean }
type BancoCadastro = { id: string, nome: string, categoria_id: string, ativo: boolean }
// O tipo de antes: só para a linha sem categoria (não deve haver depois da M-1118) ter um grupo.
const TIPOS: { valor: Tipo, rotulo: string }[] = [
  { valor: 'banco', rotulo: 'Banco' },
  { valor: 'caixa', rotulo: 'Caixa' },
  { valor: 'carteira', rotulo: 'Carteira' },
]
const rotuloTipo = (t: string) => TIPOS.find((x) => x.valor === t)?.rotulo ?? t
// Na ordem de fábrica (a do "Ordem original"). M-1119: as chaves 'tipo' e 'banco' ficam (a ordem e as
// colunas escondidas guardadas continuam valendo); os títulos são "Categoria" e "Banco".
const COLUNAS = [
  { chave: 'nome', rotulo: 'Nome' },
  { chave: 'tipo', rotulo: 'Categoria' },
  { chave: 'empresa', rotulo: 'Empresa' },
  { chave: 'banco', rotulo: 'Banco' },
  { chave: 'agencia', rotulo: 'Agência' },
  { chave: 'conta', rotulo: 'Conta' },
  { chave: 'saldo_inicial', rotulo: 'Saldo inicial' },
  { chave: 'saca_para', rotulo: 'Saca para' },
  { chave: 'contas_marketplace', rotulo: 'Contas de marketplace' },
  { chave: 'ativa', rotulo: 'Ativa' },
] as const
type Campo = (typeof COLUNAS)[number]['chave']
// Os que se editam digitando (a célula com o campo por cima). M-1119: o Banco saiu (é escolhido no menu).
const DIGITADOS: Campo[] = ['nome', 'agencia', 'conta', 'saldo_inicial']
// À esquerda: os textos; no centro, o resto.
const ESQUERDA: Campo[] = ['nome', 'empresa', 'saca_para']

const VAZIO = '—'
// Como está no servidor; `lido` = a última leitura deu certo.
const gravados = ref<Conta[]>([])
const lido = ref(false)
const empresas = ref<Empresa[]>([])
const categorias = ref<Categoria[]>([])
const bancosCadastro = ref<BancoCadastro[]>([])
const carregando = ref(false)
const erro = ref<string | null>(null)

function msgErro(e: any): string {
  const detail = e?.data?.detail
  return typeof detail === 'string' ? detail : detail?.mensagem || detail?.code || e?.message || 'erro'
}

// Uma ida ao servidor por vez, na ordem dos cliques: o Atualizar clicado logo depois de mexer numa
// célula só lê quando ela já gravou.
let fila = Promise.resolve()
function naFila(tarefa: () => Promise<void>): Promise<void> {
  erro.value = null
  fila = fila.then(tarefa).catch((e) => { erro.value = msgErro(e) })
  return fila
}
// M-554: o mesmo lugar na fila para a rota de lote (sai depois da célula que ainda grava), mas a
// resposta e o erro voltam para a peça, que mostra o motivo (nada vai para o aviso da tela).
function naVez<T>(tarefa: () => Promise<T>): Promise<T> {
  const vez = fila.then(tarefa)
  fila = vez.then(() => {}, () => {})
  return vez
}

async function carregar() {
  carregando.value = true
  lido.value = false
  try {
    // As empresas e os cadastros primeiro: os menus abrem mesmo se a lista falhar.
    empresas.value = await api<Empresa[]>('/api/companies')
    categorias.value = await api<Categoria[]>(ROTA_CATEGORIAS)
    bancosCadastro.value = await api<BancoCadastro[]>(ROTA_BANCOS_CADASTRO)
    gravados.value = await api<Conta[]>(ROTA)
    lido.value = true
    aplicarFiltros()
  } finally {
    carregando.value = false
  }
}

// ── O texto de cada célula ────────────────────────────────────────────
const brl = new Intl.NumberFormat('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
function saldoTexto(v: Conta['saldo_inicial']): string {
  if (v === null || v === undefined || v === '') return ''
  const n = Number(v)
  return Number.isFinite(n) ? brl.format(n) : String(v)
}
function nContas(n: number): string {
  return `${n} conta${n === 1 ? '' : 's'}`
}
const az = (a: string, b: string) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })
// M-1119: a Empresa aparece sempre em minúsculas nesta tela ("ATLAS" → "atlas"); só a exibição.
const minusculas = (t: string | null | undefined) => (t ?? '').toLocaleLowerCase('pt-BR')

// ── Os cadastros (M-1119) ─────────────────────────────────────────────
const categoriaDe = (id: string | null | undefined) => (id ? categorias.value.find((c) => c.id === id) : undefined)
const bancoDoCadastro = (id: string | null | undefined) => (id ? bancosCadastro.value.find((b) => b.id === id) : undefined)
// O que a conta pede: o da categoria (o servidor manda; o cadastro também sabe); sem ela, o tipo de antes.
function comoDe(row: Conta): Tipo {
  return (row.funciona_como || categoriaDe(row.categoria_id)?.funciona_como || row.tipo) as Tipo
}
// O menu Categoria: as ativas, A–Z.
const categoriasAtivas = computed(() => categorias.value.filter((c) => c.ativa).sort((a, b) => az(a.nome, b.nome)))
// O menu Banco: só os ativos da categoria da linha, A–Z.
function bancosDaCategoria(row: Conta): BancoCadastro[] {
  return bancosCadastro.value
    .filter((b) => b.ativo && !!row.categoria_id && b.categoria_id === row.categoria_id)
    .sort((a, b) => az(a.nome, b.nome))
}
// O banco serve na categoria: é dela (o servidor confere igual).
const serveNa = (bancoId: string | null | undefined, categoriaId: string | null | undefined) =>
  !!bancoId && !!categoriaId && bancoDoCadastro(bancoId)?.categoria_id === categoriaId

// O que a célula mostra (e o que a busca e o Filtrar do Layout leem); vazio = "—" na tela.
function textoDe(row: Conta, campo: Campo): string {
  switch (campo) {
    // A categoria: o nome do cadastro (mesmo inativa) ou o que o servidor mandou.
    case 'tipo': return categoriaDe(row.categoria_id)?.nome ?? row.categoria ?? ''
    case 'empresa': return minusculas(row.empresa)
    // O banco do cadastro (mesmo inativo) ou o texto gravado; no caixa, nada ("—").
    case 'banco': return comoDe(row) === 'caixa' ? '' : (bancoDoCadastro(row.banco_cadastro_id)?.nome ?? row.banco ?? row.plataforma ?? '')
    case 'saldo_inicial': return saldoTexto(row.saldo_inicial)
    case 'saca_para': return row.tipo === 'carteira' ? row.saca_para ?? '' : ''
    case 'contas_marketplace': {
      const n = row.tipo === 'banco' ? row.contas_marketplace?.length ?? 0 : 0
      return n ? nContas(n) : ''
    }
    case 'ativa': return row.ativa ? 'Sim' : 'Não'
    default: return (row[campo] as string | null) ?? ''
  }
}
// A carteira lida pela Conciliação (com conta de marketplace) não tem saldo inicial digitado.
const saldoFixo = (row: Conta) => !!row.store_info_id

// ── Editar e excluir ──────────────────────────────────────────────────
// A célula mostra o valor novo já ao sair dela, por cima do gravado; recusado, o gravado reaparece.
const emEspera = ref<{ id: string, naTela: Partial<Conta> }[]>([])
const contas = computed(() => gravados.value.map((row): Conta =>
  Object.assign({}, row, ...emEspera.value.filter((m) => m.id === row.id).map((m) => m.naTela))))

// `mudou` vai no PATCH; `naTela`, o que a linha mostra.
function gravar(id: string, mudou: Record<string, unknown>, naTela: Partial<Conta> = mudou as Partial<Conta>) {
  emEspera.value.push({ id, naTela })
  return naFila(async () => {
    try {
      const row = gravados.value.find((b) => b.id === id)
      if (!row) return
      const volta = await api<Conta>(`${ROTA}/${id}`, { method: 'PATCH', body: mudou })
      // O servidor devolve a linha inteira (o nome, o "saca para" e o selo mudam junto); sem ela, o
      // que a tela mostrava.
      Object.assign(row, volta && typeof volta === 'object' && 'id' in volta ? volta : naTela)
    } finally {
      emEspera.value.shift() // uma por vez, na ordem: a primeira é esta
    }
  })
}

// O valor que o campo mostra ao entrar (o saldo em "1.500,00").
function valorDoCampo(row: Conta, campo: Campo): string {
  if (campo === 'saldo_inicial') return saldoTexto(row.saldo_inicial)
  return ((row as any)[campo] as string | null) ?? ''
}

// O campo fica por cima do texto da célula e só aparece no foco, já com o valor dela. Esse valor
// fica guardado no campo (defaultValue): sair sem digitar não grava, mesmo que a linha mude no meio.
function preencher(row: Conta, campo: Campo, e: Event) {
  const entrada = e.target as HTMLInputElement
  entrada.value = entrada.defaultValue = valorDoCampo(row, campo)
}
function sair(e: Event) {
  (e.target as HTMLInputElement).blur()
}
function aoSair(row: Conta, campo: Campo, e: Event) {
  const entrada = e.target as HTMLInputElement
  const valor = entrada.value.trim()
  if (valor === entrada.defaultValue) return
  if (campo === 'saldo_inicial') {
    const naTela = { saldo_inicial: valor ? valorSaldo(valor) : null }
    pedirSenha((senha) => gravar(row.id, { saldo_inicial: valor || null, senha }, naTela))
    return
  }
  void gravar(row.id, { [campo]: valor }, { [campo]: valor } as Partial<Conta>)
}
// "1.500,50" → "1500.50" e "1.500" → "1500" (só para a célula mostrar até o servidor responder;
// a mesma leitura do servidor: com vírgula ou só com ponto de milhar, do jeito brasileiro).
const SO_MILHAR = /^[-+]?[1-9]\d{0,2}(\.\d{3})+$/
function valorSaldo(texto: string): string {
  const t = texto.replace(/\s/g, '')
  return t.includes(',') || SO_MILHAR.test(t) ? t.replace(/\./g, '').replace(',', '.') : t
}

// ── A senha extra do Saldo inicial ────────────────────────────────────
// Pedida na hora de gravar o saldo (o servidor confere; nunca fica guardada). Cancelar não grava.
const senhaAberta = ref(false)
const senhaDigitada = ref('')
let aoConfirmarSenha: ((senha: string) => unknown) | null = null
const campoSenha = ref<HTMLInputElement | null>(null)
function pedirSenha(acao: (senha: string) => unknown) {
  aoConfirmarSenha = acao
  senhaDigitada.value = ''
  senhaAberta.value = true
  // O cursor já no campo da senha: digita e Enter.
  void nextTick(() => campoSenha.value?.focus())
}
function confirmarSenha() {
  const acao = aoConfirmarSenha
  const senha = senhaDigitada.value
  if (!acao || !senha) return
  fecharSenha()
  void acao(senha)
}
function fecharSenha() {
  senhaAberta.value = false
  senhaDigitada.value = ''
  aoConfirmarSenha = null
}

// ── Menus (Categoria, Empresa, Banco, Ativa e o selo das contas) ──────
// Um aberto por vez: "<campo>:<id da linha>" ('' = a linha nova).
const menuAberto = ref<string | null>(null)
const buscaEmpresa = ref('')
const buscaBanco = ref('')
const empresasAZ = computed(() => [...empresas.value].sort((a, b) => a.apelido.localeCompare(b.apelido, 'pt-BR')))
function abrirMenu(campo: string, row: Conta, abrir: boolean) {
  menuAberto.value = abrir ? `${campo}:${row.id}` : null
  buscaEmpresa.value = ''
  buscaBanco.value = ''
}
const menuDe = (campo: string, row: Conta) => menuAberto.value === `${campo}:${row.id}`
// A linha que ainda não foi para o servidor: a nova (sem id) ou a gravada que trocou de categoria e
// espera o Salvar (o rascunho): o menu só muda a tela.
const ehRascunho = (row: Conta) => !row.id || !!row.rascunho
// Desmarcar: a linha nova volta a "Escolher empresa"; na gravada, nada muda.
function escolherEmpresa(row: Conta, empresa: Empresa, sim: boolean) {
  const naTela = sim ? { company_id: empresa.id, empresa: empresa.apelido } : { company_id: null, empresa: '' }
  if (ehRascunho(row)) {
    Object.assign(row, naTela)
    if (!row.id) sugerirNome()
  } else if (sim) void gravar(row.id, { company_id: empresa.id }, naTela)
  menuAberto.value = null
}
// O banco do cadastro: o nome dele é o texto do Banco (na carteira, também o da plataforma).
function comBanco(row: Conta, banco: BancoCadastro | null): Partial<Conta> {
  return banco
    ? { banco_cadastro_id: banco.id, banco: banco.nome, plataforma: comoDe(row) === 'carteira' ? banco.nome : null }
    : { banco_cadastro_id: null, banco: '', plataforma: null }
}
// Desmarcar: na linha nova (e no rascunho) limpa; na gravada, só a carteira fica sem banco (no banco
// ele é obrigatório: nada muda).
function escolherBanco(row: Conta, banco: BancoCadastro, sim: boolean) {
  const naTela = comBanco(row, sim ? banco : null)
  if (ehRascunho(row)) {
    Object.assign(row, naTela)
    if (!row.id) sugerirNome()
  } else if (sim && banco.id !== row.banco_cadastro_id) void gravar(row.id, { banco_cadastro_id: banco.id }, naTela)
  else if (!sim && comoDe(row) === 'carteira') void gravar(row.id, { banco_cadastro_id: null }, naTela)
  menuAberto.value = null
}
// A linha com a categoria nova: o que ela pede passa a valer e o banco que não é dela sai (agência,
// conta e empresa ficam).
function comCategoria(row: Conta, cat: Categoria): Partial<Conta> {
  const mudou: Partial<Conta> = { categoria_id: cat.id, categoria: cat.nome, funciona_como: cat.funciona_como, tipo: cat.funciona_como }
  const serve = cat.funciona_como !== 'caixa' && serveNa(row.banco_cadastro_id, cat.id)
  return serve ? mudou : { ...mudou, banco_cadastro_id: null, banco: null, plataforma: null }
}
// O que a categoria da linha pede e falta, na ordem da tela: banco = empresa, banco, agência e conta;
// caixa = a empresa; carteira = nada (o banco e a empresa são opcionais).
function faltando(row: Conta): string[] {
  const como = comoDe(row)
  const falta: string[] = []
  if (como !== 'carteira' && !row.company_id) falta.push('empresa')
  if (como === 'banco') {
    if (!serveNa(row.banco_cadastro_id, row.categoria_id)) falta.push('banco')
    if (!String(row.agencia ?? '').trim()) falta.push('agência')
    if (!String(row.conta ?? '').trim()) falta.push('conta')
  }
  return falta
}
// "empresa, banco, agência e conta"
const juntar = (itens: string[]) => (itens.length > 1 ? `${itens.slice(0, -1).join(', ')} e ${itens.at(-1)}` : itens[0] ?? '')

// ── Trocar a categoria de uma linha gravada (M-1119) ──────────────────
// Sem nada faltando, grava na hora (o banco que não serve fica vazio). Se a categoria nova pede dado que
// a linha não tem, nada grava sozinho: a linha abre os campos que ela pede (`edicao`, a cópia), com
// Salvar e Cancelar, e tudo vai numa gravação só.
const edicao = ref<Conta | null>(null)
const salvandoEdicao = ref(false)
const emEdicao = (row: Conta) => !!edicao.value && edicao.value.id === row.id
// A célula mostra (e o menu muda) a cópia da linha em edição; nas outras, a linha.
const alvoDe = (row: Conta): Conta => (emEdicao(row) ? edicao.value! : row)
function escolherCategoria(row: Conta, cat: Categoria) {
  menuAberto.value = null
  if (row.rascunho) {
    // Voltou à categoria gravada: não há o que salvar.
    const gravada = contas.value.find((b) => b.id === row.id)
    if (gravada && gravada.categoria_id === cat.id) return cancelarEdicao()
    Object.assign(row, comCategoria(row, cat))
    return
  }
  if (!row.id) {
    Object.assign(row, comCategoria(row, cat))
    sugerirNome()
    return
  }
  if (cat.id === row.categoria_id) return
  const nova = { ...row, ...comCategoria(row, cat) } as Conta
  if (faltando(nova).length) {
    edicao.value = { ...nova, agencia: nova.agencia ?? '', conta: nova.conta ?? '', contas_marketplace: [...(row.contas_marketplace ?? [])], rascunho: true }
    erro.value = null
    return
  }
  void gravar(row.id, { categoria_id: cat.id }, comCategoria(row, cat))
}
function cancelarEdicao() {
  edicao.value = null
  erro.value = null
}
function salvarEdicao() {
  const ed = edicao.value
  const row = ed && gravados.value.find((b) => b.id === ed.id)
  if (!ed || !row || salvandoEdicao.value) return
  const falta = faltando(ed)
  if (falta.length) {
    erro.value = `Preencha ${juntar(falta)}.`
    return
  }
  // Tudo numa gravação só: a categoria e o que mudou junto.
  const corpo: Record<string, unknown> = { categoria_id: ed.categoria_id }
  if (ed.company_id !== row.company_id) corpo.company_id = ed.company_id
  if ((ed.banco_cadastro_id ?? null) !== (row.banco_cadastro_id ?? null)) corpo.banco_cadastro_id = ed.banco_cadastro_id ?? null
  for (const c of ['agencia', 'conta'] as const) {
    const valor = String(ed[c] ?? '').trim()
    if (comoDe(ed) === 'banco' && valor !== (row[c] ?? '')) corpo[c] = valor
  }
  salvandoEdicao.value = true
  return naFila(async () => {
    try {
      const volta = await api<Conta>(`${ROTA}/${ed.id}`, { method: 'PATCH', body: corpo })
      Object.assign(row, volta && typeof volta === 'object' && 'id' in volta ? volta : { ...ed, rascunho: undefined })
      // Gravou: a linha volta ao normal. Recusado, os campos ficam abertos com a frase do servidor.
      edicao.value = null
    } finally {
      salvandoEdicao.value = false
    }
  })
}
function escolherAtiva(row: Conta, ativa: boolean) {
  if (ativa !== row.ativa) void gravar(row.id, { ativa }, { ativa })
  menuAberto.value = null
}

// ── Nova conta financeira (o "+ Incluir" da barra) ────────────────────
// A linha do topo, ainda sem id. Enquanto o servidor não responde (`salvando`), ela fica parada.
const novo = ref<Conta | null>(null)
const salvando = ref(false)
// A pessoa digitou o Nome dela: a sugestão "empresa · banco" para de mexer nele.
const nomeDigitado = ref(false)
const moldura = ref<HTMLElement | null>(null)
function abrirNovo() {
  // Como antes (o tipo Banco): a categoria ativa que pede empresa, banco, agência e conta (a de nome
  // "banco" primeiro). Sem nenhuma, a pessoa escolhe.
  const padrao = categoriasAtivas.value
    .filter((c) => c.funciona_como === 'banco')
    .sort((a, b) => Number(a.nome !== 'banco') - Number(b.nome !== 'banco'))[0]
  novo.value = {
    id: '', company_id: null, empresa: '', banco: '', agencia: '', conta: '', tipo: padrao?.funciona_como ?? 'banco', nome: '',
    saldo_inicial: '', ativa: true, plataforma: '', store_info_id: null, saca_para: null, contas_marketplace: [],
    categoria_id: padrao?.id ?? null, categoria: padrao?.nome ?? null, funciona_como: padrao?.funciona_como ?? null, banco_cadastro_id: null,
  }
  nomeDigitado.value = false
  moldura.value?.scrollTo(0, 0)
}
function cancelarNovo() {
  novo.value = null
  erro.value = null
}
// "empresa · banco" em minúsculas, na categoria que pede banco, com a empresa e o banco escolhidos.
function sugerirNome() {
  const n = novo.value
  if (!n || nomeDigitado.value || comoDe(n) !== 'banco' || !n.empresa || !n.banco?.trim()) return
  n.nome = `${n.empresa} · ${n.banco.trim()}`.toLocaleLowerCase('pt-BR')
}
function digitouNome() {
  nomeDigitado.value = !!novo.value?.nome
}
function aoDigitarNovo(campo: Campo) {
  if (campo === 'nome') digitouNome()
}
// O que a linha nova manda: a categoria e o banco pelos ids, e só os campos que a categoria pede.
function corpoNovo(n: Conta): Record<string, unknown> {
  const como = comoDe(n)
  const saldo = String(n.saldo_inicial ?? '').trim()
  return {
    nome: n.nome.trim(),
    categoria_id: n.categoria_id,
    company_id: n.company_id,
    banco_cadastro_id: como === 'caixa' ? null : (n.banco_cadastro_id || null),
    agencia: como === 'banco' ? n.agencia : null,
    conta: como === 'banco' ? n.conta : null,
    saldo_inicial: saldo || null,
    ativa: n.ativa,
  }
}
function salvarNovo() {
  if (!novo.value || salvando.value) return
  if (!novo.value.categoria_id) {
    erro.value = 'Escolha a categoria.'
    return
  }
  const corpo = corpoNovo(novo.value)
  // Com saldo inicial, a senha extra antes (o servidor confere).
  if (corpo.saldo_inicial !== null) pedirSenha((senha) => enviarNovo({ ...corpo, senha }))
  else void enviarNovo(corpo)
}
function enviarNovo(corpo: Record<string, unknown>) {
  salvando.value = true
  return naFila(async () => {
    const criado = await api<Conta>(ROTA, { method: 'POST', body: corpo })
      .finally(() => { salvando.value = false })
    novo.value = null
    await carregar()
    // A nova aparece mesmo com busca ou filtro ligado.
    idsVisiveis.value.add(criado.id)
  })
}

// ── Colunas (Layout ▾) ────────────────────────────────────────────────
// As colunas escondidas ficam neste navegador (guarda as ESCONDIDAS: coluna nova nasce à vista).
const CHAVE_COLUNAS_OCULTAS = 'contasFinanceiras.colunasOcultas'
const colunasOcultas = ref<string[]>([])
function mostrarColuna(chave: string, sim: boolean) {
  const resto = colunasOcultas.value.filter((c) => c !== chave)
  colunasOcultas.value = sim ? resto : [...resto, chave]
}
function marcarColunas(sim: boolean) {
  colunasOcultas.value = sim ? [] : COLUNAS.map((c) => c.chave)
}

// M-471: a ordem das colunas (marcadas ou não), arrastando a linha no Layout ▾; fica neste
// navegador, numa chave junto da das escondidas. Marcar e desmarcar não mexem nela.
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(COLUNAS, { chave: 'contasFinanceiras.colunasOrdem' })
// A linha nova (e a que abriu os campos da categoria nova) precisa de todas, mesmo as escondidas.
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => novo.value || edicao.value || !colunasOcultas.value.includes(c.chave)))

// Lido só depois de montar (no servidor não há localStorage).
onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(CHAVE_COLUNAS_OCULTAS) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
  } catch { /* navegador sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_COLUNAS_OCULTAS, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
})

// ── Busca e filtros ───────────────────────────────────────────────────
const busca = ref('')
// O "Filtrar" guarda as desmarcadas (tudo marcado = sem filtro; valor novo entra marcado). Não
// fica guardado: recarregar a página limpa.
const filtros = reactive(Object.fromEntries(COLUNAS.map((c) => [c.chave, [] as string[]])) as Record<Campo, string[]>)
const opcoes = computed(() => Object.fromEntries(
  COLUNAS.map((c) => [c.chave, opcoesDeNomes(contas.value.map((row) => textoDe(row, c.chave)))]),
) as Record<Campo, OpcaoFiltro[]>)
function filtroLigado(campo: Campo): boolean {
  return caixasLigado(filtros[campo], opcoes.value[campo])
}
const layoutLigado = computed(() => COLUNAS.some((c) => filtroLigado(c.chave)))

// Quem aparece é decidido quando a busca ou um filtro muda (ou ao atualizar): editar uma célula
// não faz a linha sumir da tela. A busca olha o nome, a empresa e o banco (ou a plataforma).
const idsVisiveis = ref(new Set<string>())
function aplicarFiltros() {
  idsVisiveis.value = new Set(contas.value
    .filter((row) => passaBusca([row.nome, row.empresa ?? '', textoDe(row, 'banco')], busca.value)
      && COLUNAS.every((c) => passaCaixas(chaveNome(textoDe(row, c.chave)), filtros[c.chave], opcoes.value[c.chave])))
    .map((row) => row.id))
}
watch(() => JSON.stringify([semAcento(busca.value), filtros]), aplicarFiltros)
// As linhas gravadas à vista (com a busca e o Filtrar do Layout).
const visiveis = computed(() => contas.value.filter((row) => idsVisiveis.value.has(row.id)))
// Os grupos: as categorias do cadastro em A–Z ("BANCO · 2 CONTAS"), cada um em A–Z pelo Nome; grupo sem
// linha à vista não aparece. A linha sem categoria (não deve haver) fica no grupo do tipo dela.
const grupos = computed(() => {
  const porCategoria = new Map<string, { chave: string, nome: string, linhas: Conta[] }>()
  for (const row of visiveis.value) {
    const chave = row.categoria_id || `tipo:${row.tipo}`
    const nome = textoDe(row, 'tipo') || rotuloTipo(row.tipo)
    const g = porCategoria.get(chave) ?? porCategoria.set(chave, { chave, nome, linhas: [] }).get(chave)!
    g.linhas.push(row)
  }
  return [...porCategoria.values()]
    .sort((a, b) => az(a.nome, b.nome))
    .map((g) => ({
      chave: g.chave,
      nome: g.nome,
      titulo: `${g.nome} · ${nContas(g.linhas.length)}`.toLocaleUpperCase('pt-BR'),
      linhas: g.linhas.sort((a, b) => az(a.nome, b.nome)),
    }))
})
const nenhumaLinha = computed(() => !novo.value && !visiveis.value.length)
// Coluna da caixinha + as à vista (a linha de grupo ocupa todas).
const totalColunas = computed(() => colunasVisiveis.value.length + 1)

// ── M-554: incluir e excluir vários (a peça da M-550) ─────────────────
const nomeConta = (b: Conta) => b.nome
const rotaLote = rotaDeLote<Conta>({ api, url: `${ROTA}/excluir-varios`, idDe: (b) => b.id })
const selecao = useSelecaoLote<Conta>({
  itens: visiveis,
  idDe: (b) => b.id,
  nomeDe: nomeConta,
  singular: 'conta financeira',
  plural: 'contas financeiras',
  genero: 'a',
  // Não fica guardada: mudar a busca ou o Filtrar do Layout limpa (o Atualizar também, abaixo).
  limparAo: [busca, () => JSON.stringify(filtros)],
  excluir: {
    pode: isAdmin,
    dica: 'Só administrador',
    detalhe: rotaLote.detalhe,
    lote: (ids, ctx) => naVez(() => rotaLote.lote(ids, ctx)),
    lista: false, // a lista da janela é a da tela: "atlas · itaú (sem uso)"
  },
  aoTerminar: () => naFila(carregar),
})
// O Atualizar limpa a seleção e relê (a releitura depois do Excluir não limpa os recusados).
function atualizar() {
  selecao.limpar()
  return naFila(carregar)
}

// Quadros do "Filtrar" abertos no Layout ▾ (vários de uma vez): coluna -> a busca de dentro dele.
const quadros = reactive<Record<string, string>>({})
function alternarQuadro(campo: Campo) {
  if (campo in quadros) delete quadros[campo]
  else quadros[campo] = ''
}
const VALORES_SEM_BUSCA = 12
function temBusca(campo: Campo): boolean {
  return opcoes.value[campo].filter((o) => o.valor !== EM_BRANCO).length > VALORES_SEM_BUSCA
}
function marcarValor(campo: Campo, valor: string, sim: boolean) {
  const resto = filtros[campo].filter((v) => v !== valor)
  filtros[campo] = sim ? resto : [...resto, valor]
}
function marcarValores(campo: Campo, sim: boolean) {
  filtros[campo] = sim ? [] : opcoes.value[campo].map((o) => o.valor)
}

// A célula digitada da linha nova: o campo que a categoria dela pede (null = "—"). Categoria, Empresa e
// Banco são menus (no template).
function campoNovo(row: Conta, campo: Campo): { chave: keyof Conta, rotulo: string } | null {
  if (campo === 'nome') return { chave: 'nome', rotulo: 'Nome *' }
  if (campo === 'saldo_inicial') return { chave: 'saldo_inicial', rotulo: 'Saldo inicial' }
  if (comoDe(row) === 'banco' && campo === 'agencia') return { chave: 'agencia', rotulo: 'Agência *' }
  if (comoDe(row) === 'banco' && campo === 'conta') return { chave: 'conta', rotulo: 'Conta *' }
  return null
}
// O que os menus da linha nova (e do rascunho) mostram quando vazios: com "*" o que a categoria pede.
const vazioEmpresa = (row: Conta) => (comoDe(row) === 'carteira' ? 'Escolher empresa' : 'Escolher empresa *')
const vazioBanco = (row: Conta) => (comoDe(row) === 'banco' ? 'Escolher banco *' : 'Escolher banco')

// Depois dos filtros: o carregar() já os aplica nas linhas que chegam.
await naFila(carregar)
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <CadastrosTopo>
      <CadastrosSubAbas />
      <template #barra>
        <div class="relative flex-1 min-w-[200px] max-w-sm" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="busca"
            type="text"
            autocomplete="off"
            placeholder="buscar nome, empresa, banco..."
            aria-label="Buscar conta financeira"
            class="h-7 w-full rounded border border-input bg-background pl-7 pr-2 py-0 text-sm"
            data-campo="busca"
          />
        </div>
        <!-- Layout ▾ como o do Consórcio: as caixinhas das colunas e o "Filtrar" de cada uma, com o
             quadro logo abaixo. Filtro ligado: botão cheio na cor do tema. Arrastar a linha muda a
             ordem das colunas; a caixa aberta do Filtrar anda junto (o mesmo bloco). -->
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
              class="z-[70] max-h-[var(--reka-popover-content-available-height)] w-64 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
                <button type="button" class="text-primary hover:underline" data-acao="layout-marcar-todas" @click="marcarColunas(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="layout-limpar" @click="marcarColunas(false)">Limpar</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="layout-ordem-original" @click="ordemOriginal()">Ordem original</button>
              </div>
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
                      type="button"
                      class="shrink-0 text-[11px] text-primary hover:underline"
                      :class="filtroLigado(c.chave) ? 'font-bold' : 'font-medium'"
                      :aria-expanded="c.chave in quadros"
                      :aria-label="`${filtroLigado(c.chave) ? 'Filtro ligado' : 'Filtrar'}: ${c.rotulo}`"
                      @click="alternarQuadro(c.chave)"
                    >
                      {{ filtroLigado(c.chave) ? 'Filtro ligado' : 'Filtrar' }}
                    </button>
                  </div>
                  <div v-if="c.chave in quadros" class="mx-1 mb-1 rounded border-[0.75px] bg-muted/40 px-1.5 py-1 text-xs" :data-quadro="c.chave">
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
                          :checked="!filtros[c.chave].includes(o.valor)"
                          @change="marcarValor(c.chave, o.valor, ($event.target as HTMLInputElement).checked)"
                        />
                        <span class="truncate">{{ o.rotulo }}</span>
                      </label>
                    </div>
                  </div>
                </div>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!!novo || !isAdmin"
          :title="isAdmin ? undefined : 'Só administrador'"
          data-acao="incluir"
          @click="abrirNovo"
        >
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <!-- M-554: à direita, a barra da peça: Selecionar todos | lixeira | "66 contas financeiras ·
             0 selecionadas" ×. Na janela, cada conta com o uso entre parênteses. -->
        <SelecaoLoteBarra :selecao="selecao">
          <template #janela="{ itens, detalhes }">
            <ul class="max-h-48 overflow-y-auto list-disc pl-4 text-xs space-y-0.5" data-lista-selecao>
              <li v-for="b in itens" :key="b.id">
                {{ nomeConta(b) }}<span v-if="detalheTextoLote(detalhes?.[b.id])" class="text-muted-foreground" data-detalhe> ({{ detalheTextoLote(detalhes?.[b.id]) }})</span>
              </li>
            </ul>
            <p class="text-xs text-muted-foreground" data-aviso="em-uso">Conta financeira em uso em Contas ou no Consórcio é recusada e continua na lista.</p>
          </template>
        </SelecaoLoteBarra>
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>

    <!-- M-554: o fim do Excluir — "2 excluídas" e, em vermelho, as recusadas com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" />

    <!-- A senha extra do Saldo inicial: pedida na hora de gravar, nunca guardada. No <body> (como a janela
         do Excluir), para o fundo cobrir a tela toda. -->
    <Teleport to="body">
    <div v-if="senhaAberta" class="fixed inset-0 z-[80] flex items-center justify-center bg-foreground/40 p-4" data-janela="senha-saldo" @click.self="fecharSenha">
      <form class="w-full max-w-xs space-y-3 rounded-md border bg-background p-4 shadow-lg" @submit.prevent="confirmarSenha">
        <p class="text-sm font-semibold">Saldo inicial</p>
        <p class="text-xs text-muted-foreground">Digite a senha extra para mudar o saldo inicial.</p>
        <input
          ref="campoSenha"
          v-model="senhaDigitada"
          type="password"
          autocomplete="off"
          aria-label="Senha extra"
          placeholder="senha extra"
          class="h-7 w-full rounded border bg-background px-2 text-sm"
          data-campo="senha-saldo"
        />
        <div class="flex justify-end gap-2">
          <button type="button" class="btn btn-sm h-7 py-0" data-acao="senha-cancelar" @click="fecharSenha">Cancelar</button>
          <button type="submit" class="btn btn-sm btn-primary h-7 py-0" :disabled="!senhaDigitada" data-acao="senha-confirmar">Confirmar</button>
        </div>
      </form>
    </div>
    </Teleport>

    <!-- Tabela no padrão do tema (.tabela-padrao), uma moldura só. Quatro fileiras no topo (Cadastros ›
         Cadastros › Financeiro › Conta financeira, M-1119): a partir de 1024px rola por dentro, com o
         cabeçalho preso. -->
    <div ref="moldura" class="rounded border-[0.75px] overflow-x-auto scroll-pt-10 lg:overflow-auto lg:max-h-[max(240px,calc(100vh-390px))]">
      <table class="tabela-padrao w-full border-collapse" data-tabela-contas-financeiras>
        <thead class="sticky top-0 z-10">
          <tr>
            <!-- M-554: a caixinha de seleção na 1ª coluna (cabeçalho vazio). -->
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <!-- M-1068: 10 colunas; 72px de mínimo (e não 96) para a linha do Incluir caber em 1440px. -->
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] min-w-[72px] px-2 py-[5px]"
              :class="ESQUERDA.includes(c.chave) ? 'text-left' : 'text-center'"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <!-- Ocupa também a coluna da caixinha. -->
          <tr v-if="nenhumaLinha">
            <td :colspan="totalColunas" class="py-6 text-center text-muted-foreground">
              {{ carregando ? 'Carregando...' : lido && !contas.length ? 'Nenhuma conta financeira cadastrada' : 'Nenhuma linha' }}
            </td>
          </tr>
          <!-- A linha nova, no alto. -->
          <tr v-if="novo" data-linha="novo">
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao"></td>
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="relative h-[34px] whitespace-nowrap px-2 py-0"
              :class="ESQUERDA.includes(c.chave) ? 'text-left' : 'text-center'"
              :data-celula="c.chave"
            >
              <!-- Categoria *: as ativas do cadastro, A–Z. -->
              <PopoverRoot v-if="c.chave === 'tipo'" :open="menuDe('tipo', novo)" @update:open="abrirMenu('tipo', novo, $event)">
                <PopoverTrigger class="h-6 w-full rounded border bg-background px-1" :class="{ 'text-muted-foreground': !novo.categoria_id }" :disabled="salvando" data-novo-categoria>
                  {{ textoDe(novo, 'tipo') || 'Categoria' }} *
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-categoria class="z-[70] w-48 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg">
                    <label v-for="cat in categoriasAtivas" :key="cat.id" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50" :title="cat.nome">
                      <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="cat.id === novo.categoria_id" @change="escolherCategoria(novo, cat)" />
                      <span class="truncate">{{ cat.nome }}</span>
                    </label>
                    <p v-if="!categoriasAtivas.length" class="px-1 py-1 text-muted-foreground" data-aviso="sem-categoria">Nenhuma categoria cadastrada</p>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <PopoverRoot v-else-if="c.chave === 'empresa'" :open="menuDe('empresa', novo)" @update:open="abrirMenu('empresa', novo, $event)">
                <PopoverTrigger
                  class="h-6 w-full rounded border bg-background px-1 text-left"
                  :class="{ 'text-muted-foreground': !novo.empresa }"
                  :disabled="salvando"
                >
                  {{ minusculas(novo.empresa) || vazioEmpresa(novo) }}
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-empresa class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg">
                    <input v-model="buscaEmpresa" type="text" autocomplete="off" placeholder="buscar empresa..." aria-label="Buscar empresa" class="mb-1 h-7 w-full rounded border bg-background px-1.5 text-xs" />
                    <div class="max-h-[240px] overflow-y-auto">
                      <label v-for="e in empresasAZ" v-show="passaBusca([e.apelido], buscaEmpresa)" :key="e.id" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50" :title="minusculas(e.apelido)">
                        <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="e.id === novo.company_id" @change="escolherEmpresa(novo, e, ($event.target as HTMLInputElement).checked)" />
                        <span class="truncate">{{ minusculas(e.apelido) }}</span>
                      </label>
                    </div>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <!-- Banco: o menu com busca (só os ativos da categoria); no caixa, "—". -->
              <template v-else-if="c.chave === 'banco' && comoDe(novo) === 'caixa'">{{ VAZIO }}</template>
              <PopoverRoot v-else-if="c.chave === 'banco'" :open="menuDe('banco', novo)" @update:open="abrirMenu('banco', novo, $event)">
                <PopoverTrigger
                  class="h-6 w-full rounded border bg-background px-1"
                  :class="{ 'text-muted-foreground': !novo.banco_cadastro_id }"
                  :disabled="salvando"
                  data-novo-banco
                >
                  {{ textoDe(novo, 'banco') || vazioBanco(novo) }}
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-banco class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg">
                    <input v-model="buscaBanco" type="text" autocomplete="off" placeholder="buscar banco..." aria-label="Buscar banco" class="mb-1 h-7 w-full rounded border bg-background px-1.5 text-xs" />
                    <div class="max-h-[240px] overflow-y-auto">
                      <label v-for="b in bancosDaCategoria(novo)" v-show="passaBusca([b.nome], buscaBanco)" :key="b.id" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50" :title="b.nome">
                        <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="b.id === novo.banco_cadastro_id" @change="escolherBanco(novo, b, ($event.target as HTMLInputElement).checked)" />
                        <span class="truncate">{{ b.nome }}</span>
                      </label>
                      <p v-if="!bancosDaCategoria(novo).length" class="px-1 py-1 text-muted-foreground" data-aviso="sem-banco">Nenhum banco cadastrado nesta categoria</p>
                    </div>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <!-- Ativa (marcada) e, ao lado, Salvar e Cancelar. -->
              <div v-else-if="c.chave === 'ativa'" class="flex items-center justify-center gap-1">
                <input v-model="novo.ativa" type="checkbox" class="size-4 shrink-0 accent-primary" :disabled="salvando" aria-label="Ativa" data-novo-ativa />
                <button type="button" class="btn btn-sm btn-primary h-6 shrink-0 py-0" data-acao="salvar" :disabled="salvando" @click="salvarNovo">Salvar</button>
                <button type="button" class="btn btn-sm h-6 shrink-0 py-0" data-acao="cancelar" :disabled="salvando" @click="cancelarNovo">Cancelar</button>
              </div>
              <input
                v-else-if="campoNovo(novo, c.chave)"
                v-model="(novo as any)[campoNovo(novo, c.chave)!.chave]"
                type="text"
                size="1"
                maxlength="200"
                autocomplete="off"
                :readonly="salvando"
                :placeholder="campoNovo(novo, c.chave)!.rotulo"
                :aria-label="campoNovo(novo, c.chave)!.rotulo"
                class="h-6 w-full min-w-0 rounded border bg-background px-1 text-xs"
                :class="ESQUERDA.includes(c.chave) ? 'text-left' : 'text-center'"
                :data-novo-campo="campoNovo(novo, c.chave)!.chave"
                @input="aoDigitarNovo(c.chave)"
                @keydown.enter="salvarNovo"
              />
              <template v-else>{{ VAZIO }}</template>
            </td>
          </tr>
          <template v-for="g in grupos" :key="g.chave">
            <!-- A linha de grupo do padrão (uma célula só, sem caixinha): a categoria do cadastro. -->
            <tr :data-grupo="g.nome">
              <td :colspan="totalColunas" class="px-3 py-1.5 text-left text-[11px] font-bold tracking-[0.55px] text-muted-foreground border-b border-border">{{ g.titulo }}</td>
            </tr>
            <tr v-for="row in g.linhas" :key="row.id" :data-linha="row.id" :data-editando="emEdicao(row) ? '' : undefined">
              <!-- A caixinha só marca (não abre campo). -->
              <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao" @click.stop>
                <SelecaoLoteCaixa :selecao="selecao" :item="row" />
              </td>
              <td
                v-for="c in colunasVisiveis"
                :key="c.chave"
                class="relative h-[34px] whitespace-nowrap px-2 py-0"
                :class="ESQUERDA.includes(c.chave) ? 'text-left' : 'text-center'"
                :data-celula="c.chave"
              >
                <!-- Categoria, Empresa, Banco e Ativa: o menu de escolha única. Na linha que trocou de
                     categoria e espera o Salvar, os menus mudam só a cópia (alvoDe). -->
                <PopoverRoot v-if="c.chave === 'tipo'" :open="menuDe('tipo', row)" @update:open="abrirMenu('tipo', row, $event)">
                  <PopoverTrigger :class="emEdicao(row) ? 'h-6 w-full rounded border bg-background px-1' : 'h-[33px] w-full'">{{ textoDe(alvoDe(row), 'tipo') || VAZIO }}</PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-categoria class="z-[70] w-48 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg">
                      <label v-for="cat in categoriasAtivas" :key="cat.id" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50" :title="cat.nome">
                        <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="cat.id === alvoDe(row).categoria_id" @change="escolherCategoria(alvoDe(row), cat)" />
                        <span class="truncate">{{ cat.nome }}</span>
                      </label>
                      <p v-if="!categoriasAtivas.length" class="px-1 py-1 text-muted-foreground" data-aviso="sem-categoria">Nenhuma categoria cadastrada</p>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
                <PopoverRoot v-else-if="c.chave === 'empresa'" :open="menuDe('empresa', row)" @update:open="abrirMenu('empresa', row, $event)">
                  <PopoverTrigger
                    :class="emEdicao(row) ? ['h-6 w-full rounded border bg-background px-1 text-left', { 'text-muted-foreground': !alvoDe(row).empresa }] : 'h-[33px] w-full text-left'"
                  >{{ minusculas(alvoDe(row).empresa) || (emEdicao(row) ? vazioEmpresa(alvoDe(row)) : VAZIO) }}</PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-empresa class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg">
                      <input v-model="buscaEmpresa" type="text" autocomplete="off" placeholder="buscar empresa..." aria-label="Buscar empresa" class="mb-1 h-7 w-full rounded border bg-background px-1.5 text-xs" />
                      <div class="max-h-[240px] overflow-y-auto">
                        <label v-for="e in empresasAZ" v-show="passaBusca([e.apelido], buscaEmpresa)" :key="e.id" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50" :title="minusculas(e.apelido)">
                          <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="e.id === alvoDe(row).company_id" @change="escolherEmpresa(alvoDe(row), e, ($event.target as HTMLInputElement).checked)" />
                          <span class="truncate">{{ minusculas(e.apelido) }}</span>
                        </label>
                      </div>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
                <!-- Banco: no caixa, "—"; nos outros, o menu com busca (só os ativos da categoria da linha). -->
                <template v-else-if="c.chave === 'banco' && comoDe(alvoDe(row)) === 'caixa'">{{ VAZIO }}</template>
                <PopoverRoot v-else-if="c.chave === 'banco'" :open="menuDe('banco', row)" @update:open="abrirMenu('banco', row, $event)">
                  <PopoverTrigger
                    :class="emEdicao(row) ? ['h-6 w-full rounded border bg-background px-1', { 'text-muted-foreground': !alvoDe(row).banco_cadastro_id }] : 'h-[33px] w-full'"
                  >{{ textoDe(alvoDe(row), 'banco') || (emEdicao(row) ? vazioBanco(alvoDe(row)) : VAZIO) }}</PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-banco class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg">
                      <input v-model="buscaBanco" type="text" autocomplete="off" placeholder="buscar banco..." aria-label="Buscar banco" class="mb-1 h-7 w-full rounded border bg-background px-1.5 text-xs" />
                      <div class="max-h-[240px] overflow-y-auto">
                        <label v-for="b in bancosDaCategoria(alvoDe(row))" v-show="passaBusca([b.nome], buscaBanco)" :key="b.id" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50" :title="b.nome">
                          <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="b.id === alvoDe(row).banco_cadastro_id" @change="escolherBanco(alvoDe(row), b, ($event.target as HTMLInputElement).checked)" />
                          <span class="truncate">{{ b.nome }}</span>
                        </label>
                        <p v-if="!bancosDaCategoria(alvoDe(row)).length" class="px-1 py-1 text-muted-foreground" data-aviso="sem-banco">Nenhum banco cadastrado nesta categoria</p>
                      </div>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
                <!-- M-1119: a linha que trocou de categoria e espera o Salvar: Agência e Conta (se a categoria
                     pede) digitadas e, na Ativa, Salvar e Cancelar. -->
                <input
                  v-else-if="emEdicao(row) && (c.chave === 'agencia' || c.chave === 'conta') && comoDe(alvoDe(row)) === 'banco'"
                  v-model="(edicao as any)[c.chave]"
                  type="text"
                  size="1"
                  maxlength="200"
                  autocomplete="off"
                  :readonly="salvandoEdicao"
                  :placeholder="`${c.rotulo} *`"
                  :aria-label="`${c.rotulo} *`"
                  class="h-6 w-full min-w-0 rounded border bg-background px-1 text-center text-xs"
                  :data-edicao-campo="c.chave"
                  @keydown.enter="salvarEdicao"
                />
                <div v-else-if="emEdicao(row) && c.chave === 'ativa'" class="flex items-center justify-center gap-1" data-edicao-botoes>
                  <button type="button" class="btn btn-sm btn-primary h-6 shrink-0 py-0" data-acao="salvar-edicao" :disabled="salvandoEdicao" @click="salvarEdicao">Salvar</button>
                  <button type="button" class="btn btn-sm h-6 shrink-0 py-0" data-acao="cancelar-edicao" :disabled="salvandoEdicao" @click="cancelarEdicao">Cancelar</button>
                </div>
                <template v-else-if="emEdicao(row)">{{ textoDe(row, c.chave) || VAZIO }}</template>
                <PopoverRoot v-else-if="c.chave === 'ativa'" :open="menuDe('ativa', row)" @update:open="abrirMenu('ativa', row, $event)">
                  <PopoverTrigger class="h-[33px] w-full">{{ textoDe(row, 'ativa') }}</PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent side="bottom" align="center" :side-offset="4" :collision-padding="8" data-menu-ativa class="z-[70] w-28 rounded-md border bg-background p-2 text-xs shadow-lg">
                      <label v-for="op in [true, false]" :key="String(op)" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                        <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="op === row.ativa" @change="escolherAtiva(row, op)" />
                        <span>{{ op ? 'Sim' : 'Não' }}</span>
                      </label>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
                <!-- O selo azul-claro "N contas" abre a lista das contas de Cadastros › Contas. -->
                <PopoverRoot v-else-if="c.chave === 'contas_marketplace' && textoDe(row, c.chave)" :open="menuDe('contas', row)" @update:open="abrirMenu('contas', row, $event)">
                  <PopoverTrigger class="selo-pdf" data-selo-contas>{{ textoDe(row, c.chave) }}</PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent side="bottom" align="center" :side-offset="4" :collision-padding="8" data-menu-contas class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg">
                      <p class="mb-1 font-semibold">Contas de marketplace</p>
                      <ul class="max-h-[240px] space-y-0.5 overflow-y-auto">
                        <li v-for="m in row.contas_marketplace" :key="m.id" class="truncate" :title="`${m.plataforma} · ${m.nome}`">
                          {{ m.plataforma }} · {{ m.nome }}<span v-if="m.arquivada" class="text-muted-foreground"> (arquivada)</span>
                        </li>
                      </ul>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
                <!-- Os textos: a célula com o campo por cima, que só aparece no foco. -->
                <template v-else-if="DIGITADOS.includes(c.chave) && !(c.chave === 'saldo_inicial' && saldoFixo(row))">
                  {{ textoDe(row, c.chave) || VAZIO }}
                  <label class="absolute inset-0 flex cursor-text items-center px-0.5">
                    <input
                      type="text"
                      maxlength="200"
                      autocomplete="off"
                      :aria-label="c.rotulo"
                      class="h-6 w-full rounded border border-ring bg-background px-1 text-xs opacity-0 outline-none focus:opacity-100"
                      :class="ESQUERDA.includes(c.chave) ? 'text-left' : 'text-center'"
                      @focus="preencher(row, c.chave, $event)"
                      @blur="aoSair(row, c.chave, $event)"
                      @keydown.enter="sair"
                      @keydown.esc="preencher(row, c.chave, $event); sair($event)"
                    />
                  </label>
                </template>
                <template v-else>{{ textoDe(row, c.chave) || VAZIO }}</template>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
  </div>
</template>
