// M-726 (Prévia 137, 10/12/2026): Cadastros › Financeiro › Fornecedor e Cliente — o que a tela
// mostra e a máscara do CPF / CNPJ. Sem import (o teste roda a lib solta).
// M-747 (Prévia 142, Parte B, 11/12/2026): o Fornecedor ganha os dados de pagamento — Forma (PIX ou
// Transferência), Chave PIX, Banco, Agência e Conta: 5 colunas depois das de hoje e o bloco "Dados
// de pagamento" da janela. Opcionais no cadastro; "com dados de pagamento" (quem pode receber conta
// a pagar de reembolso, M-750) = CPF/CNPJ e Forma e, além deles, a Chave PIX (PIX) ou Banco, Agência
// e Conta (Transferência). O Cliente não tem estes campos.
// M-972 (Prévia 171, 16/12/2026): cada um tem o seu modelo (Cadastros › Financeiro › Cliente modelo /
// Fornecedor modelo): a coluna "Cliente modelo" / "Fornecedor modelo" logo depois do Nome e o campo
// (lista) abaixo do Nome na janela; "—" = sem modelo (null). A subaba dos modelos é a página
// cadastro-financeiro-modelo.vue (o Excel e a lixeira estão no fim deste arquivo).
// M-1103 (Financeiro passo 3, 18/12/2026, prévias 189/190): Fornecedor e Cliente viraram UM cadastro, o
// Parceiro (/cadastros/financeiro-parceiro, GET /api/financeiro/parceiros da M-1099), e os modelos o
// Parceiro modelo (/cadastros/financeiro-parceiro-modelo, /api/financeiro/parceiro-modelos da M-1100,
// com a Categoria sugerida). O papel ficou só como informação (o servidor não separa mais): todas as
// colunas e a janela são as mesmas para todos — os dados de pagamento também —, mais Empresa do
// grupo, A pagar, A receber e Ativo.

export type Papel = 'fornecedor' | 'cliente'
export type TipoPessoa = 'PJ' | 'PF'
export type FormaPagamento = 'pix' | 'transferencia'

export type Agente = {
  id: string
  // M-1103: só informação (o cadastro de onde veio); vazio no parceiro novo.
  papel?: Papel | null
  nome: string
  tipo_pessoa: TipoPessoa | null
  documento: string | null
  inscricao_estadual: string | null
  endereco: string | null
  email: string | null
  telefone: string | null
  contato: string | null
  // M-747: só o Fornecedor tem (no Cliente vêm vazios).
  forma_pagamento?: FormaPagamento | null
  chave_pix?: string | null
  banco?: string | null
  agencia?: string | null
  conta?: string | null
  com_dados_de_pagamento?: boolean
  // M-972: o modelo (o servidor manda o nome junto; null = sem modelo, "—").
  modelo_id?: string | null
  modelo_nome?: string | null
  // M-1103 (M-1099): Ativo, a Empresa do grupo (id e apelido) e as somas das contas em aberto (texto
  // decimal do servidor, "12.50"; null = nenhuma conta, "—").
  ativo?: boolean
  company_id?: string | null
  empresa_nome?: string | null
  a_pagar?: string | number | null
  a_receber?: string | number | null
}

// M-972: Cliente modelo / Fornecedor modelo. M-1103: o Parceiro modelo (GET
// /api/financeiro/parceiro-modelos), com a Categoria sugerida (id e "Compras › IMPORTADO").
export type Modelo = {
  id: string
  nome: string
  usos?: number
  categoria_id?: string | null
  categoria_nome?: string | null
}

// M-1103: a Empresa do grupo (GET /api/companies: id e apelido) e a categoria da lista do modelo
// (GET /api/financeiro/categorias).
export type Empresa = { id: string, apelido: string }
export type Categoria = { id: string, nome: string, grupo?: string | null, ativa: boolean }

export const VAZIO = '—'

export const FORMAS: ReadonlyArray<{ valor: FormaPagamento, rotulo: string }> = [
  { valor: 'pix', rotulo: 'PIX' },
  { valor: 'transferencia', rotulo: 'Transferência' },
]
export const NOTA_PAGAMENTO = 'Sem estes dados o parceiro não recebe conta a pagar'

export function rotuloForma(forma: FormaPagamento | null | undefined): string {
  return FORMAS.find((f) => f.valor === forma)?.rotulo ?? ''
}

export const TIPOS: ReadonlyArray<{ valor: TipoPessoa, rotulo: string }> = [
  { valor: 'PJ', rotulo: 'Pessoa jurídica' },
  { valor: 'PF', rotulo: 'Pessoa física' },
]

// M-1103: as palavras do cadastro: "Incluir parceiro", "16 parceiros · 0 selecionados".
export const PARCEIRO = { singular: 'parceiro', plural: 'parceiros', titulo: 'Parceiro' } as const

// A sub-aba (o fim do caminho) do Parceiro e do Parceiro modelo; as de antes redirecionam
// (middleware/financeiro-parceiro.global.ts).
export const SUBABA = 'financeiro-parceiro'
export const SUBABA_MODELO = 'financeiro-parceiro-modelo'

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
// M-1103: as 18 do Parceiro, para todos: Nome | Parceiro modelo | Tipo | CPF / CNPJ | Inscrição
// estadual | Endereço | E-mail | Telefone | Contato | Forma de pagamento | Chave PIX | Banco | Agência |
// Conta | Empresa do grupo | A pagar | A receber | Ativo. M-1117 (19/12/2026): "Parceiro modelo" virou
// "Categoria" (a categoria de parceiro); a chave 'modelo' fica (ordem e colunas guardadas seguem iguais).
export const COLUNAS = [
  { chave: 'nome', rotulo: 'Nome' },
  { chave: 'modelo', rotulo: 'Categoria' },
  { chave: 'tipo', rotulo: 'Tipo' },
  { chave: 'documento', rotulo: 'CPF / CNPJ' },
  { chave: 'inscricao_estadual', rotulo: 'Inscrição estadual' },
  { chave: 'endereco', rotulo: 'Endereço' },
  { chave: 'email', rotulo: 'E-mail' },
  { chave: 'telefone', rotulo: 'Telefone' },
  { chave: 'contato', rotulo: 'Contato' },
] as const
// M-747: as 5 do pagamento (M-1103: para todos), depois das de sempre.
export const COLUNAS_PAGAMENTO = [
  { chave: 'forma_pagamento', rotulo: 'Forma de pagamento' },
  { chave: 'chave_pix', rotulo: 'Chave PIX' },
  { chave: 'banco', rotulo: 'Banco' },
  { chave: 'agencia', rotulo: 'Agência' },
  { chave: 'conta', rotulo: 'Conta' },
] as const
// M-1103: as 4 do fim (A pagar e A receber só leitura: a soma das contas em aberto).
export const COLUNAS_PARCEIRO = [
  { chave: 'empresa', rotulo: 'Empresa do grupo' },
  { chave: 'a_pagar', rotulo: 'A pagar' },
  { chave: 'a_receber', rotulo: 'A receber' },
  { chave: 'ativo', rotulo: 'Ativo' },
] as const
export type ChaveColuna = (typeof COLUNAS)[number]['chave'] | (typeof COLUNAS_PAGAMENTO)[number]['chave'] | (typeof COLUNAS_PARCEIRO)[number]['chave']
export type Coluna = { chave: ChaveColuna, rotulo: string }

// O nome do campo e da coluna do modelo. M-1117: a subaba Categoria do Parceiro (era "Parceiro modelo").
export const ROTULO_MODELO = 'Categoria'

// As 18 colunas do Parceiro, na ordem do pedido.
export function colunasDoParceiro(): Coluna[] {
  return [...COLUNAS, ...COLUNAS_PAGAMENTO, ...COLUNAS_PARCEIRO].map((c) => ({ ...c }))
}

// O valor da conta como a tela mostra: 0.000,00 (o servidor manda "1234.5").
const BRL = new Intl.NumberFormat('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export function valorNaTabela(v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === '') return ''
  const n = Number(v)
  return Number.isFinite(n) ? BRL.format(n) : ''
}

export function textoDaColuna(a: Agente, chave: ChaveColuna): string {
  if (chave === 'modelo') return String(a.modelo_nome ?? '').trim()
  if (chave === 'tipo') return rotuloTipo(a.tipo_pessoa)
  if (chave === 'documento') return documentoNaTabela(a)
  if (chave === 'forma_pagamento') return rotuloForma(a.forma_pagamento)
  // M-1103: sem empresa = "Não"; as somas 0.000,00 (sem conta = "—"); Ativo Sim/Não.
  if (chave === 'empresa') return a.company_id ? String(a.empresa_nome ?? '').trim() : 'Não'
  if (chave === 'a_pagar' || chave === 'a_receber') return valorNaTabela(a[chave])
  if (chave === 'ativo') return a.ativo === false ? 'Não' : 'Sim'
  return String(a[chave] ?? '').trim()
}

// O formulário de Incluir/editar → os campos a gravar. Pessoa física não leva Inscrição estadual;
// sem Tipo, nem CPF/CNPJ nem Inscrição.
export type Formulario = {
  nome: string
  // M-972: o id do modelo ('' = "—", sem modelo).
  modelo_id: string
  // M-1103: a Empresa do grupo ('' = "—", nenhuma) e o Ativo (marcado ao incluir).
  company_id: string
  ativo: boolean
  tipo_pessoa: TipoPessoa | null
  documento: string
  inscricao_estadual: string
  endereco: string
  email: string
  telefone: string
  contato: string
  forma_pagamento: FormaPagamento | null
  chave_pix: string
  banco: string
  agencia: string
  conta: string
}

export function formularioVazio(): Formulario {
  return {
    nome: '', modelo_id: '', company_id: '', ativo: true, tipo_pessoa: null, documento: '', inscricao_estadual: '', endereco: '', email: '', telefone: '', contato: '',
    forma_pagamento: null, chave_pix: '', banco: '', agencia: '', conta: '',
  }
}

export function formularioDe(a: Agente): Formulario {
  return {
    nome: a.nome,
    modelo_id: a.modelo_id ?? '',
    company_id: a.company_id ?? '',
    ativo: a.ativo !== false,
    tipo_pessoa: a.tipo_pessoa,
    documento: mascaraDocumento(a.documento, a.tipo_pessoa),
    inscricao_estadual: a.inscricao_estadual ?? '',
    endereco: a.endereco ?? '',
    email: a.email ?? '',
    telefone: a.telefone ?? '',
    contato: a.contato ?? '',
    forma_pagamento: a.forma_pagamento ?? null,
    chave_pix: a.chave_pix ?? '',
    banco: a.banco ?? '',
    agencia: a.agencia ?? '',
    conta: a.conta ?? '',
  }
}

export type Campos = {
  nome: string
  modelo_id: string | null
  company_id?: string | null
  ativo?: boolean
  tipo_pessoa: TipoPessoa | null
  documento: string | null
  inscricao_estadual: string | null
  endereco: string | null
  email: string | null
  telefone: string | null
  contato: string | null
  forma_pagamento?: FormaPagamento | null
  chave_pix?: string | null
  banco?: string | null
  agencia?: string | null
  conta?: string | null
}

// M-747: os 5 do pagamento, já coerentes com a Forma (o campo que não vale vai vazio, como o
// servidor grava): com PIX só a Chave; com Transferência só Banco, Agência e Conta.
export function pagamentoDo(f: Pick<Formulario, 'forma_pagamento' | 'chave_pix' | 'banco' | 'agencia' | 'conta'>) {
  const t = (v: string) => String(v ?? '').trim() || null
  const pix = f.forma_pagamento === 'pix'
  const ted = f.forma_pagamento === 'transferencia'
  return {
    forma_pagamento: f.forma_pagamento ?? null,
    chave_pix: pix ? t(f.chave_pix) : null,
    banco: ted ? t(f.banco) : null,
    agencia: ted ? t(f.agencia) : null,
    conta: ted ? t(f.conta) : null,
  }
}

// A REGRA "com dados de pagamento" (igual à do servidor: FinanceiroAgente.com_dados_de_pagamento).
export function temDadosDePagamento(c: Pick<Campos, 'documento' | 'forma_pagamento' | 'chave_pix' | 'banco' | 'agencia' | 'conta'>): boolean {
  if (!c.documento) return false
  if (c.forma_pagamento === 'pix') return !!c.chave_pix
  if (c.forma_pagamento === 'transferencia') return !!(c.banco && c.agencia && c.conta)
  return false
}

// M-1103: todos levam os dados de pagamento, a Empresa do grupo e o Ativo (o Parceiro é um só).
export function camposDo(f: Formulario): Campos {
  const t = (v: string) => v.trim() || null
  return {
    // M-986: o nome vai sempre em letras minúsculas (o servidor também grava assim, M-985).
    nome: f.nome.trim().toLowerCase(),
    modelo_id: f.modelo_id || null,
    company_id: f.company_id || null,
    ativo: f.ativo !== false,
    tipo_pessoa: f.tipo_pessoa,
    documento: f.tipo_pessoa ? (limparDocumento(f.documento) || null) : null,
    inscricao_estadual: f.tipo_pessoa === 'PJ' ? t(f.inscricao_estadual) : null,
    endereco: t(f.endereco),
    email: t(f.email),
    telefone: t(f.telefone),
    contato: t(f.contato),
    ...pagamentoDo(f),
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

// ── M-972: a subaba do modelo (pages/cadastro-financeiro-modelo.vue). M-1103: o Parceiro modelo ──
// M-1117 (19/12/2026): a subaba Categoria de Cadastros › Financeiro › Parceiro (a categoria de parceiro; a
// de contas é Cadastros › Financeiro › Contas › Categoria). Só os nomes mudam: rota, tabela e chaves ficam.
export const NOME_MODELO_MAX = 60

// "1 categoria · 0 selecionadas" (a barra da lixeira) e "Nenhuma categoria.".
export const PALAVRAS_MODELO = { singular: 'categoria', plural: 'categorias', titulo: ROTULO_MODELO } as const
// A Categoria de contas que a conta do parceiro já traz (era "Categoria sugerida"; o nome novo não confunde
// as duas categorias).
export const ROTULO_SUGERIDA = 'Categoria de contas sugerida'

// "1 parceiro" / "3 parceiros" (o aviso da janela).
export function textoUsos(n: number | null | undefined): string {
  const q = Number(n ?? 0)
  return `${q} ${q === 1 ? PARCEIRO.singular : PARCEIRO.plural}`
}

// O aviso da lixeira: a categoria em uso não sai (o servidor recusa com "Em uso em 3 parceiros.").
export const AVISO_LIXEIRA_MODELO = 'Categoria usada por algum parceiro não sai: troque a categoria deles antes.'

// M-1103: a Categoria sugerida como a tabela mostra ("Compras › IMPORTADO"; sem grupo, só o nome).
export function nomeDaCategoria(c: Pick<Categoria, 'nome' | 'grupo'>): string {
  return c.grupo ? `${c.grupo} › ${c.nome}` : c.nome
}

// A–Z pelo nome, sem diferenciar maiúscula nem acento (como o servidor manda).
const AZ = new Intl.Collator('pt-BR', { sensitivity: 'base' })
export function ordenarModelos<T extends { nome: string }>(lista: ReadonlyArray<T>): T[] {
  return [...lista].sort((a, b) => AZ.compare(a.nome, b.nome))
}
// M-1103: as empresas da Empresa do grupo, A–Z pelo apelido.
export function ordenarEmpresas<T extends { apelido: string }>(lista: ReadonlyArray<T>): T[] {
  return [...lista].sort((a, b) => AZ.compare(a.apelido, b.apelido))
}

// M-1103: a lista da janela do modelo: as categorias ATIVAS, A–Z pelo nome que a tabela mostra; a já
// gravada e depois desativada entra também (para não sumir do campo na edição).
export function opcoesDeCategoria(lista: ReadonlyArray<Categoria>, gravada?: { id?: string | null, nome?: string | null } | null): Array<{ id: string, nome: string }> {
  const ativas = lista.filter((c) => c.ativa).map((c) => ({ id: c.id, nome: nomeDaCategoria(c) }))
  if (gravada?.id && !ativas.some((c) => c.id === gravada.id)) ativas.push({ id: gravada.id, nome: gravada.nome || gravada.id })
  return ordenarModelos(ativas)
}

// O Excel (o .csv dos Cadastros: vírgula, tudo entre aspas, BOM na página): Categoria, Categoria de contas
// sugerida e Em uso (quantos usam), todas as linhas, na ordem da tela (M-1117: os nomes da tela).
export function csvModelos(lista: ReadonlyArray<Modelo>): string {
  return [[ROTULO_MODELO, ROTULO_SUGERIDA, 'Em uso'], ...lista.map((m) => [m.nome, m.categoria_nome ?? '', String(m.usos ?? 0)])]
    .map((l) => l.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(','))
    .join('\n')
}

// "categoria-de-parceiro-2026-12-19.csv" (M-1117; era parceiro-modelo-…).
export function arquivoExcelModelo(hoje: string): string {
  return `categoria-de-parceiro-${hoje}.csv`
}

// A recusa do servidor ("Já existe uma categoria de parceiro com este nome.", "Em uso em 3 parceiros.") ou a frase
// do erro.
export function msgErroModelo(e: any): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object' && !Array.isArray(d) && d.mensagem) return String(d.mensagem)
  if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg).replace(/^Value error, /, '')
  if (typeof d === 'string') return d
  if (d?.code === 'admin_only' || d?.code === 'forbidden') return 'Só administrador.'
  if (d?.code) return String(d.code)
  return e?.message || 'Erro'
}
