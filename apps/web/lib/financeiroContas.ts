// M-727 (Prévia 137, 10/12/2026): Financeiro › Contas — abas Pagar e Receber (components/
// ContasTabela.vue). O que é puro (sem tela): colunas, textos da célula, o Filtrar de cada coluna
// (a Parcela com os tipos Frequência, Parcelamento e Só conta), a busca, o Excel e o formulário do
// Incluir/editar. As datas e os textos da Parcela vêm do servidor (services/financeiro_contas.py).
// M-1102 (Financeiro passo 3, 18/12/2026, prévias 189/190): a conta completa — Empresa, Categoria ("grupo ›
// nome"), Nº do documento, Mês de referência ("dez/2026"), Situação e Origem (com o link da tela de onde veio,
// num lugar só: TELA_DA_ORIGEM) nas colunas, na busca, no Filtrar e no Excel; a Observação virou "Histórico" (a
// chave 'observacao' fica, por causa do Layout guardado); o filtro Em aberto | Pagas | Todas virou o Estado (a
// Situação agora é a da conta, do servidor); e o formulário com Empresa, Categoria, Nº do documento, Mês de
// referência e Conta financeira prevista (Empresa e Categoria obrigatórias só no Incluir).
// M-1120 (Prévia 204, 19/12/2026), só na Pagar: Empresa, Categoria e Centro de custo são obrigatórios para PAGAR
// (faltaParaPagar diz o que falta, sempre nesta ordem; o servidor tem a mesma conferência:
// services/financeiro_contas.conferir_obrigatorios); o Centro de custo passa a ser obrigatório no Incluir; e a coluna
// Categoria sai da tabela, do Layout, do cartão do celular e do Excel (o filtro e a busca pela categoria continuam:
// chavesDoFiltro). A Receber não muda.
import { lerValor } from '~/lib/imobilizado'
import { EM_BRANCO, ROTULO_EM_BRANCO, chaveNome, opcoesDeNomes, passaBusca, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import type { CelulaPlanilha } from '~/lib/planilhaXlsx'

export type TipoConta = 'pagar' | 'receber'
export type ParcelaTipo = 'so_conta' | 'parcelamento' | 'frequencia'
export type Frequencia = 'semanal' | 'quinzenal' | 'mensal' | 'semestral' | 'anual'

// Como pagar (do cadastro do Parceiro): PIX ou transferência.
export type Pagamento = {
  forma: 'pix' | 'transferencia'
  chave_pix: string | null
  banco: string | null
  agencia: string | null
  conta: string | null
  documento: string | null
}

export type Conta = {
  id: string
  tipo: TipoConta
  centro_custo_id: string | null
  centro_custo: string | null
  agente_id: string | null
  agente: string | null
  observacao: string | null
  emissao: string | null
  vencimento: string
  valor: string | number | null
  parcela: string
  parcela_tipo: ParcelaTipo
  parcela_numero: number | null
  parcela_total: number | null
  frequencia: Frequencia | null
  grupo_id: string | null
  origem: string | null
  // M-1101/M-1102: os campos da conta completa (os nomes vêm prontos do servidor; a conta antiga fica sem).
  company_id?: string | null
  empresa?: string | null
  categoria_id?: string | null
  categoria?: string | null // "Grupo › Nome"
  numero_documento?: string | null
  competencia?: string | null // o Mês de referência: sempre o dia 1 ("2026-12-01")
  banco_id?: string | null
  conta_financeira?: string | null
  origem_id?: string | null
  origem_rotulo?: string | null // "Reembolso", "Compras · EL06"…; a manual, fatura e conta_a_receber: null
  situacao?: Situacao
  // 15/12/2026, só na Pagar: como pagar, o motivo escrito no reembolso e a baixa (o botão Pago).
  pagamento?: Pagamento | null
  motivo?: string | null
  pago_em?: string | null
  pago_por?: string | null
  created_at: string
  updated_at: string
}

export type PreviaItem = { parcela: string; vencimento: string; valor: string | number | null }

// A conta que nasceu de outra tela (M-865, M-867, M-870 e o reembolso): excluída, o que entrou nela fica
// livre para uma conta nova. A janela de excluir avisa, para não pagar duas vezes: a paga leva o Pago.
const LIBERADOS: Record<string, string> = {
  reembolso: 'os reembolsos',
  manutencao: 'as peças da Manutenção',
  devolucao: 'os pedidos da Devolução',
  conferencia: 'os envios da Conferência',
  comissao: 'os meses da Comissão',
}
export function avisoLibera(contas: Pick<Conta, 'origem'>[]): string {
  const partes = Object.keys(LIBERADOS).filter((o) => contas.some((c) => c.origem === o)).map((o) => LIBERADOS[o])
  if (!partes.length) return ''
  const lista = partes.length === 1 ? partes[0] : `${partes.slice(0, -1).join(', ')} e ${partes.at(-1)}`
  return `Ao excluir, ${lista} ficam livres para entrar em outra conta. Se esta já foi paga, não exclua (daria para pagar de novo): feche e clique em Pago.`
}

// A conta paga não sai (o servidor recusa): a janela de excluir diz antes.
export function avisoPagas(contas: Pick<Conta, 'pago_em'>[]): string {
  const n = contas.filter((c) => c.pago_em).length
  if (!n) return ''
  return n === 1 ? '1 conta já foi paga e não será excluída: desfaça o Pago antes.' : `${n} contas já foram pagas e não serão excluídas: desfaça o Pago antes.`
}

// O que a janela do Pago mostrava: a baixa só entra se a conta ainda é essa (o servidor confere).
export function vistoDa(c: Conta) {
  return { valor: c.valor, agente_id: c.agente_id, pagamento: c.pagamento ?? null }
}

// M-1102 (2): a Situação da conta, como o servidor manda (pelo dia de Brasília), em texto, sem cor nem símbolo.
export type Situacao = 'em_aberto' | 'vencendo_hoje' | 'vencida' | 'paga'
export const SITUACOES: ReadonlyArray<{ valor: Situacao; rotulo: string }> = [
  { valor: 'em_aberto', rotulo: 'Em aberto' },
  { valor: 'vencendo_hoje', rotulo: 'Vencendo hoje' },
  { valor: 'vencida', rotulo: 'Vencida' },
  { valor: 'paga', rotulo: 'Paga' },
]
export function rotuloDaSituacao(s: string | null | undefined): string {
  return SITUACOES.find((x) => x.valor === s)?.rotulo ?? ''
}

// Em aberto | Pagas | Todas na barra (era o "Situacao" antes da M-1102). M-1102 (4): nas duas abas; a Receber diz
// "Recebidas" (vazio até a baixa da Receber, passo 4).
export type Estado = 'abertas' | 'pagas' | 'todas'
export function estadosDa(tipo: TipoConta): ReadonlyArray<{ valor: Estado; rotulo: string }> {
  return [
    { valor: 'abertas', rotulo: 'Em aberto' },
    { valor: 'pagas', rotulo: tipo === 'pagar' ? 'Pagas' : 'Recebidas' },
    { valor: 'todas', rotulo: 'Todas' },
  ]
}
export function passaEstado(c: Pick<Conta, 'pago_em'>, e: Estado): boolean {
  return e === 'todas' || (e === 'pagas') === !!c.pago_em
}

// M-1102 (3): de onde a conta veio → a tela, num lugar só. Compras e DUIMP abrem a aba Lote da Compras; a conta de
// lote de antes da M-1101 ('importacao_lote:<id>') é Compras. Nenhuma destas telas abre hoje um item pelo endereço
// (o reembolso, o lote, o mês…): quando alguma passar a abrir, o origem_id entra aqui (o servidor já manda).
// Sem origem (a conta à mão), fatura e conta_a_receber: sem link.
const ORIGEM_LOTE_ANTIGA = 'importacao_lote:'
export const TELA_DA_ORIGEM: Readonly<Record<string, string>> = {
  reembolso: '/erp-pedidos?subaba=reembolsos', // Pedidos › Reembolsos
  manutencao: '/erp-pedidos', // Pedidos › Manutenção (a subaba não abre pelo endereço)
  devolucao: '/erp-pedidos', // Pedidos › Devolução (idem)
  conferencia: '/erp-produtos', // Estoque › Conferência
  comissao: '/pricing/comissao', // Faturamento › Comissão
  compras: '/importacao?cat=lote', // Compras › Lote
  duimp: '/importacao?cat=lote',
}
export function linkDaOrigem(c: Pick<Conta, 'origem'> & { origem_rotulo?: string | null }): string | null {
  if (!c.origem_rotulo || !c.origem) return null
  const origem = c.origem.startsWith(ORIGEM_LOTE_ANTIGA) ? 'compras' : c.origem
  return TELA_DA_ORIGEM[origem] ?? null
}

// "2026-12-01" → "dez/2026" (o Mês de referência); vazio → "".
const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']
export function mesBr(iso: string | null | undefined): string {
  const m = String(iso ?? '').match(/^(\d{4})-(\d{2})/)
  return m ? `${MESES[Number(m[2]) - 1] ?? m[2]}/${m[1]}` : ''
}

// O dia de hoje em Brasília ("2026-12-18"), como o servidor: a Emissão do Incluir nasce com ele.
export function hojeBrasilia(agora: Date = new Date()): string {
  const p = Object.fromEntries(
    new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Sao_Paulo', year: 'numeric', month: '2-digit', day: '2-digit' })
      .formatToParts(agora).map((x) => [x.type, x.value]),
  )
  return `${p.year}-${p.month}-${p.day}`
}

// "PIX · CPF 12345678909" só diz o tipo quando a chave É o documento do cadastro: 11 números também
// podem ser um celular, e aí a tela não adivinha.
const soDigitos = (v: string | null | undefined) => String(v ?? '').replace(/\D/g, '')
export function rotuloDoPagamento(p: Pagamento): string {
  if (p.forma === 'transferencia') return 'Transferência'
  const doc = soDigitos(p.documento)
  if (doc && !String(p.chave_pix ?? '').includes('@') && soDigitos(p.chave_pix) === doc) return doc.length === 11 ? 'PIX (CPF)' : 'PIX (CNPJ)'
  return 'PIX'
}
// O que se copia: a chave, ou banco, agência e conta.
export function textoDoPagamento(p: Pagamento | null | undefined): string {
  if (!p) return ''
  if (p.forma === 'pix') return String(p.chave_pix ?? '').trim()
  return [p.banco, p.agencia && `Ag. ${p.agencia}`, p.conta && `Conta ${p.conta}`].filter(Boolean).join(' · ')
}

export const VAZIO = '—'

// M-1116 (Prévia 201, 19/12/2026): a categoria aparece na aba (Pagar ou Receber) pelo "Aparece em" do tipo dela, do
// cadastro Cadastros › Financeiro › Contas › Tipo (M-1115): 'pagar', 'receber' ou 'ambos' (as duas). Era uma lista
// fixa de tipos aqui; o servidor confere de novo (services/financeiro_contas.conferir_categoria). Também a Regra de
// lançamento (pages/cadastro-financeiro-regra-lancamento.vue).
export type LadoDaConta = 'pagar' | 'receber'
export function apareceNa(apareceEm: string | null | undefined, lado: LadoDaConta): boolean {
  return apareceEm === lado || apareceEm === 'ambos'
}

// O que muda de uma aba para a outra.
export const ABAS: Record<TipoConta, {
  aba: string
  // M-973/M-974 (Prévia 172, 16/12/2026): a caixinha do grupo que abre a aba ("Tudo liberado": Ver, Editar com o
  // Pago, Excluir). Mesmos nomes em apps/api/app/schemas/permissions.py.
  chave: 'financeiro_pagar' | 'financeiro_receber'
  // M-1103 (Financeiro passo 3, 18/12/2026): a coluna, o filtro e o campo dizem "Parceiro" nas duas abas
  // (Fornecedor e Cliente viraram o Parceiro). M-1102: a lista do campo vem da /opcoes (o `papel` saiu).
  agente: string // a coluna e o campo
  incluir: string
  // M-1102: as categorias que a aba aceita. M-1116 (19/12/2026): saiu a lista fixa de tipos daqui; vale o "Aparece
  // em" do tipo da categoria (apareceNa, abaixo).
  editar: string
  cadastro: string // onde se cadastra o Parceiro
}> = {
  pagar: {
    aba: 'Pagar',
    chave: 'financeiro_pagar',
    agente: 'Parceiro',
    incluir: 'Incluir conta a pagar',
    editar: 'Editar conta a pagar',
    cadastro: '/cadastros/financeiro-parceiro',
  },
  receber: {
    aba: 'Receber',
    chave: 'financeiro_receber',
    agente: 'Parceiro',
    incluir: 'Incluir conta a receber',
    editar: 'Editar conta a receber',
    cadastro: '/cadastros/financeiro-parceiro',
  },
}

export type ChaveColuna =
  | 'empresa' | 'categoria' | 'centro' | 'agente' | 'pagamento' | 'observacao' | 'documento' | 'emissao' | 'competencia'
  | 'vencimento' | 'valor' | 'parcela' | 'situacao' | 'origem' | 'pago'
export type Coluna = { chave: ChaveColuna; rotulo: string; esquerda?: boolean }

// As colunas, na ordem do pedido (a caixinha vem antes, fora do Layout). Status (dias) saiu de vez.
// M-1102 (1): Empresa | Categoria | Centro de custo | Parceiro | PIX / conta | Histórico | Nº do documento | Emissão |
// Mês de referência | Vencimento | Valor | Parcela | Situação | Origem | Pago. A Receber sem Pago e sem PIX / conta (o
// servidor só manda como pagar na Pagar). Histórico = a Observação (a chave 'observacao' fica: o Layout guardado);
// a ordem guardada põe as novas no lugar da fábrica (lib/ordemColunas.ts).
// M-1120 (7): a Pagar sem a coluna Categoria (a ordem e as escondidas guardadas com ela continuam valendo: a chave que
// não é mais coluna sai sozinha, lib/ordemColunas.ts e o colunasOcultas da tabela). A Receber fica com ela.
export function colunasDa(tipo: TipoConta): Coluna[] {
  const pagar = tipo === 'pagar'
  return [
    { chave: 'empresa', rotulo: 'Empresa', esquerda: true },
    ...(pagar ? [] : [{ chave: 'categoria', rotulo: 'Categoria', esquerda: true } as Coluna]),
    { chave: 'centro', rotulo: 'Centro de custo' },
    { chave: 'agente', rotulo: ABAS[tipo].agente, esquerda: true },
    ...(pagar ? [{ chave: 'pagamento', rotulo: 'PIX / conta', esquerda: true } as Coluna] : []),
    { chave: 'observacao', rotulo: 'Histórico', esquerda: true },
    { chave: 'documento', rotulo: 'Nº do documento' },
    { chave: 'emissao', rotulo: 'Emissão' },
    { chave: 'competencia', rotulo: 'Mês de referência' },
    { chave: 'vencimento', rotulo: 'Vencimento' },
    { chave: 'valor', rotulo: 'Valor' },
    { chave: 'parcela', rotulo: 'Parcela' },
    { chave: 'situacao', rotulo: 'Situação' },
    { chave: 'origem', rotulo: 'Origem', esquerda: true },
    ...(pagar ? [{ chave: 'pago', rotulo: 'Pago' } as Coluna] : []),
  ]
}

// M-1120 (7): as chaves que o filtro percorre (o Filtrar das colunas e os botões da barra): as colunas da aba e a
// Categoria, que na Pagar saiu da tabela mas continua no botão Categoria ▾ da barra (as caixas, o "nenhuma conta
// com este filtro" e o filtro valendo nas linhas).
export function chavesDoFiltro(tipo: TipoConta): ChaveColuna[] {
  const chaves = colunasDa(tipo).map((c) => c.chave)
  return chaves.includes('categoria') ? chaves : [...chaves, 'categoria']
}

// ── M-1120: o que falta para pagar (só a Pagar) ──────────────────────────────────────────────────
// Empresa, Categoria e Centro de custo, SEMPRE nesta ordem (a mesma do servidor: services/financeiro_contas.
// OBRIGATORIOS_PARA_PAGAR). Serve para a conta da lista e para o formulário do Editar (vazio = '' ou null).
export type Obrigatorio = 'company_id' | 'categoria_id' | 'centro_custo_id'
export const OBRIGATORIOS_PARA_PAGAR: ReadonlyArray<{ campo: Obrigatorio; nome: string }> = [
  { campo: 'company_id', nome: 'empresa' },
  { campo: 'categoria_id', nome: 'categoria' },
  { campo: 'centro_custo_id', nome: 'centro de custo' },
]
export function faltaParaPagar(c: Partial<Record<Obrigatorio, string | null | undefined>>): Obrigatorio[] {
  return OBRIGATORIOS_PARA_PAGAR.filter((o) => !c[o.campo]).map((o) => o.campo)
}
// "empresa", "empresa e categoria", "empresa, categoria e centro de custo".
function nomesDoQueFalta(faltam: ReadonlyArray<Obrigatorio>): string {
  const nomes = OBRIGATORIOS_PARA_PAGAR.filter((o) => faltam.includes(o.campo)).map((o) => o.nome)
  return nomes.length < 2 ? (nomes[0] ?? '') : `${nomes.slice(0, -1).join(', ')} e ${nomes.at(-1)}`
}
// O texto do cartão vermelho (ao passar o mouse, no aria-label e, no celular, ao lado do cartão): "Falta categoria".
// Nada faltando = "" (sem cartão).
export function textoDoCartao(faltam: ReadonlyArray<Obrigatorio>): string {
  return faltam.length ? `Falta ${nomesDoQueFalta(faltam)}` : ''
}
// O aviso do Editar aberto pelo Pago (a mesma frase da recusa do servidor): "Para pagar, preencha: categoria.".
export function avisoParaPagar(faltam: ReadonlyArray<Obrigatorio>): string {
  return faltam.length ? `Para pagar, preencha: ${nomesDoQueFalta(faltam)}.` : ''
}

// "2026-12-18" → "18/12/2026"; vazio → "".
export function dataBr(iso: string | null | undefined): string {
  const m = String(iso ?? '').match(/^(\d{4})-(\d{2})-(\d{2})/)
  return m ? `${m[3]}/${m[2]}/${m[1]}` : ''
}

// 1500 → "1.500,00"; vazio → "".
export function valorBr(v: string | number | null | undefined): string {
  if (v == null || v === '') return ''
  const n = Number(v)
  if (Number.isNaN(n)) return ''
  return n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

// O texto da célula (vazio = ""; a tela mostra "—"). A Parcela "—" da Só conta também é vazia.
export function textoDaColuna(c: Conta, chave: ChaveColuna): string {
  switch (chave) {
    case 'empresa': return chaveNome(c.empresa)
    case 'categoria': return chaveNome(c.categoria)
    case 'documento': return chaveNome(c.numero_documento)
    case 'competencia': return mesBr(c.competencia)
    case 'situacao': return rotuloDaSituacao(c.situacao)
    case 'origem': return chaveNome(c.origem_rotulo)
    case 'centro': return chaveNome(c.centro_custo)
    case 'agente': return chaveNome(c.agente)
    case 'pagamento': return textoDoPagamento(c.pagamento)
    case 'observacao': return chaveNome(c.observacao)
    case 'emissao': return dataBr(c.emissao)
    case 'vencimento': return dataBr(c.vencimento)
    case 'valor': return valorBr(c.valor)
    case 'parcela': return c.parcela_tipo === 'so_conta' ? '' : chaveNome(c.parcela)
    case 'pago': return dataBr(c.pago_em)
  }
}

export function celula(c: Conta, chave: ChaveColuna): string {
  return textoDaColuna(c, chave) || VAZIO
}

// ── Filtrar ───────────────────────────────────────────────────────────────────────────────────
// Os tipos da Parcela, no começo do Filtrar dela (pedido: "O Filtrar da Parcela tem também os
// tipos Frequência, Parcelamento e Só conta"). Desmarcar o tipo esconde todas as linhas dele.
export const TIPOS_PARCELA: ReadonlyArray<{ tipo: ParcelaTipo; rotulo: string }> = [
  { tipo: 'frequencia', rotulo: 'Frequência' },
  { tipo: 'parcelamento', rotulo: 'Parcelamento' },
  { tipo: 'so_conta', rotulo: 'Só conta' },
]
export const chaveTipo = (t: ParcelaTipo) => `tipo:${t}`

// As caixas de uma coluna: nomes em A–Z; datas e valores na ordem deles; "(em branco)" no fim.
export function opcoesDaColuna(contas: ReadonlyArray<Conta>, chave: ChaveColuna): OpcaoFiltro[] {
  if (chave === 'parcela') {
    const tipos = TIPOS_PARCELA.map((t) => ({ valor: chaveTipo(t.tipo), rotulo: t.rotulo }))
    // Os textos na ordem dos tipos e, dentro do tipo, pelo 1º vencimento em que aparecem
    // ("… · dez.26" antes de "… · jan.27"; "1/12" antes de "2/12"), não em A–Z.
    const ordem = new Map<string, [number, number]>()
    for (const c of contas) {
      const texto = chaveNome(c.parcela)
      if (c.parcela_tipo === 'so_conta' || !texto) continue
      const k: [number, number] = [TIPOS_PARCELA.findIndex((t) => t.tipo === c.parcela_tipo), Date.parse(c.vencimento)]
      const v = ordem.get(texto)
      if (!v || k[0] < v[0] || (k[0] === v[0] && k[1] < v[1])) ordem.set(texto, k)
    }
    const textos = [...ordem]
      .sort((a, b) => a[1][0] - b[1][0] || a[1][1] - b[1][1] || a[0].localeCompare(b[0], 'pt-BR'))
      .map(([t]) => ({ valor: t, rotulo: t }))
    return [...tipos, ...textos]
  }
  // M-1102: a Situação na ordem dela (Em aberto, Vencendo hoje, Vencida, Paga), só as que aparecem.
  if (chave === 'situacao') {
    const tem = new Set(contas.map((c) => c.situacao))
    const lista = SITUACOES.filter((s) => tem.has(s.valor)).map((s) => ({ valor: s.rotulo, rotulo: s.rotulo }))
    return contas.some((c) => !rotuloDaSituacao(c.situacao)) ? [...lista, { valor: EM_BRANCO, rotulo: ROTULO_EM_BRANCO }] : lista
  }
  if (chave === 'emissao' || chave === 'competencia' || chave === 'vencimento' || chave === 'valor' || chave === 'pago') {
    const porChave = new Map<string, number>()
    let branco = false
    const dataDe = (c: Conta) => (chave === 'emissao' ? c.emissao : chave === 'competencia' ? c.competencia : chave === 'pago' ? c.pago_em : c.vencimento)
    for (const c of contas) {
      const texto = textoDaColuna(c, chave)
      if (!texto) { branco = true; continue }
      // O Mês de referência em ordem de data ("dez/2026" antes de "jan/2027"), não A–Z.
      const ordem = chave === 'valor' ? Number(c.valor) : Date.parse(String(dataDe(c)))
      porChave.set(texto, ordem)
    }
    const lista = [...porChave].sort((a, b) => a[1] - b[1]).map(([t]) => ({ valor: t, rotulo: t }))
    return branco ? [...lista, { valor: EM_BRANCO, rotulo: ROTULO_EM_BRANCO }] : lista
  }
  return opcoesDeNomes(contas.map((c) => textoDaColuna(c, chave)))
}

// A linha passa no Filtrar da coluna? (`desmarcados` = as caixas desmarcadas; nada = sem filtro.)
export function passaFiltro(c: Conta, chave: ChaveColuna, desmarcados: ReadonlyArray<string> | undefined): boolean {
  if (!desmarcados?.length) return true
  if (chave === 'parcela') {
    if (desmarcados.includes(chaveTipo(c.parcela_tipo))) return false
    return c.parcela_tipo === 'so_conta' || !desmarcados.includes(c.parcela)
  }
  return !desmarcados.includes(textoDaColuna(c, chave) || EM_BRANCO)
}

// "Buscar conta…": o texto em qualquer coluna (sem acento, sem caixa).
export function passaBuscaConta(c: Conta, busca: string): boolean {
  return passaBusca(
    [c.centro_custo, c.agente, c.observacao, dataBr(c.emissao), dataBr(c.vencimento), valorBr(c.valor), c.parcela,
      c.motivo ?? null, textoDoPagamento(c.pagamento), dataBr(c.pago_em),
      // M-1102: as colunas novas.
      c.empresa ?? null, c.categoria ?? null, c.numero_documento ?? null, mesBr(c.competencia), rotuloDaSituacao(c.situacao),
      c.origem_rotulo ?? null],
    busca,
  )
}

// ── Excel ─────────────────────────────────────────────────────────────────────────────────────
// As linhas e as colunas como estão na tela (filtro, busca, Layout e ordem). Datas como data e
// Valor como número (soma no Excel); vazio = célula vazia. M-1102 (7): as colunas novas como na tela (o Mês de
// referência "dez/2026"; a Origem só o texto, sem o link).
export function linhasExcel(contas: ReadonlyArray<Conta>, colunas: ReadonlyArray<Coluna>): CelulaPlanilha[][] {
  const cab: CelulaPlanilha[] = colunas.map((c) => c.rotulo)
  const out: CelulaPlanilha[][] = [cab]
  for (const c of contas) {
    out.push(colunas.map((col): CelulaPlanilha => {
      if (col.chave === 'emissao') return c.emissao ? { data: c.emissao } : null
      if (col.chave === 'vencimento') return { data: c.vencimento }
      if (col.chave === 'pago') return c.pago_em ? { data: c.pago_em } : null
      if (col.chave === 'observacao') return [chaveNome(c.observacao), c.motivo?.trim()].filter(Boolean).join('\n') || null
      if (col.chave === 'valor') return c.valor == null || c.valor === '' ? null : Number(c.valor)
      return textoDaColuna(c, col.chave) || null
    }))
  }
  return out
}

export function nomeArquivoExcel(tipo: TipoConta, hojeIso: string): string {
  return `contas-${tipo === 'pagar' ? 'a-pagar' : 'a-receber'}-${hojeIso}.xlsx`
}

// ── Incluir / editar ──────────────────────────────────────────────────────────────────────────
export const FREQUENCIAS: ReadonlyArray<{ valor: Frequencia; rotulo: string; contas: number }> = [
  { valor: 'semanal', rotulo: 'Semanal', contas: 52 },
  { valor: 'quinzenal', rotulo: 'Quinzenal', contas: 24 },
  { valor: 'mensal', rotulo: 'Mensal', contas: 12 },
  { valor: 'semestral', rotulo: 'Semestral', contas: 2 },
  { valor: 'anual', rotulo: 'Anual', contas: 1 },
]
export const PARCELAS_MAX = 120

export type Repeticao = 'nenhuma' | 'frequencia' | 'parcelamento'

export type Formulario = {
  company_id: string
  categoria_id: string
  centro_custo_id: string
  agente_id: string
  numero_documento: string
  emissao: string
  competencia: string // "2026-12" (o campo de mês); vai como "2026-12-01"
  vencimento: string
  banco_id: string
  observacao: string
  valor: string
  repeticao: Repeticao
  frequencia: Frequencia
  parcelas: string
  valor_e: 'total' | 'parcela'
}

export function formularioVazio(): Formulario {
  return {
    company_id: '',
    categoria_id: '',
    centro_custo_id: '',
    agente_id: '',
    numero_documento: '',
    emissao: '',
    competencia: '',
    vencimento: '',
    banco_id: '',
    observacao: '',
    valor: '',
    repeticao: 'nenhuma',
    frequencia: 'mensal',
    parcelas: '12',
    valor_e: 'total',
  }
}

export function formularioDe(c: Conta): Formulario {
  return {
    ...formularioVazio(),
    company_id: c.company_id ?? '',
    categoria_id: c.categoria_id ?? '',
    centro_custo_id: c.centro_custo_id ?? '',
    agente_id: c.agente_id ?? '',
    numero_documento: c.numero_documento ?? '',
    emissao: c.emissao ?? '',
    competencia: mesDoCampo(c.competencia),
    vencimento: c.vencimento,
    banco_id: c.banco_id ?? '',
    observacao: c.observacao ?? '',
    valor: c.valor == null || c.valor === '' ? '' : valorBr(c.valor),
  }
}

// M-1102 (5): o Mês de referência segue a Emissão (sem ela, o Vencimento) até a pessoa mudar à mão. "2026-12-18" →
// "2026-12" (o valor do campo de mês); vazio → "".
export function mesDoCampo(iso: string | null | undefined): string {
  const m = String(iso ?? '').match(/^(\d{4})-(\d{2})/)
  return m ? `${m[1]}-${m[2]}` : ''
}
export function competenciaPadrao(f: Pick<Formulario, 'emissao' | 'vencimento'>): string {
  return mesDoCampo(f.emissao || f.vencimento)
}
// O Mês de referência digitado: "2026-12" (o campo de mês) ou "12/2026" (o navegador que mostra o campo de mês como
// texto, como o Safari do Mac) → "2026-12"; outro texto → null.
export const MSG_MES_INVALIDO = 'Mês de referência inválido: use mm/aaaa.'
export function lerMes(texto: string | null | undefined): string | null {
  const t = String(texto ?? '').trim()
  const iso = t.match(/^(\d{4})-(\d{1,2})$/)
  const br = t.match(/^(\d{1,2})\/(\d{4})$/)
  const [ano, mes] = iso ? [iso[1]!, Number(iso[2])] : br ? [br[2]!, Number(br[1])] : ['', 0]
  return mes >= 1 && mes <= 12 ? `${ano}-${String(mes).padStart(2, '0')}` : null
}

// O valor digitado ("1.500,00", "1500,5", "-14,10") → "1500.00"; vazio → null. A Pagar aceita
// vazio, zero e negativo (crédito), como a Contas a pagar de antes; a Receber pede o valor, maior
// que zero, como a Contas a receber de antes. Até 12 dígitos antes da vírgula (o servidor guarda
// numeric(14,2)), com a frase da tela de antes.
export const VALOR_MAXIMO = 'O valor máximo é R$ 999.999.999.999,99.'
export function valorDigitado(texto: string, tipo: TipoConta): { valor: string | null } | { erro: string } {
  if (!texto.trim()) return tipo === 'receber' ? { erro: 'Digite o valor.' } : { valor: null }
  const r = lerValor(texto, tipo === 'pagar')
  if ('erro' in r) return r
  if (r.valor.replace('-', '').split('.')[0].length > 12) return { erro: VALOR_MAXIMO }
  return { valor: r.valor }
}

export type CorpoConta = {
  company_id: string | null
  categoria_id: string | null
  centro_custo_id: string | null
  agente_id: string
  numero_documento: string | null
  emissao: string | null
  competencia: string | null // "2026-12-01"; vazio = o servidor calcula (Emissão, senão Vencimento)
  vencimento: string
  banco_id: string | null
  observacao: string | null
  valor: string | null
  repeticao?: { frequencia: Frequencia } | { parcelamento: { parcelas: number; intervalo: 'mensal'; valor_e: 'total' | 'parcela' } }
}

export const NUMERO_DOCUMENTO_MAX = 60 // o do servidor (financeiro_contas.numero_documento)
export const MSG_EMPRESA = 'Escolha a empresa.'
export const MSG_CATEGORIA = 'Escolha a categoria.'
export const MSG_CENTRO = 'Escolha o centro de custo.'

// O formulário → o corpo do POST (Incluir) / da prévia ou a recusa, com a frase para a pessoa. M-1102 (5): Empresa e
// Categoria só são obrigatórias no Incluir (`incluir`); no Editar, a conta antiga sem elas salva sem elas. A ordem
// das recusas é a dos campos da janela. M-1120 (6): na Pagar, o Centro de custo também, só no Incluir (o Editar salva
// o que já se sabe; quem cobra é o Pago).
export function corpoDo(f: Formulario, tipo: TipoConta, { incluir = true }: { incluir?: boolean } = {}): { corpo: CorpoConta } | { erro: string } {
  if (incluir && !f.company_id) return { erro: MSG_EMPRESA }
  if (!f.agente_id) return { erro: `Escolha o ${ABAS[tipo].agente.toLowerCase()}.` }
  if (incluir && !f.categoria_id) return { erro: MSG_CATEGORIA }
  if (incluir && tipo === 'pagar' && !f.centro_custo_id) return { erro: MSG_CENTRO }
  if (!f.vencimento) return { erro: f.repeticao === 'nenhuma' ? 'Digite o vencimento.' : 'Digite o 1º vencimento.' }
  const v = valorDigitado(f.valor, tipo)
  if ('erro' in v) return v
  if (f.numero_documento.trim().length > NUMERO_DOCUMENTO_MAX) return { erro: `O Nº do documento vai até ${NUMERO_DOCUMENTO_MAX} letras.` }
  const mes = f.competencia.trim() ? lerMes(f.competencia) : ''
  if (mes === null) return { erro: MSG_MES_INVALIDO }
  const corpo: CorpoConta = {
    company_id: f.company_id || null,
    categoria_id: f.categoria_id || null,
    centro_custo_id: f.centro_custo_id || null,
    agente_id: f.agente_id,
    numero_documento: f.numero_documento.trim() || null,
    emissao: f.emissao || null,
    competencia: mes ? `${mes}-01` : null,
    vencimento: f.vencimento,
    banco_id: f.banco_id || null,
    observacao: f.observacao.trim() || null,
    valor: v.valor,
  }
  if (f.repeticao === 'frequencia') corpo.repeticao = { frequencia: f.frequencia }
  if (f.repeticao === 'parcelamento') {
    const n = Number(f.parcelas)
    if (!Number.isInteger(n) || n < 2 || n > PARCELAS_MAX) return { erro: `O nº de parcelas vai de 2 a ${PARCELAS_MAX}.` }
    if (v.valor == null) return { erro: 'Digite o valor para parcelar.' }
    if (Number(v.valor) <= 0) return { erro: 'Para parcelar, o valor deve ser maior que zero.' }
    corpo.repeticao = { parcelamento: { parcelas: n, intervalo: 'mensal', valor_e: f.valor_e } }
  }
  return { corpo }
}

// Editar: só o que mudou (a posição na parcela/frequência não muda).
export function mudancasDa(antes: Formulario, depois: Formulario, corpo: CorpoConta): Partial<CorpoConta> {
  const out: Partial<CorpoConta> = {}
  if (antes.company_id !== depois.company_id) out.company_id = corpo.company_id
  if (antes.categoria_id !== depois.categoria_id) out.categoria_id = corpo.categoria_id
  if (antes.numero_documento.trim() !== depois.numero_documento.trim()) out.numero_documento = corpo.numero_documento
  if (antes.competencia !== depois.competencia) out.competencia = corpo.competencia
  if (antes.banco_id !== depois.banco_id) out.banco_id = corpo.banco_id
  if (antes.centro_custo_id !== depois.centro_custo_id) out.centro_custo_id = corpo.centro_custo_id
  if (antes.agente_id !== depois.agente_id) out.agente_id = corpo.agente_id
  if (antes.emissao !== depois.emissao) out.emissao = corpo.emissao
  if (antes.vencimento !== depois.vencimento) out.vencimento = corpo.vencimento
  if (antes.observacao.trim() !== depois.observacao.trim()) out.observacao = corpo.observacao
  if (antes.valor !== depois.valor) out.valor = corpo.valor
  return out
}

// O total de uma lista (em centavos; sem valor = zero) e quantas estão sem valor.
export function totalDa(lista: ReadonlyArray<{ valor: string | number | null }>): { reais: string; semValor: number } {
  let centavos = 0
  let semValor = 0
  for (const c of lista) {
    const n = c.valor == null || c.valor === '' ? NaN : Number(c.valor)
    if (Number.isNaN(n)) semValor++
    else centavos += Math.round(n * 100)
  }
  return { reais: `R$ ${valorBr(centavos / 100)}`, semValor }
}

// A mensagem do servidor ({ code, mensagem }) ou a do pydantic (422 com lista).
export function msgErro(e: any): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object' && !Array.isArray(d) && d.mensagem) return String(d.mensagem)
  if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg).replace(/^Value error, /, '')
  if (typeof d === 'string') return d
  if (d?.code) return String(d.code)
  return e?.message || 'Erro'
}

// O código da recusa do servidor ({ code, mensagem }); sem ele, "". M-1120: "falta_obrigatorio" no Pago.
export function codigoDoErro(e: any): string {
  const d = e?.data?.detail
  return d && typeof d === 'object' && !Array.isArray(d) && d.code ? String(d.code) : ''
}
