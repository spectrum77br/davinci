// A ficha do pedido na Caixa (Atendimento, M-886, 14/12/2026): os tipos do GET
// /api/atendimento/conversas/{id}/ficha (`FichaOut`, schemas/atendimento_painel.py) e as contas
// puras que as abas Pedido e Produto do painel usam. As regras dos botões são as da tela Pedidos
// (erp_local/static/pedidos2-paineis.js): pvPodeAlterar, pvPodeIncluir, pvPodeTirar e pvQueFica.
// Vazio é sempre "—". A máscara do cliente vem pronta do servidor.

// `nome_guardado`: o `nome` sem a reserva (o do destinatário).
export type FichaCliente = { nome: string | null; nome_guardado?: string | null; documento: string | null; conta: string | null; situacao_na_conta: string | null }
export type FichaEndereco = {
  nome: string | null
  cep: string | null
  uf: string | null
  cidade: string | null
  bairro: string | null
  endereco: string | null
  numero: string | null
  complemento: string | null
  telefone: string | null
}
export type FichaProduto = {
  sku: string | null
  nome: string | null
  quantidade: number | null
  valor_total: number | null
  componentes: { sku: string | null; nome: string | null; quantidade: number | null }[]
}
export type FichaTotais = {
  itens: number
  quantidades: number
  produtos: number | null
  frete: number | null
  // Só quem tem Pedidos vê a linha "Frete da plataforma".
  ve_frete_plataforma: boolean
  frete_plataforma: number | null
  desconto: number | null
  total: number | null
}
export type FichaAlteracao = { id: number; data: string | null; hora: string | null; usuario: string | null; texto: string | null }
export type FichaPedido = {
  estado: 'ficha' | 'sem_ficha'
  // Sem ficha: o código do porquê. Com ficha: a frase de por que não dá para alterar os produtos.
  motivo: string | null
  texto: string | null
  // Só no pedido que espera o pagamento (o que o índice da Caixa guarda dele).
  status: string | null
  total: number | null
  criado_em: string | null
  itens_resumo: string | null
  numero: string | null
  numero_loja: string | null
  cliente: FichaCliente | null
  produtos: FichaProduto[]
  totais: FichaTotais | null
  alteracoes: FichaAlteracao[]
  detalhes: { numero_pedido: string | null; data_venda: string | null; numero_loja_virtual: string | null; origem: string | null; situacao: string | null } | null
  transportador: { logistica: string | null; servico: string | null } | null
  endereco: FichaEndereco | null
  adicionais: { guardado_em: string | null; falta: string | null; corrigido: { quem: string | null; quando: string | null; campos: string[] }[] } | null
  pode_alterar: boolean
  aviso_nota: string | null
  pode_incluir: boolean
  pode_tirar: boolean
  pode_tirar_o_unico: boolean
  incluidos: string[]
  estoque: Record<string, { disponivel: number | null; falta: boolean | null }> | null
  pode_alterar_cliente: boolean
}

// Uma linha "rótulo … valor" de um grupo da ficha (AtendimentoFichaGrupo.vue).
export type CampoDaFicha = { rotulo: string; valor: string | number | null | undefined; mono?: boolean; forte?: boolean; vermelho?: boolean }

export const VAZIO = '—'
export const CARREGANDO = 'Carregando…'
export const NAO_LEU = 'Não foi possível ler agora.'

// "2.182,95", sem o R$, como nas tabelas da tela Pedidos.
export function valorDaFicha(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return VAZIO
  return Number(v).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
export function quantidadeDaFicha(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return VAZIO
  return Number(v).toLocaleString('pt-BR', { maximumFractionDigits: 6 })
}
// "14/12/2026, 20:50", no horário de Brasília seja qual for o relógio do computador.
export function dataHoraDaFicha(iso: string | null | undefined): string {
  const d = iso ? new Date(iso) : null
  if (!d || Number.isNaN(d.getTime())) return VAZIO
  return d.toLocaleString('pt-BR', {
    timeZone: 'America/Sao_Paulo', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit',
  })
}

export const mesmoSku = (a: unknown, b: unknown) => String(a ?? '').toLowerCase() === String(b ?? '').toLowerCase()

// Quem pode o quê vem da ficha (`pode_*`); sem o nº do pedido não há rota para chamar.
export const podeAlterar = (f: FichaPedido) => !!f.numero && f.pode_alterar === true
export const podeIncluir = (f: FichaPedido) => podeAlterar(f) && f.pode_incluir === true
export const podeTirar = (f: FichaPedido) => podeAlterar(f)
  && ((f.pode_tirar === true && f.produtos.length >= 2) || (f.pode_tirar_o_unico === true && f.produtos.length === 1))

// O disponível do produto: null = sem leitura (nada depois do código).
export function estoqueDe(f: FichaPedido, sku: string | null): { disponivel: number; falta: boolean } | null {
  const chave = Object.keys(f.estoque || {}).find((k) => mesmoSku(k, sku))
  const e = chave === undefined ? null : f.estoque![chave]
  if (!e || typeof e.falta !== 'boolean' || e.disponivel === null || e.disponivel === undefined) return null
  return { disponivel: Math.max(0, Number(e.disponivel)), falta: e.falta }
}

const foiIncluido = (f: FichaPedido, sku: string | null) => (f.incluidos || []).some((c) => mesmoSku(c, sku))
// Quem recebe o valor do produto tirado: um VENDIDO que fica; o incluído por aqui só se não houver outro.
export function quemFica(f: FichaPedido, sku: string | null): FichaProduto | null {
  const outros = f.produtos.filter((p) => !mesmoSku(p.sku, sku))
  return outros.find((p) => !foiIncluido(f, p.sku)) || outros[0] || null
}
// A pergunta da lixeira, com as palavras da tela Pedidos (pvTirarHtml).
export function textoDeTirar(f: FichaPedido, p: FichaProduto): string {
  const total = valorDaFicha(f.totais?.total)
  const qual = `${p.nome || p.sku} (${p.sku})`
  if (foiIncluido(f, p.sku)) return `${qual} sai do pedido. Ele foi incluído por aqui a 0,01: o total da venda continua ${total}.`
  const fica = quemFica(f, p.sku)
  if (!fica) return `${qual} sai do pedido e o pedido fica sem produto: nada fica reservado nem sai do estoque por ele. O total da venda deixa de ser ${total} e a nota não sai sozinha.`
  return `${qual} sai do pedido. O valor dele (${valorDaFicha(p.valor_total)}) passa para ${fica.nome || fica.sku}: o total da venda e a nota continuam ${total}.`
}

// ─── a aba Cupom (M-887) ────────────────────────────────────────────────────
// `CupomOut` (schemas/atendimento_painel.py): o brinde da oferta do pedido não pago. O mesmo bloco
// da aba Cupom da tela Pedidos (erp_local/static/pedidos2-paineis.js, pvCupomHtml).
export type CupomDoPedido = {
  plataforma: string | null
  pago: boolean
  centro: string | null
  total: number | null
  piso: number | null
  ate: number | null
  nome: string | null
  codigo: string | null
  pedido_criado: string | null
  mensagem: { enviada_em: string | null; texto: string | null } | null
  aguardando_pagamento: boolean
  situacao: string | null
  sem_oferta: boolean
}
const CENTROS: Record<string, string> = { celular: 'Celular', eletro: 'Eletro', mala: 'Mala' }
const SITUACOES_DO_BRINDE: Record<string, string> = { adicionado: 'Adicionado', dispensado: 'Dispensado', expirado: 'Expirado', incerto: 'Incerto' }
// O nome com o artigo, para a frase de quem não avisa o pedido que espera o pagamento.
const QUEM_NAO_AVISA: Record<string, string> = {
  amazon: 'A Amazon', ml: 'O Mercado Livre', magalu: 'O Magalu', carrefour: 'O Carrefour', temu: 'A Temu',
  aliexpress: 'O AliExpress', shein: 'A Shein', netshoes: 'A Netshoes', site: 'O site',
}
const reais = (v: number) => `R$ ${Number(v).toLocaleString('pt-BR', { maximumFractionDigits: 0 })}`
// Abaixo da 1ª faixa vem só o `ate` (299 = "abaixo de R$ 300"); na última, só o `piso`.
export function faixaDoCupom(c: Pick<CupomDoPedido, 'piso' | 'ate'>): string {
  if (c.piso === null) return c.ate === null ? VAZIO : `abaixo de ${reais(c.ate + 1)}`
  return c.ate === null ? `${reais(c.piso)} em diante` : `${reais(c.piso)} a ${reais(c.ate).replace('R$ ', '')}`
}
export const situacaoDoBrinde = (v: string | null | undefined) => (v ? SITUACOES_DO_BRINDE[v] ?? v : VAZIO)
export function brindeDoCupom(c: CupomDoPedido): CampoDaFicha[] {
  return [
    { rotulo: 'Centro de custo', valor: c.centro && (CENTROS[c.centro] ?? c.centro) },
    { rotulo: c.pago ? 'Total da venda' : 'Total do pedido', valor: valorDaFicha(c.total), forte: true },
    { rotulo: 'Faixa', valor: faixaDoCupom(c) },
    { rotulo: 'Brinde', valor: c.nome || 'Sem brinde' },
    ...(c.nome ? [{ rotulo: 'Código', valor: c.codigo, mono: true }] : []),
  ]
}
export function ofertaDoCupom(c: CupomDoPedido): CampoDaFicha[] {
  if (c.sem_oferta) return [{ rotulo: 'Mensagem', valor: null }]
  return [
    { rotulo: 'Pedido criado', valor: dataHoraDaFicha(c.pedido_criado) },
    { rotulo: 'Mensagem enviada', valor: dataHoraDaFicha(c.mensagem?.enviada_em) },
    { rotulo: 'Aguardando pagamento', valor: c.aguardando_pagamento ? 'Sim' : 'Não' },
  ]
}
// Fora da Shopee e do TikTok. O "já chegou pago" só com o pagamento provado: a AliExpress e a Shein
// põem o pedido no sistema antes de receber.
export function semAvisoDePagamento(c: CupomDoPedido): string {
  const quem = QUEM_NAO_AVISA[c.plataforma ?? ''] ?? 'A plataforma'
  return `${quem} não avisa pedido aguardando pagamento${c.pago ? ': este pedido já chegou pago' : ''}.`
}

// ─── "Alterar cliente e endereço" ───────────────────────────────────────────
// Os campos e os rótulos da tela Pedidos (store-sales.js, SALE_EDIT_FIELDS), com a chave da ficha.
export const CAMPOS_DO_COMPRADOR = {
  buyer: [
    { chave: 'name', rotulo: 'Cliente', da: (f: FichaPedido) => f.cliente?.nome_guardado },
    { chave: 'document', rotulo: 'CPF/CNPJ', da: (f: FichaPedido) => f.cliente?.documento },
  ],
  recipient: [
    { chave: 'name', rotulo: 'Nome', da: (f: FichaPedido) => f.endereco?.nome },
    { chave: 'postal_code', rotulo: 'CEP', da: (f: FichaPedido) => f.endereco?.cep },
    { chave: 'state', rotulo: 'UF', da: (f: FichaPedido) => f.endereco?.uf },
    { chave: 'city', rotulo: 'Cidade', da: (f: FichaPedido) => f.endereco?.cidade },
    { chave: 'district', rotulo: 'Bairro', da: (f: FichaPedido) => f.endereco?.bairro },
    { chave: 'street', rotulo: 'Endereço', da: (f: FichaPedido) => f.endereco?.endereco },
    { chave: 'number', rotulo: 'Número', da: (f: FichaPedido) => f.endereco?.numero },
    { chave: 'complement', rotulo: 'Complemento', da: (f: FichaPedido) => f.endereco?.complemento },
    { chave: 'phone', rotulo: 'Telefone', da: (f: FichaPedido) => f.endereco?.telefone },
  ],
} as const
export type LadoDoComprador = keyof typeof CAMPOS_DO_COMPRADOR
export type Comprador = Record<LadoDoComprador, Record<string, string>>

export function compradorDaFicha(f: FichaPedido): Comprador {
  const lado = (l: LadoDoComprador) => Object.fromEntries(CAMPOS_DO_COMPRADOR[l].map((c) => [c.chave, String(c.da(f) ?? '')]))
  return { buyer: lado('buyer'), recipient: lado('recipient') }
}
// Só o que a pessoa mudou vai ao servidor: o resto ele mantém como está guardado.
export function mudancasDoComprador(antes: Comprador, agora: Comprador): Comprador {
  const lado = (l: LadoDoComprador) => Object.fromEntries(Object.entries(agora[l]).filter(([k, v]) => v !== antes[l][k]))
  return { buyer: lado('buyer'), recipient: lado('recipient') }
}

// ─── as gravações ───────────────────────────────────────────────────────────
export function novaChave(): string {
  const c = globalThis.crypto as Crypto | undefined
  return c?.randomUUID ? c.randomUUID() : `f-${Date.now()}-${Math.random().toString(36).slice(2)}`
}
// A frase da recusa é a do servidor; sem ela (a rede caiu), a da tela.
export function fraseDoErro(e: any, padrao: string): string {
  const d = e?.data?.detail
  return d && typeof d === 'object' && typeof d.message === 'string' && d.message ? d.message : padrao
}
