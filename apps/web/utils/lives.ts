// Marketing › Lives (03/11/2026): tipos e helpers puros da aba.
// Os helpers ficam entre os marcadores pro teste (tests/marketing-lives-sfc.cjs)
// conseguir rodá-los sem Nuxt.
//
// M-998 (Prévia 177, 17/12/2026): a aba virou tabela. As colunas (as ligadas e as que nascem
// desligadas no Layout), o texto de cada célula (a tela, a busca e o Excel), os filtros da barra
// (Plataforma, Conta, Usuário) e as contas da janela (datas em São Paulo, Tempo em minutos,
// números inteiros) ficam aqui, entre os marcadores.
//
// M-1034 (Prévia 184, 17/12/2026): "Quem apresenta" saiu de tudo (coluna, Filtrar, busca, Excel e o
// tipo); o Usuário da live é o `created_by` (id) e o `created_by_nome`, escolhido na janela.

export type LiveStatus = 'aguardando' | 'gravando' | 'gravada' | 'erro'

export type LiveMetricas = {
  espectadores_pico?: number | null
  espectadores_pico_em_s?: number | null
  espectadores_media?: number | null
  curtidas?: number | null
  comentarios?: number | null
  total_espectadores?: number | null
  compartilhamentos?: number | null
  seguidores_ganhos?: number | null
  serie?: [number, number | null, number | null][]
  produtos?: unknown[]
  partes?: number
}

export type ProdutoLive = { codigo: string; descricao: string }

export type Live = {
  id: string
  plataforma: 'shopee' | 'tiktok'
  link: string
  integration_id: string | null
  loja: string | null
  produtos: string | null
  observacao: string | null
  status: LiveStatus
  titulo: string | null
  canal: string | null
  sala_id: string | null
  inicio_em: string | null
  fim_em: string | null
  duracao_s: number | null
  arquivo: string | null
  tamanho_bytes: number | null
  metricas: LiveMetricas | null
  erro: string | null
  robo_visto_em: string | null
  created_at: string
  // M-1034: o Usuário da live (o id escolhido na janela e o nome).
  created_by?: string | null
  created_by_nome: string | null
  // M-997: o vídeo no MEGA, os produtos do Estoque e o que veio da plataforma (a janela trava).
  link_mega?: string | null
  produtos_codigos?: string[] | null
  produtos_lista?: ProdutoLive[] | null
  da_plataforma?: string[] | null
}

export type LojaLive = { id: string; nome: string; plataforma: 'shopee' | 'tiktok' }
// M-1034: as opções do campo Usuário (GET /api/marketing/lives/usuarios, os ativos, A–Z).
export type UsuarioLive = { id: string; nome: string }

export const ERROS_LIVES: Record<string, string> = {
  link_invalido: 'O link precisa ser de uma live da Shopee (live.shopee.com.br, s.shopee.com.br, shp.ee) ou do TikTok (tiktok.com).',
  loja_nao_encontrada: 'Conta não encontrada',
  loja_de_outra_plataforma: 'A conta escolhida é de outra plataforma que não a do link',
  live_ja_comecou: 'A live já começou a ser gravada: o link não pode mais mudar',
  live_nao_deu_erro: 'Só dá pra mandar gravar de novo uma live que deu erro',
  live_nao_apagavel: 'Live gravando ou gravada não pode ser apagada',
  live_nao_encontrada: 'Live não encontrada',
  // M-1034
  usuario_invalido: 'Escolha um usuário ativo da lista',
  // M-997
  veio_da_plataforma: 'Esse dado veio da plataforma e não muda pela janela',
  veio_do_gravador: 'O link do MEGA já veio do gravador e não muda pela janela',
  fim_antes_do_inicio: 'O Fim tem de ser depois do Início',
  produto_nao_simples: 'Só produtos de composição Simples e ativos do Estoque › Produtos',
  produto_nao_encontrado: 'Produto não encontrado no Estoque › Produtos',
  estoque_fora_do_ar: 'O Estoque não respondeu. Tente de novo em um minuto.',
  video_link_nao_mega: 'Cole o link do vídeo na MEGA (https://mega.nz/file/...)',
  video_link_sem_chave: 'Link da MEGA sem a chave (a parte depois do #): assim ninguém abre o vídeo.',
  video_link_pasta_mega: 'Esse é o link de uma pasta da MEGA. Abra o vídeo e copie o link do próprio vídeo',
}

// ---------- helpers puros

export function plataformaDoLink(link: string): 'shopee' | 'tiktok' | null {
  let u: URL
  try {
    u = new URL(link.trim())
  } catch {
    return null
  }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') return null
  const h = u.hostname.toLowerCase()
  const de = (base: string) => h === base || h.endsWith('.' + base)
  if (de('shopee.com.br') || de('shp.ee')) return 'shopee'
  if (de('tiktok.com')) return 'tiktok'
  return null
}

export function duracaoTxt(s: number | null | undefined): string {
  if (s == null) return '—'
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  if (h) return `${h} h ${String(m).padStart(2, '0')} min`
  if (m) return `${m} min`
  return `${s} s`
}

export function tamanhoTxt(b: number | null | undefined): string {
  if (b == null) return '—'
  if (b >= 1024 ** 3) return `${(b / 1024 ** 3).toFixed(1).replace('.', ',')} GB`
  if (b >= 1024 ** 2) return `${Math.round(b / 1024 ** 2)} MB`
  return `${Math.round(b / 1024)} KB`
}

/** Número em pt-BR; ausente é travessão, nunca 0. */
export function numTxt(n: number | null | undefined): string {
  return n == null ? '—' : n.toLocaleString('pt-BR')
}

/** Minutos desde o último sinal do robô (null se nunca deu sinal). */
export function minutosSemSinal(visto: string | null, agora: number = Date.now()): number | null {
  if (!visto) return null
  return Math.max(0, Math.floor((agora - new Date(visto).getTime()) / 60000))
}

/** Pontos de um polyline SVG (largura x altura) a partir da série de espectadores.
 *  Escala do menor ao maior valor: 6.000 → 6.400 espectadores vira linha reta
 *  se a escala começar no zero. Série plana fica no meio. */
export function sparkline(serie: LiveMetricas['serie'], largura = 160, altura = 32): string {
  const pts = (serie || []).filter((p) => typeof p[1] === 'number') as [number, number, unknown][]
  if (pts.length < 2) return ''
  const t0 = pts[0][0]
  const t1 = pts[pts.length - 1][0]
  const vals = pts.map((p) => p[1])
  const min = Math.min(...vals)
  const faixa = Math.max(...vals) - min
  return pts
    .map((p) => {
      const x = t1 === t0 ? 0 : ((p[0] - t0) / (t1 - t0)) * largura
      const y = faixa ? altura - 1 - ((p[1] - min) / faixa) * (altura - 2) : altura / 2
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
}

// ---------- M-998: a tabela

export const ROTULO_PLATAFORMA_LIVE: Record<string, string> = { shopee: 'Shopee', tiktok: 'TikTok' }
export const ROTULO_STATUS_LIVE: Record<string, string> = {
  aguardando: 'Aguardando',
  gravando: 'Gravando',
  gravada: 'Gravada',
  erro: 'Erro',
}
export const VAZIO_LIVE = '—'

// As colunas na ordem de fábrica (a do "Ordem original"): as ligadas e, depois, as que nascem
// desligadas no Layout, A–Z. `esquerda`: o texto à esquerda (Descrição e Observação).
export type ChaveColunaLive =
  | 'plataforma' | 'conta' | 'usuario' | 'descricao' | 'inicio' | 'fim' | 'tempo'
  | 'espectadores_media' | 'total_espectadores' | 'seguidores' | 'live'
  | 'cadastrada' | 'comentarios' | 'compartilhamentos' | 'curtidas' | 'espectadores_pico'
  | 'link' | 'observacao' | 'situacao'
export const COLUNAS_LIVES: ReadonlyArray<{ chave: ChaveColunaLive; rotulo: string; esquerda?: boolean }> = [
  { chave: 'plataforma', rotulo: 'Plataforma' },
  { chave: 'conta', rotulo: 'Conta' },
  { chave: 'usuario', rotulo: 'Usuário' },
  { chave: 'descricao', rotulo: 'Descrição', esquerda: true },
  { chave: 'inicio', rotulo: 'Início' },
  { chave: 'fim', rotulo: 'Fim' },
  { chave: 'tempo', rotulo: 'Tempo (min)' },
  { chave: 'espectadores_media', rotulo: 'Espectadores média' },
  { chave: 'total_espectadores', rotulo: 'Espectadores total' },
  { chave: 'seguidores', rotulo: 'Seguidores' },
  { chave: 'live', rotulo: 'Live' },
  { chave: 'cadastrada', rotulo: 'Cadastrada em' },
  { chave: 'comentarios', rotulo: 'Comentários' },
  { chave: 'compartilhamentos', rotulo: 'Compartilhamentos' },
  { chave: 'curtidas', rotulo: 'Curtidas' },
  { chave: 'espectadores_pico', rotulo: 'Espectadores pico' },
  { chave: 'link', rotulo: 'Link da plataforma' },
  { chave: 'observacao', rotulo: 'Observação', esquerda: true },
  { chave: 'situacao', rotulo: 'Situação' },
]
// As que nascem desligadas (a pessoa liga no Layout).
export const COLUNAS_LIVES_DESLIGADAS: ReadonlyArray<ChaveColunaLive> = [
  'cadastrada', 'comentarios', 'compartilhamentos', 'curtidas', 'espectadores_pico',
  'link', 'observacao', 'situacao',
]
// As colunas com "Filtrar" no Layout; Plataforma, Conta e Usuário também na barra (o mesmo filtro).
export const FILTROS_LIVES: ReadonlyArray<ChaveColunaLive> = ['plataforma', 'conta', 'usuario', 'situacao']

// As escondidas guardadas neste navegador; sem nada guardado, as de fábrica.
export function lerColunasOcultasLives(texto: string | null | undefined): ChaveColunaLive[] {
  if (texto == null) return [...COLUNAS_LIVES_DESLIGADAS]
  const validas = new Set<string>(COLUNAS_LIVES.map((c) => c.chave))
  return [...new Set(String(texto).split(',').map((x) => x.trim()).filter((x) => validas.has(x)))] as ChaveColunaLive[]
}

const _PARTES_SP = new Intl.DateTimeFormat('pt-BR', {
  timeZone: 'America/Sao_Paulo', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})
function partesSP(iso: string | null | undefined): Record<string, string> | null {
  if (!iso) return null
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  return Object.fromEntries(_PARTES_SP.formatToParts(d).map((p) => [p.type, p.value]))
}

/** dd/mm/aaaa hh:mm em São Paulo; sem data, "—". */
export function dataHoraSP(iso: string | null | undefined): string {
  const p = partesSP(iso)
  return p ? `${p.day}/${p.month}/${p.year} ${p.hour}:${p.minute}` : VAZIO_LIVE
}

/** O valor do campo de data e hora da janela (aaaa-mm-ddThh:mm, São Paulo); sem data, "". */
export function campoDataHoraSP(iso: string | null | undefined): string {
  const p = partesSP(iso)
  return p ? `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}` : ''
}

/** Tempo (min): a duração em minutos inteiros; gravando sem duração, os minutos até agora. */
export function minutosDaLive(l: Pick<Live, 'duracao_s' | 'status' | 'inicio_em'>, agora: number = Date.now()): number | null {
  if (l.duracao_s != null) return Math.floor(l.duracao_s / 60)
  if (l.status === 'gravando' && l.inicio_em) {
    const ms = agora - new Date(l.inicio_em).getTime()
    return Number.isFinite(ms) ? Math.max(0, Math.floor(ms / 60000)) : null
  }
  return null
}

/** Tempo (min) da janela: do Início ao Fim que estão nela (minutos inteiros); sem os dois, null. */
export function minutosEntre(inicio: string, fim: string): number | null {
  const a = new Date(inicio).getTime()
  const b = new Date(fim).getTime()
  if (!inicio || !fim || !Number.isFinite(a) || !Number.isFinite(b) || b < a) return null
  return Math.floor((b - a) / 60000)
}

/** Número inteiro em pt-BR (1.000); ausente, "—". */
export function inteiroTxt(n: unknown): string {
  return typeof n === 'number' && Number.isFinite(n) ? Math.round(n).toLocaleString('pt-BR') : VAZIO_LIVE
}

/** O número digitado na janela: vazio = null; "1500" ou "1.500" = 1500; outra coisa = NaN. */
export function numeroDaJanela(texto: unknown): number | null {
  const t = String(texto ?? '').trim()
  if (!t) return null
  if (/^\d+$/.test(t) || /^\d{1,3}(\.\d{3})+$/.test(t)) return Number(t.replace(/\./g, ''))
  return Number.NaN
}

/** A Descrição da linha: os produtos escolhidos; a live antiga, o texto de antes. */
export function descricaoDaLive(l: Pick<Live, 'produtos_lista' | 'produtos'>): string {
  const lista = (l.produtos_lista || []).map((p) => p.descricao).filter(Boolean)
  return lista.length ? lista.join(', ') : (l.produtos || '').trim()
}

/** Início mais novo primeiro (sem início: a data do cadastro). */
export function ordenarLives<T extends Pick<Live, 'inicio_em' | 'created_at'>>(lista: readonly T[]): T[] {
  const quando = (l: T) => new Date(l.inicio_em || l.created_at).getTime() || 0
  return [...lista].sort((a, b) => quando(b) - quando(a))
}

function metrica(l: Pick<Live, 'metricas'>, chave: string): number | null {
  const v = (l.metricas as Record<string, unknown> | null)?.[chave]
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

/** O valor de cada coluna: número (Excel como número), texto ou o link. */
export function valorDaColuna(l: Live, chave: ChaveColunaLive, agora: number = Date.now()): string | number | null {
  switch (chave) {
    case 'plataforma': return ROTULO_PLATAFORMA_LIVE[l.plataforma] || l.plataforma
    case 'conta': return l.loja || null
    case 'usuario': return l.created_by_nome || null
    case 'descricao': return descricaoDaLive(l) || null
    case 'inicio': return l.inicio_em ? dataHoraSP(l.inicio_em) : null
    case 'fim': return l.fim_em ? dataHoraSP(l.fim_em) : null
    case 'tempo': return minutosDaLive(l, agora)
    case 'espectadores_media': { const v = metrica(l, 'espectadores_media'); return v == null ? null : Math.round(v) }
    case 'total_espectadores': return metrica(l, 'total_espectadores')
    case 'seguidores': return metrica(l, 'seguidores_ganhos')
    case 'live': return l.link_mega || null
    case 'cadastrada': return dataHoraSP(l.created_at)
    case 'comentarios': return metrica(l, 'comentarios')
    case 'compartilhamentos': return metrica(l, 'compartilhamentos')
    case 'curtidas': return metrica(l, 'curtidas')
    case 'espectadores_pico': return metrica(l, 'espectadores_pico')
    case 'link': return l.link || null
    case 'observacao': return l.observacao || null
    case 'situacao': return ROTULO_STATUS_LIVE[l.status] || l.status
  }
}

/** O texto da célula na tela (e na busca): números 1.000, links "Abrir", vazio "—". */
export function textoDaColuna(l: Live, chave: ChaveColunaLive, agora: number = Date.now()): string {
  const v = valorDaColuna(l, chave, agora)
  if (v == null || v === '') return VAZIO_LIVE
  if (chave === 'live' || chave === 'link') return 'Abrir'
  return typeof v === 'number' ? inteiroTxt(v) : v
}

/** O valor da live no filtro de uma coluna (as caixinhas): a plataforma pelo código. */
export function valorDoFiltroLive(l: Live, chave: ChaveColunaLive): string {
  if (chave === 'plataforma') return l.plataforma
  if (chave === 'situacao') return ROTULO_STATUS_LIVE[l.status] || l.status
  const v = valorDaColuna(l, chave)
  return v == null ? '' : String(v).trim()
}

/** As linhas do Excel: o cabeçalho e as lives, só as colunas dadas (as visíveis, na ordem). */
export function linhasExcelLives(lista: readonly Live[], colunas: ReadonlyArray<{ chave: ChaveColunaLive; rotulo: string }>, agora: number = Date.now()): (string | number | null)[][] {
  return [colunas.map((c) => c.rotulo), ...lista.map((l) => colunas.map((c) => valorDaColuna(l, c.chave, agora)))]
}

export function nomeArquivoExcelLives(hojeIso: string): string {
  return `marketing-lives-${hojeIso}.xlsx`
}

// ---------- fim helpers puros
