// Cartão vermelho da Tabela de Preços (M-3, 17/11/2026) — a regra num lugar só.
//
// M-22 (24/11/2026): a coluna Pendências da aba Faturamento conta os cartões
// vermelhos de cada conta "pela MESMA regra do cartão da grade". Para não
// existir uma cópia que um dia diverge, a regra saiu da página
// (pages/pricing/[tab].vue) e mora aqui: a grade e o Faturamento
// (components/FaturamentoPainel.vue) chamam ESTAS funções. O código foi movido
// sem mudar uma linha da regra; tests/pricing-cartao-compartilhado.cjs compara
// com a cópia congelada de antes da M-22.
//
// Sem import aqui: os testes rodam este arquivo solto.

// ---------- Conferência dos anúncios (02/11/2026)
// O servidor lê o preço VIVO de cada anúncio e guarda; a célula ganha (!)
// quando algum anúncio dela foge da margem de erro em relação ao preço da
// Tabela, e o cartão vermelho junta esse e os outros problemas da célula.
export type AnuncioConferido = {
  anuncio: string
  variacao: string | null
  preco: number | null
  preco_promocional: number | null
  ativo: boolean | null
  motivo: string | null
  // M-325 (03/12/2026): da conferência (Amazon e ML). `sem_estoque`: o
  // marketplace diz que o anúncio está fora por falta de estoque;
  // `estoque_produto`: o estoque do produto no DaVinci. Célula conferida antes
  // (ou servidor sem os campos): ausentes — o cartão fica como antes.
  sem_estoque?: boolean | null
  estoque_produto?: number | null
  // M-335 (03/12/2026): envio por variação (só valem com `envio_por_variacao`
  // true na célula). `preco_esperado`: o preço projetado da variação (inteiro);
  // `sem_projecao`: por que a variação não é enviada; `variacao_nome`: o nome
  // da variação no marketplace; `kit`: só para o administrador. Ausentes: como antes.
  preco_esperado?: number | string | null
  sem_projecao?: string | null
  variacao_nome?: string | null
  kit?: string | number | null
}
export type CelulaConferida = {
  pricing_account_id: string
  pricing_product_id: string
  preco_tabela: number | null
  situacao: 'conferida' | 'sem_anuncio' | 'erro_conta' | 'nao_suportada'
  motivo: string | null
  conferido_em: string
  anuncios: AnuncioConferido[]
  // O job que gravou a célula (null em linha antiga, sem job, ou conferida
  // sozinha pelo clique no cartão — M-15).
  job_id: string | null
  // M-335: a célula é enviada por variação (cada uma com o seu preço). Só com
  // true os campos novos dos anúncios valem; ausente ou outro valor: como antes.
  envio_por_variacao?: boolean | null
}
// Margem da conferência (M-2, 17/11/2026): no servidor e igual para todos
// (decisão do Eduardo). Uma Geral por departamento (padrão 5%) e um % próprio
// por produto — produto com desconto ganha a margem dele e para de aparecer
// como irregular. As caixas "Geral" e "Por produto" também ficam gravadas.
// `produtos`: pricing_product_id → %, só os do departamento. `pode_editar` =
// administrador (PUT /conferencia/margem e /conferencia/margem/produto/{id}).
export type MargemConferencia = {
  department: string
  margem_pct: number
  geral_ligada: boolean
  por_produto_ligada: boolean
  produtos: Record<string, number>
  pode_editar: boolean
}
export type Divergencia = {
  tabela: number
  fora: AnuncioConferido[]
  conferidoEm: string
  // Anúncios da célula sem preço lido (o balão do (!) avisa).
  naoLidos: number
  anuncios: number
  // A margem usada na linha (a do produto ou a Geral), para o balão.
  margem: number
  // M-335 (só na célula com envio_por_variacao true; ausentes = como antes):
  // `referencias`: com quem cada item de `fora` foi comparado (mesma ordem);
  // `verde`: nenhum fora e alguma variação projetada à venda com preço lido —
  // aí `fora` vem vazio (sem "(!)" e sem cartão).
  referencias?: ReferenciaAnuncio[]
  verde?: VerdeProjetado
}
// M-335: com quem o anúncio é comparado. 'projetado' = o preco_esperado dele;
// 'celula' = o preço da célula (como antes). `sem_projecao`: o porquê de a
// variação não ser enviada (o texto do servidor ou "Sem preço projetado").
export type ReferenciaAnuncio = {
  tipo: 'celula' | 'projetado'
  projetado: number | null
  sem_projecao: string | null
}
// M-335: o "(1) 1175" verde. `precos` = quantos preco_esperado diferentes;
// `valor` = o preço no anúncio da primeira, arredondado; `outros` = quantos
// outros preços (o " +1"); `linhas` = o balão, uma por variação.
export type VerdeProjetado = {
  precos: number
  valor: number
  outros: number
  linhas: string[]
}
// O que o cartão lê da célula do /grid (a página tem o tipo completo).
export type CatalogoAnuncioCartao = {
  external_id: string
  status: string | null
  bloqueio?: string | null
  // M-330 (03/12/2026): do /grid. `estoque_produto`: o estoque do produto (a
  // cor) do anúncio no DaVinci; `outro_ativo`: há outro anúncio ativo do mesmo
  // produto na célula. Servidor sem os campos: ausentes — o cartão fica como antes.
  estoque_produto?: number | null
  outro_ativo?: boolean | null
}
export type CatalogoCelulaCartao = {
  anuncios: CatalogoAnuncioCartao[]
  bloqueio: string | null
  texto: string | null
}
// M-586 (07/12/2026): do /grid, só na célula de linha Salvado × conta de Kit
// com a caixinha Salvado marcada (com integração), com preço ou sem. `anuncios`
// = os vínculos VIVOS que casam com a linha; [] = sem anúncio nesta conta.
// `status`: o gravado (hoje só o ML; null = não lido); `estoque_produto`: só no
// ML 'paused' (como o M-329). Ausente: a tela não acende nada por ele.
export type SalvadoAnuncioCartao = {
  external_id: string
  variation_id?: string | null
  status: string | null
  estoque_produto?: number | null
}
export type SalvadoCelulaCartao = {
  anuncios: SalvadoAnuncioCartao[]
}
export type CelulaCartao = {
  pricing_account_id: string
  pricing_product_id: string
  price: string | number | null
  source: string
  cell_status: string
  catalogo?: CatalogoCelulaCartao | null
  salvado?: SalvadoCelulaCartao | null
}
// A conta que diz se há integração: na coluna de catálogo, a BASE (a filha
// nunca tem integration_id). M-586: `exige_anuncio_salvado` = a caixinha
// Salvado da aba Contas (na coluna de catálogo, a da base); ausente = desmarcada.
export type ContaCartao = {
  id: string
  integration_id: string | null
  canal?: string
  conta_base_id?: string | null
  exige_anuncio_salvado?: boolean | null
}

// ---------- Linha Salvado (M-586, 07/12/2026)
// A Condição de cada código da linha (o `condicao_codigos` do /grid, a do
// Produtos 2). A linha é Salvado quando TODOS os códigos têm a Condição
// Salvado e só ela (sem acento, minúsculas). Código sem condição = Novo; linha
// com algum Novo (ou sem código) segue a regra de antes. A mesma régua do
// servidor (services/pricing/condicao_linha.linha_salvado).
export type CondicaoDoCodigoCartao = { codigo: string; nomes: readonly string[] }
export const CONDICAO_SALVADO = 'salvado'
const semAcento = (t: string) => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '')
export function codigoSalvado(nomes: readonly string[] | null | undefined): boolean {
  const limpos = (nomes ?? []).map((n) => semAcento(String(n)).trim().toLowerCase())
  return limpos.length > 0 && limpos.every((n) => n === CONDICAO_SALVADO)
}
export function linhaSalvado(codigos: readonly CondicaoDoCodigoCartao[] | null | undefined): boolean {
  return !!codigos?.length && codigos.every((c) => codigoSalvado(c.nomes))
}

// Sem linha no banco o servidor manda 5% com as duas caixas ligadas.
export const MARGEM_PADRAO = 5

// O % no texto do cartão: "7,5" (o mesmo fmtPct da página).
export const fmtPct = (v: number) => v.toLocaleString('pt-BR', { maximumFractionDigits: 2 })

// A margem como a tela usa: números de verdade (o NUMERIC pode vir como texto)
// e o padrão do servidor no que faltar. Servidor sem o campo: 5%, as duas
// caixas ligadas e ninguém edita.
export function margemDaResposta(bruta: Partial<MargemConferencia> | null | undefined, dep: string): MargemConferencia {
  const produtos: Record<string, number> = {}
  for (const [id, v] of Object.entries(bruta?.produtos ?? {})) {
    const n = Number(v)
    if (v != null && Number.isFinite(n)) produtos[id] = n
  }
  const pct = Number(bruta?.margem_pct)
  return {
    department: bruta?.department ?? dep,
    margem_pct: bruta?.margem_pct != null && Number.isFinite(pct) ? pct : MARGEM_PADRAO,
    geral_ligada: bruta?.geral_ligada ?? true,
    por_produto_ligada: bruta?.por_produto_ligada ?? true,
    produtos,
    pode_editar: bruta?.pode_editar ?? false,
  }
}

// A margem que vale para a linha: o % próprio do produto (com "Por produto"
// ligado), senão a Geral (com "Geral" ligado), senão nenhuma — a linha não é
// conferida (sem (!) e sem o motivo "fora da margem" no cartão vermelho).
export function margemDaLinha(m: MargemConferencia | null | undefined, pricingProductId: string): number | null {
  if (!m) return null
  if (m.por_produto_ligada) {
    const propria = m.produtos?.[pricingProductId]
    if (propria != null && Number.isFinite(Number(propria))) return Number(propria)
  }
  if (!m.geral_ligada) return null
  const geral = Number(m.margem_pct)
  return Number.isFinite(geral) ? geral : null
}

// Anúncios cuja diferença para o preço da Tabela passa da margem (em %). Na
// margem exata não marca; a folga de 1e-9 evita (!) por arredondamento.
export function anunciosForaDaMargem(
  anuncios: AnuncioConferido[],
  tabela: number,
  margemPct: number,
): AnuncioConferido[] {
  if (!(tabela > 0)) return []
  return anuncios.filter(
    (a) => a.preco != null && (Math.abs(a.preco - tabela) / tabela) * 100 > margemPct + 1e-9,
  )
}

// Célula que a grade mostra com preço que vai para o marketplace (NA/SV/
// desligada ou sem preço não tem o que comparar).
export function celulaComparavel<C extends CelulaCartao>(c: C | null | undefined): C | null {
  if (!c || c.price == null || c.cell_status === 'NA' || c.cell_status === 'SV' || c.source === 'disabled') {
    return null
  }
  return c
}

// ---------- Anúncio à venda (M-31, 24/11/2026)
// Só anúncio À VENDA conta para comparar preço, acender o cartão vermelho e
// mostrar o (!). Não está à venda: o leitor disse que não está ativo
// (rascunho, pausado, em revisão, reprovado, excluído, vínculo morto...), ou
// veio sem preço porque foi encerrado/excluído/moderado. `ativo` vazio (o
// leitor não sabe) conta como à venda.
// Texto do leitor que é anúncio fora de venda (ML encerrado/moderado,
// Shopee/TikTok excluído, TikTok rascunho/reprovado/congelado/desativado,
// vínculo morto "não existe mais"/"bloqueado").
export const PADRAO_ANUNCIO_FORA_DE_VENDA = /pausad|em revis|encerrad|exclu[íi]d|modera|rascunho|reprovad|removid|banid|bloquead|congelad|desativad|n[ãa]o existe mais/i

export function anuncioAVenda(a: AnuncioConferido): boolean {
  if (a.ativo === false) return false
  return !(a.preco == null && a.motivo != null && PADRAO_ANUNCIO_FORA_DE_VENDA.test(a.motivo))
}

// ---------- Anúncio sem estoque (M-325, 03/12/2026)
// Ativo no marketplace, mas fora só porque o produto não tem estoque: o
// leitor disse inativo (ativo false), a conferência marcou sem_estoque e o
// estoque do produto é um número ≤ 0. Os três juntos; campo ausente, null,
// texto ou estoque maior que 0 não é. Não é problema da Tabela: sozinho, não
// acende o "Nenhum anúncio à venda nesta conta".
export function anuncioSemEstoque(a: AnuncioConferido): boolean {
  return a.ativo === false
    && a.sem_estoque === true
    && typeof a.estoque_produto === 'number'
    && Number.isFinite(a.estoque_produto)
    && a.estoque_produto <= 0
}

// A situação do anúncio fora de venda, para o balão do cartão.
export function situacaoForaDeVenda(a: AnuncioConferido): string {
  const variacao = a.variacao ? ` (variação ${a.variacao})` : ''
  const detalhe = anuncioSemEstoque(a)
    ? 'sem estoque'
    : a.motivo && PADRAO_ANUNCIO_FORA_DE_VENDA.test(a.motivo)
    ? a.motivo.replace(/\s*—\s*o envio pula$/, '')
    : 'inativo no marketplace (pausado, em revisão ou fora do ar)'
  return `Anúncio ${a.anuncio}${variacao}: ${detalhe}`
}

// ---------- Envio por variação (M-335, 03/12/2026)
// Na célula com envio_por_variacao true, a variação com preço projetado
// (preco_esperado inteiro > 0) é comparada com ele; as outras (ausente, null,
// 0, texto), com o preço da célula, como antes. Célula sem preço ou que não é
// calculada (source diferente de 'computed'; has_override e cell_status não
// contam): a projetada vira "Sem preço projetado". A tela não calcula preço.
export const SEM_PRECO_PROJETADO = 'Sem preço projetado'

export function envioPorVariacao(conf: Pick<CelulaConferida, 'envio_por_variacao'> | null | undefined): boolean {
  return conf?.envio_por_variacao === true
}

export function precoProjetado(a: AnuncioConferido): number | null {
  const p = a.preco_esperado
  return typeof p === 'number' && Number.isInteger(p) && p > 0 ? p : null
}

export function referenciaDoAnuncio(
  a: AnuncioConferido,
  celula: Pick<CelulaCartao, 'price' | 'source'> | null | undefined,
): ReferenciaAnuncio {
  const projetado = precoProjetado(a)
  if (projetado != null) {
    if (celula && celula.price != null && celula.source === 'computed') return { tipo: 'projetado', projetado, sem_projecao: null }
    return { tipo: 'celula', projetado: null, sem_projecao: SEM_PRECO_PROJETADO }
  }
  const sem = typeof a.sem_projecao === 'string' ? a.sem_projecao.trim() : ''
  return { tipo: 'celula', projetado: null, sem_projecao: sem || null }
}

// O nome da variação: o do marketplace; vazio, "variação X" ou "anúncio Y".
export function nomeDaVariacao(a: AnuncioConferido): string {
  const nome = typeof a.variacao_nome === 'string' ? a.variacao_nome.trim() : ''
  if (nome) return nome
  return a.variacao ? `variação ${a.variacao}` : `anúncio ${a.anuncio}`
}

// O "(1) 1175" verde, das projetadas à venda com preço lido (todas na margem).
function verdeDasProjetadas(lista: { a: AnuncioConferido; projetado: number }[]): VerdeProjetado {
  const precosLidos = new Set(lista.map((x) => Math.round(x.a.preco!)))
  return {
    precos: new Set(lista.map((x) => x.projetado)).size,
    valor: Math.round(lista[0].a.preco!),
    outros: precosLidos.size - 1,
    linhas: lista.map((x) => `${nomeDaVariacao(x.a)}: anúncio ${Math.round(x.a.preco!)} × projetado ${x.projetado}`),
  }
}

// A pergunta do envio (M-335): uma linha por item de `anuncios` da célula —
// primeiro os do preço da célula (o número dela), depois os projetados
// (" — projetado" e o preco_esperado) e por fim os que não são enviados
// ("—"); cada grupo em A–Z. `kit` só para o administrador. null = a célula
// não é enviada por variação, ou não tem projetada nem sem_projecao (a
// pergunta de antes).
export type LinhaPerguntaVariacao = { nome: string; dica: string; preco: string }
export type PerguntaVariacoes = { linhas: LinhaPerguntaVariacao[]; variacoes: number; anuncios: number }

function textoKit(kit: string | number | null | undefined): string {
  if (kit == null) return ''
  const t = String(kit).trim()
  if (!t) return ''
  return /^kit\b/i.test(t) ? ` (${t})` : ` (kit ${t})`
}

export function variacoesDaPergunta(
  conf: CelulaConferida | null | undefined,
  celula: Pick<CelulaCartao, 'price' | 'source'> | null | undefined,
  precoCelula: string,
  admin: boolean,
): PerguntaVariacoes | null {
  if (!conf || !envioPorVariacao(conf) || !conf.anuncios?.length) return null
  const refs = conf.anuncios.map((a) => referenciaDoAnuncio(a, celula))
  if (!refs.some((r) => r.tipo === 'projetado' || r.sem_projecao)) return null
  const linhas = conf.anuncios.map((a, i) => {
    const r = refs[i]
    const grupo = r.tipo === 'projetado' ? 1 : r.sem_projecao ? 2 : 0
    const base = nomeDaVariacao(a)
    const nome = `${base}${admin ? textoKit(a.kit) : ''}${grupo === 1 ? ' — projetado' : ''}`
    const extra = r.sem_projecao || a.motivo || ''
    return {
      grupo,
      base,
      nome,
      dica: `${nome} · anúncio ${a.anuncio}${extra ? ` · ${extra}` : ''}`,
      preco: grupo === 0 ? precoCelula : grupo === 1 ? String(r.projetado) : '—',
    }
  })
  linhas.sort((x, y) => x.grupo - y.grupo || x.base.localeCompare(y.base, 'pt-BR', { sensitivity: 'base' }))
  return {
    linhas: linhas.map(({ nome, dica, preco }) => ({ nome, dica, preco })),
    variacoes: conf.anuncios.length,
    anuncios: new Set(conf.anuncios.map((a) => a.anuncio)).size,
  }
}

// Compara com o preço ATUAL da célula (o da Tabela agora), não com o da hora
// da conferência, e com a margem da linha. Calculado uma vez para a grade
// inteira (a célula só consulta o mapa). Chave: `produto::conta`. Só os
// anúncios à venda (M-31). M-335: na célula enviada por variação, cada
// anúncio com a sua régua (referenciaDoAnuncio) e o verde.
export function divergenciasDaConferencia(
  celulas: readonly CelulaConferida[],
  mg: MargemConferencia | null | undefined,
  celulaDe: (prodId: string, accId: string) => CelulaCartao | null | undefined,
): Map<string, Divergencia> {
  const m = new Map<string, Divergencia>()
  if (!mg) return m
  for (const conf of celulas) {
    if (conf.situacao !== 'conferida') continue
    const margemLinha = margemDaLinha(mg, conf.pricing_product_id)
    if (margemLinha == null) continue
    const c = celulaComparavel(celulaDe(conf.pricing_product_id, conf.pricing_account_id))
    if (!c) continue
    const tabela = Number(c.price)
    const aVenda = conf.anuncios.filter(anuncioAVenda)
    if (envioPorVariacao(conf)) {
      const d = divergenciaPorVariacao(aVenda, c, tabela, margemLinha)
      if (d) {
        m.set(`${conf.pricing_product_id}::${conf.pricing_account_id}`, {
          tabela,
          ...d,
          conferidoEm: conf.conferido_em,
          naoLidos: aVenda.filter((a) => a.preco == null).length,
          anuncios: aVenda.length,
          margem: margemLinha,
        })
      }
      continue
    }
    const fora = anunciosForaDaMargem(aVenda, tabela, margemLinha)
    if (fora.length) {
      m.set(`${conf.pricing_product_id}::${conf.pricing_account_id}`, {
        tabela,
        fora,
        conferidoEm: conf.conferido_em,
        naoLidos: aVenda.filter((a) => a.preco == null).length,
        anuncios: aVenda.length,
        margem: margemLinha,
      })
    }
  }
  return m
}

// M-335: a célula enviada por variação. Os à venda fora da margem (cada um
// com a sua régua) → o "(!)" e o cartão; nenhum fora e alguma projetada à
// venda com preço lido → o verde (`fora` vazio). Senão, nada.
function divergenciaPorVariacao(
  aVenda: AnuncioConferido[],
  celula: Pick<CelulaCartao, 'price' | 'source'>,
  tabela: number,
  margemPct: number,
): Pick<Divergencia, 'fora' | 'referencias' | 'verde'> | null {
  const fora: AnuncioConferido[] = []
  const referencias: ReferenciaAnuncio[] = []
  const projetadas: { a: AnuncioConferido; projetado: number }[] = []
  for (const a of aVenda) {
    const r = referenciaDoAnuncio(a, celula)
    const regua = r.tipo === 'projetado' ? r.projetado! : tabela
    if (anunciosForaDaMargem([a], regua, margemPct).length) {
      fora.push(a)
      referencias.push(r)
    } else if (r.tipo === 'projetado' && a.preco != null) {
      projetadas.push({ a, projetado: r.projetado! })
    }
  }
  if (fora.length) return { fora, referencias }
  if (projetadas.length) return { fora: [], verde: verdeDasProjetadas(projetadas) }
  return null
}

// "Sem anúncio": o servidor grava um texto (situacao 'sem_anuncio' da
// conferência e `texto` do bloqueio do catálogo no /grid) — MOTIVO_SEM_INTEGRACAO
// e MOTIVO_SEM_VINCULO (services/pricing/conferencia.py) e os do catálogo
// (TEXTO_BLOQUEIO e o da conta de kit sem integração, services/pricing/
// anuncios.py). Outro texto é anúncio que o envio pula ('fora_do_envio':
// pausado, em revisão, sincronizado, só catálogo...).
export type TipoSemAnuncio = 'sem_integracao' | 'sem_anuncio' | 'catalogo_nao_lido' | 'fora_do_envio'
export const MOTIVO_SEM_INTEGRACAO = 'conta sem integração'
export const MOTIVO_SEM_VINCULO = 'sem anúncio vinculado'
export const PREFIXOS_SEM_INTEGRACAO = ['Conta de kit sem integração']
export const PREFIXOS_SEM_VINCULO = ['Sem anúncio de catálogo vinculado']
export const PREFIXOS_CATALOGO_NAO_LIDO = ['Marca de catálogo ainda não lida']

export function tipoSemAnuncio(motivo: string | null): TipoSemAnuncio {
  const m = motivo ?? ''
  if (m === MOTIVO_SEM_INTEGRACAO || PREFIXOS_SEM_INTEGRACAO.some((p) => m.startsWith(p))) return 'sem_integracao'
  if (!m || m === MOTIVO_SEM_VINCULO || PREFIXOS_SEM_VINCULO.some((p) => m.startsWith(p))) return 'sem_anuncio'
  if (PREFIXOS_CATALOGO_NAO_LIDO.some((p) => m.startsWith(p))) return 'catalogo_nao_lido'
  return 'fora_do_envio'
}

// Motivo curto por anúncio (campo `bloqueio` de cada anúncio do /grid).
export const MOTIVO_ANUNCIO: Record<string, string> = {
  mesmo_anuncio: 'outra linha também manda preço',
  sincronizado: 'sincronizado',
  pausado: 'pausado',
  em_revisao: 'em revisão',
  encerrado: 'encerrado',
  so_catalogo: 'vai pela coluna Catálogo',
}

// ---------- Cartão vermelho (M-3, 17/11/2026)
// Retângulo vermelho pequeno, preso à direita da célula (M-198; o aviãozinho
// saiu na M-197), quando a célula tem algum destes problemas (o balão lista
// os motivos):
//   a) a conta não tem integração no DaVinci (na coluna de catálogo, a conta
//      de kit dela) — token vencido não conta;
//   b) não há anúncio vinculado (não repete quando já é o a);
//   c) há anúncio de catálogo vinculado inativo (pausado, em revisão,
//      encerrado) — basta um, e o balão diz qual (M-330: menos o pausado com
//      o produto em estoque ≤ 0 e o que tem outro ativo do mesmo produto —
//      anuncioCatalogoPulado); na conferência (M-31),
//      só quando NENHUM anúncio da célula está à venda ("Nenhum anúncio à
//      venda nesta conta", com a situação de cada um embaixo) — com algum à
//      venda, os outros não acendem nada; o anúncio só sem estoque (M-325)
//      não acende sozinho e vai para o fim do balão;
//   d) o último envio de preço deu erro;
//   e) o preço do anúncio está fora da margem (a do produto ou a Geral).
// Vem do /grid (integração, cell_status, bloqueio do catálogo) e da última
// conferência (anúncios lidos ao vivo; "sem anúncio vinculado" na coluna de
// kit). Bloqueio do catálogo que é regra do envio (sincronizado, mesmo
// anúncio, sem tipo, sem preço de catálogo, só catálogo, marca ainda não
// lida) não é defeito: sem cartão.
export type EntradaCartao = {
  // A conta que diz se há integração: na coluna de catálogo, a BASE (a
  // filha nunca tem integration_id). M-586: e a caixinha Salvado.
  conta: { integration_id: string | null; exige_anuncio_salvado?: boolean | null } | null | undefined
  celula: Pick<CelulaCartao, 'cell_status' | 'catalogo' | 'salvado'> | null | undefined
  conferida: CelulaConferida | null | undefined
  divergencia: Divergencia | null | undefined
  // M-586: a linha é Salvado (`linhaSalvado`). Ausente = Novo (a regra de antes).
  linhaSalvado?: boolean
}
export const CARTAO_SEM_INTEGRACAO = 'Conta sem integração no DaVinci'
export const CARTAO_SEM_ANUNCIO = 'Sem anúncio vinculado nesta conta'
// M-586: linha Salvado sem anúncio numa conta com a caixinha Salvado marcada.
export const CARTAO_SALVADO_SEM_ANUNCIO = 'Salvado sem anúncio nesta conta'
export const CARTAO_ERRO_ENVIO = 'O último envio de preço deu erro'
// M-31: a célula tem anúncio vinculado, mas nenhum à venda.
export const CARTAO_NENHUM_A_VENDA = 'Nenhum anúncio à venda nesta conta'
// Anúncios inativos listados no balão; o resto vira "e mais N".
export const CARTAO_INATIVOS_NO_BALAO = 3
export const BLOQUEIOS_ANUNCIO_INATIVO = new Set(['pausado', 'em_revisao', 'encerrado'])
// Status gravado do anúncio de catálogo → bloqueio (o _MOTIVO_POR_STATUS de
// services/pricing/anuncios.py; 'inactive' é anúncio parado pelo ML).
export const BLOQUEIO_POR_STATUS: Record<string, string> = {
  paused: 'pausado',
  inactive: 'pausado',
  under_review: 'em_revisao',
  closed: 'encerrado',
}

// M-330 (03/12/2026): anúncio de catálogo inativo que NÃO acende o motivo c:
//   a) pausado (bloqueio 'pausado' e status 'paused', não 'inactive') com o
//      estoque do produto um número ≤ 0 — está parado só por falta de estoque;
//   b) pausado, em revisão ou encerrado com outro anúncio ativo do mesmo
//      produto na célula (outro_ativo true), com qualquer estoque.
// Vale o bloqueio que veio no anúncio (não o tirado do status). Campo
// ausente, null, texto, false ou estoque maior que 0: como antes.
export function anuncioCatalogoPulado(an: CatalogoAnuncioCartao): boolean {
  const bloqueio = an.bloqueio
  if (!bloqueio || !BLOQUEIOS_ANUNCIO_INATIVO.has(bloqueio)) return false
  if (an.outro_ativo === true) return true
  return bloqueio === 'pausado'
    && (an.status ?? '').toLowerCase() === 'paused'
    && typeof an.estoque_produto === 'number'
    && Number.isFinite(an.estoque_produto)
    && an.estoque_produto <= 0
}
// Texto da conferência que é anúncio inativo (e não regra do envio): ML
// encerrado/moderado, Shopee/TikTok excluído, catálogo pausado/em revisão.
export const PADRAO_ANUNCIO_INATIVO = /pausad|em revis|encerrad|exclu[íi]d|modera/i

// M-586: os anúncios do bloco `salvado` do /grid no formato da conferência,
// para a mesma regra do "Nenhum anúncio à venda" (c). Status gravado 'active'
// = à venda; paused/under_review/closed/inactive = fora (o motivo é o texto do
// balão); sem status (Shopee, TikTok... não gravam) = não se sabe, conta como à
// venda. ML 'paused' com o estoque do produto ≤ 0 = só sem estoque (M-324/
// M-329: sozinho, não acende).
const MOTIVO_POR_STATUS_SALVADO = new Map<string, string | null>([
  ['paused', 'pausado'],
  ['under_review', 'em revisão'],
  ['closed', 'encerrado'],
  ['inactive', null],
])
export function anunciosDoSalvado(bloco: SalvadoCelulaCartao | null | undefined): AnuncioConferido[] {
  return (bloco?.anuncios ?? []).map((a) => {
    const status = (a.status ?? '').trim().toLowerCase()
    const fora = MOTIVO_POR_STATUS_SALVADO.has(status)
    return {
      anuncio: a.external_id,
      variacao: a.variation_id ?? null,
      preco: null,
      preco_promocional: null,
      ativo: status === 'active' ? true : fora ? false : null,
      motivo: fora ? MOTIVO_POR_STATUS_SALVADO.get(status) ?? null : null,
      sem_estoque: status === 'paused' ? true : null,
      estoque_produto: a.estoque_produto ?? null,
    }
  })
}

export function motivosDoCartao(e: EntradaCartao): string[] {
  const motivos: string[] = []
  const somar = (m: string) => {
    if (!motivos.includes(m)) motivos.push(m)
  }
  const cat = e.celula?.catalogo ?? null
  const conf = e.conferida ?? null
  // M-586: na linha Salvado, a caixinha Salvado da conta decide. Marcada
  // (`exige`): precisa de anúncio mesmo sem preço — o bloco `salvado` do /grid
  // diz quando a conferência não leu a célula. Desmarcada (`dispensa`): não
  // acende "sem integração" nem "sem anúncio" (nem o de catálogo); havendo
  // anúncio, os outros motivos (c, d, e) continuam. Linha Novo: como antes.
  const salvado = e.linhaSalvado === true
  const exige = salvado && e.conta?.exige_anuncio_salvado === true
  const dispensa = salvado && !exige
  const blocoSalvado = exige && !cat && !conf ? e.celula?.salvado ?? null : null

  // a) Conta sem integração (inclusive a coluna de catálogo de uma conta de
  // kit sem integração).
  const semIntegracao = (!!e.conta && e.conta.integration_id == null)
    || (cat?.bloqueio === 'sem_anuncio' && tipoSemAnuncio(cat.texto) === 'sem_integracao')
  if (semIntegracao && !dispensa) somar(CARTAO_SEM_INTEGRACAO)

  // b) Sem anúncio vinculado. Célula com `catalogo` (coluna de catálogo, ou
  // de kit que só tem anúncio de catálogo): quem diz é o /grid. Coluna de kit:
  // a conferência, ou o envio que gravou no_link (M-586: ou, na linha Salvado
  // de conta marcada sem conferência, o bloco `salvado` vazio).
  if (!semIntegracao && !dispensa) {
    const semVinculo = e.celula?.cell_status === 'no_link' || (cat
      ? cat.bloqueio === 'sem_anuncio' && tipoSemAnuncio(cat.texto) === 'sem_anuncio'
      : conf?.situacao === 'sem_anuncio' && tipoSemAnuncio(conf.motivo) === 'sem_anuncio')
      || (blocoSalvado != null && !blocoSalvado.anuncios.length)
    if (semVinculo) somar(exige ? CARTAO_SALVADO_SEM_ANUNCIO : CARTAO_SEM_ANUNCIO)
  }

  // c) Anúncio vinculado inativo.
  const inativos: string[] = []
  // M-330: anúncios que não acendem (anuncioCatalogoPulado); com algum, a
  // reserva sem número (bloqueio da célula) também não vale.
  let pulados = 0
  for (const an of cat?.anuncios ?? []) {
    // 'so_catalogo': o anúncio é da coluna Catálogo, não desta.
    if (an.bloqueio === 'so_catalogo') continue
    if (anuncioCatalogoPulado(an)) {
      pulados++
      continue
    }
    const bloqueio = an.bloqueio && BLOQUEIOS_ANUNCIO_INATIVO.has(an.bloqueio)
      ? an.bloqueio
      : BLOQUEIO_POR_STATUS[(an.status ?? '').toLowerCase()]
    if (bloqueio) inativos.push(`Anúncio de catálogo ${an.external_id} ${MOTIVO_ANUNCIO[bloqueio] ?? bloqueio}`)
  }
  if (!inativos.length && !pulados && cat?.bloqueio && BLOQUEIOS_ANUNCIO_INATIVO.has(cat.bloqueio)) {
    inativos.push(`Anúncio de catálogo ${MOTIVO_ANUNCIO[cat.bloqueio] ?? cat.bloqueio}`)
  }
  // "Fora do envio" da conferência: só pausado/em revisão/encerrado é motivo
  // (sincronizado, mesmo anúncio, só catálogo... são regra do envio).
  if (!cat && conf?.situacao === 'sem_anuncio' && tipoSemAnuncio(conf.motivo) === 'fora_do_envio'
    && PADRAO_ANUNCIO_INATIVO.test(conf.motivo ?? '')) {
    inativos.push(conf.motivo!)
  }
  for (const m of inativos.slice(0, CARTAO_INATIVOS_NO_BALAO)) somar(m)
  if (inativos.length > CARTAO_INATIVOS_NO_BALAO) {
    somar(`… e mais ${inativos.length - CARTAO_INATIVOS_NO_BALAO} anúncio(s) inativo(s)`)
  }
  // O que a conferência leu ao vivo (M-31): com algum anúncio à venda, os
  // outros (rascunho, pausado, excluído...) não acendem nada — o cartão e o
  // (!) dependem só dos à venda. Sem nenhum à venda: um motivo só, e embaixo
  // cada anúncio com a situação dele.
  // M-325: o anúncio só sem estoque (anuncioSemEstoque) não acende sozinho —
  // todos assim, sem cartão. Aceso por outro, entra no balão depois dos
  // outros, com "sem estoque".
  // M-586: sem conferência, na linha Salvado de conta marcada, os anúncios
  // vivos do bloco `salvado` com o status gravado (anunciosDoSalvado).
  const lidos = conf?.anuncios ?? anunciosDoSalvado(blocoSalvado)
  if (lidos.length && !lidos.some(anuncioAVenda) && !lidos.every(anuncioSemEstoque)) {
    somar(CARTAO_NENHUM_A_VENDA)
    const ordem = [
      ...lidos.filter((a) => !anuncioSemEstoque(a)),
      ...lidos.filter(anuncioSemEstoque),
    ]
    for (const a of ordem.slice(0, CARTAO_INATIVOS_NO_BALAO)) somar(situacaoForaDeVenda(a))
    if (lidos.length > CARTAO_INATIVOS_NO_BALAO) {
      somar(`… e mais ${lidos.length - CARTAO_INATIVOS_NO_BALAO} anúncio(s) fora de venda`)
    }
  }

  // d) O último envio deu erro (o texto do erro não fica guardado). Desde
  // 23/11/2026 a conferência tira o erro vencido quando lê o preço IGUAL ao da
  // Tabela em todos os anúncios (`tirarErroDeEnvioDaGrade` na página;
  // `erro_de_envio` em `cartoesPorConta`; dentro da margem não basta —
  // revisão de 23/11).
  if (e.celula?.cell_status === 'error') somar(CARTAO_ERRO_ENVIO)

  // e) Fora da margem da linha. M-335: a variação projetada é comparada com o
  // preço projetado ("× projetado 1092"); com sem_projecao, o porquê no fim. O
  // verde (`fora` vazio) não acende.
  const d = e.divergencia
  if (d && d.fora.length) {
    const a = d.fora[0]
    const r = d.referencias?.[0]
    const regua = r?.tipo === 'projetado' ? r.projetado! : d.tabela
    const dif = ((a.preco! - regua) / regua) * 100
    const mais = d.fora.length > 1 ? ` (e mais ${d.fora.length - 1})` : ''
    const nomeRegua = r?.tipo === 'projetado' ? `projetado ${regua}` : `Tabela ${Math.round(d.tabela)}`
    const porque = r?.sem_projecao ? ` (${r.sem_projecao})` : ''
    somar(
      `Preço do anúncio fora da margem de ${fmtPct(d.margem)}%: anúncio ${Math.round(a.preco!)} × ${nomeRegua}`
      + ` (${dif > 0 ? '+' : ''}${dif.toFixed(1).replace('.', ',')}%)${mais}${porque}`,
    )
  }
  return motivos
}

// Os motivos de cada célula da grade (produto::conta), já juntos para o
// balão. Uma passada na grade inteira; vale também para célula sem preço
// (conta sem integração: cartão em todas). `contaParametros`: na coluna de
// catálogo, a conta de kit dela (quem tem a integração).
// M-586: `produtos` com o `condicao_codigos` (a linha Salvado) e
// `contaParametros` com a caixinha Salvado (na coluna de catálogo, a da base).
export type ProdutoCartao = { id: string; condicao_codigos?: readonly CondicaoDoCodigoCartao[] | null }
export function cartoesDaGrade(args: {
  contas: readonly ContaCartao[]
  produtos: readonly ProdutoCartao[]
  contaParametros: (acc: ContaCartao) => { integration_id: string | null; exige_anuncio_salvado?: boolean | null } | null | undefined
  celulaDe: (chave: string) => CelulaCartao | null | undefined
  conferidaDe: (chave: string) => CelulaConferida | null | undefined
  divergenciaDe: (chave: string) => Divergencia | null | undefined
}): Map<string, string> {
  const m = new Map<string, string>()
  const salvado = new Map(args.produtos.map((p) => [p.id, linhaSalvado(p.condicao_codigos)]))
  for (const acc of args.contas) {
    const conta = args.contaParametros(acc)
    for (const prod of args.produtos) {
      const chave = `${prod.id}::${acc.id}`
      const motivos = motivosDoCartao({
        conta,
        celula: args.celulaDe(chave),
        conferida: args.conferidaDe(chave),
        divergencia: args.divergenciaDe(chave),
        linhaSalvado: salvado.get(prod.id) === true,
      })
      if (motivos.length) m.set(chave, motivos.join('\n'))
    }
  }
  return m
}

// ---------- Pendências do Faturamento (M-22, 24/11/2026)
// Uma categoria inteira (Celular, Eletro ou Mala), como a grade a monta: o
// /grid e a conferência do MESMO departamento. A conta → quantos cartões
// vermelhos ela tem, com as mesmas funções da grade:
// - a coluna de catálogo usa a conta de kit dela (contaParametros da página);
// - a célula com "sem anúncio vinculado" vencido sai como na grade aberta
//   (`aplicarSemVinculo`: o servidor manda as que continuam marcadas), e o
//   "último envio deu erro" vencido também (`aplicarErroDeEnvio`, 23/11/2026);
// - a margem é a da resposta da conferência (margemDaResposta).
export type GradeCartao = {
  accounts: readonly ContaCartao[]
  // M-586: com o `condicao_codigos` de cada linha (a linha Salvado).
  products: readonly ProdutoCartao[]
  cells: readonly CelulaCartao[]
}
export type ConferenciaCartao = {
  celulas?: readonly CelulaConferida[] | null
  margem?: Partial<MargemConferencia> | null
  sem_vinculo?: readonly { pricing_account_id: string; pricing_product_id: string }[] | null
  // 23/11/2026: as células com "o último envio de preço deu erro" gravado agora.
  erro_de_envio?: readonly { pricing_account_id: string; pricing_product_id: string }[] | null
}

export function cartoesPorConta(
  grade: GradeCartao,
  conferencia: ConferenciaCartao | null | undefined,
  departamento: string,
): Map<string, number> {
  const ainda = conferencia?.sem_vinculo
    ? new Set(conferencia.sem_vinculo.map((c) => `${c.pricing_product_id}::${c.pricing_account_id}`))
    : null
  const aindaErro = conferencia?.erro_de_envio
    ? new Set(conferencia.erro_de_envio.map((c) => `${c.pricing_product_id}::${c.pricing_account_id}`))
    : null
  const celulas = new Map<string, CelulaCartao>()
  for (const c of grade.cells) {
    const chave = `${c.pricing_product_id}::${c.pricing_account_id}`
    const vencida = (ainda && c.cell_status === 'no_link' && !ainda.has(chave))
      || (aindaErro && c.cell_status === 'error' && !aindaErro.has(chave))
    celulas.set(chave, vencida ? { ...c, cell_status: 'auto' } : c)
  }
  const conferidas = new Map<string, CelulaConferida>()
  for (const c of conferencia?.celulas ?? []) conferidas.set(`${c.pricing_product_id}::${c.pricing_account_id}`, c)
  const divergencias = conferencia
    ? divergenciasDaConferencia(
      conferencia.celulas ?? [],
      margemDaResposta(conferencia.margem, departamento),
      (p, a) => celulas.get(`${p}::${a}`),
    )
    : new Map<string, Divergencia>()
  const porId = new Map(grade.accounts.map((a) => [a.id, a]))
  const cartoes = cartoesDaGrade({
    contas: grade.accounts,
    produtos: grade.products,
    contaParametros: (acc) => (acc.canal === 'catalogo' && acc.conta_base_id ? porId.get(acc.conta_base_id) ?? acc : acc),
    celulaDe: (k) => celulas.get(k),
    conferidaDe: (k) => conferidas.get(k),
    divergenciaDe: (k) => divergencias.get(k),
  })
  const porConta = new Map<string, number>()
  for (const acc of grade.accounts) porConta.set(acc.id, 0)
  for (const chave of cartoes.keys()) {
    const conta = chave.slice(chave.indexOf('::') + 2)
    porConta.set(conta, (porConta.get(conta) ?? 0) + 1)
  }
  return porConta
}
