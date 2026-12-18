// M-727 (Prévia 137, 10/12/2026): Financeiro › Contas — abas Pagar e Receber (components/
// ContasTabela.vue). O que é puro (sem tela): colunas, textos da célula, o Filtrar de cada coluna
// (a Parcela com os tipos Frequência, Parcelamento e Só conta), a busca, o Excel e o formulário do
// Incluir/editar. As datas e os textos da Parcela vêm do servidor (services/financeiro_contas.py).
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

// Em aberto | Pagas | Todas (só na Pagar).
export type Situacao = 'abertas' | 'pagas' | 'todas'
export const SITUACOES: ReadonlyArray<{ valor: Situacao; rotulo: string }> = [
  { valor: 'abertas', rotulo: 'Em aberto' },
  { valor: 'pagas', rotulo: 'Pagas' },
  { valor: 'todas', rotulo: 'Todas' },
]
export function passaSituacao(c: Pick<Conta, 'pago_em'>, s: Situacao): boolean {
  return s === 'todas' || (s === 'pagas') === !!c.pago_em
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

// O que muda de uma aba para a outra.
export const ABAS: Record<TipoConta, {
  aba: string
  // M-973/M-974 (Prévia 172, 16/12/2026): a caixinha do grupo que abre a aba ("Tudo liberado": Ver, Editar com o
  // Pago, Excluir). Mesmos nomes em apps/api/app/schemas/permissions.py.
  chave: 'financeiro_pagar' | 'financeiro_receber'
  // M-1103 (Financeiro passo 3, 18/12/2026): a coluna, o filtro e o campo dizem "Parceiro" nas duas abas
  // (Fornecedor e Cliente viraram o Parceiro); o `papel` segue só para a rota da lista (a M-1102 troca).
  agente: string // a coluna e o campo
  papel: 'fornecedor' | 'cliente'
  incluir: string
  editar: string
  cadastro: string // onde se cadastra o Parceiro
}> = {
  pagar: {
    aba: 'Pagar',
    chave: 'financeiro_pagar',
    agente: 'Parceiro',
    papel: 'fornecedor',
    incluir: 'Incluir conta a pagar',
    editar: 'Editar conta a pagar',
    cadastro: '/cadastros/financeiro-parceiro',
  },
  receber: {
    aba: 'Receber',
    chave: 'financeiro_receber',
    agente: 'Parceiro',
    papel: 'cliente',
    incluir: 'Incluir conta a receber',
    editar: 'Editar conta a receber',
    cadastro: '/cadastros/financeiro-parceiro',
  },
}

export type ChaveColuna = 'centro' | 'agente' | 'pagamento' | 'observacao' | 'emissao' | 'vencimento' | 'valor' | 'parcela' | 'pago'
export type Coluna = { chave: ChaveColuna; rotulo: string; esquerda?: boolean }

// As colunas, na ordem do pedido (a caixinha vem antes, fora do Layout). Status (dias) saiu de vez.
export function colunasDa(tipo: TipoConta): Coluna[] {
  const pagar = tipo === 'pagar'
  return [
    { chave: 'centro', rotulo: 'Centro de custo' },
    { chave: 'agente', rotulo: ABAS[tipo].agente, esquerda: true },
    ...(pagar ? [{ chave: 'pagamento', rotulo: 'PIX / conta', esquerda: true } as Coluna] : []),
    { chave: 'observacao', rotulo: 'Observação', esquerda: true },
    { chave: 'emissao', rotulo: 'Emissão' },
    { chave: 'vencimento', rotulo: 'Vencimento' },
    { chave: 'valor', rotulo: 'Valor' },
    { chave: 'parcela', rotulo: 'Parcela' },
    ...(pagar ? [{ chave: 'pago', rotulo: 'Pago' } as Coluna] : []),
  ]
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
  if (chave === 'emissao' || chave === 'vencimento' || chave === 'valor' || chave === 'pago') {
    const porChave = new Map<string, number>()
    let branco = false
    for (const c of contas) {
      const texto = textoDaColuna(c, chave)
      if (!texto) { branco = true; continue }
      const ordem = chave === 'valor' ? Number(c.valor) : Date.parse(String(chave === 'emissao' ? c.emissao : chave === 'pago' ? c.pago_em : c.vencimento))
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
      c.motivo ?? null, textoDoPagamento(c.pagamento), dataBr(c.pago_em)],
    busca,
  )
}

// ── Excel ─────────────────────────────────────────────────────────────────────────────────────
// As linhas e as colunas como estão na tela (filtro, busca, Layout e ordem). Datas como data e
// Valor como número (soma no Excel); vazio = célula vazia.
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
  centro_custo_id: string
  agente_id: string
  emissao: string
  vencimento: string
  observacao: string
  valor: string
  repeticao: Repeticao
  frequencia: Frequencia
  parcelas: string
  valor_e: 'total' | 'parcela'
}

export function formularioVazio(): Formulario {
  return {
    centro_custo_id: '',
    agente_id: '',
    emissao: '',
    vencimento: '',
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
    centro_custo_id: c.centro_custo_id ?? '',
    agente_id: c.agente_id ?? '',
    emissao: c.emissao ?? '',
    vencimento: c.vencimento,
    observacao: c.observacao ?? '',
    valor: c.valor == null || c.valor === '' ? '' : valorBr(c.valor),
  }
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
  centro_custo_id: string | null
  agente_id: string
  emissao: string | null
  vencimento: string
  observacao: string | null
  valor: string | null
  repeticao?: { frequencia: Frequencia } | { parcelamento: { parcelas: number; intervalo: 'mensal'; valor_e: 'total' | 'parcela' } }
}

// O formulário → o corpo do POST (Incluir) ou a recusa, com a frase para a pessoa.
export function corpoDo(f: Formulario, tipo: TipoConta): { corpo: CorpoConta } | { erro: string } {
  if (!f.agente_id) return { erro: `Escolha o ${ABAS[tipo].agente.toLowerCase()}.` }
  if (!f.vencimento) return { erro: f.repeticao === 'nenhuma' ? 'Digite o vencimento.' : 'Digite o 1º vencimento.' }
  const v = valorDigitado(f.valor, tipo)
  if ('erro' in v) return v
  const corpo: CorpoConta = {
    centro_custo_id: f.centro_custo_id || null,
    agente_id: f.agente_id,
    emissao: f.emissao || null,
    vencimento: f.vencimento,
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
