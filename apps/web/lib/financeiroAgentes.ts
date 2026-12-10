// M-726 (Prévia 137, 10/12/2026): Cadastros › Financeiro › Fornecedor e Cliente — o que a tela
// mostra e a máscara do CPF / CNPJ. Sem import (o teste roda a lib solta).

export type Papel = 'fornecedor' | 'cliente'
export type TipoPessoa = 'PJ' | 'PF'

export type Agente = {
  id: string
  papel: Papel
  nome: string
  tipo_pessoa: TipoPessoa | null
  documento: string | null
  inscricao_estadual: string | null
  endereco: string | null
  email: string | null
  telefone: string | null
  contato: string | null
}

export const VAZIO = '—'

export const TIPOS: ReadonlyArray<{ valor: TipoPessoa, rotulo: string }> = [
  { valor: 'PJ', rotulo: 'Pessoa jurídica' },
  { valor: 'PF', rotulo: 'Pessoa física' },
]

// As palavras de cada cadastro: "Incluir fornecedor", "3 fornecedores · 0 selecionados".
export const PALAVRAS: Record<Papel, { singular: string, plural: string, titulo: string }> = {
  fornecedor: { singular: 'fornecedor', plural: 'fornecedores', titulo: 'Fornecedor' },
  cliente: { singular: 'cliente', plural: 'clientes', titulo: 'Cliente' },
}

// A sub-aba (o fim do caminho) de cada cadastro.
export const SUBABA: Record<Papel, string> = {
  fornecedor: 'financeiro-fornecedor',
  cliente: 'financeiro-cliente',
}

export function rotuloTipo(tipo: TipoPessoa | null | undefined): string {
  return TIPOS.find((t) => t.valor === tipo)?.rotulo ?? ''
}

// Só letras e números, em maiúsculas (o CNPJ alfanumérico tem letras nas 12 primeiras posições).
export function limparDocumento(valor: string | null | undefined): string {
  return String(valor ?? '').replace(/[^0-9a-zA-Z]/g, '').toUpperCase()
}

// A máscara enquanto digita: CNPJ 00.000.000/0000-00 (até 14), CPF 000.000.000-00 (até 11, só números).
export function mascaraDocumento(valor: string | null | undefined, tipo: TipoPessoa | null | undefined): string {
  if (tipo === 'PF') {
    const d = limparDocumento(valor).replace(/\D/g, '').slice(0, 11)
    return [d.slice(0, 3), d.slice(3, 6), d.slice(6, 9)].filter(Boolean).join('.') + (d.length > 9 ? `-${d.slice(9)}` : '')
  }
  if (tipo === 'PJ') {
    const d = limparDocumento(valor).slice(0, 14)
    let out = d.slice(0, 2)
    if (d.length > 2) out += `.${d.slice(2, 5)}`
    if (d.length > 5) out += `.${d.slice(5, 8)}`
    if (d.length > 8) out += `/${d.slice(8, 12)}`
    if (d.length > 12) out += `-${d.slice(12)}`
    return out
  }
  return String(valor ?? '')
}

// A coluna CPF / CNPJ: o que existir, com a máscara do tamanho (14 = CNPJ, 11 = CPF).
export function documentoNaTabela(a: Pick<Agente, 'documento' | 'tipo_pessoa'>): string {
  const d = limparDocumento(a.documento)
  if (!d) return ''
  if (d.length === 14) return mascaraDocumento(d, 'PJ')
  if (d.length === 11) return mascaraDocumento(d, 'PF')
  return d
}

// O texto de cada coluna (vazio = '' — a tela mostra "—" e o Filtrar chama de "(em branco)").
export const COLUNAS = [
  { chave: 'nome', rotulo: 'Nome' },
  { chave: 'tipo', rotulo: 'Tipo' },
  { chave: 'documento', rotulo: 'CPF / CNPJ' },
  { chave: 'inscricao_estadual', rotulo: 'Inscrição estadual' },
  { chave: 'endereco', rotulo: 'Endereço' },
  { chave: 'email', rotulo: 'E-mail' },
  { chave: 'telefone', rotulo: 'Telefone' },
  { chave: 'contato', rotulo: 'Contato' },
] as const
export type ChaveColuna = (typeof COLUNAS)[number]['chave']

export function textoDaColuna(a: Agente, chave: ChaveColuna): string {
  if (chave === 'tipo') return rotuloTipo(a.tipo_pessoa)
  if (chave === 'documento') return documentoNaTabela(a)
  return String(a[chave] ?? '').trim()
}

// O formulário de Incluir/editar → os campos a gravar. Pessoa física não leva Inscrição estadual;
// sem Tipo, nem CPF/CNPJ nem Inscrição.
export type Formulario = {
  nome: string
  tipo_pessoa: TipoPessoa | null
  documento: string
  inscricao_estadual: string
  endereco: string
  email: string
  telefone: string
  contato: string
}

export function formularioVazio(): Formulario {
  return { nome: '', tipo_pessoa: null, documento: '', inscricao_estadual: '', endereco: '', email: '', telefone: '', contato: '' }
}

export function formularioDe(a: Agente): Formulario {
  return {
    nome: a.nome,
    tipo_pessoa: a.tipo_pessoa,
    documento: mascaraDocumento(a.documento, a.tipo_pessoa),
    inscricao_estadual: a.inscricao_estadual ?? '',
    endereco: a.endereco ?? '',
    email: a.email ?? '',
    telefone: a.telefone ?? '',
    contato: a.contato ?? '',
  }
}

export type Campos = {
  nome: string
  tipo_pessoa: TipoPessoa | null
  documento: string | null
  inscricao_estadual: string | null
  endereco: string | null
  email: string | null
  telefone: string | null
  contato: string | null
}

export function camposDo(f: Formulario): Campos {
  const t = (v: string) => v.trim() || null
  return {
    nome: f.nome.trim(),
    tipo_pessoa: f.tipo_pessoa,
    documento: f.tipo_pessoa ? (limparDocumento(f.documento) || null) : null,
    inscricao_estadual: f.tipo_pessoa === 'PJ' ? t(f.inscricao_estadual) : null,
    endereco: t(f.endereco),
    email: t(f.email),
    telefone: t(f.telefone),
    contato: t(f.contato),
  }
}

// Só o que mudou vai no PATCH (o resto fica como o servidor tem).
export function mudancas(antes: Campos, depois: Campos): Partial<Campos> {
  const out: Partial<Campos> = {}
  for (const k of Object.keys(depois) as (keyof Campos)[]) {
    if ((antes[k] ?? null) !== (depois[k] ?? null)) (out as any)[k] = depois[k]
  }
  return out
}
