<script setup lang="ts">
// Cadastros › Marcas (Eduardo, 15/09/2026): as marcas da operação (poofy,
// locagil, 7buyers…) com situação no INPI, login/senha, e-mail, domínios e
// validade — vindas da aba `marcas` da planilha "redes sociais.xlsx". A aba
// Redes Sociais (/redes-sociais) pendura as contas por plataforma nesta lista.
//
// v3 (15/09/2026, tarde): a marca ganhou o que a ASSINATURA dos e-mails
// automáticos precisa — empresa (razão social/CNPJ, via company_id), site e
// logo (bytes no banco, PUT/DELETE /api/marcas/{id}/logo). Fone / e-mail /
// senha das redes e do SAC e a verificação do WhatsApp são da aba Redes
// Sociais (PATCH /api/redes-sociais/marca/{id}): aqui só aparecem como
// informação no modal, com link pra lá — MarcaCreate/MarcaPatch nem têm
// esses campos.
//
// Tela no molde de store-info.vue: tabela com edição inline por clique
// simples, barra com busca/toggle/atualizar, modal de criar/editar
// (cadastros/index.vue). Senha NUNCA vem na listagem (`has_senha` só diz se
// existe): o olho busca em GET /api/marcas/{id}/senha, que exige edit e fica
// no log do backend. Regras de higiene da senha (SPEC v2): revela só no
// clique, esconde sozinha em 30 s, some ao recarregar/filtrar/sair da tela,
// e "copiar" busca e escreve no clipboard sem guardar.
//
// M-150 (Harry 28/11/2026): saem as colunas Empresa, Site, Função, Tipo e Obs (também em
// "Inativas"), a frase de baixo do título e, na janela da marca (a mesma do "+ Nova marca" e do
// lápis), os cinco campos. Nada é apagado: Empresa e Site continuam guardados e passam a ser
// editados em Cadastros › E-mails; Função, Tipo e Obs ficam no banco (Obs segue editável em Redes
// sociais). Gravar outro campo NÃO manda nenhum dos cinco (nem vazio). Barra: busca ("buscar marca,
// domínio"; o que a busca acha não muda) | Inativas | + Nova marca | Atualizar (o "recarregar").
// M-151: INPI em texto simples ("Aguardando" / "Registrado"; nao_registrado, indeferido e expirado
// = "—"), sem selo nem cor. O clique abre, logo abaixo da célula e por cima das linhas (o menu vai
// para o <body>: a moldura da tabela não o corta), duas caixinhas de escolha única em A–Z:
// marcar grava e fecha, desmarcar a marcada grava nao_registrado; clique fora / Esc fecha sem
// gravar. Na janela, as mesmas duas caixinhas (marca nova: nenhuma marcada = nao_registrado).
// M-152: Classe = as classes do INPI (marcas.classes_inpi, 1 a 45, até 6), em ordem numérica
// ("9, 18, 35"; sem classe "—"). O clique abre a grade de caixinhas 1–45 (5 colunas) com
// "Classes do INPI — até 6 (N de 6)"; cada caixinha grava a lista inteira na hora e o menu fica
// aberto; com 6, as outras ficam desativadas. O texto antigo (`classe`) fica guardado, não
// aparece e nunca é mandado; o campo Classe saiu da janela. A busca acha também pelo número
// inteiro da classe ("18" acha a 18; "1" não acha a 18), como o servidor (routers/marcas.py).
// Letras do padrão de Cadastros › Produtos (P-135): cabeçalho 11px/600, células 12px, linhas de
// 32px, moldura com raio 4px, barra com botões btn-sm de 28px e busca de 28px com letra 14px.
// M-414 (03/12/2026): o topo é o de Cadastros (CadastrosTopo): "Cadastros" em cima, sem o nome da
// sub-aba; a barra numa linha, da esquerda: busca | Inativas | Atualizar | + Nova marca.
// M-556 (Harry 06/12/2026, pedido do dono; regra 18 do PADRAO-ESTETICO): incluir e excluir como
// Estoque › Produtos, com a peça comum da M-550 (composables/useSelecaoLote.ts,
// components/SelecaoLote*.vue). Saiu a coluna Ações (lápis e lixeira de uma marca por vez): a
// caixinha de seleção vem na 1ª coluna. Barra: busca | Inativas | Atualizar (limpa a seleção e relê)
// | + Incluir (branco; a janela do "+ Nova marca", que sai) e, à direita, Selecionar todos |
// Inativar (em Inativas, Ativar) | lixeira | "9 marcas · 0 selecionadas" ×. Quem pode: incluir e
// Inativar/Ativar = marcas:edit (o "+ Nova marca" e o botão da coluna Ativo de hoje); lixeira =
// marcas:delete. A seleção vale só para o que está na tela: a busca, Inativas/Ativas e o Atualizar
// limpam. Inativar e Ativar perguntam numa janela com os nomes e gravam o estado pedido, fixo (a que
// já estava nele volta "já estava inativa"/"já estava ativa" e sai da seleção). A lixeira abre
// "Excluir selecionadas" com o que cada marca leva, do servidor ("1 rede social, 1 padrão de
// e-mail"; o Excluir só liga quando chega), e o aviso de que é irreversível. As rotas de lote
// (routers/marcas.py: excluir-varios, inativar-varios, ativar-varios) fazem em CADA marca a ação de
// hoje; a que já não existe volta com o motivo e sai da seleção; a recusada segue marcada. Clicar na
// linha abre a janela do lápis (só com marcas:edit, como o lápis de antes): a edição direto na
// célula da Marca, Usuário, E-mail, Domínio .br, Domínio e Dono deu lugar à janela (os mesmos
// campos). Continuam na célula, sem abrir a janela: a caixinha, a Senha (olho e copiar), os menus do
// INPI e da Classe e o botão da coluna Ativo.
// M-857 (Prévia 152, 13/12/2026): a subaba vira "Marcas x sites" (mesmo endereço e permissão). Colunas:
// [caixinha] Logo | Marca | Atendimento | Fone / WhatsApp | INPI | Classe | Usuário | Senha | Login |
// E-mail | Domínio | Dono | Validade domínio | Ativo.
//  - Logo: a peça SimboloTrocarTirar (a coluna Símbolo do cadastro Plataforma, M-783). Mostra o logo da
//    assinatura (`logo_url`, com `logo_fundo`); "Trocar" sobe o mesmo logo do "Escolher logo"; "Tirar" só
//    com logo próprio (`has_logo`). Sem logo: "—" + Trocar.
//  - Atendimento: a caixinha da flag `atendimento_sites` (NÃO é a das redes, que fica na Marcas x redes
//    sociais). Grava na hora; se falhar, volta e avisa em vermelho.
//  - Fone / WhatsApp: o sac_fone (dono: Marcas x redes sociais), só mostra.
//  - Login: a coluna E-mail de antes (o campo `email`, acesso do INPI), só renomeada. Nunca entra na
//    coluna E-mail, na assinatura nem na Caixa.
//  - E-mail: a lista `emails` do servidor (sac_email + caixas SAC e Admin + incluídas), um por linha, A–Z.
//    O clique abre a janela lateral com a assinatura (components/MarcaAssinaturaJanela.vue).
//  - Domínio: a lista `dominios`, um por linha, A–Z. Saiu a coluna "Domínio .br".
// A caixinha Atendimento, o Trocar/Tirar e o e-mail não abrem o Editar marca e são só de quem edita marca
// (marcas:edit); quem só vê enxerga o logo, a caixinha desligada e os e-mails em texto. A subaba E-mails do
// Cadastros › Atendimento saiu: /email-padroes leva para cá (nuxt.config.ts), e o que ela fazia (SAC, Admin,
// Empresa, Site e a assinatura) está na janela do e-mail.
// M-874 (Harry 14/12/2026): no Editar marca, um campo "Domínio" só (sai o segundo): a lista `dominios`
// inteira, A–Z, separada por "; " ("uranyx.com; uranyx.com.br"); o Salvar grava a lista do campo (separa
// por ; , ou espaço, minúsculo, sem repetir). As colunas antigas dominio_br/dominio ficam no banco, sem
// tela. E a lixeira em TODOS os e-mails, também na caixa SAC, na caixa Admin e no e-mail do SAC das
// redes: tirar a caixa e salvar apaga a caixa da marca (a linha de /api/marca-emails; a assinatura e o
// envio por ela param até alguém incluir outra) e, se for o e-mail do SAC das redes, esvazia o campo na
// Marcas x redes sociais. Antes do Salvar, só o aviso laranja com "desfazer"; nada grava.
import { apiErrMsg, MARCAS_ERROS } from '~/lib/apiError'
import { isoToday } from '~/lib/date'
import { fmtFone, type InpiStatus } from '~/lib/redesSociais'
import { AlertCircle, Archive, Check, Copy, Eye, EyeOff, Loader2, Plus, RefreshCw, Search, Trash2, Upload, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { numeroLote, rotaDeLote, useSelecaoLote, type AcaoLote } from '~/composables/useSelecaoLote'

definePageMeta({
  // M-148: sub-aba do grupo Cadastros, em /cadastros/marcas; o endereço antigo
  // leva para cá (nuxt.config.ts, routeRules).
  path: '/cadastros/marcas',
  middleware: ['permission'],
  permission: { resource: 'marcas', action: 'view' },
})

// Espelha app/schemas/marcas.py::MarcaOut — sem senha, só `has_senha`
// (idem `has_sac_senha`); `has_logo` diz se tem logo sem trazer os bytes.
type MarcaOut = {
  id: string
  nome: string
  slug: string
  inpi_status: InpiStatus | string
  usuario: string | null
  has_senha: boolean
  email: string | null
  dominio_br: string | null
  dominio: string | null
  dono_dominio: string | null
  dominio_validade: string | null
  classe: string | null
  // M-152: as classes do INPI (1 a 45, até 6), em ordem numérica.
  classes_inpi: number[]
  funcao: string | null
  tipo: string | null
  obs: string | null
  ativo: boolean
  // Só leitura aqui (dono: aba Redes Sociais).
  sac_fone: string | null
  sac_email: string | null
  has_sac_senha: boolean
  whatsapp_verificacao_status: string
  whatsapp_verificacao_obs: string | null
  // Assinatura dos e-mails.
  company_id: string | null
  empresa_razao_social: string | null
  site: string | null
  has_logo: boolean
  created_at: string
  updated_at: string
  // M-857: os campos da M-855 (contrato_atendimento_1412.md, seção 2). Opcionais: o servidor de antes
  // não manda, e a tela cai no que já existe (ver "M-857: o que vem do servidor", abaixo).
  atendimento_sites?: boolean
  emails?: string[]
  emails_caixa?: EmailDaMarca[]
  dominios?: string[]
  logo_url?: string | null
  logo_fundo?: string | null
}

// Colunas de texto (M-556: editadas na janela, aberta pelo clique na linha). INPI e Classe abrem
// os menus de caixinhas na célula (M-151 / M-152).
type TextField = 'nome' | 'usuario' | 'email' | 'dono_dominio'
type EditField = 'inpi_status' | 'classes_inpi'

// Colunas na ordem da tela — thead, tbody e colspan saem daqui, então não
// desalinham (padrão dos loops de cadastros/index.vue). `truncate` = célula
// compacta com o texto inteiro no title.
type Col =
  | { kind: 'text'; key: TextField; label: string; th?: string; truncate?: boolean }
  | { kind: 'logo' | 'atendimento' | 'fone' | 'emails' | 'dominios' | 'inpi' | 'classes' | 'senha' | 'validade' | 'ativo'; key: string; label: string; th?: string }

// M-150: Marca | INPI | Classe | Usuário | Senha | E-mail | Domínio .br | Domínio | Dono |
// Validade domínio | Ativo | (lápis/lixeira). Saíram Empresa, Site, Função, Tipo e Obs.
// M-556: saiu a última (lápis/lixeira); antes de todas, a da caixinha de seleção (fora do COLS,
// sem título). A Marca vai escrita à esquerda: deixou de ser a 1ª célula da linha.
// M-857: Logo | Marca | Atendimento | Fone / WhatsApp | INPI | Classe | Usuário | Senha | Login |
// E-mail | Domínio | Dono | Validade domínio | Ativo. Logo e Marca à esquerda; o resto no centro.
const COLS: Col[] = [
  { kind: 'logo', key: 'logo', label: 'Logo', th: 'text-left' },
  { kind: 'text', key: 'nome', label: 'Marca', th: 'min-w-[120px] text-left' },
  { kind: 'atendimento', key: 'atendimento_sites', label: 'Atendimento', th: 'whitespace-nowrap' },
  { kind: 'fone', key: 'sac_fone', label: 'Fone / WhatsApp', th: 'whitespace-nowrap' },
  { kind: 'inpi', key: 'inpi_status', label: 'INPI', th: 'min-w-[110px]' },
  { kind: 'classes', key: 'classes_inpi', label: 'Classe', th: 'whitespace-nowrap' },
  { kind: 'text', key: 'usuario', label: 'Usuário', th: 'min-w-[120px]' },
  { kind: 'senha', key: 'senha', label: 'Senha', th: 'min-w-[120px]' },
  { kind: 'text', key: 'email', label: 'Login', th: 'min-w-[180px]', truncate: true },
  { kind: 'emails', key: 'emails', label: 'E-mail', th: 'min-w-[180px]' },
  { kind: 'dominios', key: 'dominios', label: 'Domínio', th: 'min-w-[140px]' },
  { kind: 'text', key: 'dono_dominio', label: 'Dono' },
  { kind: 'validade', key: 'dominio_validade', label: 'Validade domínio', th: 'whitespace-nowrap' },
  { kind: 'ativo', key: 'ativo', label: 'Ativo', th: 'w-16' },
]

// =========================================================== M-857: o que vem do servidor
// Os nomes da M-855 (contrato_atendimento_1412.md, seção 2), num lugar só:
//  - MarcaOut: `atendimento_sites`, `emails`, `emails_caixa` [{email, caixa: 'sac'|'admin'|null, envio:
//    ['sac'|'admin'] (as caixas de envio neste endereço), redes (é o e-mail do SAC das redes)}],
//    `dominios`, `logo_url` (o logo da assinatura: o próprio, com ?v=, ou o fixo de hoje), `logo_fundo`.
//  - PATCH /api/marcas/{id}: { atendimento_sites } · { emails } (a lista INTEIRA; M-874: sem a caixa
//    SAC/Admin, a caixa sai da marca junto) · { dominios } (a lista inteira). POST: { dominios } também.
//  - Logo: PUT/DELETE /api/marcas/{id}/logo (PNG, JPG ou GIF até 1 MB), o mesmo do "Escolher logo".
//  - Assinatura: GET /api/marca-emails/{marca_id}/assinatura?email=X (MarcaAssinaturaJanela.vue).
// Com o servidor de antes (sem esses campos), a tela cai no que já existe: e-mails = o sac_email; logo = o
// próprio, se houver. Domínio: só a lista (M-874).
type EmailDaMarca = { email: string; caixa: 'sac' | 'admin' | null; envio?: ('sac' | 'admin')[]; redes?: boolean }
const corpoAtendimento = (v: boolean) => ({ atendimento_sites: v })
const corpoEmails = (lista: string[]) => ({ emails: lista })
const corpoDominios = (lista: string[]) => ({ dominios: lista })
const rotaLogo = (m: Pick<MarcaOut, 'id'>) => `/api/marcas/${m.id}/logo`

const az = (a: string, b: string) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })
const semRepetir = (l: string[]) => {
  const vistos = new Set<string>()
  return l.filter((v) => {
    const k = v.toLowerCase()
    if (!v || vistos.has(k)) return false
    vistos.add(k)
    return true
  })
}
// O campo Domínio (M-874): separa por ponto e vírgula, vírgula ou espaço; minúsculo, sem repetir, A–Z.
// M-874 (trava): cada parte do campo Domínio limpa como a leitura dos e-mails a limpa (minúsculo, sem
// https:// ou http://, sem www., sem o caminho) — a mesma regra do servidor (schemas/marcas.py,
// limpar_dominio). O que não é domínio de marca para o Salvar com "Domínio inválido: <parte>" e o campo
// fica como a pessoa digitou: sem ponto, ponto na ponta ou "..", letra fora de a–z 0–9 - ., ou só o
// sufixo público (".com.br" faria a marca dona de todos os .com.br).
const SUFIXOS_PUBLICOS = new Set(['com', 'br', 'net', 'org', 'com.br', 'net.br', 'org.br', 'app.br', 'ind.br', 'edu.br', 'gov.br'])
function limparDominio(parte: string): string {
  const bruto = parte.trim()
  const d = bruto.toLowerCase().replace(/^https:\/\//, '').replace(/^http:\/\//, '').replace(/^www\./, '').split('/')[0]
  const ruim = !d.includes('.') || d.startsWith('.') || d.endsWith('.') || d.includes('..')
    || !/^[a-z0-9.-]+$/.test(d) || SUFIXOS_PUBLICOS.has(d) || d.length > 253
  if (ruim) throw new Error(`Domínio inválido: ${bruto}`)
  return d
}
const partesDominio = (v: string | null | undefined) => (v || '').split(/[\s,;]+/).filter(Boolean).map(limparDominio)
const dominiosDoCampo = (v: string) => semRepetir(partesDominio(v)).sort(az)

function atendimentoDe(m: MarcaOut): boolean {
  return !!m.atendimento_sites
}
// A lista da coluna E-mail: A–Z, sem repetir e NUNCA o login (`email`).
function emailsDe(m: MarcaOut): EmailDaMarca[] {
  const login = (m.email || '').trim().toLowerCase()
  const base: EmailDaMarca[] = m.emails_caixa
    ?? (m.emails ?? (m.sac_email ? [m.sac_email] : [])).map((email) => ({ email, caixa: null }))
  const vistos = new Set<string>()
  return base
    .map((e) => ({ ...e, email: e.email.trim().toLowerCase() }))
    .filter((e) => {
      if (!e.email || e.email === login || vistos.has(e.email)) return false
      vistos.add(e.email)
      return true
    })
    .sort((a, b) => az(a.email, b.email))
}
function dominiosDe(m: MarcaOut): string[] {
  const l = m.dominios ?? []
  return semRepetir(l.map((d) => d.trim().toLowerCase())).sort(az)
}
function logoDe(m: MarcaOut): string | null {
  if (m.logo_url !== undefined) return m.logo_url
  return m.has_logo ? logoSrc(m) : null
}
// M-874: o que sai junto quando o e-mail sai da lista. `envio` = as caixas de envio (SAC/Admin) naquele
// endereço; `redes` = é o e-mail do SAC das redes (Marcas x redes sociais). Sem os campos (servidor de
// antes), pela `caixa` e pelo sac_email.
function oQueSaiJunto(m: MarcaOut, e: EmailDaMarca): { envio: ('sac' | 'admin')[]; redes: boolean } {
  const redes = e.redes ?? e.email === (m.sac_email || '').trim().toLowerCase()
  const envio = e.envio ?? (e.caixa ? [e.caixa] : [])
  return { envio: [...envio].sort(), redes }
}
// A recusa do servidor: a frase da M-855 (detail.mensagem) ou o código traduzido.
function msgDoServidor(e: any): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object' && !Array.isArray(d) && d.mensagem) return String(d.mensagem)
  // M-874: a recusa do domínio vem com a frase pronta ("Domínio inválido: X").
  const dom = Array.isArray(d) ? d.find((x: any) => Array.isArray(x?.loc) && x.loc.includes('dominios')) : null
  if (dom?.msg) return String(dom.msg).replace(/^Value error,\s*/i, '')
  return apiErrMsg(e, MARCAS_ERROS)
}
const LOGO_PECA = {
  tipos: ['image/png', 'image/jpeg', 'image/gif'],
  extensoes: ['png', 'jpg', 'jpeg', 'gif'],
  maxBytes: 1_048_576,
  formatos: 'PNG, JPG ou GIF',
}
// As colunas da linha: a caixinha + as do COLS (o colspan de "carregando…" e de nenhuma marca).
const TOTAL_COLUNAS = COLS.length + 1

const { api } = useApi()
const canEdit = useCan('marcas', 'edit')
const canDelete = useCan('marcas', 'delete')

// Senhas reveladas na tabela (SPEC v2): id → plaintext só enquanto o olho
// está aberto; timer de auto-ocultar por id. Declarado ANTES do load() porque
// ele chama clearRevealed() já na carga inicial (top-level await).
const REVEAL_TTL_MS = 30_000
const revealed = ref<Set<string>>(new Set())
const revealedPasswords = ref<Map<string, string>>(new Map())
const revealTimers = new Map<string, ReturnType<typeof setTimeout>>()

function hideSenha(id: string) {
  revealed.value.delete(id)
  revealedPasswords.value.delete(id)
  const t = revealTimers.get(id)
  if (t) {
    clearTimeout(t)
    revealTimers.delete(id)
  }
}

function clearRevealed() {
  for (const t of revealTimers.values()) clearTimeout(t)
  revealTimers.clear()
  revealed.value.clear()
  revealedPasswords.value.clear()
}

const items = ref<MarcaOut[]>([])
const loading = ref(false)
const error = ref<string | null>(null)
const search = ref('')
// false = marcas ativas (default); true = aba "Inativas" (mesma ideia do
// toggle Arquivadas de store-info). A API filtra por ?ativo=.
const showInativas = ref(false)

async function load() {
  loading.value = true
  error.value = null
  // Recarregar descarta qualquer senha revelada (SPEC v2).
  clearRevealed()
  try {
    items.value = await api<MarcaOut[]>(`/api/marcas?ativo=${showInativas.value ? 'false' : 'true'}`)
  } catch (e: any) {
    error.value = apiErrMsg(e, MARCAS_ERROS)
  } finally {
    loading.value = false
  }
}

await load()

function toggleInativas() {
  showInativas.value = !showInativas.value
  load()
}

// Busca no cliente pelos mesmos campos do `search` da API (routers/marcas.py)
// + empresa e site (M-150: saíram da tela, mas o que a busca acha não muda; o
// texto antigo da Classe também). M-152: e pelo número INTEIRO da classe do
// INPI ("18" acha quem tem a 18; "1" não acha ninguém pela 18).
const filtered = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return items.value
  const n = /^\d{1,3}$/.test(q) ? Number(q) : null
  return items.value.filter((m) =>
    [m.nome, m.slug, dominiosDe(m).join(' '), m.classe, m.empresa_razao_social, m.site]
      .some((v) => (v || '').toLowerCase().includes(q))
    || (n !== null && (m.classes_inpi ?? []).includes(n)),
  )
})
// Filtrar também esconde o que estava revelado.
watch(search, () => clearRevealed())

function cell(row: MarcaOut, key: TextField): string | null {
  return row[key]
}

// Atualização de uma linha vinda da API (PATCH, PUT/DELETE do logo): muda no
// lugar pra célula/miniatura/modal (que apontam pro mesmo objeto) refletirem.
function applyRow(updated: MarcaOut): MarcaOut {
  const row = items.value.find((x) => x.id === updated.id)
  if (row) {
    Object.assign(row, updated)
    return row
  }
  return updated
}

// =========================================================== logo

// Miniatura: o `?v=updated_at` fura o cache (Cache-Control private,
// max-age=300 do GET /logo) quando o logo é trocado — o PUT bumpa updated_at.
function logoSrc(m: Pick<MarcaOut, 'id' | 'updated_at'>): string {
  return `/api/marcas/${m.id}/logo?v=${encodeURIComponent(m.updated_at)}`
}

// =========================================================== INPI (M-151)
// Só dois valores aparecem, em texto simples: "Aguardando" e "Registrado" (A–Z, a ordem das
// caixinhas). nao_registrado (o de marca nova), indeferido e expirado aparecem como "—": os
// cinco continuam valendo no banco e no servidor; nenhuma marca muda de valor sozinha.
const INPI_OPCOES: { valor: InpiStatus; label: string }[] = [
  { valor: 'aguardando', label: 'Aguardando' },
  { valor: 'registrado', label: 'Registrado' },
]
const INPI_NENHUM: InpiStatus = 'nao_registrado'

function inpiTexto(s: string): string {
  return INPI_OPCOES.find((o) => o.valor === s)?.label ?? '—'
}

// Escolha única: marcar a outra troca; desmarcar a marcada volta a nao_registrado ("—").
function inpiDepois(atual: string, valor: InpiStatus): InpiStatus {
  return atual === valor ? INPI_NENHUM : valor
}

// =========================================================== Classe (M-152)
const CLASSES_INPI = Array.from({ length: 45 }, (_, i) => i + 1)
const CLASSES_LIMITE = 6

function classesTexto(c: number[] | null | undefined): string {
  const l = [...(c ?? [])].sort((a, b) => a - b)
  return l.length ? l.join(', ') : '—'
}

// Com 6 marcadas, as outras ficam desativadas (desmarcar uma libera de novo).
function classeTravada(row: MarcaOut, n: number): boolean {
  const l = row.classes_inpi ?? []
  return !l.includes(n) && l.length >= CLASSES_LIMITE
}

// =========================================================== datas

// Data ISO → pt-BR sem `new Date(iso)` (que cai em UTC e volta um dia) —
// mesmo helper de faturas.vue.
function fmtDate(s: string | null) {
  if (!s) return '—'
  const [y, m, d] = s.split('-').map((n) => Number(n))
  if (!y || !m || !d) return s
  return new Date(y, m - 1, d).toLocaleDateString('pt-BR')
}

// Dias até a validade (negativo = já venceu). Compara datas locais (faturas.vue).
function daysUntil(s: string): number {
  const [y, m, d] = s.split('-').map((n) => Number(n))
  const venc = new Date(y, m - 1, d)
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  venc.setHours(0, 0, 0, 0)
  return Math.round((venc.getTime() - today.getTime()) / 86_400_000)
}

function validadeVencida(s: string | null): boolean {
  // Comparação de strings ISO com o hoje em BRT (lib/date) — sem Date/UTC.
  return !!s && s < isoToday()
}

function validadeClass(s: string | null): string {
  if (!s) return 'text-muted-foreground'
  if (validadeVencida(s)) return 'text-red-500 font-semibold'
  if (daysUntil(s) <= 90) return 'text-amber-500'
  return ''
}

// =========================================================== verde ao gravar
// O verde de 1,2 s na célula que gravou (INPI e Classe, no menu da célula). M-556: a edição direto
// na célula do texto (Marca, Usuário, E-mail, Domínio .br, Domínio, Dono) saiu — o clique na linha
// abre a janela do lápis, com os mesmos campos.
const flashed = ref<Set<string>>(new Set())

function isFlashed(id: string, field: EditField) {
  return flashed.value.has(`${id}::${field}`)
}

function flash(id: string, field: EditField) {
  const k = `${id}::${field}`
  flashed.value.add(k)
  setTimeout(() => flashed.value.delete(k), 1200)
}

// =========================================================== INPI (M-151): menu de caixinhas

// O id da marca com o menu do INPI aberto (um por vez). Clique fora / Esc fecham sem gravar.
const inpiAberto = ref<string | null>(null)

function abrirInpi(row: MarcaOut, aberto: boolean) {
  inpiAberto.value = aberto && canEdit.value ? row.id : null
}

// Marcar grava e fecha; marcar a outra troca; desmarcar a marcada grava nao_registrado.
async function escolherInpi(row: MarcaOut, valor: InpiStatus) {
  inpiAberto.value = null
  if (!canEdit.value) return
  const novo = inpiDepois(row.inpi_status, valor)
  if (novo === row.inpi_status) return
  try {
    const updated = await api<MarcaOut>(`/api/marcas/${row.id}`, { method: 'PATCH', body: { inpi_status: novo } })
    applyRow(updated)
    flash(row.id, 'inpi_status')
  } catch (e: any) {
    error.value = apiErrMsg(e, MARCAS_ERROS)
  }
}

// =========================================================== Classe (M-152): menu de caixinhas

// O id da marca com o menu das classes aberto. Fica aberto para marcar várias; fecha com clique
// fora ou Esc.
const classesAberto = ref<string | null>(null)

function abrirClasses(row: MarcaOut, aberto: boolean) {
  classesAberto.value = aberto && canEdit.value ? row.id : null
}

// Cada caixinha grava a lista inteira na hora (só `classes_inpi`; o texto antigo nunca vai). A
// célula muda na hora e os pedidos da mesma marca saem um depois do outro (fila): a lista que
// fica no servidor é a do último clique. Se um falhar, a linha volta ao que o servidor tem.
const classesFila = new Map<string, Promise<void>>()

function alternarClasse(row: MarcaOut, n: number): Promise<void> {
  if (!canEdit.value) return Promise.resolve()
  const atual = row.classes_inpi ?? []
  const marcada = atual.includes(n)
  if (!marcada && atual.length >= CLASSES_LIMITE) return Promise.resolve()
  const nova = marcada ? atual.filter((x) => x !== n) : [...atual, n].sort((a, b) => a - b)
  row.classes_inpi = nova
  const antes = classesFila.get(row.id) ?? Promise.resolve()
  const pedido: Promise<void> = antes.then(async () => {
    const ultimo = () => classesFila.get(row.id) === pedido
    try {
      const updated = await api<MarcaOut>(`/api/marcas/${row.id}`, { method: 'PATCH', body: { classes_inpi: nova } })
      if (ultimo()) {
        applyRow(updated)
        flash(row.id, 'classes_inpi')
      }
    } catch (e: any) {
      error.value = apiErrMsg(e, MARCAS_ERROS)
      if (ultimo()) {
        try {
          applyRow(await api<MarcaOut>(`/api/marcas/${row.id}`))
        } catch { /* fica o erro acima */ }
      }
    } finally {
      if (ultimo()) classesFila.delete(row.id)
    }
  })
  classesFila.set(row.id, pedido)
  return pedido
}

// =========================================================== ativo

const ativoBusy = ref<Set<string>>(new Set())

async function toggleAtivo(row: MarcaOut) {
  if (!canEdit.value || ativoBusy.value.has(row.id)) return
  ativoBusy.value.add(row.id)
  try {
    const updated = await api<MarcaOut>(`/api/marcas/${row.id}`, { method: 'PATCH', body: { ativo: !row.ativo } })
    // A lista é filtrada por ?ativo= — a marca muda de aba (Ativas ⇄
    // Inativas) e sai daqui, como o arquivar de store-info.
    items.value = items.value.filter((x) => x.id !== updated.id)
    hideSenha(row.id)
  } catch (e: any) {
    error.value = apiErrMsg(e, MARCAS_ERROS)
  } finally {
    ativoBusy.value.delete(row.id)
  }
}

// =========================================================== M-857: Atendimento (flag dos sites)
// A caixinha grava na hora (PATCH só com a flag). Muda na tela já; se o servidor recusar, volta ao que
// era e a recusa aparece em vermelho. Uma marca por vez (a caixinha dela fica desligada enquanto grava).
const atendimentoBusy = ref<Set<string>>(new Set())

async function alternarAtendimento(row: MarcaOut) {
  if (!canEdit.value || atendimentoBusy.value.has(row.id)) return
  const antes = atendimentoDe(row)
  row.atendimento_sites = !antes
  atendimentoBusy.value.add(row.id)
  error.value = null
  try {
    const updated = await api<MarcaOut>(`/api/marcas/${row.id}`, { method: 'PATCH', body: corpoAtendimento(!antes) })
    // Servidor de antes da M-855: responde 200 sem gravar (ignora o campo) — não fingir que gravou.
    if (!updated || typeof updated !== 'object' || !('atendimento_sites' in updated)) throw new Error('O servidor ainda não grava o Atendimento da marca; nada mudou.')
    applyRow(updated)
  } catch (e: any) {
    row.atendimento_sites = antes
    error.value = `${row.nome}: ${msgDoServidor(e)}`
  } finally {
    atendimentoBusy.value.delete(row.id)
  }
}

// =========================================================== M-857: Logo (a peça)
// Trocar/Tirar devolvem a MarcaOut: a linha muda no lugar (o logo novo aparece na hora).
function aoMudarLogo(r: unknown) {
  if (r && typeof r === 'object' && 'id' in r) applyRow(r as MarcaOut)
}
function aoErroLogo(row: MarcaOut, mensagem: string) {
  error.value = `${row.nome}: ${mensagem}`
}

// =========================================================== M-857: janela do e-mail
// Clique no e-mail (só marcas:edit): a janela lateral com a assinatura daquele e-mail. Não abre o
// Editar marca. Salvou alguma coisa lá dentro: relê a lista (a coluna E-mail muda junto).
const janelaEmail = ref<{ marca: MarcaOut; email: string; caixa: 'sac' | 'admin' | null } | null>(null)
function abrirEmail(row: MarcaOut, e: EmailDaMarca) {
  if (!canEdit.value) return
  janelaEmail.value = { marca: row, email: e.email, caixa: e.caixa }
}
async function aoSalvarJanela() {
  await load()
  const aberta = janelaEmail.value
  if (aberta) {
    const marca = items.value.find((x) => x.id === aberta.marca.id)
    if (marca) janelaEmail.value = { ...aberta, marca }
  }
}

// =========================================================== as marcadas (M-556)
// A peça de seleção da M-550: as linhas são as da tela (a busca e a aba Ativas/Inativas de agora);
// não guarda seleção. Cada ação manda as marcadas à rota de lote, que faz em CADA marca a ação de
// hoje; depois relê a lista (as inativadas, ativadas e excluídas saem desta aba; a recusada segue
// marcada).
const SEM_PERMISSAO = 'Sem permissão'
const rotaDasMarcas = (acao: string) => rotaDeLote<MarcaOut>({ api, url: `/api/marcas/${acao}`, idDe: (m) => m.id })
const rotaExcluir = rotaDasMarcas('excluir-varios')
// O conteúdo próprio da janela da lixeira (pedido do dono): o aviso de que não tem volta. A
// pergunta de hoje ("Excluir a marca …?") é a frase; o detalhe de cada marca (o que ela leva) vem
// do servidor, ao lado do nome.
function avisoExcluir(itens: MarcaOut[]): string {
  return itens.length === 1
    ? 'Irreversível: apaga a marca, as redes sociais (com usuário e senha) e os padrões de e-mail dela. Para guardar os dados, use Inativar.'
    : 'Irreversível: apaga as marcas, as redes sociais (com usuário e senha) e os padrões de e-mail delas. Para guardar os dados, use Inativar.'
}
// Inativar (nas Ativas) e Ativar (nas Inativas): o botão da coluna Ativo de hoje, nas marcadas.
const acaoInativar: AcaoLote<MarcaOut> = {
  chave: 'inativar',
  rotulo: 'Inativar',
  pode: canEdit,
  dica: SEM_PERMISSAO,
  lote: rotaDasMarcas('inativar-varios').lote,
}
const acaoAtivar: AcaoLote<MarcaOut> = {
  chave: 'ativar',
  rotulo: 'Ativar',
  pode: canEdit,
  dica: SEM_PERMISSAO,
  lote: rotaDasMarcas('ativar-varios').lote,
}
const selecao = useSelecaoLote<MarcaOut>({
  itens: filtered,
  idDe: (m) => m.id,
  nomeDe: (m) => m.nome,
  singular: 'marca',
  plural: 'marcas',
  genero: 'a',
  limparAo: [search, showInativas],
  excluir: {
    pode: canDelete,
    dica: SEM_PERMISSAO,
    detalhe: rotaExcluir.detalhe,
    lote: rotaExcluir.lote,
    frase: (l) => (l.length === 1 ? `Excluir a marca "${l[0].nome}"?` : `Excluir as ${numeroLote(l.length)} marcas marcadas?`),
  },
  extras: () => (showInativas.value ? [acaoAtivar] : [acaoInativar]),
  aoTerminar: () => load(),
})

// O Atualizar limpa a seleção e relê.
async function atualizar() {
  selecao.limpar()
  await load()
}

// Clicar na linha (menos a caixinha, a Senha, os menus do INPI e da Classe e o botão Ativo) abre a
// janela do lápis; só com marcas:edit, como o lápis de antes.
function abrirLinha(m: MarcaOut) {
  if (canEdit.value && !showModal.value) openEdit(m)
}

// =========================================================== senha (tabela)
// store-info.vue:725-762, com os cuidados da SPEC v2: revela só no clique,
// esconde sozinha em 30 s, e tudo some em recarregar/filtro/onUnmounted
// (estado e clearRevealed ficam declarados antes do load(), lá em cima).

async function toggleReveal(id: string) {
  if (revealed.value.has(id)) {
    hideSenha(id)
    return
  }
  try {
    const r = await api<{ senha: string }>(`/api/marcas/${id}/senha`)
    revealedPasswords.value.set(id, r.senha)
    revealed.value.add(id)
    revealTimers.set(id, setTimeout(() => hideSenha(id), REVEAL_TTL_MS))
  } catch (e: any) {
    error.value = apiErrMsg(e, MARCAS_ERROS)
  }
}

const copiedId = ref<string | null>(null)
async function copySenha(id: string) {
  // Se não está revelada, busca e escreve direto no clipboard — sem guardar.
  let pw = revealedPasswords.value.get(id)
  if (pw == null) {
    try {
      pw = (await api<{ senha: string }>(`/api/marcas/${id}/senha`)).senha
    } catch (e: any) {
      error.value = apiErrMsg(e, MARCAS_ERROS)
      return
    }
  }
  try {
    await navigator.clipboard.writeText(pw ?? '')
    copiedId.value = id
    setTimeout(() => { if (copiedId.value === id) copiedId.value = null }, 1200)
  } catch { /* clipboard indisponível */ }
}

onUnmounted(() => clearRevealed())

// =========================================================== modal
// Mesmo form pra "Nova marca" e "Editar marca" (cadastros/index.vue). Senha
// no padrão nf-cadastros.vue:575-600: <Input type=text> com
// -webkit-text-security (não aciona o gerenciador de senhas do navegador),
// olho revela a senha salva via GET /senha, "branco = manter" no editar,
// "limpar senha" manda senha: null. O campo é zerado ao fechar.

// M-150 / M-152: sem Empresa, Site, Classe, Função, Tipo e Obs (o corpo nunca os manda).
type MarcaForm = {
  nome: string
  // Pode vir indeferido/expirado da marca (as caixinhas mostram nenhuma marcada).
  inpi_status: InpiStatus | string
  usuario: string
  senha: string
  email: string
  // M-874: o campo "Domínio" (a lista `dominios` em texto, separada por "; ").
  dominios: string
  dono_dominio: string
  dominio_validade: string
  ativo: boolean
}

// M-151: marca nova nasce sem nenhuma caixinha do INPI marcada (grava nao_registrado).
function emptyForm(): MarcaForm {
  return {
    nome: '', inpi_status: INPI_NENHUM,
    usuario: '', senha: '', email: '',
    dominios: '', dono_dominio: '', dominio_validade: '',
    ativo: true,
  }
}

// As duas caixinhas do INPI na janela (escolha única, como na célula).
function escolherInpiNoForm(valor: InpiStatus) {
  form.value.inpi_status = inpiDepois(form.value.inpi_status, valor)
}

const showModal = ref(false)
const modalEditing = ref<MarcaOut | null>(null)
const form = ref<MarcaForm>(emptyForm())
const saving = ref(false)
const saveErr = ref<string | null>(null)
const senhaVisible = ref(false)
const senhaRevealing = ref(false)
// Senha salva que o olho trouxe do backend: se o campo continua igual a ela
// no salvar, não reenviamos (evita re-cifrar e trafegar a senha à toa).
const senhaRevelada = ref<string | null>(null)
// "limpar senha": o PATCH manda senha: null. Digitar uma senha nova vence.
const limparSenha = ref(false)

function resetSenhaState() {
  form.value.senha = ''
  senhaVisible.value = false
  senhaRevealing.value = false
  senhaRevelada.value = null
  limparSenha.value = false
}

function openNew() {
  form.value = emptyForm()
  modalEditing.value = null
  saveErr.value = null
  logoErr.value = null
  resetSenhaState()
  showModal.value = true
}

// M-857: a lista E-mail no Editar marca (só com o servidor da M-855, que manda `emails`). Fica na
// janela até o Salvar; o PATCH leva a lista INTEIRA só se ela mudou.
const formEmails = ref<string[]>([])
const novoEmail = ref('')
const novoEmailErr = ref<string | null>(null)
const temListaEmails = computed(() => !!modalEditing.value && modalEditing.value.emails !== undefined)
// M-874: a marca como o servidor a mandou no último Salvar (o aviso e as etiquetas "caixa" seguem ela);
// null = a da abertura da janela.
const marcaDoServidor = ref<MarcaOut | null>(null)
const linhasFormEmails = computed<EmailDaMarca[]>(() => {
  const m = modalEditing.value
  if (!m) return []
  const base = marcaDoServidor.value ?? m
  const caixas = new Map((base.emails_caixa ?? []).map((e) => [e.email.trim().toLowerCase(), e.caixa]))
  return emailsDe({ ...m, emails_caixa: undefined, emails: formEmails.value })
    .map((e) => ({ ...e, caixa: caixas.get(e.email) ?? null }))
})
// M-874: as caixas que a lixeira tirou da lista (o aviso laranja, com "desfazer"). Nada grava antes do
// Salvar; cancelar não muda nada.
type CaixaTirada = { email: string; texto: string; tambem: string | null }
const NOME_CAIXA = { sac: 'caixa SAC', admin: 'caixa Admin' } as const
const caixasTiradas = computed<CaixaTirada[]>(() => {
  const m = modalEditing.value
  if (!m || m.emails === undefined) return []
  const base = marcaDoServidor.value ?? m
  const fica = new Set(formEmails.value.map((v) => v.trim().toLowerCase()))
  // Só o que a PESSOA tirou (estava na lista quando a janela abriu); o que outra pessoa incluiu fica.
  const tinha = new Set(emailsDe(m).map((e) => e.email))
  const out: CaixaTirada[] = []
  for (const e of emailsDe(base)) {
    if (fica.has(e.email) || !tinha.has(e.email)) continue
    const { envio, redes } = oQueSaiJunto(base, e)
    if (envio.length) {
      const nomes = envio.map((t) => NOME_CAIXA[t]).join(' e a ')
      const sem = envio.map((t) => NOME_CAIXA[t]).join(' e sem ')
      out.push({
        email: e.email,
        texto: `${e.email} é a ${nomes} (de onde saem os e-mails da marca). Ao salvar, a marca fica sem ${sem}`,
        tambem: redes ? 'É também o e-mail do SAC das redes: fica vazio na Marcas x redes sociais (login das redes sem e-mail próprio, resposta e assinatura dos e-mails da marca, legendas).' : null,
      })
    } else if (redes) {
      out.push({
        email: e.email,
        texto: `${e.email} é o e-mail do SAC das redes. Ao salvar, ele fica vazio na Marcas x redes sociais (login das redes sem e-mail próprio, resposta e assinatura dos e-mails da marca, legendas)`,
        tambem: null,
      })
    }
  }
  return out
})
function desfazerTirada(email: string) {
  if (!formEmails.value.some((e) => e.trim().toLowerCase() === email)) formEmails.value = [...formEmails.value, email]
}
// M-874: a lista que o Salvar manda é a do servidor DE AGORA com o que a pessoa tirou e incluiu nesta
// janela: a lista agora apaga caixa, e um e-mail (ou caixa) que outra pessoa pôs enquanto a janela estava
// aberta não pode sair sem ninguém ter visto.
function listaComAsMudancas(agora: string[], antes: string[], depois: string[]): string[] {
  const n = (v: string) => v.trim().toLowerCase()
  const a = new Set(antes.map(n))
  const d = new Set(depois.map(n))
  const tirados = new Set([...a].filter((v) => !d.has(v)))
  const incluidos = [...d].filter((v) => !a.has(v))
  return semRepetir([...agora.map(n).filter((v) => v && !tirados.has(v)), ...incluidos]).sort(az)
}
function incluirEmailNoForm() {
  const v = novoEmail.value.trim().toLowerCase()
  novoEmailErr.value = null
  if (!v) return
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v)) { novoEmailErr.value = 'E-mail inválido.'; return }
  if ((form.value.email || '').trim().toLowerCase() === v) { novoEmailErr.value = 'Esse é o Login: ele não entra na lista E-mail.'; return }
  if (formEmails.value.some((e) => e.toLowerCase() === v)) { novoEmailErr.value = 'Esse e-mail já está na lista.'; return }
  formEmails.value = [...formEmails.value, v]
  novoEmail.value = ''
}
function tirarEmailDoForm(email: string) {
  formEmails.value = formEmails.value.filter((e) => e.trim().toLowerCase() !== email)
}
const mesmaLista = (a: string[], b: string[]) => {
  const x = semRepetir(a.map((v) => v.trim().toLowerCase())).sort()
  const y = semRepetir(b.map((v) => v.trim().toLowerCase())).sort()
  return x.length === y.length && x.every((v, i) => v === y[i])
}

function openEdit(m: MarcaOut) {
  marcaDoServidor.value = null
  formEmails.value = [...(m.emails ?? [])]
  novoEmail.value = ''
  novoEmailErr.value = null
  form.value = {
    nome: m.nome,
    inpi_status: m.inpi_status,
    usuario: m.usuario || '',
    senha: '',
    email: m.email || '',
    dominios: dominiosDe(m).join('; '),
    dono_dominio: m.dono_dominio || '',
    dominio_validade: m.dominio_validade || '',
    ativo: m.ativo,
  }
  modalEditing.value = m
  saveErr.value = null
  logoErr.value = null
  resetSenhaState()
  showModal.value = true
}

function closeModal() {
  showModal.value = false
  modalEditing.value = null
  marcaDoServidor.value = null
  // Zera a senha ao fechar — nada de plaintext sobrando no estado da tela.
  resetSenhaState()
}

async function toggleSenha() {
  if (senhaVisible.value) { senhaVisible.value = false; return }
  const m = modalEditing.value
  if (m && m.has_senha && !form.value.senha && !limparSenha.value) {
    senhaRevealing.value = true
    try {
      const r = await api<{ senha: string }>(`/api/marcas/${m.id}/senha`)
      form.value.senha = r.senha || ''
      senhaRevelada.value = form.value.senha
    } catch (e: any) { saveErr.value = apiErrMsg(e, MARCAS_ERROS); return }
    finally { senhaRevealing.value = false }
  }
  senhaVisible.value = true
}

function marcarLimparSenha() {
  limparSenha.value = true
  form.value.senha = ''
  senhaVisible.value = false
  senhaRevelada.value = null
}

// Corpo do POST/PATCH: texto vazio → null; validade "" → null; `senha` só
// entra quando digitada (e diferente da salva revelada) — ou null quando o
// usuário pediu pra limpar. `ativo` só no editar (criar nasce ativa).
// M-150 / M-152: empresa, site, classe, função, tipo e obs NUNCA vão (nem
// vazios): continuam guardados como estão. M-151: no editar, o INPI só vai
// se a pessoa mexeu nas caixinhas (indeferido/expirado não viram
// nao_registrado sozinhos); no criar, vai sempre (nenhuma = nao_registrado).
// M-874: dominio_br e dominio nunca vão (ficam no banco como estão); `dominios` (a lista do campo
// Domínio) vai no criar e, no editar, só se mudou.
function buildBody(
  f: MarcaForm,
  opts: { editing: boolean; limpar: boolean; senhaSalva: string | null; inpiAntes?: string | null; dominiosAntes?: string[] },
): Record<string, unknown> {
  const t = (s: string) => s.trim() || null
  const body: Record<string, unknown> = {
    nome: f.nome.trim(),
    usuario: t(f.usuario),
    email: t(f.email),
    dono_dominio: t(f.dono_dominio),
    dominio_validade: f.dominio_validade || null,
  }
  const doms = dominiosDoCampo(f.dominios)
  if (!opts.editing || !mesmaLista(doms, opts.dominiosAntes ?? [])) Object.assign(body, corpoDominios(doms))
  if (!opts.editing || f.inpi_status !== opts.inpiAntes) body.inpi_status = f.inpi_status
  if (opts.editing) body.ativo = f.ativo
  if (f.senha) {
    if (f.senha !== opts.senhaSalva) body.senha = f.senha
  } else if (opts.editing && opts.limpar) {
    body.senha = null
  }
  return body
}

async function saveModal() {
  if (!form.value.nome.trim()) { saveErr.value = 'Informe o nome'; return }
  saving.value = true
  saveErr.value = null
  const m = modalEditing.value
  try {
    const body = buildBody(form.value, {
      editing: !!m, limpar: limparSenha.value, senhaSalva: senhaRevelada.value, inpiAntes: m?.inpi_status ?? null,
      dominiosAntes: m ? dominiosDe(m) : [],
    })
    if (m) {
      // M-857: a lista E-mail (inteira), só quando mudou. M-874: em cima da lista de agora do servidor.
      if (m.emails !== undefined && !mesmaLista(formEmails.value, m.emails)) {
        const agora = await api<MarcaOut>(`/api/marcas/${m.id}`)
        // Um e-mail tirado que virou caixa (ou deixou de ser) enquanto a janela estava aberta: o aviso
        // laranja muda e o Salvar para, para a pessoa ver antes de a caixa sair.
        const avisoAntes = JSON.stringify(caixasTiradas.value)
        marcaDoServidor.value = agora
        if (JSON.stringify(caixasTiradas.value) !== avisoAntes) {
          saveErr.value = 'A marca mudou enquanto a janela estava aberta: confira o aviso e salve de novo.'
          return
        }
        Object.assign(body, corpoEmails(listaComAsMudancas(agora.emails ?? m.emails, m.emails, formEmails.value)))
      }
      const updated = await api<MarcaOut>(`/api/marcas/${m.id}`, { method: 'PATCH', body })
      if (updated.ativo === !showInativas.value) applyRow(updated)
      else items.value = items.value.filter((x) => x.id !== m.id) // trocou de aba
      hideSenha(m.id)
      // A janela da assinatura aberta nesta marca: segue com a marca nova; o e-mail dela saiu, fecha.
      const aberta = janelaEmail.value
      if (aberta && aberta.marca.id === m.id) {
        const ficou = emailsDe(updated).find((e) => e.email === aberta.email)
        janelaEmail.value = ficou ? { marca: updated, email: ficou.email, caixa: ficou.caixa } : null
      }
    } else {
      const created = await api<MarcaOut>('/api/marcas', { method: 'POST', body })
      if (!showInativas.value) {
        items.value = [...items.value, created].sort((a, b) => a.nome.localeCompare(b.nome, 'pt-BR', { sensitivity: 'base' }))
      }
    }
    closeModal()
  } catch (e: any) {
    saveErr.value = msgDoServidor(e)
  } finally {
    saving.value = false
  }
}

// =========================================================== logo (modal de edição)
// O logo não passa pelo form: o PUT multipart sobe na hora em que o arquivo é
// escolhido (spinner no botão) e a linha/modal recarregam com o MarcaOut que
// volta. O ui <Input> não suporta type=file, daí o <input> nativo escondido
// disparado pelo botão "Escolher logo" (padrão de logistica/chamados). Em
// "Nova marca" ainda não há id — o modal só avisa pra salvar antes.

// Mesmos limites do backend (routers/marcas.py: ≤ 1 MB, png/jpeg/gif pelos
// magic bytes) — checar aqui evita subir 5 MB pra receber um 413.
const LOGO_MAX_BYTES = 1_048_576
const LOGO_TIPOS = ['image/png', 'image/jpeg', 'image/gif']
const LOGO_ACCEPT = LOGO_TIPOS.join(',')

const logoInputRef = ref<HTMLInputElement | null>(null)
const logoBusy = ref(false)
const logoErr = ref<string | null>(null)

// null = pode subir; senão a mensagem (mesmos textos do MARCAS_ERROS). Tipo
// vazio (navegador não soube) passa — o backend valida pelos magic bytes.
function checkLogoFile(f: { size: number; type: string }): string | null {
  if (f.size > LOGO_MAX_BYTES) return MARCAS_ERROS.logo_too_large
  if (f.type && !LOGO_TIPOS.includes(f.type)) return MARCAS_ERROS.logo_tipo_invalido
  return null
}

function pickLogo() {
  if (logoBusy.value) return
  logoInputRef.value?.click()
}

function onLogoChange(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = '' // permite escolher o mesmo arquivo de novo
  if (file) void uploadLogo(file)
}

async function uploadLogo(file: File) {
  const m = modalEditing.value
  if (!m || logoBusy.value) return
  const msg = checkLogoFile(file)
  if (msg) { logoErr.value = msg; return }
  logoBusy.value = true
  logoErr.value = null
  try {
    const fd = new FormData()
    fd.append('file', file)
    const updated = await api<MarcaOut>(`/api/marcas/${m.id}/logo`, { method: 'PUT', body: fd })
    modalEditing.value = applyRow(updated)
  } catch (e: any) {
    logoErr.value = apiErrMsg(e, MARCAS_ERROS)
  } finally {
    logoBusy.value = false
  }
}

async function removeLogo() {
  const m = modalEditing.value
  if (!m || !m.has_logo || logoBusy.value) return
  if (!confirm(`Remover o logo de "${m.nome}"?`)) return
  logoBusy.value = true
  logoErr.value = null
  try {
    const updated = await api<MarcaOut>(`/api/marcas/${m.id}/logo`, { method: 'DELETE' })
    modalEditing.value = applyRow(updated)
  } catch (e: any) {
    logoErr.value = apiErrMsg(e, MARCAS_ERROS)
  } finally {
    logoBusy.value = false
  }
}
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- M-414 (03/12/2026): o topo de Cadastros (components/CadastrosTopo.vue). Barra da esquerda:
         busca de 384 × 28px com a lupa (em tela menor, a largura que couber) | Inativas (ligado =
         cheio na cor do tema) | Atualizar | + Nova marca.
         M-556: Atualizar (limpa a seleção e relê) | + Incluir (branco; a janela do "+ Nova marca",
         que sai; como ele, só com marcas:edit) e, à direita, a barra da peça da M-550:
         Selecionar todos | Inativar (em Inativas, Ativar) | lixeira | "9 marcas · 0 selecionadas" ×. -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <template #barra>
        <div class="relative flex-1 min-w-[200px] max-w-sm" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="search"
            type="text"
            placeholder="buscar marca, domínio"
            class="h-7 w-full rounded border border-input bg-background pl-7 pr-2 py-0 text-sm"
            data-campo="busca"
          />
        </div>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :class="{ 'btn-primary': showInativas }"
          :disabled="loading"
          :title="showInativas ? 'Voltar às marcas ativas' : 'Ver marcas inativas'"
          data-acao="inativas"
          @click="toggleInativas"
        >
          <Archive class="size-4 mr-1" /> {{ showInativas ? 'Ativas' : 'Inativas' }}
        </button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': loading }" /> Atualizar
        </button>
        <button v-if="canEdit" type="button" class="btn btn-sm h-7 py-0" :disabled="showModal" data-acao="incluir" @click="openNew">
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <SelecaoLoteBarra :selecao="selecao">
          <!-- A lixeira: o aviso de que não tem volta (o Inativar e o Ativar não têm conteúdo próprio). -->
          <template #janela="{ acao, itens }">
            <p
              v-if="acao?.chave === 'excluir'"
              class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive"
              data-aviso="irreversivel"
            >{{ avisoExcluir(itens) }}</p>
          </template>
        </SelecaoLoteBarra>
      </template>
    </CadastrosTopo>

    <div v-if="error" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2">
      <AlertCircle class="h-4 w-4" /> {{ error }}
    </div>
    <!-- M-556: o fim do Inativar, Ativar ou Excluir: "2 inativadas" e, em vermelho, as recusadas com
         o motivo; as notas ("já estava inativa", "não encontrada") em cinza. -->
    <SelecaoLoteResultado :selecao="selecao" />

    <!-- Células com recuo 6px 8px, linhas de 32px. Os menus do INPI e da Classe vão para o <body>
         (PopoverPortal): a moldura não os corta; o botão da célula é a âncora (o menu abre 6px
         abaixo dele = logo abaixo da célula).
         M-241 (02/12/2026): tabela no padrão do tema (.tabela-padrao, globals.css): cabeçalho e
         linha com o mouse na cor do tema, células brancas 12px/400 pretas (Senha sem mono), tudo
         no centro e só a 1ª coluna (Marca) à esquerda, sem linha vertical; uma moldura só, a de
         fora (0,75px, raio 4px). Saíram a borda, o fundo cinza, o hover, o negrito, o cinza e o
         alinhamento próprios das células, que venciam os comuns. Ficam o contorno azul de
         edição, o verde ao gravar, a validade vermelha/âmbar e os selos de Ativo.
         M-414 (03/12/2026): só a moldura muda — 13px abaixo da barra; a partir de 1024px rola por
         dentro com o cabeçalho parado, até calc(100vh − 340px; 290 até a M-692, que trouxe a 3ª fileira) e nunca menos de 240px.
         M-556: a 1ª coluna é a da caixinha de seleção (32px, cabeçalho vazio); saiu a última (lápis
         e lixeira). A Marca fica à esquerda (escrito: a .tabela-padrao põe só a 1ª célula). -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))]">
      <table class="tabela-padrao w-full text-sm border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="px-2 py-2 w-8" aria-label="Seleção" data-coluna="selecao"></th>
            <th
              v-for="col in COLS"
              :key="col.key"
              class="px-2 py-2"
              :class="col.th"
              :data-coluna="col.key"
            >{{ col.label }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading && !items.length">
            <td :colspan="TOTAL_COLUNAS" class="text-center py-6 text-xs text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-else-if="!filtered.length">
            <td :colspan="TOTAL_COLUNAS" class="text-center py-8 text-xs text-muted-foreground">
              nenhuma marca{{ showInativas ? ' inativa' : '' }}{{ search ? ' encontrada' : ' cadastrada' }}
            </td>
          </tr>

          <!-- M-556: clicar na linha abre a janela do lápis (só com marcas:edit; pelo teclado, Tab até
               a linha e Enter). A caixinha só marca; a Senha, os menus do INPI e da Classe e o botão
               Ativo fazem o que faziam (nenhum deles abre a janela). -->
          <tr
            v-for="row in filtered"
            :key="row.id"
            class="h-8"
            :class="{ 'cursor-pointer': canEdit }"
            :tabindex="canEdit ? 0 : undefined"
            :data-marca="row.nome"
            @click="abrirLinha(row)"
            @keydown.enter.self="abrirLinha(row)"
          >
            <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="row" />
            </td>
            <template v-for="col in COLS" :key="col.key">
              <!-- M-857 Logo: a peça da coluna Símbolo do cadastro Plataforma (M-783). Altura 22px, largo
                   até 64px; Trocar/Tirar não abrem o Editar marca e são só de quem edita marca. -->
              <td v-if="col.kind === 'logo'" class="px-2 py-1 text-left whitespace-nowrap" data-coluna="logo" @click.stop>
                <SimboloTrocarTirar
                  :src="logoDe(row)"
                  :fundo="row.logo_fundo ?? null"
                  :proprio="row.has_logo"
                  :pode-editar="canEdit"
                  :rota="rotaLogo(row)"
                  :tipos="LOGO_PECA.tipos"
                  :extensoes="LOGO_PECA.extensoes"
                  :max-bytes="LOGO_PECA.maxBytes"
                  :formatos="LOGO_PECA.formatos"
                  :largura-max="64"
                  :erros="MARCAS_ERROS"
                  :rotulo="`o logo de ${row.nome}`"
                  @trocou="aoMudarLogo"
                  @tirou="aoMudarLogo"
                  @erro="(m: string) => aoErroLogo(row, m)"
                />
              </td>

              <!-- M-857 Atendimento: a flag dos SITES (marcada = os e-mails desta marca na Caixa). Grava
                   na hora; quem não edita marca vê a caixinha desligada. -->
              <td v-else-if="col.kind === 'atendimento'" class="px-2 py-1 text-center" data-coluna="atendimento" @click.stop>
                <input
                  type="checkbox"
                  class="size-4 align-middle accent-primary"
                  :checked="atendimentoDe(row)"
                  :disabled="!canEdit || atendimentoBusy.has(row.id)"
                  :title="canEdit ? 'Marcada: os e-mails desta marca aparecem na Caixa do Atendimento.' : 'Só quem edita marca'"
                  :aria-label="`Atendimento de ${row.nome}`"
                  data-acao="atendimento"
                  @change="alternarAtendimento(row)"
                />
              </td>

              <!-- M-857 Fone / WhatsApp: o sac_fone (dono: Marcas x redes sociais), só mostra. -->
              <td v-else-if="col.kind === 'fone'" class="px-2 py-1.5 whitespace-nowrap" data-coluna="fone">
                <span :class="{ 'text-muted-foreground': !row.sac_fone }">{{ row.sac_fone ? fmtFone(row.sac_fone) : '—' }}</span>
              </td>

              <!-- M-857 E-mail: a lista (sem o Login), um por linha, A–Z. Quem edita marca clica e abre a
                   janela da assinatura (não o Editar marca). -->
              <td v-else-if="col.kind === 'emails'" class="px-2 py-1" data-coluna="emails" @click.stop>
                <template v-if="emailsDe(row).length">
                  <div v-for="e in emailsDe(row)" :key="e.email" class="leading-5">
                    <button
                      v-if="canEdit"
                      type="button"
                      class="text-primary hover:underline break-all"
                      :title="`Ver a assinatura de ${e.email}`"
                      :data-email="e.email"
                      data-acao="email"
                      @click="abrirEmail(row, e)"
                    >{{ e.email }}</button>
                    <span v-else class="break-all" :data-email="e.email">{{ e.email }}</span>
                  </div>
                </template>
                <span v-else class="text-muted-foreground">—</span>
              </td>

              <!-- M-857 Domínio: a lista `dominios`, um por linha, A–Z. -->
              <td v-else-if="col.kind === 'dominios'" class="px-2 py-1" data-coluna="dominios">
                <template v-if="dominiosDe(row).length">
                  <div v-for="d in dominiosDe(row)" :key="d" class="leading-5 break-all">{{ d }}</div>
                </template>
                <span v-else class="text-muted-foreground">—</span>
              </td>

              <!-- texto (nome, usuário, login, dono): edita na janela (clique na linha) -->
              <td
                v-else-if="col.kind === 'text'"
                class="px-2 py-1.5"
                :class="[
                  col.truncate ? 'max-w-[240px]' : '',
                  col.key === 'nome' ? 'text-left' : '',
                  { 'opacity-50': col.key === 'nome' && !row.ativo },
                ]"
                :title="col.truncate ? (cell(row, col.key) || '') : (col.key === 'nome' ? row.slug : undefined)"
                :data-coluna="col.key"
              >
                <!-- Marca: só o nome (M-857: o logo tem coluna própria, antes da Marca). -->
                <span v-if="col.key === 'nome'" class="block truncate">{{ row.nome }}</span>
                <span
                  v-else
                  :class="{ 'block truncate': col.truncate, 'text-muted-foreground': !cell(row, col.key) }"
                >
                  {{ cell(row, col.key) || '—' }}
                </span>
              </td>

              <!-- M-151 INPI: texto simples ("Aguardando" / "Registrado"; o resto "—"), sem selo nem
                   cor. Com edit, o clique abre logo abaixo da célula as duas caixinhas (escolha única). -->
              <td
                v-else-if="col.kind === 'inpi'"
                class="px-2 py-1.5"
                :class="{
                  'ring-2 ring-blue-500 ring-inset': inpiAberto === row.id,
                  'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'inpi_status'),
                }"
                data-coluna="inpi"
                @click.stop
              >
                <PopoverRoot v-if="canEdit" :open="inpiAberto === row.id" @update:open="(v) => abrirInpi(row, v)">
                  <PopoverTrigger as-child>
                    <button type="button" class="block w-full text-center" :title="`INPI de ${row.nome}`" data-acao="inpi">
                      {{ inpiTexto(row.inpi_status) }}
                    </button>
                  </PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent
                      side="bottom"
                      align="start"
                      :side-offset="6"
                      :collision-padding="8"
                      data-menu-inpi
                      class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
                    >
                      <label
                        v-for="o in INPI_OPCOES"
                        :key="o.valor"
                        class="flex cursor-pointer items-center gap-2 rounded px-1 text-xs font-normal leading-6 text-foreground hover:bg-muted/50"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="row.inpi_status === o.valor"
                          :data-valor="o.valor"
                          @change="escolherInpi(row, o.valor)"
                        />
                        {{ o.label }}
                      </label>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
                <span v-else>{{ inpiTexto(row.inpi_status) }}</span>
              </td>

              <!-- M-152 Classe: as classes do INPI em ordem numérica ("9, 18, 35"; sem classe "—"), sem
                   quebrar linha. Com edit, o clique abre a grade 1–45 (até 6); cada caixinha grava. -->
              <td
                v-else-if="col.kind === 'classes'"
                class="px-2 py-1.5 whitespace-nowrap"
                :class="{
                  'ring-2 ring-blue-500 ring-inset': classesAberto === row.id,
                  'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(row.id, 'classes_inpi'),
                }"
                data-coluna="classes"
                @click.stop
              >
                <PopoverRoot v-if="canEdit" :open="classesAberto === row.id" @update:open="(v) => abrirClasses(row, v)">
                  <PopoverTrigger as-child>
                    <button type="button" class="block w-full text-center whitespace-nowrap" :title="`Classes do INPI de ${row.nome}`" data-acao="classes">
                      {{ classesTexto(row.classes_inpi) }}
                    </button>
                  </PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent
                      side="bottom"
                      align="start"
                      :side-offset="6"
                      :collision-padding="8"
                      data-menu-classes
                      class="z-[70] w-[330px] max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
                    >
                      <div class="px-1 pb-1 text-xs text-muted-foreground" data-contador-classes>
                        Classes do INPI — até {{ CLASSES_LIMITE }} ({{ (row.classes_inpi ?? []).length }} de {{ CLASSES_LIMITE }})
                      </div>
                      <div class="grid grid-cols-5 border-t pt-1">
                        <label
                          v-for="n in CLASSES_INPI"
                          :key="n"
                          class="flex items-center gap-2 rounded px-1 text-xs font-normal leading-6"
                          :class="classeTravada(row, n) ? 'cursor-default text-gray-400' : 'cursor-pointer text-foreground hover:bg-muted/50'"
                        >
                          <input
                            type="checkbox"
                            class="size-4 shrink-0 accent-primary"
                            :checked="(row.classes_inpi ?? []).includes(n)"
                            :disabled="classeTravada(row, n)"
                            :data-classe="n"
                            @change="alternarClasse(row, n)"
                          />
                          {{ n }}
                        </label>
                      </div>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
                <span v-else>{{ classesTexto(row.classes_inpi) }}</span>
              </td>

              <!-- senha: nunca inline; olho/copiar só com edit (GET /senha exige edit). M-556: o clique
                   aqui não abre a janela. -->
              <td v-else-if="col.kind === 'senha'" class="px-2 py-1.5" data-coluna="senha" @click.stop>
                <div class="flex items-center justify-center gap-1 group">
                  <span
                    class="truncate flex-1 text-center"
                    :class="{ 'text-muted-foreground': !row.has_senha }"
                  >
                    {{ row.has_senha ? (revealed.has(row.id) ? (revealedPasswords.get(row.id) || '••••') : '••••••••') : '—' }}
                  </span>
                  <button
                    v-if="row.has_senha && canEdit"
                    type="button"
                    class="opacity-0 group-hover:opacity-100 transition-opacity p-0.5 hover:bg-muted rounded"
                    :title="revealed.has(row.id) ? 'Ocultar' : 'Mostrar senha'"
                    @click="toggleReveal(row.id)"
                  >
                    <EyeOff v-if="revealed.has(row.id)" class="h-3 w-3" />
                    <Eye v-else class="h-3 w-3" />
                  </button>
                  <button
                    v-if="row.has_senha && canEdit"
                    type="button"
                    class="opacity-0 group-hover:opacity-100 transition-opacity p-0.5 hover:bg-muted rounded"
                    :title="copiedId === row.id ? 'Copiado!' : 'Copiar senha'"
                    @click="copySenha(row.id)"
                  >
                    <Check v-if="copiedId === row.id" class="h-3 w-3 text-emerald-600" />
                    <Copy v-else class="h-3 w-3" />
                  </button>
                </div>
              </td>

              <!-- validade do domínio: vermelho vencida, âmbar < 90 dias; edita no modal -->
              <td
                v-else-if="col.kind === 'validade'"
                class="px-2 py-1.5 whitespace-nowrap"
                :class="validadeClass(row.dominio_validade)"
                :title="row.dominio_validade ? `${daysUntil(row.dominio_validade)} dia(s)` : ''"
              >
                {{ fmtDate(row.dominio_validade) }}{{ validadeVencida(row.dominio_validade) ? ' (vencida)' : '' }}
              </td>

              <!-- ativo: botão-pill do SegmentRow (toggle PATCH {ativo}). M-556: o clique aqui não abre a
                   janela. -->
              <td v-else-if="col.kind === 'ativo'" class="px-2 py-1.5" data-coluna="ativo" @click.stop>
                <button
                  v-if="canEdit"
                  type="button"
                  class="px-2 py-0.5 rounded text-[11px] font-medium disabled:opacity-50"
                  :class="row.ativo
                    ? 'bg-emerald-100 dark:bg-emerald-900/40 text-emerald-700 dark:text-emerald-300'
                    : 'bg-muted text-muted-foreground'"
                  :disabled="ativoBusy.has(row.id)"
                  :title="row.ativo ? 'Inativar marca' : 'Reativar marca'"
                  @click="toggleAtivo(row)"
                >
                  {{ row.ativo ? 'ativa' : 'inativa' }}
                </button>
                <span v-else class="text-[11px]" :class="row.ativo ? 'text-emerald-600' : 'text-muted-foreground'">
                  {{ row.ativo ? 'sim' : 'não' }}
                </span>
              </td>

            </template>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- modal Nova marca / Editar marca -->
    <div v-if="showModal" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="closeModal">
      <div class="bg-background border rounded-lg w-full max-w-2xl p-5 space-y-4 max-h-[90vh] overflow-auto">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">{{ modalEditing ? 'Editar marca' : 'Nova marca' }}</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="closeModal">
            <X class="size-4" />
          </Button>
        </div>

        <!-- Logo: sobe na hora (PUT multipart) — só depois da marca existir -->
        <div class="rounded-md border bg-muted/30 px-3 py-2">
          <div class="flex items-center gap-3">
            <Label class="shrink-0">Logo</Label>
            <template v-if="modalEditing">
              <img
                v-if="modalEditing.has_logo"
                :src="logoSrc(modalEditing)"
                :alt="`logo ${modalEditing.nome}`"
                class="h-12 max-w-[160px] rounded border bg-white object-contain"
              />
              <span v-else class="text-xs text-muted-foreground">sem logo</span>
              <input
                ref="logoInputRef"
                type="file"
                :accept="LOGO_ACCEPT"
                class="hidden"
                :disabled="logoBusy"
                @change="onLogoChange"
              />
              <Button size="sm" variant="outline" class="ml-auto" :disabled="logoBusy" @click="pickLogo">
                <Loader2 v-if="logoBusy" class="size-4 mr-1 animate-spin" />
                <Upload v-else class="size-4 mr-1" />
                {{ modalEditing.has_logo ? 'Trocar logo' : 'Escolher logo' }}
              </Button>
              <Button
                v-if="modalEditing.has_logo"
                size="sm"
                variant="ghost"
                class="text-destructive"
                :disabled="logoBusy"
                @click="removeLogo"
              >
                <Trash2 class="size-4 mr-1" /> Remover logo
              </Button>
            </template>
            <span v-else class="text-xs text-muted-foreground">salve a marca para enviar o logo</span>
          </div>
          <p class="text-[11px] text-muted-foreground mt-1">
            PNG, JPG ou GIF até 1 MB — usada na assinatura dos e-mails e na miniatura da lista.
          </p>
          <p v-if="logoErr" class="text-xs text-red-500 mt-1">erro: {{ logoErr }}</p>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div>
            <Label>Nome *</Label>
            <Input v-model="form.nome" required placeholder="poofy" @keydown.enter="saveModal" />
          </div>
          <!-- M-151: as mesmas duas caixinhas da célula, sem cor (marca nova: nenhuma marcada). -->
          <div data-campo="inpi">
            <Label>INPI</Label>
            <div class="flex h-10 items-center gap-4">
              <label v-for="o in INPI_OPCOES" :key="o.valor" class="flex cursor-pointer items-center gap-2 text-sm font-normal">
                <input
                  type="checkbox"
                  class="size-4 shrink-0"
                  :checked="form.inpi_status === o.valor"
                  :data-valor="o.valor"
                  @change="escolherInpiNoForm(o.valor)"
                />
                {{ o.label }}
              </label>
            </div>
          </div>
          <div>
            <Label>Usuário</Label>
            <Input v-model="form.usuario" autocomplete="off" />
          </div>
          <div>
            <div class="flex items-center justify-between">
              <Label>Senha</Label>
              <button
                v-if="modalEditing?.has_senha && !limparSenha"
                type="button"
                class="text-[11px] text-muted-foreground hover:text-destructive underline underline-offset-2"
                title="Remove a senha salva ao salvar"
                @click="marcarLimparSenha"
              >
                limpar senha
              </button>
            </div>
            <div class="relative">
              <Input
                v-model="form.senha"
                type="text"
                autocomplete="off"
                data-1p-ignore
                data-lpignore="true"
                data-form-type="other"
                name="marca-secret"
                class="pr-9"
                :style="senhaVisible ? undefined : { WebkitTextSecurity: 'disc' }"
                :placeholder="modalEditing ? (limparSenha ? 'será removida ao salvar' : 'branco = manter') : ''"
              />
              <button
                type="button"
                class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground disabled:opacity-50"
                :disabled="senhaRevealing"
                :title="senhaVisible ? 'ocultar' : 'ver senha salva'"
                @click="toggleSenha"
              >
                <Loader2 v-if="senhaRevealing" class="size-4 animate-spin" />
                <EyeOff v-else-if="senhaVisible" class="size-4" />
                <Eye v-else class="size-4" />
              </button>
            </div>
            <p v-if="limparSenha" class="text-[11px] text-amber-600 dark:text-amber-400 mt-1">
              a senha salva será removida ao salvar ·
              <button type="button" class="underline underline-offset-2" @click="limparSenha = false">desfazer</button>
            </p>
          </div>
          <!-- M-857: o campo `email` (acesso do INPI) agora se chama Login; não entra na lista E-mail. -->
          <div>
            <Label>Login</Label>
            <Input v-model="form.email" type="email" autocomplete="off" data-campo="login" />
          </div>
          <div>
            <Label>Dono do domínio</Label>
            <Input v-model="form.dono_dominio" placeholder="omar, jessica…" />
          </div>
          <!-- M-874: um campo Domínio só (a lista inteira, A–Z, separada por "; "); saiu o "Domínio .br". -->
          <div>
            <Label>Domínio</Label>
            <Input v-model="form.dominios" placeholder="marca.com.br; marca.com" autocomplete="off" data-campo="dominios" />
          </div>
          <div>
            <Label>Validade do domínio</Label>
            <Input v-model="form.dominio_validade" type="date" />
          </div>
        </div>
        <!-- M-150 / M-152: saíram Empresa e Site (editados em Cadastros › E-mails), Classe (marcada
             na tabela), Função, Tipo e Observação (ficam guardados). -->

        <!-- M-857: a lista E-mail (a da coluna). + Incluir põe outro. Vai no Salvar, inteira, só se mudou.
             M-874: lixeira em todos, também na caixa SAC, na Admin e no e-mail do SAC das redes; tirar a
             caixa mostra o aviso laranja (11px) com "desfazer" e, no Salvar, a caixa sai da marca. -->
        <div v-if="temListaEmails" class="rounded-md border px-3 py-2 space-y-1" data-campo="emails">
          <Label>E-mail</Label>
          <p v-if="!linhasFormEmails.length" class="text-xs text-muted-foreground">nenhum e-mail</p>
          <div v-for="e in linhasFormEmails" :key="e.email" class="flex items-center gap-2 text-sm" :data-email="e.email">
            <span class="break-all">{{ e.email }}</span>
            <span v-if="e.caixa" class="text-[11px] text-muted-foreground">caixa {{ e.caixa === 'sac' ? 'SAC' : 'Admin' }}</span>
            <button
              v-if="canEdit"
              type="button"
              class="ml-auto p-1 rounded text-muted-foreground hover:text-destructive hover:bg-muted"
              :title="`Tirar ${e.email} da lista`"
              :aria-label="`Tirar ${e.email} da lista`"
              data-acao="tirar-email"
              @click="tirarEmailDoForm(e.email)"
            >
              <Trash2 class="size-3.5" />
            </button>
          </div>
          <div v-for="c in caixasTiradas" :key="c.email" class="text-[11px] text-amber-600 dark:text-amber-400" data-aviso="caixa-tirada" :data-email="c.email">
            <p>
              {{ c.texto }} ·
              <button type="button" class="underline underline-offset-2" data-acao="desfazer-caixa" @click="desfazerTirada(c.email)">desfazer</button>
            </p>
            <p v-if="c.tambem">{{ c.tambem }}</p>
          </div>
          <div v-if="canEdit" class="flex items-center gap-2 pt-1">
            <Input v-model="novoEmail" type="email" autocomplete="off" placeholder="outro@marca.com.br" class="h-8" data-campo="novo-email" @keydown.enter.prevent="incluirEmailNoForm" />
            <Button size="sm" variant="outline" data-acao="incluir-email" @click="incluirEmailNoForm"><Plus class="size-4 mr-1" /> Incluir</Button>
          </div>
          <p v-if="novoEmailErr" class="text-xs text-red-500">{{ novoEmailErr }}</p>
        </div>

        <!-- Fone/e-mail das redes e do SAC: só informação — o dono é a aba Redes Sociais -->
        <p v-if="modalEditing" class="text-xs text-muted-foreground">
          Redes / SAC:
          <span :class="{ italic: !modalEditing.sac_fone }">{{ modalEditing.sac_fone ? fmtFone(modalEditing.sac_fone) : 'sem fone' }}</span>
          ·
          <span :class="{ italic: !modalEditing.sac_email }">{{ modalEditing.sac_email || 'sem e-mail' }}</span>
          ·
          <NuxtLink to="/cadastros/redes-sociais" class="underline underline-offset-2 hover:text-foreground">editar em Cadastros › Marketing › Marcas x redes sociais</NuxtLink>
        </p>

        <label v-if="modalEditing" class="flex items-center gap-2 text-sm">
          <input v-model="form.ativo" type="checkbox" /> marca ativa
        </label>

        <div v-if="saveErr" class="text-sm text-red-500">erro: {{ saveErr }}</div>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="saving" @click="closeModal">cancelar</Button>
          <Button :disabled="saving || !form.nome.trim()" @click="saveModal">
            {{ saving ? 'salvando…' : (modalEditing ? 'Salvar' : 'Criar') }}
          </Button>
        </div>
      </div>
    </div>

    <!-- M-857: a janela lateral do e-mail (molde do painel da Pedidos): a assinatura e o Editar. -->
    <MarcaAssinaturaJanela
      v-if="janelaEmail"
      :marca="janelaEmail.marca"
      :email="janelaEmail.email"
      :caixa="janelaEmail.caixa"
      :emails="janelaEmail.marca.emails"
      @fechar="janelaEmail = null"
      @salvou="aoSalvarJanela"
    />
  </div>
</template>
