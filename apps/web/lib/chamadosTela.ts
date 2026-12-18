// M-821 (12/12/2026, dono pelo Harry): a tela nova da aba Chamados — sem Concluído, sem Revisão,
// sem cartões e sem meses. As regras da TABELA moram aqui (sem Vue), para a tela e os testes usarem
// a mesma conta:
//  - Status ▾: só Humano, Verificação (18/12/2026), Robô, Plataforma e Encerrado. Os códigos
//    gravados (`status_aba`) não mudam; 'concluido' (fechado de vez, resolvido=True) também
//    aparece como "Encerrado".
//  - As 11 colunas, nesta ordem, sem cores: Pedido marketplace | Plataforma | Conta | Data | Cliente |
//    Situação | Origem | Msgs | Protocolo | Status | Atualização.
//  - Data ▾ (uma escolha: Todas, Hoje, Ontem, 7 dias, 30 dias, Período), o Filtrar do Layout e o
//    Excel — como na Financeiro › Contas e no Resumo do Gerente.
// O servidor (M-819) manda cliente, mensagens_conversa, ultima_acao_quem, conta_nome e
// conta_arquivada; as mensagens (M-821 item 6) trazem `quem` e `na_conversa`.
import { EM_BRANCO, ROTULO_EM_BRANCO, chaveNome, opcoesDeNomes, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import type { CelulaPlanilha } from '~/lib/planilhaXlsx'

// ---------------------------------------------------------------- Status ▾
// 18/12/2026 (Marco: "os do captcha da pra dxar diferet tipo precisa captcha algo assim?
// verificacao ne?"): Verificação — o caso de gente em que o que falta é passar um captcha /
// quebra-cabeça na loja (o servidor manda `verificacao`, services/chamados.py `pede_verificacao`).
export type StatusTela = 'humano' | 'verificacao' | 'robo' | 'plataforma' | 'encerrado'
export const STATUS_TELA: ReadonlyArray<{ valor: StatusTela; rotulo: string; codigos: readonly string[]; dica: string }> = [
  { valor: 'humano', rotulo: 'Humano', codigos: ['analise_humano'], dica: 'o robô não conseguiu — precisa de gente' },
  { valor: 'verificacao', rotulo: 'Verificação', codigos: ['verificacao'], dica: 'captcha ou quebra-cabeça na loja — alguém passa a verificação e o robô segue' },
  { valor: 'robo', rotulo: 'Robô', codigos: ['analise_robo'], dica: 'a IA de Chamado ou o robô têm trabalho aqui (inclusive uma instrução sua)' },
  { valor: 'plataforma', rotulo: 'Plataforma', codigos: ['aguard_plataforma'], dica: 'a bola está com a plataforma' },
  { valor: 'encerrado', rotulo: 'Encerrado', codigos: ['encerrado', 'concluido'], dica: 'a plataforma encerrou o caso, ou ele já foi encerrado de vez' },
]
// A tela abre com todos menos Encerrado; chegando pelo link ?search=, com todos.
export const STATUS_AO_ABRIR: ReadonlyArray<StatusTela> = ['humano', 'verificacao', 'robo', 'plataforma']
// O erro de um envio que falhou é de captcha? (a mesma conta do servidor, para a coluna
// mudar na hora, sem recarregar). "verificação" sozinha não conta: o ML chama de
// "em verificação" a análise dele.
const RE_VERIFICACAO = /captcha|quebra[\s_-]?cabe[çc]a|verifica[çc][ãa]o de seguran[çc]a|c[óo]digo de verifica[çc][ãa]o|n[ãa]o sou (?:um )?rob[ôo]|puzzle/i
export function erroDeVerificacao(erro: string | null | undefined): boolean {
  return RE_VERIFICACAO.test(erro || '')
}
export const STATUS_TODOS: ReadonlyArray<StatusTela> = STATUS_TELA.map((s) => s.valor)

type LinhaStatus = { status_aba?: string | null; resolvido?: boolean | null }

// Em que Status a linha cai. Fechado de vez (resolvido) é sempre Encerrado.
export function statusDaLinha(r: LinhaStatus): StatusTela | null {
  if (r.resolvido) return 'encerrado'
  const codigo = r.status_aba || ''
  return STATUS_TELA.find((s) => s.codigos.includes(codigo))?.valor ?? null
}
export function rotuloStatus(r: LinhaStatus): string {
  const s = statusDaLinha(r)
  return s ? STATUS_TELA.find((x) => x.valor === s)!.rotulo : (r.status_aba || '—')
}
// O que vai ao servidor em `mostrar`: com Encerrado marcado vêm também os fechados de vez.
export function mostrarDoStatus(marcados: ReadonlyArray<string>): 'abertos' | 'todos' {
  return marcados.includes('encerrado') ? 'todos' : 'abertos'
}
// O Status filtra a página carregada quando não estão os 4 marcados (com os 3 do começo, o
// Encerrado ainda aberto — a plataforma encerrou e falta encerrar aqui — fica de fora).
export function statusFiltraNaPagina(marcados: ReadonlyArray<string>): boolean {
  return STATUS_TODOS.some((s) => !marcados.includes(s))
}

// ---------------------------------------------------------------- datas
// dd/mm hh:mm e dd/mm/aaaa hh:mm na hora do navegador (como a tela já fazia).
const dois = (n: number) => String(n).padStart(2, '0')
export function fmtCurto(v: string | null | undefined): string {
  if (!v) return ''
  const d = new Date(v)
  if (Number.isNaN(d.getTime())) return String(v)
  return `${dois(d.getDate())}/${dois(d.getMonth() + 1)} ${dois(d.getHours())}:${dois(d.getMinutes())}`
}
export function fmtDataHora(v: string | null | undefined): string {
  if (!v) return ''
  const d = new Date(v)
  if (Number.isNaN(d.getTime())) return String(v)
  return `${dois(d.getDate())}/${dois(d.getMonth() + 1)}/${d.getFullYear()} ${dois(d.getHours())}:${dois(d.getMinutes())}`
}
// 'AAAA-MM-DD' → 'dd/mm/aaaa'.
export function dataBr(v: string | null | undefined): string {
  if (!v) return ''
  const [a, m, d] = String(v).slice(0, 10).split('-')
  return a && m && d ? `${d}/${m}/${a}` : String(v)
}

// ---------------------------------------------------------------- quem agiu
export const QUEM_ROTULO: Record<string, string> = { plataforma: 'Plataforma', robo: 'Robô', humano: 'Humano' }

type LinhaAtualizacao = { ultima_acao_at?: string | null; ultima_acao_quem?: string | null; status_aba_at?: string | null; resolvido_at?: string | null }
// Coluna Atualização: "dd/mm hh:mm | Robô". Sem ação no caso, a data do fechamento (ou do status).
export function textoAtualizacao(r: LinhaAtualizacao): string {
  if (r.ultima_acao_at) {
    const quem = QUEM_ROTULO[r.ultima_acao_quem || '']
    return quem ? `${fmtCurto(r.ultima_acao_at)} | ${quem}` : fmtCurto(r.ultima_acao_at)
  }
  const quando = r.resolvido_at || r.status_aba_at
  return quando ? fmtCurto(quando) : ''
}

// ---------------------------------------------------------------- a conversa do painel
export type MensagemConversa = {
  id: string
  direcao: string
  tipo?: string
  texto: string
  autor_nome?: string | null
  enviada_at?: string | null
  created_at: string
  quem?: string | null
  na_conversa?: boolean
}
// As falas da conversa (a MESMA regra da coluna Msgs, que o servidor manda em `na_conversa`), a
// mais nova em cima.
export function falasDaConversa<T extends MensagemConversa>(msgs: ReadonlyArray<T>): T[] {
  const quando = (m: T) => new Date(m.enviada_at || m.created_at).getTime() || 0
  return msgs
    .map((m, i) => ({ m, i }))
    .filter(({ m }) => m.na_conversa === true)
    .sort((a, b) => quando(b.m) - quando(a.m) || b.i - a.i)
    .map(({ m }) => m)
}
// "Robô" · "Humano (Ana)" · "Plataforma".
export function rotuloQuemFala(m: MensagemConversa): string {
  if (m.quem === 'humano') {
    const nome = (m.autor_nome || '').trim()
    return nome ? `Humano (${nome})` : 'Humano'
  }
  if (m.quem === 'robo') return 'Robô'
  if (m.quem === 'plataforma') return 'Plataforma'
  return m.direcao === 'recebida' ? 'Plataforma' : (m.autor_nome || '').trim() || '—'
}
export function cabecalhoFala(m: MensagemConversa): string {
  return `${fmtDataHora(m.enviada_at || m.created_at)} | ${rotuloQuemFala(m)}`
}

// ---------------------------------------------------------------- Data ▾
export type EscolhaData = 'todas' | 'hoje' | 'ontem' | 'dias7' | 'dias30' | 'periodo'
export const OPCOES_DATA: ReadonlyArray<{ valor: EscolhaData; rotulo: string }> = [
  { valor: 'todas', rotulo: 'Todas as datas' },
  { valor: 'hoje', rotulo: 'Hoje' },
  { valor: 'ontem', rotulo: 'Ontem' },
  { valor: 'dias7', rotulo: 'Últimos 7 dias' },
  { valor: 'dias30', rotulo: 'Últimos 30 dias' },
  { valor: 'periodo', rotulo: 'Período' },
]
function diasAntes(iso: string, n: number): string {
  const [a, m, d] = iso.split('-').map(Number)
  return new Date(Date.UTC(a, m - 1, d - n)).toISOString().slice(0, 10)
}
// de/até (inclusivos) de cada escolha; "Todas as datas" sem nenhum. "Últimos 7 dias" = hoje e os 6
// de antes. Período com de > até não filtra (a tela avisa).
export function intervaloDaData(escolha: EscolhaData, hoje: string, de: string, ate: string): { de?: string; ate?: string } {
  switch (escolha) {
    case 'hoje': return { de: hoje, ate: hoje }
    case 'ontem': { const o = diasAntes(hoje, 1); return { de: o, ate: o } }
    case 'dias7': return { de: diasAntes(hoje, 6), ate: hoje }
    case 'dias30': return { de: diasAntes(hoje, 29), ate: hoje }
    case 'periodo': return de && ate && de <= ate ? { de, ate } : {}
    default: return {}
  }
}
// A coluna Data do chamado (dia da venda/abertura) dentro do intervalo? Sem intervalo, passa; sem
// data, não passa quando há filtro.
export function passaData(data: string | null | undefined, i: { de?: string; ate?: string }): boolean {
  if (!i.de && !i.ate) return true
  const d = (data || '').slice(0, 10)
  if (!d) return false
  return (!i.de || d >= i.de) && (!i.ate || d <= i.ate)
}

// ---------------------------------------------------------------- as 11 colunas
export type ChaveColuna =
  | 'pedido_marketplace' | 'plataforma' | 'conta' | 'data' | 'cliente' | 'situacao'
  | 'origem' | 'msgs' | 'protocolo' | 'status' | 'atualizacao'
export const COLUNAS: ReadonlyArray<{ chave: ChaveColuna; rotulo: string }> = [
  { chave: 'pedido_marketplace', rotulo: 'Pedido marketplace' },
  { chave: 'plataforma', rotulo: 'Plataforma' },
  { chave: 'conta', rotulo: 'Conta' },
  { chave: 'data', rotulo: 'Data' },
  { chave: 'cliente', rotulo: 'Cliente' },
  { chave: 'situacao', rotulo: 'Situação' },
  { chave: 'origem', rotulo: 'Origem' },
  { chave: 'msgs', rotulo: 'Msgs' },
  { chave: 'protocolo', rotulo: 'Protocolo' },
  { chave: 'status', rotulo: 'Status' },
  { chave: 'atualizacao', rotulo: 'Atualização' },
]

export type LinhaTabela = LinhaStatus & LinhaAtualizacao & {
  pedido_marketplace?: string | null
  plataforma?: string | null
  conta?: string | null
  conta_nome?: string | null
  conta_arquivada?: boolean | null
  data?: string | null
  cliente?: string | null
  status_bling?: string | null
  status_bling_atual?: string | null
  origem?: string | null
  mensagens_conversa?: number | null
  chamado?: string | null
}
// Os nomes que dependem do cadastro (Plataforma) e da lista de origens vêm da tela.
export type Rotulos = { plataforma: (p: string | null | undefined) => string; origem: (o: string | null | undefined) => string }

// O nome da conta: o do cadastro (Cadastros › Contas); sem ele, o gravado no chamado.
export function contaDaLinha(r: LinhaTabela): string {
  return (r.conta_nome || r.conta || '').trim()
}
export function situacaoDaLinha(r: LinhaTabela): string {
  return (r.status_bling_atual || r.status_bling || '').trim()
}

// O texto de cada célula (também o da busca do Filtrar e o do Excel).
export function textoDaColuna(r: LinhaTabela, chave: ChaveColuna, rot: Rotulos): string {
  switch (chave) {
    case 'pedido_marketplace': return (r.pedido_marketplace || '').trim()
    case 'plataforma': return rot.plataforma(r.plataforma)
    case 'conta': return contaDaLinha(r)
    case 'data': return dataBr(r.data)
    case 'cliente': return (r.cliente || '').trim()
    case 'situacao': return situacaoDaLinha(r)
    case 'origem': return rot.origem(r.origem)
    case 'msgs': return String(r.mensagens_conversa ?? 0)
    case 'protocolo': return (r.chamado || '').trim()
    case 'status': return rotuloStatus(r)
    case 'atualizacao': return textoAtualizacao(r)
  }
}

// O valor da caixa do Filtrar: o texto da célula; na Atualização, só QUEM agiu (a hora é de cada
// linha e não serve de filtro).
function chaveDoFiltro(r: LinhaTabela, chave: ChaveColuna, rot: Rotulos): string {
  if (chave === 'atualizacao') return QUEM_ROTULO[r.ultima_acao_quem || ''] || ''
  return chaveNome(textoDaColuna(r, chave, rot))
}

// As caixas de cada coluna: Status na ordem do Status; Data e Msgs na ordem deles; o resto A–Z;
// "(em branco)" no fim.
export function opcoesDaColuna(linhas: ReadonlyArray<LinhaTabela>, chave: ChaveColuna, rot: Rotulos): OpcaoFiltro[] {
  const valores = linhas.map((r) => chaveDoFiltro(r, chave, rot))
  const branco = valores.some((v) => !v)
  const fim = branco ? [{ valor: EM_BRANCO, rotulo: ROTULO_EM_BRANCO }] : []
  if (chave === 'status') {
    const ha = new Set(valores)
    const ordem = STATUS_TELA.map((s) => s.rotulo).filter((s) => ha.has(s))
    const outros = [...ha].filter((v) => v && !ordem.includes(v)).sort()
    return [...[...ordem, ...outros].map((v) => ({ valor: v, rotulo: v })), ...fim]
  }
  if (chave === 'data' || chave === 'msgs') {
    const peso = (v: string) => (chave === 'msgs' ? Number(v) : Number(v.split('/').reverse().join('')))
    const unicos = [...new Set(valores.filter(Boolean))].sort((a, b) => peso(a) - peso(b))
    return [...unicos.map((v) => ({ valor: v, rotulo: v })), ...fim]
  }
  return opcoesDeNomes(valores)
}

// A linha passa no Filtrar da coluna? (`desmarcados` = as caixas desmarcadas; nada = sem filtro.)
export function passaFiltro(r: LinhaTabela, chave: ChaveColuna, desmarcados: ReadonlyArray<string> | undefined, rot: Rotulos): boolean {
  if (!desmarcados?.length) return true
  return !desmarcados.includes(chaveDoFiltro(r, chave, rot) || EM_BRANCO)
}

// ---------------------------------------------------------------- Excel
// As linhas e as colunas como estão na tela (filtros, Layout e ordem). Data como data, Msgs como
// número; a conta arquivada leva "(arquivada)"; vazio = célula vazia.
export function linhasExcel(linhas: ReadonlyArray<LinhaTabela>, colunas: ReadonlyArray<{ chave: ChaveColuna; rotulo: string }>, rot: Rotulos): CelulaPlanilha[][] {
  const out: CelulaPlanilha[][] = [colunas.map((c) => c.rotulo)]
  for (const r of linhas) {
    out.push(colunas.map((c): CelulaPlanilha => {
      if (c.chave === 'data') return r.data ? { data: String(r.data).slice(0, 10) } : null
      if (c.chave === 'msgs') return Number(r.mensagens_conversa ?? 0)
      if (c.chave === 'conta') {
        const nome = contaDaLinha(r)
        return nome ? (r.conta_arquivada ? `${nome} (arquivada)` : nome) : null
      }
      return textoDaColuna(r, c.chave, rot) || null
    }))
  }
  return out
}
export function nomeArquivoExcel(hojeIso: string): string {
  return `chamados-${hojeIso}.xlsx`
}

// Valor do Encerrar digitado do jeito brasileiro (campo de texto: o campo numérico do navegador
// jogava fora a vírgula e "1.234,56" virava R$ 1,23 sem aviso). Aceita "149,90", "149.90",
// "1.234,56", "1234" (e "R$" na frente); vazio → null; qualquer outra coisa (negativo, 3 casas,
// letras) → NaN, e a janela avisa.
export function lerValorDigitado(txt: unknown): number | null {
  const s = String(txt ?? '').replace(/\s/g, '').replace(/^R\$/i, '')
  if (!s) return null
  if (/^\d{1,3}(\.\d{3})+(,\d{1,2})?$/.test(s)) return Number(s.replace(/\./g, '').replace(',', '.'))
  if (/^\d+([.,]\d{1,2})?$/.test(s)) return Number(s.replace(',', '.'))
  return NaN
}
// O valor que já está no chamado, como entra no campo: 79.9 → "79,90".
export function valorParaCampo(n: number): string {
  return n.toFixed(2).replace('.', ',')
}
