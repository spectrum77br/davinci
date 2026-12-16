<script lang="ts">
// A CAIXA POR ORIGEM (M-860, Harry 13/12/2026, Prévia 152) — a coluna da esquerda da Caixa no
// computador. O dono (13/12): "O filtro de conta arquivada é apenas para a conta."; "Deve ficar
// antes de conversas arquivadas... você arrasta a informação, não fica com seta. Igual na tabela de
// vendas."; "Cada usuario tem o seu próprio layout."; "Se tiver o asterisco, mostre com o asterisco."
//
// Quatro BLOCOS, na ordem do Layout de cada pessoa (Ordem original: Contas, Redes sociais, Sites,
// WhatsApp), cada um podendo ser escondido no Layout:
//   - CONTAS = Cadastros › Contas (`resumo.contas`, M-855): o nome da conta (account_name) e o símbolo
//     da plataforma do cadastro, na ordem das plataformas (A–Z pelo Nome do cadastro, sem a ordem de
//     antes) e as contas A–Z. Sem o título da plataforma (M-879, 14/12/2026: "Preciso que tire nas contas
//     o nome da plataforma, pois ela já é exibida na frente da conta por um símbolo"). A conversa chega à conta pela loja
//     (`lojas[].store_info_id`, a ligação que a S faz: a integração ou plataforma + nome); a conta sem
//     conversa fica sem número. Os filtros Plataforma, Conta e Equipe e o botão Arquivadas (desligado:
//     só ativas; ligado: SÓ arquivadas) valem só aqui. No fim do bloco, "Sem conta": toda loja que
//     não chegou a uma conta nem às listas abaixo — nenhuma conversa some.
//   - REDES SOCIAIS (`resumo.redes`): uma linha por rede de cada marca com a flag Atendimento da
//     Marcas x redes sociais — o símbolo da rede e a marca; sem canal ligado, cinza.
//   - SITES (`resumo.sites`; M-873, 14/12/2026): uma linha por SITE (a marca com a flag Atendimento da
//     Marcas x sites), A–Z, com a setinha: "Coloque o site e os e-mails todos embaixo dele, com uma
//     setinha para expandir e recolher." Fechada no começo; aberta, os e-mails da coluna E-mail da marca
//     (o Login nunca entra), A–Z, cada um com o clique e o cinza (caixa que o Atendimento não lê) de
//     antes. O número do site = a soma dos números dos e-mails dele; todos cinza, o site cinza. As caixas
//     de e-mail do site (SAC · Admin · Laudo) ficam na seta do e-mail da caixa SAC dele. "deve aparecer
//     somente os que estão com flag atendimento ticado": o site só de e-mail sem marca marcada (Makisa)
//     não tem linha.
//   - WHATSAPP (`resumo.whatsapp`): os 36 do Zap, A–Z pelo nome (sem nome: "—" no fim, dica com o
//     final), o símbolo do Zap (o logo da marca no número de marca); sem Meta, cinza.
// Redes, Sites, WhatsApp e "Sem conta" não somem por Arquivadas, Plataforma, Conta ou Equipe — só
// pelo Layout. O número vermelho é o de hoje (o do Duoke); o clique filtra a lista como hoje. O botão
// Plataforma filtra também as CONVERSAS (M-879, `filtroDasConversas`): é o que o "Todas" mostra.
// Debaixo da conta (M-859, a seta): uma linha por pasta MARCADA no E-mail, com o nome exato (com o
// asterisco), na ordem da API (A–Z do Tuta), o número cinza dos e-mails da pasta na conta e 0 quando
// não tem; a conta sem e-mail em nenhuma pasta marcada fica sem seta. O clique abre os e-mails como
// hoje (AtendimentoLojaGrupoEmails e a lista da conta na Caixa).
// OS VERMELHOS NUMA COLUNA SÓ (M-895, 14/12/2026, Prévia 161: "Alinhe o sinal vermelho das conversas
// para que fique com a mesma simetria na tabela"): com a coluna aberta, toda linha (e o "Todas")
// guarda o lugar da setinha (`pr-7`, a setinha de 6 a 26 px da borda direita) e cada vermelho vai
// centrado numa vaga de largura fixa (`w-7`, o número de 32 a 60 px). Ordem: nome, aviso, bolinha do
// site, número; sem número, a bolinha do site fica na vaga dele; sem vermelho, o aviso.
// A Caixa Humano e o celular seguem na AtendimentoLojas de hoje. Funções puras aqui em cima
// (tests/atendimento-caixa-origens.cjs).
import type { FiltrosLista } from '~/components/AtendimentoLista.vue'
import { PLATAFORMAS_SO_EMAIL } from '~/components/AtendimentoFiltroPlataforma.vue'
import { emailsDoSite, gruposDoSite, numeroDaLoja, numeroDoGrupo, type EmailsDaLoja, type GrupoDaBarra, type SiteDaBarra } from '~/components/AtendimentoLojas.vue'
import { leituraParada, semLeitura, statusCanalCodigo, viaRobo, type Resumo, type ResumoLoja } from '~/components/AtendimentoPlataforma.vue'
import { EM_BRANCO, type OpcaoFiltro } from '~/lib/importacaoFiltros'

// ── O /resumo novo (M-855, contrato_atendimento_1412.md §4) ──
export type ContaDoResumo = { id: string; account_name: string | null; plataforma: string; sales_team: number | null; equipe_nome?: string | null; arquivada: boolean; nao_lidas_duoke?: number }
export type RedeDoResumo = { marca_id: string; marca: string; rede: string; rede_nome: string; simbolo: string | null; rede_social_id: string | null; rede_social_ids?: string[]; ligado: boolean; nao_lidas_duoke?: number }
export type SiteDoResumo = { email: string; marca_id: string; marca: string; caixa: string | null; ligado: boolean; externo_ref: string | null; nao_lidas_duoke?: number }
export type ZapDoResumo = { id: string | null; telefone: string; final: string; nome: string | null; simbolo: string | null; marca_logo_url: string | null; marca_logo_fundo: string | null; ligado: boolean; canal_id: string | null; externo_ref: string | null; nao_lidas_duoke?: number }
export type ResumoPorOrigem = Resumo & {
  lojas: (ResumoLoja & { store_info_id?: string | null })[]
  contas?: ContaDoResumo[]
  nao_lidas_arquivadas?: number
  redes?: RedeDoResumo[]
  sites?: SiteDoResumo[]
  whatsapp?: ZapDoResumo[]
}
// A Caixa por origem só com o /resumo novo (sem `contas`, a Caixa fica na barra de hoje). Com
// `contas` VAZIA também: é o que o servidor manda quando a leitura das origens falha (o Cadastros ›
// Contas nunca está vazio) — a Caixa não muda de cara para todos por causa de um erro.
export function temCaixaPorOrigem(r: Resumo | null | undefined): boolean {
  const contas = (r as ResumoPorOrigem | null | undefined)?.contas
  return Array.isArray(contas) && contas.length > 0
}

// ── O LAYOUT de cada pessoa (guardado no navegador, a chave com o id dela) ──
export type BlocoCaixa = 'contas' | 'redes' | 'sites' | 'whatsapp'
export const BLOCOS_DA_CAIXA: readonly { chave: BlocoCaixa; rotulo: string }[] = [
  { chave: 'contas', rotulo: 'Contas' },
  { chave: 'redes', rotulo: 'Redes sociais' },
  { chave: 'sites', rotulo: 'Sites' },
  { chave: 'whatsapp', rotulo: 'WhatsApp' },
]
// `filtros`: o que está DESMARCADO em cada caixinha (tudo marcado = sem filtro; valor novo entra
// marcado). O "Filtrar" do bloco Contas é o MESMO do botão Plataforma (mudar num muda no outro).
export const FILTRO_PLATAFORMA = 'contas'
export const FILTRO_CONTA = 'conta'
export const FILTRO_EQUIPE = 'equipe'
export type LayoutCaixa = { ocultos: string[]; filtros: Record<string, string[]>; arquivadas: boolean }
export function layoutPadrao(): LayoutCaixa {
  return { ocultos: [], filtros: {}, arquivadas: false }
}
const lista = (v: unknown): string[] => (Array.isArray(v) ? [...new Set(v.filter((x): x is string => typeof x === 'string'))].slice(0, 500) : [])
// O guardado (texto do localStorage), à prova de valor estragado.
export function lerLayout(texto: string | null | undefined): LayoutCaixa {
  try {
    const v = JSON.parse(texto || 'null')
    if (!v || typeof v !== 'object') return layoutPadrao()
    const filtros: Record<string, string[]> = {}
    for (const [k, x] of Object.entries(v.filtros && typeof v.filtros === 'object' ? v.filtros : {})) filtros[k] = lista(x)
    return { ocultos: lista(v.ocultos).filter((c) => BLOCOS_DA_CAIXA.some((b) => b.chave === c)), filtros, arquivadas: v.arquivadas === true }
  } catch {
    return layoutPadrao()
  }
}
export function chaveDoLayout(usuario: string | null | undefined): string {
  return `davinci.atendimento.caixa.layout:${usuario || 'anonimo'}`
}
export function chaveDaOrdem(usuario: string | null | undefined): string {
  return `davinci.atendimento.caixa.blocosOrdem:${usuario || 'anonimo'}`
}
// Os blocos à mostra, na ordem do Layout.
export function blocosVisiveis(ordem: readonly string[], layout: Pick<LayoutCaixa, 'ocultos'>): BlocoCaixa[] {
  return ordem.filter((c): c is BlocoCaixa => BLOCOS_DA_CAIXA.some((b) => b.chave === c) && !layout.ocultos.includes(c))
}

// ── Comparar e ordenar (pt-BR, sem diferenciar maiúscula nem acento) ──
export function nomeComparavel(v: string | null | undefined): string {
  return (v || '').normalize('NFD').replace(/[̀-ͯ]/g, '').trim().toLowerCase().replace(/\s+/g, ' ')
}
export function aZ(a: string | null | undefined, b: string | null | undefined): number {
  return (a || '').localeCompare(b || '', 'pt-BR', { sensitivity: 'base' })
}
export const SEM_EQUIPE = '—'
export const SEM_NOME = '—'
export function equipeDe(c: Pick<ContaDoResumo, 'sales_team'>): string {
  return c.sales_team === null || c.sales_team === undefined || Number.isNaN(Number(c.sales_team)) ? SEM_EQUIPE : String(c.sales_team)
}

// ── As opções das caixinhas (A–Z) ──
export function opcoesDePlataforma(contas: readonly Pick<ContaDoResumo, 'plataforma'>[], nome: (codigo: string) => string): OpcaoFiltro[] {
  const codigos = [...new Set(contas.map((c) => (c.plataforma || '').trim().toLowerCase()).filter(Boolean))]
  return codigos.map((c) => ({ valor: c, rotulo: nome(c) })).sort((a, b) => aZ(a.rotulo, b.rotulo))
}
// "nome repetido = uma opção": o valor é o nome comparável; o rótulo, o primeiro como está escrito.
export function opcoesDeConta(contas: readonly Pick<ContaDoResumo, 'account_name'>[]): OpcaoFiltro[] {
  const porValor = new Map<string, string>()
  for (const c of contas) {
    const valor = nomeComparavel(c.account_name)
    if (!porValor.has(valor)) porValor.set(valor, (c.account_name || '').trim())
  }
  return [...porValor].map(([valor, rotulo]) => ({ valor, rotulo: valor === EM_BRANCO ? '(em branco)' : rotulo })).sort((a, b) => (a.valor === EM_BRANCO ? 1 : b.valor === EM_BRANCO ? -1 : aZ(a.rotulo, b.rotulo)))
}
// M-927 (15/12/2026): o valor é o CÓDIGO da equipe (o que o Layout de cada pessoa já guarda); o rótulo, o Nome de
// Cadastros › Venda › Equipe, como o servidor manda (`equipe_nome`). Código sem nome fica com o próprio código: não se
// junta ao "—" nem some. A–Z com o número pelo valor (Equipe 2 antes de Equipe 10); "—" (sem equipe) no fim.
const azComNumero = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' })
export function opcoesDeEquipe(contas: readonly Pick<ContaDoResumo, 'sales_team' | 'equipe_nome'>[]): OpcaoFiltro[] {
  const nomes = new Map<string, string>()
  for (const c of contas) {
    const valor = equipeDe(c)
    const nome = valor === SEM_EQUIPE ? '—' : (c.equipe_nome || '').trim()
    if (!nomes.get(valor)) nomes.set(valor, nome)
  }
  return [...nomes]
    .map(([valor, nome]) => ({ valor, rotulo: nome || valor }))
    .sort((a, b) => (a.valor === SEM_EQUIPE ? 1 : b.valor === SEM_EQUIPE ? -1 : azComNumero.compare(a.rotulo, b.rotulo) || Number(a.valor) - Number(b.valor)))
}
// O "Filtrar" das Redes sociais: as redes do cadastro de redes (GET /api/redes-sociais-cadastro, as
// ativas: Facebook, Instagram, Shopee Vídeo, TikTok, X (Twitter), YouTube), A–Z, mais as que vierem
// no /resumo e não estiverem nele. Sem o cadastro (quem não vê o cadastro, ou a leitura falhou), só
// as do /resumo.
export type RedeDoCadastro = { codigo: string; nome: string; ativo?: boolean }
export function opcoesDeRede(redes: readonly Pick<RedeDoResumo, 'rede' | 'rede_nome'>[], cadastro: readonly RedeDoCadastro[] = []): OpcaoFiltro[] {
  const m = new Map<string, string>()
  for (const c of cadastro) if (c?.codigo && c.ativo !== false && !m.has(c.codigo)) m.set(c.codigo, c.nome || c.codigo)
  for (const r of redes) if (r.rede && !m.has(r.rede)) m.set(r.rede, r.rede_nome || r.rede)
  return [...m].map(([valor, rotulo]) => ({ valor, rotulo })).sort((a, b) => aZ(a.rotulo, b.rotulo))
}
export function opcoesDeSite(sites: readonly Pick<SiteDoResumo, 'marca'>[]): OpcaoFiltro[] {
  const m = new Map<string, string>()
  for (const s of sites) {
    const v = nomeComparavel(s.marca)
    if (!m.has(v)) m.set(v, s.marca)
  }
  return [...m].map(([valor, rotulo]) => ({ valor, rotulo })).sort((a, b) => aZ(a.rotulo, b.rotulo))
}
export function valorDoZap(z: Pick<ZapDoResumo, 'nome'>): string {
  return (z.nome || '').trim() ? nomeComparavel(z.nome) : SEM_NOME
}
export function opcoesDeZap(zaps: readonly Pick<ZapDoResumo, 'nome'>[]): OpcaoFiltro[] {
  const m = new Map<string, string>()
  for (const z of zaps) {
    const v = valorDoZap(z)
    if (!m.has(v)) m.set(v, v === SEM_NOME ? '—' : (z.nome || '').trim())
  }
  return [...m].map(([valor, rotulo]) => ({ valor, rotulo })).sort((a, b) => (a.valor === SEM_NOME ? 1 : b.valor === SEM_NOME ? -1 : aZ(a.rotulo, b.rotulo)))
}
const fora = (layout: LayoutCaixa, filtro: string, valor: string) => (layout.filtros[filtro] || []).includes(valor)
// A conta passa pelos filtros do bloco Contas: Arquivadas (ligado = SÓ arquivadas), Plataforma, Conta, Equipe.
export function contaPassa(c: ContaDoResumo, layout: LayoutCaixa): boolean {
  if (layout.arquivadas ? !c.arquivada : c.arquivada) return false
  if (fora(layout, FILTRO_PLATAFORMA, (c.plataforma || '').trim().toLowerCase())) return false
  if (fora(layout, FILTRO_CONTA, nomeComparavel(c.account_name))) return false
  return !fora(layout, FILTRO_EQUIPE, equipeDe(c))
}
export function redePassa(r: RedeDoResumo, layout: LayoutCaixa): boolean {
  return !fora(layout, 'redes', r.rede)
}
export function sitePassa(s: Pick<SiteDoResumo, 'marca'>, layout: LayoutCaixa): boolean {
  return !fora(layout, 'sites', nomeComparavel(s.marca))
}
export function zapPassa(z: ZapDoResumo, layout: LayoutCaixa): boolean {
  return !fora(layout, 'whatsapp', valorDoZap(z))
}
// Algum filtro ligado num grupo de caixinhas (o botão fica cheio na cor do tema).
export function filtroLigado(layout: LayoutCaixa, filtro: string, opcoes: readonly OpcaoFiltro[]): boolean {
  const off = new Set(layout.filtros[filtro] || [])
  return opcoes.some((o) => off.has(o.valor))
}

// ── O Plataforma filtra também as CONVERSAS (M-879, 14/12/2026) ──
// "você consegue continuar filtrando a plataforma, pois o símbolo indica qual plataforma está usando".
// As que a coluna mostra FORA do bloco Contas (Redes, Sites e WhatsApp) continuam sempre na lista
// (decisão do dono); a que também é opção do botão segue a caixinha dela.
export const PLATAFORMAS_FORA_DAS_CONTAS: readonly string[] = ['instagram', 'facebook', 'site', 'whatsapp']
// O `filtros.plataforma` de "Todas" ('' = sem filtro), pelas caixinhas do Plataforma (o botão e o
// Filtrar do bloco Contas são o mesmo). Só os códigos que a lista aceita: os do cadastro de
// Plataforma (`doCadastro`) e a Netshoes — "presencial" daria 422. Nada marcado: só as de fora
// (nunca '', que seria todas).
export function filtroDasConversas(contas: readonly Pick<ContaDoResumo, 'plataforma'>[], layout: Pick<LayoutCaixa, 'filtros'>, doCadastro: readonly string[]): string {
  const aceitas = new Set([...doCadastro, ...PLATAFORMAS_SO_EMAIL])
  const opcoes = opcoesDePlataforma(contas, (c) => c).map((o) => o.valor)
  const desmarcadas = new Set(layout.filtros[FILTRO_PLATAFORMA] || [])
  if (!opcoes.some((c) => aceitas.has(c) && desmarcadas.has(c))) return ''
  const v = [...opcoes.filter((c) => aceitas.has(c) && !desmarcadas.has(c)), ...PLATAFORMAS_FORA_DAS_CONTAS.filter((c) => !opcoes.includes(c))]
  // Só se as quatro de fora virarem opção e forem todas desmarcadas: a Netshoes (lista vazia), não ''.
  return v.join(',') || PLATAFORMAS_SO_EMAIL[0]
}
// "Todas": a plataforma do botão, sem conta, rede, site nem WhatsApp.
export function ehTodas(f: FiltrosLista, todas: string): boolean {
  return f.plataforma === todas && !f.integration_id && !f.externo_ref && !f.rede_social_id
}
export function filtrosDeTodas(f: FiltrosLista, todas: string): FiltrosLista {
  return { ...f, plataforma: todas, integration_id: '', externo_ref: '', rede_social_id: '', canal: '', plataforma_topo: '' }
}

// ── As lojas do /resumo (a mesma régua da AtendimentoLojas: quem vira linha, o status) ──
export type LojaDaCaixa = {
  chave: string
  integration_id: string
  externo_ref: string
  rede_social_id: string
  store_info_id: string
  plataforma: string
  conta: string
  nao_lidas: number
  aguardando: number
  status: string
  motivo: string | null
  apagada: boolean
  parcial: boolean
  direct: number
  direct_total?: number
}
export function lojasDoResumo(r: ResumoPorOrigem | null | undefined): LojaDaCaixa[] {
  if (!r) return []
  const mapa = new Map<string, LojaDaCaixa>()
  const statusDosCanais = new Map<string, string[]>()
  for (const c of r.canais || []) {
    if (!c.integration_id) continue
    statusDosCanais.set(c.integration_id, [...(statusDosCanais.get(c.integration_id) || []), c.status])
  }
  for (const l of r.lojas || []) {
    const semId = !l.integration_id
    const rede = semId ? l.rede_social_id || '' : ''
    const externo = semId && !rede ? l.externo_ref || '' : ''
    const directSemConta = semId && !rede && !externo && l.plataforma === 'instagram' && (Number(l.direct_total) > 0 || Number(l.direct_aguardando) > 0)
    if (semId && !rede && !externo && !directSemConta && !(viaRobo(l.plataforma) && l.conta)) continue
    const chave = l.integration_id || (rede ? `rede:${rede}` : externo ? `ext:${externo}` : `semid:${l.plataforma}:${l.conta}`)
    mapa.set(chave, {
      chave,
      integration_id: l.integration_id || '',
      externo_ref: externo,
      rede_social_id: rede,
      store_info_id: l.store_info_id || '',
      plataforma: l.plataforma,
      conta: l.conta || l.integracao || 'sem nome',
      nao_lidas: numeroDaLoja(l, 'nao_lidas_duoke'),
      aguardando: Number(l.aguardando) || 0,
      status: l.status_canal || '',
      motivo: l.status_motivo || null,
      apagada: false,
      parcial: false,
      direct: Number(l.direct_aguardando) || 0,
      direct_total: Number(l.direct_total) || 0,
    })
  }
  for (const c of r.canais || []) {
    if (!c.integration_id || mapa.has(c.integration_id)) continue
    mapa.set(c.integration_id, {
      chave: c.integration_id, integration_id: c.integration_id, externo_ref: '', rede_social_id: '', store_info_id: '',
      plataforma: c.plataforma, conta: c.conta || 'sem nome', nao_lidas: 0, aguardando: 0, status: '', motivo: null, apagada: false, parcial: false, direct: 0,
    })
  }
  for (const l of mapa.values()) {
    const sts = (l.integration_id ? statusDosCanais.get(l.integration_id) : null) || []
    if (!l.status) l.status = sts.find((s) => semLeitura(s)) || sts[0] || 'ok'
    l.status = statusCanalCodigo(l.status)
    l.apagada = leituraParada(l.status) || (sts.length ? sts.every((s) => semLeitura(s)) : semLeitura(l.status))
    l.parcial = !l.apagada && (semLeitura(l.status) || sts.some((s) => semLeitura(s)))
    // A mesma regra da barra de hoje (AtendimentoLojas): com Direct, esperando OU lido, a linha fica acesa.
    if (l.apagada && l.rede_social_id && (l.direct > 0 || (l.direct_total || 0) > 0)) {
      l.apagada = false
      l.parcial = true
    }
  }
  return [...mapa.values()]
}

// Para onde vai cada loja: a conta (store_info_id), uma rede, um site ou um número do Zap; o resto é
// "Sem conta". Nenhuma loja se perde (cada uma vai para um lugar só): a conversa do site de marca
// desmarcada (M-873: o site não tem linha) fica em "Sem conta", como a da rede desmarcada.
export type LojasSeparadas = { porConta: Map<string, LojaDaCaixa[]>; porRede: Map<string, LojaDaCaixa[]>; porExterno: Map<string, LojaDaCaixa[]>; semConta: LojaDaCaixa[] }

// A conta pelo nome (a régua do servidor, `resumo_origens.ligar_lojas`): plataforma + nome sem espaços
// e minúsculo; a ativa ganha da arquivada quando o nome repete. Para o que o servidor não liga: a
// Amazon só de e-mail ("amazon:<tag>") e o e-mail de integração sem chat no DaVinci.
const nomeDaConta = (s: string | null | undefined) => (s || '').split(/\s+/).join('').toLowerCase()
export function contasPeloNome(contas: readonly ContaDoResumo[] | null | undefined): (plataforma: string | null | undefined, nome: string | null | undefined) => string | null {
  const m = new Map<string, string>()
  for (const c of [...(contas || [])].sort((a, b) => Number(!a.arquivada) - Number(!b.arquivada))) {
    const nome = nomeDaConta(c.account_name)
    if (nome) m.set(`${(c.plataforma || '').trim().toLowerCase()}|${nome}`, c.id)
  }
  return (plataforma, nome) => (nomeDaConta(nome) ? m.get(`${(plataforma || '').trim().toLowerCase()}|${nomeDaConta(nome)}`) || null : null)
}

export function separarLojas(lojas: readonly LojaDaCaixa[], r: ResumoPorOrigem | null | undefined): LojasSeparadas {
  const contas = new Set((r?.contas || []).map((c) => c.id))
  const contaPeloNome = contasPeloNome(r?.contas)
  const redes = new Set((r?.redes || []).flatMap((x) => [x.rede_social_id, ...(x.rede_social_ids || [])]).filter((x): x is string => !!x))
  const externos = new Set([
    ...(r?.sites || []).map((s) => s.externo_ref),
    ...(r?.whatsapp || []).map((z) => z.externo_ref),
  ].filter((x): x is string => !!x))
  const saida: LojasSeparadas = { porConta: new Map(), porRede: new Map(), porExterno: new Map(), semConta: [] }
  const por = (m: Map<string, LojaDaCaixa[]>, k: string, l: LojaDaCaixa) => m.set(k, [...(m.get(k) || []), l])
  for (const l of lojas) {
    if (l.rede_social_id && redes.has(l.rede_social_id)) por(saida.porRede, l.rede_social_id, l)
    else if (l.externo_ref && externos.has(l.externo_ref)) por(saida.porExterno, l.externo_ref, l)
    else if (l.store_info_id && contas.has(l.store_info_id) && !l.rede_social_id) por(saida.porConta, l.store_info_id, l)
    else {
      const id = l.externo_ref && !l.rede_social_id && !l.store_info_id ? contaPeloNome(l.plataforma, l.conta) : null
      if (id) por(saida.porConta, id, l)
      else saida.semConta.push(l)
    }
  }
  return saida
}

// 2) As integrações SEM loja no /resumo (sem chat no DaVinci) que têm e-mail: a conta pelo nome.
export function integracoesSoDeEmail(porLoja: readonly EmailsDaLoja[] | null | undefined, contas: readonly ContaDoResumo[] | null | undefined, comLinha: ReadonlySet<string>): Map<string, Set<string>> {
  const contaPeloNome = contasPeloNome(contas)
  const saida = new Map<string, Set<string>>()
  for (const e of porLoja || []) {
    if (!e.integration_id || comLinha.has(e.integration_id)) continue
    const id = contaPeloNome(e.plataforma, e.loja)
    if (id) saida.set(id, new Set([...(saida.get(id) || []), e.integration_id]))
  }
  return saida
}

// ── Os e-mails de uma conta (pela ficha e pelas integrações das lojas dela) ──
export function entradasDeEmail(porLoja: readonly EmailsDaLoja[] | null | undefined, contaId: string | null, integracoes: ReadonlySet<string>): EmailsDaLoja[] {
  return (porLoja || []).filter((e) => (e.integration_id ? integracoes.has(e.integration_id) : !!contaId && e.store_info_id === contaId))
}
// A soma das entradas (uma conta com a integração e a ficha): o número de cada pasta somado.
export function somaDeEmails(entradas: readonly EmailsDaLoja[], grupos: readonly GrupoDaBarra[]): EmailsDaLoja | null {
  if (!entradas.length) return null
  if (entradas.length === 1) return entradas[0]
  const base = entradas.find((e) => e.integration_id) || entradas[0]
  const somados: EmailsDaLoja['grupos'] = {}
  for (const g of grupos) {
    const conta = { emails: 0, abertas: 0, aguardando: 0, total: 0 }
    for (const e of entradas) {
      const x = e.grupos?.[g.chave]
      if (!x) continue
      conta.emails += Number(x.emails) || 0
      conta.abertas += Number(x.abertas) || 0
      conta.aguardando += Number(x.aguardando) || 0
      conta.total += Number(x.total) || 0
    }
    somados[g.chave] = conta
  }
  return { ...base, emails_30d: entradas.reduce((s, e) => s + (Number(e.emails_30d) || 0), 0), grupos: somados }
}
// A entrada que abre a lista de uma pasta: a que tem mais e-mails nela (empate: a da integração).
export function entradaDaPasta(entradas: readonly EmailsDaLoja[], grupo: string): EmailsDaLoja | null {
  if (!entradas.length) return null
  return [...entradas].sort((a, b) => numeroDoGrupo(b, grupo) - numeroDoGrupo(a, grupo) || Number(!!b.integration_id) - Number(!!a.integration_id))[0]
}
// A seta só com e-mail em alguma pasta marcada (nenhuma pasta marcada: nenhuma seta).
export function temEmailNasPastas(e: EmailsDaLoja | null | undefined, grupos: readonly GrupoDaBarra[]): boolean {
  return !!e && grupos.some((g) => numeroDoGrupo(e, g.chave) > 0)
}

// ── Os SITES (M-873): uma linha por marca, com os e-mails dela embaixo ──
// `i` = a posição do e-mail em `resumo.sites` (a chave das caixas, em `caixasDosSites`).
export type SiteDaCaixa = { marca_id: string; marca: string; emails: { i: number; site: SiteDoResumo }[] }
export function sitesPorMarca(sites: readonly SiteDoResumo[]): SiteDaCaixa[] {
  const m = new Map<string, SiteDaCaixa>()
  sites.forEach((site, i) => {
    const grupo = m.get(site.marca_id) || { marca_id: site.marca_id, marca: site.marca, emails: [] }
    grupo.emails.push({ i, site })
    m.set(site.marca_id, grupo)
  })
  for (const g of m.values()) g.emails.sort((a, b) => aZ(a.site.email, b.site.email))
  return [...m.values()].sort((a, b) => aZ(a.marca, b.marca))
}
// As caixas de e-mail de cada site (SAC · Admin · Laudo, `sites_na_barra`) vão na linha do e-mail da
// caixa SAC dele; sem ela, na do primeiro e-mail. O site cujo domínio o Atendimento não lê (7buyers)
// não tem origem no /resumo: liga pelo nome da marca (só letras e números). Sem marca marcada, o site
// não tem linha (M-873).
const soLetras = (v: string | null | undefined) => nomeComparavel(v).replace(/[^a-z0-9]/g, '')
export function caixasDosSites(sites: readonly SiteDoResumo[], sitesEmail: readonly SiteDaBarra[]): Map<number, SiteDaBarra> {
  const naLinha = new Map<number, SiteDaBarra>()
  for (const s of sitesEmail) {
    if (!s || !s.externo_ref || !Array.isArray(s.caixas) || !s.caixas.length) continue
    const nomes = new Set([s.nome, s.site].map(soLetras).filter(Boolean))
    const i = [
      sites.findIndex((x) => x.externo_ref === s.externo_ref && x.caixa === 'sac'),
      sites.findIndex((x) => x.externo_ref === s.externo_ref),
      sites.findIndex((x) => nomes.has(soLetras(x.marca)) && x.caixa === 'sac'),
      sites.findIndex((x) => nomes.has(soLetras(x.marca))),
    ].find((x) => x >= 0)
    if (i !== undefined && !naLinha.has(i)) naLinha.set(i, s)
  }
  return naLinha
}

// ── O que o clique filtra e quando a linha está acesa ──
export type Alvo = { integration_id?: string; externo_ref?: string; rede_social_id?: string; plataforma: string } | null
export function filtrosDoAlvo(f: FiltrosLista, alvo: NonNullable<Alvo>): FiltrosLista {
  return {
    ...f,
    plataforma: alvo.plataforma,
    integration_id: alvo.integration_id || '',
    externo_ref: alvo.rede_social_id ? '' : alvo.externo_ref || '',
    rede_social_id: alvo.rede_social_id || '',
    canal: f.plataforma === alvo.plataforma ? f.canal : '',
    plataforma_topo: '',
  }
}
export function alvoAceso(f: FiltrosLista, alvo: Alvo): boolean {
  if (!alvo) return false
  if (alvo.integration_id) return f.integration_id === alvo.integration_id
  if (alvo.rede_social_id) return f.rede_social_id === alvo.rede_social_id
  if (alvo.externo_ref) return !f.integration_id && f.externo_ref === alvo.externo_ref
  return f.plataforma === alvo.plataforma && !f.integration_id && !f.externo_ref && !f.rede_social_id
}
// A loja da linha (a da conta, da rede, do site ou do Zap) → o alvo do clique: a integração; o
// site/rede/Zap pela origem; a loja do robô sem integração, a plataforma (como hoje).
export function alvoDasLojas(lojas: readonly LojaDaCaixa[]): Alvo {
  // Conta com mais de uma loja: a de mais mensagens não lidas (empate: a que está sendo lida, depois a
  // primeira) — o clique leva para onde está o número.
  const comId = lojas.filter((x) => x.integration_id)
  const l = (comId.length > 1
    ? [...comId].sort((a, b) => (b.nao_lidas || 0) - (a.nao_lidas || 0) || Number(a.apagada) - Number(b.apagada))[0]
    : comId[0]) || lojas[0]
  if (!l) return null
  if (l.integration_id) return { integration_id: l.integration_id, plataforma: l.plataforma }
  if (l.rede_social_id) return { rede_social_id: l.rede_social_id, plataforma: l.plataforma }
  if (l.externo_ref) return { externo_ref: l.externo_ref, plataforma: l.plataforma }
  return { plataforma: l.plataforma }
}
export function contador(n: number): string {
  return n > 99 ? '99+' : String(n)
}
export function contadorDoTipo(n: number): string {
  return n > 999 ? '999+' : String(n)
}
</script>

<script setup lang="ts">
import { onMounted, watch } from 'vue'
import { ChevronRight, ChevronsLeft, ChevronsRight, Inbox, Lock, TriangleAlert, Unplug } from 'lucide-vue-next'
import { alternarAberta, chaveDoGrupoAberto, escolhaDoEmail, esperandoDoGrupo, gruposDaBarra, motivosDaCaixaVazia, naoLidasDoSite, tituloDoAmpliavel, tituloDoGrupo, type EmailDaCaixa, type EscolhaEmail } from '~/components/AtendimentoLojas.vue'
import { nomeDoGrupo, plataformaInfo, statusCanalInfo } from '~/components/AtendimentoPlataforma.vue'

const props = defineProps<{
  resumo: Resumo | null
  layout: LayoutCaixa
  // Os blocos à mostra, na ordem do Layout (a página guarda: useOrdemColunas).
  blocos: readonly string[]
  emails?: EmailsDaLoja[] | null
  gruposEmail?: GrupoDaBarra[] | null
  sitesEmail?: SiteDaBarra[] | null
  diasEmail?: number
  emailAberto?: { chave: string; grupo: string } | null
  tique?: number
  // M-879: a plataforma do "Todas" (`filtroDasConversas`) e se a coluna está à mostra (no celular, não).
  todas?: string
  naTela?: boolean
}>()
const filtros = defineModel<FiltrosLista>('filtros', { required: true })
const recolhida = defineModel<boolean>('recolhida', { default: false })
const emailsAbertos = defineModel<string[]>('emailsAbertos', { default: () => [] })
const gruposAbertos = defineModel<string[]>('gruposAbertos', { default: () => [] })
const emit = defineEmits<{
  (e: 'abrirEmails', escolha: EscolhaEmail): void
  (e: 'abrirEmail', escolha: EscolhaEmail, email: EmailDaCaixa): void
}>()

const r = computed(() => props.resumo as ResumoPorOrigem | null)
const pastas = computed(() => gruposDaBarra(props.gruposEmail))
const dias = computed(() => Number(props.diasEmail) || 30)
const lojas = computed(() => lojasDoResumo(r.value))
const separadas = computed(() => separarLojas(lojas.value, r.value))
// As integrações sem chat no DaVinci que têm e-mail, ligadas à conta pelo nome (conta id → integrações).
const soEmail = computed(() => integracoesSoDeEmail(props.emails, r.value?.contas, new Set(lojas.value.map((l) => l.integration_id).filter(Boolean))))

// Uma LINHA da coluna (conta, rede, site, número do Zap ou loja sem conta): um desenho só.
type Linha = {
  chave: string
  // 'site' = a marca (a linha que abre e fecha); 'site_email' = cada e-mail dela, recuado.
  tipo: 'conta' | 'sem_conta' | 'rede' | 'site' | 'zap' | 'site_email'
  texto: string
  titulo: string
  // O desenho: a plataforma (símbolo do cadastro) ou uma imagem (rede, Zap, logo da marca).
  plataforma: string
  imagem: string | null
  fundo: string | null
  numero: number
  cinza: boolean
  apagada: boolean
  parcial: boolean
  status: string
  alvo: Alvo
  // Os e-mails (as pastas marcadas, ou as caixas do site) e o que abre cada pasta.
  emails: EmailsDaLoja | null
  entradas: EmailsDaLoja[]
  grupos: GrupoDaBarra[]
  site: SiteDaBarra | null
  // Quantas lojas a conta junta (title).
  lojas: LojaDaCaixa[]
  // Só na linha do SITE (M-873): os e-mails dele, que a setinha abre.
  filhos?: Linha[]
}
type Bloco = { chave: BlocoCaixa; titulo: string; linhas: Linha[]; semConta: Linha[] }

function statusDe(ls: readonly LojaDaCaixa[]) {
  const vivas = ls.filter((l) => !l.apagada)
  const apagada = ls.length > 0 && vivas.length === 0
  return {
    apagada,
    parcial: !apagada && ls.some((l) => l.parcial || l.apagada),
    status: (ls.find((l) => l.apagada) || ls.find((l) => l.parcial) || ls[0])?.status || 'ok',
    numero: vivas.reduce((s, l) => s + l.nao_lidas, 0),
    motivo: (ls.find((l) => l.motivo) || null)?.motivo || null,
  }
}
function tituloDeLojas(base: string, ls: readonly LojaDaCaixa[], extra: string[] = []): string {
  const partes = [base, ...extra]
  const st = statusDe(ls)
  if (!ls.length) partes.push('Sem conversa no Atendimento')
  else {
    partes.push(`${st.numero} mensagem(ns) não lida(s) do cliente`)
    partes.push(`${ls.reduce((s, l) => s + l.aguardando, 0)} conversa(s) no Falta responder (só o chat)`)
    if (st.apagada) {
      const info = statusCanalInfo(st.status)
      partes.push(info ? `${info.label}: ${info.hint}` : st.status)
    } else if (st.parcial) partes.push(st.motivo ? `Atenção — ${st.motivo}` : 'Atenção: um dos canais desta conta não está sendo lido')
    if (ls.filter((l) => l.integration_id).length > 1) partes.push(`Junta ${ls.length} lojas do Atendimento; o clique mostra a de mais mensagens não lidas`)
  }
  return partes.join('\n')
}

const blocosMontados = computed<Bloco[]>(() => {
  const res = r.value
  if (!res) return []
  const sep = separadas.value
  const saida: Bloco[] = []
  for (const chave of props.blocos) {
    if (chave === 'contas') {
      const contas = (res.contas || []).filter((c) => contaPassa(c, props.layout))
      const linhas = contas.map((c): Linha => {
        const ls = sep.porConta.get(c.id) || []
        const st = statusDe(ls)
        const integracoes = new Set([...ls.map((l) => l.integration_id).filter(Boolean), ...(soEmail.value.get(c.id) || [])])
        const entradas = entradasDeEmail(props.emails, c.id, integracoes)
        const plataforma = (c.plataforma || '').trim().toLowerCase()
        const nome = (c.account_name || '').trim() || 'conta sem nome'
        return {
          chave: `conta:${c.id}`,
          tipo: 'conta',
          texto: nome,
          titulo: tituloDeLojas(`${plataformaInfo(plataforma).nome} · ${nome}${c.arquivada ? ' (arquivada)' : ''}`, ls, ls.length ? [] : ['O clique mostra as pastas de e-mail da conta (quando tem)']),
          plataforma,
          imagem: null,
          fundo: null,
          numero: st.numero,
          cinza: false,
          apagada: st.apagada,
          parcial: st.parcial,
          status: st.status,
          alvo: alvoDasLojas(ls),
          emails: somaDeEmails(entradas, pastas.value),
          entradas,
          grupos: pastas.value,
          site: null,
          lojas: ls,
        }
      })
      // A mesma ordem de antes, sem o título da plataforma (M-879): plataforma A–Z, conta A–Z.
      linhas.sort((a, b) => aZ(nomeDoGrupo(a.plataforma), nomeDoGrupo(b.plataforma)) || aZ(a.plataforma, b.plataforma) || aZ(a.texto, b.texto))
      // "Sem conta": as lojas sem conta (nenhuma conversa some) e o e-mail de loja sem conta.
      const semConta: Linha[] = sep.semConta.map((l) => {
        const st = statusDe([l])
        const entradas = entradasDeEmail(props.emails, null, new Set(l.integration_id ? [l.integration_id] : []))
        return {
          chave: `sem:${l.chave}`, tipo: 'sem_conta', texto: l.conta,
          titulo: tituloDeLojas(`${plataformaInfo(l.plataforma).nome} · ${l.conta}`, [l], ['Sem conta em Cadastros › Contas']),
          plataforma: l.plataforma, imagem: null, fundo: null, numero: st.numero, cinza: false, apagada: st.apagada, parcial: st.parcial,
          status: st.status, alvo: alvoDasLojas([l]), emails: somaDeEmails(entradas, pastas.value), entradas, grupos: pastas.value, site: null, lojas: [l],
        }
      })
      const usadas = new Set([...(res.contas || []).map((c) => c.id)])
      const integracoesComLinha = new Set([...lojas.value.map((l) => l.integration_id).filter(Boolean), ...[...soEmail.value.values()].flatMap((x) => [...x])])
      for (const e of props.emails || []) {
        const daConta = e.integration_id ? integracoesComLinha.has(e.integration_id) : !!e.store_info_id && usadas.has(e.store_info_id)
        if (daConta || !temEmailNasPastas(e, pastas.value)) continue
        const nome = e.loja || 'conta sem nome'
        semConta.push({
          chave: e.integration_id ? `email:i:${e.integration_id}` : `email:f:${e.store_info_id || ''}`, tipo: 'sem_conta', texto: nome,
          titulo: `${plataformaInfo(e.plataforma || '').nome} · ${nome}\nSem conta em Cadastros › Contas e sem chat no DaVinci: o clique mostra as pastas de e-mail dela.`,
          plataforma: e.plataforma || '', imagem: null, fundo: null, numero: 0, cinza: false, apagada: false, parcial: false, status: 'ok',
          alvo: null, emails: e, entradas: [e], grupos: pastas.value, site: null, lojas: [],
        })
      }
      semConta.sort((a, b) => aZ(a.texto, b.texto) || aZ(a.plataforma, b.plataforma))
      saida.push({ chave, titulo: 'Contas', linhas, semConta })
    } else if (chave === 'redes') {
      const linhas: Linha[] = (res.redes || []).filter((x) => redePassa(x, props.layout)).map((x): Linha => {
        const ids = [x.rede_social_id, ...(x.rede_social_ids || [])].filter((i): i is string => !!i)
        const ls = [...new Set(ids)].flatMap((i) => sep.porRede.get(i) || [])
        const st = statusDe(ls)
        return {
          chave: `rede:${x.marca_id}:${x.rede}`, tipo: 'rede', texto: x.marca,
          titulo: `${x.rede_nome} · ${x.marca}${x.ligado ? '' : '\nSem canal ligado: o Atendimento ainda não lê esta conta'}\n${Number(x.nao_lidas_duoke) || 0} mensagem(ns) não lida(s) do cliente`,
          plataforma: x.rede, imagem: x.simbolo || null, fundo: null, numero: Number(x.nao_lidas_duoke) || 0, cinza: !x.ligado,
          apagada: x.ligado && st.apagada, parcial: x.ligado && st.parcial, status: st.status,
          alvo: x.ligado && x.rede_social_id ? { rede_social_id: x.rede_social_id, plataforma: x.rede } : null,
          emails: null, entradas: [], grupos: [], site: null, lojas: ls,
        }
      }).sort((a, b) => aZ(a.texto, b.texto) || aZ(a.titulo, b.titulo))
      saida.push({ chave, titulo: 'Redes sociais', linhas, semConta: [] })
    } else if (chave === 'sites') {
      const todos = res.sites || []
      const caixas = caixasDosSites(todos, props.sitesEmail || [])
      const usadas = new Set<string>()
      const linhas: Linha[] = sitesPorMarca(todos).filter((m) => sitePassa(m, props.layout)).map((m) => {
        const filhos = m.emails.map(({ i, site: x }): Linha => {
          const ls = x.externo_ref ? sep.porExterno.get(x.externo_ref) || [] : []
          const st = statusDe(ls)
          const site = caixas.get(i) || null
          // O mesmo e-mail em duas marcas: cada linha com a chave dela.
          const chaveDoEmail = usadas.has(x.email) ? `site:${x.email}|${x.marca_id}` : `site:${x.email}`
          usadas.add(x.email)
          // Cinza = o Atendimento não lê nada deste e-mail: nem o chat do site, nem uma caixa de e-mail
          // (a sac@7buyers, com as caixas SAC/Admin lidas, não é cinza).
          const cinza = !x.ligado && !site
          return {
            chave: chaveDoEmail, tipo: 'site_email', texto: x.email,
            titulo: `${x.email} · ${x.marca}${x.caixa ? ` · caixa ${x.caixa === 'sac' ? 'SAC' : 'Admin'}` : ''}${cinza ? '\nCaixa que o Atendimento não lê' : ''}\n${Number(x.nao_lidas_duoke) || 0} mensagem(ns) não lida(s) do cliente`,
            plataforma: 'site', imagem: null, fundo: null, numero: Number(x.nao_lidas_duoke) || 0, cinza,
            apagada: x.ligado && st.apagada, parcial: x.ligado && st.parcial, status: st.status,
            alvo: x.ligado && x.externo_ref ? { externo_ref: x.externo_ref, plataforma: 'site' } : null,
            emails: site ? emailsDoSite(site) : null, entradas: [], grupos: site ? gruposDoSite(site) : [], site, lojas: ls,
          }
        })
        // A soma dos números vermelhos dos e-mails: o do chat e o das caixas de e-mail do site.
        const numero = filhos.reduce((n, f) => n + (f.apagada ? 0 : f.numero) + naoLidasDoSite(f.site), 0)
        const parado = filhos.some((f) => f.apagada || f.parcial)
        return {
          chave: `site-marca:${m.marca_id}`, tipo: 'site', texto: m.marca,
          titulo: `${m.marca} · ${filhos.length} e-mail(s)\n${numero} não lida(s) nos e-mails do site${parado ? '\nAtenção: um dos e-mails deste site não está sendo lido' : ''}`,
          plataforma: 'site', imagem: null, fundo: null, numero, cinza: filhos.every((f) => f.cinza),
          apagada: false, parcial: parado, status: 'ok',
          // O clique abre e fecha; só na coluna recolhida (sem lugar para os e-mails) ele filtra o site.
          alvo: recolhida.value ? filhos.find((f) => f.alvo)?.alvo || null : null,
          emails: null, entradas: [], grupos: [], site: null, lojas: [], filhos,
        }
      })
      saida.push({ chave, titulo: 'Sites', linhas, semConta: [] })
    } else if (chave === 'whatsapp') {
      const linhas: Linha[] = (res.whatsapp || []).filter((z) => zapPassa(z, props.layout)).map((z): Linha => {
        const ls = z.externo_ref ? sep.porExterno.get(z.externo_ref) || [] : []
        const st = statusDe(ls)
        const nome = (z.nome || '').trim()
        return {
          chave: `zap:${z.telefone}`, tipo: 'zap', texto: nome || SEM_NOME,
          titulo: `WhatsApp · ${nome || 'sem nome'} · final ${z.final}${z.ligado ? '' : '\nSem ligação com a Meta: o Atendimento não lê este número'}\n${Number(z.nao_lidas_duoke) || 0} mensagem(ns) não lida(s) do cliente`,
          plataforma: 'whatsapp', imagem: z.simbolo || z.marca_logo_url || null, fundo: z.simbolo ? null : z.marca_logo_fundo || null,
          numero: Number(z.nao_lidas_duoke) || 0, cinza: !z.ligado, apagada: z.ligado && st.apagada, parcial: z.ligado && st.parcial, status: st.status,
          alvo: z.ligado && z.externo_ref ? { externo_ref: z.externo_ref, plataforma: 'whatsapp' } : null,
          emails: null, entradas: [], grupos: [], site: null, lojas: ls,
        }
      }).sort((a, b) => (a.texto === SEM_NOME ? 1 : 0) - (b.texto === SEM_NOME ? 1 : 0) || (a.texto === SEM_NOME ? aZ(a.titulo, b.titulo) : aZ(a.texto, b.texto)))
      saida.push({ chave, titulo: 'WhatsApp', linhas, semConta: [] })
    }
  }
  return saida
})
// As partes de um bloco: as linhas dele e, nas Contas, o "Sem conta" (com o título).
// O site aberto (M-873) traz os e-mails dele logo abaixo.
type Parte = { chave: string; sem: boolean; linhas: Linha[] }
const comOsFilhos = (linhas: Linha[]) => linhas.flatMap((l) => (l.filhos && temSeta(l) && emailsAbertosDe(l) ? [l, ...l.filhos] : [l]))
function partesDe(b: Bloco): Parte[] {
  return [
    ...(b.linhas.length ? [{ chave: `${b.chave}:linhas`, sem: false, linhas: comOsFilhos(b.linhas) }] : []),
    ...(b.semConta.length ? [{ chave: `${b.chave}:sem_conta`, sem: true, linhas: b.semConta }] : []),
  ]
}
// As linhas que contam no "Todas": do site, os e-mails dele (a linha do site é só a soma).
const todasAsLinhas = computed(() => blocosMontados.value.flatMap((b) => [...b.linhas.flatMap((l) => l.filhos || [l]), ...b.semConta]))
// "Todas": a soma do que está à mostra.
const total = computed(() => todasAsLinhas.value.reduce((s, l) => s + (l.apagada ? 0 : l.numero), 0))
// M-879: "Todas" = as plataformas do botão Plataforma (`todas`; '' = todas, como era).
const doBotao = computed(() => props.todas || '')
const ativaTodas = computed(() => !props.emailAberto && ehTodas(filtros.value, doBotao.value))

function escolherTodas() {
  filtros.value = filtrosDeTodas(filtros.value, doBotao.value)
}
// Com "Todas" aceso, a linha só de plataforma (a loja sem integração) não acende junto.
function ativaLinha(l: Linha): boolean {
  const soPlataforma = !!l.alvo && !l.alvo.integration_id && !l.alvo.externo_ref && !l.alvo.rede_social_id
  return !props.emailAberto && !(ativaTodas.value && soPlataforma) && alvoAceso(filtros.value, l.alvo)
}

// M-879: quando o filtro do botão vale para as conversas. Nunca a cada releitura de 30 s:
//  - a coluna apareceu (o /resumo chegou, a tela cresceu ou voltou da Caixa Humano): só se o filtro
//    de agora não acende nenhuma linha (o do clique num título antigo, a conta que o filtro esconde)
//    e não é o do menu PLATAFORMA do celular;
//  - as caixinhas mudaram e o texto mudou: vale na hora, no lugar da conta escolhida;
//  - só os dados mudaram (a plataforma nova de uma conta): quem está em "Todas" acompanha; a conta
//    escolhida fica.
function conferirFiltro() {
  if (!props.naTela || ehTodas(filtros.value, doBotao.value) || filtros.value.plataforma_topo) return
  if (!todasAsLinhas.value.some((l) => alvoAceso(filtros.value, l.alvo))) escolherTodas()
}
onMounted(conferirFiltro)
watch(() => props.naTela, (v) => { if (v) conferirFiltro() })
watch([doBotao, () => JSON.stringify(props.layout.filtros[FILTRO_PLATAFORMA] || [])], ([v, caixinhas], [antes, caixinhasAntes]) => {
  if (!props.naTela || v === antes) return
  if (caixinhas !== caixinhasAntes || ehTodas(filtros.value, antes)) escolherTodas()
})
function temSeta(l: Linha): boolean {
  if (recolhida.value) return false
  if (l.site || l.filhos) return true
  return temEmailNasPastas(l.emails, l.grupos)
}
function clicar(l: Linha) {
  if (l.alvo) {
    filtros.value = filtrosDoAlvo(filtros.value, l.alvo)
    return
  }
  if (temSeta(l)) alternarEmails(l)
}

// ── os e-mails debaixo da linha ──
function emailsAbertosDe(l: Linha): boolean {
  return (emailsAbertos.value || []).includes(l.chave)
}
function alternarEmails(l: Linha) {
  emailsAbertos.value = alternarAberta(emailsAbertos.value || [], l.chave)
}
function grupoAberto(l: Linha, g: string): boolean {
  return (gruposAbertos.value || []).includes(chaveDoGrupoAberto(l.chave, g))
}
function alternarGrupo(l: Linha, g: string) {
  gruposAbertos.value = alternarAberta(gruposAbertos.value || [], chaveDoGrupoAberto(l.chave, g))
}
function ativaEmail(l: Linha, g: string): boolean {
  return props.emailAberto?.chave === l.chave && props.emailAberto?.grupo === g
}
function escolhaDe(l: Linha, g: string): EscolhaEmail | null {
  const e = l.site ? l.emails : entradaDaPasta(l.entradas, g)
  if (!e) return null
  return escolhaDoEmail({ chave: l.chave, plataforma: l.plataforma, conta: l.texto }, e, g)
}
function clicarGrupo(l: Linha, g: string) {
  const aberto = grupoAberto(l, g)
  if (aberto && ativaEmail(l, g)) {
    alternarGrupo(l, g)
    return
  }
  if (!aberto) alternarGrupo(l, g)
  abrirEmails(l, g)
}
function abrirEmails(l: Linha, g: string) {
  const escolha = escolhaDe(l, g)
  if (escolha) emit('abrirEmails', escolha)
}
function abrirEmail(l: Linha, g: string, email: EmailDaCaixa) {
  const escolha = escolhaDe(l, g)
  if (escolha) emit('abrirEmail', escolha, email)
}
function emailAbertoNaLinha(l: Linha): boolean {
  return !!props.emailAberto && [l, ...(l.filhos || [])].some((x) => x.chave === props.emailAberto!.chave)
}
function bolinhaDoSite(l: Linha): number {
  return l.site ? naoLidasDoSite(l.site) : 0
}
function idDosEmails(l: Linha): string {
  return `caixa-emails-${l.chave.replace(/[^a-zA-Z0-9_-]/g, '_')}`
}
function idDaCaixa(l: Linha, g: string): string {
  return `${idDosEmails(l)}-${g.replace(/[^a-zA-Z0-9_-]/g, '_')}`
}
function tituloDaSeta(l: Linha): string {
  return tituloDoAmpliavel(l.emails, l.texto, emailsAbertosDe(l), l.grupos)
}
</script>

<template>
  <nav class="flex min-h-0 flex-1 flex-col" aria-label="origens da caixa" data-caixa-origens>
    <div class="flex shrink-0 items-center border-b px-2 py-1.5" :class="recolhida ? 'justify-center' : 'justify-between'">
      <span v-if="!recolhida" class="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">Origens</span>
      <button
        type="button"
        class="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
        :title="recolhida ? 'mostrar os nomes' : 'recolher a coluna'"
        :aria-label="recolhida ? 'mostrar os nomes' : 'recolher a coluna'"
        @click="recolhida = !recolhida"
      >
        <ChevronsRight v-if="recolhida" class="size-4" />
        <ChevronsLeft v-else class="size-4" />
      </button>
    </div>

    <div class="min-h-0 flex-1 overflow-y-auto py-1">
      <button
        type="button"
        class="relative mx-1 flex w-[calc(100%-0.5rem)] items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px]"
        :class="[ativaTodas ? 'bg-primary/10 font-semibold text-primary' : 'hover:bg-muted', recolhida ? 'justify-center gap-1 px-1' : 'pr-7']"
        :aria-pressed="ativaTodas"
        :title="`Todas as origens — ${total} mensagem(ns) não lida(s)`"
        data-lojas-todas
        @click="escolherTodas"
      >
        <Inbox class="size-4 shrink-0" />
        <span v-if="!recolhida" class="min-w-0 flex-1 truncate">Todas</span>
        <span v-if="total" class="flex shrink-0 items-center justify-center" :class="recolhida ? '' : 'w-7'">
          <span
            class="flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-semibold leading-none text-white tabular-nums"
            :class="recolhida ? 'h-4 min-w-4 px-0.5 text-[9px]' : ''"
          >{{ contador(total) }}</span>
        </span>
      </button>

      <div v-if="!resumo" class="space-y-1.5 px-2 py-2" aria-busy="true">
        <div v-for="i in 8" :key="i" class="h-6 animate-pulse rounded bg-muted" />
      </div>

      <section v-for="b in blocosMontados" :key="b.chave" :data-bloco="b.chave" :aria-label="b.titulo">
        <div v-if="recolhida" class="mx-2 mt-1.5 border-t pt-1" />
        <p v-else class="mx-1 mt-2 border-t px-2 pb-0.5 pt-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground" :data-titulo-bloco="b.chave">{{ b.titulo }}</p>
        <p v-if="!recolhida && b.chave !== 'contas' && !b.linhas.length" class="mx-1 px-2 py-1 text-[11px] text-muted-foreground" :data-bloco-vazio="b.chave">Nada para mostrar</p>
        <p v-if="!recolhida && b.chave === 'contas' && !b.linhas.length && !b.semConta.length" class="mx-1 px-2 py-1 text-[11px] text-muted-foreground" data-bloco-vazio="contas">{{ layout.arquivadas ? 'Nenhuma conta arquivada com estes filtros' : 'Nenhuma conta com estes filtros' }}</p>

        <template v-for="parte in partesDe(b)" :key="parte.chave">
          <p
            v-if="parte.sem && !recolhida"
            class="mx-1 mt-1.5 px-2 py-1 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground"
            data-grupo="sem_conta"
            title="As conversas que não chegaram a nenhuma conta de Cadastros › Contas (nenhuma some)"
          >Sem conta</p>

          <!-- o e-mail do site (M-873) fica recuado, como as pastas debaixo da conta -->
          <div v-for="l in parte.linhas" :key="l.chave" :class="l.tipo === 'site_email' ? 'ml-5 border-l border-border/70' : ''">
            <div class="relative" :data-linha="l.chave" :data-tipo="l.tipo">
              <button
                type="button"
                class="relative mx-1 flex w-[calc(100%-0.5rem)] items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px]"
                :class="[
                  ativaLinha(l) ? 'bg-primary/10 font-semibold text-primary' : 'hover:bg-muted',
                  recolhida && emailAbertoNaLinha(l) ? 'bg-primary/10 text-primary ring-1 ring-primary/40' : '',
                  l.apagada || l.cinza ? 'opacity-50' : '',
                  l.cinza ? 'text-muted-foreground' : '',
                  recolhida ? 'justify-center gap-1 px-1' : '',
                  recolhida ? '' : 'pr-7',
                ]"
                :aria-pressed="l.alvo ? ativaLinha(l) : undefined"
                :aria-expanded="!l.alvo && temSeta(l) ? emailsAbertosDe(l) : undefined"
                :title="l.titulo"
                :data-cinza="l.cinza ? '' : undefined"
                @click="clicar(l)"
              >
                <span
                  v-if="l.imagem"
                  class="inline-flex shrink-0 items-center justify-center overflow-hidden rounded-sm"
                  :style="{ width: `${recolhida ? 18 : 15}px`, height: `${recolhida ? 18 : 15}px`, background: l.fundo || undefined }"
                >
                  <img :src="l.imagem" alt="" aria-hidden="true" class="size-full object-contain" data-simbolo="imagem" />
                </span>
                <AtendimentoIconePlataforma v-else-if="l.tipo === 'rede' || l.tipo === 'zap' || l.tipo === 'site' || l.tipo === 'site_email'" :plataforma="l.plataforma" :tamanho="recolhida ? 18 : 15" decorativo />
                <PlataformaSimbolo v-else :plataforma="l.plataforma" :tamanho="recolhida ? 18 : 15" decorativo />
                <span v-if="!recolhida" class="min-w-0 flex-1 truncate">{{ l.texto }}</span>
                <!-- M-895: o aviso, a bolinha do site e o número, cada um na vaga dele -->
                <span v-if="l.apagada" class="flex shrink-0 items-center justify-center" :class="recolhida || bolinhaDoSite(l) ? '' : 'w-7'">
                  <Lock v-if="l.status === 'sem_escopo' || l.status === 'desligado'" class="size-3.5 shrink-0 text-muted-foreground" />
                  <Unplug v-else-if="leituraParada(l.status)" class="size-3.5 shrink-0 text-red-600 dark:text-red-400" aria-label="leitura parada" />
                  <TriangleAlert v-else class="size-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
                </span>
                <span v-if="l.parcial && !recolhida" class="flex shrink-0 items-center justify-center" :class="l.numero || bolinhaDoSite(l) ? '' : 'w-7'">
                  <TriangleAlert class="size-3 shrink-0 text-amber-600 dark:text-amber-400" />
                </span>
                <!-- com o número do lado, a bolinha do site encosta na vaga dele (sem o vão da linha) -->
                <span v-if="bolinhaDoSite(l)" class="flex shrink-0 items-center justify-center" :class="recolhida ? '' : !l.apagada && l.numero ? 'w-7 -mr-2' : 'w-7'">
                  <span
                    class="flex h-[18px] min-w-[18px] shrink-0 items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-semibold leading-none text-white tabular-nums"
                    :class="recolhida ? 'h-4 min-w-4 px-0.5 text-[9px]' : ''"
                    :title="`${bolinhaDoSite(l)} e-mail(s) não lido(s) nas caixas do site`"
                    data-site-nao-lidas
                  >{{ contador(bolinhaDoSite(l)) }}</span>
                </span>
                <span v-if="!l.apagada && l.numero" class="flex shrink-0 items-center justify-center" :class="recolhida ? '' : 'w-7'">
                  <span
                    class="flex h-[18px] min-w-[18px] shrink-0 items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-semibold leading-none text-white tabular-nums"
                    :class="recolhida ? 'h-4 min-w-4 px-0.5 text-[9px]' : ''"
                    data-numero
                  >{{ contador(l.numero) }}</span>
                </span>
                <!-- a setinha da linha que só abre (sem clique próprio): no lugar da seta da conta -->
                <span v-if="!l.alvo && temSeta(l)" class="absolute right-0.5 top-1/2 flex size-5 -translate-y-1/2 items-center justify-center" aria-hidden="true"><ChevronRight class="size-3.5 transition-transform" :class="emailsAbertosDe(l) ? 'rotate-90' : ''" /></span>
              </button>
              <!-- a SETA da conta (M-859): as pastas marcadas no E-mail -->
              <button
                v-if="l.alvo && temSeta(l)"
                type="button"
                class="absolute right-1.5 top-1/2 flex size-5 -translate-y-1/2 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                :aria-expanded="emailsAbertosDe(l)"
                :aria-controls="emailsAbertosDe(l) ? idDosEmails(l) : undefined"
                :aria-label="tituloDaSeta(l)"
                :title="tituloDaSeta(l)"
                :data-ampliar-emails="l.chave"
                @click="alternarEmails(l)"
              >
                <ChevronRight class="size-3.5 transition-transform" :class="emailsAbertosDe(l) ? 'rotate-90' : ''" />
              </button>
            </div>
            <div
              v-if="!l.filhos && temSeta(l) && emailsAbertosDe(l)"
              :id="idDosEmails(l)"
              role="group"
              :aria-label="`E-mails ${l.site ? 'do site' : 'da conta'} ${l.texto}`"
              class="mb-1 ml-5 mr-1 space-y-px border-l border-border/70 pl-1"
              :data-emails-loja="l.chave"
            >
              <template v-for="g in l.grupos" :key="g.chave">
                <button
                  type="button"
                  class="flex w-full items-center gap-1.5 rounded px-1.5 py-1 text-left text-[12px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  :class="ativaEmail(l, g.chave) ? 'bg-primary/10 font-semibold text-primary' : 'text-muted-foreground hover:bg-muted hover:text-foreground'"
                  :aria-expanded="grupoAberto(l, g.chave)"
                  :aria-controls="grupoAberto(l, g.chave) ? idDaCaixa(l, g.chave) : undefined"
                  :title="tituloDoGrupo(l.emails, g, l.texto, dias)"
                  :data-email-grupo="g.chave"
                  @click="clicarGrupo(l, g.chave)"
                >
                  <ChevronRight class="size-3 shrink-0 transition-transform" :class="grupoAberto(l, g.chave) ? 'rotate-90' : ''" aria-hidden="true" />
                  <span class="min-w-0 flex-1 truncate" data-email-pasta>{{ g.rotulo }}</span>
                  <span
                    v-if="esperandoDoGrupo(l.emails, g.chave)"
                    class="flex h-4 min-w-4 shrink-0 items-center justify-center rounded-full bg-red-500 px-1 text-[9px] font-semibold leading-none text-white tabular-nums"
                    data-email-esperando
                  >{{ contador(esperandoDoGrupo(l.emails, g.chave)) }}</span>
                  <span class="shrink-0 text-[11px] tabular-nums" :class="numeroDoGrupo(l.emails, g.chave) ? '' : 'opacity-50'" data-email-numero>{{ contadorDoTipo(numeroDoGrupo(l.emails, g.chave)) }}</span>
                </button>
                <AtendimentoLojaGrupoEmails
                  v-if="grupoAberto(l, g.chave) && escolhaDe(l, g.chave)"
                  :id="idDaCaixa(l, g.chave)"
                  :escolha="escolhaDe(l, g.chave)!"
                  :total="numeroDoGrupo(l.emails, g.chave)"
                  :motivos="motivosDaCaixaVazia(g, l.emails, dias)"
                  :tique="tique"
                  @abrir="(email: EmailDaCaixa) => abrirEmail(l, g.chave, email)"
                  @ver-todos="abrirEmails(l, g.chave)"
                />
              </template>
            </div>
          </div>
        </template>
      </section>
    </div>
  </nav>
</template>
