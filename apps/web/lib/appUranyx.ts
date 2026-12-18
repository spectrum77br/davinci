// App Uranyx (06/10/2026): o módulo do DaVinci que cuida do app dos clientes
// Uranyx — catálogo (cópia do site conferida contra o DaVinci), manuais,
// receitas, apps recomendados, contas, "Não fui eu" e a fila do SAC. Desde
// 09/12/2026 também as receitas da máquina Smart Cooking JS6008 (aba Smart
// Cooking, rotas /admin/maquina/*).
//
// As telas chamam /api/app-uranyx/* (a API do DaVinci repassa para /admin/*
// da API do app, mesmos caminhos, com o token da equipe guardado no servidor:
// o navegador nunca vê o token). Contrato em
// app-uranyx/docs/integracao/conteudo-e-catalogo-v1.md, seção 6.
//
// Aqui ficam só os tipos e as funções puras (testadas em
// tests/app-uranyx-catalogo-sfc.cjs); a chamada em si mora em
// composables/useAppUranyx.ts.
import type { RouteTab } from '~/lib/navGroups'

// ─── Abas do módulo ─────────────────────────────────────────────────────────
// Todas só para admin; o resto da trava (APP_URANYX_USUARIOS) é o middleware
// `app-uranyx` e a própria API.
export const TABS_APP_URANYX: RouteTab[] = [
  { to: '/app-uranyx/catalogo', label: 'Catálogo', adminOnly: true },
  { to: '/app-uranyx/excecoes', label: 'Exceções', adminOnly: true },
  { to: '/app-uranyx/receitas', label: 'Receitas', adminOnly: true },
  { to: '/app-uranyx/smart-cooking', label: 'Smart Cooking', adminOnly: true },
  { to: '/app-uranyx/apps', label: 'Apps recomendados', adminOnly: true },
  { to: '/app-uranyx/contas', label: 'Contas', adminOnly: true },
  { to: '/app-uranyx/fila', label: 'Fila do SAC', adminOnly: true },
]

// ─── Tipos (os JSON de /admin/* da API do app) ──────────────────────────────
export type Categoria = 'celular' | 'acessorio' | 'eletrodomestico'
export type OrigemSku = 'site' | 'manual'

export type SkuCatalogo = {
  codigo_base: string
  cor: string | null
  foto_url: string | null
  origem?: OrigemSku
}

export type ProdutoCatalogo = {
  id: string
  nome: string
  categoria: Categoria
  foto_url: string | null
  meses_hardware: number
  meses_software_extra: number
  tem_voltagem: boolean
  logo_uranyx_desde: string | null
  ativo: boolean
  skus: SkuCatalogo[]
  site_produto_id?: number | null
  site_slug?: string | null
  fora_do_site?: boolean
  sincronizado_em?: string | null
  foto_travada?: boolean
  criado_em?: string | null
  atualizado_em?: string | null
}

export type Conflito = { codigo_base: string; produto_site: string; ligado_a: string }

export type RelatorioSync = {
  quando: string | null
  ok: boolean
  erro: string | null
  produtos_site: number
  criados: number
  atualizados: number
  fora_do_site: number
  skus_ligados: number
  conflitos: Conflito[]
  linhas_desconhecidas: string[]
  skus_site_sem_davinci: string[]
  // `false` quando a conferência no DaVinci não rodou nesta cópia (a API do
  // app manda `skus_site_sem_davinci: null`): a lista vazia acima NÃO quer
  // dizer que está tudo certo.
  conferiu_davinci: boolean
  // Produtos do site com formato inválido, que ficaram de fora da cópia
  // (o id do site, ou "#posição" quando nem o id deu para ler).
  produtos_invalidos: string[]
  // Avisos da cópia, na frase da API do app.
  avisos: string[]
}

// Como a API do app manda (servicos/catalogo_copia.py, `Relatorio.json`).
export type RelatorioSyncApi = Partial<Omit<RelatorioSync, 'skus_site_sem_davinci' | 'conferiu_davinci'>> & {
  skus_site_sem_davinci?: string[] | null
  ligada?: boolean
}

// O relatório pode chegar incompleto (cópia que falhou no começo, ou nunca
// rodou: `null`). A tela sempre recebe as listas, mesmo vazias.
export function normalizarRelatorio(r: RelatorioSyncApi | null | undefined): RelatorioSync | null {
  if (!r || typeof r !== 'object') return null
  const n = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : 0)
  const l = <T>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : [])
  return {
    quando: r.quando ?? null,
    ok: r.ok === true,
    erro: r.erro ?? null,
    produtos_site: n(r.produtos_site),
    criados: n(r.criados),
    atualizados: n(r.atualizados),
    fora_do_site: n(r.fora_do_site),
    skus_ligados: n(r.skus_ligados),
    conflitos: l<Conflito>(r.conflitos),
    linhas_desconhecidas: l<string>(r.linhas_desconhecidas),
    skus_site_sem_davinci: l<string>(r.skus_site_sem_davinci),
    // Só o `null` explícito é "não rodou"; campo ausente (relatório antigo ou
    // cópia que falhou antes) fica como estava.
    conferiu_davinci: r.skus_site_sem_davinci !== null,
    produtos_invalidos: l<unknown>(r.produtos_invalidos).map(String),
    avisos: l<unknown>(r.avisos).filter((a): a is string => typeof a === 'string' && !!a.trim()),
  }
}

// O que precisa de alguém no relatório: cada conflito, linha desconhecida,
// SKU sem DaVinci e produto inválido; a conferência no DaVinci que não rodou
// conta 1. Os avisos que a API do app já manda para essas duas últimas
// ("formato inválido", "conferência indisponível") não contam de novo: só
// aviso a mais (um que a tela ainda não conhece) soma.
export function pendenciasRelatorio(r: RelatorioSync | null | undefined): number {
  if (!r) return 0
  const semConferencia = r.conferiu_davinci ? 0 : 1
  const avisosConhecidos = (r.produtos_invalidos.length ? 1 : 0) + semConferencia
  return r.conflitos.length + r.linhas_desconhecidas.length + r.skus_site_sem_davinci.length
    + r.produtos_invalidos.length + semConferencia + Math.max(0, r.avisos.length - avisosConhecidos)
}

// Selo do relatório. Sem `quando` é o relatório vazio que a API do app manda
// quando a cópia nunca rodou (o `erro` diz por quê: ainda não rodou ou está
// desligada): não é falha.
export type SeloRelatorio = 'ok' | 'falhou' | 'nunca_rodou'

export function seloRelatorio(r: Pick<RelatorioSync, 'quando' | 'ok'> | null | undefined): SeloRelatorio {
  if (!r || !r.quando) return 'nunca_rodou'
  return r.ok ? 'ok' : 'falhou'
}

export type SkuSemMapa = {
  codigo_base: string
  quantidade: number
  ultima_venda: string | null
  sku_exemplo: string | null
  descricao_exemplo: string | null
}

export type SkusSemMapa = { dias: number; desde: string; truncado: boolean; itens: SkuSemMapa[] }
export type SkuIgnorado = { codigo_base: string; motivo: string | null; criado_em?: string | null }

export type ArquivoEnviado = { id: string; url: string; mime: string; tamanho: number; nome: string }

export type Manual = {
  id: string
  titulo: string
  arquivo_id?: string
  url?: string | null
  tamanho?: number | null
  ordem: number
  ativo: boolean
  criado_em?: string | null
  atualizado_em?: string | null
}

export type Ajuste = { temperatura_c?: number; tempo_min?: number; funcao?: string }
export type Dificuldade = 'facil' | 'media' | 'dificil'

export type Receita = {
  id: string
  titulo: string
  foto_url: string | null
  youtube_url: string | null
  tempo_min: number
  rendimento: string
  dificuldade: Dificuldade
  ingredientes: string[]
  passos: string[]
  ajuste: Ajuste | null
  tags: string[]
  publicada: boolean
  eletrodomesticos: { id: string; nome: string }[]
  criado_em?: string | null
  atualizado_em?: string | null
}

export type AppRecomendado = {
  id: string
  categoria_id: string
  nome: string
  descricao: string
  icone_url: string
  pacote_android: string
  link_app_store: string | null
  gratis: boolean
  ordem: number
  ativo: boolean
}

export type CategoriaApps = { id: string; nome: string; ordem: number; ativo: boolean; apps: AppRecomendado[] }

export type ChamadoConta = {
  id: string
  protocolo: string | null
  produto_nome: string | null
  categoria: string | null
  estado: string
  enviado_em: string | null
  criado_em: string | null
}

export type Conta = {
  id: string
  nome: string | null
  documento_mascarado: string
  documento_tipo?: string | null
  email: string | null
  celular: string | null
  estado: string
  conta_teste?: boolean
  revisar_integridade?: boolean
  novidades?: boolean
  criado_em: string | null
  email_verificado_em?: string | null
  compra_confirmada_em?: string | null
  excluido_em?: string | null
  sessoes_ativas?: number
  reclamacoes_abertas?: number
  chamados?: { total: number; por_estado: Record<string, number>; ultimos: ChamadoConta[] }
}

export type Acesso = {
  evento: string
  criado_em: string | null
  plataforma: string | null
  app_versao: string | null
  instalacao_id: string | null
  ip: string | null
}

export type ContaResumida = Pick<Conta, 'id' | 'nome' | 'documento_mascarado' | 'email' | 'celular' | 'estado' | 'criado_em'>

export type Reclamacao = {
  id: string
  estado: 'aberta' | 'aceita' | 'recusada'
  prazo: string | null
  prazo_vencido: boolean
  criado_em: string | null
  decidido_em: string | null
  decisao_nota: string | null
  conta_atual: ContaResumida | null
  requerente: Record<string, unknown>
  emails?: Record<string, string>
}

export type ItemFila = {
  id: string
  estado: 'na_fila' | 'enviando' | 'falhou'
  protocolo: string | null
  produto_nome: string | null
  categoria: string | null
  pedido_bling: string | null
  // M-1092 (17/12/2026): o nº do pedido NA PLATAFORMA e o código da loja, que o DaVinci acrescenta
  // no GET da fila (M-1077). Opcionais: sem eles, a tela mostra o pedido_bling.
  pedido_plataforma?: string | null
  plataforma?: string | null
  usuario_id: string | null
  conta_teste: boolean
  tentativas: number
  proxima_tentativa_em: string | null
  ultimo_erro: string | null
  enviado_em: string | null
  criado_em: string | null
  atualizado_em: string | null
  atrasado_24h: boolean
}

// ─── Rótulos ────────────────────────────────────────────────────────────────
export const CATEGORIA_LABEL: Record<Categoria, string> = {
  celular: 'Celular',
  acessorio: 'Acessório',
  eletrodomestico: 'Eletrodoméstico',
}

export const DIFICULDADE_LABEL: Record<Dificuldade, string> = {
  facil: 'Fácil',
  media: 'Média',
  dificil: 'Difícil',
}

export const ESTADO_CONTA_LABEL: Record<string, string> = {
  ativa: 'Ativa',
  congelada: 'Congelada',
  excluida: 'Excluída',
}

export const ESTADO_FILA_LABEL: Record<string, string> = {
  na_fila: 'Na fila',
  enviando: 'Enviando',
  falhou: 'Falhou',
}

export const ESTADO_CHAMADO_LABEL: Record<string, string> = {
  rascunho: 'Rascunho',
  na_fila: 'Na fila',
  enviando: 'Enviando',
  enviado: 'Enviado',
  falhou: 'Falhou',
  descartado: 'Descartado',
}

export const ESTADO_RECLAMACAO_LABEL: Record<string, string> = {
  aberta: 'Aberta',
  aceita: 'Aceita',
  recusada: 'Recusada',
}

// O que aconteceu com cada aviso por e-mail depois da decisão do "Não fui eu".
export const AVISO_EMAIL_LABEL: Record<string, string> = {
  enviado: 'e-mail enviado',
  falhou: 'o e-mail não saiu',
  sem_email: 'sem e-mail cadastrado',
  sem_aviso: 'nada a avisar',
}

export const EVENTO_ACESSO_LABEL: Record<string, string> = {
  login: 'Entrou no app',
  cadastro: 'Criou a conta',
  senha_redefinida: 'Redefiniu a senha',
  senha_trocada: 'Trocou a senha',
  email_trocado: 'Trocou o e-mail',
  email_desfeito: 'Desfez a troca de e-mail',
  conta_excluida: 'Conta excluída',
  reivindicacao: 'Pedido de "Não fui eu"',
  congelada_painel: 'Congelada pela equipe',
  descongelada_painel: 'Descongelada pela equipe',
  descongelada_reclamacao: 'Descongelada (reclamação recusada)',
}

export function rotulo(mapa: Record<string, string>, valor: string | null | undefined): string {
  if (!valor) return '—'
  return mapa[valor] ?? valor.replace(/_/g, ' ')
}

// ─── "Não fui eu": quem pediu ───────────────────────────────────────────────
// O requerente que a API do app guarda (servicos/cadastro.py, `reivindicar`)
// e decifra para o painel (servicos/admin.py, `requerente`): email, celular,
// pedidos_provados (lista), instalacao_id, plataforma, integridade, em (ISO)
// e outros_casos_abertos. É o que a equipe usa para aceitar o pedido (e
// aceitar EXCLUI a conta atual): nada pode sumir da tela. Campo que a tela
// não conhece aparece com o nome cru; lista vira lista.
const REQUERENTE_CAMPOS: [string, string][] = [
  ['email', 'E-mail'],
  ['celular', 'Celular'],
  ['pedidos_provados', 'Pedidos comprovados'],
  ['em', 'Pediu em'],
  ['plataforma', 'Aparelho'],
  ['integridade', 'Integridade do aparelho'],
  ['outros_casos_abertos', 'Outros pedidos para este documento'],
  ['instalacao_id', 'Instalação do app'],
  ['documento', 'CPF/CNPJ'],
  ['cpf', 'CPF'],
  ['cnpj', 'CNPJ'],
  // Dado que não era JSON de objeto (servicos/admin.py guarda assim).
  ['texto', 'Dados'],
  ['valor', 'Dados'],
]

export const PLATAFORMA_LABEL: Record<string, string> = {
  android: 'Android',
  ios: 'iPhone (iOS)',
}

// Níveis do Play Integrity (servicos/integridade.py): o pior dos passos do cadastro.
export const INTEGRIDADE_LABEL: Record<string, string> = {
  ok: 'ok',
  basico: 'só a básica',
  indisponivel: 'não conferida',
  reprovado: 'reprovada',
}

export type CampoRequerente = { chave: string; label: string; valor: string | string[]; alerta: boolean }

function textoDoValor(v: unknown): string {
  if (typeof v === 'string') return v
  if (typeof v === 'boolean') return v ? 'sim' : 'não'
  if (typeof v === 'number') return String(v)
  return JSON.stringify(v)
}

export function camposRequerente(d: Record<string, unknown> | null | undefined): CampoRequerente[] {
  if (!d || typeof d !== 'object' || d.erro === 'nao_decifrado') return []
  const conhecidos = REQUERENTE_CAMPOS.map(([k]) => k)
  const chaves = [
    ...conhecidos.filter((k) => k in d),
    ...Object.keys(d).filter((k) => !conhecidos.includes(k)),
  ]
  const out: CampoRequerente[] = []
  for (const chave of chaves) {
    const v = d[chave]
    if (v === null || v === undefined || v === '') continue
    const label = REQUERENTE_CAMPOS.find(([k]) => k === chave)?.[1] ?? chave.replace(/_/g, ' ')
    let valor: string | string[]
    let alerta = false
    if (Array.isArray(v)) valor = v.filter((x) => x !== null && x !== undefined && x !== '').map(textoDoValor)
    else if (chave === 'em' && typeof v === 'string') valor = dataHora(v)
    else if (chave === 'plataforma' && typeof v === 'string') valor = rotulo(PLATAFORMA_LABEL, v)
    else if (chave === 'integridade' && typeof v === 'string') {
      valor = rotulo(INTEGRIDADE_LABEL, v)
      alerta = v === 'basico' || v === 'reprovado'
    } else if (chave === 'outros_casos_abertos' && typeof v === 'number') {
      valor = v > 0 ? `${v} ${v === 1 ? 'aberto' : 'abertos'} quando pediu` : 'nenhum'
      alerta = v > 0
    } else valor = textoDoValor(v)
    out.push({ chave, label, valor, alerta })
  }
  return out
}

// ─── Erros ──────────────────────────────────────────────────────────────────
// A API do DaVinci devolve o status e o JSON de erro da API do app
// (`{erro, mensagem, campos}`); as travas dela mesma podem vir no formato do
// DaVinci (`{detail: {code}}`). Os dois viram a mesma frase.
export type ErroAppUranyx = {
  codigo: string
  texto: string
  campos: Record<string, string>
  status: number | null
  indisponivel: boolean
  // Sem resposta a tempo (no navegador ou entre o DaVinci e a API do app): numa
  // alteração, ela pode ter sido feita. Nunca dizer "nada foi alterado".
  demorou: boolean
}

export const TEXTO_INDISPONIVEL = 'API do app fora do ar ou não configurada'

// O 503 app_uranyx_indisponivel por tempo esgotado: a frase é a MSG_DEMOROU de
// apps/api/app/services/app_uranyx/repasse.py ("… não respondeu a tempo …").
export function semRespostaATempo(mensagem: string | null | undefined): boolean {
  return /n[ãa]o respondeu a tempo|demorou demais/i.test(mensagem || '')
}

const ERROS_CONHECIDOS: Record<string, string> = {
  app_uranyx_indisponivel: TEXTO_INDISPONIVEL,
  app_uranyx_restrito: 'Só quem está liberado para o App Uranyx pode usar esta tela.',
  arquivo_invalido: 'Arquivo não aceito: use JPG, PNG ou WebP até 5 MB, ou PDF até 25 MB.',
  em_uso: 'Este arquivo ainda está em uso e não pode ser apagado.',
}

const CAMPO_LABEL: Record<string, string> = {
  titulo: 'Título',
  nome: 'Nome',
  foto_url: 'Foto',
  foto_arquivo_id: 'Foto',
  icone_url: 'Ícone',
  icone_arquivo_id: 'Ícone',
  youtube_url: 'Link do YouTube',
  tempo_min: 'Tempo',
  rendimento: 'Rendimento',
  dificuldade: 'Dificuldade',
  ingredientes: 'Ingredientes',
  passos: 'Modo de preparo',
  'ajuste.temperatura_c': 'Ajuste: temperatura',
  'ajuste.tempo_min': 'Ajuste: tempo',
  'ajuste.funcao': 'Ajuste: função',
  tags: 'Tags',
  eletrodomesticos: 'Eletrodomésticos',
  meses_hardware: 'Garantia de hardware',
  meses_software_extra: 'Garantia extra de software',
  logo_uranyx_desde: 'Logo Uranyx desde',
  pacote_android: 'Pacote Android',
  link_app_store: 'Link da App Store',
  descricao: 'Descrição',
  ordem: 'Ordem',
  motivo: 'Motivo',
  codigo_base: 'Código-base',
  documento: 'CPF/CNPJ',
  arquivo: 'Arquivo',
  arquivo_id: 'Arquivo',
  nota: 'Nota',
  // Smart Cooking (receitas da máquina)
  dica_do_chef: 'Dica do chef',
  categoria_id: 'Categoria',
  publicada: 'Publicada',
  ativa: 'Ativa',
  porcoes: 'Porções',
  // Smart Cooking: receitas nossas (contrato 2, seção 6)
  foto: 'Foto principal',
  categorias_extras: 'Outras categorias',
  utensilios: 'Utensílios da receita',
  situacao: 'Situação',
  revisao: 'Revisão',
  idioma: 'Idioma',
  para: 'Idioma de destino',
  device_id: 'MAC da máquina',
  porcao: 'Porção',
}

// Os pedaços do caminho de um campo das porções da receita da máquina
// (`porcoes.0.grupos.1.ingredientes.2.nome`).
const PEDACO_PORCAO: Record<string, string> = {
  porcoes: 'Porção',
  grupos: 'Grupo',
  ingredientes: 'Ingrediente',
  passos: 'Passo',
  nome: 'Nome',
  quantidade: 'Quantidade',
  unidade: 'Unidade',
  descricao: 'Descrição',
}

// Os pedaços do caminho de um campo da receita NOSSA (`porcao.passos.2.temperatura`,
// contrato 2, seção 5.1): uma porção só, índices a partir de 0. Com índice,
// o singular ("Passo 3"); sem, o nome da lista.
const PEDACO_LOCAL_COM_INDICE: Record<string, string> = {
  grupos: 'Grupo',
  ingredientes: 'Ingrediente',
  passos: 'Passo',
  categorias_extras: 'Outra categoria',
  utensilios: 'Utensílio',
}
const PEDACO_LOCAL: Record<string, string> = {
  porcao: 'Porção',
  grupos: 'Grupos de ingredientes',
  ingredientes: 'Ingredientes',
  passos: 'Passos',
  nome: 'Nome',
  quantidade: 'Quantidade',
  unidade: 'Unidade',
  instrucao: 'Instrução',
  preparo_min: 'Preparo',
  cozimento_min: 'Cozimento',
  calorias: 'Calorias',
  proteinas: 'Proteínas',
  carboidratos: 'Carboidratos',
  gorduras: 'Gorduras',
  descricao: 'Descrição',
  modo: 'Modo',
  tempo_s: 'Tempo',
  temperatura: 'Temperatura',
  velocidade: 'Velocidade',
  utensilio_id: 'Utensílio',
  foto: 'Foto',
  ingrediente_id: 'Ingrediente do catálogo',
  categoria_id: 'Categoria',
}

// `porcao.passos.2.temperatura` → "Passo 3 › Temperatura" (a tela soma 1 ao
// índice); `porcao.quantidade` → "Porção › Quantidade".
function rotuloCampoLocal(campo: string): string {
  const p = campo.split('.')
  const out: string[] = []
  for (let i = 0; i < p.length; i++) {
    if (/^\d+$/.test(p[i + 1] ?? '')) {
      out.push(`${PEDACO_LOCAL_COM_INDICE[p[i]] ?? PEDACO_LOCAL[p[i]] ?? p[i]} ${Number(p[i + 1]) + 1}`)
      i++
    } else out.push(PEDACO_LOCAL[p[i]] ?? p[i])
  }
  // "Porção › Passo 3 › Tempo": a porção é uma só, fica só o passo.
  if (out.length > 1 && /^(Grupo|Passo) \d/.test(out[1])) out.shift()
  return out.join(' › ')
}

export function campoLabel(campo: string): string {
  if (CAMPO_LABEL[campo]) return CAMPO_LABEL[campo]
  if (/^porcao\./.test(campo)) return rotuloCampoLocal(campo)
  // `porcoes.0.passos.2.descricao` → "Porção 1 › Passo 3 › Descrição"
  if (/^porcoes\.\d/.test(campo)) {
    const p = campo.split('.')
    const out: string[] = []
    for (let i = 0; i < p.length; i++) {
      const rotuloPedaco = PEDACO_PORCAO[p[i]] ?? p[i]
      if (/^\d+$/.test(p[i + 1] ?? '')) {
        out.push(`${rotuloPedaco} ${Number(p[i + 1]) + 1}`)
        i++
      } else out.push(rotuloPedaco)
    }
    return out.join(' › ')
  }
  // `ingredientes.3` → "Ingredientes (item 4)"
  const m = campo.match(/^(.+)\.(\d+)$/)
  if (m && CAMPO_LABEL[m[1]]) return `${CAMPO_LABEL[m[1]]} (item ${Number(m[2]) + 1})`
  return campo
}

function statusDe(e: any): number | null {
  const st = e?.status ?? e?.statusCode ?? e?.response?.status
  return typeof st === 'number' && st > 0 ? st : null
}

function textoOuVazio(v: unknown): string {
  return typeof v === 'string' ? v.trim() : ''
}

// Pedido sem resposta porque o tempo acabou (o `$fetch` cancela com
// TimeoutError; a mensagem crua fala em "timeout"/"timed out").
function tempoEsgotado(e: any): boolean {
  return e?.name === 'TimeoutError' || e?.cause?.name === 'TimeoutError' || /time(d)? ?out/i.test(String(e?.message ?? ''))
}

// O método do pedido que falhou: o FetchError do `$fetch` traz as `options`
// e começa a mensagem com "[POST] …".
function metodoDe(e: any): string {
  const m = e?.options?.method ?? (String(e?.message ?? '').match(/^\[([A-Za-z]+)\]/) || [])[1]
  return typeof m === 'string' && m ? m.toUpperCase() : 'GET'
}

export function erroAppUranyx(e: any, padrao = 'Não deu certo'): ErroAppUranyx {
  const status = statusDe(e)
  const data = e?.data
  const detail = data && typeof data === 'object' ? data.detail : undefined
  // O corpo do erro: o da API do app (`{erro, mensagem}`) ou o do DaVinci (`{detail: {...}}`).
  const corpo: any = detail && typeof detail === 'object' && !Array.isArray(detail) ? detail : data
  const campos: Record<string, string> = {}

  let codigo = ''
  let mensagem = ''
  if (corpo && typeof corpo === 'object') {
    codigo = textoOuVazio(corpo.erro) || textoOuVazio(corpo.code)
    // `message` só vale dentro do `detail` do DaVinci. Solto no corpo é o erro
    // do proxy do Nuxt sem a API atrás ("Bad Gateway", "Dev server is
    // unavailable."): texto técnico, cai na frase pelo status.
    mensagem = textoOuVazio(corpo.mensagem) || (corpo === detail ? textoOuVazio(corpo.message) : '')
    if (corpo.campos && typeof corpo.campos === 'object') {
      for (const [k, v] of Object.entries(corpo.campos)) campos[k] = String(v)
    }
  }
  if (typeof detail === 'string') codigo = codigo || detail
  // 422 do próprio DaVinci (Pydantic): [{loc, msg}].
  if (Array.isArray(detail)) {
    for (const x of detail) {
      const loc = Array.isArray(x?.loc) ? x.loc.filter((p: unknown) => p !== 'body' && p !== 'query' && p !== 'path') : []
      campos[loc.join('.') || 'corpo'] = String(x?.msg || 'Valor inválido').replace(/^Value error,\s*/i, '')
    }
    codigo = codigo || 'validacao'
  }

  const indisponivel = codigo === 'app_uranyx_indisponivel'
  const semResposta = !status && tempoEsgotado(e)
  const demorou = semResposta || (indisponivel && semRespostaATempo(mensagem))
  let texto: string
  // A frase da API do DaVinci diz o porquê (fora do ar, sem configuração, ou
  // "não respondeu a tempo… confira se ela foi feita antes de repetir").
  if (indisponivel) texto = mensagem || TEXTO_INDISPONIVEL
  else if (ERROS_CONHECIDOS[codigo] && !mensagem) texto = ERROS_CONHECIDOS[codigo]
  else if (mensagem) texto = mensagem
  else if (status === 404 && (codigo === 'Not Found' || !codigo)) {
    // O 404 seco do FastAPI: a rota não existe na API do DaVinci que está no ar.
    texto = 'A API do DaVinci ainda não tem esta parte do App Uranyx (falta subir a versão nova).'
  } else if (status === 401) texto = 'Sua sessão do DaVinci terminou. Entre de novo.'
  else if (status === 403) texto = 'Sem permissão para isso.'
  // Sem status: o pedido nem teve resposta (sem internet, fetch que falhou,
  // tempo esgotado). Nunca o texto cru ("Failed to fetch", "FetchError: …").
  // Numa alteração sem resposta, ela pode ter sido feita: conferir antes de repetir.
  else if (semResposta && metodoDe(e) !== 'GET') {
    texto = `${padrao}: o servidor demorou demais para responder e a alteração pode ter sido feita. Confira antes de repetir.`
  } else if (semResposta) texto = `${padrao}: o servidor demorou demais para responder. Tente de novo.`
  else if (!status) texto = `${padrao}: sem conexão com o servidor. Confira a internet e tente de novo.`
  else if (status >= 500) texto = `${padrao}: o servidor respondeu com erro (${status}). Tente de novo em instantes.`
  else texto = padrao
  return { codigo, texto, campos, status, indisponivel, demorou }
}

// Uma linha por campo com problema ("Título: Muito curto"), para toast e caixas de erro.
export function linhasDoErro(er: Pick<ErroAppUranyx, 'campos'>): string[] {
  return Object.entries(er.campos).map(([k, v]) => `${campoLabel(k)}: ${v}`)
}

// ─── Caminhos ───────────────────────────────────────────────────────────────
// O código-base vai no caminho codificado: pode ter espaço, acento ou barra
// ("kit promo 01", "dg300/azul"), como veio do Bling.
export function codigoNoCaminho(codigo: string): string {
  return encodeURIComponent(codigo)
}

// ─── Arquivos ───────────────────────────────────────────────────────────────
// Os mesmos limites da API do app (ela decide o tipo pelos bytes; aqui é só
// para não subir 30 MB e receber um 422).
export const FOTO_MAX_BYTES = 5 * 1024 * 1024
export const PDF_MAX_BYTES = 25 * 1024 * 1024
export const FOTO_TIPOS = ['image/jpeg', 'image/png', 'image/webp']
export const FOTO_LADO_MAX = 1600
export const FOTO_QUALIDADE = 0.8

export function problemaFoto(f: { size: number; type: string }, comprimir = false): string | null {
  if (f.type && !FOTO_TIPOS.includes(f.type)) return 'Use uma foto JPG, PNG ou WebP.'
  // Foto que vai ser comprimida aqui pode chegar grande (a do celular tem 8 MB).
  if (!comprimir && f.size > FOTO_MAX_BYTES) return 'A foto passa de 5 MB. Escolha uma menor.'
  return null
}

export function problemaPdf(f: { size: number; type: string; name: string }): string | null {
  const ehPdf = f.type === 'application/pdf' || (!f.type && /\.pdf$/i.test(f.name))
  if (!ehPdf) return 'O manual precisa ser um PDF.'
  if (f.size > PDF_MAX_BYTES) return 'O PDF passa de 25 MB. Reduza o arquivo e tente de novo.'
  return null
}

// Tamanho final da foto: o lado maior vira no máximo `max`, sem aumentar.
export function dimensoesReduzidas(largura: number, altura: number, max = FOTO_LADO_MAX): { largura: number; altura: number } {
  if (!(largura > 0) || !(altura > 0)) return { largura: 0, altura: 0 }
  const fator = Math.min(1, max / Math.max(largura, altura))
  return {
    largura: Math.max(1, Math.round(largura * fator)),
    altura: Math.max(1, Math.round(altura * fator)),
  }
}

export function nomeJpg(nome: string): string {
  const base = (nome || 'foto').replace(/\.[^./\\]+$/, '').trim() || 'foto'
  return `${base}.jpg`
}

// Título do manual a partir do nome do arquivo ("Manual A17 Pro.pdf" → "Manual A17 Pro").
export function tituloDoArquivo(nome: string): string {
  const t = (nome || '').replace(/\.pdf$/i, '').replace(/[_]+/g, ' ').replace(/\s+/g, ' ').trim()
  return (t || 'Manual').slice(0, 80)
}

export function formatarTamanho(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes)) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / (1024 * 1024)).toLocaleString('pt-BR', { maximumFractionDigits: 1 })} MB`
}

// Foto do celular para JPEG de no máximo 1600 px e qualidade 0,8 (só no
// navegador). O fundo branco evita que o PNG transparente vire preto.
export async function comprimirFoto(arquivo: File, max = FOTO_LADO_MAX, qualidade = FOTO_QUALIDADE): Promise<File> {
  const url = URL.createObjectURL(arquivo)
  try {
    const img = await new Promise<HTMLImageElement>((ok, falha) => {
      const i = new Image()
      i.onload = () => ok(i)
      i.onerror = () => falha(new Error('Não deu para abrir esta foto.'))
      i.src = url
    })
    const { largura, altura } = dimensoesReduzidas(img.naturalWidth, img.naturalHeight, max)
    if (!largura || !altura) throw new Error('Não deu para abrir esta foto.')
    const canvas = document.createElement('canvas')
    canvas.width = largura
    canvas.height = altura
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('O navegador não conseguiu reduzir a foto.')
    ctx.fillStyle = '#ffffff'
    ctx.fillRect(0, 0, largura, altura)
    ctx.drawImage(img, 0, 0, largura, altura)
    const blob = await new Promise<Blob | null>((ok) => canvas.toBlob(ok, 'image/jpeg', qualidade))
    if (!blob) throw new Error('O navegador não conseguiu reduzir a foto.')
    return new File([blob], nomeJpg(arquivo.name), { type: 'image/jpeg' })
  } finally {
    URL.revokeObjectURL(url)
  }
}

// ─── Formulários ────────────────────────────────────────────────────────────
// Lista "um por linha" (ingredientes, passos) → itens sem vazios.
export function linhasParaLista(texto: string): string[] {
  return (texto || '').split('\n').map((s) => s.trim()).filter(Boolean)
}

export function listaParaLinhas(lista: string[] | null | undefined): string {
  return (lista ?? []).join('\n')
}

// Tags separadas por vírgula → minúsculas, sem repetir (a API faz o mesmo).
export function tagsDoTexto(texto: string): string[] {
  const out: string[] = []
  for (const t of (texto || '').split(',')) {
    const v = t.trim().toLowerCase()
    if (v && !out.includes(v)) out.push(v)
  }
  return out
}

const HOSTS_YOUTUBE = ['youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be']

export function youtubeValido(url: string): boolean {
  try {
    const u = new URL((url || '').trim())
    return u.protocol === 'https:' && HOSTS_YOUTUBE.includes(u.hostname.toLowerCase())
  } catch {
    return false
  }
}

export function httpsValido(url: string): boolean {
  try {
    const u = new URL((url || '').trim())
    return u.protocol === 'https:' && !!u.hostname
  } catch {
    return false
  }
}

// Mesmo padrão da API (`_PACOTE` em rotas/admin.py): com.empresa.app
export const PACOTE_ANDROID = /^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$/

export function linkPlayStore(pacote: string): string {
  return `https://play.google.com/store/apps/details?id=${encodeURIComponent(pacote)}`
}

// Inteiro dentro da faixa, ou null (campo vazio ou fora da faixa).
export function inteiroOuNull(v: unknown, min: number, max: number): number | null {
  if (v === '' || v == null) return null
  const n = typeof v === 'number' ? v : Number(String(v).trim().replace(',', '.'))
  if (!Number.isInteger(n) || n < min || n > max) return null
  return n
}

// CPF/CNPJ como a API quer: sem pontuação, letras maiúsculas (CNPJ alfanumérico).
export function documentoLimpo(v: string): string {
  return (v || '').replace(/[^0-9A-Za-z]/g, '').toUpperCase()
}

// Só os campos que mudaram (PATCH): campo novo da API que ainda não subiu não
// vai junto à toa (a API recusa campo que não conhece).
export function diferencas<T extends Record<string, unknown>>(antes: Partial<T>, depois: T): Partial<T> {
  const out: Partial<T> = {}
  for (const k of Object.keys(depois) as (keyof T)[]) {
    const a = antes[k] ?? null
    const d = depois[k] ?? null
    if (JSON.stringify(a) !== JSON.stringify(d)) out[k] = depois[k]
  }
  return out
}

// ─── Datas ──────────────────────────────────────────────────────────────────
const BRT = 'America/Sao_Paulo'

export function dataHora(v: string | null | undefined): string {
  if (!v) return '—'
  const d = new Date(v)
  if (Number.isNaN(d.getTime())) return v
  return d.toLocaleString('pt-BR', { timeZone: BRT, day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' })
}

// `AAAA-MM-DD` → `DD/MM/AAAA` sem passar por fuso (é data, não hora).
export function dataCurta(v: string | null | undefined): string {
  if (!v) return '—'
  const m = v.match(/^(\d{4})-(\d{2})-(\d{2})/)
  return m ? `${m[3]}/${m[2]}/${m[1]}` : v
}

export function garantiaTexto(p: Pick<ProdutoCatalogo, 'meses_hardware' | 'meses_software_extra'>): string {
  const hw = `${p.meses_hardware} ${p.meses_hardware === 1 ? 'mês' : 'meses'}`
  return p.meses_software_extra > 0 ? `${hw} + ${p.meses_software_extra} de software` : hw
}

// ─── Smart Cooking JS6008 (09/12/2026) ──────────────────────────────────────
// As receitas que o servidor IoT próprio (iot.uranyx.com.br) serve à máquina
// Smart Cooking, copiadas do fornecedor para o banco da API do app. Rotas
// /admin/maquina/* da API do app (contrato do Smart Cooking, seção 5). Cada
// receita existe por (id, idioma). O pt-BR não existe no fornecedor (a máquina
// recua do pt-BR para o pt-PT): nasce aqui, no "Traduzir para pt-BR". Só os
// TEXTOS mudam no painel; os parâmetros de cozimento (tempo, temperatura,
// velocidade) não se editam. Mas a primeira edição (ou a tradução) copia a
// receita INTEIRA, parâmetros inclusive: dali em diante a máquina recebe essa
// cópia e a sincronização com o fornecedor só atualiza a dele. Se lá mudar
// depois, a API do app avisa com `mudou_no_fornecedor`.
// Desde o contrato 2 (09/12/2026) também se CRIAM receitas nossas (ids 20000 a
// 32767, `origem` 'local', `editavel`), editadas por inteiro na página
// /app-uranyx/maquina-receita/<id>; cada linha tem uma situação (rascunho, teste
// ou publicada) e a foto principal da do fornecedor pode ser trocada pela nossa.
export type IdiomaMaquina = 'pt-BR' | 'pt-PT' | 'en-US' | 'es-ES'

export const IDIOMAS_MAQUINA: IdiomaMaquina[] = ['pt-BR', 'pt-PT', 'en-US', 'es-ES']

export const IDIOMA_MAQUINA_LABEL: Record<string, string> = {
  'pt-BR': 'Português (Brasil)',
  'pt-PT': 'Português (Portugal)',
  'en-US': 'Inglês (EUA)',
  'es-ES': 'Espanhol (Espanha)',
}

// A aba abre no pt-PT: é onde estão as receitas do fornecedor (179 em 09/12);
// as de pt-BR são as traduções feitas aqui.
export const IDIOMA_MAQUINA_PADRAO: IdiomaMaquina = 'pt-PT'

// O recuo de idioma do servidor IoT (IOT_IDIOMAS_RECUO na API do app; o resumo
// traz o que vale lá). A máquina em pt-BR recebe o pt-PT do que não tem pt-BR,
// receita e categoria.
export const RECUO_IDIOMA_MAQUINA_PADRAO: Record<string, string[]> = { 'pt-BR': ['pt-PT'] }

// O idioma e os de recuo, sem repetir: pt-BR → [pt-BR, pt-PT]. Com a
// `preferencia` (IOT_IDIOMAS_PREFERENCIA, contrato 2, seção 4), a cadeia que a
// MÁQUINA usa: pt-PT → [pt-BR, pt-PT]. O painel (nomes de categoria nas listas,
// `carregarCategoriasMaquina`) continua sem ela, como a API do app; o 3º
// parâmetro só serve para a tela explicar o que a máquina vê.
export function cadeiaIdiomaMaquina(
  idioma: string,
  recuo?: Record<string, string[]> | null,
  preferencia?: Record<string, string[]> | null,
): string[] {
  const r = recuo ?? RECUO_IDIOMA_MAQUINA_PADRAO
  const p = preferencia ?? {}
  return [...new Set([
    ...(Array.isArray(p[idioma]) ? p[idioma] : []),
    idioma,
    ...(Array.isArray(r[idioma]) ? r[idioma] : []),
  ])]
}

// O `language` que a máquina vê no item e no envelope (contrato 2, seção 4): o
// PEDIDO quando a linha servida é a preferida dele (pt-PT recebe a pt-BR
// marcada "pt-PT"); senão, o idioma da linha.
export function rotuloIdiomaServido(pedido: string, linha: string, preferencia?: Record<string, string[]> | null): string {
  const p = preferencia?.[pedido]
  return Array.isArray(p) && p.includes(linha) ? pedido : linha
}

// Publicadas e ocultas como a API do app conta (resumo e `situacao=`): a que
// sumiu do fornecedor não vai para a máquina, mesmo marcada como publicada.
// `mudou_no_fornecedor` só existe aqui (a lista é filtrada na tela). Desde o
// contrato 2: as nossas (`editavel`), as em teste e os rascunhos (pela
// `situacao` da linha; uma em teste conta em "Ocultas", como na API).
export type SituacaoReceitaMaquina =
  | 'publicadas' | 'ocultas' | 'em_teste' | 'rascunho' | 'nossas' | 'editadas' | 'mudou_no_fornecedor'

export const SITUACAO_RECEITA_MAQUINA_LABEL: Record<SituacaoReceitaMaquina, string> = {
  publicadas: 'Publicadas',
  ocultas: 'Ocultas',
  em_teste: 'Em teste',
  rascunho: 'Rascunho',
  nossas: 'Nossas receitas',
  editadas: 'Editadas aqui',
  mudou_no_fornecedor: 'Mudaram no fornecedor',
}

// `em_teste` e `locais` (linhas `origem='local'`) desde o contrato 2.
export type IdiomaResumoMaquina = {
  idioma: string
  receitas: number
  publicadas: number
  editadas: number
  em_teste: number
  locais: number
}

export type SincronizacaoMaquina = {
  id: number | string
  inicio: string | null
  fim: string | null
  situacao: string
  resumo: unknown
  erro?: string | null
}

export type MaquinaVista = { device_id: string; ultima_chamada: string | null; chamadas: number }

export type ResumoMaquina = {
  idiomas: IdiomaResumoMaquina[]
  categorias: number
  ultima_sincronizacao: SincronizacaoMaquina | null
  // As rotas da máquina que o nosso servidor responde do banco (IOT_ROTAS_LOCAIS);
  // vazia = tudo repassado ao fornecedor.
  rotas_locais: string[]
  maquinas_7d: MaquinaVista[]
  url_publica: string | null
  // O recuo de idioma que vale no servidor IoT (`cadeiaIdiomaMaquina`).
  idiomas_recuo: Record<string, string[]>
  // Contrato 2: a preferência da máquina (IOT_IDIOMAS_PREFERENCIA, `{"pt-PT":
  // ["pt-BR"]}`: o pedido pt-PT recebe a versão pt-BR), os idiomas em que se
  // cria receita nossa, quantas máquinas de teste há e se as rotas que levam
  // receita nossa à máquina estão ligadas (`recipe/categories` E o grupo das
  // receitas em IOT_ROTAS_LOCAIS, seção 7.0).
  idiomas_preferencia: Record<string, string[]>
  idiomas_receita_local: string[]
  maquinas_teste: number
  rotas_receitas_locais: boolean
}

export type CategoriaMaquina = {
  id: number
  idioma: string
  nome: string
  ordem: number
  ativa: boolean
  editada: boolean
  origem?: string | null
  nome_fornecedor?: string | null
  // Saiu da lista do fornecedor: a máquina não a mostra mais.
  sumiu?: boolean
  // Quantas receitas do idioma estão nela (todas as categorias de cada receita).
  receitas?: number
}

export type ReceitaMaquinaResumo = {
  id: number
  idioma: string
  nome: string
  categoria_id: number | null
  categoria_nome: string | null
  // Todas as categorias em que a máquina mostra a receita (a principal e as
  // outras em que o fornecedor a lista).
  categorias?: number[]
  dificuldade: string | null
  // Caminho relativo da imagem espelhada (`uploads/20260815/x.jpg`): a tela
  // pede pela rota maquina/arquivo/<caminho> (`urlArquivoMaquina`).
  imagem: string | null
  publicada: boolean
  editada: boolean
  // De onde veio esta versão: do fornecedor, ou daqui (tradução/criação). A do
  // fornecedor não se apaga, só se oculta (publicada = false).
  origem: string | null
  idiomas: string[]
  atualizado_em: string | null
  // Sumiu do fornecedor (na tradução: a de origem sumiu). A máquina não recebe
  // mais, mesmo com `publicada`.
  sumiu?: boolean
  // Editada aqui (ou traduzida) e o fornecedor mudou a receita depois: a
  // máquina continua com a cópia daqui, parâmetros de cozimento inclusive.
  mudou_no_fornecedor?: boolean
  versao?: number | null
  // Contrato 2 (API do app nova; a antiga não manda): a situação da linha, se é
  // receita nossa (edita-se por inteiro no editor), a revisão (trava das
  // mudanças de situação e de foto) e se a foto principal é a nossa.
  situacao?: SituacaoLinhaMaquina
  editavel?: boolean
  revisao?: number
  foto_trocada?: boolean
}

export type IngredienteMaquina = { nome: string; quantidade: string; unidade: string }
export type GrupoMaquina = { nome: string; ingredientes: IngredienteMaquina[] }
export type PassoMaquina = {
  numero: number
  // Já traduzido pela API do app ("Descrição", "Balança"…); o original em `modo_fornecedor`.
  modo: string | null
  modo_fornecedor?: string | null
  utensilio: string | null
  descricao: string
  // `cooking_params` com as chaves em português pela API do app ([{horas,
  // minutos, segundos, temperatura, velocidade}]): só leitura.
  parametros: unknown
}
export type PorcaoMaquina = {
  quantidade: number | string | null
  unidade: string
  preparo_min: number | null
  cozimento_min: number | null
  grupos: GrupoMaquina[]
  passos: PassoMaquina[]
}

export type ReceitaMaquina = ReceitaMaquinaResumo & {
  descricao: string
  dica_do_chef: string
  porcoes: PorcaoMaquina[]
  // Na tradução: o idioma de onde ela saiu.
  idioma_origem?: string | null
  editada_em?: string | null
  // Os textos que o fornecedor tem AGORA (só na versão que veio dele).
  fornecedor?: { nome: string; descricao: string; dica_do_chef: string } | null
  // Contrato 2: em teste (só as máquinas de teste recebem) e, com a foto
  // trocada, o caminho da foto do conteúdo (a do fornecedor), para comparar.
  em_teste?: boolean
  foto_original?: string | null
}

// Qual receita a gaveta abre: o id e o idioma da versão.
export type AlvoReceitaMaquina = { id: number; idioma: string }

// Busca sem acento e sem caixa ("maca" acha "Maçã").
export function semAcento(s: string | null | undefined): string {
  return (s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
}

function numeroOuZero(v: unknown): number {
  return typeof v === 'number' && Number.isFinite(v) ? v : 0
}

// O resumo pode chegar incompleto (API do app de outra versão): a tela sempre
// recebe os 4 idiomas da máquina, na ordem, mais qualquer outro que vier.
export function normalizarResumoMaquina(r: any): ResumoMaquina {
  const o = r && typeof r === 'object' ? r : {}
  const veio: IdiomaResumoMaquina[] = (Array.isArray(o.idiomas) ? o.idiomas : [])
    .filter((i: any) => i && typeof i.idioma === 'string')
    .map((i: any) => ({
      idioma: i.idioma,
      receitas: numeroOuZero(i.receitas),
      publicadas: numeroOuZero(i.publicadas),
      editadas: numeroOuZero(i.editadas),
      em_teste: numeroOuZero(i.em_teste),
      locais: numeroOuZero(i.locais),
    }))
  const vazio = (idioma: string): IdiomaResumoMaquina => ({ idioma, receitas: 0, publicadas: 0, editadas: 0, em_teste: 0, locais: 0 })
  const idiomas = [
    ...IDIOMAS_MAQUINA.map((idioma) => veio.find((i) => i.idioma === idioma) ?? vazio(idioma)),
    ...veio.filter((i) => !(IDIOMAS_MAQUINA as string[]).includes(i.idioma)),
  ]
  const ult = o.ultima_sincronizacao
  const rotasLocais: string[] = (Array.isArray(o.rotas_locais) ? o.rotas_locais : []).filter((x: unknown) => typeof x === 'string' && x)
  return {
    idiomas,
    categorias: Array.isArray(o.categorias) ? o.categorias.length : numeroOuZero(o.categorias),
    ultima_sincronizacao: ult && typeof ult === 'object' && ult.id != null ? ult : null,
    rotas_locais: rotasLocais,
    maquinas_7d: (Array.isArray(o.maquinas_7d) ? o.maquinas_7d : [])
      .filter((m: any) => m && m.device_id)
      .map((m: any) => ({ device_id: String(m.device_id), ultima_chamada: m.ultima_chamada ?? null, chamadas: numeroOuZero(m.chamadas) })),
    url_publica: typeof o.url_publica === 'string' && o.url_publica ? o.url_publica : null,
    idiomas_recuo: recuoDoResumo(o.idiomas_recuo),
    // A API do app de antes do contrato 2 não manda estes: {} / [] / 0, e as
    // rotas pelas `rotas_locais` (a mesma conta que ela faz, seção 7.0).
    idiomas_preferencia: listasPorIdioma(o.idiomas_preferencia),
    idiomas_receita_local: (Array.isArray(o.idiomas_receita_local) ? o.idiomas_receita_local : [])
      .filter((x: unknown): x is string => typeof x === 'string' && !!x),
    maquinas_teste: numeroOuZero(o.maquinas_teste),
    rotas_receitas_locais: typeof o.rotas_receitas_locais === 'boolean' ? o.rotas_receitas_locais : rotasReceitasLigadas(rotasLocais),
  }
}

// As rotas que levam receita à máquina (contrato 2, seção 7.0): o grupo das
// receitas e, junto, `recipe/categories` (sem ela, a `updatetime` que a
// máquina vê é a do fornecedor e a receita nova só aparece no "full refresh").
export const ROTAS_RECEITA_MAQUINA = ['recipe', 'recipes', 'recipe/detail', 'recipe/collect']
export const ROTA_CATEGORIAS_MAQUINA = 'recipe/categories'

export function rotasReceitasLigadas(rotas: string[] | null | undefined): boolean {
  const r = rotas ?? []
  return r.includes(ROTA_CATEGORIAS_MAQUINA) && ROTAS_RECEITA_MAQUINA.every((x) => r.includes(x))
}

function listasPorIdioma(v: unknown): Record<string, string[]> {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return {}
  const out: Record<string, string[]> = {}
  for (const [k, lista] of Object.entries(v as Record<string, unknown>)) {
    if (Array.isArray(lista)) out[k] = lista.filter((x): x is string => typeof x === 'string' && !!x)
  }
  return out
}

function recuoDoResumo(v: unknown): Record<string, string[]> {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return { ...RECUO_IDIOMA_MAQUINA_PADRAO }
  return listasPorIdioma(v)
}

// As categorias que a máquina vê num idioma, uma lista por idioma da cadeia
// (`cadeiaIdiomaMaquina`, na mesma ordem): vale a do primeiro idioma que tem a
// categoria. Em pt-BR, a que ainda não tem nome pt-BR vem do pt-PT (com
// `idioma` 'pt-PT'); o PUT com ?idioma=pt-BR cria a cópia pt-BR.
export function juntarCategoriasMaquina(listas: CategoriaMaquina[][]): CategoriaMaquina[] {
  const porId = new Map<number, CategoriaMaquina>()
  for (const lista of listas) {
    for (const c of Array.isArray(lista) ? lista : []) {
      if (c && !porId.has(c.id)) porId.set(c.id, c)
    }
  }
  return [...porId.values()]
}

// As categorias de um idioma como a máquina as vê (`juntarCategoriasMaquina`),
// um GET por idioma da cadeia.
export async function carregarCategoriasMaquina(
  chamar: <T>(caminho: string, opts?: Record<string, any>) => Promise<T>,
  idioma: string,
  recuo?: Record<string, string[]> | null,
): Promise<CategoriaMaquina[]> {
  const listas = await Promise.all(
    cadeiaIdiomaMaquina(idioma, recuo).map((i) => chamar<CategoriaMaquina[]>('maquina/categorias', { query: { idioma: i } })),
  )
  return juntarCategoriasMaquina(listas)
}

// Todas as categorias da receita inativas (na lista do idioma, com o recuo): a
// máquina não a mostra, mesmo publicada (o servidor IoT só lista receita em
// categoria ativa).
export function emCategoriaInativaMaquina(
  r: Pick<ReceitaMaquinaResumo, 'categoria_id' | 'categorias'>,
  categorias: Pick<CategoriaMaquina, 'id' | 'ativa'>[],
): boolean {
  const ids = categoriasDaReceitaMaquina(r)
  if (!ids.length) return false
  return ids.every((id) => categorias.find((c) => c.id === id)?.ativa === false)
}

// Em que categorias a máquina mostra a receita: `categorias` da API do app
// (todas); de uma API sem o campo, só a principal.
export function categoriasDaReceitaMaquina(r: Pick<ReceitaMaquinaResumo, 'categoria_id' | 'categorias'>): number[] {
  if (Array.isArray(r.categorias) && r.categorias.length) return r.categorias
  return r.categoria_id == null ? [] : [r.categoria_id]
}

// Vai para a máquina: publicada e ainda no fornecedor.
export function naMaquina(r: Pick<ReceitaMaquinaResumo, 'publicada' | 'sumiu'>): boolean {
  return !!r.publicada && !r.sumiu
}

function decodificado(p: string): string {
  try {
    return decodeURIComponent(p)
  } catch {
    return p
  }
}

// A imagem espelhada pela rota do painel (passa pelo repasse do DaVinci, com o
// cookie da sessão). Aceita o caminho relativo do contrato ou, por garantia, a
// URL inteira (só o caminho vale). Pedaço "." ou ".." não sai daqui.
export function urlArquivoMaquina(caminho: string | null | undefined): string | null {
  let c = (caminho || '').trim()
  if (!c) return null
  if (/^https?:\/\//i.test(c)) {
    try {
      c = new URL(c).pathname
    } catch {
      return null
    }
  }
  const partes = c.split('/').filter(Boolean).map(decodificado)
  if (!partes.length || partes.some((p) => p === '.' || p === '..')) return null
  return `/api/app-uranyx/maquina/arquivo/${partes.map((p) => encodeURIComponent(p)).join('/')}`
}

export type FiltroReceitasMaquina = { categoria?: string; busca?: string; situacao?: '' | SituacaoReceitaMaquina }

// Filtro da lista (na tela, sobre a lista do idioma): categoria (o id, como
// texto do <select>; vale qualquer categoria em que a máquina mostra a
// receita, como o `categoria_id=` da API do app), busca sem acento no nome, na
// categoria e no número, e a situação.
export function filtrarReceitasMaquina<T extends ReceitaMaquinaResumo>(lista: T[], f: FiltroReceitasMaquina): T[] {
  const q = semAcento((f.busca || '').trim())
  return lista.filter((r) => {
    if (f.categoria && !categoriasDaReceitaMaquina(r).some((c) => String(c) === f.categoria)) return false
    if (f.situacao === 'publicadas' && !naMaquina(r)) return false
    if (f.situacao === 'ocultas' && naMaquina(r)) return false
    if (f.situacao === 'em_teste' && situacaoDaLinhaMaquina(r) !== 'teste') return false
    if (f.situacao === 'rascunho' && situacaoDaLinhaMaquina(r) !== 'rascunho') return false
    if (f.situacao === 'nossas' && !receitaNossa(r)) return false
    if (f.situacao === 'editadas' && !r.editada) return false
    if (f.situacao === 'mudou_no_fornecedor' && !r.mudou_no_fornecedor) return false
    if (!q) return true
    return semAcento(r.nome).includes(q) || semAcento(r.categoria_nome).includes(q) || String(r.id) === q
  })
}

// O fornecedor manda easy/medium/hard; a API do app pode devolver assim ou já
// em português. A gaveta oferece as opções no MESMO vocabulário da receita
// (é o que a API do app aceita de volta).
export const DIFICULDADE_MAQUINA_LABEL: Record<string, string> = {
  easy: 'Fácil',
  medium: 'Média',
  hard: 'Difícil',
  facil: 'Fácil',
  media: 'Média',
  dificil: 'Difícil',
}

export function opcoesDificuldadeMaquina(atual: string | null | undefined): { valor: string; label: string }[] {
  const pt = ['facil', 'media', 'dificil']
  const valores = atual && pt.includes(atual) ? pt : ['easy', 'medium', 'hard']
  const out = valores.map((valor) => ({ valor, label: DIFICULDADE_MAQUINA_LABEL[valor] }))
  if (atual && !valores.includes(atual)) out.push({ valor: atual, label: atual })
  return out
}

// O modo de cada passo e os utensílios vêm em chinês do fornecedor (mesmo em
// pt-PT). O modo a API do app já traduz (este mapa só pega o que ela deixar em
// chinês); o utensílio vem cru.
export const MODO_PASSO_MAQUINA_LABEL: Record<string, string> = {
  描述: 'Só instrução',
  自定义: 'Personalizado',
  称重: 'Pesagem',
  开放式: 'Cozinhar (tampa aberta)',
  发酵: 'Fermentação',
  蒸煮: 'Vapor',
  定时: 'Temporizador',
}

export const UTENSILIO_MAQUINA_LABEL: Record<string, string> = {
  全能刀: 'Lâmina multiuso',
  搅拌器: 'Batedor',
  '3D搅拌器': 'Batedor 3D',
  切菜配件: 'Acessório de corte',
  蒸篮: 'Cesto de vapor',
  大蒸笼: 'Vaporeira grande',
  刮刀铲: 'Espátula',
  锅塞: 'Copo medidor (tampa)',
}

function doisDigitos(n: number): string {
  return String(n).padStart(2, '0')
}

// Cada parâmetro de cozimento pelas chaves da API do app (português) e, por
// garantia, pelas do fornecedor.
const CHAVES_PARAMETRO = {
  horas: ['horas', 'hours'],
  minutos: ['minutos', 'minutes'],
  segundos: ['segundos', 'seconds'],
  temperatura: ['temperatura', 'temperature'],
  velocidade: ['velocidade', 'speed'],
} as const
const CHAVES_PARAMETRO_CONHECIDAS: string[] = Object.values(CHAVES_PARAMETRO).flat()

function parametro(p: Record<string, unknown>, qual: keyof typeof CHAVES_PARAMETRO): number {
  for (const k of CHAVES_PARAMETRO[qual]) {
    if (k in p) return numeroOuZero(p[k])
  }
  return 0
}

// Os parâmetros de cozimento de um passo, para ler: "11 min · 100 °C · velocidade 6".
// Zeros não aparecem; campo que a tela não conhece (o `sentido`) aparece cru.
export function parametrosTexto(parametros: unknown): string[] {
  const lista = Array.isArray(parametros) ? parametros : parametros && typeof parametros === 'object' ? [parametros] : []
  const out: string[] = []
  for (const p of lista as any[]) {
    if (!p || typeof p !== 'object') continue
    const partes: string[] = []
    const h = parametro(p, 'horas')
    const m = parametro(p, 'minutos')
    const s = parametro(p, 'segundos')
    if (h || m || s) {
      if (h) partes.push(`${h} h${m || s ? ` ${doisDigitos(m)} min` : ''}${s ? ` ${doisDigitos(s)} s` : ''}`)
      else partes.push(`${m ? `${m} min` : ''}${m && s ? ' ' : ''}${s ? `${s} s` : ''}`)
    }
    const temperatura = parametro(p, 'temperatura')
    if (temperatura) partes.push(`${temperatura} °C`)
    const velocidade = parametro(p, 'velocidade')
    if (velocidade) partes.push(`velocidade ${velocidade}`)
    for (const [k, v] of Object.entries(p)) {
      if (CHAVES_PARAMETRO_CONHECIDAS.includes(k)) continue
      if (v === null || v === undefined || v === '' || v === 0) continue
      partes.push(`${k.replace(/_/g, ' ')} ${typeof v === 'object' ? JSON.stringify(v) : v}`)
    }
    if (partes.length) out.push(partes.join(' · '))
  }
  return out
}

// ─── Smart Cooking: sincronização com o fornecedor ─────────────────────────
// O POST maquina/sincronizar põe a cópia na fila do worker (202 `{id}`); a tela
// acompanha pelo histórico (GET maquina/sincronizacoes) até ela terminar.
export const SITUACAO_SINCRONIZACAO_LABEL: Record<string, string> = {
  na_fila: 'na fila',
  pendente: 'na fila',
  rodando: 'rodando',
  executando: 'rodando',
  em_andamento: 'rodando',
  ok: 'deu certo',
  concluida: 'deu certo',
  sucesso: 'deu certo',
  parcial: 'em parte',
  falhou: 'falhou',
  erro: 'falhou',
  cancelada: 'cancelada',
}

const SITUACOES_ANDAMENTO = ['na_fila', 'pendente', 'rodando', 'executando', 'em_andamento']
const SITUACOES_FALHA = ['falhou', 'erro', 'cancelada']

// 'parcial': a cópia terminou com avisos (um idioma ficou como estava, imagens
// que não vieram…): não é sucesso nem falha.
export type SeloSincronizacao = 'nunca' | 'andamento' | 'ok' | 'parcial' | 'falhou'

// Situação que a tela não conhece: terminou se tem `fim` (com erro = falhou).
export function seloSincronizacao(s: Pick<SincronizacaoMaquina, 'situacao' | 'fim' | 'erro'> | null | undefined): SeloSincronizacao {
  if (!s) return 'nunca'
  const sit = String(s.situacao || '').toLowerCase()
  if (SITUACOES_FALHA.includes(sit)) return 'falhou'
  if (SITUACOES_ANDAMENTO.includes(sit)) return 'andamento'
  if (sit === 'parcial') return s.erro ? 'falhou' : 'parcial'
  if (!s.fim) return 'andamento'
  return s.erro ? 'falhou' : 'ok'
}

const RESUMO_SYNC_LABEL: Record<string, string> = {
  receitas: 'receitas',
  categorias: 'categorias',
  utensilios: 'utensílios',
  imagens: 'imagens',
  novas: 'novas',
  novos: 'novos',
  atualizadas: 'atualizadas',
  atualizados: 'atualizados',
  mantidas_editadas: 'editadas mantidas',
  editadas_mantidas: 'editadas mantidas',
  ignoradas: 'ignoradas',
  erros: 'erros',
  idiomas: 'idiomas',
}

function rotuloResumo(k: string): string {
  return RESUMO_SYNC_LABEL[k] ?? IDIOMA_MAQUINA_LABEL[k] ?? k.replace(/_/g, ' ')
}

function vazioResumo(v: unknown): boolean {
  if (v === null || v === undefined || v === '') return true
  if (Array.isArray(v)) return v.length === 0
  return typeof v === 'object' && Object.keys(v as object).length === 0
}

function valorResumo(v: unknown): string {
  if (Array.isArray(v)) return v.every((x) => typeof x !== 'object') ? v.join(', ') : String(v.length)
  if (v && typeof v === 'object') {
    return Object.entries(v as Record<string, unknown>)
      .filter(([, x]) => !vazioResumo(x))
      .map(([k, x]) => `${rotuloResumo(k)} ${x && typeof x === 'object' ? valorResumo(x) : String(x)}`)
      .join(', ')
  }
  if (typeof v === 'boolean') return v ? 'sim' : 'não'
  return String(v)
}

function quantos(n: number, um: string, varios: string): string {
  return `${n} ${n === 1 ? um : varios}`
}

function numeroResumo(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

// O que muda numa sincronização, por idioma (só o que não é zero).
const CONTAS_IDIOMA_SYNC: [string, string, string][] = [
  ['novas', 'nova', 'novas'],
  ['atualizadas', 'atualizada', 'atualizadas'],
  ['sumiram', 'sumiu', 'sumiram'],
  ['fora_das_categorias', 'fora das categorias', 'fora das categorias'],
  ['categorias_novas', 'categoria nova', 'categorias novas'],
  ['categorias_sumiram', 'categoria sumiu', 'categorias sumiram'],
]

// Um idioma do resumo (`idiomas` da cópia): "pt-PT: 179 receitas · 2 atualizadas · 14 categorias · 8 utensílios".
function linhaIdiomaSync(idioma: string, info: unknown): string {
  if (!info || typeof info !== 'object' || Array.isArray(info)) return `${idioma}: ${valorResumo(info)}`
  const i = info as Record<string, unknown>
  const partes: string[] = []
  const receitas = numeroResumo(i.receitas)
  if (receitas !== null) partes.push(quantos(receitas, 'receita', 'receitas'))
  for (const [k, um, varios] of CONTAS_IDIOMA_SYNC) {
    const n = numeroResumo(i[k])
    if (n) partes.push(quantos(n, um, varios))
  }
  const categorias = numeroResumo(i.categorias)
  if (categorias !== null) partes.push(quantos(categorias, 'categoria', 'categorias'))
  const utensilios = numeroResumo(i.utensilios)
  if (utensilios !== null) partes.push(quantos(utensilios, 'utensílio', 'utensílios'))
  if (i.lista_completa === false) partes.push('a lista completa não veio (nada marcado como sumido)')
  return partes.length ? `${idioma}: ${partes.join(' · ')}` : `${idioma}: ${valorResumo(info)}`
}

// As imagens da cópia: "Imagens: 236 · 12 baixadas · 2 falharam".
function linhaImagensSync(im: Record<string, unknown>): string {
  const partes: string[] = []
  const total = numeroResumo(im.referenciadas)
  if (total !== null) partes.push(String(total))
  const baixadas = numeroResumo(im.baixadas)
  if (baixadas) partes.push(quantos(baixadas, 'baixada agora', 'baixadas agora'))
  else if (baixadas === 0) partes.push('nenhuma nova')
  const falharam = numeroResumo(im.falharam)
  if (falharam) partes.push(quantos(falharam, 'falhou', 'falharam'))
  const fora = numeroResumo(im.fora_da_lista)
  if (fora) partes.push(`${fora} fora dos hosts do fornecedor`)
  return partes.length ? `Imagens: ${partes.join(' · ')}` : `Imagens: ${valorResumo(im)}`
}

// Os avisos da cópia (situação 'parcial'): o que ficou como estava e por quê.
export function avisosSincronizacao(resumo: unknown): string[] {
  const a = resumo && typeof resumo === 'object' && !Array.isArray(resumo) ? (resumo as Record<string, unknown>).avisos : null
  return Array.isArray(a) ? a.filter((x) => typeof x === 'string' && x).map(String) : []
}

// O resumo da sincronização em linhas. A cópia da API do app grava
// `{idiomas: {'pt-PT': {...}}, idiomas_sem_receitas, imagens: {...}, chamadas,
// retentativas, avisos}`: um idioma por linha, as imagens, as chamadas e cada
// aviso. Chave que a tela não conhece sai como "rótulo: valor"; vazio não sai.
export function linhasResumoSincronizacao(resumo: unknown): string[] {
  if (resumo == null || resumo === '') return []
  if (typeof resumo === 'string') return [resumo]
  if (typeof resumo !== 'object' || Array.isArray(resumo)) return [valorResumo(resumo)]
  const r = resumo as Record<string, unknown>
  const out: string[] = []
  const feitas = new Set(['avisos'])
  if (r.idiomas && typeof r.idiomas === 'object' && !Array.isArray(r.idiomas)) {
    feitas.add('idiomas')
    const idiomas = r.idiomas as Record<string, unknown>
    const ordem = [...IDIOMAS_MAQUINA.filter((i) => i in idiomas), ...Object.keys(idiomas).filter((i) => !(IDIOMAS_MAQUINA as string[]).includes(i))]
    for (const i of ordem) out.push(linhaIdiomaSync(i, idiomas[i]))
  }
  if (Array.isArray(r.idiomas_sem_receitas)) {
    feitas.add('idiomas_sem_receitas')
    if (r.idiomas_sem_receitas.length) out.push(`Sem receitas no fornecedor: ${r.idiomas_sem_receitas.join(', ')}`)
  }
  if (r.imagens && typeof r.imagens === 'object' && !Array.isArray(r.imagens)) {
    feitas.add('imagens')
    out.push(linhaImagensSync(r.imagens as Record<string, unknown>))
  }
  const chamadas = numeroResumo(r.chamadas)
  if (chamadas !== null) {
    feitas.add('chamadas')
    feitas.add('retentativas')
    const repetidas = numeroResumo(r.retentativas)
    out.push(`Chamadas ao fornecedor: ${chamadas}${repetidas ? ` (${quantos(repetidas, 'repetida', 'repetidas')})` : ''}`)
  }
  for (const [k, v] of Object.entries(r)) {
    if (feitas.has(k) || vazioResumo(v)) continue
    out.push(`${rotuloResumo(k)}: ${valorResumo(v)}`)
  }
  for (const a of avisosSincronizacao(r)) out.push(`Aviso: ${a}`)
  return out
}

// ─── Smart Cooking: a gaveta da receita ─────────────────────────────────────
export const ORIGEM_RECEITA_MAQUINA_LABEL: Record<string, string> = {
  fornecedor: 'do fornecedor',
  traducao: 'tradução feita aqui',
  local: 'criada aqui',
}

// A do fornecedor não se apaga (só se oculta, desmarcando "Publicada").
export function receitaDoFornecedor(r: Pick<ReceitaMaquinaResumo, 'origem'> | null | undefined): boolean {
  return r?.origem === 'fornecedor'
}

export type FormPorcaoMaquina = {
  quantidade: string
  unidade: string
  grupos: { nome: string; ingredientes: IngredienteMaquina[] }[]
  passos: { descricao: string }[]
}

export type FormReceitaMaquina = {
  nome: string
  descricao: string
  dica_do_chef: string
  dificuldade: string
  // id da categoria como texto do <select> ('' = sem categoria).
  categoria_id: string
  publicada: boolean
  porcoes: FormPorcaoMaquina[]
}

// O fornecedor mistura \r\n e espaço no fim; o <textarea> devolve só \n.
// Comparar assim não marca como "mudado" o que ninguém tocou.
export function textoMaquina(v: unknown): string {
  return v == null ? '' : String(v).replace(/\r\n?/g, '\n').trim()
}

// O texto que MUDOU vai como está no campo, só com o \r\n virando \n: a
// quebra de linha e o espaço do fim que o fornecedor tinha e ninguém apagou
// continuam (a API do app não tira espaços: eles contam na máquina).
function textoEnviado(v: unknown): string {
  return v == null ? '' : String(v).replace(/\r\n?/g, '\n')
}

function mudouTexto(novo: unknown, antes: unknown): boolean {
  return textoMaquina(novo) !== textoMaquina(antes)
}

export function formReceitaMaquina(r: ReceitaMaquina): FormReceitaMaquina {
  return {
    nome: r.nome ?? '',
    descricao: r.descricao ?? '',
    dica_do_chef: r.dica_do_chef ?? '',
    dificuldade: r.dificuldade ?? '',
    categoria_id: r.categoria_id == null ? '' : String(r.categoria_id),
    publicada: !!r.publicada,
    porcoes: (r.porcoes ?? []).map((p) => ({
      quantidade: p.quantidade == null ? '' : String(p.quantidade),
      unidade: p.unidade ?? '',
      grupos: (p.grupos ?? []).map((g) => ({
        nome: g.nome ?? '',
        ingredientes: (g.ingredientes ?? []).map((i) => ({ nome: i.nome ?? '', quantidade: i.quantidade ?? '', unidade: i.unidade ?? '' })),
      })),
      passos: (p.passos ?? []).map((s) => ({ descricao: s.descricao ?? '' })),
    })),
  }
}

// Lista posicional do PUT (a API do app casa item a item e pula o que vem
// `{}`): vai até o último item que mudou; nada mudou = null.
function ateOUltimoMudado<T extends object>(itens: T[]): T[] | null {
  let fim = itens.length
  while (fim > 0 && !Object.keys(itens[fim - 1]).length) fim--
  return fim ? itens.slice(0, fim) : null
}

// Os textos das porções que mudaram, na forma do PUT (posição por posição; os
// parâmetros de cozimento nunca vão). Só o campo que mudou vai: o PUT grava
// todo texto que recebe, e mandar de novo o que ninguém tocou trocaria o texto
// do fornecedor (o \r\n, o espaço e a quebra de linha do fim). A quantidade
// da porção que veio número volta número.
function porcoesMudadas(form: FormPorcaoMaquina[], antes: FormPorcaoMaquina[], originais: PorcaoMaquina[], problemas: string[]) {
  const varias = form.length > 1
  const porcoes = form.map((p, i) => {
    const a = antes[i]
    const porcao = varias ? `Porção ${i + 1}, ` : ''
    const item: Record<string, unknown> = {}
    if (mudouTexto(p.quantidade, a?.quantidade)) {
      const q = textoMaquina(p.quantidade)
      if (typeof originais[i]?.quantidade === 'number') {
        if (/^\d+$/.test(q)) item.quantidade = Number(q)
        else problemas.push(`${porcao}quantidade: use um número inteiro (ex.: 4).`)
      } else {
        item.quantidade = q
      }
    }
    if (mudouTexto(p.unidade, a?.unidade)) item.unidade = textoEnviado(p.unidade)
    const grupos = ateOUltimoMudado(p.grupos.map((g, gi) => {
      const ag = a?.grupos[gi]
      const grupo: Record<string, unknown> = {}
      if (mudouTexto(g.nome, ag?.nome)) grupo.nome = textoEnviado(g.nome)
      const ingredientes = ateOUltimoMudado(g.ingredientes.map((x, xi) => {
        const ax = ag?.ingredientes[xi]
        const ing: Record<string, string> = {}
        for (const k of ['nome', 'quantidade', 'unidade'] as const) {
          if (mudouTexto(x[k], ax?.[k])) ing[k] = textoEnviado(x[k])
        }
        if ('nome' in ing && !textoMaquina(x.nome) && textoMaquina(ax?.nome)) {
          problemas.push(`${porcao}${textoMaquina(g.nome) || `grupo ${gi + 1}`}, ingrediente ${xi + 1}: o nome não pode ficar vazio.`)
        }
        return ing
      }))
      if (ingredientes) grupo.ingredientes = ingredientes
      return grupo
    }))
    if (grupos) item.grupos = grupos
    const passos = ateOUltimoMudado(p.passos.map((s, si) => {
      const ap = a?.passos[si]
      if (!mudouTexto(s.descricao, ap?.descricao)) return {}
      if (!textoMaquina(s.descricao) && textoMaquina(ap?.descricao)) problemas.push(`${porcao}passo ${si + 1}: a descrição não pode ficar vazia.`)
      return { descricao: textoEnviado(s.descricao) }
    }))
    if (passos) item.passos = passos
    return item
  })
  return ateOUltimoMudado(porcoes)
}

// O corpo do PUT maquina/receitas/{id}: só o que mudou (nada mudou = `{}`).
// Nas porções, só os campos que mudaram, na posição deles (`porcoesMudadas`).
// `problemas`: o que não sai daqui (nome curto, texto que tinha conteúdo e
// ficou vazio, quantidade da porção que não é número).
export function corpoReceitaMaquina(r: ReceitaMaquina, f: FormReceitaMaquina): { corpo: Record<string, unknown>; problemas: string[] } {
  const problemas: string[] = []
  const antes = formReceitaMaquina(r)
  const corpo: Record<string, unknown> = {}

  const nome = textoMaquina(f.nome)
  if (nome !== textoMaquina(antes.nome)) {
    if (nome.length < 2) problemas.push('Nome: use pelo menos 2 letras.')
    corpo.nome = nome
  }
  for (const k of ['descricao', 'dica_do_chef'] as const) {
    if (mudouTexto(f[k], antes[k])) corpo[k] = textoEnviado(f[k])
  }
  if ((f.dificuldade || '') !== (antes.dificuldade || '') && f.dificuldade) corpo.dificuldade = f.dificuldade
  if (f.categoria_id !== antes.categoria_id && f.categoria_id) corpo.categoria_id = Number(f.categoria_id)
  if (f.publicada !== antes.publicada) corpo.publicada = f.publicada

  const porcoes = porcoesMudadas(f.porcoes, antes.porcoes, r.porcoes ?? [], problemas)
  if (porcoes) corpo.porcoes = porcoes
  return { corpo, problemas }
}

// ─── Smart Cooking: receitas nossas (contrato 2, 09/12/2026) ──────────────
// Receitas criadas aqui (ids 20000 a 32767, `origem` 'local'), gravadas pela
// API do app no MESMO formato que o fornecedor manda; o editor é a página
// /app-uranyx/maquina-receita/<id>?idioma=. Rotas novas /admin/maquina/*:
// modos, utensilios, ingredientes, fotos, receitas (criar, completa, validar,
// previa, situacao, versoes, foto), maquinas-teste e forcar-atualizacao.
// Quem valida é a API do app (forma = 422; regras = `problemas`, que só barram
// pôr em teste ou publicar); a tela só repete as faixas do catálogo de modos.

// A situação de QUALQUER linha (seção 3.1): rascunho = ninguém recebe (na do
// fornecedor é a "oculta" de antes); teste = só as máquinas de teste;
// publicada = todas.
export type SituacaoLinhaMaquina = 'rascunho' | 'teste' | 'publicada'

export const SITUACOES_LINHA_MAQUINA: SituacaoLinhaMaquina[] = ['rascunho', 'teste', 'publicada']

export const SITUACAO_LINHA_MAQUINA_LABEL: Record<SituacaoLinhaMaquina, string> = {
  rascunho: 'Rascunho',
  teste: 'Em teste',
  publicada: 'Publicada',
}

// A situação da linha: a da API do app ou, na API de antes do contrato 2, pela
// `publicada` (e `em_teste`, se vier).
export function situacaoDaLinhaMaquina(r: { situacao?: string | null; publicada?: boolean | null; em_teste?: boolean | null }): SituacaoLinhaMaquina {
  if (r.situacao === 'rascunho' || r.situacao === 'teste' || r.situacao === 'publicada') return r.situacao
  if (r.publicada) return 'publicada'
  if (r.em_teste) return 'teste'
  return 'rascunho'
}

// Na do fornecedor (e na tradução dela), o rascunho aparece como "Oculta".
export function rotuloSituacaoLinhaMaquina(s: SituacaoLinhaMaquina, editavel: boolean): string {
  if (s === 'rascunho' && !editavel) return 'Oculta'
  return SITUACAO_LINHA_MAQUINA_LABEL[s]
}

// Receita nossa: edita-se por inteiro no editor. API sem `editavel`: pela origem.
export function receitaNossa(r: { editavel?: boolean | null; origem?: string | null } | null | undefined): boolean {
  if (!r) return false
  return typeof r.editavel === 'boolean' ? r.editavel : r.origem === 'local'
}

// A aba "Smart Cooking" fica marcada também no editor (a aba vira um grupo das
// duas rotas; o clique leva à lista).
export const TABS_APP_URANYX_RECEITA_MAQUINA: RouteTab[] = TABS_APP_URANYX.map((t) => (t.to === '/app-uranyx/smart-cooking'
  ? {
      ...t,
      abas: [
        { to: '/app-uranyx/smart-cooking', label: t.label, adminOnly: true },
        { to: '/app-uranyx/maquina-receita', label: 'Receita da máquina', adminOnly: true },
      ],
    }
  : t))

export function rotaEditorReceitaMaquina(id: number, idioma: string): { path: string; query: { idioma: string } } {
  return { path: `/app-uranyx/maquina-receita/${id}`, query: { idioma } }
}

// Idiomas em que se cria receita nossa (o resumo traz os que valem; a API de
// antes do contrato 2 não manda) e o padrão da tela.
export const IDIOMA_RECEITA_LOCAL_PADRAO = 'pt-BR'

export function idiomasReceitaLocal(resumo: Pick<ResumoMaquina, 'idiomas_receita_local'> | null | undefined): string[] {
  const l = resumo?.idiomas_receita_local ?? []
  return l.length ? l : [...IDIOMAS_MAQUINA]
}

// ─── catálogo de modos (GET maquina/modos, seção 6.1) ──────────────────────
export type CodigoModoMaquina =
  | 'descricao' | 'balanca' | 'manual' | 'cozinha_aberta' | 'fermentar' | 'vapor' | 'temporizador' | 'manter_quente'
  | 'alta_temperatura' | 'turbo'

export type CampoParametroMaquina = 'tempo_s' | 'temperatura' | 'velocidade'
export const CAMPOS_PARAMETRO_MAQUINA: CampoParametroMaquina[] = ['tempo_s', 'temperatura', 'velocidade']

// `zero` não nulo: 0 também vale, além de min–max (e diz o que o 0 faz).
export type CampoModoMaquina = {
  min: number
  max: number
  padrao: number
  zero?: string | null
  aviso_acima?: string | null
  aviso_abaixo?: string | null
}

export type NivelProblemaMaquina = 'erro' | 'aviso'
export type RegraModoMaquina = { codigo: string; nivel: NivelProblemaMaquina; mensagem: string }
export type RegraUtensilioMaquina = 'obrigatorio' | 'opcional' | 'nenhum'

export type ModoMaquina = {
  codigo: CodigoModoMaquina | string
  device_mode: string
  id_fornecedor: number
  rotulo: string
  descricao: string
  liberado: boolean
  // false = nunca provado numa máquina (Alta temperatura): vale em rascunho e
  // teste, não publica.
  testado: boolean
  usos: { passos: number; receitas: number }
  parametros: boolean
  campos: Partial<Record<CampoParametroMaquina, CampoModoMaquina>>
  utensilio: { regra: RegraUtensilioMaquina; padrao: number; vistos: number[] }
  regras: RegraModoMaquina[]
}

export type CatalogoModosMaquina = { degraus_temperatura: number[]; modos: ModoMaquina[] }

export function modoDoCatalogo(catalogo: CatalogoModosMaquina | null | undefined, codigo: string | null | undefined): ModoMaquina | null {
  if (!catalogo || !codigo) return null
  return catalogo.modos.find((m) => m.codigo === codigo) ?? null
}

// Os modos que se escolhem num passo (Turbo fica fora).
export function modosLiberados(catalogo: CatalogoModosMaquina | null | undefined): ModoMaquina[] {
  return (catalogo?.modos ?? []).filter((m) => m.liberado)
}

// Os parâmetros que o modo tem, na ordem da tela.
export function camposDoModo(modo: Pick<ModoMaquina, 'campos'> | null | undefined): CampoParametroMaquina[] {
  return CAMPOS_PARAMETRO_MAQUINA.filter((k) => !!modo?.campos?.[k])
}

// As temperaturas que a tela oferece: os degraus dentro da faixa do modo, mais o
// 0 quando ele vale (`zero`). Modo sem temperatura: nenhuma.
export function degrausNaFaixa(catalogo: Pick<CatalogoModosMaquina, 'degraus_temperatura'> | null | undefined, modo: Pick<ModoMaquina, 'campos'> | null | undefined): number[] {
  const c = modo?.campos?.temperatura
  if (!c) return []
  const lista = (catalogo?.degraus_temperatura ?? []).filter((t) => t >= c.min && t <= c.max)
  return [...new Set([...(c.zero ? [0] : []), ...lista])].sort((a, b) => a - b)
}

export function rotuloModoMaquina(m: Pick<ModoMaquina, 'rotulo' | 'testado' | 'usos'>): string {
  const n = m.usos?.receitas ?? 0
  const usos = n ? `usado em ${n} ${n === 1 ? 'receita' : 'receitas'}` : 'nenhuma receita do fornecedor usa'
  return `${m.rotulo}${m.testado ? '' : ' (nunca testado)'} · ${usos}`
}

export function rotuloTemperaturaMaquina(t: number, campo?: Pick<CampoModoMaquina, 'zero'> | null): string {
  return t === 0 ? `0 – ${campo?.zero || 'sem aquecer'}` : `${t} °C`
}

// ─── catálogos de utensílios e ingredientes (seções 6.2 a 6.4) ─────────────
export type UtensilioMaquina = {
  id: number
  // O que vai na receita (em chinês em todos os idiomas, como o fornecedor).
  nome: string
  nome_idioma: string
  rotulo: string
  ordem: number
  usos_receita: number
  usos_passo: number
}

export type IngredienteCatalogoMaquina = {
  id: number
  nome: string
  idioma_nome: string
  nomes: Record<string, string>
  categoria_id: number
  categoria_nome: string
  categoria_rotulo: string
  icone: string
  unidades: string[]
  usos: number
  origem: 'fornecedor' | 'local' | string
}

export type CategoriaIngredienteMaquina = { id: number; nome: string; rotulo: string; icone: string; ingredientes: number }

// ─── a receita nossa (seções 6.7 e 6.8) ────────────────────────────────────
// `ingrediente_id` null = ingrediente novo: a API do app procura pelo nome no
// catálogo e, sem achar, dá um número de 10000 a 19999 ao salvar.
export type IngredienteLocalMaquina = {
  ingrediente_id: number | null
  nome: string
  quantidade: string
  unidade: string
  categoria_id: number
  // Só leitura.
  categoria_nome?: string
  icone?: string
}

export type GrupoLocalMaquina = { nome: string; ingredientes: IngredienteLocalMaquina[] }

// `modo` aqui é o CÓDIGO (`manual`); no GET de hoje (`ReceitaMaquina.porcoes[]
// .passos[].modo`) é o rótulo. Campo que o modo não tem sai 0.
export type PassoLocalMaquina = {
  modo: CodigoModoMaquina | string | null
  utensilio_id: number | null
  descricao: string
  foto: string | null
  tempo_s: number | null
  temperatura: number | null
  velocidade: number | null
  // Só leitura.
  numero?: number
  modo_rotulo?: string | null
  device_mode?: string
  utensilio_nome?: string
}

export type PorcaoLocalMaquina = {
  quantidade: number
  unidade: string
  instrucao: string
  preparo_min: number
  cozimento_min: number
  calorias: number
  proteinas: number
  carboidratos: number
  gorduras: number
  grupos: GrupoLocalMaquina[]
  passos: PassoLocalMaquina[]
}

// O corpo do PUT completo (e do validar): `revisao` é a trava (409 quando outra
// pessoa salvou antes).
export type ReceitaLocalEntrada = {
  revisao?: number
  nome: string
  categoria_id: number
  categorias_extras: number[]
  dificuldade: string
  descricao: string
  dica_do_chef: string
  foto: string | null
  utensilios: number[]
  porcao: PorcaoLocalMaquina
}

export type ProblemaReceitaMaquina = { campo: string; nivel: NivelProblemaMaquina; codigo: string; mensagem: string }

export type IdiomaLinhaMaquina = { idioma: string; situacao: SituacaoLinhaMaquina }

export type ReceitaLocalMaquina = ReceitaLocalEntrada & {
  id: number
  idioma: string
  origem: string
  editavel: boolean
  situacao: SituacaoLinhaMaquina
  sumiu: boolean
  revisao: number
  versao: number
  criado_em: string | null
  editada_em: string | null
  copiada_de: { id: number; idioma: string } | null
  idiomas: IdiomaLinhaMaquina[]
  categoria_nome: string | null
  foto_trocada: boolean
  foto_original: string | null
  problemas: ProblemaReceitaMaquina[]
}

// O corpo do PUT: só os campos de entrada, um por um (campo a mais, inclusive
// os só de leitura que o GET traz, a API do app recusa: "Campo não permitido").
export function entradaDaReceita(r: ReceitaLocalEntrada): ReceitaLocalEntrada {
  const p = r.porcao
  const out: ReceitaLocalEntrada = {
    nome: r.nome,
    categoria_id: r.categoria_id,
    categorias_extras: [...(r.categorias_extras ?? [])],
    dificuldade: r.dificuldade,
    descricao: r.descricao ?? '',
    dica_do_chef: r.dica_do_chef ?? '',
    foto: r.foto ?? null,
    utensilios: [...(r.utensilios ?? [])],
    porcao: {
      quantidade: p.quantidade,
      unidade: p.unidade,
      instrucao: p.instrucao ?? '',
      preparo_min: p.preparo_min,
      cozimento_min: p.cozimento_min,
      calorias: p.calorias,
      proteinas: p.proteinas,
      carboidratos: p.carboidratos,
      gorduras: p.gorduras,
      grupos: (p.grupos ?? []).map((g) => ({
        nome: g.nome,
        ingredientes: (g.ingredientes ?? []).map((i) => ({
          ingrediente_id: i.ingrediente_id ?? null,
          nome: i.nome,
          quantidade: i.quantidade ?? '',
          unidade: i.unidade ?? '',
          categoria_id: i.categoria_id ?? 0,
        })),
      })),
      passos: (p.passos ?? []).map((s) => ({
        modo: s.modo,
        utensilio_id: s.utensilio_id ?? 0,
        descricao: s.descricao ?? '',
        foto: s.foto ?? null,
        tempo_s: s.tempo_s,
        temperatura: s.temperatura,
        velocidade: s.velocidade,
      })),
    },
  }
  return typeof r.revisao === 'number' ? { revisao: r.revisao, ...out } : out
}

export function copiaProfunda<T>(v: T): T {
  return JSON.parse(JSON.stringify(v)) as T
}

// ─── tempo e padrões do passo ──────────────────────────────────────────────
export type HmsMaquina = { h: number; m: number; s: number }

export function segundosParaHms(total: number | null | undefined): HmsMaquina {
  const t = typeof total === 'number' && Number.isFinite(total) && total > 0 ? Math.floor(total) : 0
  return { h: Math.floor(t / 3600), m: Math.floor((t % 3600) / 60), s: t % 60 }
}

export function hmsParaSegundos(v: Partial<Record<keyof HmsMaquina, unknown>>): number {
  const n = (x: unknown) => {
    const k = typeof x === 'number' ? x : Number(String(x ?? '').trim())
    return Number.isFinite(k) && k > 0 ? Math.floor(k) : 0
  }
  return n(v.h) * 3600 + n(v.m) * 60 + n(v.s)
}

// "10 min", "1 h 05 min", "30 s"; 0 = "sem tempo".
export function tempoTexto(total: number | null | undefined): string {
  const { h, m, s } = segundosParaHms(total)
  if (!h && !m && !s) return 'sem tempo'
  if (h) return `${h} h${m || s ? ` ${String(m).padStart(2, '0')} min` : ''}${s ? ` ${String(s).padStart(2, '0')} s` : ''}`
  return [m ? `${m} min` : '', s ? `${s} s` : ''].filter(Boolean).join(' ')
}

// Troca o modo do passo: os parâmetros vão para o padrão do modo novo (os que
// ele não tem, 0) e o utensílio para o padrão dele. A descrição e a foto ficam.
export function aplicarPadraoDoModo<T extends PassoLocalMaquina>(passo: T, modo: ModoMaquina): T {
  passo.modo = modo.codigo
  passo.modo_rotulo = modo.rotulo
  passo.device_mode = modo.device_mode
  for (const k of CAMPOS_PARAMETRO_MAQUINA) passo[k] = modo.campos?.[k]?.padrao ?? 0
  passo.utensilio_id = modo.utensilio?.regra === 'nenhum' ? 0 : (modo.utensilio?.padrao ?? 0)
  return passo
}

// "+ passo": um passo novo no modo `codigo` (padrão: só a descrição).
export function novoPassoMaquina(catalogo: CatalogoModosMaquina | null | undefined, codigo = 'descricao'): PassoLocalMaquina {
  const passo: PassoLocalMaquina = { modo: codigo, utensilio_id: 0, descricao: '', foto: null, tempo_s: 0, temperatura: 0, velocidade: 0 }
  const modo = modoDoCatalogo(catalogo, codigo)
  return modo ? aplicarPadraoDoModo(passo, modo) : passo
}

export function novoIngredienteMaquina(): IngredienteLocalMaquina {
  return { ingrediente_id: null, nome: '', quantidade: '', unidade: '', categoria_id: 0 }
}

export function nomeGrupoPadraoMaquina(idioma: string): string {
  return idioma.startsWith('en') ? 'Ingredients' : 'Ingredientes'
}

// Botões ½ ¼ ¾ da quantidade (texto, como o fornecedor: "1½"): depois de um
// número, junta; depois de outra fração, troca; senão, fica só a fração.
export function juntarFracao(atual: string | null | undefined, fracao: string): string {
  const a = (atual ?? '').trim()
  if (/[½¼¾]$/.test(a)) return a.slice(0, -1) + fracao
  if (/\d$/.test(a)) return a + fracao
  return fracao
}

// Move um item da lista (subir, descer, arrastar). Fora da lista: nada.
export function moverItem<T>(lista: T[], de: number, para: number): boolean {
  if (de === para || de < 0 || para < 0 || de >= lista.length || para >= lista.length) return false
  const [item] = lista.splice(de, 1)
  lista.splice(para, 0, item)
  return true
}

// Chave estável de um item de lista (passo, grupo, ingrediente) para o v-for:
// subir/descer não troca o estado de quem está na tela. Passe o objeto cru
// (`toRaw`), que é o mesmo antes e depois de mover.
const chavesItens = new WeakMap<object, number>()
let proximaChave = 0
export function chaveItemMaquina(o: object): number {
  let k = chavesItens.get(o)
  if (k === undefined) {
    k = ++proximaChave
    chavesItens.set(o, k)
  }
  return k
}

// ─── problemas e erros (seção 5) ───────────────────────────────────────────
export function problemasPorCampo(lista: ProblemaReceitaMaquina[] | null | undefined): Record<string, ProblemaReceitaMaquina[]> {
  const out: Record<string, ProblemaReceitaMaquina[]> = {}
  for (const p of lista ?? []) {
    if (!p || typeof p.campo !== 'string') continue
    if (!out[p.campo]) out[p.campo] = []
    out[p.campo].push(p)
  }
  return out
}

// Os problemas de um campo; `comFilhos`: também os de dentro dele (os itens de
// `utensilios`, as frases de `porcao.passos.2.*` num cartão fechado…).
export function problemasDoCampo(
  porCampo: Record<string, ProblemaReceitaMaquina[]> | null | undefined,
  campo: string,
  comFilhos = false,
): ProblemaReceitaMaquina[] {
  if (!porCampo) return []
  if (!comFilhos) return porCampo[campo] ?? []
  return Object.entries(porCampo)
    .filter(([k]) => k === campo || k.startsWith(`${campo}.`))
    .flatMap(([, v]) => v)
}

export function temErro(lista: ProblemaReceitaMaquina[] | null | undefined): boolean {
  return (lista ?? []).some((p) => p?.nivel === 'erro')
}

// Os `campos` de um 422 (forma, ou `receita_incompleta`) como problemas, na
// frente dos que a API já mandou; a mesma frase no mesmo campo não se repete.
export function juntarProblemasMaquina(
  problemas: ProblemaReceitaMaquina[] | null | undefined,
  campos: Record<string, string> | null | undefined,
  codigo = 'validacao',
): ProblemaReceitaMaquina[] {
  const lista = problemas ?? []
  const doErro: ProblemaReceitaMaquina[] = Object.entries(campos ?? {})
    .filter(([campo, mensagem]) => !lista.some((p) => p.campo === campo && p.mensagem === mensagem))
    .map(([campo, mensagem]) => ({ campo, nivel: 'erro', codigo, mensagem }))
  return [...doErro, ...lista]
}

// 409: a revisão (outra pessoa salvou antes) ou a sequência de números que
// acabou ("Acabaram os números de receita nossa (20000 a 32767)…").
export type ConflitoMaquina = 'revisao' | 'sequencia'

export function conflitoMaquina(er: Pick<ErroAppUranyx, 'status' | 'texto'>): ConflitoMaquina | null {
  if (er.status !== 409) return null
  return /acabaram os n[úu]meros/i.test(er.texto) ? 'sequencia' : 'revisao'
}

// O id do elemento de um campo (o link dos problemas leva até ele) e os
// caminhos de onde procurar, do mais fundo ao mais raso.
export function idCampoMaquina(campo: string): string {
  return `campo-${campo.replace(/[^A-Za-z0-9_-]/g, '-')}`
}

export function prefixosCampoMaquina(campo: string): string[] {
  const p = campo.split('.')
  return p.map((_, i) => p.slice(0, p.length - i).join('.'))
}

export function confirmacaoApagarReceitaLocal(r: { nome: string; idioma: string; situacao?: SituacaoLinhaMaquina | null; idiomas?: unknown[] | null }): string {
  const partes = [`Apagar a versão ${r.idioma} de "${r.nome}"? Não dá para desfazer.`]
  if (r.situacao === 'publicada') partes.push('Ela sai de todas as máquinas.')
  else if (r.situacao === 'teste') partes.push('Ela sai das máquinas de teste.')
  if ((r.idiomas ?? []).length <= 1) partes.push('É a última versão desta receita: apaga também os favoritos das máquinas.')
  return partes.join(' ')
}

// Limites de forma (tabela 5.2): a tela não deixa digitar além.
export const LIMITES_RECEITA_LOCAL = {
  nome: 80,
  descricao: 1500,
  dica_do_chef: 1000,
  categorias_extras: 3,
  unidade_porcao: 40,
  instrucao: 200,
  grupos: 8,
  grupo_nome: 60,
  ingredientes_grupo: 30,
  ingrediente_nome: 120,
  ingrediente_quantidade: 20,
  ingrediente_unidade: 40,
  passos: 80,
  passo_descricao: 1000,
} as const

export const DIFICULDADES_RECEITA_LOCAL: { valor: string; label: string }[] = [
  { valor: 'easy', label: 'Fácil' },
  { valor: 'medium', label: 'Média' },
  { valor: 'hard', label: 'Difícil' },
]

export const UNIDADES_PORCAO_SUGERIDAS = ['porções', 'g', 'ml', 'peças']
export const UNIDADES_INGREDIENTE_SUGERIDAS = ['g', 'ml', 'pitada', 'colheres de sopa', 'colheres de chá', 'unidade']

// ─── fotos da máquina (seção 3.4) ──────────────────────────────────────────
// A API do app recorta 3:2 e sai sempre JPEG 1200×800; ela recusa acima de 15
// MB. Acima disso, o navegador reduz para 3000 px (q 0,92) antes de mandar;
// abaixo, vai como está (nada do `comprimirFoto` de 1600 px: o servidor comprime).
export const FOTO_MAQUINA_MAX_BYTES = 15 * 1024 * 1024
export const FOTO_MAQUINA_LADO_REDUZIDO = 3000
export const FOTO_MAQUINA_QUALIDADE_REDUZIDA = 0.92
export const FOTO_MAQUINA_SAIDA = { largura: 1200, altura: 800 }
export const MSG_FOTO_MAQUINA_FORMATO = 'Use JPEG, PNG ou WebP (no iPhone: Ajustes › Câmera › Formatos › Mais compatível).'

export type FotoMaquinaEnviada = {
  caminho: string
  largura: number
  altura: number
  tamanho: number
  sha256: string
  ja_existia: boolean
}

export function problemaFotoMaquina(f: { size: number; type: string; name?: string }): string | null {
  const tipo = (f.type || '').toLowerCase()
  if (/hei[cf]/.test(tipo) || /\.hei[cf]$/i.test(f.name || '')) return MSG_FOTO_MAQUINA_FORMATO
  if (tipo && !FOTO_TIPOS.includes(tipo)) return MSG_FOTO_MAQUINA_FORMATO
  if (!f.size) return 'O arquivo chegou vazio.'
  return null
}

export function precisaReduzirFotoMaquina(f: { size: number }): boolean {
  return f.size > FOTO_MAQUINA_MAX_BYTES
}

// As três imagens que a máquina tira da foto (seção 1: 1024×600, 420×600 e
// 280×150), desenhadas por cima da foto 1200×800: o maior retângulo de cada
// proporção, no centro. Em % da foto.
export type MolduraFotoMaquina = { chave: string; rotulo: string; largura: number; altura: number }

export const MOLDURAS_FOTO_MAQUINA: MolduraFotoMaquina[] = [
  { chave: 'tela', rotulo: '1024×600', largura: 1024, altura: 600 },
  { chave: 'vertical', rotulo: '420×600', largura: 420, altura: 600 },
  { chave: 'pequena', rotulo: '280×150', largura: 280, altura: 150 },
]

export function molduraCentral(
  base: { largura: number; altura: number },
  alvo: { largura: number; altura: number },
): { esquerda: number; topo: number; largura: number; altura: number } {
  const rb = base.largura / base.altura
  const ra = alvo.largura / alvo.altura
  const largura = ra >= rb ? 100 : (ra / rb) * 100
  const altura = ra >= rb ? (rb / ra) * 100 : 100
  const r = (v: number) => Math.round(v * 100) / 100
  return { esquerda: r((100 - largura) / 2), topo: r((100 - altura) / 2), largura: r(largura), altura: r(altura) }
}

// ─── prévia (seção 6.11) ───────────────────────────────────────────────────
export type PreviaMaquina = {
  pedido: {
    language: string
    device_code: string
    device_id: string | null
    maquina_de_teste: boolean
    // `recipe/categories` e o grupo das receitas ligados (7.0).
    rotas_locais: boolean
    idioma_com_copia: boolean
  }
  servida: { idioma: string; language: string; situacao: SituacaoLinhaMaquina; motivo: string } | null
  motivo_ausente: string | null
  listas: { category_id: number; posicao: number; total: number }[]
  item: Record<string, unknown> | null
  detalhe: Record<string, unknown> | null
  // Os bytes exatos do /iot/api/recipe/detail, como texto.
  corpo_detalhe: string | null
}

// O que a máquina pede (como ela pede: `pt-br` minúsculo vai ao fornecedor).
export const IDIOMAS_PREVIA_MAQUINA: { valor: string; label: string }[] = [
  { valor: 'pt-PT', label: 'pt-PT · máquina em português' },
  { valor: 'pt-BR', label: 'pt-BR · o app' },
  { valor: 'en-US', label: 'en-US · inglês' },
  { valor: 'es-ES', label: 'es-ES · espanhol' },
  { valor: 'el-GR', label: 'el-GR · grego (vai ao fornecedor)' },
  { valor: 'pt-br', label: 'pt-br minúsculo (vai ao fornecedor)' },
]

export const DEVICE_CODES_MAQUINA = ['JS6008', '6008']

// ─── máquinas de teste (seção 6.13) ────────────────────────────────────────
export type MaquinaTeste = {
  device_id: string
  nome: string
  criado_em: string | null
  ultima_chamada: string | null
  // A última `recipe`/`recipes` respondida pelo nosso servidor: comparada com
  // `tocadas_em`, diz se a máquina já buscou as listas depois da última mudança.
  ultima_busca_receitas: string | null
  chamadas_7d: number
  idiomas_7d: string[]
}

export type MaquinaVistaTeste = { device_id: string; ultima_chamada: string | null; chamadas: number; idiomas: string[]; de_teste: boolean }

export type MaquinasTesteMaquina = { maquinas: MaquinaTeste[]; vistas: MaquinaVistaTeste[]; tocadas_em: string | null }

// O MAC como a API do app guarda: 12 de 0-9 e A-F, sem ":" nem "-".
export const MAC_MAQUINA = /^[0-9A-F]{12}$/

export function macMaquina(v: string | null | undefined): string {
  return (v || '').replace(/[\s:.-]/g, '').toUpperCase()
}

// A máquina buscou as listas depois da última mudança (regra C / "Forçar")?
export function buscouDepois(ultimaBusca: string | null | undefined, tocadasEm: string | null | undefined): 'nunca' | 'antes' | 'depois' {
  if (!ultimaBusca) return 'nunca'
  if (!tocadasEm) return 'depois'
  const a = new Date(ultimaBusca).getTime()
  const b = new Date(tocadasEm).getTime()
  if (Number.isNaN(a) || Number.isNaN(b)) return 'depois'
  return a < b ? 'antes' : 'depois'
}

export type ForcarAtualizacaoMaquina = { categorias: number; quando: string | null }
