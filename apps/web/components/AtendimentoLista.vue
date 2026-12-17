<script lang="ts">
// Filtros da lista — a página guarda e manda para a API (`GET /conversas`).
export type FiltrosLista = {
  plataforma: string
  integration_id: string
  canal: string
  filtro: string
  q: string
  // Linhas da barra de lojas SEM integração (02/10/2026): o site
  // ("site:charlots" — todas as caixas dele) e a conta de rede social (o
  // Direct e os comentários da mesma conta). Opcionais: '' = sem filtro.
  externo_ref?: string
  rede_social_id?: string
  // (13/10/2026: os chips do tipo do chamado dos sites saíram daqui com o
  // e-mail — eles moram em E-mail › Filas › Chamados dos sites.)
  // A plataforma ESCOLHIDA — no menu do topo ou pelo nome do grupo na barra
  // (09/10/2026, Eduardo: "quando selecionar a plataforma lá em cima, corta
  // as outras ali da listagem"): a barra de lojas mostra só as lojas dela, e
  // o botão do topo mostra ela. Não vai para a API (a lista filtra por
  // `plataforma`); clicar numa LOJA na barra não mexe aqui — senão a barra
  // encolhia a cada clique numa loja.
  plataforma_topo?: string
}
type OpcaoFiltro = { value: string; label: string; hint: string }
// Como o Duoke (01/10/2026): duas abas em cima — "Todas" (o All, onde a lista
// abre) e "Falta responder" (o "Pendente" do Duoke) — e o resto no menu
// "Filtrar" ao lado. Desde 14/10/2026 o "Falta responder" (o número dele em
// todo lugar e a marca da linha — `linhaMarcada`) é a régua do Duoke
// (services/atendimento/pendente.py): qualquer mensagem da loja responde, até
// a automática; e a não lida no chat da Shopee/TikTok conta. Reclamação,
// devolução, avaliação, SAC e carrinho seguem a fila (a plataforma diz de
// quem é a vez). "Só resposta automática", "Vencendo" e "Vencidas" são o
// PRAZO DA FILA — nela a automática não responde.
// SÓ O CHAT (14/10/2026, o dono: "tá pegando uns antigos de avaliação"): o
// "Falta responder" (a lista e o número da aba) é só das conversas de chat —
// avaliação, reclamação/devolução, carrinho e comentários ficam nos filtros
// próprios (o servidor decide: `pendente.falta_responder_na_caixa`). A marca
// da linha continua em todas. Desde 03/11/2026 (o dono, a bolinha do ML com 1
// e a aba vazia: "se resolver e fazer aparecer sim") a reclamação do Mercado
// Livre que está na bolinha também entra — com a etiqueta Reclamação dela.
export const ABAS_LISTA: OpcaoFiltro[] = [
  { value: 'todas', label: 'Todas', hint: 'todas as conversas abertas, da mais recente para a mais antiga' },
  { value: 'aguardando', label: 'Falta responder', hint: 'como o Pendente do Duoke: as conversas de chat em que o comprador falou por último (qualquer mensagem da loja responde, até a automática) ou que estão não lidas na Shopee/TikTok, e a reclamação do Mercado Livre com mensagem nova (a bolinha) — fora isso, avaliação, reclamação/devolução, carrinho e comentários ficam nos filtros próprios' },
]
export const FILTROS_MENU: OpcaoFiltro[] = [
  // "Precisa de ação" (13/11/2026, o Eduardo: a Caixa Humano sai e tudo fica na Caixa, com
  // a marca nos casos em que a pessoa tem de agir na plataforma — reembolso, cancelamento,
  // troca, mediação): os motivos de AÇÃO da triagem (`filtro=acao`).
  { value: 'acao', label: 'Precisa de ação', hint: 'a pessoa tem de agir na plataforma: reclamação ou mediação, Ag. cancelamento, devolução, chamado, avaliação baixa, foto ou vídeo para analisar, NF para enviar — o rascunho da IA já está escrito, a ação é sua' },
  { value: 'vencendo', label: 'Vencendo', hint: 'o prazo da fila acaba em menos de 2 h (na fila, a resposta automática não conta)' },
  { value: 'vencidas', label: 'Vencidas', hint: 'passou do prazo da fila sem resposta de pessoa (a automática não conta)' },
  { value: 'automatica', label: 'Só resposta automática', hint: 'o robô do Duoke (ou uma campanha) respondeu e nenhuma pessoa ainda' },
  { value: 'com_rascunho', label: 'Com sugestão da IA', hint: 'a IA deixou uma resposta pronta para conferir (para a última mensagem do cliente)' },
  // Resposta nossa que a plataforma não confirmou: pode ter chegado ou não.
  // Alguém precisa olhar na plataforma e marcar — o DaVinci não reenvia.
  { value: 'a_conferir', label: 'A conferir', hint: 'resposta enviada pelo DaVinci que a plataforma não confirmou — confira se chegou ao comprador' },
  { value: 'minhas', label: 'Minhas', hint: 'conversas atribuídas a você' },
  { value: 'fechadas', label: 'Fechadas', hint: 'fechadas por alguém da equipe' },
  // Chat de AFILIADO da Shopee (29/10/2026, o dono: "afiliados não tá dando
  // pra ver no comunicador e no duoke dá, queria que desse pra ver ali
  // também"): os abertos, como o selo "parceiro" do Duoke (`filtro=afiliado`).
  { value: 'afiliado', label: 'Afiliados', hint: 'chat de afiliado da Shopee (o criador de conteúdo que divulga a conta): responda por aqui — só pessoa, a IA e as automações não entram' },
  // A oferta do brinde sem pagamento (06/11/2026, o dono: "da pra botar um filtro a
  // mais ali em filtros aguardando pagamento pra gente ver essas").
  { value: 'aguardando_pagamento', label: 'Aguardando pagamento', hint: 'o robô ofereceu o brinde (compra não finalizada, Shopee e TikTok) e o pedido segue sem pagamento' },
  // (13/10/2026: o "E-mail sem vínculo" saiu do menu — o e-mail não está mais
  // na Caixa; a fila dele é E-mail › Filas › Sem vínculo.)
  // Pela ETIQUETA (status atual, 01/10/2026), da mais urgente para a menos —
  // os mesmos códigos da API (`filtro=reclamacao`…). Pré-venda e Pós-venda
  // passaram a ser a etiqueta: a conversa com reclamação aberta está em
  // Reclamação, não em Pós-venda.
  { value: 'reclamacao', label: 'Reclamação', hint: 'reclamação ou mediação aberta na plataforma' },
  { value: 'ag_cancelamento', label: 'Ag. cancelamento', hint: 'pedido em Aguardando Cancelamento no Bling (fora a trava do robô da Margem)' },
  { value: 'devolucao', label: 'Devolução', hint: 'devolução aberta na plataforma ou pedido em Aguardando Devolução no Bling' },
  // Avaliação de venda sem resposta da loja (RF8, 02/10/2026): Shopee sem
  // resposta passada a carência (1 h na nota 1–3, 24 h na 4–5); Mercado Livre
  // com nota 1–3 ainda não tratada. O selo da linha leva as estrelas.
  { value: 'avaliacao', label: 'Avaliação', hint: 'avaliação de venda sem resposta da loja (Shopee) ou com nota 1–3 sem tratar (Mercado Livre)' },
  // Carrinho abandonado dos sites (RF9, 02/10/2026).
  { value: 'carrinho', label: 'Carrinho', hint: 'carrinho abandonado do lojista no site (Charlots, Uranyx), ainda sem finalizar' },
  { value: 'pre_venda', label: 'Pré-venda', hint: 'perguntas e conversas sem pedido ligado' },
  { value: 'pos_venda', label: 'Pós-venda', hint: 'conversa de um pedido sem nada aberto (sem reclamação, devolução nem Ag. cancelamento)' },
  // Mídia das redes sociais (RF7, 02/10/2026): comentário, menção e Direct.
  { value: 'midia', label: 'Mídia', hint: 'comentários, menções e Direct das redes sociais das marcas' },
]
// Os filtros do menu que são ETIQUETA (contam pelo /resumo `etiquetas`).
export const FILTROS_ETIQUETA = new Set(['reclamacao', 'ag_cancelamento', 'devolucao', 'avaliacao', 'carrinho', 'midia', 'pre_venda', 'pos_venda'])
export const FILTROS_RAPIDOS: OpcaoFiltro[] = [...ABAS_LISTA, ...FILTROS_MENU]
// Na Caixa Humano (09/10/2026) o menu Filtrar não mostra o que nunca entra
// nela: a fechada, o carrinho do site e as redes (Mídia) — o servidor só põe
// lá o que falta responder num canal que tem resposta.
// O chat de afiliado também (29/10/2026): a IA nunca o pega, então nunca está lá.
// A oferta do brinde sem pagamento (06/11/2026): é a lista de quem o robô chamou, e o
// número dela é o da Caixa (quem respondeu entra na Humano pelas regras de lá).
export const FILTROS_FORA_DA_HUMANO = new Set(['fechadas', 'carrinho', 'midia', 'afiliado', 'aguardando_pagamento'])
export function opcoesDoFiltrar(caixa: string | null | undefined): OpcaoFiltro[] {
  return caixa === 'humano' ? FILTROS_MENU.filter((f) => !FILTROS_FORA_DA_HUMANO.has(f.value)) : FILTROS_MENU
}
// O filtro em que a lista abre (e para onde volta ao tirar o do menu): na
// Caixa, "Todas"; na Caixa Humano, "Falta responder" (tudo nela espera
// resposta; desde 14/10/2026 ela vem pelo turno, a mais recente em cima, com
// qualquer filtro — `vemDepoisNaLista`).
export function filtroPadrao(caixa: string | null | undefined): string {
  return caixa === 'humano' ? 'aguardando' : 'todas'
}
// A MARCA da linha (14/10/2026, o dono: "pra estar marcado literalmente as
// mesmas" que o Duoke): na Caixa, o negrito só em quem está no "Falta
// responder" (`falta_responder`, a régua do Duoke). Na Caixa Humano (a régua
// dela é a fila) e com a API antiga (sem o campo), pela fila, como antes.
// A BOLINHA da linha na Caixa (15/10/2026, o Eduardo: "1 mensagem na kia e
// nem mostra dessa conversa … no duoke 9") é o NÚMERO DA CONVERSA
// (`numero_duoke`, a mesma régua do número da loja: as mensagens do comprador
// desde a última resposta de pessoa), com ou sem o negrito: a conversa em que
// o robô respondeu por último não está no "Falta responder" e mostra o
// número. A soma das bolinhas de uma loja é o número dela. Desde 16/11/2026
// (o dono: "a notificacao agr so vai sair se responder no chat ou se clicar em
// um botao n precisa de resposta q bota do lado do enviar msg ali") ABRIR NÃO
// ZERA: a bolinha sai com a resposta ou com o "Não precisa de resposta" da
// conversa (e com o "Zerar não lidas", fechar e os 7 dias, como antes); com a
// conversa aberta, ela sobe a cada mensagem nova. Fora do número
// (`numero_duoke` null: avaliação, reclamação da Shopee/TikTok…) e com a API
// antiga, a bolinha de antes: só na linha marcada, o maior entre as mensagens
// do comprador sem resposta e as não lidas. A reclamação do ML tem número
// desde 15/10/2026 (o Duoke a junta ao pack e conta a mensagem do mediador):
// a bolinha dela é esse número.
// Na Caixa Humano a bolinha também é o número da conversa (26/10/2026, o
// Eduardo: "as notificações iguais ao Duoke … ainda tá marcando 4"): quem
// respondeu (ou marcou "Não precisa de resposta") zera; sem o número, pela
// fila, como antes.
type LinhaMarcavel = { aguardando_resposta?: boolean; falta_responder?: boolean; pendentes?: number; nao_lidas?: number; numero_duoke?: number | null }
export function linhaMarcada(c: LinhaMarcavel, pelaFila = false): boolean {
  return pelaFila || c.falta_responder === undefined ? !!c.aguardando_resposta : !!c.falta_responder
}
export function bolinhaDaLinha(c: LinhaMarcavel, pelaFila = false): number {
  if (c.falta_responder !== undefined && typeof c.numero_duoke === 'number') return Math.max(c.numero_duoke, 0)
  if (pelaFila || c.falta_responder === undefined) return c.pendentes ?? c.nao_lidas ?? 0
  return c.falta_responder ? Math.max(c.pendentes ?? 0, c.nao_lidas ?? 0) : 0
}
// O selo de prazo é o da FILA: na linha que o Duoke já dá por respondida (só a
// automática falou depois do comprador), o title diz isso.
export function tituloDoPrazo(c: LinhaMarcavel, titulo: string, pelaFila = false): string {
  return linhaMarcada(c, pelaFila) ? titulo : `${titulo} — prazo da fila: só a resposta automática falou depois do comprador`
}
</script>

<script setup lang="ts">
// Coluna da lista na Caixa (Atendimento, 25/09/2026; cara do Duoke em
// 28/09/2026): a fila de conversas de todas as lojas. Cada linha:
// "comprador | canal" (o canal só onde a conta tem mais de uma caixa: Pergunta,
// Pós-venda, Comentário…), a bolinha vermelha de não lidas colada na hora (HH:MM
// hoje, DD/MM antes); a prévia numa linha ("[Pedido]", "[Imagem]" quando não é
// texto); a conversa aberta na cor do tema. Sem o círculo da pessoa, o símbolo da
// plataforma e o nome da conta desde a M-880 (14/12/2026, o dono: "tire o símbolo da
// plataforma e o símbolo do nome da pessoa E o nome da conta que fica na frente da
// pessoa"; o canal fica). O que é nosso e o Duoke não tem fica
// discreto: selo de prazo, "IA sugeriu", "a conferir", atribuída.
// Os contadores dos filtros rápidos vêm do /resumo (a lista é paginada,
// contar os itens carregados mentiria). Setas ↑/↓ andam pela lista sem mouse.
// A PLATAFORMA se escolhe nos chips logo acima da Caixa (08/10/2026,
// AtendimentoFiltroPlataforma na página — "só Mercado Livre, só Shopee"), em
// qualquer largura; "Redes" é um grupo (`instagram,facebook`). A loja se
// escolhe na barra de lojas (AtendimentoLojas); em tela estreita, onde a
// barra some, volta o seletor de loja aqui.
// No cabeçalho, o botão "Ag. cancel." abre a lista dos pedidos em Aguardando
// Cancelamento no Bling, com ou sem conversa (AtendimentoAgCancelamentoLista,
// item 4, fase 4b); "Abrir conversa" de lá seleciona a conversa aqui.
// CAIXA HUMANO (09/10/2026, `caixa="humano"`): a mesma lista, filtrada pelo
// servidor — só o que falta responder e a IA não pode responder. No lugar
// das abas Todas/Falta responder, o título com o número (da loja, da
// plataforma ou o total); o menu Filtrar continua (sem os números, que são
// da Caixa). Toda linha que está na Caixa Humano — também na Caixa — leva o
// chip âmbar com o motivo (o primeiro; todos no title).
// SÓ AS LOJAS NO AUTOMÁTICO (14/10/2026, decisão do dono): o servidor filtra a
// Caixa Humano pelos modos de `flags.humano_modos`; aqui, a explicação no
// topo e o vazio que diz quando nenhuma loja (ou a loja, ou a plataforma
// escolhida) está no modo, com o link para "Lojas e modo". O chip na Caixa
// continua em toda loja (a quem responde pelo Duoke, diz por que a IA não
// responderia); fora dos modos (`humano.na_caixa` false) ele diz "Precisa de
// pessoa", não "Caixa Humano" (`faixaHumano`).
// OU RESPONDE OU VAI PARA PESSOA (14/10/2026, o dono: "a caixa tem que
// responder mesmo; se não puder, manda pra Caixa Humano, que tem que estar
// com a mais recente lá em cima"): a lista da Caixa Humano vem do servidor
// pelo turno — a última mensagem do cliente, a mais nova em cima — e a hora
// da linha, lá, é a dela (`horaDaLinha`); a conversa em que a IA não
// respondeu em 10 min entra com o chip laranja "A IA não respondeu"
// (`corHumano`).
import { onClickOutside } from '@vueuse/core'
import { Bot, Check, Inbox, ListFilter, Loader2, Lock, PackageX, PauseCircle, RotateCcw, Search, Sparkles, TriangleAlert, UserRound, X } from 'lucide-vue-next'
import { ETIQUETAS_INFO, faixaDaEtiqueta, secundariasDe } from '~/components/AtendimentoEtiqueta.vue'
import { numeroDe, plataformasDoValor } from '~/components/AtendimentoFiltroPlataforma.vue'
import {
  canaisDa,
  canaisNosModos,
  canalLabel,
  chipHumano,
  corHumano,
  ESPERA_IA_MIN,
  horaLista,
  lojaNosModos,
  modosDaCaixaHumano,
  plataformaInfo,
  plataformaNosModos,
  prazoDe,
  textoModosHumano,
  variasCaixas,
  type ConversaResumo,
  type Resumo,
} from '~/components/AtendimentoPlataforma.vue'

const props = defineProps<{
  itens: ConversaResumo[]
  carregando: boolean
  carregandoMais: boolean
  erro: string | null
  temMais: boolean
  selecionada: string | null
  resumo: Resumo | null
  agora: number
  meuId: string | null
  // '' = a Caixa; 'humano' = a Caixa Humano (09/10/2026).
  caixa?: string
  // O link "ver em Cadastros › Atendimento › Contas" (Prévia 176, 17/12/2026): só para quem tem a caixinha
  // cadastro_atendimento "ver" (a página passa; sem ela a tela de lá manda para o 403). Sem o valor, sem o link.
  linkContas?: boolean
}>()
const filtros = defineModel<FiltrosLista>('filtros', { required: true })
const emHumano = computed(() => props.caixa === 'humano')
const padrao = computed(() => filtroPadrao(props.caixa))
const emit = defineEmits<{
  (e: 'selecionar', id: string): void
  (e: 'carregarMais'): void
  (e: 'recarregar'): void
  // O vazio da Caixa Humano sem loja no modo: abre a aba "Lojas e modo".
  (e: 'abrirAba', aba: string): void
}>()

// A lista Ag. cancelamento (item 4, fase 4b): pelo pedido, não pela conversa.
const agListaAberta = ref(false)
function abrirDaListaAg(id: string) {
  agListaAberta.value = false
  emit('selecionar', id)
}

function mudar<K extends keyof FiltrosLista>(k: K, v: FiltrosLista[K]) {
  const novo = { ...filtros.value, [k]: v }
  // Trocou a plataforma: a loja e o canal de antes não valem mais.
  if (k === 'plataforma') {
    novo.integration_id = ''
    novo.canal = ''
    novo.externo_ref = ''
    novo.rede_social_id = ''
  }
  // Escolheu a loja no seletor (só as com integração): sai a linha sem
  // integração (site, conta de rede) que estivesse escolhida na barra.
  if (k === 'integration_id') {
    novo.externo_ref = ''
    novo.rede_social_id = ''
  }
  filtros.value = novo
}

// Busca com espera de 300 ms (mesmo ritmo de Chamados) — digitar "12345" não
// dispara cinco consultas.
const busca = ref(filtros.value.q)
let buscaTimer: ReturnType<typeof setTimeout> | null = null
watch(busca, (v) => {
  if (buscaTimer) clearTimeout(buscaTimer)
  buscaTimer = setTimeout(() => mudar('q', v.trim()), 300)
})
watch(() => filtros.value.q, (q) => { if (q !== busca.value.trim()) busca.value = q })
onBeforeUnmount(() => { if (buscaTimer) clearTimeout(buscaTimer) })

// ─── contadores (do /resumo) ────────────────────────────────────────────────
// Loja escolhida → números da loja (o resumo por loja não separa "vencendo");
// plataforma → da plataforma; nada → soma de tudo.
// Etiquetas (Reclamação, Devolução…): conversas abertas com aquela etiqueta,
// do `etiquetas` do /resumo no mesmo nível. A API antiga não manda: sem número.
function porEtiqueta(contagens: (Record<string, number> | undefined)[]): Record<string, number | null> {
  const out: Record<string, number | null> = {}
  const tem = contagens.length > 0 && contagens.every((c) => !!c && typeof c === 'object')
  for (const e of FILTROS_ETIQUETA) out[e] = tem ? contagens.reduce((s, c) => s + (Number(c?.[e]) || 0), 0) : null
  return out
}
// A Caixa Humano (09/10/2026): o título dela na lista. Do mesmo jeito; a API
// antiga não manda — sem número.
function naHumano(linhas: ({ humano?: number } | null | undefined)[]): number | null {
  if (!linhas.length || !linhas.every((x) => typeof x?.humano === 'number')) return null
  return linhas.reduce((s, x) => s + (Number(x?.humano) || 0), 0)
}
// Os chats de AFILIADO abertos (29/10/2026) das plataformas escolhidas: a que
// não tem conversa conta zero; a API antiga (sem o campo) não tem número.
function afiliadosDe(linhas: { afiliados?: number }[]): number | null {
  if (!linhas.length) return 0
  if (!linhas.every((x) => typeof x?.afiliados === 'number')) return null
  return linhas.reduce((s, x) => s + (Number(x.afiliados) || 0), 0)
}
// A oferta do brinde sem pagamento (06/11/2026), a mesma conta dos afiliados.
function aguardandoPagamentoDe(linhas: { aguardando_pagamento?: number }[]): number | null {
  if (!linhas.length) return 0
  if (!linhas.every((x) => typeof x?.aguardando_pagamento === 'number')) return null
  return linhas.reduce((s, x) => s + (Number(x.aguardando_pagamento) || 0), 0)
}
// "Precisa de ação" (13/11/2026), a mesma conta.
function precisaAcaoDe(linhas: { precisa_acao?: number }[]): number | null {
  if (!linhas.length) return 0
  if (!linhas.every((x) => typeof x?.precisa_acao === 'number')) return null
  return linhas.reduce((s, x) => s + (Number(x.precisa_acao) || 0), 0)
}
const contagem = computed((): Record<string, number | null> => {
  const r = props.resumo
  if (!r) return {}
  const f = filtros.value
  // "A conferir": o total vem no topo do resumo; por loja/plataforma só se o
  // backend separar — sem o número certo, melhor não mostrar número nenhum.
  // Linha sem integração escolhida na barra (site, conta de rede): os
  // números dela, como os da loja.
  const semIntegracao = f.externo_ref
    ? r.lojas.find((x) => !x.integration_id && x.externo_ref === f.externo_ref)
    : f.rede_social_id
      ? r.lojas.find((x) => !x.integration_id && x.rede_social_id === f.rede_social_id)
      : null
  if (semIntegracao) {
    return {
      aguardando: semIntegracao.aguardando ?? 0,
      vencidas: semIntegracao.vencidas ?? 0,
      vencendo: null,
      a_conferir: semIntegracao.a_conferir ?? null,
      humano: naHumano([semIntegracao]),
      afiliado: semIntegracao.afiliados ?? null,
      aguardando_pagamento: semIntegracao.aguardando_pagamento ?? null,
      acao: semIntegracao.precisa_acao ?? null,
      ...porEtiqueta([semIntegracao.etiquetas]),
    }
  }
  if (f.integration_id) {
    const l = r.lojas.find((x) => x.integration_id === f.integration_id)
    return {
      aguardando: l?.aguardando ?? 0,
      vencidas: l?.vencidas ?? 0,
      vencendo: null,
      a_conferir: l?.a_conferir ?? null,
      humano: l ? naHumano([l]) : 0,
      afiliado: l ? (l.afiliados ?? null) : 0,
      aguardando_pagamento: l ? (l.aguardando_pagamento ?? null) : 0,
      acao: l ? (l.precisa_acao ?? null) : 0,
      ...porEtiqueta(l ? [l.etiquetas] : []),
    }
  }
  // Uma plataforma ou um grupo dos chips ("Redes" = "instagram,facebook").
  const escolhidas = (f.plataforma || '').split(',').filter(Boolean)
  const ps = escolhidas.length ? r.plataformas.filter((p) => escolhidas.includes(p.plataforma)) : r.plataformas
  const porPlataforma = ps.length > 0 && ps.every((p) => typeof p.a_conferir === 'number')
  return {
    aguardando: ps.reduce((s, p) => s + (p.aguardando || 0), 0),
    vencendo: ps.reduce((s, p) => s + (p.vencendo || 0), 0),
    vencidas: ps.reduce((s, p) => s + (p.vencidas || 0), 0),
    a_conferir: porPlataforma ? ps.reduce((s, p) => s + (p.a_conferir || 0), 0) : (f.plataforma ? null : (r.a_conferir ?? null)),
    humano: f.plataforma ? (ps.length ? naHumano(ps) : 0) : naHumano([r]),
    // Os chats de afiliado abertos (29/10/2026); a API antiga não manda: sem número.
    afiliado: f.plataforma ? afiliadosDe(ps) : (r.afiliados ?? null),
    aguardando_pagamento: f.plataforma ? aguardandoPagamentoDe(ps) : (r.aguardando_pagamento ?? null),
    acao: f.plataforma ? precisaAcaoDe(ps) : (r.precisa_acao ?? null),
    // Sem plataforma escolhida, o total do topo; com ela, o da plataforma
    // (a que não tem conversa não manda `etiquetas`: conta zero).
    ...(f.plataforma
      ? porEtiqueta(ps.length ? ps.map((p) => p.etiquetas || {}) : [])
      : porEtiqueta([r.etiquetas])),
  }
})
function contadorCls(value: string, n: number | null | undefined) {
  if (!n) return 'bg-muted text-muted-foreground'
  if (value === 'vencidas') return 'bg-red-500 text-white'
  if (value === 'vencendo' || value === 'a_conferir') return 'bg-amber-500 text-white'
  // Precisa de ação (13/11/2026): pede a pessoa, como o vencido.
  if (value === 'acao') return 'bg-red-500 text-white'
  // Afiliados (29/10/2026): a cor do selo da linha.
  if (value === 'afiliado') return 'bg-amber-500/15 text-amber-800 dark:text-amber-300'
  // Etiqueta: a cor dela (Reclamação vermelho, Devolução roxo…).
  if (FILTROS_ETIQUETA.has(value)) return ETIQUETAS_INFO[value]?.cls || 'bg-primary/15 text-primary'
  return 'bg-primary/15 text-primary'
}

// ─── menu "Filtrar" ─────────────────────────────────────────────────────────
const menuAberto = ref(false)
const menuRef = ref<HTMLElement | null>(null)
onClickOutside(menuRef, () => { menuAberto.value = false })
const filtroDoMenu = computed(() => FILTROS_MENU.find((f) => f.value === filtros.value.filtro) ?? null)
// As opções do menu (na Caixa Humano, sem o que nunca entra nela).
const opcoesDoMenu = computed(() => opcoesDoFiltrar(props.caixa))
function escolherDoMenu(value: string) {
  menuAberto.value = false
  // Clicar de novo no filtro escolhido tira o filtro (volta para Todas — na
  // Caixa Humano, para "Falta responder").
  mudar('filtro', filtros.value.filtro === value ? padrao.value : value)
}

// A escolha da plataforma (antes um <select> só em tela estreita) virou os
// chips acima da Caixa (AtendimentoFiltroPlataforma), que só mostram as
// plataformas que existem para a pessoa.

// O seletor de loja (tela estreita, onde a barra some): as lojas com
// integração e, como na barra (02/10/2026), as linhas sem integração que
// filtram — o site (`externo_ref`) e a conta de rede (`rede_social_id`: o
// Direct e os comentários dela). A chave diz qual filtro a opção liga.
// A plataforma pode ser um GRUPO dos chips ("Redes" = "instagram,facebook").
const escolhidas = computed(() => (filtros.value.plataforma || '').split(',').filter(Boolean))
// UMA plataforma escolhida (os nomes de caixa e a loja dizem respeito a ela).
const umaPlataforma = computed(() => (escolhidas.value.length === 1 ? escolhidas.value[0] : ''))
type ResumoLojaLista = NonNullable<Resumo['lojas']>[number]
function chaveDaLoja(l: Pick<ResumoLojaLista, 'integration_id' | 'externo_ref' | 'rede_social_id'>): string {
  if (l.integration_id) return `i:${l.integration_id}`
  if (l.rede_social_id) return `r:${l.rede_social_id}`
  if (l.externo_ref) return `e:${l.externo_ref}`
  return ''
}
const lojas = computed(() => {
  const ls = props.resumo?.lojas || []
  const f = escolhidas.value
  // Conversa de loja que saiu do DaVinci fica sem integration_id: não dá
  // para filtrar por ela (aparece em "todas lojas"). A loja do robô sem
  // integração também não (só a plataforma inteira).
  return ls
    .map((l) => ({ ...l, chave: chaveDaLoja(l) }))
    .filter((l) => !!l.chave)
    .filter((l) => !f.length || f.includes(l.plataforma))
    .sort((a, b) => a.plataforma.localeCompare(b.plataforma) || (a.conta || '').localeCompare(b.conta || '', 'pt-BR'))
})
// O número da loja no seletor: o mesmo da barra (o do Duoke na Caixa, o da
// Caixa Humano nela).
function numeroNoSeletor(l: ResumoLojaLista): number {
  return numeroDe(l, emHumano.value ? 'humano' : 'nao_lidas_duoke')
}
const lojaEscolhida = computed(() => chaveDaLoja({
  integration_id: filtros.value.integration_id || null,
  externo_ref: filtros.value.externo_ref || null,
  rede_social_id: filtros.value.rede_social_id || null,
}))
function escolherLoja(chave: string) {
  const l = lojas.value.find((x) => x.chave === chave)
  // Loja com integração (ou "todas lojas"): o caminho de sempre.
  if (!l || l.integration_id) {
    mudar('integration_id', l?.integration_id || '')
    return
  }
  // Site e conta de rede: como o clique na barra (AtendimentoLojas).
  filtros.value = {
    ...filtros.value,
    plataforma: l.plataforma,
    integration_id: '',
    canal: '',
    externo_ref: l.rede_social_id ? '' : l.externo_ref || '',
    rede_social_id: l.rede_social_id || '',
  }
}
// O Instagram tem duas caixas na mesma conta quando os comentários estão
// sendo lidos (02/10/2026): o Direct (só leitura) e os comentários. Aí a
// lista diz de qual caixa é a conversa, e o seletor de caixa aparece.
const CAIXAS_INSTAGRAM = [
  { value: 'dm', label: 'Direct' },
  { value: 'comentario', label: 'Comentários' },
]
const instagramComComentarios = computed(() => !!props.resumo?.canais?.some((c) => c.plataforma === 'instagram' && c.canal === 'comentario'))
const canais = computed(() =>
  umaPlataforma.value === 'instagram' && instagramComComentarios.value ? CAIXAS_INSTAGRAM : canaisDa(umaPlataforma.value),
)

// ─── itens ──────────────────────────────────────────────────────────────────
function titulo(c: ConversaResumo) {
  return c.comprador_nome || (c.pedido_marketplace ? `Pedido ${c.pedido_marketplace}` : 'Comprador')
}
// Ao lado do nome, só o CANAL (M-880): '' = sem nada (nem a barra).
function loja(c: ConversaResumo): string {
  // Conta do Instagram com Direct e comentários.
  if (c.plataforma === 'instagram' && instagramComComentarios.value) return canalLabel(c.canal)
  // Só onde a loja tem mais de uma caixa o canal ajuda (ML: Pergunta ×
  // Pós-venda; Magalu: Pergunta × Chat × SAC); nos outros é sempre o mesmo.
  return variasCaixas(c.plataforma) ? canalLabel(c.canal) : ''
}
// Prévia como no Duoke: o que não é texto vira "[Pedido]", "[Produto]",
// "[Imagem]" — o cartão do pedido não tem texto, e a linha ficava vazia.
const PREVIA_TIPO: Record<string, string> = {
  imagem: '[Imagem]',
  produto: '[Produto]',
  pedido: '[Pedido]',
  video: '[Vídeo]',
  arquivo: '[Arquivo]',
  outro: '[Mensagem]',
}
function previa(c: ConversaResumo) {
  // Sem os ** do markdown do assistente do ML (mediação) na prévia.
  let t = (c.ultima_mensagem_resumo || '').replace(/\*\*/g, '').trim()
  const tipo = (c.ultima_mensagem_tipo || '').toLowerCase()
  // Mensagem sem texto: o backend guarda o tipo cru no resumo ("[pedido]",
  // gravar.recalcular) — vira o rótulo do Duoke ("[Pedido]").
  const cru = /^\[([a-z_]+)\]$/.exec(t)
  if (cru) t = PREVIA_TIPO[cru[1]] || PREVIA_TIPO[tipo] || PREVIA_TIPO.outro
  const marca = tipo && tipo !== 'texto' && !t.startsWith('[') ? PREVIA_TIPO[tipo] || '' : ''
  const corpo = [marca, t].filter(Boolean).join(' ')
  if (!corpo) return c.anuncio_titulo || ''
  return c.ultima_autor === 'loja' ? `Loja: ${corpo}` : corpo
}
// A etiqueta na linha: selo só das que pedem atenção (Pós-venda sem
// destaque), mais o indicador das secundárias e a mão da troca manual.
function temEtiqueta(c: ConversaResumo) {
  return !!(faixaDaEtiqueta(c.etiqueta) || secundariasDe(c.etiqueta, c.etiquetas_secundarias).length)
}
function temSelos(c: ConversaResumo) {
  return !!(c.humano || temEtiqueta(c) || c.eh_pergunta || c.afiliado || c.envio_a_conferir || c.tem_rascunho || c.atribuido_a || c.ia_pausada || c.somente_leitura || c.sem_resposta_necessaria || c.situacao === 'bloqueada' || c.situacao === 'fechada')
}
// Na linha escolhida (fundo azul) os selos coloridos viram translúcidos —
// âmbar/violeta em cima do azul não se lê.
function selo(sel: boolean, cls: string) {
  return sel ? 'bg-white/20 text-current' : cls
}

// Os modos da Caixa Humano (null = toda loja: "todos" ou a API antiga).
const modosHumano = computed(() => modosDaCaixaHumano(props.resumo?.flags))
const dicaHumano = computed(() => {
  const oQue = `o que a IA não pode responder (ou não respondeu em ${ESPERA_IA_MIN} min) e falta responder, a mais recente em cima — respondeu, sai daqui.`
  return modosHumano.value ? `Só as contas ${textoModosHumano(modosHumano.value)}: ${oQue}` : `Só ${oQue}`
})
// A hora da linha: na Caixa Humano, a do turno (a última mensagem do cliente
// — a ordem dela, 14/10/2026); na Caixa, a da última mensagem, como no Duoke.
function horaDaLinha(c: ConversaResumo): { em: string | null; titulo: string } {
  const doTurno = emHumano.value && !!c.turno_em
  const em = doTurno ? c.turno_em! : c.ultima_mensagem_em
  const quando = em ? new Date(em).toLocaleString('pt-BR') : ''
  return { em, titulo: doTurno && quando ? `última mensagem do cliente: ${quando}` : quando }
}
// Nenhum canal das lojas da pessoa no modo: a Caixa Humano não tem de onde vir.
const semLojaNosModos = computed(() => !!props.resumo && !!modosHumano.value && canaisNosModos(props.resumo.canais, modosHumano.value) === 0)
// A loja escolhida na barra está fora dos modos (a do robô: não dá para saber).
const lojaForaDosModos = computed(() => {
  const f = filtros.value
  if (!props.resumo || !modosHumano.value) return false
  return lojaNosModos(props.resumo.canais, f, modosHumano.value) === false
})
// A plataforma escolhida (no topo ou pela barra: `filtros.plataforma`, que
// vai para a API) sem loja nos modos: a Caixa Humano dela fica sempre vazia
// — hoje ML, TikTok, Magalu e Amazon, que o Duoke responde. '' = não é o caso;
// senão "do Mercado Livre" (para a frase do vazio).
const plataformaForaDosModos = computed(() => {
  const modos = modosHumano.value
  const ps = plataformasDoValor(filtros.value.plataforma)
  if (!props.resumo || !modos || plataformaNosModos(props.resumo.canais, ps, modos) !== false) return ''
  return ps.map((p) => plataformaInfo(p).de).join(' ou ')
})
// A Caixa Humano vazia: sem loja no modo (nenhuma, a loja escolhida ou a
// plataforma escolhida), isso (e o link para "Lojas e modo"); sem filtro
// nenhum, a boa notícia; com filtro, o de sempre (com a busca, "nada
// encontrado").
const foraDosModos = computed(() => semLojaNosModos.value || lojaForaDosModos.value || !!plataformaForaDosModos.value)
const textoVazioHumano = computed(() => {
  const modos = modosHumano.value
  if (modos && semLojaNosModos.value) return `Nenhuma conta está ${textoModosHumano(modos)} — a Caixa Humano só mostra as contas ${textoModosHumano(modos)}.`
  if (modos && lojaForaDosModos.value) return `Esta conta não está ${textoModosHumano(modos)} — a Caixa Humano só mostra as contas ${textoModosHumano(modos)}.`
  if (modos && plataformaForaDosModos.value) return `Nenhuma conta ${plataformaForaDosModos.value} está ${textoModosHumano(modos)} — a Caixa Humano só mostra as contas ${textoModosHumano(modos)}.`
  if (filtros.value.q) return 'Nada encontrado para essa busca na Caixa Humano.'
  if (filtros.value.filtro === padrao.value) return 'Nada esperando uma pessoa agora — o que a IA não puder responder aparece aqui.'
  return 'Nenhuma conversa na Caixa Humano com esses filtros.'
})

const VAZIO: Record<string, string> = {
  aguardando: 'Nada esperando resposta agora.',
  automatica: 'Nenhuma conversa só com a resposta automática.',
  pre_venda: 'Nenhuma conversa de pré-venda com esses filtros.',
  pos_venda: 'Nenhuma conversa de pós-venda com esses filtros.',
  reclamacao: 'Nenhuma reclamação aberta com esses filtros.',
  devolucao: 'Nenhuma devolução aberta com esses filtros.',
  ag_cancelamento: 'Nenhum pedido em Aguardando Cancelamento com esses filtros.',
  avaliacao: 'Nenhuma avaliação sem resposta com esses filtros.',
  vencendo: 'Nenhuma conversa perto de vencer.',
  vencidas: 'Nenhuma conversa vencida.',
  com_rascunho: 'Nenhuma sugestão da IA esperando conferência.',
  a_conferir: 'Nenhuma resposta esperando conferência — tudo que saiu pelo DaVinci foi confirmado.',
  minhas: 'Nenhuma conversa atribuída a você.',
  fechadas: 'Nenhuma conversa fechada com esses filtros.',
  afiliado: 'Nenhum chat de afiliado aberto com esses filtros.',
  aguardando_pagamento: 'Nenhuma oferta de brinde esperando pagamento com esses filtros.',
  acao: 'Nenhuma conversa esperando uma ação sua na plataforma com esses filtros.',
  todas: 'Nenhuma conversa com esses filtros.',
}
// Os comentários das redes não entram no "Falta responder" (só o chat,
// 14/10/2026): na caixa Comentários, o vazio aponta o filtro Mídia.
const comentariosForaDoFalta = computed(() => filtros.value.filtro === 'aguardando' && filtros.value.canal === 'comentario')
const textoVazio = computed(() => {
  if (filtros.value.q) return 'Nada encontrado para essa busca.'
  if (comentariosForaDoFalta.value) return 'Os comentários não entram no "Falta responder" (só o chat): os que esperam a resposta da marca ficam no filtro Mídia.'
  return VAZIO[filtros.value.filtro] || VAZIO.todas
})

// ↑/↓ com o foco na lista: anda pelas conversas (a equipe responde em
// sequência — tirar a mão do teclado a cada conversa cansa).
const listaRef = ref<HTMLElement | null>(null)
// Acessibilidade: o foco fica no listbox (o <ul>, uma parada de Tab só) e o
// leitor de tela anuncia a conversa escolhida pelo `aria-activedescendant`.
// Por isso os itens não entram no Tab (tabindex -1) e o <li> vira
// `presentation` — um listitem entre o listbox e a option quebra a relação.
// Erro, vazio e "carregar mais" ficam fora do listbox (não são opções).
function opcaoId(id: string) {
  return `atd-conversa-${id}`
}
const ativa = computed(() => (props.selecionada && props.itens.some((c) => c.id === props.selecionada) ? opcaoId(props.selecionada) : undefined))
function mover(delta: number) {
  if (!props.itens.length) return
  const i = props.itens.findIndex((c) => c.id === props.selecionada)
  const j = i < 0 ? 0 : Math.min(props.itens.length - 1, Math.max(0, i + delta))
  const alvo = props.itens[j]
  if (!alvo) return
  emit('selecionar', alvo.id)
  nextTick(() => listaRef.value?.querySelector<HTMLElement>(`[data-conversa="${CSS.escape(alvo.id)}"]`)?.scrollIntoView({ block: 'nearest' }))
}
</script>

<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <!-- filtros -->
    <div class="shrink-0 space-y-2 border-b p-2">
      <div class="relative">
        <Search class="absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
        <input
          v-model="busca"
          class="h-8 w-full rounded-md border bg-background pl-8 pr-7 text-sm"
          placeholder="buscar comprador, pedido, nº do Bling, SKU…"
          aria-label="buscar conversas"
        />
        <button v-if="busca" type="button" class="absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-0.5 text-muted-foreground hover:bg-muted" title="limpar busca" @click="busca = ''">
          <X class="size-3.5" />
        </button>
      </div>
      <!-- A loja: na barra de lojas em tela larga; aqui só quando ela some (tela
           estreita). A caixa do ML (Pergunta/Pós-venda) fica sempre. -->
      <div class="gap-1.5" :class="canais.length > 1 ? 'flex' : 'flex lg:hidden'">
        <select
          :value="lojaEscolhida"
          class="h-8 min-w-0 flex-1 rounded-md border bg-background px-1.5 text-xs lg:hidden"
          aria-label="conta"
          :disabled="!!filtros.plataforma && !lojas.length"
          @change="escolherLoja(($event.target as HTMLSelectElement).value)"
        >
          <option value="">todas contas</option>
          <option v-for="l in lojas" :key="l.chave" :value="l.chave">
            {{ umaPlataforma ? '' : `${plataformaInfo(l.plataforma).curto} · ` }}{{ l.conta || 'sem nome' }}<template v-if="numeroNoSeletor(l)"> ({{ numeroNoSeletor(l) }})</template>
          </option>
        </select>
        <select
          v-if="canais.length > 1"
          :value="filtros.canal"
          class="h-8 min-w-[92px] shrink-0 rounded-md border bg-background px-1.5 text-xs lg:flex-1"
          aria-label="canal"
          @change="mudar('canal', ($event.target as HTMLSelectElement).value)"
        >
          <option value="">{{ plataformaInfo(umaPlataforma).curto }}: todas as caixas</option>
          <option v-for="c in canais" :key="c.value" :value="c.value">{{ c.label }}</option>
        </select>
      </div>
      <!-- abas (Todas / Falta responder) + menu Filtrar, como o Duoke; na Caixa
           Humano, o título dela com o número no lugar das abas -->
      <div class="flex items-end gap-2 border-b">
        <div
          v-if="emHumano"
          class="flex min-w-0 flex-1 items-center gap-1 pb-1.5 text-xs font-medium text-primary"
          :title="`Só o que falta responder e a IA não pode responder (reclamação, devolução, pediu atendente, assunto de dinheiro ou direito…)${modosHumano ? `, nas contas ${textoModosHumano(modosHumano)}` : ''} — respondeu, sai daqui`"
          data-titulo-humano
        >
          <UserRound class="size-3.5 shrink-0" aria-hidden="true" />
          <span class="truncate">Caixa Humano</span>
          <span
            v-if="contagem.humano"
            class="min-w-[18px] rounded-full bg-red-500 px-1 text-center text-[10px] font-semibold tabular-nums text-white"
          >{{ contagem.humano > 99 ? '99+' : contagem.humano }}</span>
        </div>
        <div v-else class="flex min-w-0 flex-1 items-end gap-3" role="tablist" aria-label="conversas">
          <button
            v-for="a in ABAS_LISTA"
            :key="a.value"
            type="button"
            role="tab"
            class="-mb-px inline-flex items-center gap-1 border-b-2 px-0.5 pb-1.5 text-xs font-medium transition-colors"
            :class="filtros.filtro === a.value ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'"
            :title="a.hint"
            :aria-selected="filtros.filtro === a.value"
            @click="mudar('filtro', a.value)"
          >
            {{ a.label }}
            <span
              v-if="a.value === 'aguardando' && contagem.aguardando"
              class="min-w-[18px] rounded-full bg-red-500 px-1 text-center text-[10px] font-semibold tabular-nums text-white"
            >{{ contagem.aguardando > 99 ? '99+' : contagem.aguardando }}</span>
          </button>
        </div>
        <button
          type="button"
          class="mb-1 inline-flex h-7 shrink-0 items-center gap-1 rounded-md border px-2 text-[11px] transition-colors hover:bg-muted"
          title="Pedidos em Aguardando Cancelamento no Bling, com ou sem conversa: o motivo e as sugestões de troca"
          data-abrir-ag-cancelamento
          @click="agListaAberta = true"
        >
          <PackageX class="size-3.5" /> Ag. cancel.
        </button>
        <div ref="menuRef" class="relative mb-1 shrink-0" @keydown.esc="menuAberto = false">
          <button
            type="button"
            class="inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[11px] transition-colors"
            :class="filtroDoMenu ? 'border-primary bg-primary/10 text-primary' : 'hover:bg-muted'"
            aria-haspopup="menu"
            :aria-expanded="menuAberto"
            @click="menuAberto = !menuAberto"
          >
            <ListFilter class="size-3.5" /> Filtrar
          </button>
          <div
            v-if="menuAberto"
            role="menu"
            aria-label="filtrar conversas"
            class="absolute right-0 z-30 mt-1 w-60 rounded-md border bg-background p-1 shadow-lg"
          >
            <template v-for="(f, i) in opcoesDoMenu" :key="f.value">
              <div
                v-if="FILTROS_ETIQUETA.has(f.value) && (i === 0 || !FILTROS_ETIQUETA.has(opcoesDoMenu[i - 1].value))"
                role="separator"
                class="mx-2 mt-1 border-t pt-1 text-[10px] uppercase tracking-wide text-muted-foreground"
              >Etiqueta</div>
              <button
                type="button"
                role="menuitemradio"
                :aria-checked="filtros.filtro === f.value"
                class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-xs hover:bg-muted"
                :class="filtros.filtro === f.value ? 'font-medium text-primary' : ''"
                :title="f.hint"
                @click="escolherDoMenu(f.value)"
              >
                <span class="min-w-0 flex-1 truncate">{{ f.label }}</span>
                <span
                  v-if="!emHumano && contagem[f.value] !== undefined && contagem[f.value] !== null"
                  class="min-w-[18px] rounded-full px-1 text-center text-[10px] font-semibold tabular-nums"
                  :class="contadorCls(f.value, contagem[f.value])"
                >{{ contagem[f.value] }}</span>
                <Check v-if="filtros.filtro === f.value" class="size-3.5 shrink-0" />
              </button>
            </template>
          </div>
        </div>
      </div>
      <!-- Caixa Humano: o que é, numa linha; e o aviso quando a triagem está desligada no servidor -->
      <p v-if="emHumano" class="text-[11px] leading-snug text-muted-foreground" data-dica-humano>
        {{ dicaHumano }}
        <span v-if="resumo?.flags?.humano_ativa === false" class="block text-amber-700 dark:text-amber-300" data-humano-desligada>
          A triagem está desligada no servidor: aqui só aparecem as conversas com a IA pausada ou sem resposta da IA.
        </span>
      </p>
      <div v-if="filtroDoMenu" class="flex items-center gap-1 text-[11px]">
        <span class="text-muted-foreground">Filtro:</span>
        <span class="inline-flex items-center gap-1 rounded-full border border-primary bg-primary/10 px-2 py-0.5 text-primary" :title="filtroDoMenu.hint">
          {{ filtroDoMenu.label }}
          <button type="button" class="rounded-full hover:bg-primary/20" aria-label="tirar o filtro" @click="mudar('filtro', padrao)">
            <X class="size-3" />
          </button>
        </span>
      </div>
    </div>

    <!-- itens -->
    <div ref="listaRef" class="min-h-0 flex-1 overflow-y-auto">
      <div v-if="erro" class="m-2 space-y-1 rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-600 dark:text-red-400">
        <div>{{ erro }}</div>
        <button type="button" class="inline-flex items-center gap-1 underline" @click="emit('recarregar')"><RotateCcw class="size-3" /> tentar de novo</button>
      </div>

      <div v-if="carregando && !itens.length" class="space-y-2 p-3" aria-busy="true">
        <div v-for="i in 6" :key="i" class="space-y-1.5 rounded-md border p-2">
          <div class="h-3 w-1/3 animate-pulse rounded bg-muted" />
          <div class="h-3 w-2/3 animate-pulse rounded bg-muted" />
          <div class="h-3 w-full animate-pulse rounded bg-muted" />
        </div>
      </div>

      <div v-else-if="!itens.length && !erro" class="px-4 py-10 text-center text-sm text-muted-foreground">
        <component :is="emHumano ? UserRound : Inbox" class="mx-auto mb-2 size-6 opacity-60" />
        {{ emHumano ? textoVazioHumano : textoVazio }}
        <div v-if="emHumano && foraDosModos && linkContas" class="mt-2">
          <button type="button" class="text-xs underline" data-abrir-lojas @click="emit('abrirAba', 'lojas')">ver em Cadastros › Atendimento › Contas</button>
        </div>
        <div v-if="!emHumano && comentariosForaDoFalta" class="mt-2">
          <button type="button" class="text-xs underline" data-ver-midia @click="mudar('filtro', 'midia')">ver no filtro Mídia</button>
        </div>
        <div v-if="filtros.filtro !== padrao" class="mt-2">
          <button type="button" class="text-xs underline" @click="mudar('filtro', padrao)">{{ emHumano ? 'tirar o filtro' : 'ver todas' }}</button>
        </div>
      </div>

      <ul
        v-else
        class="space-y-0.5 px-1.5 py-1 focus:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-primary"
        tabindex="0"
        role="listbox"
        aria-label="conversas"
        :aria-activedescendant="ativa"
        :aria-busy="carregando || undefined"
        @keydown.down.prevent="mover(1)"
        @keydown.up.prevent="mover(-1)"
      >
        <li v-for="c in itens" :key="c.id" role="presentation">
          <button
            :id="opcaoId(c.id)"
            type="button"
            role="option"
            tabindex="-1"
            :aria-selected="c.id === selecionada"
            :data-conversa="c.id"
            class="relative flex w-full items-start gap-2.5 rounded-lg px-2 py-2 text-left transition-colors"
            :class="[
              c.id === selecionada ? 'bg-primary text-primary-foreground shadow-sm' : 'hover:bg-muted/70',
              c.situacao === 'fechada' && c.id !== selecionada ? 'opacity-60' : '',
            ]"
            :data-etiqueta="c.etiqueta || undefined"
            @click="emit('selecionar', c.id)"
          >
            <!-- Faixa da etiqueta (Reclamação vermelho, Ag. cancelamento laranja,
                 Devolução roxo, Pré-venda azul; Pós-venda sem destaque). -->
            <span
              v-if="faixaDaEtiqueta(c.etiqueta)"
              class="absolute inset-y-1.5 left-0 w-1 rounded-full"
              :class="faixaDaEtiqueta(c.etiqueta)"
              aria-hidden="true"
              data-faixa
            />
            <span class="min-w-0 flex-1">
              <span class="flex items-center gap-1 text-[13px] leading-5">
                <span class="min-w-0 truncate" :class="linhaMarcada(c, emHumano) ? 'font-semibold' : 'font-medium'" :title="titulo(c)">{{ titulo(c) }}</span>
                <!-- o canal inteiro: quem corta com "…" é o nome -->
                <template v-if="loja(c)">
                  <span class="shrink-0 opacity-40" aria-hidden="true">|</span>
                  <span class="shrink-0" :class="c.id === selecionada ? '' : 'text-foreground/80'" :title="loja(c)" data-canal>{{ loja(c) }}</span>
                </template>
                <!-- a bolinha de não lidas colada na hora (M-880; antes, no círculo da pessoa) -->
                <span class="ml-auto flex shrink-0 items-center gap-1 pl-1">
                  <span
                    v-if="bolinhaDaLinha(c, emHumano)"
                    class="flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-semibold leading-none text-white tabular-nums"
                    :title="`${bolinhaDaLinha(c, emHumano)} mensagem(ns) do comprador sem resposta`"
                    data-bolinha
                  >{{ bolinhaDaLinha(c, emHumano) > 99 ? '99+' : bolinhaDaLinha(c, emHumano) }}</span>
                  <span
                    class="shrink-0 text-[11px] tabular-nums"
                    :class="c.id === selecionada ? 'text-primary-foreground/80' : 'text-muted-foreground'"
                    :title="horaDaLinha(c).titulo"
                    data-hora
                  >{{ horaLista(horaDaLinha(c).em, agora) }}</span>
                </span>
              </span>
              <span class="mt-0.5 flex items-center gap-1.5">
                <span
                  class="min-w-0 flex-1 truncate text-xs"
                  :class="c.id === selecionada ? 'text-primary-foreground/85' : 'text-muted-foreground'"
                  :title="previa(c)"
                >{{ previa(c) || '—' }}</span>
                <span
                  v-if="prazoDe(c, agora) && prazoDe(c, agora)!.nivel !== 'ok'"
                  class="shrink-0 rounded px-1 py-px text-[10px] font-medium"
                  :class="selo(c.id === selecionada, prazoDe(c, agora)!.cls)"
                  :title="tituloDoPrazo(c, prazoDe(c, agora)!.titulo, emHumano)"
                >{{ prazoDe(c, agora)!.texto }}</span>
                <span
                  v-else-if="prazoDe(c, agora)"
                  class="shrink-0 text-[10px] tabular-nums"
                  :class="c.id === selecionada ? 'text-primary-foreground/70' : 'text-muted-foreground'"
                  :title="tituloDoPrazo(c, prazoDe(c, agora)!.titulo, emHumano)"
                >{{ prazoDe(c, agora)!.texto }}</span>
              </span>
              <span v-if="temSelos(c)" class="mt-1 flex flex-wrap items-center gap-1 text-[10px]">
                <!-- Caixa Humano (09/10/2026): por que a IA não responde esta —
                     o primeiro motivo, "+N" os outros, todos no title. -->
                <span
                  v-if="c.humano"
                  class="inline-flex min-w-0 max-w-full items-center gap-0.5 rounded px-1.5 py-px font-medium"
                  :class="selo(c.id === selecionada, corHumano(c.humano).chip)"
                  :title="chipHumano(c.humano)?.titulo"
                  data-selo-humano
                >
                  <UserRound class="size-3 shrink-0" aria-hidden="true" />
                  <span class="truncate">{{ chipHumano(c.humano)?.texto }}</span>
                  <span v-if="(chipHumano(c.humano)?.mais ?? 0) > 0" class="shrink-0 opacity-75">+{{ chipHumano(c.humano)?.mais }}</span>
                </span>
                <AtendimentoEtiqueta
                  v-if="temEtiqueta(c)"
                  :etiqueta="c.etiqueta"
                  :secundarias="c.etiquetas_secundarias"
                  :manual="c.etiqueta_manual"
                  :desde="c.etiqueta_desde"
                  :estrelas="c.avaliacao_estrelas"
                  :selecionada="c.id === selecionada"
                  esconder-pos-venda
                />
                <!-- RF7: comentário com pergunta ainda sem resposta da marca — vem
                     primeiro no filtro Mídia (desde 14/10/2026 o "Falta responder"
                     é só o chat: o comentário não entra nele). -->
                <span
                  v-if="c.eh_pergunta"
                  class="inline-flex items-center gap-0.5 rounded px-1.5 py-px font-medium"
                  :class="selo(c.id === selecionada, 'bg-pink-500/15 text-pink-700 dark:text-pink-300')"
                  title="pergunta sem resposta da marca: vem primeiro no filtro Mídia"
                  data-selo-pergunta
                >
                  <span class="font-bold" aria-hidden="true">?</span> pergunta
                </span>
                <!-- Chat de afiliado da Shopee (15/10/2026): o criador de conteúdo que
                     divulga a loja — conta no número; desde 29/10/2026 responde-se
                     por aqui (só pessoa) e tem o filtro "Afiliados". -->
                <span
                  v-if="c.afiliado"
                  class="rounded px-1.5 py-px font-medium"
                  :class="selo(c.id === selecionada, 'bg-amber-500/15 text-amber-800 dark:text-amber-300')"
                  title="chat de afiliado da Shopee (criador de conteúdo): conta no número da Caixa; responda por aqui — só pessoa, a IA e as automações não entram"
                  data-selo-afiliado
                >Afiliado</span>
                <span
                  v-if="c.envio_a_conferir"
                  class="inline-flex items-center gap-0.5 rounded px-1.5 py-px font-medium"
                  :class="selo(c.id === selecionada, 'bg-amber-500/20 text-amber-800 dark:text-amber-300')"
                  title="a plataforma não confirmou uma resposta nossa — abra e marque se ela chegou ao comprador"
                >
                  <TriangleAlert class="size-3" /> a conferir
                </span>
                <span v-if="c.tem_rascunho" class="inline-flex items-center gap-0.5 rounded px-1.5 py-px font-medium" :class="selo(c.id === selecionada, 'bg-violet-500/15 text-violet-700 dark:text-violet-300')">
                  <Sparkles class="size-3" /> IA sugeriu
                </span>
                <span v-if="c.atribuido_a" class="inline-flex items-center gap-0.5 rounded px-1.5 py-px" :class="selo(c.id === selecionada, 'bg-sky-500/15 text-sky-700 dark:text-sky-300')" :title="`atribuída a ${c.atribuido_a_nome || 'alguém'}`">
                  <UserRound class="size-3" /> {{ c.atribuido_a === meuId ? 'você' : (c.atribuido_a_nome || 'atribuída') }}
                </span>
                <span v-if="c.ia_pausada" class="inline-flex items-center gap-0.5 rounded px-1.5 py-px" :class="selo(c.id === selecionada, 'bg-muted text-muted-foreground')" title="a IA não sugere nesta conversa">
                  <PauseCircle class="size-3" /><Bot class="size-3" /> pausada
                </span>
                <span v-if="c.sem_resposta_necessaria" class="rounded px-1.5 py-px" :class="selo(c.id === selecionada, 'bg-muted text-muted-foreground')">não precisa de resposta</span>
                <span v-if="c.situacao === 'bloqueada' && c.canal === 'avaliacao'" class="rounded px-1.5 py-px" :class="selo(c.id === selecionada, 'bg-muted text-muted-foreground')" title="a plataforma não deixa responder esta avaliação pela API — trate e use “Marcar como tratada” no cartão">sem resposta pela API</span>
                <span v-else-if="c.situacao === 'bloqueada'" class="rounded px-1.5 py-px" :class="selo(c.id === selecionada, 'bg-red-500/15 text-red-700 dark:text-red-300')">bloqueada</span>
                <span v-if="c.situacao === 'fechada'" class="rounded px-1.5 py-px" :class="selo(c.id === selecionada, 'bg-muted text-muted-foreground')">fechada</span>
                <span v-if="c.somente_leitura" class="inline-flex items-center gap-0.5 rounded px-1.5 py-px" :class="selo(c.id === selecionada, 'bg-muted text-muted-foreground')" title="só leitura no Atendimento">
                  <Lock class="size-3" /> só leitura
                </span>
              </span>
            </span>
          </button>
        </li>
      </ul>

      <div v-if="temMais && itens.length" class="p-2">
        <button
          type="button"
          class="flex w-full items-center justify-center gap-1.5 rounded-md border py-1.5 text-xs hover:bg-muted disabled:opacity-60"
          :disabled="carregandoMais"
          @click="emit('carregarMais')"
        >
          <Loader2 v-if="carregandoMais" class="size-3.5 animate-spin" />
          carregar mais
        </button>
      </div>
    </div>
    <AtendimentoAgCancelamentoLista v-if="agListaAberta" v-model:aberto="agListaAberta" @abrir-conversa="abrirDaListaAg" />
  </div>
</template>
