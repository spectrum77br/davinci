// Admin › Celulares (09/12/2026): a tela do celular de prontidão (o da facial, na
// casa do titular). Plano: relatorios/celulares_prontidao/plano.md; API em
// apps/api/app/routers/celulares.py; preparo do celular em
// infra/celulares-prontidao/celular/LEIA-ME.md.
//
// Só funções puras (sem Nuxt nem DOM): a página pages/celulares.vue e a tela
// components/CelularTela.vue usam; tests/celulares-sfc.cjs testa.

/** noVNC copiado em public/vendor/novnc (sem npm). Trocar a versão = trocar a pasta inteira. */
export const NOVNC_VERSAO = '1.7.0'
export const NOVNC_RFB = '/vendor/novnc/core/rfb.js'

export type Estado = 'inativo' | 'sem_chave' | 'offline' | 'sem_resposta' | 'pronto' | 'em_uso' | 'nao_sondado'

export type SessaoCelular = { por: string | null; desde: string | null; estado: string | null; minha: boolean }

/** Aviso da vigia do túnel: a chave deste celular apareceu em dois lugares (Abrir bloqueado). */
export type AlertaChave = { quando: string; motivo: string; texto: string }

/** 10/12/2026: o túnel do DaVinci chegou pelo IP de uma loja depois do último sinal deste
 *  celular (o intermediário do "IP no celular" recusou e avisou): a VPN do Hiddify deve estar
 *  levando o Termux. Não dá para saber QUAL celular foi, por isso "provável causa". Só aviso:
 *  não bloqueia nada. `loja` = null quando o nome não foi achado. API: app/celulares/vpn.py. */
export type VpnSuspeita = { quando: string; loja: string | null }

export type Celular = {
  id: number
  nome: string
  titular: string
  lojas: string | null
  observacao: string | null
  ativo: boolean
  // M-975 (16/12/2026): para quem só VÊ a lista (sem `celulares` no /me), a configuração vem vazia (null): chave,
  // impressão, senha da tela, portas e os avisos do túnel (apps/api/app/routers/celulares.py, CONFIGURACAO).
  tem_chave: boolean | null
  impressao_chave: string | null
  tem_senha_vnc: boolean | null
  porta_vnc: number | null
  porta_ctl: number | null
  estado: Estado
  online: boolean
  tela_ligada: boolean | null
  ultimo_sinal_em: string | null
  sessao: SessaoCelular | null
  alerta?: AlertaChave | null
  /** Sem sinal e o túnel chegou pela VPN depois do último sinal (só na lista e no GET de um). */
  vpn_suspeita?: VpnSuspeita | null
  /** Só na resposta do cadastro/edição: false = o servidor NÃO gravou o arquivo de chaves. */
  chaves_gravadas?: boolean | null
  criado_em: string | null
  atualizado_em: string | null
}

export type Abertura = {
  ticket: string
  senha_vnc: string
  ws_path: string
  subprotocolos: string[]
  sessao_id: string
  ticket_expira_s: number
  sessao_max_s: number
  ocioso_s: number
  substituiu: boolean
  /** A tela pelo servidor de São Paulo (10/12/2026), ex. wss://tela-sp.hadken.com/tela/3.
   *  null/ausente = SP desligada: só a ligação de sempre (ws_path, pela Alemanha). */
  ws_url_sp?: string | null
}

export type Encerramento = { ok: boolean; parou: boolean; erro: string | null; havia_sessao: boolean }

export type Servidor = {
  host: string
  porta: number
  usuario: string
  host_key_alias: string
  chave_servidor: string | null
  known_hosts: string | null
  arquivo_chaves: 'sem_pasta' | 'sem_arquivo' | 'ok' | 'diferente' | 'erro' | string
}

const FUSO = 'America/Sao_Paulo'

/** "14:02" no horário de Brasília. */
export function hora(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit', timeZone: FUSO })
}

/** "agora", "há 3 min", "há 2 h", "ontem 14:02", "07/12 14:02". */
export function haQuanto(iso: string | null | undefined, agora: number = Date.now()): string {
  if (!iso) return 'nunca'
  const t = new Date(iso).getTime()
  if (Number.isNaN(t)) return 'nunca'
  const s = Math.max(0, Math.round((agora - t) / 1000))
  if (s < 60) return 'agora'
  const min = Math.floor(s / 60)
  if (min < 60) return `há ${min} min`
  const h = Math.floor(min / 60)
  if (h < 24) return `há ${h} h`
  const dia = new Date(t).toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit', timeZone: FUSO })
  return `${dia} ${hora(iso)}`
}

/** A bolinha: verde = o controle do celular respondeu (pronto ou em uso). */
export function bolinhaVerde(c: Pick<Celular, 'online' | 'estado'>): boolean {
  return c.online === true && (c.estado === 'pronto' || c.estado === 'em_uso')
}

/** O que aparece ao lado da bolinha. */
export function textoEstado(c: Pick<Celular, 'estado' | 'sessao'>): string {
  switch (c.estado) {
    case 'pronto': return 'Pronto'
    case 'em_uso': {
      const s = c.sessao
      if (s?.minha) return 'Aberto por você'
      const desde = hora(s?.desde)
      return `Em uso por ${s?.por || 'outra pessoa'}${desde ? ` desde ${desde}` : ''}`
    }
    case 'offline': return 'Sem sinal'
    case 'sem_resposta': return 'Não responde'
    case 'sem_chave': return 'Falta a chave'
    case 'inativo': return 'Desativado'
    default: return 'Conferindo…'
  }
}

/** Explicação curta do cinza (o que fazer). */
export function dicaEstado(c: Pick<Celular, 'estado'>): string | null {
  switch (c.estado) {
    case 'offline': return 'Celular desligado, sem internet ou fora da tomada.'
    case 'sem_resposta': return 'O túnel chegou, mas o celular não respondeu. Tente de novo em 1 min.'
    case 'sem_chave': return 'Cole a chave em Editar.'
    default: return null
  }
}

/** O que fazer no Hiddify do celular para o túnel do DaVinci não ir pela VPN. */
export const PASSOS_VPN = 'No Hiddify desse celular: Configurações › Roteamento › Roteamento por aplicativo ligado, Apenas proxy, só o Chrome. Depois desligue e ligue a VPN.'

/** "Provável causa: a VPN do Hiddify desviou o túnel do DaVinci para a loja Atlas às 14:05."
 *  Sem a loja (ou sem a hora), sai só o que se sabe. */
export function causaVpn(v: Partial<VpnSuspeita> | null | undefined): string {
  const quando = hora(v?.quando)
  const loja = (v?.loja ?? '').trim()
  const onde = loja ? ` para a loja ${loja}` : ''
  const hora_ = quando ? ` às ${quando}` : ''
  return `Provável causa: a VPN do Hiddify desviou o túnel do DaVinci${onde}${hora_}.`
}

/** O aviso inteiro (cartão e erro do Abrir): a causa provável e o que fazer. */
export function avisoVpn(v: Partial<VpnSuspeita> | null | undefined): string {
  return `${causaVpn(v)} ${PASSOS_VPN}`
}

/** Pode clicar em Abrir? Devolve o motivo quando não pode. */
export function podeAbrir(c: Celular): { pode: boolean; motivo: string | null } {
  if (!c.ativo) return { pode: false, motivo: 'Celular desativado.' }
  if (!c.tem_chave) return { pode: false, motivo: 'Falta a chave (Editar).' }
  if (!c.tem_senha_vnc) return { pode: false, motivo: 'Falta a senha da tela (Editar).' }
  if (c.alerta) return { pode: false, motivo: 'Chave usada em dois lugares (Editar).' }
  if (c.estado === 'em_uso' && c.sessao && !c.sessao.minha) {
    return { pode: false, motivo: textoEstado(c) + '.' }
  }
  if (c.estado === 'offline') return { pode: false, motivo: 'Sem sinal.' }
  return { pode: true, motivo: null }
}

// ---------------------------------------------------------------- erros da API

const ERROS: Record<string, string> = {
  // acesso
  celulares_restrito: 'Sem acesso a Celulares.',
  admin_only: 'Sem acesso a Celulares.',
  celular_nao_encontrado: 'Celular não encontrado.',
  // segundo código (a senha extra de Empresas/Valuation)
  wrong_password: 'Código errado.',
  muitas_tentativas: 'Muitas tentativas erradas. Espere 15 minutos.',
  senha_nao_configurada: 'O segundo código ainda não foi configurado.',
  codigo_obrigatorio: 'Digite o segundo código.',
  muitas_aberturas: 'Muitas aberturas seguidas. Espere alguns minutos.',
  // celular
  inativo: 'Celular desativado.',
  sem_chave: 'Falta a chave do celular (Editar).',
  sem_senha_vnc: 'Falta a senha da tela (Editar).',
  redis_indisponivel: 'Servidor ocupado. Tente de novo.',
  celular_offline: 'O celular está sem sinal (desligado, sem internet ou fora da tomada).',
  celular_sem_resposta: 'O celular não respondeu a tempo. Tente de novo.',
  celular_resposta_invalida: 'O celular respondeu algo estranho. Tente de novo.',
  decrypt_failed: 'Não deu para ler a senha da tela salva. Cole de novo em Editar.',
  chave_em_dois_lugares: 'A chave deste celular foi usada em dois lugares. Abrir bloqueado: prepare o celular de novo ou libere em Editar.',
  chaves_desatualizadas: 'O arquivo de chaves do servidor está desatualizado. Salve o celular de novo em Editar; se repetir, chame o suporte.',
  // cadastro
  nome_vazio: 'Preencha o nome.',
  titular_vazio: 'Preencha o titular.',
  senha_vnc_invalida: 'Senha da tela: de 6 a 8 letras, números ou símbolos, sem espaço nem acento.',
  nome_repetido: 'Já existe um celular com esse nome.',
  chave_repetida: 'Essa chave já é de outro celular.',
  limite_celulares: 'Chegou ao limite de celulares (999).',
  conflito: 'Conflito ao salvar. Recarregue e tente de novo.',
}

const MOTIVOS_CHAVE: Record<string, string> = {
  vazia: 'está vazia',
  longa: 'é longa demais',
  caractere: 'tem um caractere estranho (quebra de linha, tab ou acento)',
  tipo: 'não é do tipo ssh-ed25519',
  base64: 'está cortada ou com letras trocadas',
  tamanho: 'está cortada ou com letras trocadas',
  tipo_interno: 'não é do tipo ssh-ed25519',
}

// "erro <motivo>" do controle do celular (infra/celulares-prontidao/celular/termux/controle.sh).
const MOTIVOS_CELULAR: Record<string, string> = {
  nao_ligou: 'a tela não ligou',
  nao_desligou: 'a tela não desligou',
  ocupado: 'ocupado com outro pedido, tente em instantes',
  exposto: 'a tela estava exposta fora do celular e foi parada',
  tempo: 'demorou demais',
  config: 'falta configuração no celular',
  sem_chave: 'falta a chave de acesso no celular',
  comando_invalido: 'pedido não reconhecido',
}

type ErroFetch = { data?: { detail?: unknown }; status?: number; statusCode?: number; message?: string }

/** Texto em português para um erro do $fetch contra /api/celulares. */
export function mensagemErro(e: unknown, padrao = 'Não deu certo. Tente de novo.'): string {
  const err = (e ?? {}) as ErroFetch
  const det = err.data?.detail as Record<string, unknown> | unknown[] | string | undefined
  if (Array.isArray(det)) return 'Algum campo está fora do tamanho. Confira e tente de novo.'
  const code = typeof det === 'string' ? det : (det && typeof det === 'object' ? String((det as Record<string, unknown>).code ?? '') : '')
  if (code === 'em_uso') {
    const d = det as Record<string, unknown>
    const desde = hora(typeof d.desde === 'string' ? d.desde : null)
    return `Em uso por ${d.por || 'outra pessoa'}${desde ? ` desde ${desde}` : ''}.`
  }
  if (code === 'chave_invalida') {
    const motivo = String((det as Record<string, unknown>).motivo ?? '')
    return `A chave ${MOTIVOS_CHAVE[motivo] ?? 'é inválida'}. Cole a linha inteira que começa com ssh-ed25519.`
  }
  if (code === 'celular_offline' && (det as Record<string, unknown>).detalhe === 'vpn') {
    // O túnel chegou pela VPN depois do último sinal deste celular (API: detalhe "vpn").
    const v = (det as Record<string, unknown>).vpn
    const vpn = v && typeof v === 'object' ? v as Record<string, unknown> : {}
    return `O celular está sem sinal. ${avisoVpn({
      quando: typeof vpn.quando === 'string' ? vpn.quando : undefined,
      loja: typeof vpn.loja === 'string' ? vpn.loja : null,
    })}`
  }
  if (code === 'celular_erro') {
    const detalhe = String((det as Record<string, unknown>).detalhe ?? '').replace(/^erro\s+/, '').trim()
    const motivo = MOTIVOS_CELULAR[detalhe] ?? (detalhe || 'erro')
    return `O celular não ligou a tela (${motivo}).`
  }
  if (code && ERROS[code]) return ERROS[code]
  const status = err.statusCode ?? err.status
  if (status === 401) return 'Sua sessão acabou. Entre de novo.'
  if (status === 403) return 'Sem acesso a Celulares.'
  if (status === 429) return 'Muitas tentativas. Espere alguns minutos.'
  if (status === 502 || status === 503 || status === 504) return 'O servidor não respondeu. Tente de novo.'
  if (code) return code
  return padrao
}

// ---------------------------------------------------------------- a tela (WebSocket)

/** Por que a tela fechou (código do WebSocket, ver ponte.py). `minutos` = tempos da abertura. */
export function mensagemFechou(codigo: number, tempos: { max_min?: number; ocioso_min?: number } = {}): string {
  switch (codigo) {
    case 4001: return 'Sessão encerrada.'
    case 4002: return `Passou do tempo máximo${tempos.max_min ? ` (${tempos.max_min} min)` : ''}. Abra de novo se precisar.`
    case 4003: return `Fechou por falta de uso${tempos.ocioso_min ? ` (${tempos.ocioso_min} min sem tocar)` : ''}.`
    case 4004: return 'Você abriu este celular em outra aba.'
    case 4005: return 'Alguém encerrou esta sessão em outra tela.'
    case 4401: return 'O acesso venceu. Clique em Abrir de novo.'
    case 4404: return 'O celular foi desativado.'
    case 4409: return 'A sessão foi trocada. Clique em Abrir de novo.'
    case 4500: return 'Erro na ligação com o celular. Abra de novo.'
    case 4502: return 'A tela do celular não abriu.'
    case 4503: return 'O celular caiu (sem internet, desligado ou fora da tomada).'
    case 1000: return 'A tela fechou.'
    default: return 'A ligação caiu. Abra de novo.'
  }
}

/** Fechamentos em que vale oferecer "Abrir de novo". */
export function podeReabrir(codigo: number): boolean {
  return ![4004, 4404].includes(codigo)
}

/** Endereço do WebSocket a partir do ws_path da abertura (mesma origem da página). */
export function enderecoTela(wsPath: string, local: { protocol: string; host: string }): string {
  const proto = local.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${local.host}${wsPath.startsWith('/') ? wsPath : `/${wsPath}`}`
}

// ---------------------------------------------------------------- por onde a tela passa (SP × DE)
//
// 10/12/2026: os bytes da tela podem ir navegador ⇄ São Paulo ⇄ celular (tudo no Brasil) em vez
// de cruzar o Atlântico até a Alemanha (app.hadken.com). A regra (ticket, trava, Encerrar,
// Histórico) continua na Alemanha; a SP só leva os bytes. Se a SP não serve aquele celular (sem
// túnel lá, fora do ar, DNS), ela recusa ANTES de aceitar e o navegador cai na ligação de sempre
// com o MESMO ticket (a SP não gastou). Contrato: infra/celulares-prontidao/sp/README.md.

/** "sp" = pelo servidor de São Paulo; "de" = a ligação de sempre, pela Alemanha. */
export type Via = 'sp' | 'de'

export const TEXTO_VIA: Record<Via, string> = { sp: 'via São Paulo', de: 'via Alemanha' }

/** Quanto esperar a de São Paulo abrir antes de desistir dela e abrir a da Alemanha. */
export const ESPERA_SP_MS = 8000

/** O pedaço do WebSocket que a escolha usa (o de verdade serve; nos testes, um de mentira). */
export interface SocketTela {
  readonly readyState: number
  addEventListener(tipo: 'open' | 'close' | 'error', fn: () => void): void
  removeEventListener(tipo: 'open' | 'close' | 'error', fn: () => void): void
  close(): void
}

/** O pedaço do AbortSignal usado para desistir no meio da espera (saiu da tela). */
export interface SinalDesistir {
  readonly aborted: boolean
  addEventListener(tipo: 'abort', fn: () => void): void
  removeEventListener(tipo: 'abort', fn: () => void): void
}

export type Ligacao<W> = { ws: W; via: Via }

export type OpcoesLigacao<W> = {
  /** A página (window.location): a ligação de sempre é na mesma origem. */
  local: { protocol: string; host: string }
  /** Abre um WebSocket (na tela: new WebSocket). */
  criar: (url: string, protocolos: string[]) => W
  esperaMs?: number
  /** Desistiu no meio da espera: fecha a tentativa e não abre a outra (devolve null). */
  sinal?: SinalDesistir
}

/** O endereço da SP só se for um WebSocket de verdade (wss:// ou ws://), sem ?/# (o ticket
 *  nunca vai no endereço; nada é acrescentado ao que a API mandou). */
export function enderecoSp(url: string | null | undefined): string | null {
  const u = (url ?? '').trim()
  return /^wss?:\/\/[^\s?#/]+\/[^\s?#]*$/.test(u) ? u : null
}

/**
 * Abre a ligação da tela. Com ws_url_sp: tenta a de São Paulo com os MESMOS subprotocolos; se
 * ela abrir em até `esperaMs` (8 s), usa essa (via "sp", o socket volta JÁ ABERTO: crie o noVNC
 * na mesma volta, sem setTimeout no meio, para não perder a 1ª mensagem do celular). Se ela
 * fechar/der erro antes de abrir, não puder nem ser criada, ou passar do tempo (aí fecha a
 * tentativa), abre a de sempre (enderecoTela(ws_path)) e usa (via "de", o socket volta
 * conectando, como sempre foi). Sem ws_url_sp: direto a de sempre. O ticket vai só no
 * subprotocolo, nunca no endereço. Erro ao criar a de sempre = a promessa falha (como antes).
 */
export async function abrirLigacao<W extends SocketTela>(
  ab: Pick<Abertura, 'ws_path' | 'subprotocolos' | 'ws_url_sp'>,
  op: OpcoesLigacao<W>,
): Promise<Ligacao<W> | null> {
  const deSempre = (): Ligacao<W> | null => (op.sinal?.aborted
    ? null
    : { ws: op.criar(enderecoTela(ab.ws_path, op.local), [...ab.subprotocolos]), via: 'de' })
  const sp = enderecoSp(ab.ws_url_sp)
  if (!sp || op.sinal?.aborted) return deSempre()

  let tentativa: W
  try {
    tentativa = op.criar(sp, [...ab.subprotocolos])
  } catch {
    // Endereço recusado pelo navegador (conteúdo misto, por exemplo): a de sempre.
    return deSempre()
  }
  const abriu = await new Promise<boolean>((fim) => {
    let relogio: ReturnType<typeof setTimeout> | undefined
    let acabou = false
    const acabar = (ok: boolean) => {
      if (acabou) return
      acabou = true
      clearTimeout(relogio)
      tentativa.removeEventListener('open', aoAbrir)
      tentativa.removeEventListener('close', aoFalhar)
      tentativa.removeEventListener('error', aoFalhar)
      op.sinal?.removeEventListener('abort', aoDesistir)
      if (!ok) { try { tentativa.close() } catch { /* já fechada */ } }
      fim(ok)
    }
    const aoAbrir = () => acabar(true)
    const aoFalhar = () => acabar(false)
    const aoDesistir = () => acabar(false)
    tentativa.addEventListener('open', aoAbrir)
    tentativa.addEventListener('close', aoFalhar)
    tentativa.addEventListener('error', aoFalhar)
    op.sinal?.addEventListener('abort', aoDesistir)
    relogio = setTimeout(() => acabar(false), op.esperaMs ?? ESPERA_SP_MS)
    // 1 = OPEN (o WebSocket de verdade nunca nasce aberto; vale para um canal já aberto).
    if (tentativa.readyState === 1) acabar(true)
  })
  if (abriu && !op.sinal?.aborted) return { ws: tentativa, via: 'sp' }
  if (abriu) { try { tentativa.close() } catch { /* já fechada */ } }
  return deSempre()
}

/** "Fecha em 18 min" / "Fecha em 40 s". */
export function faltaTexto(ms: number): string {
  if (ms <= 0) return 'Fechando…'
  const s = Math.ceil(ms / 1000)
  if (s < 60) return `Fecha em ${s} s`
  return `Fecha em ${Math.ceil(s / 60)} min`
}

// Botões do Android (atalhos padrão do droidVNC-NG 2.22.3: Defaults.kt chordBack/chordHome/chordRecents).
export const XK = {
  Escape: 0xff1b,
  Home: 0xff50,
  Return: 0xff0d,
  Tab: 0xff09,
  Control_L: 0xffe3,
  Shift_L: 0xffe1,
} as const

export type Tecla = { keysym: number; code: string }
export const BOTOES_ANDROID: Record<'voltar' | 'inicio' | 'apps', Tecla[]> = {
  voltar: [{ keysym: XK.Escape, code: 'Escape' }],
  inicio: [{ keysym: XK.Home, code: 'Home' }],
  // Control_L+Shift_L+Escape: aperta na ordem e solta ao contrário.
  apps: [
    { keysym: XK.Control_L, code: 'ControlLeft' },
    { keysym: XK.Shift_L, code: 'ShiftLeft' },
    { keysym: XK.Escape, code: 'Escape' },
  ],
}

/** keysym de um caractere para "Digitar no celular" (X11: Latin-1 direto, o resto 0x01000000+código). */
export function keysymDoCaractere(ch: string): number | null {
  const cp = ch.codePointAt(0)
  if (cp === undefined) return null
  if (ch === '\n' || ch === '\r') return XK.Return
  if (ch === '\t') return XK.Tab
  if (cp < 0x20 || cp === 0x7f) return null
  if (cp <= 0x7e || (cp >= 0xa0 && cp <= 0xff)) return cp
  return 0x01000000 + cp
}

// ---------------------------------------------------------------- cadastro

export type FormCelular = {
  nome: string
  titular: string
  lojas: string
  observacao: string
  chave_publica: string
  senha_vnc: string
  /** O segundo código (a senha extra): pedido para gravar chave/senha da tela e liberar o aviso. */
  codigo?: string
  liberar_alerta?: boolean
}

/** Junta as linhas da chave colada (o terminal às vezes quebra a linha longa). */
export function limparChave(texto: string): string {
  return texto.replace(/[\r\n]+/g, ' ').replace(/\s+/g, ' ').trim()
}

/** Conferência rápida antes de mandar (o servidor confere de verdade). No cadastro, a chave
 *  e a senha podem ficar para depois do preparo (o nº do celular sai do cadastro). */
export function conferirForm(f: FormCelular): string | null {
  if (!f.nome.trim()) return 'Preencha o nome.'
  if (!f.titular.trim()) return 'Preencha o titular.'
  const chave = limparChave(f.chave_publica)
  if (chave && !/^ssh-ed25519 AAAA[A-Za-z0-9+/=]+( .*)?$/.test(chave)) {
    return 'A chave tem que ser a linha inteira que começa com ssh-ed25519.'
  }
  if (f.senha_vnc && !/^[\x21-\x7e]{6,8}$/.test(f.senha_vnc)) {
    return 'Senha da tela: de 6 a 8 letras, números ou símbolos, sem espaço nem acento.'
  }
  if (precisaCodigo(f) && !(f.codigo ?? '').trim()) return 'Digite o segundo código para salvar a chave, a senha da tela ou liberar o aviso.'
  return null
}

/** O segundo código é pedido para gravar a chave ou a senha da tela e para liberar o aviso
 *  (mudam para onde a tela leva). Reativar também pede, no próprio botão. */
export function precisaCodigo(f: FormCelular): boolean {
  return !!limparChave(f.chave_publica) || !!f.senha_vnc || !!f.liberar_alerta
}

/** Corpo do POST (novo) ou do PATCH (editar): no editar, vazio = fica como está. */
export function corpoForm(f: FormCelular, novo: boolean): Record<string, string | boolean> {
  const corpo: Record<string, string | boolean> = {
    nome: f.nome.trim(),
    titular: f.titular.trim(),
    lojas: f.lojas.trim(),
    observacao: f.observacao.trim(),
  }
  const chave = limparChave(f.chave_publica)
  if (chave || novo) corpo.chave_publica = chave
  if (f.senha_vnc) corpo.senha_vnc = f.senha_vnc
  if (!novo && f.liberar_alerta) corpo.liberar_alerta = true
  if (precisaCodigo(f)) corpo.password = (f.codigo ?? '').trim()
  return corpo
}

export function textoArquivoChaves(s: Servidor['arquivo_chaves']): string {
  switch (s) {
    case 'ok': return 'em dia'
    case 'diferente': return 'diferente do cadastro (salve um celular para regravar)'
    case 'sem_arquivo': return 'ainda não gravado'
    case 'sem_pasta': return 'pasta do túnel não configurada'
    default: return 'erro ao ler'
  }
}
