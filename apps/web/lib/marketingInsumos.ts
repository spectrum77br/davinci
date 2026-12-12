// M-789 (Prévia 145, 11/12/2026): Cadastros › Marketing › Insumos (pages/cadastro-marketing-insumos.vue)
// e Tipos (pages/cadastro-marketing-tipos.vue). O que é puro (sem tela): as colunas, o texto de cada
// célula, a ordem das linhas, o Excel e o formulário do Incluir/editar. O servidor
// (routers/marketing_insumos.py) é a regra: só administrador, Tipo e Nome obrigatórios, o nome pode
// repetir, o valor aceita vazio, zero e negativo (como a Pagar), Obs até 2000.
import { lerValor } from '~/lib/imobilizado'

export type Tipo = { id: string; nome: string; insumos: number }

export type Insumo = {
  id: string
  tipo_id: string
  tipo: string
  nome: string
  vencimento: string | null
  valor: string | number | null
  obs: string | null
}

export type ChaveColuna = 'tipo' | 'nome' | 'vencimento' | 'valor' | 'obs'
export type Coluna = { chave: ChaveColuna; rotulo: string }

// A ordem do pedido: Tipo, Nome, Vencimento, Valor, Obs.
export const COLUNAS: ReadonlyArray<Coluna> = [
  { chave: 'tipo', rotulo: 'Tipo' },
  { chave: 'nome', rotulo: 'Nome' },
  { chave: 'vencimento', rotulo: 'Vencimento' },
  { chave: 'valor', rotulo: 'Valor' },
  { chave: 'obs', rotulo: 'Obs' },
]
// O Layout filtra só estas (o pedido: "Filtrar em Tipo e Nome").
export const COLUNAS_COM_FILTRO: ReadonlyArray<ChaveColuna> = ['tipo', 'nome']
// O alinhamento de cada coluna (Tipo e Vencimento no centro; Valor à direita; Nome e Obs à esquerda).
export const ALINHAMENTO: Record<ChaveColuna, 'text-left' | 'text-center' | 'text-right'> = {
  tipo: 'text-center',
  nome: 'text-left',
  vencimento: 'text-center',
  valor: 'text-right',
  obs: 'text-left',
}
export const VAZIO = '—'
export const OBS_MAX = 2000
export const NOME_TIPO_MAX = 60
export const NOME_INSUMO_MAX = 120

// "2026-12-18" → "18/12/2026"; vazio → "".
export function dataBr(iso: string | null | undefined): string {
  const m = String(iso ?? '').match(/^(\d{4})-(\d{2})-(\d{2})/)
  return m ? `${m[3]}/${m[2]}/${m[1]}` : ''
}

// 1234.5 → "1.234,50"; zero e negativo como estão ("0,00", "-14,10"); vazio → "".
export function valorBr(v: string | number | null | undefined): string {
  if (v == null || v === '') return ''
  const n = Number(v)
  if (Number.isNaN(n)) return ''
  return n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

// O texto da célula (vazio = ""; a tela mostra "—").
export function textoDaColuna(i: Insumo, chave: ChaveColuna): string {
  switch (chave) {
    case 'tipo': return String(i.tipo ?? '').trim()
    case 'nome': return String(i.nome ?? '').trim()
    case 'vencimento': return dataBr(i.vencimento)
    case 'valor': return valorBr(i.valor)
    case 'obs': return String(i.obs ?? '').trim()
  }
}

export function celula(i: Insumo, chave: ChaveColuna): string {
  return textoDaColuna(i, chave) || VAZIO
}

// A–Z pelo Nome (sem diferenciar maiúscula e acento; o número na ordem); empate pelo Vencimento
// (sem vencimento por último). Devolve uma cópia.
const AZ = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' })
export function ordenarInsumos(lista: ReadonlyArray<Insumo>): Insumo[] {
  return [...lista].sort((a, b) => {
    const n = AZ.compare(a.nome, b.nome)
    if (n) return n
    if (a.vencimento === b.vencimento) return 0
    if (!a.vencimento) return 1
    if (!b.vencimento) return -1
    return a.vencimento < b.vencimento ? -1 : 1
  })
}

export function ordenarTipos<T extends { nome: string }>(lista: ReadonlyArray<T>): T[] {
  return [...lista].sort((a, b) => AZ.compare(a.nome, b.nome))
}

// ── Excel (como o da Redes sociais: .csv com vírgula, tudo entre aspas, BOM para os acentos) ────
// Todas as linhas (com ou sem filtro), na ordem da tela; Vencimento dd/mm/aaaa, Valor 1.234,56 e a
// Obs com as quebras de linha (entre aspas o Excel guarda). Vazio = célula vazia.
export function csvInsumos(lista: ReadonlyArray<Insumo>): string {
  const linhas = [COLUNAS.map((c) => c.rotulo), ...lista.map((i) => COLUNAS.map((c) => textoDaColuna(i, c.chave)))]
  return linhas.map((l) => l.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(',')).join('\n')
}

export function csvTipos(lista: ReadonlyArray<{ nome: string }>): string {
  return [['Nome'], ...lista.map((t) => [t.nome])]
    .map((l) => l.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(','))
    .join('\n')
}

// ── Incluir / editar ──────────────────────────────────────────────────────────────────────────
export type Formulario = { tipo_id: string; nome: string; vencimento: string; valor: string; obs: string }
export type Corpo = { tipo_id: string; nome: string; vencimento: string | null; valor: string | null; obs: string | null }

export function formularioVazio(): Formulario {
  return { tipo_id: '', nome: '', vencimento: '', valor: '', obs: '' }
}

export function formularioDe(i: Insumo): Formulario {
  return {
    tipo_id: i.tipo_id,
    nome: i.nome,
    vencimento: i.vencimento ?? '',
    valor: valorBr(i.valor),
    obs: i.obs ?? '',
  }
}

// O valor digitado ("1.234,56", "0", "-14,10") → "1234.56"; vazio → null. Aceita zero e negativo,
// como a Pagar. Até 12 dígitos antes da vírgula (o servidor guarda numeric(14,2)).
export const VALOR_MAXIMO = 'O valor máximo é R$ 999.999.999.999,99.'
export function valorDigitado(texto: string): { valor: string | null } | { erro: string } {
  if (!texto.trim()) return { valor: null }
  const r = lerValor(texto, true)
  if ('erro' in r) return r
  if (r.valor.replace('-', '').split('.')[0].length > 12) return { erro: VALOR_MAXIMO }
  return { valor: r.valor }
}

// O formulário → o corpo do POST, ou a recusa com a frase para a pessoa.
export function corpoDo(f: Formulario): { corpo: Corpo } | { erro: string } {
  if (!f.tipo_id) return { erro: 'Escolha o Tipo.' }
  if (!f.nome.trim()) return { erro: 'Digite o nome.' }
  if (f.obs.length > OBS_MAX) return { erro: `A Obs vai até ${OBS_MAX.toLocaleString('pt-BR')} caracteres.` }
  const v = valorDigitado(f.valor)
  if ('erro' in v) return v
  return {
    corpo: {
      tipo_id: f.tipo_id,
      nome: f.nome.trim(),
      vencimento: f.vencimento || null,
      valor: v.valor,
      obs: f.obs.trim() || null,
    },
  }
}

// Editar: só o que mudou.
export function mudancas(antes: Formulario, depois: Formulario, corpo: Corpo): Partial<Corpo> {
  const out: Partial<Corpo> = {}
  if (antes.tipo_id !== depois.tipo_id) out.tipo_id = corpo.tipo_id
  if (antes.nome.trim() !== depois.nome.trim()) out.nome = corpo.nome
  if (antes.vencimento !== depois.vencimento) out.vencimento = corpo.vencimento
  if (antes.valor.trim() !== depois.valor.trim()) out.valor = corpo.valor
  if (antes.obs.trim() !== depois.obs.trim()) out.obs = corpo.obs
  return out
}

// A frase do servidor ({ code, mensagem }) ou a do pydantic (422 com lista).
export function msgErro(e: any): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object' && !Array.isArray(d) && d.mensagem) return String(d.mensagem)
  if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg).replace(/^Value error, /, '')
  if (typeof d === 'string') return d
  if (d?.code === 'admin_only' || d?.code === 'forbidden') return 'Só administrador.'
  if (d?.code) return String(d.code)
  return e?.message || 'Erro'
}
