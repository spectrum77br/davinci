<script setup lang="ts">
import { Eye, Inbox, Mail, MessageSquareText, RefreshCw, TriangleAlert } from 'lucide-vue-next'
import { useResizeObserver, useWindowSize } from '@vueuse/core'
import {
  AVISO_SO_LEITURA,
  avisoSimulador,
  avisoZap,
  categoriasDe,
  comoLista,
  erroDaApi,
  leiturasParadas,
  plataformasDoCadastro,
  podeCosturar,
  registrarCategorias,
  useRelogio,
  usePollingVisivel,
  vemDepoisNaLista,
  type ConversaResumo,
  type Modelo,
  type Resumo,
} from '~/components/AtendimentoPlataforma.vue'
import type { FiltrosLista } from '~/components/AtendimentoLista.vue'
import type { ContagensDeConversa } from '~/components/AtendimentoLojas.vue'
import { emailsDoSite, gruposDoSite, sitesSemANaoLida } from '~/components/AtendimentoLojas.vue'
import type { EmailDaCaixa, EmailsDaLoja, EscolhaEmail, GrupoDaBarra, SiteDaBarra } from '~/components/AtendimentoLojas.vue'
import { topoDoValor } from '~/components/AtendimentoFiltroPlataforma.vue'
import { ehTodas, filtroDasConversas, filtrosDeTodas, temCaixaPorOrigem, type ResumoPorOrigem } from '~/components/AtendimentoCaixaOrigens.vue'
import { useCaixaOrigens } from '~/composables/useCaixaOrigens'

// FASE DE OBSERVAÇÃO (SO_ADMIN em apps/api/app/routers/atendimento.py): a
// mesma trava do menu (AppSidebar) e da API. Desde 07/10/2026 ("pode liberar
// pras outras pessoas do DaVinci verem pra já obtermos feedbacks, mas claro
// por enquanto só leitura"), toda pessoa ativa entra — o /me traz
// `atendimento: true` (middleware `atendimento`) — e só quem o /me traz com
// `atendimento_mexe: true` (ATENDIMENTO_USUARIOS) responde e muda a caixa;
// os outros leem, pedem a sugestão da IA e dão 👍/👎. Quando a fase acabar:
// middleware: ['permission'], permission: { resource: 'atendimento', action: 'view' }.
definePageMeta({ middleware: ['atendimento'] })

// Atendimento (Pós-venda, 25/09/2026): a caixa única das conversas de Shopee,
// Mercado Livre, TikTok, Amazon e Magalu (30/09/2026: pergunta, chat e SAC),
// Temu e AliExpress (pelo robô do Mac mini) e o Direct do Instagram (só
// leitura), com a resposta sugerida pela IA pronta na caixa de resposta.
// Plano em docs/atendimento-unificado.md (Magalu: docs/atendimento-magalu.md).
// A equipe passa o dia nesta tela, então:
// - a Caixa tem a cara do Duoke (28/09/2026), em 4 colunas: barra de lojas
//   (com a bolinha vermelha de não lidas de cada loja; recolhível), fila,
//   conversa e o painel Pedido | Produto | Cupom (recolhível); em tela
//   estreita a barra some (os filtros de loja voltam para a fila) e vira uma
//   coluna com "voltar";
// - a fila se atualiza sozinha a cada 30 s e a conversa aberta a cada 15 s,
//   parando quando a aba do navegador fica escondida;
// - nada aqui liga envio: cada loja nasce em Observar (só lê) e o servidor
//   tem as chaves gerais (leitura, envio, IA). A faixa do topo diz o que está
//   desligado, numa linha curta (a frase inteira em "o que isso quer dizer?"),
//   para ninguém achar que a tela quebrou — sem roubar a altura da Caixa;
// - loja que parou de ler (05/10/2026: a Temu ficou dias sem ler sem ninguém
//   saber) aparece AQUI, não na Ouvidoria: a faixa vermelha "N lojas sem
//   ler" no topo da Caixa, com o link para "Lojas e modo", e a marca com a
//   contagem na aba. Vem no /resumo e some sozinha quando a loja volta a ler.
// - "Automáticas" (05/10/2026): as mensagens automáticas do Duoke recriadas
//   no DaVinci, por loja, começando em modo seco (registra o que mandaria e
//   compara com o Duoke; nada sai). Desenho em docs/atendimento-automacoes.md.
// - "Caixa Humano" (09/10/2026), ao lado da Caixa — o Eduardo: "criaremos ao
//   lado da Caixa uma Caixa Humano, que virá quando a IA não puder responder
//   a questão [...] só as que falta responder por um humano que a IA não
//   conseguiu". As MESMAS colunas da Caixa (lojas | lista | conversa), com a
//   lista filtrada pelo servidor (`?caixa=humano`: a régua da IA, sem chamar
//   o modelo — services/atendimento/humano.py), os números da Caixa Humano na
//   barra, no menu do topo e na aba, o motivo em cada linha e a faixa na
//   conversa. Plataforma, loja e busca valem nas duas. Respondeu, sai. Desde
//   14/10/2026 só as lojas no Automático (o dono: "a Caixa Humano só para as
//   lojas que estão automáticas" — o servidor filtra lista e números; sem
//   loja no modo, o vazio da lista aponta "Lojas e modo"); e, no mesmo dia,
//   "a caixa tem que responder mesmo; se não puder, manda pra Caixa Humano,
//   que tem que estar com a mais recente lá em cima e não embaixo": a lista
//   vem pelo turno (a última mensagem do cliente, a mais nova primeiro) com
//   qualquer filtro, e a conversa em que a IA não respondeu em 10 min entra
//   sozinha ("A IA não respondeu").
// - E-MAIL SÓ NA ABA E-MAIL (13/10/2026) — o Eduardo: "vamos deixar o e-mail
//   aparecer só na aba de e-mail; a do chat de atendimento aparece só no chat
//   mesmo". A conversa de e-mail da ponte saiu da Caixa e da Caixa Humano
//   (o servidor, `services/atendimento/separa_email.py`); ela abre AQUI, na
//   aba E-mail (das Filas e das Caixas), com a barra "voltar aos e-mails" e o
//   "vincular ao pedido" (AtendimentoEmailConversaBarra). Conversa de chat que
//   chega à aba E-mail (um link de dentro da conversa) vai para a Caixa, e a
//   de e-mail que chega à Caixa pelo id (`?conversa=`) vem para a aba E-mail.

type Aba = 'caixa' | 'humano' | 'mail' | 'lojas' | 'manual' | 'modelos' | 'automaticas' | 'metricas' | 'garantia' | 'banco' | 'gerente' | 'mensagens'
// M-729 (Prévia 138, 10/12/2026), pedido do dono: as abas no padrão da Vendas (.abas-padrao, a
// ativa na cor do tema), só o nome — sem símbolo e sem os contadores (56, 99+, 7).
// M-798 (11/12/2026), regra do dono para toda tela com Gerente: o Gerente é a 1ª aba e é ela que
// abre ao entrar; as demais em ordem alfabética — Gerente | Caixa | E-mail | Garantia | Métricas.
// "Excluir abas manual do agente, automático, banco de respostas": o Manual do agente, as
// Automáticas e o Banco de respostas saíram SÓ DA TELA ("Deixe como está por trás da tela"): as
// 49 regras do manual, o banco que a IA usa, a revisão do dia (👍/👎 na régua), o motor das
// automáticas (teto de 400/dia), as rotas e os robôs continuam iguais; os componentes ficam no
// código. Um link antigo com `?tab=manual`, `?tab=automaticas` ou `?tab=banco` abre a Caixa.
// A Caixa Humano SAIU (13/11/2026, o Eduardo: "deixaremos só a caixa normal"): um link antigo com
// `?tab=humano` abre a Caixa. As RESPOSTAS PRONTAS saíram no mesmo dia (`modelos`).
// "CONTAS E MODO" SAIU (M-731, Prévia 138, 3 de 3): as caixas e o Zap moram em Cadastros › Atendimento
// (Contas | Zap); o Modo saiu da tela (cada caixa continua no modo de hoje). Um link antigo com
// `?tab=lojas` e os botões que abriam a aba (`abrirAba('lojas')`) levam a Cadastros › Atendimento ›
// Contas. O componente da aba (AtendimentoCanais) fica no código.
const CONTAS_DO_ATENDIMENTO = '/cadastros/atendimento-contas'
// M-730 (Prévia 138, 2 de 3): a aba "Gerente" (a 1ª desde a M-798) — Tarefas e Resumo iguais aos da
// Vendas › Gerente, com a lista PRÓPRIA do Atendimento (area = 'atendimento'). Quem vê: quem vê o
// Atendimento — a chave `atendimento` do /me, a mesma que abre esta página (middleware/atendimento.ts)
// e a do Gerente (lib/gerentes.ts; o servidor confere de novo). Incluir, editar e excluir, só o
// administrador. O endereço é ?tab=gerente&gerente=tarefas|resumo|chamados (o link do sino abre o Resumo).
// M-823 (Eduardo 12/12/2026): o Gerente inteiro (Tarefas, Resumo e Chamados) é SÓ do administrador; quem não é
// não vê a aba e a tela abre na 1ª que ele vê (a Caixa).
const ABA_GERENTE_NA_TELA = true
const ABAS: { value: Aba; label: string }[] = [
  { value: 'gerente', label: 'Gerente' },
  { value: 'caixa', label: 'Caixa' },
  { value: 'mail', label: 'E-mail' },
  // M-737 (Prévia 140, 10/12/2026): os formulários do SAC do site
  // (components/AtendimentoAbaGarantia.vue).
  { value: 'garantia', label: 'Garantia' },
  // M-1060 (Prévia 186, 17/12/2026): as mensagens automáticas de evento (Amazon por e-mail, Shopee e
  // TikTok por chat) numa lista só (components/AtendimentoMensagens.vue). Só o administrador.
  { value: 'mensagens', label: 'Mensagens' },
  { value: 'metricas', label: 'Métricas' },
]

const { api } = useApi()
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
// Quem só lê (fase de observação): as ações de mexer somem ou ficam
// desligadas com o AVISO_SO_LEITURA — inclusive para os outros admins. A API
// recusa do mesmo jeito (403 `atendimento_so_leitura`).
const mexe = computed(() => auth.user?.atendimento_mexe === true)
// M-959 (16/12/2026): a Caixa, a Garantia e as Métricas abrem pelos grupos (Cadastros › Usuários grupos); o
// /me traz as desta pessoa em `atendimento_abas`, a mesma conta da API. Sem a lista (a API de antes), as três.
const PELO_GRUPO: Aba[] = ['caixa', 'garantia', 'metricas']
function veDoGrupo(a: Aba) {
  const minhas = auth.user?.atendimento_abas
  return !PELO_GRUPO.includes(a) || !Array.isArray(minhas) || minhas.includes(a)
}
const veCaixa = computed(() => veDoGrupo('caixa'))
// O aviso de "só leitura" some para quem responde (28/10/2026).
const soLeitura = computed(() => veCaixa.value && !mexe.value && auth.user?.atendimento_responde !== true)
const podeEditar = useCan('atendimento', 'edit')
// Prévia 176 (17/12/2026): os links "ver em Cadastros › Atendimento › Contas" (a faixa das lojas sem ler e o vazio da
// Caixa Humano) só para quem abre aquela tela: a caixinha cadastro_atendimento "ver" (o administrador passa).
const podeVerContas = useCan('cadastro_atendimento', 'view')
const ehAdmin = useIsAdmin()
const canEdit = computed(() => mexe.value && podeEditar.value)
// Responder e cuidar da CONVERSA (28/10/2026, o Eduardo: "ative resposta pra
// todos — a IA só sugere por enquanto"): toda a equipe que vê a caixa. As
// abas de configuração (Lojas e modo, Manual, Respostas prontas, Automáticas)
// continuam no `canEdit` (quem mexe).
const canResponder = computed(() => canEdit.value || auth.user?.atendimento_responde === true)
const isAdmin = computed(() => mexe.value && ehAdmin.value)
// "Sugerir agora" e 👍/👎: todo mundo que vê a caixa (é o feedback que o dono quer).
const canSugerir = computed(() => auth.user?.atendimento === true && veCaixa.value)
const agora = useRelogio()

// Sem acesso, links para `?tab=mail` e `abrirAba('mail')` voltam à Caixa.
// M-732/M-733 (Harry 10/12/2026, Prévia 139): "A caixa de e-mail só pode ser acessada por usuário do
// tipo administrador" — administrador = perfil Administrador no cadastro de usuários. As permissões
// `atendimento_email_*` não abrem mais a aba; a Caixa do Atendimento não muda.
const veAbaEmail = computed(() => ehAdmin.value)
// M-823: a aba Gerente, só o administrador.
const veAbaGerente = computed(() => ABA_GERENTE_NA_TELA && ehAdmin.value)
// M-1060: a aba Mensagens, só o administrador (como o E-mail e o Gerente).
function abasDe(veEmail: boolean, veGerente: boolean) {
  return ABAS.filter((a) => (a.value !== 'mail' || veEmail) && (a.value !== 'gerente' || veGerente) && (a.value !== 'mensagens' || ehAdmin.value) && veDoGrupo(a.value))
}
const abasVisiveis = computed(() => abasDe(veAbaEmail.value, veAbaGerente.value))
// A aba que abre ao entrar (M-798, 11/12/2026): a pedida no ?tab= (se a pessoa a vê); um ?tab=
// antigo ou inválido, ou um ?conversa= sem ?tab=, abre a Caixa (como antes); sem nenhum dos
// dois, a 1ª aba que a pessoa vê — o Gerente. Quem não vê a Caixa (M-959) cai sempre na 1ª que vê.
function abaInicial(abas: { value: Aba }[], tab: string, conversa: string | null): Aba {
  if (abas.some((a) => a.value === tab)) return tab as Aba
  if ((tab || conversa) && abas.some((a) => a.value === 'caixa')) return 'caixa'
  return abas[0]?.value ?? 'caixa'
}

// `?tab=metricas` abre direto na aba; `?conversa=<id>` abre a conversa (é o link
// que o alerta de prazo no sino leva; M-20) — com `?tab=mail`, a conversa de
// e-mail na aba E-mail (quem não vê a aba: na Caixa).
// M-798 (11/12/2026): sem ?tab= nem ?conversa=, a tela abre na 1ª aba que a pessoa vê (o
// Gerente). ?conversa= sem ?tab= continua abrindo a Caixa com a conversa; ?tab= antigo ou
// inválido (humano, banco, manual, automaticas; mail para quem não é admin) cai na Caixa.
const abaQuery = typeof route.query.tab === 'string' ? route.query.tab : ''
const conversaQuery = typeof route.query.conversa === 'string' && route.query.conversa ? route.query.conversa : null
const aba = ref<Aba>(abaInicial(abasDe(veAbaEmail.value, veAbaGerente.value), abaQuery, conversaQuery))
// M-730: a sub-aba do Gerente (Tarefas | Resumo | Chamados, M-823) no endereço; fora do Gerente o ?gerente= sai.
const gerenteAba = ref<'tarefas' | 'resumo' | 'chamados'>(
  route.query.gerente === 'resumo' || route.query.gerente === 'chamados' ? route.query.gerente : 'tarefas',
)
// M-731: a aba "Contas e modo" virou Cadastros › Atendimento › Contas.
if (abaQuery === 'lojas') void navigateTo({ path: CONTAS_DO_ATENDIMENTO }, { replace: true })
const selecionada = ref<string | null>(aba.value === 'mail' || !veCaixa.value ? null : conversaQuery)
// A conversa de E-MAIL aberta na aba E-mail (13/10/2026): nunca na Caixa.
const emailConversa = ref<string | null>(aba.value === 'mail' ? conversaQuery : null)
// A linha dela (o `mudou` da conversa): a barra decide o "vincular ao pedido".
const emailConversaLinha = ref<ConversaResumo | null>(null)
// Depois do vínculo na mesma conversa: relê do zero (a conversa remonta).
const emailConversaVersao = ref(0)
// O CHAT de onde a conversa de e-mail foi aberta (o "abrir na aba E-mail" do
// painel do chat): a barra dela oferece "voltar ao chat" e a Caixa continua
// com o chat aberto. `linkDoChat` = o link clicado dentro do chat, até a
// conversa que ele abriu dizer se é de e-mail (`aoMudarConversa`).
type Origem = { id: string; aba: Aba }
const chatDeOrigem = ref<Origem | null>(null)
let linkDoChat: { de: string; aba: Aba; para: string } | null = null
// A Caixa e a Caixa Humano usam as mesmas colunas, filtros e conversa aberta.
const naCaixa = computed(() => aba.value === 'caixa' || aba.value === 'humano')
const emHumano = computed(() => aba.value === 'humano')
// A lista de cada uma abre num filtro: a Caixa em "Todas" (como o Duoke); a
// Caixa Humano em "Falta responder" — tudo nela espera resposta (a ordem dela
// é sempre a do turno, a mais recente em cima: o servidor e `vemDepoisNaLista`).
function filtroPadraoDa(a: Aba): string {
  return a === 'humano' ? 'aguardando' : 'todas'
}

// M-798: o endereço sem ?tab= é o Gerente (a aba que abre); a Caixa grava ?tab=caixa.
function sincronizarUrl() {
  const query = { ...route.query }
  if (aba.value === 'gerente') delete query.tab
  else query.tab = aba.value
  const aberta = naCaixa.value ? selecionada.value : aba.value === 'mail' ? emailConversa.value : null
  if (aberta) query.conversa = aberta
  else delete query.conversa
  if (aba.value === 'gerente') query.gerente = gerenteAba.value
  else delete query.gerente
  void router.replace({ query })
}
watch([aba, selecionada, emailConversa, gerenteAba], sincronizarUrl)
// M-798: com a página já aberta, o menu "Atendimento" (o `/atendimento` puro: sem ?tab= nem
// ?conversa=) leva à 1ª aba, como ao entrar — e o F5 depois volta nela. O sincronizarUrl só deixa o
// endereço sem ?tab= no Gerente, então os dois não brigam.
function aoVoltarAoEnderecoPuro() {
  if (route.query.tab || route.query.conversa) return
  const primeira = abasVisiveis.value[0]?.value
  if (primeira && aba.value !== primeira) aba.value = primeira
}
watch(() => [route.query.tab, route.query.conversa], aoVoltarAoEnderecoPuro)
// M-959: a aba aberta deixou de ser da pessoa (o grupo mudou com a tela aberta): a 1ª que ela vê.
watch([abasVisiveis, aba], ([abas]) => {
  if (!veDoGrupo(aba.value) && abas[0]) aba.value = abas[0].value
})

// ─── resumo (contadores, lojas, flags) ──────────────────────────────────────
const resumo = ref<Resumo | null>(null)
const resumoErro = ref<string | null>(null)
let geracaoResumo = 0
async function carregarResumo() {
  if (!veCaixa.value) return // M-959: o /resumo é da Caixa (a API recusaria)
  const g = ++geracaoResumo
  try {
    const recebido = await api<Resumo>('/api/atendimento/resumo')
    if (g !== geracaoResumo) return
    resumo.value = recebido
    resumoErro.value = null
  } catch (e: any) {
    if (g !== geracaoResumo) return
    resumoErro.value = erroDaApi(e, 'Não consegui carregar o resumo do atendimento').texto
  }
}
// O número da aba Caixa (o do Duoke, 14/10/2026) saiu da aba na M-729 (10/12/2026, o dono:
// "excluir as informações dos 4 quadros em vermelho"): ele continua no menu Plataforma da Caixa.

// GET /api/atendimento/email/contagens?por_loja=true (27/10/2026): o ampliável de e-mails da barra
// de lojas da Caixa. Relido junto com o /resumo (o polling de 30 s, o "atualizar") e quando a
// conversa de e-mail muda.
// A última leitura COM os números por loja e as pastas da barra (a API manda a
// lista: a escolha do dono mora lá, GRUPOS_EMAIL_NA_BARRA_DE_LOJAS) e a janela.
const emailPorLoja = ref<EmailsDaLoja[] | null>(null)
// As plataformas que só têm loja pelos e-mails (a Netshoes, 30/10/2026): entram no
// menu Plataforma (AtendimentoFiltroPlataforma, `extras`).
const plataformasSoEmail = computed(() => [...new Set((emailPorLoja.value || []).filter((e) => !e.integration_id && e.plataforma).map((e) => e.plataforma as string))])
const emailGruposNaBarra = ref<GrupoDaBarra[]>([])
// As caixas SAC e Admin de cada site (27/10/2026: `sites_na_barra`, só para quem vê todas as equipes;
// desde 01/12/2026 também para quem tem Atendimento › Sites, só com SAC e Laudo).
const emailSitesNaBarra = ref<SiteDaBarra[]>([])
const emailDias = ref(30)
// O número da aba E-mail saiu na M-729 e as Filas na M-733 (10/12/2026): a contagem serve só às
// caixas da barra de lojas da Caixa (`?por_loja=true`).
// Sobe a cada tique do polling: os e-mails da loja e do site na Caixa se releem junto com o número.
const emailTique = ref(0)
// M-893 (14/12/2026): sobe a cada Atualizar da barra da Caixa — a conversa aberta e o painel dela se
// releem junto (AtendimentoConversa, `atualizarTique`).
const conversaTique = ref(0)
let geracaoContagensEmail = 0
async function carregarContagensEmail() {
  // Sem o /atendimento, sem as conversas de e-mail (a rota recusaria): não pergunta.
  if (!canSugerir.value) return
  // Só a barra de lojas da Caixa pergunta (M-733: a aba E-mail não tem mais contadores).
  if (!querPorLoja.value) return
  const g = ++geracaoContagensEmail
  try {
    const recebidas = await api<ContagensDeConversa>('/api/atendimento/email/contagens?por_loja=true')
    if (g !== geracaoContagensEmail) return
    // Os números por loja ficam até a próxima leitura com eles (voltar da aba
    // E-mail para a Caixa não apaga as setas enquanto a nova leitura chega).
    if (Array.isArray(recebidas?.por_loja)) {
      emailPorLoja.value = recebidas.por_loja
      emailGruposNaBarra.value = Array.isArray(recebidas.grupos_na_barra) ? recebidas.grupos_na_barra : []
      emailSitesNaBarra.value = Array.isArray(recebidas.sites_na_barra) ? recebidas.sites_na_barra : []
      emailDias.value = Number(recebidas.dias) || 30
    }
  } catch {
    // a barra fica com a leitura anterior
  }
}

// Faixa do topo: o que está desligado no servidor, dizendo o que isso
// significa na prática (não o nome da chave). Uma linha curta com o essencial
// de cada um (`curto`); a frase inteira fica no title e abre em "o que isso
// quer dizer?". Uma linha por aviso empurrava a Caixa para baixo da dobra em
// notebook — e em tela estreita cada frase quebrava em duas ou três.
const avisos = computed(() => {
  const f = resumo.value?.flags
  if (!f) return []
  const out: { chave: string; curto: string; texto: string; forte?: boolean }[] = []
  if (!f.leitura_ativa) out.push({ chave: 'leitura', curto: 'Leitura desligada: sem mensagens novas das contas', texto: 'Leitura desligada — o DaVinci não está buscando mensagens novas nas contas; a lista mostra só o que já tinha sido lido.' })
  if (!f.envio_ativo) out.push({ chave: 'envio', curto: 'Envio desligado: responda pelo Duoke', texto: 'Envio desligado — ninguém responde pelo DaVinci; continue respondendo pelo Duoke ou pela central da conta.' })
  if (!f.ia_ativa) out.push({ chave: 'ia', curto: 'IA desligada: sem sugestão de resposta', texto: 'IA desligada — sem sugestão de resposta; dá para ler e (se o envio estiver ligado) responder normalmente.' })
  // O Zap (WhatsApp, 19/10/2026): só com número de WhatsApp no /resumo.
  const zap = avisoZap(resumo.value)
  if (zap) out.push({ chave: 'zap', ...zap })
  // Com a exceção (ex.: Amazon real no teste local), a faixa diz onde CHEGA.
  const sim = avisoSimulador(f)
  if (sim) out.push({ chave: 'simulador', ...sim, forte: true })
  // M-729 (10/12/2026): o aviso "Envio automático ligado" saiu da tela (o dono: "excluir
  // informações … dentro do quadro vermelho"). O envio automático continua funcionando igual.
  return out
})
const avisosAbertos = ref(false)

// Lojas sem ler além do limite de cada leitura (o retrato do /resumo).
const semLer = computed(() => leiturasParadas(resumo.value))

// ─── lista ──────────────────────────────────────────────────────────────────
const FILTROS_KEY = 'davinci.atendimento.filtros'
// Abre em "Todas", como o All do Duoke (01/10/2026); "Falta responder" é a aba ao lado.
const filtros = ref<FiltrosLista>({ plataforma: '', integration_id: '', canal: '', filtro: filtroPadraoDa(aba.value), q: '', externo_ref: '', rede_social_id: '', plataforma_topo: '' })
// A CAIXA POR ORIGEM (M-860, 13/12/2026): com o /resumo novo (as contas do Cadastros › Contas,
// M-855), a coluna da esquerda da Caixa vira Contas | Redes sociais | Sites | WhatsApp, com o
// cabeçalho Plataforma | Conta | Equipe | Layout | Arquivadas e o Layout de cada pessoa (no
// navegador, com o id dela na chave). A Caixa Humano e o celular seguem com a barra de hoje.
const caixaPorOrigem = computed(() => aba.value === 'caixa' && temCaixaPorOrigem(resumo.value))
const { layout: caixaLayout, ordem: caixaOrdem, blocos: caixaBlocos } = useCaixaOrigens(auth.user?.id)
const itens = ref<ConversaResumo[]>([])
const proximo = ref<string | null>(null)
// A página aparece antes da rede: a primeira lista já começa com o estado
// de carregamento, sem mostrar um vazio entre o clique e o primeiro pedido.
const carregando = ref(naCaixa.value)
const carregandoMais = ref(false)
const listaErro = ref<string | null>(null)
const LIMITE = 50
// A pessoa já puxou páginas com "carregar mais" desde o último filtro? Aí a
// atualização automática não pode jogar essas páginas fora.
let temPaginasExtras = false
// Resposta que chega depois de o filtro ter mudado não pode sobrescrever a
// lista nova — cada consulta leva o número da geração em que saiu.
let geracao = 0
let atualizandoLista = false
// De qual caixa é a lista carregada (a Caixa ou a Caixa Humano): ao voltar
// para a mesma, só atualiza; para a outra, recarrega do zero.
let caixaDaLista: 'caixa' | 'humano' | null = null
let iniciou = false
let encerrou = false
onBeforeUnmount(() => { encerrou = true })

type Pagina = { itens: ConversaResumo[]; proximo: string | null }
// Mudança real do detalhe invalida listas iniciadas antes dela. A resposta
// é relida; a ordem dos callbacks não prova qual retrato tem a mensagem nova.
let versaoDasLinhas = 0
const linhasAtualizadas = new Map<string, { linha: ConversaResumo }>()

function params(antesDe?: string | null) {
  const p = new URLSearchParams()
  const f = filtros.value
  if (f.plataforma) p.set('plataforma', f.plataforma)
  if (f.integration_id) p.set('integration_id', f.integration_id)
  // Linhas da barra sem integração (02/10/2026): o site e a conta de rede.
  if (f.externo_ref) p.set('externo_ref', f.externo_ref)
  if (f.rede_social_id) p.set('rede_social_id', f.rede_social_id)
  if (f.canal) p.set('canal', f.canal)
  p.set('filtro', f.filtro || 'todas')
  if (f.q) p.set('q', f.q)
  // A Caixa Humano: só o que falta responder e a IA não pode (o servidor decide).
  if (emHumano.value) p.set('caixa', 'humano')
  if (antesDe) p.set('antes_de', antesDe)
  p.set('limite', String(LIMITE))
  return p.toString()
}

async function carregarLista(confirmando = false) {
  const g = ++geracao
  const inicio = versaoDasLinhas
  caixaDaLista = emHumano.value ? 'humano' : 'caixa'
  carregando.value = true
  listaErro.value = null
  try {
    const r = await api<Pagina>(`/api/atendimento/conversas?${params()}`)
    if (g !== geracao) return
    if (inicio !== versaoDasLinhas) {
      // Com uma lista visível basta uma conferência por atualização. Na
      // primeira abertura, continua carregando até obter um retrato estável,
      // em vez de mostrar "nenhuma conversa" no meio de duas mudanças rápidas.
      if (!confirmando || !itens.value.length) await carregarLista(true)
      return
    }
    itens.value = r.itens || []
    proximo.value = r.proximo || null
    temPaginasExtras = false
    polling.marcar()
  } catch (e: any) {
    if (g !== geracao) return
    listaErro.value = erroDaApi(e, 'Não consegui carregar as conversas').texto
  } finally {
    if (g === geracao) carregando.value = false
  }
}

// Atualização automática: relê só a 1ª página e costura com o que já foi
// carregado pelo "carregar mais" — quem rolou até a 3ª página não é jogado
// de volta para o topo a cada 30 s. O que ficou para trás da 1ª página nova
// segue como estava até a próxima troca de filtro.
async function atualizarLista(confirmando = false) {
  if (carregando.value || carregandoMais.value || atualizandoLista) return
  // A lista é da outra caixa (trocou de aba): quem recarrega é o watch da aba.
  if ((emHumano.value ? 'humano' : 'caixa') !== caixaDaLista) return
  const g = geracao
  const inicio = versaoDasLinhas
  let conferir = false
  atualizandoLista = true
  try {
    const r = await api<Pagina>(`/api/atendimento/conversas?${params()}`)
    if (g !== geracao) return
    if (inicio !== versaoDasLinhas) {
      conferir = !confirmando
      return
    }
    const novos = r.itens || []
    const ids = new Set(novos.map((c) => c.id))
    const ultimo = novos[novos.length - 1] ?? null
    const filtro = filtros.value.filtro || 'todas'
    const caixa = caixaDaLista
    // Sem `proximo` na 1ª página nova, ela já tem tudo: as páginas extras
    // viraram velhas e saem. O corte é na ORDEM DA ABA ("Falta responder"
    // vai pelo prazo, as outras pela mensagem mais recente; a Caixa Humano,
    // pelo turno, a mais recente em cima).
    const manter = temPaginasExtras && !!ultimo && podeCosturar(ultimo, filtro, caixa) && !!r.proximo
    const resto = manter && ultimo
      ? itens.value.filter((c) => !ids.has(c.id) && vemDepoisNaLista(c, ultimo, filtro, caixa))
      : []
    itens.value = [...novos, ...resto]
    if (!manter) {
      temPaginasExtras = false
      proximo.value = r.proximo || null
    }
    listaErro.value = null
  } catch {
    // Falha no automático não apaga a lista: o próximo tique tenta de novo.
  } finally {
    atualizandoLista = false
    if (conferir) await atualizarLista(true)
  }
}

async function carregarMais(confirmando = false) {
  if (!proximo.value || carregandoMais.value) return
  const g = geracao
  const inicio = versaoDasLinhas
  carregandoMais.value = true
  try {
    const r = await api<Pagina>(`/api/atendimento/conversas?${params(proximo.value)}`)
    if (g !== geracao) return
    if (inicio !== versaoDasLinhas) {
      if (!confirmando) {
        carregandoMais.value = false
        await carregarMais(true)
      }
      return
    }
    const ids = new Set(itens.value.map((c) => c.id))
    itens.value = [...itens.value, ...(r.itens || []).filter((c) => !ids.has(c.id))]
    proximo.value = r.proximo || null
    temPaginasExtras = true
  } catch (e: any) {
    listaErro.value = erroDaApi(e, 'Não consegui carregar mais conversas').texto
  } finally {
    carregandoMais.value = false
  }
}

// A conversa aberta mudou (enviou, fechou, atribuiu, a IA sugeriu): a linha
// dela na lista acompanha sem esperar o próximo tique. Se mudou o que os
// contadores contam (aguardando, o "Falta responder" igual ao Duoke — o
// `falta_responder` da linha —, "a conferir", as não lidas do número do
// Duoke — marcou como lida ao abrir —, o "visto no DaVinci" — fora do
// número, abriu a conversa, 15/10/2026 — ou o número da conversa — a
// bolinha da linha; o da loja acompanha), o resumo também é relido —
// senão o "A conferir (1)" ficava lá até 30 s depois de a pessoa marcar.
// 16/11/2026: na conversa do número abrir não zera mais; quem zera é a
// resposta ou o "Não precisa de resposta" (o PATCH da conversa, que chega
// aqui com o `numero_duoke` novo).
function aoMudarConversa(c: ConversaResumo) {
  // A conversa de e-mail que chegou à Caixa pelo id (um link antigo, o alerta,
  // o "abrir na aba E-mail" do painel do chat): ela mora na aba E-mail
  // (13/10/2026). Veio de um link de dentro do chat: o chat continua aberto
  // na Caixa e a barra da conversa de e-mail oferece "voltar ao chat".
  if (c.email && c.id === selecionada.value) {
    const origem = linkDoChat && linkDoChat.para === c.id ? { id: linkDoChat.de, aba: linkDoChat.aba } : null
    linkDoChat = null
    selecionada.value = origem ? origem.id : null
    abrirConversaDoEmail(c.id, origem)
    return
  }
  const i = itens.value.findIndex((x) => x.id === c.id)
  const linha = i >= 0 ? itens.value[i] : null
  const ultimoDetalhe = linhasAtualizadas.get(c.id)?.linha
  // Só a projeção compartilhada com a lista. O detalhe também contém dados
  // de pedido/anúncio que não tornam uma lista idêntica obsoleta.
  const comparar = (x: ConversaResumo) => JSON.stringify([
    x.id, x.plataforma, x.canal, x.conta, x.integration_id, x.comprador_nome,
    x.pedido_marketplace, x.anuncio_titulo, x.ultima_mensagem_em, x.ultima_mensagem_resumo,
    x.ultima_autor, x.ultima_mensagem_tipo, x.turno_em, x.aguardando_resposta,
    x.prazo_resposta_em, x.situacao, x.nao_lidas, x.visto_em, x.notificacoes_migracao_id,
    x.notificacoes_visto_em, x.numero_duoke, x.falta_responder, x.pendentes,
    x.tem_rascunho, x.atribuido_a, x.atribuido_a_nome, x.ia_pausada,
    x.sem_resposta_necessaria, x.eh_pergunta, x.afiliado, x.somente_leitura,
    x.envio_a_conferir, x.comprador_avatar, x.etiqueta, x.etiqueta_desde,
    x.etiquetas_secundarias, x.etiqueta_manual, x.avaliacao_estrelas, x.humano,
  ])
  const antes = ultimoDetalhe ?? linha
  const mudou = !ultimoDetalhe || comparar(ultimoDetalhe) !== comparar(c)
  if (!mudou) return
  const divergente = !!antes && comparar(antes) !== comparar(c)
  linhasAtualizadas.set(c.id, { linha: c })
  if (divergente) {
    versaoDasLinhas++
    // O detalhe pode ter começado antes da lista: não mescla nem remove uma
    // linha com base na chegada do callback. A consulta confere o estado atual.
    if (naCaixa.value && !carregando.value && !carregandoMais.value && !atualizandoLista) void atualizarLista()
  }
  // A etiqueta também (troca à mão): as contagens do menu Filtrar acompanham.
  // E a Caixa Humano (o número da aba e da barra).
  if (antes && (antes.aguardando_resposta !== c.aguardando_resposta || !!antes.envio_a_conferir !== !!c.envio_a_conferir
    || (c.falta_responder !== undefined && !!antes.falta_responder !== !!c.falta_responder)
    || (c.nao_lidas !== undefined && (Number(antes.nao_lidas) || 0) !== (Number(c.nao_lidas) || 0))
    || (c.visto_em !== undefined && (antes.visto_em ?? null) !== (c.visto_em ?? null))
    || (c.numero_duoke !== undefined && (antes.numero_duoke ?? null) !== (c.numero_duoke ?? null))
    || (c.etiqueta !== undefined && (antes.etiqueta ?? null) !== (c.etiqueta ?? null))
    || (c.humano !== undefined && !!antes.humano !== !!c.humano))) {
    void carregarResumo()
  }
}

// ─── respostas prontas (para o menu da conversa) ────────────────────────────
const MOSTRA_RESPOSTAS_PRONTAS = false
const modelos = ref<Modelo[]>([])
let modelosCarregados = false
let pedidoModelos: Promise<void> | null = null
function carregarModelos(forcar = false): Promise<void> {
  // As respostas prontas saíram da tela (13/11/2026): a lista não é mais carregada — sem ela, o
  // botão e o "/" da conversa não aparecem.
  if (!MOSTRA_RESPOSTAS_PRONTAS) return Promise.resolve()
  if (pedidoModelos) return pedidoModelos
  if (modelosCarregados && !forcar) return Promise.resolve()
  pedidoModelos = (async () => {
    try {
      modelos.value = comoLista<Modelo>(await api<unknown>('/api/atendimento/modelos'), 'modelos')
      modelosCarregados = true
    } catch {
      // A conversa continua utilizável; outro clique ou atualização tenta de novo.
    } finally {
      pedidoModelos = null
    }
  })()
  return pedidoModelos
}
watch([selecionada, emailConversa], ([chat, email]) => {
  if (iniciou && (chat || email)) void carregarModelos()
})

// ─── nomes dos assuntos da IA ───────────────────────────────────────────────
// A sugestão diz o assunto pelo código ("prazo_envio"); o nome vem do manual
// (GET /categorias), que pode ter assunto novo que a lista fixa da tela não
// conhece. Só no navegador e sem aviso: falhou, fica o nome fixo.
onMounted(async () => {
  if (!veCaixa.value) return
  try {
    registrarCategorias(categoriasDe(await api<unknown>('/api/atendimento/categorias')))
  } catch {
    // API antiga (sem /categorias) ou fora do ar: os nomes fixos bastam
  }
})

// ─── atualização automática ─────────────────────────────────────────────────
// Registrada antes do primeiro await (os ganchos de ciclo de vida precisam do
// componente ainda montando).
const polling = usePollingVisivel(async () => {
  // O número da aba E-mail, em qualquer aba (a aba E-mail se atualiza sozinha).
  void carregarContagensEmail()
  // E as Filas da aba E-mail, se estiverem na tela (o mesmo tique).
  emailTique.value++
  if (!naCaixa.value) return
  await Promise.all([atualizarLista(), carregarResumo()])
}, 30_000)

// Barra de lojas: recolhida (só ícone e número, como no print do Duoke) ou
// com o nome. Lembrado neste navegador; sem escolha salva, começa recolhida
// em tela menor que 1536 px (senão a conversa fica espremida).
const LOJAS_KEY = 'davinci.atendimento.lojasRecolhidas'
const lojasRecolhidas = ref(false)
// Só a escolha da PESSOA fica salva — o padrão pela largura, não.
let lojasEscolhidaPelaPessoa = false
watch(lojasRecolhidas, (v) => {
  if (!lojasEscolhidaPelaPessoa) return
  try {
    localStorage.setItem(LOJAS_KEY, v ? '1' : '0')
  } catch {
    // sem localStorage — só não lembra
  }
})

// Filtros lembrados neste navegador (conveniência de quem usa a tela o dia
// todo). Lido só no cliente e sempre com try: aba anônima/bloqueio de
// armazenamento não pode quebrar a página.
onMounted(async () => {
  try {
    const salvo = localStorage.getItem(LOJAS_KEY)
    lojasRecolhidas.value = salvo === null ? window.innerWidth < 1536 : salvo === '1'
  } catch {
    lojasRecolhidas.value = window.innerWidth < 1536
  }
  // Depois do valor inicial: daqui em diante, mudança é clique da pessoa.
  void nextTick(() => { lojasEscolhidaPelaPessoa = true })
  try {
    const raw = localStorage.getItem(FILTROS_KEY)
    if (raw) {
      const salvo = JSON.parse(raw)
      if (salvo && typeof salvo === 'object') {
        const f = { ...filtros.value }
        // A aba (`filtro`) não volta: abre sempre em "Todas", como o Duoke
        // (01/10/2026). Loja e plataforma escolhidas, sim.
        for (const k of ['plataforma', 'integration_id', 'canal', 'externo_ref', 'rede_social_id'] as const) {
          if (typeof salvo[k] === 'string') f[k] = salvo[k]
        }
        // A plataforma do menu do topo (o corte da barra de lojas). O filtro
        // salvo ANTES do corte (sem a chave) mostrava a plataforma no botão do
        // topo: ela vale como a escolha do topo — senão o botão dizia
        // "Shopee" e a barra vinha inteira (o print do Eduardo, 09/10/2026).
        if (typeof salvo.plataforma_topo === 'string') f.plataforma_topo = salvo.plataforma_topo
        else if (typeof salvo.plataforma === 'string') f.plataforma_topo = topoDoValor(salvo.plataforma)
        if (JSON.stringify(f) !== JSON.stringify(filtros.value)) filtros.value = f
      }
    }
  } catch {
    // sem localStorage — começa no padrão
  }
  // O watch dos filtros salvos precisa terminar ANTES da primeira busca.
  // Sem isso, a abertura pedia uma lista sem filtro e em seguida outra da loja.
  await nextTick()
  if (encerrou) return
  iniciou = true
  void atualizarTudo()
})
watch(filtros, (f) => {
  if (!iniciou) return
  try {
    const { q: _q, ...resto } = f
    localStorage.setItem(FILTROS_KEY, JSON.stringify(resto))
  } catch {
    // sem localStorage — só não lembra
  }
  if (naCaixa.value) void carregarLista()
}, { deep: true })

// Entrou na Caixa ou na Caixa Humano: a mesma caixa de antes só atualiza; a
// outra recarrega do zero (sem mostrar a lista da outra enquanto chega), no
// filtro da aba — plataforma, loja e busca continuam.
watch(aba, (a) => {
  if (!iniciou) return
  if (a !== 'caixa' && a !== 'humano') return
  void carregarResumo()
  if (a === caixaDaLista) {
    void atualizarLista()
    return
  }
  itens.value = []
  proximo.value = null
  const padrao = filtroPadraoDa(a)
  // Mudou o filtro: o watch dos filtros recarrega; senão, recarrega aqui.
  if (filtros.value.filtro !== padrao) filtros.value = { ...filtros.value, filtro: padrao }
  else void carregarLista()
})

async function atualizarTudo() {
  const pedidos: Promise<unknown>[] = [carregarResumo(), carregarContagensEmail()]
  if (naCaixa.value) pedidos.push(carregarLista())
  if (selecionada.value || emailConversa.value || aba.value === 'modelos') pedidos.push(carregarModelos(true))
  await Promise.all(pedidos)
}
// O Atualizar da barra da Caixa (M-893): a lista, os números e a conversa aberta. Separado do
// `atualizarTudo`, que a abertura da página chama — senão a conversa era lida duas vezes.
function atualizarDaBarra() {
  conversaTique.value++
  return atualizarTudo()
}

function selecionar(id: string) {
  // Um chat escolhido na lista fecha a conversa de e-mail aberta por cima dela.
  if (emailNaCaixa.value && !emailsDaLoja.value) fecharEmailNaCaixa()
  selecionada.value = id
}
// Um link de dentro do chat aberto (a linha do tempo, o "abrir na aba E-mail"
// do painel): abre a conversa na Caixa lembrando de qual chat saiu — se ela
// for de e-mail, vai para a aba E-mail (`aoMudarConversa`) sem perder o chat.
function abrirDoChat(id: string) {
  const de = selecionada.value
  linkDoChat = de && de !== id ? { de, aba: aba.value, para: id } : null
  selecionar(id)
}
function abrirAba(a: string) {
  if (a === 'lojas') return void navigateTo(CONTAS_DO_ATENDIMENTO)
  if (abasVisiveis.value.some((x) => x.value === a)) aba.value = a as Aba
}
// O registro das Automáticas abre a conversa na Caixa.
function abrirConversaNaCaixa(id: string) {
  aba.value = 'caixa'
  selecionar(id)
}
// A conversa de E-MAIL (das Filas, das Caixas, de um chamado agrupado): na aba
// E-mail, nunca na Caixa do chat (13/10/2026).
// `origem` = o chat de onde veio (o "voltar ao chat" da barra); das Filas e das
// Caixas, nenhum.
function abrirConversaDoEmail(id: string, origem: Origem | null = null) {
  // Quem não vê a aba E-mail (27/10/2026): a conversa de e-mail abre na CAIXA,
  // na coluna da conversa, com a barra do e-mail.
  if (!veAbaEmail.value) {
    abrirEmailAvulsoNaCaixa(id, origem)
    return
  }
  aba.value = 'mail'
  if (emailConversa.value !== id) emailConversaLinha.value = null
  emailConversa.value = id
  chatDeOrigem.value = origem
}
function fecharConversaDoEmail() {
  emailConversa.value = null
  emailConversaLinha.value = null
  chatDeOrigem.value = null
  // Voltou aos e-mails: o número pode ter mudado (respondeu, fechou).
  void carregarContagensEmail()
}
// "voltar ao chat" (a barra): a Caixa (ou a Caixa Humano) de onde saiu, com o chat aberto.
function voltarAoChat() {
  const origem = chatDeOrigem.value
  fecharConversaDoEmail()
  if (!origem) return
  aba.value = origem.aba
  selecionar(origem.id)
}
// A conversa aberta na aba E-mail mandou a linha dela: a de CHAT (um link de
// dentro da conversa apontou o chat do comprador) vai para a Caixa.
function aoMudarConversaDoEmail(c: ConversaResumo) {
  if (c.id !== emailConversa.value) return
  if (c.email === null) {
    fecharConversaDoEmail()
    abrirConversaNaCaixa(c.id)
    return
  }
  const antes = emailConversaLinha.value
  emailConversaLinha.value = c
  // A abertura marca visto; leitura, nova chegada e mudanças no atendimento
  // atualizam o aviso sem esperar o próximo polling.
  if (!antes || !!antes.aguardando_resposta !== !!c.aguardando_resposta || antes.situacao !== c.situacao
    || antes.visto_em !== c.visto_em || antes.email_lido !== c.email_lido || antes.email_visto_ate !== c.email_visto_ate) void carregarContagensEmail()
}
// Vinculou ao pedido: as mensagens podem ter ido para a conversa de e-mail do
// pedido (outra); na mesma, relê do zero.
function aoVincularConversaDoEmail(id: string) {
  if (id && id !== emailConversa.value) abrirConversaDoEmail(id, chatDeOrigem.value)
  else emailConversaVersao.value++
}

// A Caixa ocupa a altura da janela para as colunas rolarem cada uma por si,
// como num app de mensagens. A altura sai do topo REAL da Caixa (medido), não
// de uma conta fixa: o cabeçalho, os avisos e as abas mudam de altura com a
// largura (em 800 px os avisos quebravam e a Caixa passava da janela).
// - Cabe com folga até o fim da janela: vai até o fim, sem rolar a página.
// - Não cabe (notebook de 720 px): a Caixa fica com a janela inteira abaixo
//   da barra do topo, e ao abrir uma conversa a página rola até ela — com a
//   conta fixa sobravam ~230 px para a conversa, e o painel da IA ficava
//   abaixo da dobra.
// Topbar (AppTopbar, h-14, grudada no topo) + um respiro.
const TOPO_FIXO = 56 + 8
// Abaixo disto a conversa com o painel da IA não se lê: melhor rolar a página.
const ALTURA_CONFORTO = 600
const ALTURA_MIN = 420
const topoEl = ref<HTMLElement | null>(null)
const caixaEl = ref<HTMLElement | null>(null)
const { height: alturaJanela, width: larguraJanela } = useWindowSize()
const topoCaixa = ref(0)
// O respiro de baixo é o padding do <main> do layout.
const folgaBaixo = ref(24)
function medirCaixa() {
  const el = caixaEl.value
  // Escondida (v-show em outra aba) mede zero.
  if (!el || !naCaixa.value) return
  topoCaixa.value = el.getBoundingClientRect().top + window.scrollY
  const main = el.closest('main')
  const pb = main ? Number.parseFloat(getComputedStyle(main).paddingBottom) : Number.NaN
  folgaBaixo.value = Number.isFinite(pb) ? pb : 24
}
// O que fica acima da Caixa muda de altura (avisos, erro, largura): mede de novo.
useResizeObserver(topoEl, medirCaixa)
watch(alturaJanela, () => medirCaixa())
watch(aba, (a) => {
  if (a === 'caixa' || a === 'humano') void nextTick(medirCaixa)
})
onMounted(() => { void nextTick(medirCaixa) })
const alturaCaixa = computed(() => {
  const janela = alturaJanela.value
  // No servidor e antes da primeira medida: a conta aproximada de antes.
  if (!janela || !topoCaixa.value) return 'calc(100dvh - 15rem)'
  const cabe = janela - topoCaixa.value - folgaBaixo.value
  if (cabe >= ALTURA_CONFORTO) return `${Math.floor(cabe)}px`
  return `${Math.max(Math.floor(janela - TOPO_FIXO - folgaBaixo.value), ALTURA_MIN)}px`
})
// Abriu uma conversa e a Caixa não está inteira na tela: rola a página até
// ela ficar logo abaixo da barra do topo (uma vez — depois ela já cabe).
function mostrarCaixaInteira() {
  const el = caixaEl.value
  if (!el || !naCaixa.value) return
  const r = el.getBoundingClientRect()
  if (r.top >= TOPO_FIXO - 8 && r.bottom <= window.innerHeight) return
  let suave = true
  try {
    suave = !window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch {
    // sem matchMedia — rola suave
  }
  window.scrollTo({ top: Math.max(0, r.top + window.scrollY - TOPO_FIXO), behavior: suave ? 'smooth' : 'auto' })
}
watch(selecionada, (id) => {
  if (id && import.meta.client) void nextTick(mostrarCaixaInteira)
})

// ─── os E-MAILS de cada loja na Caixa (27/10/2026) ──────────────────────────
// O Eduardo, 27/10: "vamos mudar um pouco a disposição da caixa de
// atendimento: botar um AMPLIÁVEL que vai abrir os e-mails embaixo de cada
// loja … então poderá ampliar e visualizar os e-mails ali pelo atendimento
// mesmo de cada loja". No mesmo dia: embaixo de cada loja as PASTAS do Tuta
// que ele unificou — Problemas, Envios, Devolução e Informativo (a constante
// GRUPOS_EMAIL_NA_BARRA_DE_LOJAS da API, que chega em `grupos_na_barra`) —,
// cada uma abre e fecha sozinha, e a aba E-mail só para admin — quem não é
// admin vê e-mail SÓ por aqui. Na barra de lojas da CAIXA (a Caixa Humano é só
// o que a IA não pode responder: lá não), TODA loja tem a seta; embaixo, as
// caixas com os números (GET …/email/contagens?por_loja=true, a mesma leitura
// do número da aba E-mail; a lista curta de cada caixa só carrega aberta). O
// "ver todos" (ou um e-mail da caixa) troca a lista do meio pelos e-mails da
// loja naquela pasta (AtendimentoLojaEmails) e a conversa de e-mail abre na
// coluna da conversa, com a barra do e-mail (voltar, vincular ao pedido) —
// como na aba E-mail. O CHAT não muda: a lista dele fica guardada
// (volta em "conversas", num clique de loja na barra ou no menu Plataforma)
// e o e-mail continua fora dos números e da lista da Caixa (`separa_email`).
// No celular e no tablet (sem a barra de lojas) o botão "E-mails das lojas"
// em cima da lista abre as mesmas lojas e tipos.
const emailsDaLoja = ref<EscolhaEmail | null>(null)
// O e-mail (sem conversa: o informativo, o do código) aberto na ÁREA PRINCIPAL
// (27/10/2026, o Eduardo: "o e-mail tem que abrir ali na box principal, não ali
// na esquerda; se clicar ali amplia pra cá"): a linha da lista do meio fica
// acesa e o e-mail inteiro abre na coluna da conversa
// (AtendimentoEmailDaLojaAberto). Outra loja ou pasta, ou uma conversa, fecha.
const emailDaCaixaAberto = ref<string | null>(null)
// A linha clicada: o assunto, a data e a pasta já na tela enquanto o e-mail carrega.
const emailDaCaixaLinha = ref<EmailDaCaixa | null>(null)
const emailNaCaixa = ref<string | null>(null)
const emailNaCaixaLinha = ref<ConversaResumo | null>(null)
const emailNaCaixaVersao = ref(0)
// Sobe quando a conversa aberta muda o que a lista mostra (respondeu, fechou, vinculou).
const emailNaCaixaSinal = ref(0)
// O chat de onde a conversa de e-mail SEM a lista da loja foi aberta (quem não
// é admin: o link de dentro do chat, o alerta com `?conversa=`): o "voltar ao chat".
const emailNaCaixaOrigem = ref<Origem | null>(null)
// O painel "E-mails das lojas" do celular e do tablet (abaixo do `lg`).
const emailsNoCelular = ref(false)
// O `lg` do Tailwind: daqui para cima a barra de lojas aparece (`hidden lg:flex`).
const LARGURA_DA_BARRA = 1024
const barraDeLojasNaTela = computed(() => (Number(larguraJanela.value) || 0) >= LARGURA_DA_BARRA)
// Os números por loja só quando há onde mostrar: na Caixa, com a barra à
// mostra e aberta (recolhida não tem seta), os e-mails de uma loja na tela ou
// o painel do celular — o resto do tempo, a leitura de sempre (mais leve).
const querPorLoja = computed(() => aba.value === 'caixa' && canSugerir.value
  && ((barraDeLojasNaTela.value && !lojasRecolhidas.value) || !!emailsDaLoja.value || (emailsNoCelular.value && !barraDeLojasNaTela.value)))
watch(querPorLoja, (v) => {
  if (v && iniciou) void carregarContagensEmail()
})
const contagemDaLoja = computed<EmailsDaLoja | null>(() => {
  const e = emailsDaLoja.value
  if (!e) return null
  if (e.site) {
    const s = emailSitesNaBarra.value.find((x) => x.site === e.site)
    return s ? emailsDoSite(s) : null
  }
  return (emailPorLoja.value || []).find((x) => (e.integration_id ? x.integration_id === e.integration_id : !x.integration_id && x.store_info_id === e.store_info_id)) || null
})
// Os chips da lista do meio: as caixas do site (SAC · Admin) ou as pastas das lojas.
const gruposDaEscolha = computed<GrupoDaBarra[]>(() => {
  const e = emailsDaLoja.value
  if (e?.site) return gruposDoSite(emailSitesNaBarra.value.find((x) => x.site === e.site))
  return emailGruposNaBarra.value
})
// Há e-mail na tela da Caixa (a lista da loja ou uma conversa de e-mail): a
// conversa do chat fica escondida e PARADA.
const emailNaTela = computed(() => !!emailsDaLoja.value || !!emailNaCaixa.value)
// A conversa (ou o e-mail da loja) na coluna da conversa (no celular a lista some quando há uma).
const abertaNaCaixa = computed(() => emailNaCaixa.value || (emailsDaLoja.value ? emailDaCaixaAberto.value : selecionada.value))
function fecharEmailNaCaixa() {
  emailNaCaixa.value = null
  emailNaCaixaLinha.value = null
  emailNaCaixaOrigem.value = null
}
// "fechar o e-mail" (a área principal): volta ao "Escolha um e-mail na lista"; a lista fica.
function fecharEmailDaLoja() {
  emailDaCaixaAberto.value = null
  emailDaCaixaLinha.value = null
}
function fecharEmailsDaLoja() {
  fecharEmailNaCaixa()
  fecharEmailDaLoja()
  emailsDaLoja.value = null
}
function abrirEmailsDaLoja(e: EscolhaEmail) {
  const outra = emailsDaLoja.value?.chave !== e.chave || emailsDaLoja.value?.grupo !== e.grupo
  if (outra || emailNaCaixaOrigem.value) fecharEmailNaCaixa()
  if (outra) fecharEmailDaLoja()
  emailsDaLoja.value = e
  emailsNoCelular.value = false
}
// Um e-mail da lista da loja (ou da lista curta da barra): o sem conversa abre
// na área principal; o de uma conversa, a conversa (na mesma coluna).
function abrirEmailDaLoja(email: EmailDaCaixa) {
  if (email.conversa_id) {
    selecionarEmailNaCaixa(email.conversa_id)
    return
  }
  fecharEmailNaCaixa()
  emailDaCaixaAberto.value = email.id
  emailDaCaixaLinha.value = email
}
function trocarGrupoDaLoja(g: string) {
  if (emailsDaLoja.value && emailsDaLoja.value.grupo !== g) abrirEmailsDaLoja({ ...emailsDaLoja.value, grupo: g })
}
// Um e-mail da lista curta de uma caixa: a lista da loja naquela pasta (a
// linha acesa) e o e-mail na área principal — ou a conversa dele.
function abrirEmailDaBarra(e: EscolhaEmail, email: EmailDaCaixa) {
  abrirEmailsDaLoja(e)
  baixarBolinhaDoSite(e, email)
  abrirEmailDaLoja(email)
}
// A bolinha da caixa do SITE é a conversa NÃO LIDA (27/10/2026, o Eduardo: "e-mail
// novo que chega vira bolinha vermelha, e ao clicar some"): abrir o e-mail da
// conversa apaga a dele na hora; a conversa aberta grava o visto (POST /visto ou
// /lida, AtendimentoConversa) e os números são relidos (`aoMudarEmailNaCaixa`).
function baixarBolinhaDoSite(e: EscolhaEmail | null | undefined, email: EmailDaCaixa | null | undefined) {
  if (!e?.site || !email?.conversa_id || !email.nao_lida) return
  email.nao_lida = false
  emailSitesNaBarra.value = sitesSemANaoLida(emailSitesNaBarra.value, e.site, e.grupo)
}
function selecionarEmailNaCaixa(id: string, email?: EmailDaCaixa) {
  if (email) baixarBolinhaDoSite(emailsDaLoja.value, email)
  fecharEmailDaLoja()
  if (emailNaCaixa.value !== id) emailNaCaixaLinha.value = null
  emailNaCaixa.value = id
}
// A conversa de e-mail SEM a lista da loja (quem não vê a aba E-mail — só
// admin; 27/10/2026, de novo desde 30/10/2026): o link de dentro do chat ou o `?conversa=` do
// alerta abrem a conversa de e-mail aqui na Caixa, com a barra do e-mail e o
// "voltar ao chat" de onde saiu. A lista do chat continua.
function abrirEmailAvulsoNaCaixa(id: string, origem: Origem | null = null) {
  aba.value = 'caixa'
  if (emailNaCaixa.value !== id) emailNaCaixaLinha.value = null
  emailNaCaixa.value = id
  emailNaCaixaOrigem.value = origem
}
// "voltar ao chat" (a barra): o chat de onde a conversa de e-mail saiu.
function voltarAoChatDaCaixa() {
  const origem = emailNaCaixaOrigem.value
  fecharEmailNaCaixa()
  if (!origem) return
  aba.value = origem.aba
  selecionar(origem.id)
}
// A conversa aberta mandou a linha dela: a de CHAT (um link de dentro do
// e-mail apontou o chat do comprador) vai para a lista do chat, aberta.
function aoMudarEmailNaCaixa(c: ConversaResumo) {
  if (c.id !== emailNaCaixa.value) return
  if (c.email === null) {
    fecharEmailsDaLoja()
    selecionar(c.id)
    return
  }
  const antes = emailNaCaixaLinha.value
  emailNaCaixaLinha.value = c
  // O visto gravado (abriu a conversa) também: a bolinha da caixa do site é a não lida.
  if (antes && (!!antes.aguardando_resposta !== !!c.aguardando_resposta || antes.situacao !== c.situacao
    || (antes.visto_em ?? null) !== (c.visto_em ?? null))) {
    emailNaCaixaSinal.value++
    void carregarContagensEmail()
  }
}
// Vinculou ao pedido: as mensagens podem ter ido para a conversa de e-mail do pedido.
function aoVincularEmailNaCaixa(id: string) {
  if (id && id !== emailNaCaixa.value) selecionarEmailNaCaixa(id)
  else emailNaCaixaVersao.value++
  emailNaCaixaSinal.value++
}
// Saiu da Caixa: os e-mails da loja fecham (voltou: o `querPorLoja` relê os números).
watch(aba, (a) => {
  if (a !== 'caixa') {
    fecharEmailsDaLoja()
    emailsNoCelular.value = false
  }
})
// Um filtro de LOJA do chat (uma loja ou "Todas" na barra, o menu Plataforma):
// a lista do chat de volta. A aba da lista (Todas, Falta responder…) não fecha.
watch(
  () => {
    const f = filtros.value
    return [f.plataforma, f.integration_id, f.externo_ref, f.rede_social_id, f.canal, f.plataforma_topo].join('|')
  },
  () => {
    if (emailNaTela.value) fecharEmailsDaLoja()
  },
)
// A tela cresceu até a barra de lojas aparecer: o painel do celular fecha.
watch(barraDeLojasNaTela, (v) => {
  if (v) emailsNoCelular.value = false
})
// Deixou de ver a aba E-mail (o /me mudou): a aba some — volta para a Caixa.
watch(veAbaEmail, (v) => {
  if (!v && aba.value === 'mail') aba.value = 'caixa'
})
// M-823: o mesmo com a aba Gerente (só o administrador).
watch(veAbaGerente, (v) => {
  if (!v && aba.value === 'gerente') aba.value = 'caixa'
})
watch(emailNaCaixa, (id) => {
  if (iniciou && id) void carregarModelos()
})
// As lojas com a seta aberta e as CAIXAS abertas embaixo delas (`loja|pasta`),
// lembradas POR PESSOA neste navegador (a chave leva o id de quem entrou).
// Lido só no cliente e sempre com try.
const EMAILS_ABERTOS_KEY = 'davinci.atendimento.lojasEmailsAbertos'
const GRUPOS_ABERTOS_KEY = 'davinci.atendimento.gruposEmailsAbertos'
const lojasEmailsAbertos = ref<string[]>([])
const gruposEmailsAbertos = ref<string[]>([])
let emailsAbertosLidos = false
function chaveDosEmailsAbertos() {
  return `${EMAILS_ABERTOS_KEY}:${auth.user?.id || 'anonimo'}`
}
function chaveDosGruposAbertos() {
  return `${GRUPOS_ABERTOS_KEY}:${auth.user?.id || 'anonimo'}`
}
function lerAbertos(chave: string): string[] {
  try {
    const salvo = JSON.parse(localStorage.getItem(chave) || '[]')
    if (Array.isArray(salvo)) return [...new Set(salvo.filter((x: unknown): x is string => typeof x === 'string' && !!x))].slice(0, 300)
  } catch {
    // sem localStorage (ou valor estragado) — começa tudo fechado
  }
  return []
}
function gravarAbertos(chave: string, v: string[]) {
  if (!emailsAbertosLidos) return
  try {
    localStorage.setItem(chave, JSON.stringify(v.slice(0, 300)))
  } catch {
    // sem localStorage — só não lembra
  }
}
onMounted(() => {
  lojasEmailsAbertos.value = lerAbertos(chaveDosEmailsAbertos())
  gruposEmailsAbertos.value = lerAbertos(chaveDosGruposAbertos())
  // Depois do valor inicial: daqui em diante, mudança é clique da pessoa.
  void nextTick(() => { emailsAbertosLidos = true })
})
watch(lojasEmailsAbertos, (v) => gravarAbertos(chaveDosEmailsAbertos(), v))
watch(gruposEmailsAbertos, (v) => gravarAbertos(chaveDosGruposAbertos(), v))

// ─── tela cheia: SAIU (M-729, 10/12/2026) ─────────────────────────────────────
// O dono: "excluir … opção tela cheia". Saíram o botão, o atalho Ctrl+Shift+F e a barra de
// ícones da esquerda (que repetia os contadores das abas). A escolha que ficou guardada no
// navegador (`davinci.atendimento.telaCheia`) não é mais lida; o layout fica sempre o de sempre.

// ─── o botão Plataforma filtra as conversas (M-879, 14/12/2026) ─────────────
// O botão (e o Filtrar do bloco Contas, o mesmo) filtra também as CONVERSAS: `plataformaDeTodas` é o
// que o "Todas" da coluna mostra ('' = sem filtro). Quem aplica é a coluna (AtendimentoCaixaOrigens);
// aqui, o que ela não vê, porque não está na tela:
//  - no celular (o menu PLATAFORMA) e na Caixa Humano ele não vale: "Todas" volta a ser todas;
//  - voltou a aparecer sem nada escolhido (voltou da Caixa Humano): vale, antes da primeira lista.
const plataformaDeTodas = computed(() => filtroDasConversas((resumo.value as ResumoPorOrigem | null)?.contas || [], caixaLayout.value, plataformasDoCadastro().map((p) => p.codigo)))
const foraDaColuna = computed(() => emHumano.value || (aba.value === 'caixa' && !barraDeLojasNaTela.value))
const colunaNaTela = computed(() => caixaPorOrigem.value && barraDeLojasNaTela.value)
watch([foraDaColuna, colunaNaTela, plataformaDeTodas], ([fora, coluna, todas], [, colunaAntes]) => {
  const f = filtros.value
  if (!todas) return
  if (fora && ehTodas(f, todas)) filtros.value = filtrosDeTodas(f, '')
  else if (coluna && !colunaAntes && ehTodas(f, '') && !f.plataforma_topo) filtros.value = filtrosDeTodas(f, todas)
})
</script>

<template>
  <div>
    <div class="space-y-3">
    <!-- tudo acima da Caixa: medido para a Caixa ir até o fim da janela -->
    <div ref="topoEl" class="space-y-3">
    <!-- M-729 (10/12/2026): só o título, sem o subtítulo e a Tela cheia; o atualizar foi para a barra da Caixa (M-893) -->
    <PageHeader title="Atendimento" />

    <!-- quem só lê (fase de observação): um aviso discreto, uma linha -->
    <div
      v-if="soLeitura"
      v-show="aba !== 'mail'"
      class="flex items-center gap-1.5 rounded-md border border-sky-300/60 bg-sky-50 px-3 py-1 text-xs text-sky-900 dark:border-sky-800/60 dark:bg-sky-900/20 dark:text-sky-200"
      data-aviso-so-leitura
    >
      <Eye class="size-3.5 shrink-0" aria-hidden="true" />
      <span>{{ AVISO_SO_LEITURA }}</span>
    </div>

    <!-- o que está desligado no servidor: uma linha curta; a frase inteira no title e em "o que isso quer dizer?" -->
    <div
      v-if="avisos.length"
      v-show="aba !== 'mail'"
      class="rounded-md border px-3 py-1.5 text-xs"
      :class="avisos.some((a) => a.forte) ? 'border-red-500/40 bg-red-500/10' : 'border-amber-500/40 bg-amber-500/10'"
    >
      <div class="flex items-start gap-2">
        <TriangleAlert class="mt-px size-4 shrink-0 text-amber-600 dark:text-amber-400" />
        <div class="flex min-w-0 flex-1 flex-wrap items-center gap-x-1.5 gap-y-0.5">
          <template v-for="(a, i) in avisos" :key="a.chave">
            <span v-if="i" class="text-muted-foreground" aria-hidden="true">·</span>
            <span :title="a.texto" :class="a.forte ? 'font-semibold text-red-700 dark:text-red-300' : 'text-amber-900 dark:text-amber-200'">{{ a.curto }}</span>
          </template>
          <button
            type="button"
            class="ml-auto shrink-0 text-muted-foreground underline hover:text-foreground"
            :aria-expanded="avisosAbertos"
            @click="avisosAbertos = !avisosAbertos"
          >{{ avisosAbertos ? 'esconder' : 'o que isso quer dizer?' }}</button>
        </div>
      </div>
      <ul v-if="avisosAbertos" class="mt-1 space-y-0.5 pl-6">
        <li v-for="a in avisos" :key="a.chave" :class="a.forte ? 'font-semibold text-red-700 dark:text-red-300' : 'text-amber-900 dark:text-amber-200'">{{ a.texto }}</li>
      </ul>
    </div>
    <div v-if="resumoErro && !resumo" v-show="aba !== 'mail'" class="rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-600 dark:text-red-400">
      {{ resumoErro }}
    </div>

    <!-- M-729 (10/12/2026): as abas no padrão da Vendas (.abas-padrao/.aba-padrao/.aba-ativa, do
         globals.css), só o nome — sem símbolo e sem contador -->
    <div class="abas-padrao" role="tablist" aria-label="Abas do atendimento" data-abas-atendimento>
      <button
        v-for="a in abasVisiveis"
        :key="a.value"
        type="button"
        role="tab"
        class="aba-padrao"
        :class="aba === a.value ? 'aba-ativa' : ''"
        :aria-selected="aba === a.value"
        :data-aba="a.value"
        @click="aba = a.value"
      >
        {{ a.label }}
      </button>
    </div>

    <!-- M-962: as contas são as das Equipes da pessoa — quem não é admin e não tem nenhuma vê o porquê da Caixa vazia -->
    <p
      v-if="naCaixa && !ehAdmin && resumo && !resumo.lojas.length"
      class="rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900"
      data-sem-lojas
    >
      Você ainda não tem contas no Atendimento. Peça a um administrador para colocar você na equipe delas, em Cadastros › Usuários.
    </p>
    <!-- lojas sem ler: no topo da Caixa, com o link para Cadastros › Atendimento › Contas (M-731) -->
    <AtendimentoLeituraParada
      v-if="naCaixa"
      :itens="semLer"
      :agora="agora"
      :link="podeVerContas"
      @abrir-lojas="abrirAba('lojas')"
    />
    <!-- A plataforma (08/10/2026: "ver só Mercado Livre, só Shopee"): um botão que abre o menu com a logo e o número de cada uma (14/10/2026: o do Duoke, mensagens não lidas esperando resposta), acima da Caixa; escolher corta a barra de lojas (09/10/2026). Na Caixa Humano, os números dela. -->
    <div v-if="naCaixa" class="flex flex-wrap items-center gap-2">
    <!-- M-860: na Caixa por origem, Plataforma | Conta | Equipe | Layout | Arquivadas (só onde a coluna aparece); o menu PLATAFORMA fica só no celular -->
    <div v-if="caixaPorOrigem" class="hidden lg:block">
      <AtendimentoCaixaFiltros v-model:layout="caixaLayout" :resumo="resumo" :ordem="caixaOrdem" />
    </div>
    <AtendimentoFiltroPlataforma v-if="naCaixa" v-model:filtros="filtros" :resumo="resumo" :numero="emHumano ? 'humano' : 'nao_lidas_duoke'" :extras="plataformasSoEmail" :class="caixaPorOrigem ? 'lg:hidden' : ''" />
    <!-- M-893 (14/12/2026): "Coloque o botão atualizar do lado do botão arquivadas" — a lista, os números e a conversa aberta -->
    <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" title="Atualizar a lista e a conversa aberta" data-acao="caixa-atualizar" @click="atualizarDaBarra"><RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> Atualizar</button>
    <!-- "Brindes a adicionar (N)" (05/11/2026): quem paga depois da oferta não escreve no chat. Sem pendente, nada aparece. -->
    <AtendimentoBrindesLista @abrir-conversa="abrirConversaNaCaixa" />
    </div>
    </div>

    <!-- Caixa: lojas | fila | conversa + pedido -->
    <!-- (a Caixa Humano usa as mesmas colunas: a lista vem filtrada pelo servidor) -->
    <div
      v-show="naCaixa"
      ref="caixaEl"
      class="flex min-h-[420px] overflow-hidden rounded-lg border bg-card"
      :style="{ height: alturaCaixa }"
    >
      <aside
        class="hidden min-h-0 shrink-0 flex-col border-r bg-muted/30 lg:flex"
        :class="lojasRecolhidas ? 'w-[64px]' : 'w-[196px]'"
      >
        <!-- M-860: a Caixa por origem (as pastas marcadas do E-mail debaixo da conta, M-859) -->
        <AtendimentoCaixaOrigens
          v-if="caixaPorOrigem"
          v-model:filtros="filtros"
          v-model:recolhida="lojasRecolhidas"
          v-model:emails-abertos="lojasEmailsAbertos"
          v-model:grupos-abertos="gruposEmailsAbertos"
          :resumo="resumo"
          :layout="caixaLayout"
          :blocos="caixaBlocos"
          :emails="emailPorLoja"
          :grupos-email="emailGruposNaBarra"
          :sites-email="emailSitesNaBarra"
          :dias-email="emailDias"
          :tique="emailTique"
          :email-aberto="emailsDaLoja ? { chave: emailsDaLoja.chave, grupo: emailsDaLoja.grupo } : null"
          :todas="plataformaDeTodas"
          :na-tela="barraDeLojasNaTela"
          @abrir-emails="abrirEmailsDaLoja"
          @abrir-email="abrirEmailDaBarra"
        />
        <!-- os e-mails de cada loja (27/10/2026): só na Caixa -->
        <AtendimentoLojas
          v-model:filtros="filtros"
          v-model:recolhida="lojasRecolhidas"
          v-model:emails-abertos="lojasEmailsAbertos"
          v-model:grupos-abertos="gruposEmailsAbertos"
          :resumo="resumo"
          :numero="emHumano ? 'humano' : 'nao_lidas_duoke'"
          :emails="aba === 'caixa' ? emailPorLoja : null"
          :grupos-email="emailGruposNaBarra"
          :sites-email="emailSitesNaBarra"
          :dias-email="emailDias"
          :tique="emailTique"
          :email-aberto="emailsDaLoja ? { chave: emailsDaLoja.chave, grupo: emailsDaLoja.grupo } : null"
          @abrir-emails="abrirEmailsDaLoja"
          @abrir-email="abrirEmailDaBarra"
          v-else
        />
      </aside>
      <aside
        class="min-h-0 w-full flex-col border-r lg:flex lg:w-[300px] lg:shrink-0 2xl:w-[330px]"
        :class="abertaNaCaixa ? 'hidden' : 'flex'"
      >
        <!-- celular e tablet (sem a barra de lojas, 27/10/2026): o caminho até os e-mails de cada loja -->
        <div v-if="aba === 'caixa' && canSugerir && !emailsDaLoja" class="flex shrink-0 items-center border-b px-2 py-1.5 lg:hidden" data-emails-celular>
          <button
            type="button"
            class="inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            :aria-expanded="emailsNoCelular"
            @click="emailsNoCelular = !emailsNoCelular"
          >
            <component :is="emailsNoCelular ? MessageSquareText : Mail" class="size-3.5" aria-hidden="true" />
            {{ emailsNoCelular ? 'voltar às conversas' : 'E-mails das contas' }}
          </button>
        </div>
        <AtendimentoLojas
          v-if="emailsNoCelular && !emailsDaLoja"
          v-model:emails-abertos="lojasEmailsAbertos"
          v-model:grupos-abertos="gruposEmailsAbertos"
          class="lg:hidden"
          modo="emails"
          :filtros="filtros"
          :recolhida="false"
          :resumo="resumo"
          numero="nao_lidas_duoke"
          :emails="emailPorLoja"
          :grupos-email="emailGruposNaBarra"
          :sites-email="emailSitesNaBarra"
          :dias-email="emailDias"
          :tique="emailTique"
          @abrir-emails="abrirEmailsDaLoja"
          @abrir-email="abrirEmailDaBarra"
        />
        <!-- os e-mails da loja escolhida na barra (27/10/2026); a lista do chat fica guardada -->
        <AtendimentoLojaEmails
          v-if="emailsDaLoja"
          :escolha="emailsDaLoja"
          :contagem="contagemDaLoja"
          :grupos="gruposDaEscolha"
          :dias="emailDias"
          :selecionada="emailNaCaixa"
          :aberto="emailDaCaixaAberto"
          :tique="emailTique"
          :sinal="emailNaCaixaSinal"
          @selecionar="selecionarEmailNaCaixa"
          @ver="abrirEmailDaLoja"
          @grupo="trocarGrupoDaLoja"
          @fechar="fecharEmailsDaLoja"
        />
        <AtendimentoLista
          v-show="!emailsDaLoja && !emailsNoCelular"
          v-model:filtros="filtros"
          :itens="itens"
          :carregando="carregando"
          :carregando-mais="carregandoMais"
          :erro="listaErro"
          :tem-mais="!!proximo"
          :selecionada="selecionada"
          :resumo="resumo"
          :agora="agora"
          :meu-id="auth.user?.id || null"
          :caixa="emHumano ? 'humano' : ''"
          :link-contas="podeVerContas"
          @selecionar="selecionar"
          @carregar-mais="carregarMais"
          @recarregar="carregarLista"
          @abrir-aba="abrirAba"
        />
      </aside>
      <section class="min-h-0 min-w-0 flex-1 lg:flex" :class="abertaNaCaixa ? 'flex' : 'hidden'">
        <AtendimentoConversa
          v-if="selecionada"
          v-show="!emailNaTela"
          :conversa-id="selecionada"
          :can-edit="canResponder"
          :can-sugerir="canSugerir"
          :modelos="modelos"
          :flags="resumo?.flags || null"
          :meu-id="auth.user?.id || null"
          :lojas="resumo?.lojas || []"
          :ativa="naCaixa && !emailNaTela"
          :termo-busca="filtros.q"
          :atualizar-tique="conversaTique"
          @mudou="aoMudarConversa"
          @voltar="selecionada = null"
          @abrir-aba="abrirAba"
          @abrir-conversa="abrirDoChat"
        />
        <div v-else-if="!emailNaTela" class="flex flex-1 items-center justify-center p-6">
          <EmptyState :icon="Inbox" title="Escolha uma conversa" description="A conversa abre aqui, com o que a IA responderia e o pedido da conta ao lado. Dica: com o foco na lista, ↑ e ↓ andam pelas conversas." />
        </div>
        <!-- a conversa de e-mail na Caixa (27/10/2026): a barra do e-mail em cima, como na aba E-mail -->
        <div v-if="emailNaCaixa" class="flex min-h-0 min-w-0 flex-1 flex-col" data-email-na-caixa>
          <div class="shrink-0 border-b p-2">
            <AtendimentoEmailConversaBarra
              :conversa="emailNaCaixaLinha"
              :pode-mexer="mexe"
              na-caixa
              :sem-lista="!emailsDaLoja"
              :com-chat="!!emailNaCaixaOrigem"
              @voltar="fecharEmailNaCaixa"
              @voltar-ao-chat="voltarAoChatDaCaixa"
              @vinculado="aoVincularEmailNaCaixa"
            />
          </div>
          <div class="flex min-h-0 min-w-0 flex-1">
            <AtendimentoConversa
              :key="`${emailNaCaixa}:${emailNaCaixaVersao}`"
              :conversa-id="emailNaCaixa"
              :can-edit="canResponder"
              :can-sugerir="canSugerir"
              :modelos="modelos"
              :flags="resumo?.flags || null"
              :meu-id="auth.user?.id || null"
              :lojas="resumo?.lojas || []"
              :ativa="naCaixa"
              :atualizar-tique="conversaTique"
              @mudou="aoMudarEmailNaCaixa"
              @voltar="fecharEmailNaCaixa"
              @abrir-aba="abrirAba"
              @abrir-conversa="selecionarEmailNaCaixa"
            />
          </div>
        </div>
        <!-- o e-mail da loja sem conversa, grande, na área principal (27/10/2026: "se clicar ali amplia pra cá") -->
        <AtendimentoEmailDaLojaAberto
          v-else-if="emailsDaLoja && emailDaCaixaAberto"
          :email-id="emailDaCaixaAberto"
          :linha="emailDaCaixaLinha"
          :loja="emailsDaLoja.conta"
          @fechar="fecharEmailDaLoja"
        />
        <div v-else-if="emailsDaLoja" class="flex flex-1 items-center justify-center p-6">
          <EmptyState :icon="Mail" :title="`E-mails · ${emailsDaLoja.conta}`" description="Escolha um e-mail na lista: ele abre aqui — a conversa com o vínculo ao pedido e a resposta, como na aba E-mail; o informativo com o texto e os anexos." />
        </div>
      </section>
    </div>

    <!-- M-731: a aba "Contas e modo" saiu; as caixas e o Zap estão em Cadastros › Atendimento -->
    <!-- E-mail: a Central (Caixas) e as Filas do e-mail das lojas (08/10/2026); a conversa de e-mail abre AQUI (13/10/2026) -->
    <!-- Administradores e leitores autorizados; a concessão de leitura não habilita alterações. -->
    <template v-if="aba === 'mail' && veAbaEmail">
      <div v-if="emailConversa" class="space-y-2" data-conversa-de-email>
        <AtendimentoEmailConversaBarra
          :conversa="emailConversaLinha"
          :pode-mexer="ehAdmin && mexe"
          :com-chat="!!chatDeOrigem"
          @voltar="fecharConversaDoEmail"
          @voltar-ao-chat="voltarAoChat"
          @vinculado="aoVincularConversaDoEmail"
        />
        <div class="flex min-h-[520px] overflow-hidden rounded-lg border bg-card" style="height: calc(100dvh - 15rem)">
          <section class="flex min-h-0 min-w-0 flex-1">
            <AtendimentoConversa
              :key="`${emailConversa}:${emailConversaVersao}`"
              :conversa-id="emailConversa"
              :can-edit="ehAdmin && canResponder"
              :can-sugerir="canSugerir"
              :modelos="modelos"
              :flags="resumo?.flags || null"
              :meu-id="auth.user?.id || null"
              :lojas="resumo?.lojas || []"
              :ativa="aba === 'mail'"
              @mudou="aoMudarConversaDoEmail"
              @voltar="fecharConversaDoEmail"
              @abrir-aba="abrirAba"
              @abrir-conversa="abrirConversaDoEmail"
            />
          </section>
        </div>
      </div>
      <LazyAtendimentoMail
        v-show="!emailConversa"
        :is-admin="isAdmin"
        :can-operate="mexe && ehAdmin"
        :paused="!!emailConversa"
        @open-conversation="abrirConversaDoEmail"
      />
    </template>
    <!-- M-729: o Manual do agente, as Automáticas e o Banco de respostas saíram só da tela -->
    <LazyAtendimentoMetricas v-if="aba === 'metricas'" />
    <!-- M-1060: Atendimento › Mensagens (as automáticas de evento, só o administrador) -->
    <LazyAtendimentoMensagens v-if="aba === 'mensagens'" />
    <LazyAtendimentoAbaGarantia v-if="aba === 'garantia'" :can-responder="canResponder" :flags="resumo?.flags || null" />
    <!-- M-730: Atendimento › Gerente (Tarefas e Resumo, a lista própria do Atendimento) -->
    <GerenteArea v-if="aba === 'gerente' && veAbaGerente" v-model:aba="gerenteAba" area="atendimento" />
    </div>
  </div>
</template>
