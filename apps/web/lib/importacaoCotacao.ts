// M-990 (Prévia 157, 16/12/2026; o dono aprovou as fotos) — Compras › Cotação em lista, igual em
// Celular, Eletro e Mala, a aba Simulador e as janelas "Simular fator" e "Fotos". Só as regras e os
// textos, sem tela (testadas em tests/importacao-cotacao-m990.cjs). As telas:
//  - components/ImportacaoCotacao.vue: a barra e a lista da Cotação (sai a matriz do Eletro/Mala, sai a
//    tela do Celular e a barra Taxa/Adicional/Fretes; os números dela ficam guardados no servidor e o
//    lote novo do Celular continua vindo preenchido);
//  - components/ImportacaoSimulador.vue: a aba Simulador (o MESMO para os três departamentos);
//  - components/ImportacaoSimularFator.vue e ImportacaoCotacaoFotos.vue: as duas janelas;
//  - components/ImportacaoSimuladorCampos.vue e ImportacaoSimuladorConta.vue: os grupos de valores e a
//    conta, comuns à aba e à janela.
// O servidor é o das M-987 a M-989 (routers/importacao.py): GET/PATCH /simulador, POST
// /simulador/calcular, GET/POST/PATCH/DELETE /cotacao-itens, POST /cotacao-itens/{id}/usar-fator e as
// rotas dos arquivos (fotos e o PDF da simulação, guardados no MEGA).
import {
  caixasLigado, opcoesDeNomes, passaBusca, passaCaixas, type OpcaoFiltro,
} from '~/lib/importacaoFiltros'

export type Departamento = 'celular' | 'eletro' | 'mala'

/** Uma linha da Cotação (CotacaoItemOut). Números já como número (o servidor manda float). */
export type CotacaoItem = {
  id: string
  categoria: string
  produto: string | null
  descricao: string | null
  /** O dono: "MOQ é a capacidade do container". */
  moq: number | null
  valor_usd: number | null
  /** O PREÇO BASE digitado (o dono: "R$240 é o preço base da Air Fryer para entrar no sistema"). O fator não mexe nele. */
  valor_brl: number | null
  /** Vazio até "Usar fator". */
  fator: number | null
  fornecedor_id: string | null
  fornecedor_nome: string | null
  /** Só os itens do Simulador que este produto mudou (câmbio, frete…); {} = tudo do Simulador. */
  simulador_proprio: Record<string, number> | null
  /** Fotos + PDFs da linha: o número da coluna Fotos (0 = "—"). */
  arquivos: number
  criado_por_nome?: string | null
  criado_em?: string | null
  atualizado_em?: string | null
}

// ── Números no formato brasileiro ───────────────────────────────────────────────────────────────
function numero(v: unknown): number | null {
  if (v == null || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}
function casas(n: number, min: number, max = min): string {
  return n.toLocaleString('pt-BR', { minimumFractionDigits: min, maximumFractionDigits: max })
}
/** "19,30" (vazio = ""). */
export function textoDecimal(v: unknown): string {
  const n = numero(v)
  return n == null ? '' : casas(n, 2)
}
/** "US$ 19,30" (vazio = "—"). */
export function textoUsd(v: unknown): string {
  const n = numero(v)
  return n == null ? '—' : `US$ ${casas(n, 2)}`
}
/** "R$ 240,00" (vazio = "—"). */
export function textoReais(v: unknown): string {
  const n = numero(v)
  return n == null ? '—' : `R$ ${casas(n, 2)}`
}
/** "2.270" (vazio = "—"). */
export function textoInteiro(v: unknown): string {
  const n = numero(v)
  return n == null ? '—' : casas(Math.round(n), 0)
}
/** O fator com duas casas: "2,03" (vazio = "—"). */
export function textoFator(v: unknown): string {
  const n = numero(v)
  return n == null ? '—' : casas(n, 2)
}
/** O câmbio com 2 a 4 casas: "5,7691", "5,70" (vazio = "—"). */
export function textoCambio(v: unknown): string {
  const n = numero(v)
  return n == null ? '—' : casas(n, 2, 4)
}
/** A alíquota (fração) em %: 0.18 → "18,00%" (vazio = "—"). */
export function textoPct(v: unknown): string {
  const n = numero(v)
  return n == null ? '—' : `${casas(n * 100, 2)}%`
}

// ── O que se digita ─────────────────────────────────────────────────────────────────────────────
/**
 * O número digitado, no formato brasileiro: "6.500,00", "19,3", "2.270", "18%", "US$ 19,30",
 * "R$ 240"; também "5.70" (ponto decimal, quando não é milhar). O "US$", o "R$" e o "%" são
 * ignorados. Vazio = null; o que não é número (ou negativo) = NaN.
 */
export function lerNumero(texto: unknown): number | null {
  const t = String(texto ?? '').replace(/US\$|R\$|%/gi, '').replace(/[\s ]+/g, '')
  if (!t) return null
  let limpo: string
  if (/^\d{1,3}(\.\d{3})+(,\d+)?$/.test(t)) limpo = t.replace(/\./g, '').replace(',', '.')
  else if (/^\d+(,\d+)?$/.test(t)) limpo = t.replace(',', '.')
  else if (/^\d+\.\d+$/.test(t)) limpo = t
  else return Number.NaN
  const n = Number(limpo)
  return Number.isFinite(n) ? n : Number.NaN
}
/** Inteiro (MOQ, quantidade): "2.270" → 2270. Vazio = null; decimal ou o que não é número = NaN. */
export function lerInteiro(texto: unknown): number | null {
  const n = lerNumero(texto)
  if (n == null) return null
  return Number.isInteger(n) ? n : Number.NaN
}

// ── O Simulador (Parte A, M-987): o MESMO para Celular, Eletro e Mala ──────────────────────────
export type Unidade = 'usd' | 'brl' | 'pct' | 'int' | 'cambio'
export type CampoSimulador = { chave: string; rotulo: string; unidade: Unidade }
export type GrupoSimulador = { titulo: string; campos: CampoSimulador[] }

/** O câmbio: na aba, "Câmbio do dia · PTAX venda 16/12", travado; na janela Simular, editável. */
export const CHAVE_CAMBIO = 'cambio'
const usd = (chave: string, rotulo: string): CampoSimulador => ({ chave, rotulo, unidade: 'usd' })
const brl = (chave: string, rotulo: string): CampoSimulador => ({ chave, rotulo, unidade: 'brl' })
const pct = (chave: string, rotulo: string): CampoSimulador => ({ chave, rotulo, unidade: 'pct' })
/** Os grupos da esquerda, na ordem do pedido (as taxas por container em A–Z). Alíquotas em fração. */
export const GRUPOS_SIMULADOR: ReadonlyArray<GrupoSimulador> = [
  { titulo: 'CÂMBIO E FRETE', campos: [
    { chave: CHAVE_CAMBIO, rotulo: 'Câmbio do dia', unidade: 'cambio' },
    usd('frete_seguro_usd', 'Frete + Seguro por container (US$)'),
    brl('frete_nacional_brl', 'Frete nacional (R$)'),
    usd('inspecao_usd', 'Inspeção pré-embarque (US$)'),
  ] },
  { titulo: 'IMPOSTOS NA IMPORTAÇÃO', campos: [
    pct('aliquota_ii', 'II'), pct('aliquota_ipi', 'IPI'), pct('aliquota_pis', 'PIS'), pct('aliquota_cofins', 'COFINS'),
    pct('aliquota_afrmm', 'AFRMM'),
  ] },
  { titulo: 'TAXAS POR CONTAINER (R$)', campos: [
    brl('armazenagem_brl', 'Armazenagem terminal'), brl('corretagem_cambio_brl', 'Corretagem câmbio'),
    brl('despachante_honorarios_brl', 'Despachante honorários'), brl('despachante_sda_brl', 'Despachante S.D.A'),
    brl('taxa_bl_brl', 'Taxa BL'), brl('taxa_siscomex_brl', 'Taxa SISCOMEX'),
  ] },
  { titulo: 'SOBRE O SUBTOTAL', campos: [
    pct('aliquota_icms', 'ICMS'), pct('aliquota_impostos_fed', 'Impostos federais saída NF'),
    pct('aliquota_taxas_gerais', 'Taxas gerais de importação'),
  ] },
  { titulo: 'SOBRE O CIF', campos: [pct('aliquota_intermediacao', 'Intermediação')] },
]
/** As 18 chaves que o PATCH /simulador aceita (o câmbio não: é automático). */
export const CHAVES_SIMULADOR: ReadonlyArray<string> = GRUPOS_SIMULADOR
  .flatMap((g) => g.campos.map((c) => c.chave)).filter((c) => c !== CHAVE_CAMBIO)
/** O grupo PRODUTO da janela Simular fator, antes dos do Simulador. */
export const GRUPO_PRODUTO: GrupoSimulador = {
  titulo: 'PRODUTO',
  campos: [usd('valor_usd', 'Valor USD'), { chave: 'moq', rotulo: 'MOQ (capacidade do container)', unidade: 'int' }],
}

export type Simulador = Record<string, number | null> & {
  cambio_dia: number | null
  data_cambio: string | null
  pode_editar?: boolean
}

/** "Câmbio do dia · PTAX venda 16/12" (data_cambio em dd/mm; sem data, sem ela). */
export function rotuloCambio(dataCambio: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(dataCambio ?? ''))
  return m ? `Câmbio do dia · PTAX venda ${m[3]}/${m[2]}` : 'Câmbio do dia · PTAX venda'
}

/** O valor do campo como a tela mostra: "6.500,00", "18,00%", "2.270", "5,7691" (vazio = ""). */
export function textoDoCampo(valor: unknown, unidade: Unidade): string {
  const n = numero(valor)
  if (n == null) return ''
  if (unidade === 'pct') return textoPct(n)
  if (unidade === 'int') return textoInteiro(n)
  if (unidade === 'cambio') return textoCambio(n)
  return casas(n, 2)
}
/**
 * O que foi digitado no campo, no número que vai para o servidor: a alíquota em fração (18 → 0.18,
 * de 0 a 100%), o MOQ inteiro, o câmbio maior que zero. Vazio = null; inválido = NaN.
 */
export function lerDoCampo(texto: unknown, unidade: Unidade): number | null {
  if (unidade === 'int') return lerInteiro(texto)
  const n = lerNumero(texto)
  if (n == null || Number.isNaN(n)) return n
  if (unidade === 'pct') return n > 100 ? Number.NaN : Math.round(n * 1e6) / 1e8
  if (unidade === 'cambio' && n <= 0) return Number.NaN
  // Valores em centavos: o servidor recusa o Valor USD com mais de 2 casas (usar-fator e a linha).
  if (unidade === 'usd' || unidade === 'brl') return emCentavos(n)
  return n
}
/** 19,305 → 19,31 (o servidor guarda o Valor USD e o Valor R$ com 2 casas). */
export function emCentavos(n: number): number {
  return Math.round(n * 100) / 100
}
export const ERRO_CAMPO: Record<Unidade, string> = {
  usd: 'digite um valor, como 6.500,00',
  brl: 'digite um valor, como 6.500,00',
  pct: 'digite a alíquota em %, como 18,00 (de 0 a 100)',
  int: 'digite um número inteiro, como 2.270',
  cambio: 'digite o câmbio, como 5,70',
}
/** "II: digite a alíquota em %, como 18,00 (de 0 a 100)". */
export function textoCampoInvalido(campo: CampoSimulador): string {
  return `${campo.rotulo}: ${ERRO_CAMPO[campo.unidade]}`
}

/** Os valores do Simulador para um produto: os do Simulador, o câmbio do dia e, por cima, os dele. */
export function valoresDoProduto(sim: Simulador, proprio: Record<string, unknown> | null | undefined): Record<string, number | null> {
  const v: Record<string, number | null> = { [CHAVE_CAMBIO]: numero(sim.cambio_dia) }
  for (const k of CHAVES_SIMULADOR) v[k] = numero(sim[k])
  for (const [k, x] of Object.entries(proprio ?? {})) {
    if (k in v && numero(x) != null) v[k] = numero(x)
  }
  return v
}
const igual = (a: number | null, b: number | null) => a != null && b != null && Math.abs(a - b) < 1e-9
/** O `proprio` que vai ao servidor: só o que difere do Simulador (e o câmbio, se difere do do dia). */
export function proprioDiferente(sim: Simulador, valores: Record<string, number | null | undefined>): Record<string, number> {
  const base = valoresDoProduto(sim, null)
  const out: Record<string, number> = {}
  for (const k of [CHAVE_CAMBIO, ...CHAVES_SIMULADOR]) {
    const x = valores[k]
    if (x == null || Number.isNaN(x)) continue
    if (!igual(x, base[k])) out[k] = x
  }
  return out
}

// ── A conta (POST /simulador/calcular e o "calculo" do usar-fator) ──────────────────────────────
export type LinhaDaConta = { label: string; usd: number | null; brl: number | null; aliquota: number | null; destaque: boolean }
export type Calculo = {
  cambio: number
  data_cambio: string | null
  cambio_proprio?: boolean
  linhas: LinhaDaConta[]
  total_processo_usd: number
  total_processo_brl: number
  valor_unidade_usd: number
  valor_unidade_brl: number
  fator: number
}
/** A resposta do POST /cotacao-itens/{id}/usar-fator: a linha, a conta e o PDF (ok = false: o aviso). */
export type RespostaUsarFator = {
  item: CotacaoItem
  calculo?: Calculo | null
  pdf?: { ok: boolean; nome?: string | null; aviso?: string | null } | null
}
/** O aviso do PDF que não subiu (null = subiu ou não veio o pdf). */
export function avisoDoPdf(r: Pick<RespostaUsarFator, 'pdf'> | null | undefined): string | null {
  if (!r?.pdf || r.pdf.ok !== false) return null
  return String(r.pdf.aviso ?? '').trim() || 'O fator foi gravado, mas o PDF não subiu para o MEGA.'
}
/** "Fator: 2,05" (o quadro Teste do Simulador). */
export function textoFatorTeste(fator: unknown): string {
  return `Fator: ${textoFator(fator)}`
}
/** "Fator estimado: 2,03 · chega por R$ 223,84 (preço base R$ 240,00 não muda)"; sem preço base, sem o parêntese. */
export function textoFatorEstimado(calc: Pick<Calculo, 'fator' | 'valor_unidade_brl'>, precoBase: unknown): string {
  const base = numero(precoBase)
  const fim = base == null ? '' : ` (preço base ${textoReais(base)} não muda)`
  return `Fator estimado: ${textoFator(calc.fator)} · chega por ${textoReais(calc.valor_unidade_brl)}${fim}`
}
/** "Usar fator 2,03" (sem a conta, "Usar fator"). */
export function textoUsarFator(calc: Pick<Calculo, 'fator'> | null | undefined): string {
  return calc && numero(calc.fator) != null ? `Usar fator ${textoFator(calc.fator)}` : 'Usar fator'
}

// ── A Cotação (Parte B, M-988) ──────────────────────────────────────────────────────────────────
// M-1103 (Financeiro passo 3, 18/12/2026): a coluna, a busca, a contagem e os textos dizem "Parceiro"
// (Fornecedor e Cliente viraram o Parceiro). Nomes internos (fornecedor, fornecedor_id) não mudam.
export const PLACEHOLDER_BUSCA_COTACAO = 'Buscar por produto, descrição ou parceiro…'
export const VAZIO_COTACAO = 'Nenhum produto na cotação'
export const VAZIO_FILTRO_COTACAO = 'Nenhum produto com esse filtro.'
export const TEXTO_SIMULADOR_UNICO = 'O mesmo Simulador para Celular, Eletro e Mala'
export const TEXTO_VEM_DO_SIMULADOR = 'Vêm do Simulador; o que mudar aqui fica só neste produto'
export const TEXTO_VAI_PARA_FOTOS = 'A simulação vai para as Fotos do produto'
export const TEXTO_ARRASTE = 'Arraste as fotos aqui'
export const BOTAO_ANEXAR = 'Anexar fotos'
export const SEM_FOTOS = 'Nenhuma foto ainda'
/** "Guardadas no MEGA: /uranyx/Cotação/airfryer vidro UAF001 M1 110-220v". */
export function textoPasta(pasta: string | null | undefined): string {
  return `Guardadas no MEGA: ${pasta || '—'}`
}

/** As colunas da lista. O Produto fica sempre na frente; as outras mudam de lugar e somem pelo Layout ▾. */
export type ChaveColunaCotacao = 'produto' | 'descricao' | 'moq' | 'valor_usd' | 'fator' | 'valor_brl' | 'fotos' | 'fornecedor'
export type ChaveLayoutCotacao = Exclude<ChaveColunaCotacao, 'produto'>
export type ColunaCotacao = { chave: ChaveColunaCotacao; rotulo: string; largura: number; filtro?: boolean }
export const COLUNA_PRODUTO: ColunaCotacao = { chave: 'produto', rotulo: 'Produto', largura: 240 }
export const COLUNAS_LAYOUT_COTACAO: ReadonlyArray<ColunaCotacao & { chave: ChaveLayoutCotacao }> = [
  { chave: 'descricao', rotulo: 'Descrição', largura: 220 },
  { chave: 'moq', rotulo: 'MOQ', largura: 76 },
  { chave: 'valor_usd', rotulo: 'Valor USD', largura: 100 },
  { chave: 'fator', rotulo: 'Fator', largura: 104 },
  { chave: 'valor_brl', rotulo: 'Valor R$', largura: 108 },
  { chave: 'fotos', rotulo: 'Fotos', largura: 60 },
  { chave: 'fornecedor', rotulo: 'Parceiro', largura: 200, filtro: true },
]
/** As escondidas e a ordem ficam neste navegador (uma chave só para os 3 departamentos). */
export const CHAVE_COLUNAS_OCULTAS_COTACAO = 'importacao.cotacao.colunasOcultas'
export const CHAVE_ORDEM_COTACAO = 'importacao.cotacao.colunasOrdem'
export function lerColunasOcultasCotacao(texto: string | null | undefined): ChaveLayoutCotacao[] {
  const validas = new Set<string>(COLUNAS_LAYOUT_COTACAO.map((c) => c.chave))
  const lidas = String(texto ?? '').split(',').map((s) => s.trim()).filter((s) => validas.has(s))
  return [...new Set(lidas)] as ChaveLayoutCotacao[]
}

/** As caixas do "Filtrar" do Fornecedor: os nomes A–Z e "(em branco)" no fim (linha sem fornecedor). */
export function opcoesFornecedores(itens: ReadonlyArray<Pick<CotacaoItem, 'fornecedor_nome'>>): OpcaoFiltro[] {
  return opcoesDeNomes(itens.map((i) => i.fornecedor_nome))
}
export type FiltrosCotacao = { busca: string; fornecedores: ReadonlyArray<string> }
/** As linhas da tela: a busca (produto, descrição ou fornecedor; sem acento) e o Filtrar do Fornecedor. */
export function filtrarCotacao<T extends Pick<CotacaoItem, 'produto' | 'descricao' | 'fornecedor_nome'>>(
  itens: ReadonlyArray<T>, f: FiltrosCotacao,
): T[] {
  const opcoes = opcoesFornecedores(itens)
  return itens.filter((i) => passaBusca([i.produto, i.descricao, i.fornecedor_nome], f.busca)
    && passaCaixas(String(i.fornecedor_nome ?? '').trim(), f.fornecedores, opcoes))
}
export function filtroFornecedorLigado(itens: ReadonlyArray<Pick<CotacaoItem, 'fornecedor_nome'>>, desmarcadas: ReadonlyArray<string>): boolean {
  return caixasLigado(desmarcadas, opcoesFornecedores(itens))
}
/** "9 produto(s) · 4 parceiro(s)": as linhas da tela e os parceiros diferentes delas. */
export function textoContagemCotacao(linhas: ReadonlyArray<Pick<CotacaoItem, 'fornecedor_id' | 'fornecedor_nome'>>): string {
  const fornecedores = new Set(linhas.map((l) => l.fornecedor_id || String(l.fornecedor_nome ?? '').trim()).filter(Boolean))
  return `${linhas.length} produto(s) · ${fornecedores.size} parceiro(s)`
}
/** O "Simular" só aparece com Valor USD. */
export function podeSimular(item: Pick<CotacaoItem, 'valor_usd'>): boolean {
  const n = numero(item.valor_usd)
  return n != null && n > 0
}
/** A coluna Fotos: "—" sem arquivo; com, o número. */
export function textoFotos(arquivos: unknown): string {
  const n = numero(arquivos)
  return n ? String(n) : '—'
}
export function rotuloDepartamento(dep: string | null | undefined): string {
  const d = String(dep ?? '').toLowerCase()
  return d === 'celular' ? 'Celular' : d === 'eletro' ? 'Eletro' : d === 'mala' ? 'Mala' : d
}
export function nomeDoProduto(item: Pick<CotacaoItem, 'produto'>): string {
  return String(item.produto ?? '').trim() || '(sem nome)'
}
/** "Simular fator · airfryer vidro UAF001 M1 110/220v". */
export function tituloSimular(item: Pick<CotacaoItem, 'produto'>): string {
  return `Simular fator · ${nomeDoProduto(item)}`
}
/** "Fotos · airfryer vidro UAF001 M1 110/220v". */
export function tituloFotos(item: Pick<CotacaoItem, 'produto'>): string {
  return `Fotos · ${nomeDoProduto(item)}`
}
/** "anbolife · Eletro" (sem parceiro: "Sem parceiro · Eletro"). */
export function subtituloDoItem(item: Pick<CotacaoItem, 'fornecedor_nome' | 'categoria'>, departamento?: string | null): string {
  return `${String(item.fornecedor_nome ?? '').trim() || 'Sem parceiro'} · ${rotuloDepartamento(departamento || item.categoria)}`
}
/** A pergunta da lixeira (a mesma da Cotação de antes). */
export function perguntaExcluirItem(item: Pick<CotacaoItem, 'produto'>): string {
  return `Excluir produto "${String(item.produto ?? '').trim() || '(sem nome)'}"?`
}

// ── As Fotos (Parte C, M-989) ───────────────────────────────────────────────────────────────────
export type ArquivoCotacao = {
  id: string
  nome: string
  tipo: 'foto' | 'pdf' | string
  tamanho?: number | null
  enviado_por_nome?: string | null
  enviado_em?: string | null
}
export type ListaDeArquivos = { pasta: string | null; arquivos: ArquivoCotacao[]; pode_editar?: boolean }
/** Até 60 por envio (o servidor recusa mais). */
export const MAX_POR_ENVIO = 60
/** O que o "Anexar fotos" oferece: fotos e PDF. */
export const ACEITA_FOTOS = 'image/*,.heic,.heif,.jfif,.avif,application/pdf,.pdf'
/** "16/12/2026" no fuso de quem vê (vazio = "—"). */
export function textoDataArquivo(iso: string | null | undefined): string {
  const t = String(iso ?? '')
  const so = /^(\d{4})-(\d{2})-(\d{2})$/.exec(t)
  if (so) return `${so[3]}/${so[2]}/${so[1]}`
  const d = new Date(t)
  if (!t || Number.isNaN(d.getTime())) return '—'
  const dd = String(d.getDate()).padStart(2, '0')
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  return `${dd}/${mm}/${d.getFullYear()}`
}
export function perguntaTirarArquivo(arq: Pick<ArquivoCotacao, 'nome'>): string {
  return `Tirar "${arq.nome}" das Fotos? O arquivo vai para a lixeira do MEGA.`
}
/** O endereço do arquivo (miniatura de 320 px para a grade; sem nada, a foto inteira ou o PDF). */
export function rotaArquivo(itemId: string, arqId: string, miniatura = false): string {
  return `/api/importacao/cotacao-itens/${encodeURIComponent(itemId)}/arquivos/${encodeURIComponent(arqId)}${miniatura ? '?miniatura=1' : ''}`
}

// ── As recusas do servidor ──────────────────────────────────────────────────────────────────────
const POR_CODIGO: Record<string, string> = {
  sem_cambio: 'Sem câmbio: digite o câmbio para fazer a conta.',
  sem_valor_usd: 'Preencha o Valor USD do produto.',
  valor_invalido: 'Valor inválido.',
  fornecedor_invalido: 'Esse parceiro não está no cadastro.',
  centro_nao_permitido: 'Este departamento não é de um centro de custo seu.',
  mega_sidecar: 'O MEGA não respondeu. Tente de novo daqui a pouco.',
  no_files: 'Escolha pelo menos uma foto.',
  sem_produto: 'Dê um nome ao produto antes de anexar fotos: elas ficam numa pasta com o nome dele.',
  too_many_files: `Até ${MAX_POR_ENVIO} arquivos por vez.`,
}
/** O texto da recusa: o do servidor (message ou mensagem), o do código ou o `padrao`. */
export function textoDoErro(e: any, padrao: string): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object') {
    if (d.code === 'tipo_nao_aceito' && Array.isArray(d.arquivos) && d.arquivos.length) {
      return `Só fotos e PDF. Não aceito: ${d.arquivos.join(', ')}.`
    }
    const m = typeof d.message === 'string' ? d.message : typeof d.mensagem === 'string' ? d.mensagem : ''
    if (m.trim()) return m
    if (typeof d.code === 'string' && POR_CODIGO[d.code]) return POR_CODIGO[d.code]
  }
  if (typeof d === 'string' && POR_CODIGO[d]) return POR_CODIGO[d]
  if (e?.statusCode === 403 || e?.status === 403) return 'Sem permissão para isso.'
  return padrao
}

// ── O valor do campo de texto que grava sozinho ─────────────────────────────────────────────────
// Como o v-valor da página (M-411): a resposta de uma gravação redesenha a tela e o :value comum
// apagava o que se digitava em outro campo. Com o cursor no campo e algo digitado, fica o digitado.
export const vTextoCampo = {
  getSSRProps: ({ value }: { value: unknown }) => ({ value: String(value ?? '') }),
  beforeMount(el: HTMLInputElement, { value }: { value: unknown }) {
    el.value = String(value ?? '')
  },
  updated(el: HTMLInputElement, { value, oldValue }: { value: unknown; oldValue: unknown }) {
    if (typeof document !== 'undefined' && document.activeElement === el && el.value !== String(oldValue ?? '')) return
    if (el.value !== String(value ?? '')) el.value = String(value ?? '')
  },
}
