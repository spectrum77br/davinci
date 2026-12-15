<script lang="ts">
// Por que a plataforma não deixa responder (`conversa.bloqueio_motivo`): o ML
// manda o código cru do `conversation_status.substatus` ("blocked_by_…") —
// bom para o suporte, ruim para quem atende. Valores vistos em produção em
// 01/10/2026 (cancelled_order, claim, mediation, conversation_initiated_by_
// seller_limited) + os da documentação de mensagens pós-venda do ML.
export const MOTIVOS_BLOQUEIO: Record<string, string> = {
  blocked_by_cancelled_order: 'o pedido foi cancelado — o Mercado Livre fecha a conversa',
  blocked_by_claim: 'há uma reclamação aberta — a conversa com o comprador passa pela reclamação',
  blocked_by_mediation: 'a reclamação está em mediação — quem conversa agora é o mediador do Mercado Livre',
  blocked_by_time: 'acabou o prazo para mandar mensagens neste pedido',
  blocked_by_buyer: 'o comprador bloqueou as mensagens',
  blocked_by_payment: 'o pagamento do pedido ainda não foi aprovado',
  blocked_by_fulfillment: 'pedido do Full — o Mercado Livre não deixa mandar mensagem por aqui',
  blocked_by_conversation_initiated_by_seller_limited: 'a loja já mandou as mensagens que pode sem o comprador responder — espere ele escrever',
  blocked: 'a plataforma bloqueou a conversa',
  deleted: 'a pergunta foi apagada no Mercado Livre',
}
export function bloqueioLegivel(motivo: string | null | undefined): string {
  const m = (motivo || '').trim()
  if (!m) return ''
  const frase = MOTIVOS_BLOQUEIO[m.toLowerCase()]
  if (frase) return frase
  if (/^blocked_by_[a-z_]+$/i.test(m)) return `a plataforma bloqueou a conversa (${m})`
  return m
}

// A mudança de etiqueta na linha do tempo da conversa (RF1, 01/10/2026):
// "Etiqueta mudou de Pós-venda para Reclamação" e, embaixo, o porquê que o
// backend gravou (o acontecimento, ou "Trocada à mão: …") e quem trocou.
// A primeira classificação não vira linha no histórico (não é mudança);
// sem `de`, a frase não inventa um "de".
export type MudancaDeEtiqueta = {
  de_rotulo: string | null
  para_rotulo: string
  motivo: string | null
  por_nome: string | null
}
export function frasesDaEtiqueta(h: MudancaDeEtiqueta): { titulo: string; detalhe: string } {
  const para = (h.para_rotulo || '').trim() || 'sem etiqueta'
  const de = (h.de_rotulo || '').trim()
  const titulo = de ? `Etiqueta mudou de ${de} para ${para}` : `Etiqueta: ${para}`
  const detalhe = [(h.motivo || '').trim(), h.por_nome ? `por ${h.por_nome}` : ''].filter(Boolean).join(' · ')
  return { titulo, detalhe }
}

// Minimizar a faixa da Caixa Humano e a sugestão da IA (28/10/2026): uma
// chave por caixa, vale para todas as conversas ('1' aberta, '0' recolhida).
export const CAIXA_HUMANO_ABERTA_KEY = 'davinci.atendimento.caixaHumanoAberta'
export const SUGESTAO_IA_ABERTA_KEY = 'davinci.atendimento.sugestaoIaAberta'

// A NF do pedido na resposta (28/10/2026). O agente marcou "Enviar o arquivo
// da NF" no rascunho? Então o cartão da sugestão oferece o anexo — a pessoa
// confere e manda (nada sai sozinho).
export const LEGENDA_NF = 'Segue a nota fiscal do seu pedido.'
export function nfNoRascunho(r: { agente?: { acoes_pessoa?: { codigo: string }[] } | null } | null | undefined): boolean {
  return !!r?.agente?.acoes_pessoa?.some((a) => a.codigo === 'enviar_arquivo_nf')
}
// O title do botão "NF": o caminho da plataforma quando não há anexo aqui;
// o número e como o PDF chega; ou por que o DaVinci não tem a NF.
export function tituloDaNf(
  ef: { nf_numero?: string | null; nf_motivo?: string | null; pdf?: string | null } | null | undefined,
  motivoSemAnexo: string,
): string {
  if (motivoSemAnexo) return motivoSemAnexo
  if (ef?.nf_numero) return `anexar a NF nº ${ef.nf_numero} deste pedido${ef.pdf === 'imagem' ? ' (este chat não aceita PDF: vai como imagem)' : ' (PDF)'}`
  return ef?.nf_motivo || 'anexar a NF deste pedido'
}

// Várias de uma vez (03/11/2026, a equipe: "às vezes preciso mandar umas 5").
// O que entra na lista de anexos: o tipo, o tamanho, o mesmo arquivo duas
// vezes (nome + tamanho + data) e o teto da caixa (`max_anexos` do painel).
// Devolve os aceitos, na ordem, e uma frase por recusado.
//
// Vídeo (19/11/2026, o Eduardo: "tem q deixar enviar vídeo no chat do
// atendimento tbm em todas plataformas q são possíveis"): o mesmo botão
// "Anexar", onde a plataforma aceita (`envio_foto.video`: o Zap do número e o
// chat da Shopee); onde não aceita, escolher um vídeo diz POR QUÊ (`video_motivo`).
// O vídeo não tem "apagar" (a API da Shopee não apaga vídeo).
// O servidor confere pelos bytes e converte para MP4 (H.264, até 720p).
export const TIPOS_VIDEO = ['video/mp4', 'video/quicktime', 'video/3gpp']
const RE_EXT_VIDEO = /\.(mp4|m4v|mov|3gp)$/i
export function ehVideoArquivo(f: { name: string; type: string }): boolean {
  const tipo = (f.type || '').toLowerCase()
  return tipo.startsWith('video/') || (!tipo && RE_EXT_VIDEO.test(f.name || ''))
}
export type OpcoesVideo = { tipos: string[]; maxBytes: number; motivo: string | null }
export function opcoesDeVideo(
  ef: { video?: boolean; video_motivo?: string | null; video_tipos?: string[]; video_max_bytes?: number } | null | undefined,
): OpcoesVideo {
  if (!ef) return { tipos: [], maxBytes: 0, motivo: 'Conferindo se o vídeo pode sair…' }
  if (!ef.video) return { tipos: [], maxBytes: 0, motivo: ef.video_motivo || 'O vídeo não sai por esta conversa.' }
  return { tipos: ef.video_tipos?.length ? ef.video_tipos : TIPOS_VIDEO, maxBytes: ef.video_max_bytes || 50 * 1024 * 1024, motivo: null }
}
export function escolherAnexos(
  atuais: { arquivo: { name: string; size: number; lastModified: number } }[],
  novos: File[],
  op: { max: number; maxBytes: number; tipos: string[]; video?: OpcoesVideo | null },
): { aceitos: File[]; recusas: string[] } {
  const aceitos: File[] = []
  const recusas: string[] = []
  const chave = (f: { name: string; size: number; lastModified: number }) => `${f.name}|${f.size}|${f.lastModified}`
  const vistos = new Set(atuais.map((a) => chave(a.arquivo)))
  const comVideo = !!op.video && !op.video.motivo
  let cheio = false
  for (const f of novos) {
    const video = ehVideoArquivo(f)
    if (video && !comVideo) {
      // Onde o vídeo não sai, a frase da plataforma (e o caminho dela).
      recusas.push(`${f.name}: ${op.video?.motivo || 'o vídeo não sai por esta conversa.'}`)
    } else if (video && op.video && f.type && !op.video.tipos.includes(f.type)) {
      recusas.push(`${f.name}: só dá para mandar vídeo MP4, MOV ou 3GP.`)
    } else if (video && op.video && f.size > op.video.maxBytes) {
      recusas.push(`${f.name}: o vídeo passa de ${Math.round(op.video.maxBytes / (1024 * 1024))} MB — mande um mais curto.`)
    } else if (!video && !op.tipos.includes(f.type)) {
      recusas.push(comVideo ? `${f.name}: só dá para mandar foto JPG ou PNG, PDF ou vídeo (MP4, MOV).` : `${f.name}: só dá para mandar foto JPG ou PNG, ou PDF.`)
    } else if (!video && f.size > op.maxBytes) {
      recusas.push(`${f.name}: passa de ${Math.round(op.maxBytes / (1024 * 1024))} MB — escolha um menor.`)
    } else if (vistos.has(chave(f))) {
      recusas.push(`${f.name}: já está anexado.`)
    } else if (atuais.length + aceitos.length >= op.max) {
      cheio = true
    } else {
      vistos.add(chave(f))
      aceitos.push(f)
    }
  }
  if (cheio) recusas.push(op.max === 1 ? 'Aqui vai um anexo por vez.' : `Cabem até ${op.max} anexos de uma vez — os outros ficaram de fora.`)
  return { aceitos, recusas }
}
// O botão de enviar: "Enviar foto", "Enviar PDF", "Enviar vídeo" ou "Enviar 3 anexos".
export function rotuloEnviarAnexos(itens: { pdf: boolean; video?: boolean }[]): string {
  if (itens.length === 1) return itens[0].video ? 'Enviar vídeo' : itens[0].pdf ? 'Enviar PDF' : 'Enviar foto'
  if (itens.every((a) => !a.pdf && !a.video)) return `Enviar ${itens.length} fotos`
  if (itens.every((a) => a.video)) return `Enviar ${itens.length} vídeos`
  return `Enviar ${itens.length} anexos`
}
</script>

<script setup lang="ts">
// Coluna do meio da Caixa (Atendimento, 25/09/2026): a conversa com o
// comprador e a caixa de resposta — e, à direita, o pedido (AtendimentoPedido,
// recolhível; em tela menor abre por cima, como gaveta).
//
// Regras que moldam esta tela:
// - Balões como no WhatsApp (mesmo desenho do histórico de Chamados): cliente à
//   esquerda, loja à direita, e em cada resposta da loja POR ONDE ela saiu —
//   Equipe (DaVinci), IA ou Fora do DaVinci (Duoke, central da loja). Sistema
//   no meio.
// - A sugestão da IA já vem escrita na caixa de resposta. Enquanto a pessoa
//   não mexe, sugestão nova substitui a velha; depois que ela editou, o texto
//   dela manda e a sugestão nova só aparece como "usar sugestão".
// - Quando a resposta partiu da sugestão, o envio leva o `rascunho_id` — é
//   assim que o backend sabe se a pessoa enviou igual, editou ou escreveu do
//   zero (o material do aprendizado). Apagou tudo e escreveu outra coisa =
//   do zero: o id não vai.
// - `envio.pode_enviar=false` (loja em Observar, envio desligado, conversa
//   bloqueada…) desabilita a caixa e diz o porquê em linguagem simples. A
//   sugestão continua visível e copiável — dá para colar no Duoke.
// - Envio "revisar" = a plataforma não confirmou; pode ter saído. O DaVinci
//   nunca reenvia sozinho: o balão pergunta "Saiu" / "Não saiu" e alguém
//   marca depois de olhar na plataforma.
// - Cara do Duoke (28/09/2026): cliente à ESQUERDA em branco, loja à DIREITA
//   em azul-claro, com o rótulo de por onde saiu em cima; cartão de pedido e
//   de produto preenchidos pela API da loja; foto do cliente em miniatura que
//   abre grande.
// - MODO OBSERVAÇÃO (`envio.modo_observacao`: loja em Observar ou envio
//   desligado): no lugar da caixa de envio, o painel "O que a IA responderia"
//   (copiar para o Duoke, 👍/👎 com correção). Onde a equipe já respondeu por
//   fora, logo abaixo da resposta real, o cartão recolhível "A IA teria
//   respondido" — é o "IA × equipe" do primeiro teste em produção.
// - Cliente (parte 2, P5): os selos do comprador (reclamação aberta, avaliou
//   mal, já pediu devolução, recorrente, primeira compra) no cabeçalho; o
//   cartão com os números e a linha do tempo fica no topo do painel da
//   direita, e o clique num item da linha do tempo volta para cá (rolar até
//   a mensagem, abrir a outra conversa, abrir o pedido em Logística).
// - Temu e AliExpress (30/09/2026): lidos pelo robô do Mac mini, nunca
//   respondidos por aqui. A conversa fica SEMPRE no painel de observação (sem
//   caixa de envio, seja qual for o `envio` da API) e o cabeçalho ganha
//   "Abrir no Seller Center" — a tela de chat da plataforma, onde a pessoa
//   responde.
// - Magalu (30/09/2026): respondida por API, com três caixas (Pergunta, Chat,
//   SAC) e o limite de cada uma. Toda resposta passa pela moderação da Magalu
//   (a caixa de envio avisa, e o aviso depois do envio diz que a Magalu
//   recebeu, não que o comprador já vê); o cabeçalho ganha "Abrir no portal"
//   — a tela da caixa no Portal do Seller.
// - O componente NÃO é remontado ao trocar de conversa. Tudo que termina
//   depois de um await (envio de até 90 s, sugestão, descarte, PATCH) guarda o
//   id da conversa de origem e só mexe na tela se ela ainda estiver aberta;
//   senão o resultado vai para o que fica guardado daquela conversa.
// - Item 3 do Comunicador (01/10/2026):
//   · o PAINEL do pedido (GET /conversas/{id}/painel: estoque, margem,
//     Observações do Bling, links, perfil do AdsPower) é buscado aqui, ao
//     abrir a conversa, e vai para o AtendimentoPedido; o cabeçalho ganha o
//     botão AdsPower (AtendimentoAdsPower);
//   · a caixa ganha a aba NOTA INTERNA (AtendimentoNota: amarela, só a equipe
//     vê, funciona até no modo observação) e o botão FOTO (uma imagem pelo
//     POST /conversas/{id}/foto; desligado, com o porquê, quando o envio não
//     pode sair);
//   · resposta que a plataforma recusou ganha "tentar de novo" (só com o
//     envio ligado), e o bloqueio do ML ("blocked_by_…") vira frase.
// - Itens 1 e 2 do Comunicador (01/10/2026):
//   · a ETIQUETA (status atual) no cabeçalho, logo depois do nome
//     (AtendimentoEtiqueta): clicar troca à mão (POST /conversas/{id}/etiqueta,
//     vale até o próximo acontecimento automático); a resposta volta para o
//     detalhe e para a linha da lista. Cada mudança de etiqueta entra na
//     linha do tempo das mensagens, na hora em que aconteceu;
//   · o CARTÃO DA RECLAMAÇÃO (AtendimentoReclamacao) entre as faixas e as
//     mensagens, só quando a conversa (ou o pedido dela) tem reclamação,
//     mediação ou devolução da plataforma — só leitura. Relido no "atualizar"
//     e junto com o painel (a cada 2 min). A devolução da Shopee do pedido da
//     conversa (04/11/2026) mora no painel: o cartão encolhe para a linha do
//     título, com "ver no pedido".
// - Avaliações de venda (RF8, 02/10/2026): o CARTÃO DA AVALIAÇÃO
//   (AtendimentoAvaliacao) logo abaixo do da reclamação, só quando o pedido
//   da conversa tem avaliação (Shopee e Mercado Livre): estrelas, texto,
//   fotos, a resposta da loja e a caixa "Responder em público" (desabilitada
//   com o porquê enquanto o envio estiver desligado). Na conversa da própria
//   avaliação (canal `avaliacao`) quem responde é a caixa de baixo, com o
//   aviso de que a resposta é PÚBLICA e a mesma confirmação do cartão antes de
//   cada envio (`confirmaSePublica`); a faixa de cima diz isso (no ML, que a
//   opinião não tem resposta pela API). O mesmo GET alimenta a seção
//   Avaliação do painel do pedido.
// - Carrinho abandonado dos sites (RF9) e comentários das redes (RF7),
//   02/10/2026: nessas conversas não há pedido, IA nem AdsPower. O CARTÃO
//   (AtendimentoCarrinho / AtendimentoPublicacao) fica no TOPO, como o da
//   reclamação — sempre à vista, recolhível pelo botão do cabeçalho —, e o
//   painel da direita não abre. A faixa diz o que vale ali (carrinho: só
//   leitura, nada vai ao lojista; comentário: a resposta é PÚBLICA e sai
//   pelo cartão). A caixa de baixo fica só com a NOTA INTERNA e um aviso de
//   onde se trata a conversa. O selo do canal no cabeçalho diz Carrinho,
//   Comentário, Menção ou Direct.
// - ABAS (RF2, 02/10/2026; AtendimentoAbas): embaixo das mensagens, como o
//   "Com o comprador / Com Meli" do Duoke — Pré-venda · Pós-venda ·
//   Reclamação · Mediador · E-mail · Zap · Avaliação, com a contagem, só as
//   que têm conteúdo (GET /conversas/{id}/abas: tudo do mesmo comprador e
//   pedido, na mesma loja). A ativa começa na da conversa aberta; nela a
//   linha do tempo é a de sempre, sem as mensagens desta conversa que moram
//   em outra aba e com as das outras conversas daquela aba (com o divisor
//   "de onde veio", que abre a conversa de origem). Nas outras abas, as
//   mensagens daquela parte, sem sair da conversa. A caixa responde no canal
//   da aba ativa: a conversa que responde é a aberta → a caixa de sempre;
//   é outra → a caixa da aba (AtendimentoAbaResposta, com as travas daquela
//   conversa); Mediador → só leitura. Sem a rota (ou se ela falhar), a
//   conversa fica como sempre foi.
// - RECLAMAÇÃO DO ML (28/10/2026, "responder a mediação como no Duoke"): a
//   caixa ganha as abas "Para o comprador" e "Para o Mercado Livre
//   (mediador)" no lugar do "Responder" — só as que o ML libera agora
//   (`envio.destinos`: o comprador na etapa de reclamação, o mediador na
//   mediação). O destino segue a aba de mensagens aberta (Mediador →
//   mediador, Reclamação → comprador) e vai no envio (`para`), no texto e no
//   anexo. O balão da loja diz a quem foi (`mensagem.para`).
// - Aguardando Cancelamento (item 4, fase 4a, 02/10/2026): com o pedido em
//   83955, a FAIXA de uma linha (`data-faixa-ag-cancelamento`) com o porquê e
//   se pode falar em cancelamento com o comprador (a trava interna da Margem
//   NÃO é cancelamento). Lê o mesmo bloco do painel (`painel.ag_cancelamento`);
//   o cartão completo (AtendimentoAgCancelamento) fica no painel do pedido.
// - E-MAIL das lojas (RF5/RF6, 08/10/2026; a ponte da Central de e-mail): a
//   mensagem que veio de e-mail (`mensagem.email`) ganha o CARTÃO
//   (AtendimentoEmailCartao: pasta, destinatário → loja, remetente, texto
//   protegido, anexos, aviso de golpe, "só histórico", "Abrir no Tuta"), lido
//   de GET /api/atendimento/email/conversas/{id}/emails para as conversas que
//   estão na linha do tempo. Na conversa de e-mail, a caixa de baixo mostra a
//   PRÉVIA (AtendimentoEmailResposta: De, Para, Assunto, assinatura, citação e
//   as travas) e a resposta sai pelo mesmo POST /responder, com o e-mail
//   escolhido e o "enviar mesmo assim" do "não responder" — para a fila da
//   Central, que o Mac envia. O chamado do site (RF6) ganha a faixa com o
//   protocolo, o tipo e o "agrupar" (AtendimentoEmailChamado).
// - FILA DE ENVIO (06/11/2026, lib/atendimentoFilaEnvio.ts): no chat, no
//   pós-venda, na reclamação e no Zap, o Enter limpa a caixa na hora e a mensagem
//   vira um balão na conversa (AtendimentoFilaBalao): "enviando…", "na fila" ou
//   "não saiu". A pessoa já escreve a próxima; sai uma de cada vez, na ordem. Na
//   pergunta do ML, na avaliação e no e-mail fica como sempre foi (botão girando
//   e caixa travada). A memória dela fica fora do componente
//   (lib/atendimentoFilaMemoria.ts): voltar para a lista não a perde.
// - A NOTIFICAÇÃO (16/11/2026, o dono: "a notificacao agr so vai sair se
//   responder no chat ou se clicar em um botao n precisa de resposta q bota do
//   lado do enviar msg ali"): na conversa do número, abrir não apaga mais a
//   bolinha — ela sai com a resposta no chat ou com o "Não precisa de resposta"
//   da linha do Enviar ("Precisa de resposta" desfaz); sem Enviar (observação),
//   o botão fica embaixo do painel "O que a IA responderia".
import {
  ArrowLeft,
  Ban,
  Bot,
  Check,
  CheckCheck,
  ChevronDown,
  ChevronRight,
  Copy,
  ExternalLink,
  Globe,
  HandCoins,
  Hash,
  FileText,
  ImagePlus,
  Loader2,
  Lock,
  MailX,
  MessageSquareText,
  Mic,
  RotateCcw,
  ShieldCheck,
  ShoppingCart,
  Sparkles,
  StickyNote,
  Trash2,
  TriangleAlert,
  Undo2,
  UserRound,
  X,
} from 'lucide-vue-next'
import { eNota } from '~/components/AtendimentoNota.vue'
import {
  abaInicial,
  abasVisiveis,
  conversaDaAba,
  manterAntigas,
  mesclarPagina,
  respondeOutra,
  rotuloDaOrigem,
  type AbasResposta,
} from '~/components/AtendimentoAbas.vue'
import { etiquetaInfo } from '~/components/AtendimentoEtiqueta.vue'
import { AVISO_EMAIL_NA_FILA, CODIGOS_CONFIRMAVEIS, LIMITE_RESPOSTA_EMAIL, TRAVAS_GERAIS_DO_EMAIL, corpoDoEmail, ehEmailDaPonte, rotuloDosAvisos } from '~/components/AtendimentoEmailResposta.vue'
import { conversasComEmail, ehCartaoDeEmail, urlDosCartoes, type CartaoEmail, type CartoesDaConversa } from '~/components/AtendimentoEmailCartao.vue'
import { sinalDeEmails } from '~/components/AtendimentoEmailVenda.vue'
import type { Painel } from '~/components/AtendimentoPedido.vue'
import { CLS_AG_CANCELAMENTO, leituraAgCancelamento } from '~/components/AtendimentoAgCancelamento.vue'
import { pedeReembolso } from '~/components/AtendimentoReembolsoCliente.vue'
import { CHAVE_ANEXAR_NA_CAIXA } from '~/components/AtendimentoTrocaSugestoes.vue'
import { abrirEm, type ReclamacoesResposta } from '~/components/AtendimentoReclamacao.vue'
import {
  CODIGO_CHEGOU_MENSAGEM,
  TITULO_NAO_PRECISA,
  corpoNaoPrecisa,
  criarMarcadorDeLida,
  mostraNaoPrecisa,
  perguntaNaoPrecisa,
  querMarcarVisto,
  rotaAoAbrir,
} from '~/lib/atendimentoLida'
import {
  INTERVALO_RETENTATIVA_MS,
  MOTIVO_ANEXO_COM_FILA,
  MOTIVO_ANEXO_NAO_SAIU,
  MOTIVO_PARADA_A_CONFERIR,
  abaSegueODestino,
  anexosDeixamSeguir,
  baloesVisiveis,
  caixaTemEscrita,
  conferidaNaLeitura,
  corpoDeSaida,
  decidirPelaLeitura,
  descartarDaFila,
  devolverComoFalhou,
  editarMudariaDestino,
  entrarNaFila,
  filaParada,
  filaValeNoCanal,
  marcarEditando,
  marcarEnviando,
  marcarFalhou,
  marcarIncerto,
  marcarRetentativa,
  novoItem,
  paraNovaTentativa,
  podeRetentar,
  proximoParaSair,
  temItemVivo,
  textoAoEditar,
  tipoDaFalha,
  tirarItem,
  voltarParaFila,
  type CorpoDoItem,
  type ErroDoItem,
  type ItemFila,
} from '~/lib/atendimentoFilaEnvio'
import { memoriaDaFila, type TelaDaFila } from '~/lib/atendimentoFilaMemoria'
import { AVISO_RESPOSTA_PUBLICA, perguntaRespostaPublica, type AvaliacoesResposta } from '~/components/AtendimentoAvaliacao.vue'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { onKeyStroke, useMediaQuery, useSpeechRecognition } from '@vueuse/core'
import { errosDaApi as errosDaGarantia, rotuloDoTipo, type AtendimentoGarantia as AtendimentoDaGarantia, type SituacaoConversa } from '~/lib/garantias'
import {
  AVISO_MODERACAO_MAGALU,
  AVISO_SO_LEITURA,
  CHAVE_CORRECOES,
  ERROS,
  MODERACAO_MAGALU_ENVIADA,
  canalLabel,
  CODIGOS_ZAP_FRASE_DO_SERVIDOR,
  SINAIS_CLIENTE,
  avisosDaSugestao,
  cartaoPedidoDe,
  cartaoProdutoDe,
  categoriaLabel,
  clienteDe,
  comoObjeto,
  copiar,
  corHumano,
  duracao,
  envioSimulado,
  erroDaApi,
  erroDoBalao,
  erroEnvioLegivel,
  faixaHumano,
  fmtData,
  fmtDataHora,
  fmtDiaHora,
  janelaDoZap,
  lacunasAbertas,
  limiteDe,
  linhaDoAgente,
  linksAmazon,
  modoInfo,
  modosDaCaixaHumano,
  motivoLegivel,
  normalizarTexto,
  origemLabel,
  passaPelaModeracao,
  pedidoMktDe,
  plataformaInfo,
  portalMagaluDe,
  prazoDe,
  preencherLacunas,
  buscaDoAtalho,
  filtrarProntas,
  prontaAtiva,
  motivoSellerCenter,
  respondidaNoPortalMagalu,
  respondidaNoSellerCenter,
  respondidaNoSellerCentral,
  resumoHumano,
  rotuloDia,
  rotulosHumano,
  seloPrecisaDePessoa,
  sellerCenterDe,
  ABA_DO_DESTINO,
  destinoDaCaixa,
  statusDoErro,
  sugestaoDeAntes,
  tamanhoDoEnvio,
  textoModosHumano,
  tiqueDoZap,
  usePollingVisivel,
  ZAP_REVISAR,
  zapPodeMarcarNaoSaiu,
  useRelogio,
  variasCaixas,
  type Anexo,
  type AvaliacaoIa,
  type CartaoPedido,
  type CartaoProduto,
  type ConversaDetalhe,
  type EventoCliente,
  type ConversaResumo,
  type CorrecaoEmCurso,
  type DestinoReclamacao,
  type Detalhe,
  type EtiquetaHistorico,
  type EtiquetaTroca,
  type Flags,
  type Mensagem,
  type Modelo,
  type PedidoMkt,
  type Rascunho,
  type ResumoLoja,
  type SugestaoIa,
} from '~/components/AtendimentoPlataforma.vue'

const props = defineProps<{
  conversaId: string
  canEdit: boolean
  // Fase de observação (07/10/2026): quem só lê (`canEdit` falso) ainda pede
  // a sugestão da IA e dá 👍/👎 nela — o feedback que o dono quer. Sem a prop,
  // vale o `canEdit` de sempre.
  canSugerir?: boolean
  modelos: Modelo[]
  flags: Flags | null
  meuId: string | null
  // As lojas do /resumo — daqui sai a lista de contas Amazon para ligar uma
  // conversa que chegou sem conta.
  lojas?: ResumoLoja[]
  // A Caixa fica montada (v-show) enquanto a pessoa está em outra aba da
  // página — aí a conversa não precisa ficar se relendo.
  ativa?: boolean
  // O termo da busca da lista (06/11/2026): só passa para o painel do pedido, onde o
  // pedido pesquisado aparece com destaque.
  termoBusca?: string | null
  // O Atualizar da barra da Caixa (M-893): sobe a cada clique e a conversa se relê com o painel.
  atualizarTique?: number
}>()
const emit = defineEmits<{
  (e: 'mudou', c: ConversaResumo): void
  (e: 'voltar'): void
  (e: 'abrirAba', aba: string): void
  // A linha do tempo do cliente apontou outra conversa (a pergunta de
  // pré-venda do mesmo comprador): a página abre.
  (e: 'abrirConversa', id: string): void
}>()

const { api } = useApi()
const toasts = useToasts()
const agora = useRelogio()

// Pedir a sugestão e avaliá-la: quem mexe e quem só lê (fase de observação).
const canAvaliar = computed(() => props.canEdit || props.canSugerir === true)
// Quem MEXE na caixa (`atendimento_mexe`, do /me): o "Agrupar conversas" e o "Não
// agrupar" do chamado do site são só dele na API (`_mexe`). 01/12/2026: com a
// área Sites para quem não é admin (`atendimento_sites` editar), o `canEdit`
// (responde) deixou de bastar — o botão aparecia e dava 403.
const auth = useAuthStore()
const mexeNaCaixa = computed(() => auth.user?.atendimento_mexe === true)

// A faixa da conversa da devolução do TikTok (18/11/2026): a decisão (aprovar,
// recusar, confirmar o pacote) sai pelo bloco da aba Pedido; mensagem ao
// comprador não sai pela conversa da devolução (a da Poofy/Inova nem existe:
// o app delas não tem o atendimento do TikTok).
// No topo do setup: o `bloqueioEnvio` (computed) lê antes de qualquer tique.
const FAIXA_DEVOLUCAO_TIKTOK = 'Devolução do TikTok: aprovar, recusar ou confirmar o pacote pelo bloco da devolução, na aba Pedido. Mensagem ao comprador não sai por esta conversa.'

const detalhe = ref<Detalhe | null>(null)
const carregando = ref(false)
const erro = ref<string | null>(null)
let geracao = 0

const conversa = computed(() => detalhe.value?.conversa ?? null)
const rascunho = computed(() => detalhe.value?.rascunho ?? null)
// A faixa "Precisa de pessoa" (14/10/2026): a loja está fora dos modos da
// Caixa Humano, e a conversa não aparece lá — o title diz por quê.
const tituloForaDaCaixaHumano = computed(() => {
  const modos = modosDaCaixaHumano(props.flags)
  return `A conta desta conversa não está ${modos ? textoModosHumano(modos) : 'nos modos da Caixa Humano'}: ela não aparece na Caixa Humano.`
})

// ─── minimizar a faixa da Caixa Humano e a sugestão da IA ───────────────────
// 28/10/2026, o dono: "tem que deixar diminuir essas caixas pois não dá pra
// ler o conteúdo direito, principalmente quando tem reclamação". As duas
// recolhem pela linha do título (chevron, aria-expanded), como o chamado e a
// resposta do e-mail (27/10/2026); o cartão da disputa faz o mesmo no
// AtendimentoReclamacao. Recolhidas: a faixa fica com o nome e os primeiros
// motivos ("Reclamação aberta · Pediu atendente +1"); a sugestão, com o título
// (assunto · confiança · "precisa de pessoa") e o selo "N avisos" do que
// ficou escondido. Começam ABERTAS; o navegador lembra a escolha (uma chave
// por caixa, vale para todas as conversas). Recolher só esconde (v-show):
// "usar sugestão", copiar, "Descartar sugestão" (o motivo do descarte fica
// fora da parte que recolhe) e a caixa de resposta seguem iguais.
const caixaHumanoAberta = ref(true)
const sugestaoIaAberta = ref(true)
onMounted(() => {
  try {
    const humano = localStorage.getItem(CAIXA_HUMANO_ABERTA_KEY)
    if (humano !== null) caixaHumanoAberta.value = humano === '1'
    const sugestao = localStorage.getItem(SUGESTAO_IA_ABERTA_KEY)
    if (sugestao !== null) sugestaoIaAberta.value = sugestao === '1'
  } catch {
    // sem localStorage — começam abertas
  }
})
function alternarCaixaHumano() {
  caixaHumanoAberta.value = !caixaHumanoAberta.value
  try {
    localStorage.setItem(CAIXA_HUMANO_ABERTA_KEY, caixaHumanoAberta.value ? '1' : '0')
  } catch {
    // só não lembra
  }
}
function alternarSugestaoIa() {
  sugestaoIaAberta.value = !sugestaoIaAberta.value
  try {
    localStorage.setItem(SUGESTAO_IA_ABERTA_KEY, sugestaoIaAberta.value ? '1' : '0')
  } catch {
    // só não lembra
  }
}

// ─── caixa de resposta ──────────────────────────────────────────────────────
const texto = ref('')
// O texto que a TELA pôs na caixa (sugestão da IA). Igual ao texto = a pessoa
// ainda não mexeu; aí sugestão nova pode entrar por cima.
const prefill = ref('')
// De qual sugestão a resposta partiu (vai como rascunho_id no envio).
const baseRascunhoId = ref<string | null>(null)
// A sugestão que a pessoa APAGOU da caixa (ou trocou por uma resposta
// pronta). Ela não volta sozinha no próximo tique: só uma sugestão NOVA
// (outro id) ou o clique em "usar sugestão" põem texto de volta. Sem isso,
// apagar para escrever outra coisa e ir conferir o pedido fazia a sugestão
// recusada reaparecer em 15 s.
const rejeitadaId = ref<string | null>(null)
const caixa = ref<HTMLTextAreaElement | null>(null)
// Rascunho de cada conversa enquanto a página está aberta: trocar de conversa
// no meio de uma resposta não perde o que foi escrito (fica só na memória).
type Guardado = { texto: string; prefill: string; base: string | null; rejeitada: string | null }
const guardados = new Map<string, Guardado>()

watch(texto, (t) => {
  // Apagou tudo: o que vier agora é escrito do zero, não edição da sugestão
  // — e a sugestão apagada fica marcada como recusada.
  if (!t.trim()) {
    if (baseRascunhoId.value) rejeitadaId.value = baseRascunhoId.value
    baseRascunhoId.value = null
  }
})

function aplicarRascunho(r: Rascunho | null, forcar = false) {
  if (!r || !r.texto) return
  // Modo observação: não há caixa de resposta (a sugestão fica no painel "O
  // que a IA responderia"). Pôr o texto numa caixa escondida fazia toda
  // resposta do Duoke parecer "respondeu enquanto você escrevia".
  if (observacao.value) return
  if (!forcar && (r.id === baseRascunhoId.value || r.id === rejeitadaId.value)) return
  // Conversa que não espera resposta (já respondida, "não precisa de
  // resposta"): a sugestão NÃO entra sozinha na caixa — num Enter ela sairia
  // como segunda resposta. Fica o botão "usar sugestão".
  if (!forcar && detalhe.value?.conversa.aguardando_resposta === false) return
  const intocado = !texto.value.trim() || texto.value === prefill.value
  if (intocado) {
    texto.value = r.texto
    prefill.value = r.texto
    baseRascunhoId.value = r.id
    if (rejeitadaId.value === r.id) rejeitadaId.value = null
  }
}
function usarSugestao() {
  const r = rascunho.value
  if (!r?.texto) return
  if (texto.value.trim() && texto.value !== prefill.value && !confirm('Trocar o que você escreveu pela sugestão da IA?')) return
  texto.value = r.texto
  prefill.value = r.texto
  baseRascunhoId.value = r.id
  rejeitadaId.value = null
  nextTick(() => caixa.value?.focus())
}
const usandoSugestao = computed(() => !!rascunho.value && baseRascunhoId.value === rascunho.value.id)

// ─── carregar ───────────────────────────────────────────────────────────────
const rolagem = ref<HTMLElement | null>(null)
function pertoDoFim() {
  const el = rolagem.value
  return !el || el.scrollHeight - el.scrollTop - el.clientHeight < 140
}
function rolarProFim() {
  nextTick(() => {
    const el = rolagem.value
    if (el) el.scrollTop = el.scrollHeight
  })
}

async function carregar(id: string, silencioso = false) {
  const g = ++geracao
  if (!silencioso) {
    carregando.value = true
    erro.value = null
  }
  try {
    const d = await api<Detalhe>(`/api/atendimento/conversas/${encodeURIComponent(id)}`)
    if (g !== geracao || id !== props.conversaId) return
    const antes = detalhe.value
    const primeira = !antes || antes.conversa.id !== d.conversa.id
    const novas = !primeira && (d.mensagens?.length || 0) !== (antes?.mensagens.length || 0)
    // Alguém (outra pessoa, a IA, o Duoke) respondeu enquanto a pessoa
    // escrevia: avisa já, no tique — sem esperar o 409 do Enviar. Só quando
    // ela ESCREVEU (a sugestão intocada não é "você escrevia" — e sai da
    // caixa logo abaixo, porque virou substituída) e havia caixa de resposta
    // na tela (no modo observação não há: quem responde é o Duoke).
    if (!primeira && antes && !observacao.value && texto.value.trim() && texto.value !== prefill.value) avisarRespostaAlheia(antes, d)
    const estavaNoFim = pertoDoFim()
    detalhe.value = { ...d, mensagens: d.mensagens || [], contexto: d.contexto ?? null }
    erro.value = null
    // Envio que ficou sem resposta do servidor: agora a conversa diz se saiu.
    resolverIncerto(detalhe.value)
    resolverFilaNaLeitura(detalhe.value)
    // A sugestão que a pessoa estava usando sumiu (foi enviada, substituída
    // por resposta de fora, descartada): o envio não pode citar um id velho.
    if (baseRascunhoId.value && d.rascunho?.id !== baseRascunhoId.value) {
      if (texto.value === prefill.value) {
        texto.value = ''
        prefill.value = ''
      }
      baseRascunhoId.value = null
    }
    aplicarRascunho(d.rascunho)
    emit('mudou', d.conversa)
    if (primeira || (novas && estavaNoFim)) rolarProFim()
  } catch (e: any) {
    if (g !== geracao || id !== props.conversaId) return
    // No automático a falha não apaga a conversa da tela — só avisa embaixo.
    if (!silencioso || !detalhe.value) erro.value = erroDaApi(e, 'Não consegui abrir a conversa').texto
    else atualizacaoFalhou.value = true
  } finally {
    if (g === geracao) carregando.value = false
  }
}
const atualizacaoFalhou = ref(false)

function avisarRespostaAlheia(antes: Detalhe, d: Detalhe) {
  const vistas = new Set(antes.mensagens.map((m) => m.id))
  const minhas = new Set([normalizarTexto(texto.value, d.conversa.plataforma), ...(filas.get(d.conversa.id) ?? []).map((i) => normalizarTexto(i.texto, d.conversa.plataforma))])
  const alheias = (d.mensagens || []).filter((m) =>
    !vistas.has(m.id) && m.autor === 'loja' && m.status !== 'falhou'
    // o próprio envio (incerto/atrasado, ou na fila) desta pessoa não é "de outro"
    && !minhas.has(normalizarTexto(m.texto || '', d.conversa.plataforma)))
  if (!alheias.length) return
  const ultima = alheias[alheias.length - 1]
  const quem = ultima.origem === 'davinci_ia'
    ? 'A IA'
    : ultima.origem === 'davinci_auto'
      ? 'A mensagem automática do DaVinci'
      : respondidaNoSellerCentral(ultima, d.conversa.plataforma)
        ? 'Alguém pelo Seller Central'
        : respondidaNoSellerCenter(ultima, d.conversa.plataforma)
          ? 'Alguém pelo Seller Center'
          : ultima.origem === 'externo' ? 'Alguém fora do DaVinci' : (ultima.autor_nome || 'Outra pessoa')
  toasts.warning(`${quem} respondeu esta conversa enquanto você escrevia`, ['Confira a resposta antes de enviar a sua — o comprador pode receber duas.'])
}

function guardar(id: string) {
  // A sugestão recusada também fica guardada: voltar para a conversa com a
  // caixa vazia não pode trazê-la de volta.
  if (texto.value.trim() || rejeitadaId.value) {
    guardados.set(id, { texto: texto.value, prefill: prefill.value, base: baseRascunhoId.value, rejeitada: rejeitadaId.value })
  } else {
    guardados.delete(id)
  }
}


// Conversa aberta: relê a cada 15 s (parado com a aba escondida ou no meio
// de um envio).
usePollingVisivel(async () => {
  if (!props.conversaId || enviando.value || props.ativa === false) return
  atualizacaoFalhou.value = false
  const id = props.conversaId
  await carregar(id, true)
  if (id !== props.conversaId || !previaEmailRef.value) return
  await Promise.all([
    previaEmailRef.value.revalidar(true),
    painelDados.value?.envio_foto?.codigo === 'mac_desconectado' && !painelCarregando.value
      ? carregarPainel(id) : undefined,
  ])
}, 15_000)

// ─── marcar como lida ao abrir (14/10/2026) ─────────────────────────────────
// O Eduardo: "ao passar também tem que marcar como visto, igual lá no Duoke
// quando clicar na conversa". Quem MEXE abriu a conversa e ela ficou 1,5 s
// aberta com a aba visível: UMA chamada por abertura — o POST /lida numa loja
// em que o DaVinci responde (o detalhe diz `marcar_lida`; em Observar, nunca:
// a plataforma marca e o número de não lidas zera) e, senão, o POST /visto
// (15/10/2026: só o "visto no DaVinci", em qualquer modo, sem ir à
// plataforma). Quem passou rápido pela lista com as setas não marca nada.
// Falhou, segue (a regra inteira em lib/atendimentoLida.ts e
// services/atendimento/lida.py).
// O POST leva até onde a tela mostrava (`ate` = o `visto_ate` do detalhe: a
// chegada da mensagem mais nova) e, com a conversa aberta, a releitura que
// traz mensagem nova grava o visto de novo (`rever`, só o /visto).
// 16/11/2026, o dono: "a notificacao agr so vai sair se responder no chat ou
// se clicar em um botao n precisa de resposta q bota do lado do enviar msg
// ali". Na conversa do NÚMERO da Caixa (`numero_duoke` é número) abrir NÃO
// apaga mais a bolinha: nada de /visto ao abrir nem no `rever`; o /lida (loja
// em que o DaVinci responde) só marca na plataforma. A bolinha sai com a
// resposta no chat ou com o "Não precisa de resposta" do lado do Enviar
// (`naoPrecisaDoRodape`). Fora do número (o e-mail do site, a pergunta do
// ML) abrir continua gravando o visto, como antes.
type LidaResposta = { marcada?: boolean; motivo?: string | null; aviso?: string | null; visto_em?: string | null; conversa?: ConversaResumo | null }
async function gravarVisto(id: string, rota: 'lida' | 'visto') {
  const aberto = detalhe.value
  if (id !== props.conversaId || !aberto || aberto.conversa.id !== id || props.ativa === false
    || (typeof document !== 'undefined' && document.visibilityState !== 'visible')) return
  const ate = aberto.visto_ate ?? null
  const migracao = aberto.conversa.notificacoes_migracao_id ?? null
  const body = migracao ? { ate, notificacoes_migracao_id: migracao } : { ate }
  const r = await api<LidaResposta>(`/api/atendimento/conversas/${encodeURIComponent(id)}/${rota}`, { method: 'POST', body })
  const d = detalhe.value
  if (!r?.conversa || id !== props.conversaId || !d || d.conversa.id !== id) return
  // Enquanto o POST viajava, o polling pode ter mostrado mensagens novas e
  // gravado outro visto. A resposta do snapshot antigo não regride a linha.
  if ((d.visto_ate ?? null) !== ate) return
  // Uma base de leitura pode ter sido importada sem mudar o histórico.
  // Um POST da base anterior não atualiza a nova geração da tela.
  if ((d.conversa.notificacoes_migracao_id ?? null) !== migracao
    || (r.conversa.notificacoes_migracao_id ?? null) !== migracao) return
  // O /lida que não marcou na plataforma deixa as não lidas como estão; o visto vale sempre.
  const c = { ...d.conversa, ...r.conversa, nao_lidas: r.conversa.nao_lidas ?? (r.marcada ? 0 : d.conversa.nao_lidas) }
  detalhe.value = { ...d, conversa: c }
  emit('mudou', c)
}
// MARCAR COMO NÃO LIDA (03/11/2026) — o Eduardo, com o Zap para todos: "fazer um
// marcar como não lido ... ao sumir as bolinhas depois de um tempo com a conversa
// aberta, se ele clicar nisso volta". O POST /nao-lida apaga o visto (a bolinha e
// o "Falta responder" voltam para TODOS) e ESTA abertura para de gravar o visto;
// abrir a conversa de novo grava como sempre. Na conversa do número (16/11/2026)
// abrir não grava mais: ele só desfaz o "Zerar não lidas". Com o "não precisa de
// resposta" ligado o botão some (ali ele não traz a bolinha de volta — quem traz
// é o "Precisa de resposta").
const naoLidaAqui = ref<string | null>(null)
const marcandoNaoLida = ref(false)
const marcadorLida = criarMarcadorDeLida({
  atual: () => props.conversaId || null,
  visivel: () => props.ativa !== false && (typeof document === 'undefined' || document.visibilityState === 'visible'),
  marcar: async (id) => {
    const aberto = detalhe.value
    const rota = aberto && aberto.conversa.id === id ? rotaAoAbrir(aberto, props.canEdit) : null
    if (rota) await gravarVisto(id, rota)
  },
  // Com a conversa aberta, a mensagem nova grava o visto de novo só onde abrir
  // ainda apaga a notificação (`querMarcarVisto`): na conversa do número, nunca
  // (16/11/2026) — nem o /visto, nem outro /lida.
  rever: async (id) => {
    const aberto = detalhe.value
    if (aberto && aberto.conversa.id === id && querMarcarVisto(aberto)) await gravarVisto(id, 'visto')
  },
})
// Cada detalhe que chega (ao abrir e no polling) diz se é para chamar, qual
// rota e até onde a tela mostra.
watch(() => detalhe.value, (d) => {
  if (d) marcadorLida.abrir(d.conversa.id, naoLidaAqui.value !== d.conversa.id && rotaAoAbrir(d, props.canEdit) !== null, d.visto_ate ?? null, d.conversa.notificacoes_migracao_id)
})
watch(() => props.conversaId, () => {
  naoLidaAqui.value = null
  marcadorLida.fechar()
})
async function marcarNaoLida() {
  const d = detalhe.value
  if (!d || marcandoNaoLida.value) return
  const id = d.conversa.id
  marcandoNaoLida.value = true
  naoLidaAqui.value = id
  marcadorLida.abrir(id, false, d.visto_ate ?? null, d.conversa.notificacoes_migracao_id)
  try {
    const r = await api<LidaResposta>(`/api/atendimento/conversas/${encodeURIComponent(id)}/nao-lida`, { method: 'POST' })
    const atual = detalhe.value
    if (r?.conversa && atual && atual.conversa.id === id) {
      const c = { ...atual.conversa, ...r.conversa }
      detalhe.value = { ...atual, conversa: c }
      emit('mudou', c)
    }
    toasts.success('Marcada como não lida: a bolinha voltou para todos')
  } catch {
    naoLidaAqui.value = null
    toasts.error('Não consegui marcar como não lida')
  } finally {
    marcandoNaoLida.value = false
  }
}
watch(() => props.ativa, (a) => {
  if (a !== false) marcadorLida.retomar()
})
function lidaAoVoltarAba() {
  if (document.visibilityState === 'visible') marcadorLida.retomar()
}
onMounted(() => document.addEventListener('visibilitychange', lidaAoVoltarAba))
onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', lidaAoVoltarAba)
  marcadorLida.fechar()
})

// ─── abas (RF2): tudo do mesmo comprador e pedido ───────────────────────────
// GET /conversas/{id}/abas, relido ao abrir a conversa, quando chega mensagem
// nela, a cada 2 min (com o painel), no "atualizar" e depois de uma resposta
// pela caixa da aba. Falhou (ou a rota ainda não está no servidor): a
// conversa fica como sempre foi, sem a barra. A releitura mantém as mais
// antigas que a pessoa já carregou (`manterAntigas`).
const abasDados = ref<AbasResposta | null>(null)
const abaAtiva = ref<string | null>(null)
let geracaoAbas = 0
let abasLidasEm = 0
// A PRIMEIRA leitura das abas desta conversa ainda não voltou: sem ela não se
// sabe o que desta conversa mora em outra aba (o mediador da reclamação, o
// pré-venda do chat) — mostrado agora, sumiria logo depois. A linha do tempo
// espera, no máximo ESPERA_ABAS_MS; falhou (ou a rota não está no
// servidor), segue como sempre foi.
const abasPendentes = ref(false)
const ESPERA_ABAS_MS = 2500
let esperaAbas: ReturnType<typeof setTimeout> | null = null
function esperarAbas(id: string) {
  if (esperaAbas) clearTimeout(esperaAbas)
  esperaAbas = null
  abasPendentes.value = !!id && !id.startsWith('ig:')
  if (abasPendentes.value) esperaAbas = setTimeout(() => liberarAbas(id), ESPERA_ABAS_MS)
}
function liberarAbas(id: string) {
  if (id !== props.conversaId || !abasPendentes.value) return
  if (esperaAbas) clearTimeout(esperaAbas)
  esperaAbas = null
  abasPendentes.value = false
  rolarProFim()
}
onBeforeUnmount(() => { if (esperaAbas) clearTimeout(esperaAbas) })
// Só espera onde a conversa pode ter mensagem em outra aba: o chat (antes e
// depois da compra) e a que tem fala do mediador.
const esperandoAbas = computed(() => {
  const d = detalhe.value
  if (!abasPendentes.value || !d?.mensagens?.length) return false
  return d.conversa.canal === 'chat' || d.mensagens.some((m) => m.autor === 'mediador')
})
async function carregarAbas(id: string) {
  if (!id || id.startsWith('ig:')) {
    abasDados.value = null
    return
  }
  const g = ++geracaoAbas
  try {
    const r = await api<AbasResposta>(`/api/atendimento/conversas/${encodeURIComponent(id)}/abas`)
    if (g !== geracaoAbas || id !== props.conversaId) return
    abasDados.value = manterAntigas(r, abasDados.value)
    abasLidasEm = Date.now()
    abaAtiva.value = abaInicial(r, abaAtiva.value)
  } catch {
    // As abas são ajuda: sem elas, a conversa segue como sempre (e o
    // próximo tique tenta de novo).
  } finally {
    if (g === geracaoAbas) liberarAbas(id)
  }
}
const abasDaBarra = computed(() => abasVisiveis(abasDados.value))
const abaDaConversa = computed(() => abasDados.value?.aba_da_conversa ?? null)
const abaAtual = computed(() => abasDaBarra.value.find((a) => a.chave === abaAtiva.value) ?? null)
// Na aba da conversa aberta (ou sem abas): a vista de sempre.
const naAbaDaConversa = computed(() => !abaAtual.value || abaAtual.value.chave === abaDaConversa.value)
// A caixa responde por OUTRA conversa (ou por nenhuma: Mediador) nesta aba.
const respondePorOutra = computed(() => respondeOutra(abaAtual.value, conversa.value?.id))
function trocarAba(chave: string) {
  if (chave === abaAtiva.value) return
  abaAtiva.value = chave
  rolarProFim()
  // Mensagem nova nas OUTRAS conversas só chega com a releitura das abas.
  if (Date.now() - abasLidasEm > 30_000 && props.conversaId) void carregarAbas(props.conversaId)
}
// "carregar mais antigas" da aba ativa (a rota pagina por aba).
const carregandoAntigas = ref(false)
async function carregarAntigas() {
  const r = abasDados.value
  const aba = abaAtual.value
  const id = props.conversaId
  if (!r || !aba?.proximo || carregandoAntigas.value || !id) return
  const chave = aba.chave
  carregandoAntigas.value = true
  try {
    const p = await api<AbasResposta>(`/api/atendimento/conversas/${encodeURIComponent(id)}/abas?aba=${encodeURIComponent(chave)}&antes_de=${encodeURIComponent(aba.proximo)}`)
    // A página é da leitura que estava na tela: relida no meio, descarta.
    if (id !== props.conversaId || abasDados.value !== r) return
    const pagina = (p?.abas || []).find((a) => a.chave === chave)
    if (pagina) abasDados.value = { ...r, abas: r.abas.map((a) => (a.chave === chave ? mesclarPagina(a, pagina) : a)) }
  } catch (e: any) {
    const er = erroDaApi(e, 'Não consegui carregar as mensagens mais antigas')
    toasts.error(er.texto, er.motivos)
  } finally {
    carregandoAntigas.value = false
  }
}
function aoResponderPelaAba() {
  if (!props.conversaId) return
  void carregarAbas(props.conversaId)
  void carregar(props.conversaId, true)
}

// A fila de envio, POR CONVERSA (a pessoa pode ir para outra com a fila andando),
// numa memória fora do componente (lib/atendimentoFilaMemoria.ts: a Caixa desmonta
// a conversa ao voltar para a lista). Fica aqui em cima porque a linha do tempo já
// a lê durante o setup.
const { filas, absorvidas, gravadasDaFila, sugestoesLevadas, retencoes, telasDaFila, novoNumeroDaFila, avisoAoFechar } = memoriaDaFila
const filaDaConversa = computed(() => filas.get(props.conversaId) ?? [])

// ─── linha do tempo ─────────────────────────────────────────────────────────
// As mensagens e as MUDANÇAS DE ETIQUETA (`detalhe.etiqueta_historico`), pela
// hora; no empate, a mensagem antes (quase sempre foi ela que mudou o status).
// Com as abas (RF2): `de` = a conversa de origem da mensagem que é de OUTRA
// conversa (sem ações nela: conferir, tentar de novo e a IA são desta); o
// divisor `origem` marca onde muda a conversa de origem. `fila` = o balão da
// mensagem que ainda não virou linha no servidor (a seção "fila de envio").
type Linha =
  | { tipo: 'dia'; chave: string; texto: string }
  | { tipo: 'origem'; chave: string; id: string; texto: string; aberta: boolean }
  | { tipo: 'msg'; chave: string; m: Mensagem; de: string | null }
  | { tipo: 'etiqueta'; chave: string; h: EtiquetaHistorico }
  | { tipo: 'fila'; chave: string; item: ItemFila }
function tsIso(iso: string | null | undefined) {
  const t = iso ? new Date(iso).getTime() : NaN
  return Number.isNaN(t) ? Number.POSITIVE_INFINITY : t
}
function ts(m: Mensagem) {
  return tsIso(m.enviada_em)
}
const linhas = computed<Linha[]>(() => {
  type Item = { t: number; iso: string | null; linha: Linha }
  const d = detalhe.value
  const propria = d?.conversa?.id ?? ''
  const aba = abaAtual.value
  let itens: Item[]
  if (naAbaDaConversa.value) {
    // A vista de sempre — sem o que desta conversa mora em outra aba, e com
    // as mensagens das OUTRAS conversas desta aba.
    const fora = abasDados.value?.fora_da_aba || {}
    itens = [
      ...(d?.mensagens || []).filter((m) => !fora[m.id] && !absorvidas.has(m.id)).map((m): Item => ({ t: ts(m), iso: m.enviada_em, linha: { tipo: 'msg', chave: m.id, m, de: null } })),
      ...(d?.etiqueta_historico || []).map((h): Item => ({ t: tsIso(h.em), iso: h.em, linha: { tipo: 'etiqueta', chave: `etiqueta-${h.id}`, h } })),
      ...(aba?.mensagens || []).filter((m) => m.conversa_id !== propria).map((m): Item => ({ t: ts(m), iso: m.enviada_em, linha: { tipo: 'msg', chave: `aba-${m.id}`, m, de: m.conversa_id } })),
    ]
  } else {
    // Outra aba: as mensagens daquela parte. As desta conversa vêm na versão
    // do detalhe (relida a cada 15 s), com as ações de sempre.
    const minhas = new Map((d?.mensagens || []).map((m) => [m.id, m]))
    itens = (aba?.mensagens || []).filter((m) => !absorvidas.has(m.id)).map((m): Item => {
      const daAberta = m.conversa_id === propria
      const mm = (daAberta && minhas.get(m.id)) || m
      return { t: ts(mm), iso: mm.enviada_em, linha: { tipo: 'msg', chave: daAberta ? mm.id : `aba-${m.id}`, m: mm, de: daAberta ? null : m.conversa_id } }
    })
  }
  // `sort` é estável: no empate fica a ordem acima (mensagens primeiro).
  itens.sort((a, b) => (a.t === b.t ? 0 : a.t - b.t))
  const out: Linha[] = []
  let dia = ''
  // A conversa de origem da última mensagem (undefined = nenhuma ainda).
  let origem: string | null | undefined
  for (const it of itens) {
    if (it.iso && Number.isFinite(it.t)) {
      const dd = new Date(it.iso).toDateString()
      if (dd !== dia) {
        out.push({ tipo: 'dia', chave: `dia-${dd}`, texto: rotuloDia(it.iso, agora.value) })
        dia = dd
      }
    }
    if (it.linha.tipo === 'msg') {
      const de = it.linha.de
      // Divisor quando a origem muda (e no começo, se a primeira é de outra).
      if (origem === undefined ? de !== null : de !== origem) {
        const c = de ? conversaDaAba(abasDados.value, de) : null
        out.push({ tipo: 'origem', chave: `origem-${it.linha.chave}`, id: de || propria, texto: de ? rotuloDaOrigem(c) : 'Esta conversa', aberta: !de })
      }
      origem = de
    }
    out.push(it.linha)
  }
  // A fila fica sempre no fim, na ordem em que a pessoa apertou. Na aba em que
  // quem responde é OUTRA conversa, os balões desta não entram.
  const daFila = respondePorOutra.value ? [] : baloesVisiveis(filas.get(propria) ?? [], d?.mensagens, normalizarTexto)
  for (const item of daFila) {
    const dd = new Date(item.criadoEm).toDateString()
    if (dd !== dia && !out.some((l) => l.chave === `dia-${dd}`)) {
      out.push({ tipo: 'dia', chave: `dia-${dd}`, texto: rotuloDia(item.criadoEm, agora.value) })
      dia = dd
    }
    if (origem !== undefined && origem !== null) {
      out.push({ tipo: 'origem', chave: `origem-${item.id}`, id: propria, texto: 'Esta conversa', aberta: true })
      origem = null
    }
    out.push({ tipo: 'fila', chave: item.id, item })
  }
  return out
})
// A bolinha da mudança de etiqueta: a cor da etiqueta nova (Pós-venda, cinza).
function pontoDaEtiqueta(h: EtiquetaHistorico) {
  return etiquetaInfo(h.para)?.ponto || 'bg-muted-foreground/50'
}

function lado(m: Mensagem): 'cliente' | 'loja' | 'sistema' | 'nota' | 'mediador' | 'afiliado' {
  // Nota interna primeiro: o autor dela é `equipe`, que cairia em "loja".
  if (eNota(m)) return 'nota'
  // O mediador da plataforma na reclamação (o "Com Meli"; autor `mediador`):
  // à esquerda, com o rótulo — não é o comprador nem a loja.
  if (m.autor === 'mediador') return 'mediador'
  // O afiliado da Shopee (15/10/2026): `sistema` no servidor (fora da fila),
  // mas é gente falando — à esquerda, como o cliente, com o rótulo.
  if (m.do_afiliado) return 'afiliado'
  if (m.autor === 'sistema' || m.origem === 'sistema') return 'sistema'
  return m.autor === 'cliente' ? 'cliente' : 'loja'
}
// Como o Duoke: cliente em branco à esquerda, loja em azul-claro à direita
// (qualquer origem — quem diferencia é o rótulo em cima do balão). Cartão
// sozinho do cliente ganha fundo cinza para o cartão branco aparecer.
function balaoCls(m: Mensagem) {
  // A apagada (03/11/2026) não é erro de envio: sem o anel vermelho.
  const falhou = m.status === 'falhou' && !m.apagada ? ' ring-1 ring-red-400/80' : ''
  if (lado(m) === 'cliente' || lado(m) === 'afiliado') {
    return (soCartao(m) ? 'rounded-tl-sm bg-muted/80' : 'rounded-tl-sm border border-border/70 bg-background') + falhou
  }
  if (lado(m) === 'mediador') return 'rounded-tl-sm border border-violet-300/70 bg-violet-50 dark:border-violet-800/60 dark:bg-violet-900/25'
  return 'rounded-tr-sm bg-sky-100 dark:bg-sky-900/45' + falhou
}
function autorCls(m: Mensagem) {
  if (m.origem === 'davinci_ia') return 'text-violet-700 dark:text-violet-300'
  if (m.origem === 'davinci_humano') return 'text-emerald-700 dark:text-emerald-300'
  if (m.origem === 'davinci_auto') return 'text-sky-700 dark:text-sky-300'
  return 'text-muted-foreground'
}
const ORIGEM_HINT: Record<string, string> = {
  davinci_humano: 'enviada por alguém da equipe pelo DaVinci',
  davinci_ia: 'enviada pela IA do DaVinci',
  davinci_auto: 'mensagem automática do DaVinci (regra da conta na aba Automáticas)',
  externo: 'respondida fora do DaVinci (Duoke, central da conta, celular)',
}
function origemHint(m: Mensagem): string {
  if (respondidaNoSellerCentral(m, conversa.value?.plataforma)) {
    return 'respondida no Seller Central — a Amazon mandou a cópia por e-mail'
  }
  const sc = sellerCenterDe(conversa.value?.plataforma)
  if (sc && respondidaNoSellerCenter(m, conversa.value?.plataforma)) {
    return `respondida no ${sc.nome} — o robô do Mac mini leu de lá`
  }
  // O Duoke não lê a Magalu: por fora, é o portal (ou outro sistema da loja).
  if (respondidaNoPortalMagalu(m, conversa.value?.plataforma)) {
    return 'respondida fora do DaVinci — no Portal do Seller da Magalu (ou em outro sistema ligado à conta)'
  }
  return ORIGEM_HINT[m.origem] || ''
}
const STATUS_MSG: Record<string, { label: string; cls: string; hint: string }> = {
  enviando: { label: 'enviando…', cls: 'bg-amber-500/15 text-amber-700 dark:text-amber-300', hint: 'saindo para a plataforma agora' },
  revisar: {
    label: 'a conferir',
    cls: 'bg-amber-500/20 text-amber-800 dark:text-amber-300',
    hint: 'a plataforma não confirmou — pode ter saído. Confira na plataforma e marque se saiu; o DaVinci não tenta de novo sozinho',
  },
  falhou: { label: 'não saiu', cls: 'bg-red-500/15 text-red-700 dark:text-red-300', hint: 'a plataforma recusou — a mensagem NÃO chegou ao comprador' },
}
// A mensagem da loja APAGADA na plataforma (03/11/2026, pelo "apagar" daqui ou
// pelo "Retirar" do Duoke): o servidor grava `falhou`, mas não é envio que
// falhou — selo cinza no lugar do "não saiu", sem a frase vermelha e sem
// "tentar de novo". O texto fica visível (riscado), só para a equipe.
const SELO_APAGADA = {
  label: 'apagada — o comprador não vê mais',
  cls: 'bg-muted text-muted-foreground',
  hint: 'apagada na plataforma: o comprador deixa de ver (pode ter lido antes). O texto fica aqui só para a equipe',
}
function seloDaMsg(m: Mensagem) {
  return m.apagada ? SELO_APAGADA : STATUS_MSG[m.status]
}
// Os tipos do Zap (19/10/2026, docs/zap/desenho.md §5.4): o que o leitor do
// WhatsApp grava em `mensagem.tipo` — áudio, localização, contato, figurinha
// e botão (resposta de lista/botão ou de modelo).
const TIPO_LABEL: Record<string, string> = {
  imagem: 'imagem', video: 'vídeo', produto: 'produto', pedido: 'cartão do pedido', arquivo: 'arquivo', outro: 'conteúdo',
  audio: 'áudio', localizacao: 'localização', contato: 'contato', figurinha: 'figurinha', botao: 'botão',
}
// A mídia do cliente no Zap chega SEM link: o anexo é `{tipo, midia_id, mime,
// status: 'pendente'}` e quem guarda a nossa cópia é o baixador (Onda 3,
// §5.5). Até lá o balão diz o que é e em que pé está — "[Foto — aguardando
// download]" —, não um "imagem" solto que parece arquivo quebrado. Baixada
// (27/10/2026), o anexo ganha a URL RELATIVA da nossa cópia
// (`/api/atendimento/zap/midia/<id>`, só admin) e vira foto, player de áudio
// ou de vídeo, ou o link do documento com o nome e o tamanho. Apagada pela
// retenção de 180 dias, o registro fica e diz "mídia expirada" (decisão do
// Eduardo, 26/10/2026); apagada a pedido do cliente (LGPD, Onda 4), diz isso.
const MIDIA_ZAP_ROTULO: Record<string, string> = { imagem: 'Foto', audio: 'Áudio', video: 'Vídeo', arquivo: 'Documento', figurinha: 'Figurinha' }
const MIDIA_ZAP_ESTADO: Record<string, string> = {
  pendente: 'aguardando download',
  baixando: 'aguardando download',
  expirada: 'a mídia expirou antes de ser baixada',
  grande_demais: 'grande demais para baixar',
  falhou: 'não deu para baixar',
  apagada: 'mídia expirada (apagada depois de 180 dias)',
  apagada_a_pedido: 'apagada a pedido do cliente',
}
// Só o endereço da NOSSA cópia vale como link relativo (o resto continua só
// http/https): nada de `//outro-site` nem `javascript:` vindo de anexo.
const RE_MIDIA_ZAP = /^\/api\/atendimento\/zap\/midia\/[0-9a-f-]{36}$/i
function tamanhoLegivel(bytes: unknown): string {
  const n = typeof bytes === 'number' && Number.isFinite(bytes) && bytes >= 0 ? bytes : null
  if (n === null) return ''
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`
  return `${(n / (1024 * 1024)).toFixed(1).replace('.', ',')} MB`
}
// Só as chaves do próprio mapa (o `status`/`tipo` do anexo vêm de fora) — e
// sem o Object.hasOwn, que o Safari < 15.4 não tem.
function doMapa(mapa: Record<string, string>, chave: string): boolean {
  return Object.prototype.hasOwnProperty.call(mapa, chave)
}

// Links no texto viram clicáveis (igual Chamados, sem v-html: o texto vem da
// plataforma e é sempre renderizado como texto; só a URL vira <a>).
const RE_URL = /(https?:\/\/[^\s|]+)/g
// O assistente do ML (mediação) escreve em markdown: `**Devolução total**`.
// Vira negrito — ainda como texto (sem v-html), só o trecho entre ** muda.
const RE_NEGRITO = /\*\*([^*\n][^*]*?)\*\*/g
type Parte = { t: 'txt' | 'url' | 'b'; v: string }
function comNegrito(s: string): Parte[] {
  const out: Parte[] = []
  let ultimo = 0
  for (const m of s.matchAll(RE_NEGRITO)) {
    const i = m.index ?? 0
    if (i > ultimo) out.push({ t: 'txt', v: s.slice(ultimo, i) })
    out.push({ t: 'b', v: m[1] })
    ultimo = i + m[0].length
  }
  if (ultimo < s.length) out.push({ t: 'txt', v: s.slice(ultimo) })
  return out
}
function partesComLink(t: string | null): Parte[] {
  const s = t || ''
  const out: Parte[] = []
  let ultimo = 0
  for (const m of s.matchAll(RE_URL)) {
    const i = m.index ?? 0
    if (i > ultimo) out.push(...comNegrito(s.slice(ultimo, i)))
    out.push({ t: 'url', v: m[0] })
    ultimo = i + m[0].length
  }
  if (ultimo < s.length) out.push(...comNegrito(s.slice(ultimo)))
  return out
}
// E-mail que pode ser golpe (08/10/2026): o texto sai sem link clicável.
function partesDaMensagem(m: Mensagem): Parte[] {
  return m.email?.suspeito ? [{ t: 'txt', v: m.texto || '' }] : partesComLink(m.texto)
}

// Anexo: cada plataforma manda um formato. O cartão de pedido/produto que o
// sync preenche pela API da loja vira o cartão do Duoke; o resto, pega o que
// der (url/nome/tipo) e só aceita link http(s) — imagem vira miniatura que
// abre grande; o resto, link com o nome.
type Peca =
  | { chave: string; tipo: 'pedido'; cartao: CartaoPedido }
  | { chave: string; tipo: 'produto'; cartao: CartaoProduto }
  | { chave: string; tipo: 'imagem'; url: string; nome: string }
  | { chave: string; tipo: 'audio'; url: string; nome: string }
  | { chave: string; tipo: 'video'; url: string; nome: string }
  | { chave: string; tipo: 'documento'; url: string; nome: string; tamanho: string }
  | { chave: string; tipo: 'link'; url: string; nome: string }
  | { chave: string; tipo: 'nome'; nome: string }
// O anexo que o comprador manda no ML (28/10/2026): a leitura guarda só o
// `arquivo` (o id do anexo no ML), o nome, o tipo e o tamanho — nunca a URL,
// que expira. No pós-venda e na reclamação do ML a tela pede o arquivo à rota
// da conversa (`GET /api/atendimento/conversas/<id>/anexos/<arquivo>`), que
// busca na hora com o token da loja: foto vira miniatura que abre grande; PDF
// e o resto, o link de baixar. Erro ao carregar a foto: volta o nome.
type ContextoAnexo = { conversaId: string; plataforma: string; canal: string }
const CANAIS_ANEXO_ML = ['pos_venda', 'reclamacao']
// O mesmo formato que a rota confere (`anexo_ml.arquivo_valido`): sem barra nem `..`.
const RE_ARQUIVO_ML = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,199}$/
// O que o navegador mostra numa <img> (HEIC/HEIF não: o Chrome não abre — baixa).
const RE_IMAGEM_ML = /^image\/(jpe?g|pjpeg|png|gif|webp)$/
const RE_EXT_IMAGEM_ML = /\.(jpe?g|png|gif|webp)$/i
function urlDoAnexoMl(a: Anexo, ctx?: ContextoAnexo | null): string | null {
  if (!ctx || ctx.plataforma !== 'ml' || !CANAIS_ANEXO_ML.includes(ctx.canal) || !ctx.conversaId) return null
  const arquivo = typeof a.arquivo === 'string' ? a.arquivo : ''
  if (!RE_ARQUIVO_ML.test(arquivo) || arquivo.includes('..')) return null
  return `/api/atendimento/conversas/${encodeURIComponent(ctx.conversaId)}/anexos/${encodeURIComponent(arquivo)}`
}
// A foto/PDF que o comprador manda na AMAZON (23/11/2026): vem DENTRO do e-mail
// do Seller Central e a leitura guarda a nossa cópia no disco (`anexo_amazon`).
// O `arquivo` é "<sha256>.<ext>" (o mesmo regex do servidor) e a MESMA rota da
// conversa entrega; foto vira miniatura que abre grande, PDF o link de baixar.
// Sem a cópia (os que entraram antes, tipo fora da lista), fica o nome.
const RE_ARQUIVO_AMAZON = /^[0-9a-f]{64}\.(?:jpg|png|gif|webp|pdf)$/
function urlDoAnexoAmazon(a: Anexo, ctx?: ContextoAnexo | null): string | null {
  if (!ctx || ctx.plataforma !== 'amazon' || ctx.canal !== 'email' || !ctx.conversaId) return null
  const arquivo = typeof a.arquivo === 'string' ? a.arquivo : ''
  if (!RE_ARQUIVO_AMAZON.test(arquivo)) return null
  return `/api/atendimento/conversas/${encodeURIComponent(ctx.conversaId)}/anexos/${encodeURIComponent(arquivo)}`
}
function pecasDe(m: Mensagem, ctx?: ContextoAnexo | null): Peca[] {
  return (m.anexos || []).filter((a): a is Anexo => !!a && typeof a === 'object').map((a, i): Peca => {
    const chave = `${m.id}-${i}`
    const s = (k: string) => (typeof a[k] === 'string' ? (a[k] as string) : '')
    const tipo = (s('tipo') || s('type') || s('content_type')).toLowerCase()
    if (tipo === 'pedido') {
      const cartao = cartaoPedidoDe(a)
      if (cartao) return { chave, tipo: 'pedido', cartao }
    }
    if (tipo === 'produto') {
      const cartao = cartaoProdutoDe(a)
      if (cartao) return { chave, tipo: 'produto', cartao }
    }
    const bruta = s('url') || s('link') || s('src') || s('image_url') || s('thumb_url') || s('url_imagem')
    // Zap: a mídia que ainda não tem a nossa cópia (`midia_id` sem link).
    const midiaZap = a.midia_id !== undefined && a.midia_id !== null && a.midia_id !== ''
    const url = /^https?:\/\//i.test(bruta) ? bruta : midiaZap && RE_MIDIA_ZAP.test(bruta) ? bruta : null
    const st = s('status').toLowerCase()
    if (midiaZap && !url && doMapa(MIDIA_ZAP_ESTADO, st)) {
      const rotulo = doMapa(MIDIA_ZAP_ROTULO, tipo) ? MIDIA_ZAP_ROTULO[tipo] : 'Anexo'
      return { chave, tipo: 'nome', nome: `[${rotulo} — ${MIDIA_ZAP_ESTADO[st]}]` }
    }
    if (midiaZap && url && RE_MIDIA_ZAP.test(url)) {
      // A nossa cópia (Onda 3): o tipo do anexo diz o player.
      const rotulo = doMapa(MIDIA_ZAP_ROTULO, tipo) ? MIDIA_ZAP_ROTULO[tipo] : 'Anexo'
      if (tipo === 'audio') return { chave, tipo: 'audio', url, nome: s('nome') || rotulo }
      if (tipo === 'video') return { chave, tipo: 'video', url, nome: s('nome') || rotulo }
      if (tipo === 'arquivo') return { chave, tipo: 'documento', url, nome: s('nome') || rotulo, tamanho: tamanhoLegivel(a.tamanho) }
      if (tipo === 'imagem' || tipo === 'figurinha') return { chave, tipo: 'imagem', url, nome: s('nome') || rotulo }
    }
    // ML (pós-venda e reclamação) e Amazon (e-mail): o arquivo pela rota da conversa.
    const urlMl = url ? null : urlDoAnexoMl(a, ctx) || urlDoAnexoAmazon(a, ctx)
    if (urlMl) {
      const nomeMl = s('nome') || s('arquivo') || 'anexo'
      const foto = RE_IMAGEM_ML.test(tipo) || (!tipo.includes('/') && RE_EXT_IMAGEM_ML.test(s('arquivo')))
      if (foto) return { chave, tipo: 'imagem', url: urlMl, nome: nomeMl }
      return { chave, tipo: 'documento', url: urlMl, nome: nomeMl, tamanho: tamanhoLegivel(a.tamanho) }
    }
    // Sem nome, o tipo em português ("vídeo"), não o código cru da API ("video").
    const nome = s('nome') || s('name') || s('filename') || s('titulo') || TIPO_LABEL[tipo] || tipo || 'anexo'
    const imagem = !!url && (tipo.includes('imag') || tipo.startsWith('image') || /\.(png|jpe?g|webp|gif)(\?|$)/i.test(url))
    if (url && imagem) return { chave, tipo: 'imagem', url, nome }
    // O vídeo (19/11/2026): o que a loja manda e o do comprador (Shopee, TikTok) tocam no balão.
    if (url && (tipo === 'video' || tipo.startsWith('video/'))) return { chave, tipo: 'video', url, nome }
    if (url) return { chave, tipo: 'link', url, nome }
    return { chave, tipo: 'nome', nome }
  })
}
// Uma vez por leitura da conversa, não a cada desenho do balão — com a
// conversa (o anexo do ML vai pela rota dela).
const contextoAnexo = computed<ContextoAnexo | null>(() => {
  const c = conversa.value
  return c ? { conversaId: String(c.id), plataforma: c.plataforma, canal: c.canal } : null
})
const pecas = computed(() => {
  const mapa = new Map<string, Peca[]>()
  for (const m of detalhe.value?.mensagens || []) mapa.set(m.id, pecasDe(m, contextoAnexo.value))
  return mapa
})
function pecasDaMsg(m: Mensagem): Peca[] {
  return pecas.value.get(m.id) ?? pecasDe(m, contextoAnexo.value)
}
// A foto que não carregou (a rota do anexo do ML respondeu erro): o balão
// volta a mostrar só o nome. Por peça (`chave` = mensagem + posição).
const fotoFalhou = ref<Record<string, boolean>>({})
function temCartao(m: Mensagem) {
  return pecasDaMsg(m).some((p) => p.tipo === 'pedido' || p.tipo === 'produto')
}
function soCartao(m: Mensagem) {
  return !m.texto && temCartao(m)
}

// Foto do cliente aberta grande (Esc ou clique fora fecha).
// O vídeo do comprador na devolução do TikTok (18/11/2026) abre no mesmo visor.
const imagemAberta = ref<{ url: string; nome: string; tipo?: 'imagem' | 'video' } | null>(null)
onKeyStroke('Escape', () => { imagemAberta.value = null })
// O vídeo do visor que não carregou (25/11/2026): a frase no lugar da tela preta.
// Cada abertura começa de novo.
const visorFalhou = ref(false)
watch(imagemAberta, () => { visorFalhou.value = false })
// As fotos da avaliação (cartão e painel) abrem no mesmo visor.
function abrirImagem(i: { url: string; nome: string; tipo?: 'imagem' | 'video' }) {
  imagemAberta.value = i
}
// Acessibilidade (18/11/2026): ao abrir, o foco vai para o "fechar" do visor; ao
// fechar (Esc, clique fora ou o botão), volta para quem abriu (a miniatura).
const fecharVisorRef = ref<HTMLElement | null>(null)
let abriuVisor: HTMLElement | null = null
watch(imagemAberta, async (agora, antes) => {
  if (agora && !antes) {
    abriuVisor = (globalThis.document?.activeElement as HTMLElement | null) ?? null
    await nextTick()
    fecharVisorRef.value?.focus()
  } else if (!agora && antes) {
    abriuVisor?.focus?.()
    abriuVisor = null
  }
})
// A resposta à devolução do TikTok saiu (18/11/2026): o cartão relê o caso e a
// conversa mostra a nota interna com quem respondeu.
function aoResponderDevolucao() {
  void reclamacaoRef.value?.carregar()
  if (detalhe.value) void carregar(detalhe.value.conversa.id, true)
}

// ─── retrato do pedido, produtos e sugestões (spec Duoke 2.4) ───────────────
const pedidoMkt = computed(() => pedidoMktDe(detalhe.value))
const produtoAnuncio = computed(() => cartaoProdutoDe((detalhe.value?.produto ?? null) as Anexo | null))
// Os produtos que apareceram na conversa, para a aba Produto do painel.
const produtosConversa = computed<CartaoProduto[]>(() =>
  (detalhe.value?.mensagens || []).flatMap((m) => pecasDaMsg(m)).flatMap((p) => (p.tipo === 'produto' ? [p.cartao] : [])),
)
// O "atualizar" do painel devolve o retrato (e o cartão do anúncio) de agora.
function aoAtualizarPedido(r: { pedido_mkt: PedidoMkt | null; produto: CartaoProduto | null }) {
  const d = detalhe.value
  if (!d) return
  detalhe.value = { ...d, pedido_mkt: r.pedido_mkt ?? d.pedido_mkt ?? null, produto: r.produto ?? d.produto ?? null }
}

// ─── cliente (parte 2, P5) ──────────────────────────────────────────────────
const cliente = computed(() => clienteDe(detalhe.value))
// A mensagem que a linha do tempo mandou mostrar pisca por um instante — no
// meio de uma conversa longa, só rolar não diz qual era.
const destacadaId = ref<string | null>(null)
let tiraDestaque: ReturnType<typeof setTimeout> | null = null
onBeforeUnmount(() => { if (tiraDestaque) clearTimeout(tiraDestaque) })
function mostrarMensagem(id: string) {
  const el = rolagem.value?.querySelector<HTMLElement>(`[data-msg-id="${CSS.escape(id)}"]`)
  if (!el) return false
  let suave = true
  try {
    suave = !window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch {
    // sem matchMedia — rola suave
  }
  el.scrollIntoView({ block: 'center', behavior: suave ? 'smooth' : 'auto' })
  destacadaId.value = id
  if (tiraDestaque) clearTimeout(tiraDestaque)
  tiraDestaque = setTimeout(() => { destacadaId.value = null }, 2500)
  return true
}
// Clique num item da linha do tempo que não é o pedido desta conversa (esse
// o painel resolve sozinho). O `ref` é o id da mensagem (desta conversa), o
// id de outra conversa (a pergunta de pré-venda) ou o nº de outro pedido.
function irPara(ev: EventoCliente) {
  const ref = (ev.ref || '').trim()
  const d = detalhe.value
  if (!ref || !d) return
  // Em tela menor o painel é gaveta por cima da conversa: sai da frente.
  if (!telaLarga.value) gaveta.value = false
  if (d.mensagens.some((m) => m.id === ref)) {
    // A mensagem pode morar em outra aba (o pré-venda do chat, o mediador):
    // a aba dela vem antes de rolar até ela.
    const aba = abasDados.value?.fora_da_aba?.[ref] || abaDaConversa.value
    if (aba && aba !== abaAtiva.value) abaAtiva.value = aba
    void nextTick(() => mostrarMensagem(ref))
    return
  }
  if (ref === d.conversa.id) {
    if (abaDaConversa.value) abaAtiva.value = abaDaConversa.value
    rolarProFim()
    return
  }
  if (RE_UUID.test(ref) || ref.startsWith('ig:')) {
    emit('abrirConversa', ref)
    return
  }
  if (ev.tipo === 'pergunta' || ev.tipo === 'mensagem') {
    toasts.info('Essa conversa ainda não está no DaVinci', 'Ela aparece aqui quando a leitura da conta trouxer.')
    return
  }
  // Outro pedido do mesmo comprador: abre na Logística (outra aba), que
  // busca pelo nº da plataforma — é o mesmo link do painel "No DaVinci".
  const p = new URLSearchParams()
  if (['ml', 'shopee', 'amazon', 'tiktok'].includes(d.conversa.plataforma)) p.set('tab', d.conversa.plataforma)
  p.set('q', ref)
  window.open(`/logistica?${p.toString()}`, '_blank', 'noopener')
}
// A mensagem CITADA (17/11/2026, o dono: "no Duoke isso aparecia e dava para ver
// qual mala o cliente escolheu"): o clique no bloco em cima do balão rola até ela
// e a destaca (`mostrarMensagem`), como o "responder" do WhatsApp. Desta conversa
// mas noutra aba (o pré-venda do chat): a aba dela vem antes. Fora da página (mais
// antiga que as carregadas): o aviso diz, em vez de não fazer nada.
function irParaCitada(id: string) {
  if (!id || mostrarMensagem(id)) return
  const d = detalhe.value
  const aba = d?.mensagens.some((m) => m.id === id) ? abasDados.value?.fora_da_aba?.[id] || abaDaConversa.value : null
  if (aba && aba !== abaAtiva.value) {
    abaAtiva.value = aba
    void nextTick(() => {
      if (!mostrarMensagem(id)) avisarCitadaFora()
    })
    return
  }
  avisarCitadaFora()
}
function avisarCitadaFora() {
  toasts.info('A mensagem citada não está na tela', 'Ela é mais antiga que as mensagens carregadas aqui.')
}

// Modo observação: o Duoke responde; aqui só se lê e se avalia a IA. A API
// diz (`envio.modo_observacao`); a antiga, que não diz, cai na mesma regra
// do backend — loja em Observar ou envio desligado no servidor.
// Temu/AliExpress: sempre — o robô só lê, a resposta é no Seller Center. Vem
// antes de tudo (até do `somente_leitura`): a caixa de envio nunca aparece
// nessas lojas, e o que a IA responderia continua à mão para copiar.
const sellerCenter = computed(() => sellerCenterDe(conversa.value?.plataforma))
// Magalu: a tela da caixa (pergunta, chat ou SAC) no Portal do Seller.
const portal = computed(() => portalMagaluDe(conversa.value?.plataforma, conversa.value?.canal))
const moderacao = computed(() => passaPelaModeracao(conversa.value?.plataforma))
const observacao = computed(() => {
  const d = detalhe.value
  if (!d) return false
  // E-mail da ponte — até o da loja Temu/AliExpress (a ficha sem integração):
  // quem responde é uma pessoa, pela caixa de resposta (o e-mail sai pelo Tuta);
  // nunca o painel "o que a IA responderia" (a IA não responde e-mail, S11).
  if (ehEmail.value) return false
  if (sellerCenterDe(d.conversa.plataforma)) return true
  if (d.conversa.somente_leitura) return false
  if (typeof d.envio.modo_observacao === 'boolean') return d.envio.modo_observacao
  return d.envio.modo === 'observar' || props.flags?.envio_ativo === false
})
const sugestoes = computed<SugestaoIa[]>(() => detalhe.value?.sugestoes || [])
function quando(iso: string | null | undefined) {
  const t = iso ? new Date(iso).getTime() : NaN
  return Number.isNaN(t) ? 0 : t
}
// Correção do 👎 em curso, por id de sugestão (o AtendimentoAvaliarIa grava a
// cada tecla). Mora aqui, na conversa, e não no botão: quando o Duoke
// responde, a sugestão sai do painel e vira o cartão "A IA teria respondido"
// (outro componente) — o texto digitado ia embora com o velho. Só na memória
// da página, como os `guardados`; salvar a avaliação apaga.
const correcoes = reactive(new Map<string, CorrecaoEmCurso>())
provide(CHAVE_CORRECOES, correcoes)
function corrigindo(id: string | null | undefined) {
  return !!id && !!correcoes.get(id)?.aberto
}
// A sugestão "da vez": a mais nova ainda sem resposta real (pendente ou
// bloqueada). API antiga sem `sugestoes`: o `rascunho` pendente de sempre.
const sugestaoDaVez = computed<SugestaoIa | null>(() => {
  const abertas = sugestoes.value
    .filter((x) => !x.resposta_real && (x.status === 'pendente' || x.status === 'bloqueado'))
    .slice()
    .sort((a, b) => quando(b.created_at) - quando(a.created_at))
  if (abertas[0]) return abertas[0]
  const r = rascunho.value
  if (!r) return null
  return {
    id: r.id,
    texto: r.texto,
    categoria: r.categoria,
    confianca: r.confianca,
    status: r.status || 'pendente',
    created_at: r.created_at,
    precisa_humano: r.precisa_humano,
    validador_erros: r.validador_erros,
    avaliacao: null,
    resposta_real: null,
    do_turno_atual: r.do_turno_atual,
  }
})
// A que está no painel. Com a correção do 👎 ABERTA, ela fica no painel até a
// pessoa salvar ou fechar a caixa — mesmo que o Duoke responda (vira
// substituída) ou chegue sugestão mais nova: trocar a sugestão debaixo de quem
// está digitando tirava a caixa da tela no meio da frase. Depois, ela desce
// para o cartão "A IA teria respondido" e a da vez entra.
const noPainelId = ref<string | null>(null)
const sugestaoAtual = computed<SugestaoIa | null>(() => {
  const vez = sugestaoDaVez.value
  const presa = noPainelId.value
  if (presa && presa !== vez?.id && corrigindo(presa)) {
    const x = sugestoes.value.find((y) => y.id === presa)
    if (x) return x
  }
  return vez
})
watch(() => sugestaoAtual.value?.id ?? null, (id) => { noPainelId.value = id }, { immediate: true })
// Presa no painel com outra (mais nova) esperando a vez.
const temSugestaoMaisNova = computed(() => {
  const vez = sugestaoDaVez.value
  return !!vez && !!sugestaoAtual.value && vez.id !== sugestaoAtual.value.id
})
// Descartada sem resposta real depois: é a sugestão para a última mensagem do
// comprador, e alguém a descartou. Aparece no fim da conversa (abaixo); o
// painel não pode dizer que a IA "não sugeriu nada".
const descartadaAberta = computed(() => sugestoes.value.some((x) => x.status === 'descartado' && !x.resposta_real))
const semSugestaoMotivo = computed(() => {
  const c = conversa.value
  if (!c) return null
  const iaDesligada = !!props.flags && !props.flags.ia_ativa
  if (descartadaAberta.value) {
    const depois = iaDesligada ? 'A IA está desligada no servidor — não sugere outra.' : c.ia_pausada ? 'A IA está pausada nesta conversa.' : ''
    return `A IA sugeriu uma resposta, mas ela foi descartada — está no fim da conversa ("Sugestão da IA descartada").${depois ? ` ${depois}` : ''}`
  }
  if (iaDesligada) return ERROS.ia_desligada
  if (c.ia_pausada) return 'A IA está pausada nesta conversa.'
  if (!c.aguardando_resposta) return 'Nada esperando resposta agora — a última mensagem é da loja (ou a conversa não precisa de resposta).'
  return null
})
// "A IA teria respondido" embaixo da resposta REAL: a `resposta_real` diz o
// id da mensagem (é a primeira da loja depois do gatilho); sem id que esteja
// na tela, acha pela hora ou pelo texto. A que não achar par vai para o fim
// da conversa — não some. Sem resposta real, a que não está em destaque (no
// painel da observação ou na caixa de envio) também vai para o fim: a
// descartada, a barrada com o envio ligado, a pendente que uma mais nova
// passou — o "IA × equipe" conta com todas.
const emDestaqueId = computed(() => (observacao.value ? sugestaoAtual.value?.id : rascunho.value?.id) ?? null)
const comparacoes = computed(() => {
  const mapa = new Map<string, SugestaoIa[]>()
  const soltas: SugestaoIa[] = []
  const daLoja = (detalhe.value?.mensagens || []).filter((m) => lado(m) === 'loja')
  const destaque = emDestaqueId.value
  const ordenadas = sugestoes.value.slice().sort((a, b) => quando(a.created_at) - quando(b.created_at))
  for (const x of ordenadas) {
    // A do painel não aparece duas vezes (presa lá com a correção aberta,
    // mesmo já tendo resposta real).
    if (x.id === destaque) continue
    const rr = x.resposta_real
    if (!rr) {
      soltas.push(x)
      continue
    }
    const t = quando(rr.enviada_em)
    let alvo = rr.mensagem_id ? daLoja.find((m) => m.id === rr.mensagem_id) : undefined
    if (!alvo && t) alvo = daLoja.find((m) => Math.abs(quando(m.enviada_em) - t) < 2000)
    const texto = (rr.texto || '').trim()
    if (!alvo && texto) alvo = daLoja.find((m) => (m.texto || '').trim() === texto)
    if (alvo) mapa.set(alvo.id, [...(mapa.get(alvo.id) || []), x])
    else soltas.push(x)
  }
  return { mapa, soltas }
})
function aoAvaliar(id: string, a: AvaliacaoIa) {
  const d = detalhe.value
  if (!d?.sugestoes) return
  d.sugestoes = d.sugestoes.map((x) => (x.id === id ? { ...x, avaliacao: a } : x))
}

// ─── cabeçalho / faixas ─────────────────────────────────────────────────────
const prazo = computed(() => (conversa.value ? prazoDe(conversa.value, agora.value) : null))
const modo = computed(() => modoInfo(detalhe.value?.envio.modo))
const janela = computed(() => {
  const c = conversa.value
  // Zap: a janela de 24 h do WhatsApp, SEMPRE à mostra (neutra; âmbar só nas
  // últimas 2 h; vermelha quando fecha) — `janelaDoZap`.
  if (c?.canal === 'zap') return janelaDoZap(c.pode_enviar_ate, agora.value)
  if (!c?.pode_enviar_ate) return null
  const fim = new Date(c.pode_enviar_ate).getTime()
  if (Number.isNaN(fim)) return null
  const falta = fim - agora.value
  if (falta <= 0) return { cls: 'border-red-500/40 bg-red-500/10 text-red-700 dark:text-red-300', texto: `A janela para responder acabou em ${fmtDataHora(c.pode_enviar_ate)}.` }
  if (falta < 48 * 3600 * 1000) return { cls: 'border-amber-500/40 bg-amber-500/10 text-amber-900 dark:text-amber-200', texto: `Dá para responder até ${fmtDataHora(c.pode_enviar_ate)} (faltam ${duracao(falta / 60000)}).` }
  return null
})

// ML pergunta: cada pergunta é uma conversa (uma resposta responde aquela
// pergunta). As outras do mesmo comprador no mesmo anúncio aparecem no painel
// da direita (AtendimentoPedido), só como contexto — a tela não deduz mais
// "perguntas abertas" de `nao_lidas`, que só o sync atualiza e mandava
// responder de novo uma pergunta que já tinha resposta.

// Amazon que chegou por e-mail sem dar para saber a conta: sem loja não há
// modo nem por onde responder — alguém diz qual é a conta.
const semConta = computed(() => {
  const c = conversa.value
  return !!c && c.plataforma === 'amazon' && !c.integration_id && !c.somente_leitura
})
const contasAmazon = computed(() =>
  (props.lojas || [])
    .filter((l): l is ResumoLoja & { integration_id: string } => l.plataforma === 'amazon' && !!l.integration_id)
    .slice()
    .sort((a, b) => (a.conta || '').localeCompare(b.conta || '', 'pt-BR')),
)

// ─── e-mail (a ponte da Central de e-mail, 08/10/2026) ──────────────────────
// A conversa de e-mail da PONTE (canal `email` com o resumo do e-mail nas
// mensagens): a resposta sai pela fila da Central (o Mac envia), por clique.
// `emailResponder` = qual e-mail a caixa responde (null = o mais novo que não
// é nosso); `travaEmail` = a trava da prévia para esse e-mail ('' = pode;
// null = a prévia não veio: vale o `envio` da conversa).
const ehEmail = computed(() => ehEmailDaPonte(conversa.value, detalhe.value?.mensagens))
const emailResponder = ref<string | null>(null)
const confirmouNaoResponde = ref(false)
const travaEmail = ref<string | null>(null)
const previaEmailRef = ref<{ revalidar: (soPonte: boolean) => Promise<void> } | null>(null)
function responderEmail(id: string) {
  if (!id) return
  emailResponder.value = id
  modoCaixa.value = 'responder'
  void nextTick(() => caixa.value?.focus())
}
// O pedaço do corpo do POST /responder que é do e-mail (vazio fora dele).
function extrasDoEmail(confirmarNaoResponde: boolean) {
  if (!ehEmail.value) return {}
  return corpoDoEmail(emailResponder.value, confirmouNaoResponde.value || confirmarNaoResponde)
}
// "responder este e-mail": o da conversa aberta pela caixa de sempre; o de
// outra conversa da aba, só se é ela que responde nesta aba (a caixa da aba)
// E ela é de e-mail — o aviso da plataforma que a ponte grava na conversa
// do chat/pós-venda nunca vira "responder este e-mail" (sairia pelo chat).
function podeResponderEmail(de: string | null): boolean {
  if (!props.canEdit) return false
  // A conversa só de leitura (01/12/2026: o chamado do site para quem tem
  // Atendimento › Sites só de ver) não ganha o "Responder" nos cartões.
  if (detalhe.value?.conversa.somente_leitura) return false
  if (!de) return ehEmail.value && !respondePorOutra.value
  const r = abaAtual.value?.responde
  return respondePorOutra.value && r?.conversa_id === de && r?.canal === 'email'
}
// Trocou de aba: o e-mail escolhido era de outra conversa.
watch(abaAtiva, () => { emailResponder.value = null })

// Os CARTÕES dos e-mails da linha do tempo, por conversa (a aberta e as outras
// da aba). Relidos quando muda o número de e-mails de uma delas; a resposta
// de outra conversa (trocou no meio) não entra.
const cartoesEmail = ref<Record<string, CartoesDaConversa>>({})
const cartoesLidos = new Map<string, number>()
let geracaoCartoes = 0
async function carregarCartoesEmail(alvo: Record<string, number>) {
  const g = geracaoCartoes
  for (const [id, n] of Object.entries(alvo)) {
    if (cartoesLidos.get(id) === n) continue
    cartoesLidos.set(id, n)
    try {
      const r = await api<CartoesDaConversa>(urlDosCartoes(id))
      if (g !== geracaoCartoes) return
      cartoesEmail.value = { ...cartoesEmail.value, [id]: r }
    } catch {
      // Sem os cartões a mensagem continua lá (o texto já protegido); tenta de novo depois.
      if (g === geracaoCartoes) cartoesLidos.delete(id)
    }
  }
}
const emailsNaTela = computed(() => conversasComEmail(linhas.value, conversa.value?.id))
watch(() => JSON.stringify(emailsNaTela.value), () => { void carregarCartoesEmail(emailsNaTela.value) }, { immediate: true })
const cartaoPorEmail = computed(() => {
  const out: Record<string, CartaoEmail> = {}
  for (const r of Object.values(cartoesEmail.value)) for (const e of r?.emails || []) out[e.id] = e
  return out
})
function cartaoDe(m: Mensagem): CartaoEmail | null {
  const id = m.email?.tipo === 'recebido' ? m.email.message_id : null
  return id ? cartaoPorEmail.value[id] ?? null : null
}
// O chamado do site (RF6) que está na tela: o da conversa aberta, senão o de
// outra conversa de e-mail da aba.
const chamadoNaTela = computed<CartoesDaConversa | null>(() => {
  const propria = conversa.value?.id
  const ids = Object.keys(emailsNaTela.value)
  if (propria && !ids.includes(propria) && cartoesEmail.value[propria]?.chamado) ids.unshift(propria)
  ids.sort((a, b) => (a === propria ? -1 : b === propria ? 1 : 0))
  for (const id of ids) {
    const r = cartoesEmail.value[id]
    if (r?.chamado) return r
  }
  return null
})
// "Não agrupar": a faixa já tirou a sugestão; os cartões são relidos (a
// sugestão sumiu dos dois chamados no servidor).
function aoRecusarAgrupar() {
  cartoesLidos.clear()
  void carregarCartoesEmail(emailsNaTela.value)
}
function aoAgruparChamado(destino: string) {
  const origem = chamadoNaTela.value?.chamado?.conversa_id
  if (origem && origem === props.conversaId && destino !== origem) {
    emit('abrirConversa', destino)
    return
  }
  cartoesLidos.clear()
  if (props.conversaId) {
    void carregarAbas(props.conversaId)
    void carregar(props.conversaId, true)
  }
}

// Por que não dá para responder, em linguagem simples.
const bloqueioEnvio = computed(() => {
  const d = detalhe.value
  if (!d) return ''
  // Temu/AliExpress: a caixa nem aparece (observação); isto trava o envio
  // também por qualquer outro caminho (Ctrl+Enter, "enviar mesmo assim"). O
  // e-mail da ponte dessas lojas não: ele sai pelo Tuta (as travas do e-mail).
  if (!ehEmail.value) {
    if (sellerCenterDe(d.conversa.plataforma)) return motivoSellerCenter(d.conversa.plataforma)
  }
  if (d.conversa.somente_leitura) {
    return d.conversa.plataforma === 'instagram'
      ? 'Direct do Instagram: aqui é só leitura — responda pela caixa de entrada do Instagram.'
      : ERROS.somente_leitura
  }
  if (!props.canEdit) return AVISO_SO_LEITURA
  // Conversa da avaliação (RF8) já respondida: a caixa de baixo não manda
  // uma segunda resposta PÚBLICA (o backend do chat não confere isso).
  if (avaliacaoDaConversa.value?.respondida) return 'Esta avaliação já foi respondida — a resposta pública da loja já está no anúncio.'
  // E-mail da ponte: as travas gerais (envio desligado, conversa bloqueada,
  // resposta na fila) valem para a conversa toda; as do e-mail (suspeito,
  // vendas, sem o endereço que recebeu, caixa sem envio, Mac desconectado,
  // modo teste, "não responder"…) dependem de QUAL e-mail se responde — quem
  // diz é a prévia (o servidor confere de novo no Enviar).
  if (ehEmail.value) {
    const cod = d.envio.codigo || ''
    if (!d.envio.pode_enviar && TRAVAS_GERAIS_DO_EMAIL.has(cod)) return motivoLegivel(d.envio.motivo) || ERROS[cod] || 'O envio não está liberado para esta conversa.'
    if (travaEmail.value !== null) return travaEmail.value
    if (emailResponder.value) return 'Aguarde a prévia do e-mail escolhido antes de enviar.'
    if (d.envio.pode_enviar || CODIGOS_CONFIRMAVEIS.has(cod)) return ''
    return motivoLegivel(d.envio.motivo) || 'O envio não está liberado para esta conversa.'
  }
  if (d.envio.pode_enviar) return ''
  const codigo = d.envio.codigo || ''
  // Fila de envio (06/11/2026): com uma linha `enviando` no servidor, o detalhe vem
  // com `envio_em_andamento`. Ela é quase sempre a própria mensagem da fila: travar
  // aqui prenderia a caixa até a fila esvaziar. O backend segue como trava, e a
  // recusa temporária já cobre o envio de outra pessoa. Esta recusa é a última que o
  // backend confere, então nenhuma outra trava fica escondida por ela.
  if (codigo === 'envio_em_andamento' && filaValeNoCanal(d.conversa.canal)) return ''
  // Zap (26/10/2026): as travas que reusam um código genérico (observar, sem
  // integração, bloqueada, só pessoa) trazem a frase do NÚMERO no backend — a
  // da tela fala de "loja". As próprias do Zap têm frase em ERROS.
  if (d.conversa.canal === 'zap' && CODIGOS_ZAP_FRASE_DO_SERVIDOR.has(codigo) && d.envio.motivo) return d.envio.motivo
  // Bloqueio: a frase do backend traz o porquê do caso (janela fechou,
  // comprador bloqueou…). Nos outros, a frase simples da tela.
  if (codigo === 'conversa_bloqueada') {
    // Devolução do TikTok (18/11/2026): a conversa antiga ainda guarda o "só
    // leitura"; a decisão agora sai pelo bloco da aba Pedido.
    if (d.conversa.canal === 'reclamacao' && d.conversa.plataforma === 'tiktok') return FAIXA_DEVOLUCAO_TIKTOK
    // O motivo do ML vem cru ("blocked_by_cancelled_order"): vira frase.
    const porque = bloqueioLegivel(d.envio.motivo)
    return porque && porque !== d.envio.motivo ? `${ERROS.conversa_bloqueada.replace(/\.$/, '')}: ${porque}.` : (d.envio.motivo || ERROS.conversa_bloqueada)
  }
  // Envio desligado no servidor vem antes: escolher a conta não resolveria.
  if (codigo !== 'envio_desligado' && semConta.value) return 'Esta conversa da Amazon ainda não está ligada a uma conta. Escolha a conta acima para poder responder.'
  if (codigo && ERROS[codigo]) return ERROS[codigo]
  if (d.envio.motivo) return motivoLegivel(d.envio.motivo)
  if (d.conversa.situacao === 'bloqueada') return ERROS.conversa_bloqueada
  if (d.envio.modo === 'observar') return ERROS.canal_em_observacao
  if (props.flags && !props.flags.envio_ativo) return ERROS.envio_desligado
  return 'O envio não está liberado para esta conversa.'
})
const podeDigitar = computed(() => !!detalhe.value && !bloqueioEnvio.value)
// A faixa acima da caixa: no e-mail, a trava que veio da prévia já aparece nela (não repete).
const faixaDoBloqueio = computed(() => (ehEmail.value && travaEmail.value && bloqueioEnvio.value === travaEmail.value ? '' : bloqueioEnvio.value))
// O da API manda; sem ele (API antiga, canal novo), a cópia da tela — a
// Magalu chat/SAC tem o limite da documentação, a pergunta não tem nenhum.
// E-mail da ponte: o limite é o da resposta de e-mail, não o do canal da plataforma.
const limite = computed(() => (ehEmail.value ? LIMITE_RESPOSTA_EMAIL : 0) || detalhe.value?.envio.limite_caracteres || limiteDe(conversa.value?.plataforma ?? null, conversa.value?.canal ?? null) || 0)
// Conta como o backend conta (texto normalizado, em code points) — o
// limite é do texto que SAI, não do que está na caixa.
const tamanho = computed(() => tamanhoDoEnvio(texto.value, conversa.value?.plataforma))
const acimaDoLimite = computed(() => !!limite.value && tamanho.value > limite.value)
const lacunas = computed(() => lacunasAbertas(texto.value))
const podeEnviar = computed(() =>
  podeDigitar.value && !!tamanho.value && !acimaDoLimite.value && !lacunas.value.length && !caixaPresa.value && !incertos.has(props.conversaId))

function titulo(c: ConversaDetalhe) {
  return c.comprador_nome || (c.pedido_marketplace ? `Pedido ${c.pedido_marketplace}` : 'Comprador')
}

async function copiarTexto(t: string | null | undefined, rotulo: string) {
  if (!t) return
  if (await copiar(t)) toasts.success(`${rotulo} copiado`)
  else window.prompt(rotulo, t)
}

// ─── enviar ─────────────────────────────────────────────────────────────────
// Tudo aqui é POR CONVERSA: a pessoa pode apertar Enviar na A e ir para a B
// enquanto a plataforma demora (até 90 s). O resultado da A não pode limpar a
// caixa da B, perguntar "a sugestão estava boa?" na B nem pôr o erro da A
// embaixo da B — e o Enviar da B não fica travado pelo envio da A.
// `confirmar` = a recusa foi `conversa_mudou`: a pessoa pode, depois de ver
// o que mudou, enviar mesmo assim.
// `naoResponde` = a recusa foi o "não responder" do e-mail: o "enviar mesmo
// assim" confirma ESSE aviso (não o da conversa que mudou).
type ErroEnvio = { texto: string; motivos: string[]; confirmar?: boolean; naoResponde?: boolean }
type Sugestao = { id: string; usada: boolean }
const enviandoIds = memoriaDaFila.enviandoIds
const enviando = computed(() => enviandoIds.has(props.conversaId))
const erroEnvio = ref<ErroEnvio | null>(null)
const errosGuardados = new Map<string, ErroEnvio>()
const avaliacoesGuardadas = new Map<string, Sugestao>()
// Envio sem resposta do servidor (a rede caiu, o proxy devolveu 502/504): a
// linha pode ter sido gravada e a mensagem pode ter saído. Até a conversa
// recarregada mostrar o que houve, o Enviar dela fica travado — senão a
// pessoa aperta de novo e o comprador recebe a mesma resposta duas vezes.
type Incerto = { antes: Set<string>; texto: string; sugestao: Sugestao | null; nome: string }
const incertos = shallowReactive(new Map<string, Incerto>())
// Recusas que mudam o estado da conversa: relê para mostrar o de agora.
const RELER_APOS_RECUSA = new Set(['envio_em_andamento', 'envio_repetido', 'envio_a_conferir', 'conversa_mudou', 'canal_em_observacao', 'envio_desligado', 'conversa_bloqueada', 'sem_integracao'])

// A última mensagem que a pessoa tinha na tela ao apertar Enviar. O backend
// recusa (`conversa_mudou`) se a loja respondeu depois dela — outra pessoa,
// a IA ou o Duoke —, para o comprador não receber duas respostas. Só id de
// mensagem do banco (uuid); outro formato o backend nem aceitaria.
const RE_UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
function ultimaVista(d: Detalhe): string | null {
  const ms = [...d.mensagens].sort((a, b) => ts(a) - ts(b))
  for (let i = ms.length - 1; i >= 0; i--) if (RE_UUID.test(ms[i].id)) return ms[i].id
  return null
}

function aberta(id: string) {
  return props.conversaId === id
}
function mostrarErroEnvio(id: string, er: ErroEnvio | null) {
  if (aberta(id)) erroEnvio.value = er
  else if (er) errosGuardados.set(id, er)
  else errosGuardados.delete(id)
}
// A resposta saiu: caixa vazia. A sugestão que estava na tela já foi usada
// (ou trocada pela resposta da pessoa) — ela não pode voltar sozinha se uma
// leitura atrasada ainda a trouxer como pendente.
function limparCaixa(id: string, sugestaoId: string | null) {
  if (aberta(id)) {
    // E-mail: a próxima resposta volta para o mais novo, sem o "enviar mesmo assim".
    emailResponder.value = null
    confirmouNaoResponde.value = false
    texto.value = ''
    prefill.value = ''
    baseRascunhoId.value = null
    rejeitadaId.value = sugestaoId
    guardados.delete(id)
  } else if (sugestaoId) {
    guardados.set(id, { texto: '', prefill: '', base: null, rejeitada: sugestaoId })
  } else {
    guardados.delete(id)
  }
}
function pedirAvaliacao(id: string, s: Sugestao) {
  if (aberta(id)) {
    limparAval()
    aval.rascunhoId = s.id
    aval.usada = s.usada
  } else {
    avaliacoesGuardadas.set(id, s)
  }
}

// O que fazer com a mensagem que o envio devolveu (ou que a conversa
// recarregada mostrou, depois de um envio sem resposta).
function concluirEnvio(id: string, m: Mensagem | null | undefined, sugestao: Sugestao | null, nome: string, plataforma: string) {
  const onde = aberta(id) ? '' : ` (${nome})`
  if (m?.status === 'falhou') {
    // A plataforma recusou: NADA chegou ao comprador. A caixa fica como a
    // pessoa deixou — o texto editado e a sugestão de origem. Limpar aqui
    // fazia o próximo tique pôr de volta a sugestão ORIGINAL (a caixa vazia
    // conta como intocada), e a pessoa reenviava sem a correção dela.
    const motivo = erroDoBalao(m)
    mostrarErroEnvio(id, { texto: 'A plataforma recusou — a resposta NÃO chegou ao comprador. O texto continua na caixa.', motivos: [motivo] })
    toasts.error(`A plataforma recusou a resposta${onde}`, motivo)
    return
  }
  limparCaixa(id, sugestao?.id ?? null)
  mostrarErroEnvio(id, null)
  if (sugestao) pedirAvaliacao(id, sugestao)
  // Pelo que o envio gravou: com a Amazon na exceção do simulador, a
  // resposta dela CHEGOU ao comprador — dizer o contrário aqui é o erro caro.
  const sim = envioSimulado(m, props.flags, plataforma) ? ' (simulador: não chegou ao comprador)' : ''
  // Magalu: o "aceito" da API é a entrada na moderação, não a publicação.
  const detalheEnvio = sim || (passaPelaModeracao(plataforma) ? MODERACAO_MAGALU_ENVIADA : '')
  if (!m || m.status === 'enviada') toasts.success(`Resposta enviada${onde}`, detalheEnvio || undefined)
  else if (m.status === 'revisar') toasts.warning(`Não deu para confirmar o envio${onde}`, plataforma === 'whatsapp' ? ZAP_REVISAR.toast : 'Pode ter saído. Confira na plataforma e marque no balão se saiu — o DaVinci não tenta de novo sozinho.')
  else if (m.email?.tipo === 'resposta') toasts.info(`${AVISO_EMAIL_NA_FILA.titulo}${onde}`, AVISO_EMAIL_NA_FILA.texto)
  else toasts.info(`Resposta saindo${onde}`, 'Acompanhe o status no balão.')
}

// A conversa recarregada depois de um envio sem resposta: a linha nossa nova
// com o mesmo texto diz o que houve; sem ela, o pedido não chegou a gravar
// nada (a trava do backend grava a linha ANTES de falar com a plataforma).
function resolverIncerto(d: Detalhe) {
  const id = d.conversa.id
  const inc = incertos.get(id)
  if (!inc) return
  incertos.delete(id)
  const alvo = normalizarTexto(inc.texto, d.conversa.plataforma)
  const m = d.mensagens.find((x) =>
    !inc.antes.has(x.id) && x.autor === 'loja' && x.origem === 'davinci_humano'
    && ((x.texto || '').trim() === alvo || (x.texto || '').trim() === inc.texto))
  if (m) {
    concluirEnvio(id, m, inc.sugestao, inc.nome, d.conversa.plataforma)
    return
  }
  mostrarErroEnvio(id, { texto: 'A resposta não saiu', motivos: ['O envio não chegou ao servidor (ela não aparece na conversa). O texto continua na caixa — pode enviar de novo.'] })
}

// ─── fila de envio ──────────────────────────────────────────────────────────
// 06/11/2026, o dono: ao enviar, em vez de carregar na caixa, mostrar carregando
// na conversa, "pra poder enviar outra pra entrar na fila já". As regras puras
// estão em lib/atendimentoFilaEnvio.ts; aqui, quem fala com a API. Tudo POR
// CONVERSA, como o `enviandoIds`: a resposta da A nunca entra na B.
// Um POST por vez por conversa (o backend só aceita um em voo). `enviandoIds`
// segura a conversa enquanto o POST está no ar: é o que para o polling (e só
// então; no intervalo das recusas temporárias a tela segue relendo) e o que faz o
// texto esperar um envio de anexos em voo.
// A memória fica fora do componente (lib/atendimentoFilaMemoria.ts): a Caixa
// desmonta a conversa ao voltar para a lista, e o que já foi apertado continua
// saindo. Por isso o que é da tela passa pelas `telasDaFila`: quem anda a fila
// pode ser uma instância que já desmontou. Fechar a aba com item vivo pergunta
// antes (`beforeunload`).
const filaVale = computed(() => filaValeNoCanal(conversa.value?.canal, ehEmail.value))
// Onde a fila vale, o envio em voo não prende a caixa. Fora dela, como sempre.
const caixaPresa = computed(() => enviando.value && !filaVale.value)
const filaDaConversaParada = computed(() => filaEstaParada(props.conversaId))
// O que segura a fila, quando não é a mensagem de cima que diz (o primeiro balão mostra).
const motivoDaParada = computed(() => {
  const ret = retencoes.get(props.conversaId)
  if (ret?.tipo === 'anexo') return ret.motivo
  return ret?.tipo === 'conferir' ? MOTIVO_PARADA_A_CONFERIR : ''
})
const podeSoltarFila = computed(() => retencoes.get(props.conversaId)?.tipo === 'anexo')
function telasDe(id: string) {
  return [...telasDaFila].filter((t) => t.aberta(id))
}
function naTela(id: string) {
  return telasDe(id).some((t) => t.visivel(id))
}
function filaEstaParada(id: string) {
  return filaParada(filas.get(id) ?? []) || retencoes.has(id)
}
function fecharFilaSeVazia(id: string) {
  if (filas.get(id)?.length) return
  filas.delete(id)
  gravadasDaFila.delete(id)
  retencoes.delete(id)
  if (!telasDaFila.size && !temItemVivo(filas.values())) window.removeEventListener('beforeunload', avisoAoFechar)
}

function porNaFila(d: Detalhe, confirmar: boolean) {
  const id = d.conversa.id
  const corpo: CorpoDoItem = { texto: texto.value.trim() }
  // Reclamação do ML: a quem vai (a aba da caixa), fica no item.
  if (destinosReclamacao.value.length && destinoCaixa.value) corpo.para = destinoCaixa.value
  // Só o item que usou a sugestão leva o `rascunho_id` (a caixa limpa logo abaixo).
  if (baseRascunhoId.value && d.rascunho?.id === baseRascunhoId.value) corpo.rascunho_id = baseRascunhoId.value
  const sugestaoNaTela = d.rascunho?.texto ? d.rascunho.id : null
  const sugestao = sugestaoNaTela && sugestoesLevadas.get(id) !== sugestaoNaTela ? { id: sugestaoNaTela, usada: !!corpo.rascunho_id } : null
  if (sugestao) sugestoesLevadas.set(id, sugestao.id)
  const item = novoItem(novoNumeroDaFila(), {
    conversaId: id,
    corpo,
    sugestao,
    nome: titulo(d.conversa),
    plataforma: d.conversa.plataforma,
    antes: d.mensagens.map((x) => x.id),
    vista: ultimaVista(d),
    confirmar,
    criadoEm: new Date().toISOString(),
  })
  filas.set(id, entrarNaFila(filas.get(id) ?? [], item))
  erroEnvio.value = null
  limparCaixa(id, sugestaoNaTela)
  rolarProFim()
  void nextTick(() => caixa.value?.focus())
  void andarFila(id)
}

// A linha que o POST devolveu entra na tela no mesmo tique em que o balão sai,
// sem piscar. A leitura que partiu antes do POST responder é descartada: ela não
// tem esta linha e a apagaria da tela até a próxima leitura.
function mostrarRealNaTela(id: string, m: Mensagem) {
  const d = detalhe.value
  if (d?.conversa.id !== id) {
    // Voltou para a conversa e a leitura dela ainda não chegou: lê de novo.
    if (aberta(id)) void carregar(id, true)
    return
  }
  geracao++
  carregando.value = false
  const estavaNoFim = pertoDoFim()
  d.mensagens = d.mensagens.some((x) => x.id === m.id) ? d.mensagens.map((x) => (x.id === m.id ? m : x)) : [...d.mensagens, m]
  if (estavaNoFim) rolarProFim()
}

function falharItem(item: ItemFila, erro: ErroDoItem, opcoes: { permiteConfirmar?: boolean; realId?: string | null; podeAparecer?: boolean }, aviso: string, detalhes: string[]) {
  const id = item.conversaId
  filas.set(id, marcarFalhou(filas.get(id) ?? [], item.id, erro, opcoes))
  if (naTela(id)) {
    toasts.error(aviso, detalhes)
    return
  }
  // A conversa não está na tela: o balão com as ações espera ela abrir.
  const fim = (filas.get(id)?.length ?? 0) > 1 ? 'Ela e as seguintes não saíram. Estão esperando na conversa: abra para resolver.' : 'Ela não saiu e está esperando na conversa: abra para resolver.'
  toasts.error(aviso, [...detalhes, fim])
}

// O item terminou com a linha gravada: a resposta do POST ou, no incerto, a
// conversa relida. A mensagem pode ter vindo `falhou` (a plataforma recusou).
function concluirItem(item: ItemFila, m: Mensagem | null) {
  const id = item.conversaId
  const onde = naTela(id) ? '' : ` (${item.nome})`
  if (m?.id && RE_UUID.test(m.id)) gravadasDaFila.set(id, m.id)
  if (m?.status === 'falhou') {
    absorvidas.add(m.id)
    const motivo = erroDoBalao(m)
    falharItem(
      item,
      { texto: 'A plataforma recusou: a resposta NÃO chegou ao comprador.', motivos: motivo ? [motivo] : [] },
      { realId: m.id },
      `A plataforma recusou a resposta${onde}`,
      motivo ? [motivo] : [],
    )
    return
  }
  filas.set(id, tirarItem(filas.get(id) ?? [], item.id, m?.id))
  if (item.sugestao) (telasDe(id)[0]?.pedirAvaliacao ?? pedirAvaliacao)(id, item.sugestao)
  // A plataforma não confirmou: não dá para saber se saiu. Quem vem depois espera
  // a pessoa marcar no balão (como os anexos: "confira antes de mandar o resto").
  if (m?.status === 'revisar') {
    if (filas.get(id)?.length) retencoes.set(id, { tipo: 'conferir', mensagemId: m.id, item })
    toasts.warning(`Não deu para confirmar o envio${onde}`, item.plataforma === 'whatsapp' ? ZAP_REVISAR.toast : 'Pode ter saído. Confira na plataforma e marque no balão se saiu: o DaVinci não tenta de novo sozinho.')
    return
  }
  // Com a conversa aberta, o balão já mostra: toast só do que ele não diz.
  const sim = envioSimulado(m, props.flags, item.plataforma) ? ' (simulador: não chegou ao comprador)' : ''
  const detalheEnvio = sim || (passaPelaModeracao(item.plataforma) ? MODERACAO_MAGALU_ENVIADA : '')
  if (!m || m.status === 'enviada') {
    if (onde || detalheEnvio) toasts.success(`Resposta enviada${onde}`, detalheEnvio || undefined)
  } else if (onde) {
    toasts.info(`Resposta saindo${onde}`, 'Acompanhe o status no balão.')
  }
}

function recusarItem(item: ItemFila, e: any) {
  const id = item.conversaId
  const code = e?.data?.detail?.code
  const tipo = tipoDaFalha(code, statusDoErro(e))
  if (tipo === 'temporaria' && podeRetentar(item)) {
    // Outro envio ou a rodada do sync segurando a conversa: sem erro na tela.
    filas.set(id, marcarRetentativa(filas.get(id) ?? [], item.id))
    setTimeout(() => {
      const atuais = filas.get(id)
      if (!atuais?.some((x) => x.id === item.id)) return
      filas.set(id, voltarParaFila(atuais, item.id))
      void andarFila(id)
    }, INTERVALO_RETENTATIVA_MS)
    return
  }
  if (tipo === 'incerto') {
    // Pode ter saído: a fila para e quem decide é a conversa relida.
    filas.set(id, marcarIncerto(filas.get(id) ?? [], item.id, Date.now()))
    if (!naTela(id)) toasts.warning(`Não deu para confirmar o envio (${item.nome})`, 'Abra a conversa para ver se a resposta saiu antes de mandar de novo.')
    return
  }
  const er = erroDaApi(e, 'Não consegui enviar')
  falharItem(
    item,
    er,
    { permiteConfirmar: code === 'conversa_mudou' || CODIGOS_CONFIRMAVEIS.has(code) },
    naTela(id) ? 'Não consegui enviar' : `Não consegui enviar (${item.nome})`,
    [er.texto, ...er.motivos],
  )
}

async function andarFila(id: string) {
  if (enviandoIds.has(id) || retencoes.has(id)) return
  const itens = filas.get(id) ?? []
  const item = proximoParaSair(itens)
  if (!item) return
  filas.set(id, marcarEnviando(itens, item.id))
  enviandoIds.add(id)
  let resposta: { mensagem: Mensagem } | null = null
  let falha: { e: unknown } | null = null
  try {
    resposta = await api<{ mensagem: Mensagem }>(`/api/atendimento/conversas/${encodeURIComponent(id)}/responder`, { method: 'POST', body: corpoDeSaida(item, gravadasDaFila.get(id)) })
  } catch (e) {
    falha = { e }
  }
  enviandoIds.delete(id)
  // A pessoa saiu da conta com o POST no ar: a memória foi limpa (só isso tira da fila
  // um item `enviando`). Ele terminou no servidor, e quem entrou não vê balão, toast
  // nem pergunta dele. A fila de quem entrou pode estar esperando este POST acabar.
  if (!filas.get(id)?.some((x) => x.id === item.id)) {
    void andarFila(id)
    return
  }
  if (falha) {
    recusarItem(item, falha.e)
  } else {
    const m = resposta?.mensagem ?? null
    if (m) for (const t of telasDe(id)) t.mostrarReal(id, m)
    concluirItem(item, m)
  }
  if (!filas.get(id)?.length) {
    // A fila esvaziou: agora sim relê (e não a cada item), e mostra a aba do destino.
    fecharFilaSeVazia(id)
    await Promise.all(telasDe(id).map((t) => t.aoEsvaziar(id, item.corpo.para)))
    return
  }
  // Parou: relê para mostrar o de agora (o item incerto se resolve nessa leitura).
  if (filaEstaParada(id)) await Promise.all(telasDe(id).map((t) => t.reler(id)))
  void andarFila(id)
}
async function aoEsvaziarFila(id: string, para?: string) {
  await carregar(id, true)
  if (para) await mostrarAbaDoDestino(id, para, () => abaSegueODestino(para, destinoCaixa.value, caixaTemEscrita(texto.value, prefill.value)))
}
// O anexo ou o "tentar de novo" terminou: a fila daquela conversa anda.
watch(() => [...enviandoIds], () => {
  for (const id of filas.keys()) void andarFila(id)
})
// Saiu mensagem por outro caminho com texto esperando (anexo, "tentar de novo" da
// mensagem antiga): a próxima da fila vai com ela como "vista", senão a própria
// mensagem viraria `conversa_mudou`.
function anotarSaidaDeFora(id: string, mensagemId: string | null | undefined) {
  if (mensagemId && RE_UUID.test(mensagemId) && filas.get(id)?.length) gravadasDaFila.set(id, mensagemId)
}
// O envio de anexos terminou com texto esperando. Saiu tudo: segue. Não saiu: o
// texto para, porque "segue a foto" sem a foto chegaria errado ao comprador. A
// pessoa reenvia o anexo (a fila anda quando ele sair) ou manda o texto mesmo assim.
function fimDoEnvioDeAnexos(id: string, vista: string | null, resultado: { previstos: number; saidos: number; restantes: number }) {
  anotarSaidaDeFora(id, vista)
  if (!filas.get(id)?.length) return
  if (!anexosDeixamSeguir(resultado)) retencoes.set(id, { tipo: 'anexo', motivo: MOTIVO_ANEXO_NAO_SAIU })
  else if (retencoes.get(id)?.tipo === 'anexo') retencoes.delete(id)
}
function soltarFila(id: string) {
  if (retencoes.get(id)?.tipo !== 'anexo') return
  retencoes.delete(id)
  void andarFila(id)
}

// Cada conversa relida: o que ela diz sobre a fila.
function resolverFilaNaLeitura(d: Detalhe) {
  const id = d.conversa.id
  if (!filas.has(id)) return
  // A resposta "a conferir" foi marcada. Saiu: a fila segue. Não saiu: o item volta
  // para a frente, vermelho e com as ações dele, porque a seguinte não sai sem a
  // pessoa decidir o que fazer com esta.
  const ret = retencoes.get(id)
  if (ret?.tipo === 'conferir') {
    const conferida = conferidaNaLeitura(ret.mensagemId, d.mensagens)
    if (conferida !== 'fica') retencoes.delete(id)
    if (conferida === 'nao_saiu') {
      absorvidas.add(ret.mensagemId)
      filas.set(id, devolverComoFalhou(filas.get(id) ?? [], ret.item, { texto: 'Esta resposta NÃO chegou ao comprador (marcada na conferência).', motivos: [] }, ret.mensagemId))
    }
  }
  // Sem resposta do servidor: a mesma regra do `resolverIncerto`. Achou a linha com
  // resultado, sai da fila e segue; com a linha ainda `enviando`, espera. Não achou,
  // vira "não saiu", com o "Tentar de novo" da pessoa, e continua de olho: a linha
  // pode aparecer na leitura seguinte. Nunca reenvia sozinho.
  const item = filas.get(id)?.find((x) => x.estado === 'incerto' || (x.estado === 'falhou' && x.podeAparecer))
  if (item) {
    const decisao = decidirPelaLeitura(item, d.mensagens, normalizarTexto, Date.now())
    if (decisao.acao === 'concluir') {
      concluirItem(item, decisao.m)
    } else if (decisao.acao === 'esperar') {
      if (item.estado === 'falhou') filas.set(id, marcarIncerto(filas.get(id) ?? [], item.id, Date.now()))
    } else if (decisao.acao === 'presa') {
      const motivos = ['O envio ficou preso no servidor. Confira na plataforma antes de tentar de novo: se ela saiu, o comprador recebe duas vezes.']
      falharItem(item, { texto: 'Não deu para saber se esta resposta saiu', motivos }, { realId: decisao.m.id }, 'Não deu para saber se a resposta saiu', motivos)
    } else if (item.estado === 'incerto') {
      const motivos = ['O envio não chegou ao servidor (ela não aparece na conversa). Pode tentar de novo.']
      falharItem(item, { texto: 'A resposta não saiu', motivos }, { podeAparecer: true }, 'A resposta não saiu', motivos)
    }
  }
  fecharFilaSeVazia(id)
  void andarFila(id)
}

// As ações do balão. Resolvido, a fila anda sozinha.
function aindaFalhado(item: ItemFila) {
  return !!filas.get(item.conversaId)?.some((x) => x.id === item.id && x.estado === 'falhou')
}
function tentarItemDeNovo(item: ItemFila) {
  if (!aindaFalhado(item)) return
  filas.set(item.conversaId, paraNovaTentativa(filas.get(item.conversaId) ?? [], item.id))
  void andarFila(item.conversaId)
}
function largarItem(item: ItemFila) {
  const id = item.conversaId
  filas.set(id, descartarDaFila(filas.get(id) ?? [], item.id))
  if (item.sugestao) sugestoesLevadas.delete(id)
  fecharFilaSeVazia(id)
  void andarFila(id)
}
// O que não saiu, o lugar guardado pelo "Editar" e o que espera numa fila parada:
// dá para tirar o que vem atrás antes de resolver a primeira, sem a ordem se inverter.
function descartarItem(item: ItemFila) {
  const atual = filas.get(item.conversaId)?.find((x) => x.id === item.id)
  if (!atual) return
  if (atual.estado === 'falhou' || atual.estado === 'editando' || (atual.estado === 'na_fila' && filaEstaParada(item.conversaId))) largarItem(item)
}
// Põe o texto na caixa. Com texto escrito, acrescenta numa linha nova (nunca apaga o
// que a pessoa escreveu); com a caixa vazia ou só a sugestão intocada, a sugestão
// que o item usou volta a contar para o envio.
// Com mensagem esperando atrás, o item fica guardando o lugar (`editando`): a fila
// segue parada até o texto sair de novo ou a pessoa descartar. A segunda não sai
// antes da primeira corrigida.
function editarItem(item: ItemFila) {
  if (!aindaFalhado(item)) return
  const id = item.conversaId
  const d = detalhe.value
  const escrita = caixaTemEscrita(texto.value, prefill.value)
  if (editarMudariaDestino(item, destinoCaixa.value, escrita)) {
    toasts.warning('A caixa tem um texto para o outro destino', 'Envie ou apague esse texto antes de editar esta mensagem: os dois juntos iriam para um destino só.')
    return
  }
  texto.value = textoAoEditar(texto.value, prefill.value, item.texto)
  if (!escrita) {
    if (baseRascunhoId.value) rejeitadaId.value = baseRascunhoId.value
    prefill.value = ''
    baseRascunhoId.value = item.corpo.rascunho_id && d?.rascunho?.id === item.corpo.rascunho_id ? item.corpo.rascunho_id : null
  }
  if (item.corpo.para && destinosReclamacao.value.some((x) => x.chave === item.corpo.para)) destinoCaixa.value = item.corpo.para
  modoCaixa.value = 'responder'
  void nextTick(() => caixa.value?.focus())
  if ((filas.get(id)?.length ?? 0) > 1) {
    filas.set(id, marcarEditando(filas.get(id) ?? [], item.id))
    if (item.sugestao) sugestoesLevadas.delete(id)
    return
  }
  largarItem(item)
}

// Esta instância na lista das telas da fila. Ao montar, retoma o que ficou parado
// esperando alguém (um "tentar de novo" que terminou com a conversa desmontada).
const estaTela: TelaDaFila<Mensagem> = {
  aberta,
  visivel: (id) => aberta(id) && props.ativa !== false,
  mostrarReal: mostrarRealNaTela,
  pedirAvaliacao,
  reler: (id) => carregar(id, true),
  aoEsvaziar: aoEsvaziarFila,
}
onMounted(() => {
  telasDaFila.add(estaTela)
  window.addEventListener('beforeunload', avisoAoFechar)
  for (const id of filas.keys()) void andarFila(id)
})
onBeforeUnmount(() => {
  telasDaFila.delete(estaTela)
  if (!telasDaFila.size && !temItemVivo(filas.values())) window.removeEventListener('beforeunload', avisoAoFechar)
})

// `opcoes` (e não um booleano solto) porque o @click passa o evento como
// primeiro argumento — um evento não pode virar "confirmar".
async function enviar(opcoes?: { confirmar?: boolean; confirmarNaoResponde?: boolean }) {
  const d = detalhe.value
  if (!d || !podeEnviar.value) {
    if (d && lacunas.value.length) erroEnvio.value = { texto: `Troque ${lacunas.value.join(', ')} pelo dado antes de enviar.`, motivos: [] }
    return
  }
  // Conversa da avaliação (RF8): a caixa de baixo publica no ANÚNCIO — a
  // mesma pergunta do cartão, por qualquer caminho (botão, Ctrl+Enter,
  // "enviar mesmo assim", sugestão da IA usada). Desistiu: nada sai, o texto fica.
  if (!confirmaSePublica(d.conversa.canal, texto.value.trim())) return
  // Chat, pós-venda, reclamação e Zap: entra na fila e a caixa fica livre.
  if (filaVale.value) {
    porNaFila(d, opcoes?.confirmar === true)
    return
  }
  const id = d.conversa.id
  const nome = titulo(d.conversa)
  const body: { texto: string; rascunho_id?: string; ultima_vista_id?: string; confirmar?: boolean; mail_message_id?: string; confirmar_nao_responde?: boolean; para?: string } = { texto: texto.value.trim() }
  // Reclamação do ML: a quem vai (a aba da caixa).
  if (destinosReclamacao.value.length && destinoCaixa.value) body.para = destinoCaixa.value
  if (baseRascunhoId.value && d.rascunho?.id === baseRascunhoId.value) body.rascunho_id = baseRascunhoId.value
  const vista = ultimaVista(d)
  if (vista) body.ultima_vista_id = vista
  if (opcoes?.confirmar === true) body.confirmar = true
  // E-mail da ponte: qual e-mail responder e o "enviar mesmo assim" do "não responder".
  Object.assign(body, extrasDoEmail(opcoes?.confirmarNaoResponde === true))
  // Depois do envio a pergunta "a sugestão estava boa?" é sobre a sugestão
  // que estava na tela — usada (foi como rascunho_id) ou não.
  const sugestao: Sugestao | null = d.rascunho?.texto ? { id: d.rascunho.id, usada: !!body.rascunho_id } : null
  const antes = new Set(d.mensagens.map((x) => x.id))
  enviandoIds.add(id)
  erroEnvio.value = null
  try {
    const r = await api<{ mensagem: Mensagem }>(`/api/atendimento/conversas/${encodeURIComponent(id)}/responder`, { method: 'POST', body })
    const m = r?.mensagem
    if (m && detalhe.value?.conversa.id === id && !detalhe.value.mensagens.some((x) => x.id === m.id)) {
      detalhe.value.mensagens = [...detalhe.value.mensagens, m]
      rolarProFim()
    }
    concluirEnvio(id, m, sugestao, nome, d.conversa.plataforma)
    // Só relê a conversa que continua aberta: reler a A com a B na tela
    // descartava o carregamento da B (a geração é uma só).
    if (aberta(id)) await carregar(id, true)
    if (body.para && m?.status !== 'falhou') await mostrarAbaDoDestino(id, body.para)
  } catch (e: any) {
    const code = e?.data?.detail?.code
    const st = statusDoErro(e)
    if (!code && (!st || st >= 500)) {
      // Sem resposta que diga o que houve: pode ter saído.
      incertos.set(id, { antes, texto: body.texto, sugestao, nome })
      mostrarErroEnvio(id, {
        texto: 'Não deu para confirmar o envio — pode ter saído.',
        motivos: ['Não envie de novo ainda: assim que a conversa atualizar, a tela mostra se a resposta saiu (o Enviar fica travado até lá).'],
      })
      if (aberta(id)) await carregar(id, true)
      else toasts.warning(`Não deu para confirmar o envio (${nome})`, 'Abra a conversa para ver se a resposta saiu antes de mandar de novo.')
      return
    }
    const er: ErroEnvio = {
      ...erroDaApi(e, 'Não consegui enviar'),
      confirmar: code === 'conversa_mudou' || CODIGOS_CONFIRMAVEIS.has(code),
      naoResponde: CODIGOS_CONFIRMAVEIS.has(code),
    }
    mostrarErroEnvio(id, er)
    if (!aberta(id)) toasts.error(`Não consegui enviar (${nome})`, [er.texto, ...er.motivos])
    else if (RELER_APOS_RECUSA.has(code)) await carregar(id, true)
  } finally {
    enviandoIds.delete(id)
  }
}
// Só a conversa `avaliacao` pergunta (resposta pública); o chat segue direto.
function confirmaSePublica(canal: string | null | undefined, t: string): boolean {
  if (canal !== 'avaliacao') return true
  return confirm(perguntaRespostaPublica(avaliacoesDados.value?.aviso, t))
}
// Enter envia e Shift+Enter quebra a linha (03/11/2026, o Eduardo: "enter devia
// enviar e shift enter pular como é o padrão"); Ctrl/Cmd+Enter continua enviando.
// Caixa vazia ou envio travado: o `enviar()` não manda nada (`podeEnviar`); os
// anexos (fotos, NF) saem pelo botão deles, como antes. No e-mail (parágrafos)
// o Enter só quebra a linha e quem envia é o Ctrl+Enter, como antes.
function aoTeclar(e: KeyboardEvent) {
  if (atalhoAberto.value && !e.isComposing && teclaDoAtalho(e)) return
  if (e.key !== 'Enter' || e.isComposing || e.shiftKey || e.altKey) return
  if (e.ctrlKey || e.metaKey || !ehEmail.value) {
    e.preventDefault()
    void enviar()
  }
}
const dicaDoEnvio = computed(() => (ehEmail.value ? 'Ctrl+Enter envia' : 'Enter envia · Shift+Enter quebra linha'))

// ─── ações da conversa (PATCH) ──────────────────────────────────────────────
// Por conversa, como o envio: a ação da A não trava os botões da B.
const acoes = reactive(new Map<string, string>())
const acao = computed(() => acoes.get(props.conversaId) ?? null)
// Recusas que mudam o que a tela mostra: relê. `chegou_mensagem` (16/11/2026) =
// o "Não precisa de resposta" chegou depois de uma mensagem nova do comprador
// (o `ate` do corpo): a frase do servidor vai no aviso e a mensagem aparece.
const RELER_APOS_PATCH = new Set([CODIGO_CHEGOU_MENSAGEM])
// true = salvou (a resposta chegou); false = não foi (ou recusou, com o aviso).
async function patch(body: Record<string, unknown>, chave: string, ok?: string): Promise<boolean> {
  const d = detalhe.value
  if (!d || acao.value) return false
  const id = d.conversa.id
  acoes.set(id, chave)
  try {
    const r = await api<unknown>(`/api/atendimento/conversas/${encodeURIComponent(id)}`, { method: 'PATCH', body })
    const c = comoObjeto<ConversaDetalhe>(r, 'conversa')
    if (c && detalhe.value?.conversa.id === c.id) {
      detalhe.value.conversa = { ...detalhe.value.conversa, ...c }
      emit('mudou', detalhe.value.conversa)
    } else if (c) {
      // A pessoa já está em outra conversa: a linha da lista acompanha mesmo assim.
      emit('mudou', c)
    }
    if (ok) toasts.success(aberta(id) ? ok : `${ok} (${titulo(d.conversa)})`)
    if (aberta(id)) await carregar(id, true)
    return true
  } catch (e: any) {
    const er = erroDaApi(e, 'Não consegui salvar')
    toasts.error(er.texto, er.motivos)
    if (RELER_APOS_PATCH.has(e?.data?.detail?.code) && aberta(id)) await carregar(id, true)
    return false
  } finally {
    acoes.delete(id)
  }
}

const atribuidaAMim = computed(() => !!props.meuId && conversa.value?.atribuido_a === props.meuId)
function atribuir() {
  const c = conversa.value
  if (!c || !props.meuId) return
  if (atribuidaAMim.value) return patch({ atribuido_a: null }, 'atribuir', 'Conversa solta — volta para a fila de todos')
  if (c.atribuido_a && !confirm(`Esta conversa está com ${c.atribuido_a_nome || 'outra pessoa'}. Assumir mesmo assim?`)) return
  // Atribuída a alguém, a IA sugere mas não responde sozinha (14/10/2026).
  return patch({ atribuido_a: props.meuId }, 'atribuir', 'Conversa atribuída a você — a IA não responde sozinha aqui')
}
function pausarIa() {
  const c = conversa.value
  if (!c) return
  return patch({ ia_pausada: !c.ia_pausada }, 'ia', c.ia_pausada ? 'IA volta a sugerir nesta conversa' : 'IA pausada nesta conversa')
}
// Fechar sempre confirma: o botão fica ao lado de ícones de painel, e fechar
// tira a conversa da fila de todos.
function fecharOuReabrir() {
  const c = conversa.value
  if (!c) return
  if (c.situacao === 'fechada') return patch({ situacao: 'aberta' }, 'fechar', 'Conversa reaberta')
  const aviso = c.aguardando_resposta
    ? 'O comprador ainda está esperando resposta. Fechar mesmo assim?'
    : 'Fechar esta conversa?'
  if (!confirm(`${aviso}\n\nA conversa sai da fila; se o comprador escrever de novo, ela volta. Dá para reabrir em "Fechadas".`)) return
  // O `ate` (16/11/2026): o corte do Fechar para no que a tela mostrava — a
  // mensagem que chegou e a tela ainda não releu (ou chegou durante o confirm)
  // continua contando quando a conversa reabrir. A string como veio da API.
  const ate = detalhe.value?.visto_ate
  return patch({ situacao: 'fechada', ...(ate ? { ate } : {}) }, 'fechar', 'Conversa fechada')
}
// ─── "Não precisa de resposta" ───────────────────────────────────────────────
// DO LADO DO ENVIAR (16/11/2026) — o dono: "a notificacao agr so vai sair se
// responder no chat ou se clicar em um botao n precisa de resposta q bota do
// lado do enviar msg ali". Abrir a conversa do número não apaga mais a bolinha
// (lib/atendimentoLida.ts); este botão é a outra saída, além de responder. Um
// clique, sem confirm: desfaz com "Precisa de resposta" (a bolinha volta). Só a
// reclamação do ML pergunta antes (o prazo do ML continua correndo). O PATCH
// leva `ate` = até onde a tela mostrava: se o comprador escreveu depois, o
// servidor recusa (409 `chegou_mensagem`), o aviso diz e a conversa é relida
// (`patch`). A sugestão da IA que ninguém mexeu sai da caixa — um Enter a
// mandaria. Quem vê, onde e quando: `mostraNaoPrecisa` (a lib) e
// `naoPrecisaNoRodape`. Fica na linha do Enviar e, sem Enviar (a observação:
// loja em Observar, envio desligado, Temu/AliExpress), embaixo do painel "O que
// a IA responderia". O comentário das redes (fora do número, sem Enviar)
// continua com o dele no cabeçalho (`naoPrecisa`).
// Amazon: mensagem que não pede resposta ("obrigado", aviso automático) conta
// como atrasada se ninguém clicar "Não é necessária resposta" no Seller
// Central. Por e-mail esse botão não existe; o que existe é o link "Solucionar
// o caso" do rodapé (`amazon.semResposta`). Com ele, o "Não precisa de
// resposta" abre um balão com o link de verdade: o clique abre a Amazon numa
// aba nova E faz o PATCH daqui. Tem de ser um <a target=_blank> clicado pela
// pessoa — um window.open depois de um confirm() cai no bloqueador de pop-up se
// ela demorar para confirmar. Sem o link, marca aqui e lembra de marcar lá (o
// aviso e a faixa "Marcada como…").
const amazon = computed(() => linksAmazon(conversa.value))
// UM balão só (o do rodapé, `naoPrecisaComBalao`): o cabeçalho não tem mais o da Amazon.
const balaoNaoPrecisa = ref(false)
const naoPrecisaNoRodape = computed(() =>
  modoCaixa.value === 'responder'
  && mostraNaoPrecisa(conversa.value, { podeMexer: props.canEdit, respondePorOutra: respondePorOutra.value, ehEmail: ehEmail.value }))
const naoPrecisaComBalao = computed(() =>
  naoPrecisaNoRodape.value && conversa.value?.plataforma === 'amazon' && !!amazon.value.semResposta && !conversa.value?.sem_resposta_necessaria)
// O "Não lida" do cabeçalho some na conversa do NÚMERO (16/11/2026): abrir
// não apaga mais a bolinha, e ali ele só desfaria o corte do "Não precisa de
// resposta" (as falas dispensadas voltariam para todos). Quem traz a bolinha
// de volta é o "Precisa de resposta" do rodapé. No e-mail (fora do número), fica.
const naoLidaVisivel = computed(() => {
  const c = conversa.value
  return !!c && !c.somente_leitura && typeof c.numero_duoke !== 'number'
})
const tituloNaoPrecisa = computed(() => {
  const c = conversa.value
  if (c?.sem_resposta_necessaria) return 'Precisa de resposta: desfaz o "não precisa" — a conversa volta para a fila e a notificação volta'
  if (naoPrecisaComBalao.value) return `${TITULO_NAO_PRECISA}. O balão também abre a Amazon para marcar o caso como resolvido ("Não é necessária resposta").`
  if (c?.plataforma === 'amazon') return `${TITULO_NAO_PRECISA}. Marque também "Não é necessária resposta" no Seller Central.`
  if (perguntaNaoPrecisa(c)) return `${TITULO_NAO_PRECISA}. O prazo do Mercado Livre continua correndo.`
  return TITULO_NAO_PRECISA
})
// Marcou: a sugestão intocada (o texto É o que a tela pôs) sai da caixa — na
// conversa aberta ou na guardada, se a pessoa já trocou. O que ela escreveu fica.
function tirarSugestaoIntocada(id: string) {
  if (aberta(id)) {
    if (texto.value && texto.value === prefill.value) {
      texto.value = ''
      prefill.value = ''
    }
    return
  }
  const g = guardados.get(id)
  if (g && g.texto && g.texto === g.prefill) guardados.set(id, { texto: '', prefill: '', base: null, rejeitada: g.base ?? g.rejeitada })
}
async function marcarNaoPrecisa(ok: string) {
  const d = detalhe.value
  if (!d) return
  const id = d.conversa.id
  if (await patch(corpoNaoPrecisa(true, d.visto_ate), 'nao_precisa', ok)) tirarSugestaoIntocada(id)
}
// O botão do rodapé (e o da observação): marca ou desfaz.
function naoPrecisaDoRodape() {
  const c = conversa.value
  if (!c || acao.value) return
  if (c.sem_resposta_necessaria) return patch(corpoNaoPrecisa(false), 'nao_precisa', 'Voltou para a fila: precisa de resposta')
  const pergunta = perguntaNaoPrecisa(c)
  if (pergunta && !confirm(pergunta)) return
  return marcarNaoPrecisa(c.plataforma === 'amazon' ? 'Marcada: não precisa de resposta — marque também no Seller Central' : 'Marcada: não precisa de resposta')
}
// O <a> do balão segue o caminho normal do navegador (abre a Amazon); aqui só
// a parte do DaVinci. Se o PATCH falhar, a aba da Amazon já abriu: o erro
// aparece e o "só marcar aqui" tenta de novo sem abrir outra aba.
function naoPrecisaComLink() {
  balaoNaoPrecisa.value = false
  return marcarNaoPrecisa('Marcada: não precisa de resposta — confira na aba da Amazon')
}
// O balão já foi a confirmação: sem segundo confirm().
function naoPrecisaSoAqui() {
  balaoNaoPrecisa.value = false
  return marcarNaoPrecisa('Marcada: não precisa de resposta — marque também no Seller Central')
}
// Comentário/menção das redes (RF7): elogio, emoji — não pede resposta; a
// conversa continua no Mídia, só sai do "Falta responder". O botão do
// cabeçalho, com o confirm de sempre (fora do número: sem `ate`).
function naoPrecisa() {
  const c = conversa.value
  if (!c) return
  const marcar = !c.sem_resposta_necessaria
  const aviso = 'A conversa sai da fila de aguardando (continua na lista e no filtro Mídia). Nada é publicado na rede.'
  if (marcar && !confirm(`Marcar como "não precisa de resposta"?\n\n${aviso}`)) return
  return patch({ sem_resposta_necessaria: marcar }, 'nao_precisa', marcar ? 'Marcada: não precisa de resposta' : 'Voltou para a fila')
}

// Amazon sem conta: a pessoa diz de qual conta é (as integrações Amazon do
// /resumo). A partir daí a conversa entra no modo daquela loja.
const contaEscolhida = ref('')
async function escolherConta() {
  const iid = contaEscolhida.value
  const loja = contasAmazon.value.find((l) => l.integration_id === iid)
  if (!iid || !loja) return
  if (!confirm(`Esta conversa é da conta Amazon "${loja.conta || 'sem nome'}"?\n\nAs respostas passam a sair por essa conta, no modo dela.`)) {
    contaEscolhida.value = ''
    return
  }
  await patch({ integration_id: iid }, 'conta', `Conversa ligada à conta ${loja.conta || 'Amazon'}`)
  contaEscolhida.value = ''
}

// ─── resposta sem confirmação: saiu ou não saiu? ────────────────────────────
// A plataforma não confirmou (status `revisar`): só quem olha na plataforma
// sabe. "Saiu" tira da fila de conferência; "Não saiu" libera responder de
// novo — é o único jeito de uma resposta "a conferir" virar reenvio, sempre
// por decisão de uma pessoa.
const conferindo = ref<string | null>(null)
async function conferir(m: Mensagem, saiu: boolean) {
  const d = detalhe.value
  if (!d || conferindo.value) return
  if (!saiu && !confirm('Marcar que esta resposta NÃO chegou ao comprador?\n\nConfira na plataforma antes: se ela saiu e alguém mandar de novo, o comprador recebe duas vezes.')) return
  const id = d.conversa.id
  conferindo.value = m.id
  try {
    const r = await api<unknown>(`/api/atendimento/mensagens/${encodeURIComponent(m.id)}/conferir`, { method: 'POST', body: { saiu } })
    const nova = comoObjeto<Mensagem>(r, 'mensagem')
    if (nova && detalhe.value?.conversa.id === id) {
      detalhe.value.mensagens = detalhe.value.mensagens.map((x) => (x.id === nova.id ? { ...x, ...nova } : x))
    }
    // A resposta traz a conversa (sem o "a conferir"): a linha da lista e o
    // contador acompanham mesmo se a pessoa já trocou de conversa.
    const c = comoObjeto<ConversaDetalhe>(r, 'conversa')
    if (c) emit('mudou', c)
    toasts.success(saiu ? 'Marcada: a resposta chegou ao comprador' : 'Marcada: a resposta não saiu', saiu ? undefined : 'Dá para responder de novo.')
    if (aberta(id)) await carregar(id, true)
  } catch (e: any) {
    const er = erroDaApi(e, 'Não consegui marcar')
    toasts.error(er.texto, er.motivos)
    if (aberta(id)) await carregar(id, true)
  } finally {
    conferindo.value = null
  }
}

// ─── sugestão da IA: gerar, descartar, avaliar ──────────────────────────────
const gerandoIds = reactive(new Set<string>())
const gerando = computed(() => gerandoIds.has(props.conversaId))
// Fechada/bloqueada: o backend não gera (e o botão só levaria a um "não
// sugeriu nada" sem explicação). No Zap a IA não entra (nem sugere, nem
// envia — premissa P8 de docs/zap/desenho.md): o backend recusaria. Nem no
// chat de AFILIADO da Shopee (29/10/2026): lá só a pessoa responde.
const podeSugerir = computed(() => {
  const c = conversa.value
  return !!c && c.canal !== 'zap' && !c.afiliado && canAvaliar.value && !c.somente_leitura && !c.ia_pausada && c.situacao !== 'fechada' && c.situacao !== 'bloqueada'
    && props.flags?.ia_ativa !== false && !rascunho.value
})
// Por que não veio sugestão, quando a API diz (`motivo`). Sem motivo, a frase
// não culpa a conversa: pode ser falha do provedor ou configuração.
const SEM_SUGESTAO: Record<string, string> = {
  sem_chave: 'A IA não está configurada no servidor (falta a chave do provedor) — avise o admin.',
  provedor_falhou: 'O provedor da IA não respondeu agora — tente de novo em instantes.',
  conversa_fechada: 'Conversa fechada: a IA não sugere aqui.',
  conversa_bloqueada: 'A plataforma não deixa mais responder esta conversa.',
  ia_pausada: 'A IA está pausada nesta conversa.',
  sem_mensagem_do_cliente: 'Não há mensagem do comprador para responder.',
}
async function sugerir() {
  const d = detalhe.value
  if (!d || gerando.value) return
  const id = d.conversa.id
  gerandoIds.add(id)
  try {
    const r = await api<{ rascunho: Rascunho | null; motivo?: string | null }>(`/api/atendimento/conversas/${encodeURIComponent(id)}/rascunho`, { method: 'POST' })
    const onde = aberta(id) ? '' : ` (${titulo(d.conversa)})`
    if (!r?.rascunho) {
      const mot = r?.motivo || ''
      toasts.info(`A IA não sugeriu nada${onde}`, SEM_SUGESTAO[mot] || motivoLegivel(mot) || 'Pode ter sido falha passageira do provedor da IA — tente de novo em instantes. Se repetir, responda você.')
    } else if (!r.rascunho.texto || (r.rascunho.status && r.rascunho.status !== 'pendente')) {
      // Bloqueada: sem texto, ou com texto que uma regra SÓ da IA barrou
      // (prazo, valor, frete grátis inventado). Esse texto fica só para
      // auditoria — na caixa, sairia num clique. O porquê vai no aviso.
      toasts.warning(`A IA não chegou a uma resposta que possa sair${onde}`, [r.rascunho.motivo || '', ...(r.rascunho.validador_erros || [])].filter(Boolean))
    } else if (aberta(id) && detalhe.value?.conversa.id === id) {
      detalhe.value.rascunho = r.rascunho
      aplicarRascunho(r.rascunho, true)
    }
    // Fora da conversa, a sugestão entra na caixa quando a pessoa voltar
    // (o carregamento aplica se a caixa estiver intocada).
    if (aberta(id)) await carregar(id, true)
  } catch (e: any) {
    const er = erroDaApi(e, 'Não consegui pedir a sugestão')
    toasts.error(er.texto, er.motivos)
  } finally {
    gerandoIds.delete(id)
  }
}

const MOTIVOS_DESCARTE = ['informação errada', 'não respondeu o que o cliente perguntou', 'tom inadequado', 'assunto para pessoa', 'cliente já foi atendido']
// O mesmo limite do backend (DescartarIn): o campo não deixa passar, em vez de o
// 422 voltar depois.
const MAX_MOTIVO = 2000
// `salvando` = id da sugestão sendo descartada.
const descarte = reactive({ aberto: false, motivo: '', salvando: null as string | null })
async function confirmarDescarte() {
  const r = rascunho.value
  const d = detalhe.value
  if (!r || !d || !descarte.motivo.trim() || descarte.salvando) return
  const id = d.conversa.id
  descarte.salvando = r.id
  try {
    await api(`/api/atendimento/rascunhos/${encodeURIComponent(r.id)}/descartar`, { method: 'POST', body: { motivo: descarte.motivo.trim() } })
    if (aberta(id)) {
      if (baseRascunhoId.value === r.id) {
        if (texto.value === prefill.value) {
          texto.value = ''
          prefill.value = ''
        }
        baseRascunhoId.value = null
      }
      if (detalhe.value?.rascunho?.id === r.id) detalhe.value.rascunho = null
      descarte.aberto = false
      descarte.motivo = ''
    } else {
      // Trocou de conversa no meio: acerta o que ficou guardado daquela.
      const g = guardados.get(id)
      if (g?.base === r.id) {
        if (g.texto === g.prefill) guardados.delete(id)
        else guardados.set(id, { ...g, base: null })
      }
    }
    toasts.success('Sugestão descartada', 'O motivo fica guardado para a IA aprender.')
    if (aberta(id)) await carregar(id, true)
  } catch (e: any) {
    const er = erroDaApi(e, 'Não consegui descartar')
    toasts.error(er.texto, er.motivos)
  } finally {
    descarte.salvando = null
  }
}

// ✓/✗ na sugestão DEPOIS do fato (mesmo gesto da IA de Chamado): com o envio
// ligado, a pergunta aparece logo depois do envio: usou a sugestão → "estava
// boa?"; escreveu outra → "o que ela errou?". O ✗ pede o que era o certo — é
// o que ensina. (No modo observação a nota vai pelo painel "O que a IA
// responderia", na sugestão ainda pendente; o backend guarda como `observou`
// e promove a ação quando a sugestão sai da caixa.)
const aval = reactive({
  rascunhoId: null as string | null,
  usada: false,
  nota: null as 'ok' | 'erro' | null,
  abrindo: false,
  correcao: '',
  salvando: false,
})
function limparAval() {
  aval.rascunhoId = null
  aval.usada = false
  aval.nota = null
  aval.abrindo = false
  aval.correcao = ''
}
watch(() => rascunho.value?.id, () => {
  descarte.aberto = false
})
async function avaliar(nota: 'ok' | 'erro') {
  const id = aval.rascunhoId
  if (!id) return
  if (nota === 'erro' && !aval.correcao.trim()) {
    aval.abrindo = true
    return
  }
  aval.salvando = true
  try {
    await api(`/api/atendimento/rascunhos/${encodeURIComponent(id)}/avaliacao`, {
      method: 'POST',
      body: nota === 'ok' ? { nota } : { nota, correcao: aval.correcao.trim() },
    })
    // Trocou de conversa enquanto salvava: a caixinha na tela já é de outra.
    if (aval.rascunhoId === id) {
      aval.nota = nota
      aval.abrindo = false
    }
  } catch (e: any) {
    const er = erroDaApi(e, 'Não consegui salvar a avaliação')
    toasts.error(er.texto, er.motivos)
  } finally {
    aval.salvando = false
  }
}

// ─── respostas prontas ──────────────────────────────────────────────────────
// A lista já vem do servidor no escopo da pessoa (03/11/2026: as "para todos"
// + as da equipe dela; o admin, todas). Aqui, as que servem nesta caixa, sem as
// que a equipe desativou para ela (05/11/2026).
const menuModelos = ref(false)
const buscaModelo = ref('')
const menuIdx = ref(0)
const modelosQueServem = computed(() => {
  const c = conversa.value
  if (!c) return []
  return props.modelos.filter((m) => prontaAtiva(m) && (!m.plataforma || m.plataforma === c.plataforma) && (!m.canal || m.canal === c.canal))
})
const modelosDaConversa = computed(() => filtrarProntas(modelosQueServem.value, buscaModelo.value))
watch(buscaModelo, () => { menuIdx.value = 0 })
function teclaDoMenu(e: KeyboardEvent) {
  const n = modelosDaConversa.value.length
  if (e.isComposing || !n) return
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault()
    menuIdx.value = (menuIdx.value + (e.key === 'ArrowDown' ? 1 : n - 1)) % n
  } else if (e.key === 'Enter') {
    e.preventDefault()
    const m = modelosDaConversa.value[Math.min(menuIdx.value, n - 1)]
    if (m) inserirModelo(m)
  }
}

// O atalho "/" (03/11/2026, o Eduardo: "rápido de acesso a respostas prontas"):
// a caixa começando com "/" abre a lista em cima dela, filtrada pelo que vem
// depois da barra (título e texto). ↑/↓ escolhe, Enter (ou Tab) põe no lugar do
// "/busca" com as lacunas preenchidas — com a lista aberta o Enter nunca envia —,
// Esc fecha (até a barra sair da caixa).
const ATALHO_MAX = 8
const atalhoFechado = ref(false)
const atalhoIdx = ref(0)
// Sem respostas prontas carregadas (saíram da tela em 13/11/2026), o "/" não abre nada.
const buscaAtalho = computed(() =>
  podeDigitar.value && modelosQueServem.value.length ? buscaDoAtalho(texto.value) : null,
)
const atalhoAberto = computed(() => buscaAtalho.value !== null && !atalhoFechado.value)
const listaAtalho = computed(() => (atalhoAberto.value ? filtrarProntas(modelosQueServem.value, buscaAtalho.value || '').slice(0, ATALHO_MAX) : []))
watch(buscaAtalho, (b) => {
  atalhoIdx.value = 0
  if (b === null) atalhoFechado.value = false
})
function teclaDoAtalho(e: KeyboardEvent): boolean {
  const n = listaAtalho.value.length
  if (e.key === 'Escape') {
    e.preventDefault()
    e.stopPropagation()
    atalhoFechado.value = true
    return true
  }
  if (!n) {
    // Nada com a busca: o Enter não manda o "/busca" para o comprador.
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      return true
    }
    return false
  }
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault()
    atalhoIdx.value = (atalhoIdx.value + (e.key === 'ArrowDown' ? 1 : n - 1)) % n
    return true
  }
  if ((e.key === 'Enter' || e.key === 'Tab') && !e.shiftKey) {
    // Ctrl+Enter também: com a lista aberta, mandar "/rastr" nunca é o que se quer.
    // Shift+Enter quebra a linha (e a lista fecha sozinha).
    e.preventDefault()
    usarDoAtalho(listaAtalho.value[Math.min(atalhoIdx.value, n - 1)])
    return true
  }
  return false
}
function usarDoAtalho(m: Modelo | undefined) {
  if (!m) return
  texto.value = ''
  inserirModelo(m)
}
// Primeiro nome para {comprador} — só quando parece nome de gente; apelido de
// plataforma ("joao_123") fica como lacuna para a pessoa trocar.
function primeiroNome(n: string | null | undefined) {
  const p = (n || '').trim().split(/\s+/)[0] || ''
  if (!p || /[\d_@.]/.test(p)) return ''
  return p.charAt(0).toUpperCase() + p.slice(1).toLowerCase()
}
const dadosLacunas = computed<Record<string, string | null | undefined>>(() => {
  const c = conversa.value
  const ctx = detalhe.value?.contexto
  // Data de envio: a postagem da logística; sem ela, o "Em andamento" do Bling
  // (a mesma ordem de `ia.valores_das_lacunas` no backend).
  const envio = ctx?.logistica?.data_envio || ctx?.pedido?.enviado_em
  return {
    numero_pedido: c?.pedido_marketplace || ctx?.pedido?.numeroloja || '',
    rastreio: ctx?.logistica?.rastreio,
    transportadora: ctx?.logistica?.transportadora,
    previsao_entrega: ctx?.logistica?.previsao ? fmtData(ctx.logistica.previsao) : '',
    data_envio: envio ? fmtData(envio) : '',
    nf_numero: ctx?.nota_fiscal?.numero,
    comprador: primeiroNome(c?.comprador_nome),
    // O chamado do site (RF6): o protocolo principal.
    protocolo: chamadoNaTela.value?.chamado?.protocolo,
  }
})
function inserirModelo(m: Modelo) {
  const t = preencherLacunas(m.texto, dadosLacunas.value)
  const el = caixa.value
  if (!texto.value.trim() || texto.value === prefill.value) {
    // Caixa vazia ou só com a sugestão intocada: a resposta pronta ocupa tudo
    // (a sugestão continua a um clique em "usar sugestão", mas não volta
    // sozinha por cima se a pessoa apagar a resposta pronta).
    if (baseRascunhoId.value) rejeitadaId.value = baseRascunhoId.value
    texto.value = t
    prefill.value = ''
    baseRascunhoId.value = null
    nextTick(() => {
      caixa.value?.focus()
      caixa.value?.setSelectionRange(t.length, t.length)
    })
  } else {
    const ini = el?.selectionStart ?? texto.value.length
    const fim = el?.selectionEnd ?? ini
    texto.value = texto.value.slice(0, ini) + t + texto.value.slice(fim)
    nextTick(() => {
      caixa.value?.focus()
      caixa.value?.setSelectionRange(ini + t.length, ini + t.length)
    })
  }
  menuModelos.value = false
  buscaModelo.value = ''
  menuIdx.value = 0
}

// ─── etiqueta: troca à mão (item 2) ─────────────────────────────────────────
// O AtendimentoEtiqueta faz o POST e devolve a conversa e a linha do tempo
// novas: entram no detalhe (se a conversa ainda for esta) e na linha da lista
// (a página relê as contagens do menu Filtrar).
function aoTrocarEtiqueta(r: EtiquetaTroca) {
  const c = r?.conversa
  if (!c) return
  const d = detalhe.value
  if (d && d.conversa.id === c.id) {
    detalhe.value = {
      ...d,
      conversa: { ...d.conversa, ...c },
      etiqueta_historico: r.etiqueta_historico ?? d.etiqueta_historico,
    }
    emit('mudou', detalhe.value.conversa)
  } else {
    emit('mudou', c)
  }
  const nova = etiquetaInfo(c.etiqueta)
  toasts.success(nova ? `Etiqueta: ${nova.label}` : 'Etiqueta trocada', 'Vale até o próximo acontecimento automático (reclamação, devolução, Bling).')
}

// ─── reclamação da plataforma (item 1) ──────────────────────────────────────
// O cartão (AtendimentoReclamacao) busca sozinho o GET /conversas/{id}/reclamacoes
// e avisa quantas há (`carregado`); a faixa só aparece quando há alguma.
const reclamacaoRef = ref<{ carregar: () => Promise<void> } | null>(null)
const reclamacoesQtd = ref(0)
// A resposta inteira vai também para o painel do pedido (04/11/2026): é de lá
// que sai o bloco da devolução.
const reclamacoesDados = ref<ReclamacoesResposta | null>(null)
function aoCarregarReclamacoes(r: ReclamacoesResposta) {
  reclamacoesDados.value = r
  reclamacoesQtd.value = r?.itens?.length || 0
}
// O pedido do chat mudou com a conversa aberta (a devolução prendeu ou soltou o
// foco, ou o comprador citou outra compra): o `do_pedido`, o estoque e o nº do
// Bling vieram do pedido anterior. Relê já, sem esperar o tique de 2 min, e o
// painel fica em branco até chegar: o estoque de um pedido não aparece sob o nº
// do outro. Troca de conversa, não: ela já relê tudo.
watch(
  () => [detalhe.value?.conversa.id, detalhe.value?.conversa.pedido_marketplace] as const,
  ([id, pedido], [idAntes, pedidoAntes]) => {
    if (!id || id !== idAntes || pedido === pedidoAntes) return
    void reclamacaoRef.value?.carregar()
    painelDados.value = null
    void carregarPainel(id)
    void carregarGarantia(id)
  },
)
// A faixa da devolução do TikTok: o texto mora no topo (`FAIXA_DEVOLUCAO_TIKTOK`).
function verBlocoDaDevolucao() {
  const itens = reclamacoesDados.value?.itens || []
  const alvo = itens.find((r) => r.do_pedido && r.aberta) || itens.find((r) => r.do_pedido)
  if (alvo) void verDevolucaoNoPedido(alvo.id)
  else if (!pedidoVisivel.value) alternarPedido()
}
// "ver no pedido" do cartão: abre o painel (se fechado) e rola até o bloco.
// 17/11/2026: o painel também rola até o "Reembolso ao cliente" (o atalho da faixa).
const painelPedidoRef = ref<{ mostrarDevolucao: (id: string) => Promise<void>; mostrarReembolso: () => Promise<void> } | null>(null)
async function verDevolucaoNoPedido(id: string) {
  if (!pedidoVisivel.value) alternarPedido()
  await nextTick()
  await painelPedidoRef.value?.mostrarDevolucao(id)
}
// Carrinho do site e comentário das redes (02/10/2026) não têm pedido de
// plataforma: nem reclamação nem avaliação para buscar. O Zap (19/10/2026)
// também não, até o "transferir para a venda" (Onda 6 de docs/zap/desenho.md).
const CANAIS_SEM_PEDIDO = new Set(['carrinho', 'comentario', 'zap'])
const temCartaoReclamacao = computed(() => {
  const c = conversa.value
  return !!c && !c.id.startsWith('ig:') && !c.somente_leitura && !CANAIS_SEM_PEDIDO.has(c.canal)
})
// O canal de fora dos marketplaces desta conversa ('carrinho' | 'comentario'),
// ou null. Nele o cartão vai no topo, sem IA, sem AdsPower e sem painel.
const canalExterno = computed<'carrinho' | 'comentario' | null>(() => {
  const c = conversa.value?.canal
  return c === 'carrinho' || c === 'comentario' ? c : null
})
// A conversa do Zap (WhatsApp, 19/10/2026). Ela também não tem pedido de
// plataforma: o painel do pedido, a gaveta, o "ver no pedido" e os blocos de
// marketplace (pausar a IA, o perfil do AdsPower) somem — mas o `canalExterno`
// NÃO se amplia: ele também esconde a caixa de resposta e diz "nada é
// mandado", e no Zap a equipe responde (com o envio ligado; até lá a caixa
// diz "Responda pelo Duoke").
const ehZap = computed(() => conversa.value?.canal === 'zap')
const semPainelDePedido = computed(() => !!canalExterno.value || ehZap.value)
// O traço da barra separa o que se faz com a conversa (atribuir, pausar a IA,
// fechar, não lida) do que é da loja. Sem um dos lados ele sobraria sozinho.
const tracoDaBarra = computed(() =>
  !!conversa.value && !conversa.value.somente_leitura && (props.canEdit || naoLidaVisivel.value) && !ehZap.value)
// O ATALHO DO REEMBOLSO (Novos procedimentos 3/6, 17/11/2026): na faixa da Caixa
// Humano, quando a triagem marcou "Aprovar fora da plataforma" (Pix, reembolso
// parcial, "pago a diferença") ou o assunto reembolso. Abre o painel (se fechado) na
// aba Pedido e rola até o "Reembolso ao cliente": o mesmo caminho do "ver no pedido".
const atalhoReembolso = computed(() => {
  const c = conversa.value
  return !!c && !c.id.startsWith('ig:') && !semPainelDePedido.value && pedeReembolso(c.humano)
})
async function verReembolsoNoPedido() {
  if (!pedidoVisivel.value) alternarPedido()
  await nextTick()
  await painelPedidoRef.value?.mostrarReembolso()
}
// O cartão do topo, aberto (padrão) ou recolhido. Recolher só esconde
// (v-show): o texto que estava sendo escrito na resposta não se perde.
const cartaoExternoAberto = ref(true)
// "Menção" (alguém marcou a marca) × "Comentário" — a origem vem no título
// ("menção · Foto 30/09", redes.origem_da_publicacao).
const ehMencao = computed(() => /^menção/i.test(conversa.value?.anuncio_titulo || ''))
// O selo do canal ao lado da loja: só onde ele diz algo (a loja com várias
// caixas, a Amazon, a avaliação, os canais de fora e o Direct).
const seloCanal = computed(() => {
  const c = conversa.value
  if (!c) return ''
  if (c.id.startsWith('ig:')) return 'Direct'
  if (c.canal === 'comentario') return ehMencao.value ? 'Menção' : 'Comentário'
  if (c.canal === 'carrinho') return 'Carrinho'
  if (c.canal === 'zap') return canalLabel(c.canal)
  if (variasCaixas(c.plataforma) || c.plataforma === 'amazon' || c.canal === 'avaliacao') return canalLabel(c.canal)
  return ''
})

// ─── avaliação de venda (RF8, 02/10/2026) ───────────────────────────────────
// O cartão (AtendimentoAvaliacao) busca sozinho o GET /conversas/{id}/avaliacoes
// e devolve o que veio (`carregado`): a faixa só aparece com avaliação DO
// PEDIDO, e o painel do pedido usa a mesma resposta (as anteriores do
// comprador ficam lá). Respondeu/tratou pelo cartão (`mudou`): a conversa é
// relida (a etiqueta volta ao status anterior) e a linha da lista acompanha.
const avaliacaoRef = ref<{ carregar: () => Promise<void> } | null>(null)
const avaliacoesDados = ref<AvaliacoesResposta | null>(null)
function aoCarregarAvaliacoes(r: AvaliacoesResposta) {
  avaliacoesDados.value = r
}
const avaliacoesDoPedidoQtd = computed(() => (avaliacoesDados.value?.itens || []).filter((a) => a.do_pedido).length)
// A avaliação DESTA conversa (canal `avaliacao`): é a ela que a caixa de baixo responde.
const avaliacaoDaConversa = computed(() => {
  const c = conversa.value
  if (!c || c.canal !== 'avaliacao') return null
  return (avaliacoesDados.value?.itens || []).find((a) => a.conversa_id === c.id) ?? null
})
function aoMudarAvaliacao() {
  if (props.conversaId) void carregar(props.conversaId, true)
}
// O painel do carrinho/da publicação (02/10/2026) mudou a conversa
// ("marcar como resolvido", resposta, ocultar): relê, como a avaliação.
function aoMudarPainelExterno() {
  if (props.conversaId) void carregar(props.conversaId, true)
}
// Mensagem nova na conversa (a resposta da loja chegou, a marca de tratada,
// o envio pela caixa de baixo): a avaliação pode ter mudado — relê o cartão.
watch(() => detalhe.value?.mensagens?.length, (n, antes) => {
  if (n !== undefined && antes !== undefined && n !== antes) void avaliacaoRef.value?.carregar()
})
// Mensagem nova nesta conversa: as abas (contagem, o que mora em outra aba)
// acompanham.
watch(() => detalhe.value?.mensagens?.length, (n, antes) => {
  if (n !== undefined && antes !== undefined && n !== antes && props.conversaId) void carregarAbas(props.conversaId)
})

// ─── painel do pedido: estoque, margem, observações, links, AdsPower ────────
// GET /conversas/{id}/painel (item 3, 01/10/2026). Separado do detalhe: o
// Bling (Observações ao vivo) pode demorar, e a conversa não espera por ele.
// Relê ao abrir a conversa, no "atualizar" do cabeçalho e a cada 2 min.
const painelDados = ref<Painel | null>(null)
const painelCarregando = ref(false)
const painelErro = ref<string | null>(null)
let geracaoPainel = 0
async function carregarPainel(id: string, atualizar = false) {
  if (!id || id.startsWith('ig:')) {
    painelDados.value = null
    return
  }
  const g = ++geracaoPainel
  painelCarregando.value = true
  try {
    const p = await api<Painel>(`/api/atendimento/conversas/${encodeURIComponent(id)}/painel${atualizar ? '?atualizar=1' : ''}`)
    if (g !== geracaoPainel || id !== props.conversaId) return
    painelDados.value = p
    painelErro.value = null
  } catch (e: any) {
    if (g !== geracaoPainel || id !== props.conversaId) return
    // 404 sem código = a rota ainda não está no servidor: o painel some quieto.
    const semRota = statusDoErro(e) === 404 && !e?.data?.detail?.code
    painelErro.value = semRota ? null : erroDaApi(e, 'Não consegui ler estoque, margem e observações agora').texto
  } finally {
    if (g === geracaoPainel) painelCarregando.value = false
  }
}
usePollingVisivel(async () => {
  if (!props.conversaId || props.ativa === false) return
  // As reclamações mudam no ritmo do cron (10 min): relidas junto com o painel.
  void reclamacaoRef.value?.carregar()
  // As avaliações também (o cron delas roda a cada 30 min).
  void avaliacaoRef.value?.carregar()
  // As abas também: as OUTRAS conversas do comprador só chegam por elas.
  void carregarAbas(props.conversaId)
  await carregarPainel(props.conversaId)
}, 120_000)
function atualizarTudo() {
  void previaEmailRef.value?.revalidar(false)
  void emailsVendaRef.value?.carregar()
  void carregar(props.conversaId)
  void carregarPainel(props.conversaId, true)
  void reclamacaoRef.value?.carregar()
  void avaliacaoRef.value?.carregar()
  void carregarAbas(props.conversaId)
  void carregarGarantia(props.conversaId)
}
// M-893: como o polling, a conversa escondida ou no meio de um envio não se relê.
watch(() => props.atualizarTique, () => { if (props.conversaId && props.ativa !== false && !enviando.value) atualizarTudo() })

// ─── Garantia Uranyx (07/10/2026) ───────────────────────────────────────────
// GET /api/garantias/conversa/{id}: as garantias do CPF/pedido desta
// conversa, os vínculos já feitos e o alerta de CPF sem garantia (o CPF fica
// no servidor). Vai para o bloco do painel Pedido; o "Vincular à garantia"
// (modal GarantiaVincular, aqui porque precisa das mensagens) abre pelo
// bloco ou pelo botão do cabeçalho. Quem pode é a permissão da garantia
// ("Registrar atendimento"), não o `canEdit` da caixa: quem só lê o
// Atendimento também vincula. O Direct do Instagram (`ig:`) não vincula.
const garantiaAcesso = useGarantiaAcesso()
const garantiaSituacao = ref<SituacaoConversa | null>(null)
const garantiaCarregando = ref(false)
const garantiaErro = ref<string | null>(null)
const vincularAberto = ref(false)
let geracaoGarantia = 0
async function carregarGarantia(id: string) {
  if (!id || id.startsWith('ig:') || !garantiaAcesso.value.ve) {
    garantiaSituacao.value = null
    return
  }
  const g = ++geracaoGarantia
  garantiaCarregando.value = true
  try {
    const r = await api<SituacaoConversa>(`/api/garantias/conversa/${encodeURIComponent(id)}`)
    if (g !== geracaoGarantia || id !== props.conversaId) return
    garantiaSituacao.value = r
    garantiaErro.value = null
  } catch (e: any) {
    if (g !== geracaoGarantia || id !== props.conversaId) return
    // 404 sem código = a rota ainda não está no servidor: o bloco some quieto.
    const semRota = statusDoErro(e) === 404 && !e?.data?.detail?.code
    garantiaErro.value = semRota ? null : errosDaGarantia(e).geral || 'Não consegui ler a garantia agora.'
  } finally {
    if (g === geracaoGarantia) garantiaCarregando.value = false
  }
}
const podeVincularGarantia = computed(() => garantiaAcesso.value.registra && !!conversa.value && !conversa.value.id.startsWith('ig:'))
function aoVincularGarantia(a: AtendimentoDaGarantia) {
  vincularAberto.value = false
  toasts.success(`Vinculado à garantia #${a.garantia_id}`, `${rotuloDoTipo(a.tipo_problema)} · ${a.cobertura_rotulo}`)
  void carregarGarantia(props.conversaId)
}
// Aguardando Cancelamento (item 4): a faixa lê o MESMO bloco do painel — o
// porquê do 83955 e se pode falar em cancelamento. null fora de 83955.
const agCancelamento = computed(() => {
  const ag = painelDados.value?.ag_cancelamento
  return ag ? leituraAgCancelamento(ag) : null
})

// ─── caixa: Responder × Nota interna ────────────────────────────────────────
// A nota interna funciona SEMPRE (até no modo observação): ela não sai para
// ninguém. A escolha volta para "Responder" ao trocar de conversa.
const modoCaixa = ref<'responder' | 'nota'>('responder')
// O balão do "Não precisa" saiu da tela (a releitura trouxe a conversa
// respondida): o ref volta a false, senão ele reabre sozinho quando o botão
// voltar. AQUI, depois do `modoCaixa`: o watch avalia `naoPrecisaComBalao` na
// hora (16/11/2026 — antes dele, o setup quebrava com "Cannot access
// 'modoCaixa' before initialization" e a conversa não abria).
watch(naoPrecisaComBalao, (v) => { if (!v) balaoNaoPrecisa.value = false })

// ─── microfone (M-891, 14/12/2026) ──────────────────────────────────────────
// O dono: "pegar o áudio e transformar ele em escrita, com um botão de
// microfone". Grava no navegador; ao Parar, o servidor transcreve
// (POST /api/atendimento/transcrever, que não guarda o áudio) e o texto entra
// onde está o cursor, sem trocar nem apagar nada. Nada é enviado sozinho.
// AQUI, depois do `modoCaixa`: os watch abaixo leem tudo isto na hora.
// M-892: sem a chave da Groq, o mesmo botão usa o reconhecimento de voz do
// navegador (Chrome e Edge; o Firefox não tem, e fica sem o botão).
const LIMITE_DITADO_MS = 120_000
const ditado = ref<'parado' | 'gravando' | 'transcrevendo'>('parado')
// Só no navegador (e só em https): no servidor não há como saber.
const navegadorGrava = ref(false)
onMounted(() => {
  navegadorGrava.value = typeof MediaRecorder !== 'undefined' && !!navigator.mediaDevices?.getUserMedia
})
const voz = useSpeechRecognition({ lang: 'pt-BR', continuous: true, interimResults: false })
// Só depois do /resumo dizer se o servidor transcreve (`flags`).
const modoDitado = computed<'servidor' | 'navegador' | null>(() => {
  if (!props.flags) return null
  if (props.flags.transcricao_disponivel === true) return navegadorGrava.value ? 'servidor' : null
  return voz.isSupported.value ? 'navegador' : null
})
// Com a aba de outra conversa na frente, a caixa (e o Parar) são dela.
const mostraMicrofone = computed(() =>
  props.ativa !== false && props.canEdit && !observacao.value && podeDigitar.value
  && modoCaixa.value === 'responder' && !respondePorOutra.value
  && modoDitado.value !== null)
// Muda a cada gravação e a cada descarte: o que chegar de uma vez anterior
// (o microfone liberado tarde, a resposta do servidor) não entra em caixa nenhuma.
let vezDoDitado = 0
let pedindoMicrofone = false
let gravador: MediaRecorder | null = null
let fimDoDitado: ReturnType<typeof setTimeout> | null = null
// O texto que chegou com a caixa presa num envio: entra quando ela soltar.
let ditadoNaEspera: string | null = null

function avisarMicrofone(erro: string) {
  if (erro === 'NotAllowedError' || erro === 'SecurityError') toasts.error('O microfone está bloqueado', 'Libere o microfone no cadeado, ao lado do endereço do site, e clique de novo.')
  else if (erro === 'NotFoundError' || erro === 'OverconstrainedError') toasts.error('Não achei um microfone', 'Ligue um microfone neste aparelho e clique de novo.')
  else toasts.error('Não consegui usar o microfone', 'Veja se outro programa está usando o microfone e clique de novo.')
}
function soltarMicrofone(som: MediaStream) {
  for (const faixa of som.getTracks()) faixa.stop()
}
function contarLimiteDoDitado() {
  fimDoDitado = setTimeout(() => {
    toasts.info('O microfone parou nos 2 minutos', 'O que você falou entra na caixa. Para continuar, clique no microfone de novo.')
    pararDitado()
  }, LIMITE_DITADO_MS)
}
async function gravarDitado() {
  const vez = ++vezDoDitado
  pedindoMicrofone = true
  let som: MediaStream
  try {
    som = await navigator.mediaDevices.getUserMedia({ audio: true })
  } catch (e: any) {
    if (vez !== vezDoDitado) return
    pedindoMicrofone = false
    avisarMicrofone(e?.name || '')
    return
  }
  if (vez !== vezDoDitado) return soltarMicrofone(som)
  pedindoMicrofone = false
  try {
    // Chrome/Edge/Firefox gravam webm; o Safari, mp4.
    const tipo = ['audio/webm', 'audio/mp4', 'audio/ogg'].find((x) => MediaRecorder.isTypeSupported(x))
    const g = new MediaRecorder(som, { ...(tipo ? { mimeType: tipo } : {}), audioBitsPerSecond: 32_000 })
    const pedacos: Blob[] = []
    g.ondataavailable = (e) => { if (e.data?.size) pedacos.push(e.data) }
    // Também quando o microfone cai sozinho: vale o que foi gravado.
    g.onstop = () => {
      soltarMicrofone(som)
      if (vez !== vezDoDitado) return
      gravador = null
      void transcreverDitado(vez, new Blob(pedacos, { type: g.mimeType || tipo || 'audio/webm' }))
    }
    g.start()
    gravador = g
  } catch {
    soltarMicrofone(som)
    avisarMicrofone('')
    return
  }
  ditado.value = 'gravando'
  contarLimiteDoDitado()
}
async function transcreverDitado(vez: number, som: Blob) {
  if (fimDoDitado) clearTimeout(fimDoDitado)
  ditado.value = 'transcrevendo'
  if (!som.size) return porDitado('')
  const fd = new FormData()
  fd.append('audio', som, `ditado.${/mp4/.test(som.type) ? 'mp4' : /ogg/.test(som.type) ? 'ogg' : 'webm'}`)
  try {
    const r = await api<{ texto: string }>('/api/atendimento/transcrever', { method: 'POST', body: fd })
    if (vez === vezDoDitado) porDitado(r?.texto || '')
  } catch (e: any) {
    if (vez !== vezDoDitado) return
    ditado.value = 'parado'
    const er = erroDaApi(e, 'Não consegui transcrever o áudio')
    toasts.error(er.texto, er.motivos)
  }
}
// ── o reconhecimento de voz do navegador (M-892) ──
// `vezDaVoz`: a vez que ele está ouvindo; 0 = livre. Só fica livre no evento
// `end`, e ligar antes disso dá erro no navegador.
let vezDaVoz = 0
// O navegador que não avisa que parou (sem o `end`) é largado em 10 s.
let esperaDaVoz: ReturnType<typeof setTimeout> | null = null
let partesDaVoz: string[] = []
let erroDaVoz = ''
function ouvirNoNavegador() {
  if (vezDaVoz) return
  vezDaVoz = ++vezDoDitado
  partesDaVoz = []
  erroDaVoz = ''
  voz.start()
  ditado.value = 'gravando'
  contarLimiteDoDitado()
}
// Pela posição: o mesmo trecho entregue de novo não entra duas vezes.
function aoOuvirVoz(e: any) {
  for (let i = e.resultIndex; i < e.results.length; i++) {
    if (e.results[i].isFinal) partesDaVoz[i] = e.results[i][0].transcript.trim()
  }
}
// O fim é o evento `end`, e não o `voz.isListening`: o `voz.stop()` põe o
// `isListening` em falso na hora, e a última frase ainda está para chegar. O
// `end` vem depois dela, e também quando o navegador para sozinho ou dá erro.
function aoPararVoz() {
  const vez = vezDaVoz
  vezDaVoz = 0
  if (esperaDaVoz) clearTimeout(esperaDaVoz)
  esperaDaVoz = null
  if (vez !== vezDoDitado) return
  if (fimDoDitado) clearTimeout(fimDoDitado)
  const fala = partesDaVoz.filter(Boolean).join(' ')
  if (erroDaVoz === 'not-allowed' || erroDaVoz === 'service-not-allowed') avisarMicrofone('NotAllowedError')
  else if (erroDaVoz === 'audio-capture') avisarMicrofone('NotFoundError')
  else if (erroDaVoz && erroDaVoz !== 'no-speech') toasts.error('O reconhecimento de voz deste navegador não respondeu.')
  else return porDitado(fala)
  // Deu erro no meio: o que já tinha sido ouvido não se perde.
  if (fala) porDitado(fala)
  else ditado.value = 'parado'
}
onMounted(() => {
  voz.recognition?.addEventListener('result', aoOuvirVoz)
  voz.recognition?.addEventListener('error', (e: any) => { erroDaVoz = e.error })
  voz.recognition?.addEventListener('end', aoPararVoz)
})
// O texto ditado entra no cursor. Com um trecho selecionado, entra depois dele.
function porDitado(t: string) {
  const fala = t.trim()
  if (fala && caixaPresa.value) {
    ditadoNaEspera = fala
    return
  }
  ditadoNaEspera = null
  ditado.value = 'parado'
  if (!fala) {
    toasts.warning('Não ouvi fala no áudio.')
    return
  }
  const onde = caixa.value?.selectionEnd ?? texto.value.length
  const antes = texto.value.slice(0, onde)
  const depois = texto.value.slice(onde)
  // Só o espaço que falta para não colar na palavra vizinha.
  const parte = `${/\S$/.test(antes) ? ' ' : ''}${fala}${/^[^\s.,;:!?)]/.test(depois) ? ' ' : ''}`
  texto.value = antes + parte + depois
  nextTick(() => {
    // O texto chega depois do Parar: se a pessoa já escreve em outro campo (a busca),
    // o cursor fica lá — senão o resto iria para a resposta, e o Enter a enviaria.
    const foco = caixa.value?.ownerDocument?.activeElement
    if (foco && foco !== caixa.value && foco.matches('input, textarea, select, [contenteditable]')) return
    caixa.value?.focus()
    caixa.value?.setSelectionRange(onde + parte.length, onde + parte.length)
  })
}
// `descartar`: o que foi falado vai fora (trocou de conversa, a caixa sumiu).
function pararDitado(descartar = false) {
  if (!descartar && ditado.value !== 'gravando') return
  if (fimDoDitado) clearTimeout(fimDoDitado)
  fimDoDitado = null
  if (descartar) {
    vezDoDitado++
    pedindoMicrofone = false
    ditadoNaEspera = null
  }
  ditado.value = descartar ? 'parado' : 'transcrevendo'
  if (vezDaVoz) {
    voz.stop()
    // Descartado, o navegador para de ouvir já (ao desmontar, o `voz.stop()`
    // sozinho não chega a ele). No Parar, espera a última frase até 10 s. Nos
    // dois, sem o `end` nesses 10 s, o microfone fica livre de novo.
    if (descartar) voz.recognition?.abort()
    esperaDaVoz ??= setTimeout(() => {
      voz.recognition?.abort()
      erroDaVoz = erroDaVoz || 'aborted'
      aoPararVoz()
    }, 10_000)
  }
  const g = gravador
  gravador = null
  if (!g) return
  if (g.state !== 'inactive') g.stop()
  soltarMicrofone(g.stream)
}
function alternarDitado() {
  if (ditado.value === 'gravando') return pararDitado()
  if (ditado.value !== 'parado' || pedindoMicrofone || caixaPresa.value) return
  return modoDitado.value === 'navegador' ? ouvirNoNavegador() : gravarDitado()
}
watch(() => props.conversaId, () => pararDitado(true))
watch(mostraMicrofone, (v) => { if (!v) pararDitado(true) })
watch(caixaPresa, (v) => { if (!v && ditadoNaEspera) porDitado(ditadoNaEspera) })
onBeforeUnmount(() => pararDitado(true))

// Reclamação do ML (28/10/2026): para quem a caixa escreve. Só os destinos que
// o ML libera agora; segue a aba de mensagens quando a pessoa troca de aba
// (Mediador → mediador, Reclamação → comprador) e fica no que ela escolheu
// enquanto continuar liberado.
const destinosReclamacao = computed<DestinoReclamacao[]>(() => (conversa.value?.canal === 'reclamacao' ? detalhe.value?.envio?.destinos ?? [] : []))
const destinoCaixa = ref<string | null>(null)
watch(destinosReclamacao, (ds) => { destinoCaixa.value = destinoDaCaixa(ds, null, destinoCaixa.value) }, { immediate: true })
watch(abaAtiva, (aba) => { destinoCaixa.value = destinoDaCaixa(destinosReclamacao.value, aba, destinoCaixa.value) })
const rotuloDestino = computed(() => destinosReclamacao.value.find((x) => x.chave === destinoCaixa.value)?.rotulo ?? '')
function escolherDestino(chave: string) {
  modoCaixa.value = 'responder'
  destinoCaixa.value = chave
  // A conversa com esse destino fica à vista (a aba de mensagens dele), quando existe.
  const aba = ABA_DO_DESTINO[chave]
  if (aba && abasDaBarra.value.some((a) => a.chave === aba)) trocarAba(aba)
}
// Depois de mandar: as abas relidas (a primeira fala ao mediador cria a aba
// Mediador) e a da conversa com o destino aberta — é lá que a mensagem mora.
// `podeTrocar`: a fila de envio pergunta na hora de trocar, porque a caixa fica livre
// durante o envio e trocar a aba troca junto o destino da caixa.
async function mostrarAbaDoDestino(id: string, chave: string, podeTrocar?: () => boolean) {
  if (!aberta(id)) return
  await carregarAbas(id)
  const aba = ABA_DO_DESTINO[chave]
  if (aberta(id) && aba && aba !== abaAtiva.value && abasDaBarra.value.some((a) => a.chave === aba) && (!podeTrocar || podeTrocar())) trocarAba(aba)
}
function aoCriarNota(m: Mensagem) {
  const d = detalhe.value
  if (d && !d.mensagens.some((x) => x.id === m.id)) {
    d.mensagens = [...d.mensagens, m]
    rolarProFim()
  }
}

// ─── foto na resposta (Shopee, TikTok, pós-venda do ML, Zap) ───────────────
// Pelo POST /conversas/{id}/foto (caminho único de saída
// no backend: as mesmas travas do texto). A foto só sobe para a plataforma no
// envio; escolher e desistir não manda nada a lugar nenhum. No ML ela vai
// junto de um texto (obrigatório lá); na Shopee e no TikTok, sozinha; no Zap
// (Onda 3, 27/10/2026) a legenda é OPCIONAL, até `legenda_max` (1.024), e
// passa pelo mesmo validador do texto no servidor.
// PDF (28/10/2026, a NF): o mesmo botão aceita PDF. No pós-venda do ML ele
// chega como arquivo (`envio_foto.pdf = 'arquivo'`); nos chats sem arquivo
// (Shopee, TikTok, Zap) o servidor transforma em imagem (`'imagem'`). O
// botão "NF" busca a DANFE da nota cheia do pedido (GET /conversas/{id}/nf)
// e anexa — a pessoa confere e manda; nada sai sozinho.
// Várias de uma vez (03/11/2026): pelo botão (`multiple`), colando (Ctrl+V na
// caixa) ou arrastando sobre a resposta, até `max_anexos`. Cada uma com a
// prévia e o "tirar". No ML (`numa_mensagem`) vão TODAS numa mensagem, com o
// texto; nos chats, uma mensagem por imagem, na ordem, uma de cada vez (a
// legenda opcional do Zap vai com a última). Cada uma guarda o seu estado:
// a que falhou mostra o porquê e reenvia sozinha; a incerta (pode ter saído)
// não reenvia — a trava de repetida do servidor segura o clique de novo.
// Vídeo (19/11/2026): entra na mesma lista, onde a plataforma aceita
// (`envio_foto.video`); cada vídeo é uma mensagem, com as mesmas regras.
const envioFoto = computed(() => painelDados.value?.envio_foto ?? null)
const TIPOS_FOTO = ['image/jpeg', 'image/png', 'application/pdf']
const MAX_FOTO = 10 * 1024 * 1024
const motivoSemFoto = computed(() => {
  const d = detalhe.value
  if (!d) return ''
  if (!props.canEdit) return AVISO_SO_LEITURA
  if (d.conversa.somente_leitura || sellerCenterDe(d.conversa.plataforma)) return bloqueioEnvio.value || 'Esta conversa é só de leitura aqui.'
  const ef = envioFoto.value
  if (!ef) return painelCarregando.value ? 'Conferindo se a foto pode sair…' : 'Não consegui conferir se a foto pode sair agora.'
  // Texto na fila: o anexo sai pelo caminho dele, sem fila, e passaria na frente. A
  // não ser que o texto esteja esperando justamente este anexo: aí a ordem é essa.
  if (filaDaConversa.value.length && retencoes.get(props.conversaId)?.tipo !== 'anexo') return MOTIVO_ANEXO_COM_FILA
  // E-mail da ponte (02/12/2026): o anexo vai NO e-mail da resposta — as travas são as
  // do texto (a prévia do e-mail escolhido); as confirmáveis perguntam no envio.
  if (ehEmail.value) {
    if (bloqueioEnvio.value) return bloqueioEnvio.value
    if (ef.pode || CODIGOS_CONFIRMAVEIS.has(ef.codigo || '')) return ''
  }
  if (ef.pode) return ''
  // O painel lido com uma linha `enviando` guarda este código, e ele envelhece: a fila
  // esvazia e o painel só é relido em 2 min. Sem nada no ar nesta conversa ele não vale
  // (a mesma regra da caixa, no `bloqueioEnvio`). O backend segue como trava, e esta é
  // a última recusa que ele confere: nenhuma outra fica escondida por ela.
  if (ef.codigo === 'envio_em_andamento' && filaVale.value && !enviando.value) return ''
  if (ef.codigo && ERROS[ef.codigo]) return ERROS[ef.codigo]
  return ef.motivo ? bloqueioLegivel(motivoLegivel(ef.motivo)) : 'A foto não pode sair por aqui agora.'
})
const fotoInput = ref<HTMLInputElement | null>(null)
// `nfChave`: a chave da NF do botão "NF" (28/10/2026) — vai no POST /foto e marca a
// NF mandada pela pessoa (o agente nunca a repete na conversa).
type Anexo = {
  id: number
  arquivo: File
  previa: string
  pdf: boolean
  video: boolean
  nfChave?: string
  estado: 'pendente' | 'enviando' | 'enviada' | 'falhou' | 'incerta'
  erro?: string
}
const anexos = ref<Anexo[]>([])
let seqAnexo = 0
const legendaFoto = ref('')
const enviandoFoto = ref(false)
const arrastando = ref(false)
const maxAnexos = computed(() => envioFoto.value?.max_anexos || 1)
const anexosNumaMensagem = computed(() => !!envioFoto.value?.numa_mensagem)
// O que ainda vai: pendentes e as que falharam (a enviada e a incerta, não).
const aEnviar = computed(() => anexos.value.filter((a) => a.estado === 'pendente' || a.estado === 'falhou'))
const anexosCheios = computed(() => anexos.value.filter((a) => a.estado !== 'enviada').length >= maxAnexos.value)
const temNfAnexada = computed(() => anexos.value.some((a) => a.nfChave && a.estado !== 'enviada'))
// O vídeo (19/11/2026): sai aqui? (senão, a frase da plataforma ao escolher um).
const videoAqui = computed(() => opcoesDeVideo(envioFoto.value))
const tituloAnexar = computed(() => {
  if (motivoSemFoto.value) return motivoSemFoto.value
  if (anexosCheios.value) return maxAnexos.value > 1 ? `já há ${maxAnexos.value} anexos (o máximo de uma vez) — envie ou tire um` : 'já há um anexo — envie ou descarte'
  const oque = videoAqui.value.motivo ? 'fotos (JPG ou PNG) ou PDF' : 'fotos (JPG ou PNG), PDF ou vídeo (MP4, MOV)'
  const base = maxAnexos.value > 1 ? `anexar ${oque} para mandar ao comprador — até ${maxAnexos.value} de uma vez; também dá para colar (Ctrl+V) ou arrastar` : `anexar ${oque.replace('fotos', 'uma foto')} para mandar ao comprador`
  return videoAqui.value.motivo && envioFoto.value ? `${base}. Vídeo não: ${videoAqui.value.motivo}` : base
})
function descartarFoto() {
  for (const a of anexos.value) URL.revokeObjectURL(a.previa)
  anexos.value = []
  legendaFoto.value = ''
}
onBeforeUnmount(descartarFoto)
function tirarAnexo(id: number) {
  if (enviandoFoto.value) return
  const a = anexos.value.find((x) => x.id === id)
  if (a) URL.revokeObjectURL(a.previa)
  anexos.value = anexos.value.filter((x) => x.id !== id)
  if (!anexos.value.length) legendaFoto.value = ''
}
function novoAnexo(arquivo: File, nfChave?: string): Anexo {
  return { id: ++seqAnexo, arquivo, previa: URL.createObjectURL(arquivo), pdf: arquivo.type === 'application/pdf', video: ehVideoArquivo(arquivo), nfChave, estado: 'pendente' }
}
function adicionarAnexos(arquivos: File[]) {
  if (!arquivos.length || enviandoFoto.value) return
  if (motivoSemFoto.value) {
    toasts.warning('O anexo não sai por aqui nesta conversa', motivoSemFoto.value)
    return
  }
  const { aceitos, recusas } = escolherAnexos(
    anexos.value.filter((a) => a.estado !== 'enviada'),
    arquivos,
    { max: maxAnexos.value, maxBytes: envioFoto.value?.max_bytes || MAX_FOTO, tipos: TIPOS_FOTO, video: videoAqui.value },
  )
  if (recusas.length) toasts.error(recusas.length === 1 ? recusas[0] : 'Alguns arquivos não entraram', recusas.length === 1 ? undefined : recusas)
  if (aceitos.length) anexos.value = [...anexos.value, ...aceitos.map((f) => novoAnexo(f))]
}
function escolherFoto() {
  if (motivoSemFoto.value) return
  fotoInput.value?.click()
}
function aoEscolherFoto(ev: Event) {
  const alvo = ev.target as HTMLInputElement
  const arquivos = Array.from(alvo.files || [])
  alvo.value = ''
  adicionarAnexos(arquivos)
}
// Colar (Ctrl+V) na caixa de resposta: os arquivos do recorte viram anexos; o
// texto colado segue normal. Só onde a caixa responde ESTA conversa.
function podeSoltarAnexo(): boolean {
  return modoCaixa.value === 'responder' && !respondePorOutra.value && !canalExterno.value && !!props.canEdit && !detalhe.value?.conversa.somente_leitura
}
function aoColar(ev: ClipboardEvent) {
  const arquivos = Array.from(ev.clipboardData?.files || [])
  if (!arquivos.length || !podeSoltarAnexo()) return
  ev.preventDefault()
  adicionarAnexos(arquivos)
}
function temArquivo(ev: DragEvent) {
  return !!ev.dataTransfer && Array.from(ev.dataTransfer.types || []).includes('Files')
}
function aoArrastarSobre(ev: DragEvent) {
  if (!temArquivo(ev) || !podeSoltarAnexo()) return
  ev.preventDefault()
  arrastando.value = true
}
function aoSoltar(ev: DragEvent) {
  arrastando.value = false
  if (!temArquivo(ev) || !podeSoltarAnexo()) return
  ev.preventDefault()
  adicionarAnexos(Array.from(ev.dataTransfer?.files || []))
}
const carregandoNf = ref(false)
const tituloNf = computed(() => tituloDaNf(envioFoto.value, motivoSemFoto.value))
async function anexarNf() {
  const d = detalhe.value
  if (!d || carregandoNf.value) return
  if (!envioFoto.value && !motivoSemFoto.value.startsWith('Conferindo') && props.canEdit) {
    toasts.warning('Não consegui conferir a conversa agora', 'Tente de novo em instantes.')
    return
  }
  if (!envioFoto.value && props.canEdit) {
    toasts.warning('Ainda conferindo a conversa', 'Tente de novo em instantes.')
    return
  }
  // Sem anexo nesta conversa: a tela diz o caminho da plataforma (Seller Central, portal…).
  if (motivoSemFoto.value) {
    toasts.warning('A NF não sai pelo DaVinci nesta conversa', motivoSemFoto.value)
    return
  }
  if (temNfAnexada.value) {
    toasts.warning('A NF já está anexada', 'Ela vai junto com os outros anexos.')
    return
  }
  if (anexosCheios.value) {
    toasts.warning('Não cabe mais um anexo', maxAnexos.value === 1 ? 'Envie ou descarte o anexo antes de anexar a NF.' : `Cabem até ${maxAnexos.value} de uma vez: tire um para anexar a NF.`)
    return
  }
  const ef = envioFoto.value
  if (ef && !ef.nf_numero && ef.nf_motivo) {
    toasts.warning('A NF deste pedido não está no DaVinci', ef.nf_motivo)
    return
  }
  const id = d.conversa.id
  carregandoNf.value = true
  try {
    // `.raw`: o número vem da NF que o servidor escolheu AGORA (X-NF-Numero),
    // não do painel (que pode estar velho).
    const r = await $fetch.raw<Blob>(`/api/atendimento/conversas/${encodeURIComponent(id)}/nf`, { credentials: 'include', responseType: 'blob' })
    if (!aberta(id) || anexosCheios.value || temNfAnexada.value || !r._data) return
    const numero = r.headers.get('x-nf-numero') || envioFoto.value?.nf_numero
    const arquivo = new File([r._data], numero ? `NF_${numero}.pdf` : 'NF.pdf', { type: 'application/pdf' })
    const nfChave = r.headers.get('x-nf-chave') || undefined
    anexos.value = [...anexos.value, novoAnexo(arquivo, nfChave)]
    if (envioFoto.value?.legenda_obrigatoria && !legendaFoto.value.trim()) legendaFoto.value = LEGENDA_NF
  } catch (e: any) {
    // O erro veio como Blob (responseType) e o `data` do FetchError é só
    // leitura: lê o JSON numa cópia para a frase da API.
    let dados = e?.data
    if (dados instanceof Blob) {
      try { dados = JSON.parse(await dados.text()) } catch { dados = null }
    }
    const er = erroDaApi({ data: dados, status: e?.status ?? e?.response?.status }, 'Não consegui buscar a NF do pedido')
    toasts.error(er.texto, er.motivos)
  } finally {
    carregandoNf.value = false
  }
}
// A foto do modelo da oferta de troca (03/11/2026): o "copiar oferta" das
// sugestões (painel do pedido, AtendimentoTrocaSugestoes) põe a foto aqui como
// anexo — a pessoa confere e manda pelo "Enviar foto", com as travas de
// sempre. null = anexou; senão o porquê (a sugestão mostra a foto com o
// "anexar foto" e o "baixar foto"). Onde a foto leva texto (o ML), o texto da
// oferta vai na legenda vazia.
function anexarFotoDaTroca(arquivo: File, opcoes?: { legenda?: string | null }): string | null {
  if (!detalhe.value) return 'Abra a conversa para anexar a foto.'
  if (motivoSemFoto.value) return motivoSemFoto.value
  if (!podeSoltarAnexo()) return 'A caixa de resposta desta conversa não está no Responder: volte a ela para anexar a foto.'
  if (enviandoFoto.value) return 'Espere os anexos terminarem de sair para anexar a foto.'
  const ja = anexos.value.find((a) => a.estado !== 'enviada' && a.arquivo.name === arquivo.name && a.arquivo.size === arquivo.size)
  if (ja) return null
  if (anexosCheios.value) {
    return maxAnexos.value === 1 ? 'Já há um anexo na caixa: envie ou descarte antes de anexar a foto.' : `Já há ${maxAnexos.value} anexos na caixa (o máximo): tire um para anexar a foto.`
  }
  const { aceitos, recusas } = escolherAnexos(
    anexos.value.filter((a) => a.estado !== 'enviada'),
    [arquivo],
    { max: maxAnexos.value, maxBytes: envioFoto.value?.max_bytes || MAX_FOTO, tipos: TIPOS_FOTO },
  )
  if (!aceitos.length) return recusas[0] || 'A foto não entrou na caixa.'
  anexos.value = [...anexos.value, novoAnexo(aceitos[0])]
  const legenda = (opcoes?.legenda || '').trim()
  if (legenda && envioFoto.value?.legenda_obrigatoria && !legendaFoto.value.trim()) legendaFoto.value = legenda
  return null
}
provide(CHAVE_ANEXAR_NA_CAIXA, anexarFotoDaTroca)
// Um POST /foto com estes anexos (vários só onde vão numa mensagem — o ML).
// Devolve o que houve, sem toast: quem chama junta tudo numa frase.
type ResultadoAnexo =
  | { tipo: 'saiu'; mensagem: Mensagem | null; incerta: boolean }
  | { tipo: 'recusou'; mensagem: Mensagem; erro: string }
  | { tipo: 'trava'; code: string; texto: string; motivos: string[]; seguir: boolean }
  | { tipo: 'sem_resposta' }
async function postarAnexos(id: string, itens: Anexo[], legenda: string, vista: string | null, confirmar: boolean, confirmarNaoResponde = false): Promise<ResultadoAnexo> {
  const fd = new FormData()
  for (const f of itens) fd.append('arquivo', f.arquivo, f.arquivo.name)
  // A NF do botão "NF" (uma só na lista: `temNfAnexada`).
  const f = itens.find((a) => a.nfChave)
  if (f?.nfChave) fd.append('nf_chave', f.nfChave)
  if (legenda) fd.append('legenda', legenda)
  // Reclamação do ML: o anexo vai na mensagem ao destino da caixa.
  if (destinosReclamacao.value.length && destinoCaixa.value) fd.append('para', destinoCaixa.value)
  if (vista) fd.append('ultima_vista_id', vista)
  if (confirmar) fd.append('confirmar', 'true')
  // E-mail da ponte (02/12/2026): o PDF/foto vai NO e-mail da resposta — qual
  // e-mail responder e o "enviar mesmo assim" do "não responder", como no texto.
  const extras = extrasDoEmail(confirmarNaoResponde)
  if (extras.mail_message_id) fd.append('mail_message_id', extras.mail_message_id)
  if (extras.confirmar_nao_responde) fd.append('confirmar_nao_responde', 'true')
  try {
    const r = await api<{ mensagem: Mensagem }>(`/api/atendimento/conversas/${encodeURIComponent(id)}/foto`, { method: 'POST', body: fd })
    const m = r?.mensagem ?? null
    if (m && detalhe.value?.conversa.id === id && !detalhe.value.mensagens.some((x) => x.id === m.id)) {
      detalhe.value.mensagens = [...detalhe.value.mensagens, m]
      rolarProFim()
    }
    if (m?.status === 'falhou') return { tipo: 'recusou', mensagem: m, erro: erroEnvioLegivel(m.erro) }
    return { tipo: 'saiu', mensagem: m, incerta: m?.status === 'revisar' }
  } catch (e: any) {
    const code = e?.data?.detail?.code
    const st = statusDoErro(e)
    if (!code && (!st || st >= 500)) return { tipo: 'sem_resposta' }
    const er = erroDaApi(e, 'Não consegui mandar a foto')
    // Anexo que não serve (PDF grande, tipo): é DESTE anexo — os outros seguem.
    return { tipo: 'trava', code: code || '', texto: er.texto, motivos: er.motivos, seguir: code === 'foto_invalida' }
  }
}
async function enviarFoto(opcoes?: { confirmar?: boolean; so?: number }) {
  const d = detalhe.value
  if (!d || enviandoFoto.value || motivoSemFoto.value) return
  const legenda = legendaFoto.value.trim()
  if (envioFoto.value?.legenda_obrigatoria && !legenda) {
    toasts.error('Nesta plataforma o anexo vai junto de um texto', 'Escreva uma frase para acompanhar o anexo.')
    return
  }
  const todos = aEnviar.value
  if (!todos.length) return
  const id = d.conversa.id
  // ML: todas numa mensagem (reenviar = a mensagem inteira). Chats: uma por
  // mensagem, na ordem; o "reenviar" de uma manda só ela.
  const lotes: Anexo[][] = anexosNumaMensagem.value
    ? [todos]
    : (opcoes?.so != null ? todos.filter((a) => a.id === opcoes.so) : todos).map((a) => [a])
  const ultimo = anexos.value[anexos.value.length - 1]
  let vista = ultimaVista(d)
  let confirmar = opcoes?.confirmar === true
  let saiu = 0
  let emailNaFila = false
  let repetidas = 0
  let falhou = 0
  let incerta = false
  let simulada = false
  let parou = ''
  enviandoFoto.value = true
  enviandoIds.add(id)
  try {
    for (const lote of lotes) {
      // Trocou de conversa no meio: o resto fica (a lista é desta conversa).
      if (!aberta(id) || !lote.every((a) => anexos.value.includes(a))) break
      // A legenda: no ML vai com a mensagem; no Zap (opcional), com a ÚLTIMA imagem.
      const legendaDoLote = envioFoto.value?.legenda_obrigatoria || (envioFoto.value?.legenda_permitida && lote.includes(ultimo)) ? legenda : ''
      for (const a of lote) { a.estado = 'enviando'; a.erro = undefined }
      let r = await postarAnexos(id, lote, legendaDoLote, vista, confirmar)
      if (r.tipo === 'trava' && r.code === 'conversa_mudou') {
        // Alguém respondeu enquanto a pessoa montava: ela confere e decide.
        if (!aberta(id) || !confirm(`${r.texto}\n\n${r.motivos.join('\n')}\n\nMandar ${todos.length > 1 ? 'os anexos' : 'o anexo'} mesmo assim?`)) {
          for (const a of lote) a.estado = 'pendente'
          break
        }
        confirmar = true
        r = await postarAnexos(id, lote, legendaDoLote, vista, true)
      }
      if (r.tipo === 'trava' && ehEmail.value && CODIGOS_CONFIRMAVEIS.has(r.code)) {
        // E-mail: o "não responder"/já respondido/outro destinatário — a pessoa decide.
        if (!aberta(id) || !confirm(`${r.texto}\n\n${r.motivos.join('\n')}\n\nMandar o e-mail com ${todos.length > 1 ? 'os anexos' : 'o anexo'} mesmo assim?`)) {
          for (const a of lote) a.estado = 'pendente'
          break
        }
        r = await postarAnexos(id, lote, legendaDoLote, vista, confirmar, true)
      }
      if (r.tipo === 'saiu' || r.tipo === 'recusou') vista = r.mensagem?.id && RE_UUID.test(r.mensagem.id) ? r.mensagem.id : vista
      if (r.tipo === 'saiu') {
        for (const a of lote) a.estado = r.incerta ? 'incerta' : 'enviada'
        emailNaFila = r.mensagem?.status === 'enviando' && r.mensagem.email?.tipo === 'resposta'
        simulada = envioSimulado(r.mensagem, props.flags, d.conversa.plataforma)
        if (r.incerta) { incerta = true; parou = 'Não deu para confirmar se saiu — confira na plataforma antes de mandar o resto.'; break }
        saiu += lote.length
      } else if (r.tipo === 'recusou') {
        for (const a of lote) { a.estado = 'falhou'; a.erro = `A plataforma recusou: ${r.erro}` }
        falhou += lote.length
      } else if (r.tipo === 'sem_resposta') {
        for (const a of lote) { a.estado = 'incerta'; a.erro = 'Sem resposta do servidor — pode ter saído.' }
        incerta = true
        parou = 'Espere a conversa atualizar antes de mandar de novo.'
        break
      } else if (r.code === 'envio_repetido') {
        // A trava de repetida: esta mesma imagem saiu há menos de 2 min.
        for (const a of lote) { a.estado = 'enviada'; a.erro = 'Já tinha saído há pouco — não foi de novo.' }
        repetidas += lote.length
      } else {
        for (const a of lote) { a.estado = 'falhou'; a.erro = [r.texto, ...r.motivos].join(' — ') }
        falhou += lote.length
        if (!r.seguir) { parou = r.texto; break }
      }
    }
  } finally {
    // O que não chegou a ir (parou no meio) volta a pendente.
    for (const a of anexos.value) if (a.estado === 'enviando') a.estado = 'pendente'
    enviandoFoto.value = false
    fimDoEnvioDeAnexos(id, vista, {
      previstos: lotes.reduce((n, lote) => n + lote.length, 0),
      saidos: saiu + repetidas,
      restantes: anexos.value.filter((a) => a.estado !== 'enviada').length,
    })
    enviandoIds.delete(id)
    void andarFila(id)
  }
  const sim = simulada ? 'simulador: não chegou ao comprador' : undefined
  if (!aberta(id)) return
  if (anexos.value.length && anexos.value.every((a) => a.estado === 'enviada')) {
    descartarFoto()
    const linhas = [...(repetidas ? [`${repetidas === 1 ? 'Um já tinha saído' : `${repetidas} já tinham saído`} há pouco — não foi de novo.`] : []), ...(sim ? [sim] : [])]
    if (emailNaFila) toasts.info(AVISO_EMAIL_NA_FILA.titulo, AVISO_EMAIL_NA_FILA.texto)
    else if (saiu) toasts.success(saiu === 1 ? 'Anexo enviado' : `${saiu} anexos enviados`, linhas.length ? linhas : undefined)
    else toasts.warning('Nada foi enviado de novo', linhas)
  } else if (incerta) {
    toasts.warning('Não deu para confirmar o envio de um anexo — pode ter saído', parou || 'Confira na plataforma e marque no balão se saiu.')
  } else if (falhou) {
    toasts.error(falhou === 1 ? 'Um anexo NÃO saiu' : `${falhou} anexos NÃO saíram`, [...(saiu ? [`${saiu} saíram.`] : []), parou || 'Veja qual abaixo e reenvie só ele.'])
  } else if (saiu) {
    toasts.success(saiu === 1 ? 'Anexo enviado' : `${saiu} anexos enviados`, sim)
  }
  await carregar(id, true)
}

// ─── "tentar de novo" na resposta que a plataforma recusou ──────────────────
// Só texto, só com o envio ligado (a mesma caixa que enviaria agora), e só na
// última tentativa: se depois dela saiu outra resposta da loja, não aparece.
// Foto recusada: a pessoa anexa de novo (a imagem não fica guardada).
const tentandoId = ref<string | null>(null)
function podeTentarDeNovo(m: Mensagem): boolean {
  const d = detalhe.value
  if (!d || !props.canEdit || observacao.value || !d.envio.pode_enviar) return false
  // A foto e o vídeo (19/11/2026) com legenda não: o de novo mandaria só o texto.
  // O PDF com texto (pós-venda do ML, e-mail — 02/12/2026) também não: sairia sem o arquivo.
  if (m.status !== 'falhou' || lado(m) !== 'loja' || !m.texto || m.tipo === 'imagem' || m.tipo === 'video' || m.tipo === 'arquivo') return false
  // A apagada (03/11/2026) saiu e foi apagada de propósito: mandar de novo não.
  if (m.apagada) return false
  if (m.origem !== 'davinci_humano' && m.origem !== 'davinci_ia') return false
  // Com mensagem na fila, o de novo passaria na frente dela.
  if (enviando.value || incertos.has(d.conversa.id) || filaDaConversa.value.length) return false
  const t = ts(m)
  // A apagada depois desta (03/11/2026) também conta como tentativa que saiu:
  // ela chegou ao comprador e foi tirada de propósito — sem isto, apagar a
  // resposta nova fazia o "tentar de novo" voltar na recusada mais antiga.
  return !d.mensagens.some((x) => x.id !== m.id && lado(x) === 'loja' && (x.status !== 'falhou' || x.apagada) && ts(x) >= t)
}
async function tentarDeNovo(m: Mensagem) {
  const d = detalhe.value
  if (!d || !m.texto || tentandoId.value || !podeTentarDeNovo(m)) return
  if (!confirm('Mandar de novo esta resposta?\n\nA plataforma recusou da primeira vez — ela NÃO chegou ao comprador.')) return
  // Avaliação: a de novo também sai em PÚBLICO.
  if (!confirmaSePublica(d.conversa.canal, m.texto)) return
  const id = d.conversa.id
  const body: Record<string, unknown> = { texto: m.texto }
  const vista = ultimaVista(d)
  if (vista) body.ultima_vista_id = vista
  // E-mail: de novo para o MESMO e-mail que a resposta respondia (sem o id, o
  // servidor responderia o mais novo).
  const mailId = m.email?.tipo === 'resposta' ? m.email.message_id : null
  if (mailId) body.mail_message_id = mailId
  tentandoId.value = m.id
  enviandoIds.add(id)
  try {
    const r = await api<{ mensagem: Mensagem }>(`/api/atendimento/conversas/${encodeURIComponent(id)}/responder`, { method: 'POST', body })
    const nova = r?.mensagem
    anotarSaidaDeFora(id, nova?.id)
    if (nova?.status === 'falhou') toasts.error('A plataforma recusou de novo', erroDoBalao(nova))
    else if (nova?.status === 'revisar') toasts.warning('Não deu para confirmar o envio', ehZap.value ? ZAP_REVISAR.toast : 'Pode ter saído. Confira na plataforma e marque no balão se saiu.')
    else if (nova?.status === 'enviando' && nova.email?.tipo === 'resposta') toasts.info(AVISO_EMAIL_NA_FILA.titulo, AVISO_EMAIL_NA_FILA.texto)
    else toasts.success('Resposta enviada')
  } catch (e: any) {
    const code = e?.data?.detail?.code
    const st = statusDoErro(e)
    if (!code && (!st || st >= 500)) toasts.warning('Não deu para confirmar o envio — pode ter saído', 'Espere a conversa atualizar antes de tentar de novo.')
    else {
      const er = erroDaApi(e, 'Não consegui mandar de novo')
      toasts.error(er.texto, er.motivos)
    }
  } finally {
    enviandoIds.delete(id)
    tentandoId.value = null
  }
  if (aberta(id)) await carregar(id, true)
}

// ─── "apagar" a mensagem da loja (03/11/2026, o "Retirar" do Duoke) ─────────
// Só onde o servidor diz que dá (`pode_apagar_ate`: a mensagem que o DaVinci
// mandou no chat da Shopee, nos minutos que a plataforma deixa) — a tela não
// fixa plataforma nem prazo. O relógio de 30 s (`agora`) tira o botão depois
// do prazo; a contagem de segundos é do AtendimentoApagar.
const apagandoId = ref<string | null>(null)
function podeApagar(m: Mensagem, de: string | null): boolean {
  if (!props.canEdit || de || lado(m) !== 'loja' || !m.pode_apagar_ate) return false
  const ate = Date.parse(m.pode_apagar_ate)
  return !Number.isNaN(ate) && agora.value < ate
}
async function apagar(m: Mensagem) {
  const d = detalhe.value
  if (!d || apagandoId.value || !podeApagar(m, null)) return
  if (!confirm('Apagar esta mensagem?\n\nO comprador deixa de ver esta mensagem. Não dá para desfazer.')) return
  const id = d.conversa.id
  apagandoId.value = m.id
  // O recarregar fica DENTRO do try (03/11/2026): o botão segue travado até a
  // conversa nova chegar — o recarregar silencioso pode demorar (o cartão do
  // cliente vai à loja), e um segundo clique nesse meio ouviria o 409.
  try {
    const r = await api<{ ia_pausada?: boolean }>(`/api/atendimento/mensagens/${encodeURIComponent(m.id)}/apagar`, { method: 'POST' })
    // A mensagem volta já apagada (sem `pode_apagar_ate`): o balão troca na
    // hora — o selo aparece e o botão some, como no "conferir".
    const nova = comoObjeto<Mensagem>(r, 'mensagem')
    if (nova && detalhe.value?.conversa.id === id) {
      detalhe.value.mensagens = detalhe.value.mensagens.map((x) => (x.id === nova.id ? { ...x, ...nova } : x))
    }
    // A resposta traz a conversa recalculada (volta para "Falta responder" se
    // era a resposta): a linha da lista acompanha.
    const c = comoObjeto<ConversaDetalhe>(r, 'conversa')
    if (c) emit('mudou', c)
    toasts.success('Mensagem apagada', r?.ia_pausada ? 'O comprador não vê mais. A IA pausou nesta conversa para não mandar o mesmo de novo.' : 'O comprador não vê mais (ele pode ter lido antes).')
    if (aberta(id)) await carregar(id, true)
  } catch (e: any) {
    const det = e?.data?.detail
    const code = det && typeof det === 'object' ? det.code : null
    const st = statusDoErro(e)
    // Sem código e sem resposta (rede caiu) ou 5xx: a Shopee pode ter apagado
    // antes de o servidor responder — a mesma régua do "tentar de novo".
    if (code === 'apagar_incerto' || (!code && (!st || st >= 500))) {
      toasts.warning('Não deu para confirmar se apagou — confira na Shopee', 'Se ainda aparece lá, dá para tentar apagar de novo dentro do prazo.')
    } else if (code === 'plataforma_recusou') {
      toasts.error(ERROS.plataforma_recusou, typeof det.erro === 'string' && det.erro ? [det.erro] : undefined)
    } else {
      const er = erroDaApi(e, 'Não consegui apagar')
      toasts.error(er.texto, er.motivos)
    }
    if (aberta(id)) await carregar(id, true)
  } finally {
    apagandoId.value = null
  }
}

// ─── painel do pedido ───────────────────────────────────────────────────────
// Tela larga (≥ 1400 px): coluna fixa, recolhível (lembrado no navegador).
// Tela menor: abre por cima, como gaveta.
// 1400 px: com a barra de lojas e a lista ao lado, abaixo disso a conversa
// ficava estreita demais com o painel fixo.
const telaLarga = useMediaQuery('(min-width: 1400px)')
const RECOLHIDO_KEY = 'davinci.atendimento.pedidoRecolhido'
const recolhido = ref(false)
const gaveta = ref(false)
onMounted(() => {
  try {
    recolhido.value = localStorage.getItem(RECOLHIDO_KEY) === '1'
  } catch {
    // sem localStorage — começa aberto
  }
})
function alternarPedido() {
  if (telaLarga.value) {
    recolhido.value = !recolhido.value
    try {
      localStorage.setItem(RECOLHIDO_KEY, recolhido.value ? '1' : '0')
    } catch {
      // só não lembra
    }
  } else {
    gaveta.value = !gaveta.value
  }
}
const pedidoVisivel = computed(() => (telaLarga.value ? !recolhido.value : gaveta.value))
// "E-mails da venda" no painel (RF5): a conversa (ou a venda dela) tem e-mail?
// O número muda quando chega e-mail — o bloco relê.
const emailsSinal = computed(() => sinalDeEmails(abasDados.value, detalhe.value?.mensagens))
const emailsVendaRef = ref<{ carregar: () => Promise<void> } | null>(null)

// Troca de conversa: guarda o que estava escrito na anterior, limpa o estado
// da tela e abre a nova. Fica no fim do setup porque roda na hora (immediate)
// e mexe em estado declarado lá embaixo.
// E-mail: o escolhido, a confirmação, a trava da prévia e os cartões eram da anterior.
watch(() => props.conversaId, () => {
  emailResponder.value = null
  confirmouNaoResponde.value = false
  travaEmail.value = null
  geracaoCartoes++
  cartoesLidos.clear()
  cartoesEmail.value = {}
})
watch(() => props.conversaId, (novo, velho) => {
  if (velho) {
    guardar(velho)
    // O aviso de envio e a pergunta "a sugestão estava boa?" ficam com a
    // conversa em que apareceram — voltam quando ela for aberta de novo.
    if (erroEnvio.value) errosGuardados.set(velho, erroEnvio.value)
    if (aval.rascunhoId && !aval.nota) avaliacoesGuardadas.set(velho, { id: aval.rascunhoId, usada: aval.usada })
  }
  detalhe.value = null
  erro.value = null
  erroEnvio.value = errosGuardados.get(novo) ?? null
  errosGuardados.delete(novo)
  atualizacaoFalhou.value = false
  descarte.aberto = false
  descarte.motivo = ''
  menuModelos.value = false
  balaoNaoPrecisa.value = false
  gaveta.value = false
  contaEscolhida.value = ''
  imagemAberta.value = null
  fotoFalhou.value = {}
  destacadaId.value = null
  // Item 3: o painel e a foto são DESTA conversa; a nota em escrita fica
  // guardada no AtendimentoNota (por conversa).
  painelDados.value = null
  painelErro.value = null
  // A garantia também (e o modal de vínculo fecha).
  garantiaSituacao.value = null
  garantiaErro.value = null
  vincularAberto.value = false
  // O cartão da reclamação relê sozinho (watch do conversaId dele).
  reclamacoesDados.value = null
  reclamacoesQtd.value = 0
  // O da avaliação também; o que ele trouxe era da conversa anterior.
  avaliacoesDados.value = null
  // As abas são da conversa: a nova começa na aba DELA.
  abasDados.value = null
  abaAtiva.value = null
  abasPendentes.value = false
  modoCaixa.value = 'responder'
  descartarFoto()
  limparAval()
  const av = avaliacoesGuardadas.get(novo)
  if (av) {
    aval.rascunhoId = av.id
    aval.usada = av.usada
    avaliacoesGuardadas.delete(novo)
  }
  const g = guardados.get(novo)
  texto.value = g?.texto || ''
  prefill.value = g?.prefill || ''
  cartaoExternoAberto.value = true
  baseRascunhoId.value = g?.base || null
  rejeitadaId.value = g?.rejeitada || null
  // Só no navegador: no servidor a resposta chegaria depois de a página já
  // ter sido desenhada (e o navegador busca de novo de qualquer jeito).
  if (import.meta.client) {
    void carregar(novo)
    void carregarPainel(novo)
    esperarAbas(novo)
    void carregarAbas(novo)
    void carregarGarantia(novo)
  }
}, { immediate: true })
</script>

<template>
  <div class="relative flex min-h-0 min-w-0 flex-1">
    <!-- conversa -->
    <div class="flex min-h-0 min-w-0 flex-1 flex-col">
      <div v-if="erro && !detalhe" class="m-3 space-y-2 rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-400">
        <div>{{ erro }}</div>
        <div class="flex gap-3 text-xs">
          <button type="button" class="underline" @click="carregar(conversaId)">tentar de novo</button>
          <button type="button" class="underline lg:hidden" @click="emit('voltar')">voltar para a lista</button>
        </div>
      </div>

      <div v-else-if="!detalhe" class="flex flex-1 items-center justify-center gap-2 text-sm text-muted-foreground">
        <Loader2 class="size-4 animate-spin" /> abrindo a conversa…
      </div>

      <template v-else-if="conversa">
        <!-- cabeçalho: como o Duoke — quem mandou, a loja com o ícone da plataforma e o nº do pedido -->
        <div class="shrink-0 border-b px-3 py-2">
          <!-- Quem é e o que é; os botões ficam na linha de baixo (a barra), e o
               nome do comprador nunca some. -->
          <div class="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
            <button type="button" class="-ml-1 rounded p-1 hover:bg-muted lg:hidden" title="voltar para a lista" aria-label="voltar para a lista" @click="emit('voltar')">
              <ArrowLeft class="size-4" />
            </button>
            <AtendimentoAvatar :nome="conversa.comprador_nome || conversa.pedido_marketplace" :foto="conversa.comprador_avatar" :tamanho="36" />
            <div class="min-w-[12rem] flex-1">
              <div class="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                <h2 class="min-w-0 truncate text-[15px] font-semibold leading-6">{{ titulo(conversa) }}</h2>
                <!-- Etiqueta = status atual (item 2): clicar troca à mão. O Instagram
                     (só leitura) não tem etiqueta. -->
                <AtendimentoEtiqueta
                  v-if="!conversa.somente_leitura"
                  :etiqueta="conversa.etiqueta"
                  :secundarias="conversa.etiquetas_secundarias"
                  :manual="conversa.etiqueta_manual"
                  :desde="conversa.etiqueta_desde"
                  :estrelas="conversa.avaliacao_estrelas"
                  :editavel="canEdit"
                  :conversa-id="conversa.id"
                  :historico="detalhe.etiqueta_historico"
                  @trocada="aoTrocarEtiqueta"
                />
                <span class="hidden h-4 w-px bg-border sm:block" aria-hidden="true" />
                <span class="inline-flex min-w-0 items-center gap-1 text-[13px]" :title="`${plataformaInfo(conversa.plataforma).nome} · ${conversa.conta || ''}`">
                  <AtendimentoIconePlataforma :plataforma="conversa.plataforma" :tamanho="15" />
                  <span class="truncate">{{ conversa.conta || plataformaInfo(conversa.plataforma).nome }}</span>
                  <span v-if="seloCanal" class="rounded bg-muted px-1 text-[10px] text-muted-foreground" data-selo-canal>{{ seloCanal }}</span>
                </span>
                <button
                  v-if="conversa.pedido_marketplace"
                  type="button"
                  class="inline-flex items-center gap-0.5 rounded px-1 font-mono text-xs text-muted-foreground hover:bg-muted"
                  title="copiar nº do pedido"
                  @click="copiarTexto(conversa.pedido_marketplace, 'Nº do pedido')"
                >
                  <Hash class="size-3" />{{ conversa.pedido_marketplace }}<Copy class="ml-0.5 size-3 opacity-60" />
                </button>
              </div>
              <div class="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
                <!-- quem é o comprador para a loja: o alerta vem primeiro (muda o tom da resposta) -->
                <span
                  v-for="sn in cliente?.sinais || []"
                  :key="sn"
                  class="inline-flex items-center gap-0.5 rounded px-1.5 py-px text-[10px] font-medium"
                  :class="SINAIS_CLIENTE[sn].cls"
                  :title="SINAIS_CLIENTE[sn].hint"
                >
                  <TriangleAlert v-if="SINAIS_CLIENTE[sn].alerta" class="size-3" aria-hidden="true" />{{ SINAIS_CLIENTE[sn].label }}
                </span>
                <!-- Sem loja (Amazon sem conta) não há modo: nada de "Observar" inventado. -->
                <span v-if="!conversa.somente_leitura && detalhe.envio.modo && canalExterno !== 'carrinho'" class="rounded px-1.5 py-px text-[10px] font-medium" :class="modo.cls" :title="`modo da conta: ${modo.hint}`">{{ modo.label }}</span>
                <!-- O Direct do Instagram e o carrinho do site: nada sai daqui (não
                     é modo de loja que se troca — é o canal). -->
                <span
                  v-if="conversa.somente_leitura || canalExterno === 'carrinho'"
                  class="inline-flex items-center gap-0.5 rounded bg-muted px-1.5 py-px text-[10px] font-medium"
                  :title="canalExterno === 'carrinho' ? 'carrinho do site: o DaVinci só lê — nada é mandado ao lojista' : 'Direct do Instagram: o DaVinci só lê — responda pela caixa de entrada do Instagram'"
                  data-selo-so-leitura
                ><Lock class="size-3" aria-hidden="true" /> só leitura</span>
                <span v-if="prazo" class="rounded px-1.5 py-px font-medium" :class="prazo.cls" :title="prazo.titulo">{{ prazo.texto }}</span>
                <!-- "Não precisa" não é "respondida": ninguém respondeu, alguém decidiu que não precisava. -->
                <span v-else-if="conversa.sem_resposta_necessaria" class="inline-flex items-center gap-0.5 rounded bg-muted px-1.5 py-px"><MailX class="size-3.5" /> não precisa de resposta</span>
                <span v-else-if="conversa.situacao === 'respondida'" class="inline-flex items-center gap-0.5 text-emerald-700 dark:text-emerald-300"><CheckCheck class="size-3.5" /> respondida</span>
                <span v-if="conversa.atribuido_a" class="rounded bg-sky-500/15 px-1.5 py-px text-sky-700 dark:text-sky-300">com {{ atribuidaAMim ? 'você' : (conversa.atribuido_a_nome || 'alguém') }}</span>
                <span v-if="conversa.ia_pausada" class="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-px"><Bot class="size-3" /> IA pausada</span>
                <span v-if="conversa.anuncio_titulo" class="min-w-0 max-w-full truncate" :title="conversa.anuncio_titulo">{{ canalExterno === 'comentario' ? 'Publicação' : 'Anúncio' }}: {{ conversa.anuncio_titulo }}</span>
              </div>
            </div>
          </div>
          <!-- A BARRA (14/12/2026, o Eduardo: "tire os símbolos, reduza as mensagens,
               melhore a distribuição"): embaixo do nome, à esquerda, só com texto
               curto — igual no celular. Primeiro o que se faz com a conversa; depois
               do traço, o que é da loja. -->
          <div class="mt-1.5 flex flex-wrap items-center gap-1" data-barra-conversa>
            <template v-if="!conversa.somente_leitura && canEdit">
              <Button
                size="sm"
                variant="outline"
                class="h-7 px-2 text-xs"
                :disabled="!!acao || !meuId"
                :title="atribuidaAMim ? 'soltar: a conversa volta para a fila de todos (e a IA pode voltar a responder sozinha)' : conversa.atribuido_a ? `está com ${conversa.atribuido_a_nome || 'outra pessoa'} — assumir` : 'atribuir a mim (a IA continua sugerindo, mas não responde sozinha)'"
                :aria-label="atribuidaAMim ? 'soltar a conversa' : 'atribuir a mim'"
                @click="atribuir"
              >{{ atribuidaAMim ? 'Soltar' : 'Atribuir' }}</Button>
              <Button
                v-if="!semPainelDePedido"
                size="sm"
                variant="outline"
                class="h-7 px-2 text-xs"
                :disabled="!!acao"
                :title="conversa.ia_pausada ? 'a IA está pausada nesta conversa — voltar a sugerir' : 'pausar a IA nesta conversa (ela para de sugerir e de enviar aqui)'"
                :aria-label="conversa.ia_pausada ? 'retomar a IA nesta conversa' : 'pausar a IA nesta conversa'"
                @click="pausarIa"
              >{{ conversa.ia_pausada ? 'Retomar IA' : 'Pausar IA' }}</Button>
              <!-- Só o do comentário/menção das redes (fora do número, sem Enviar:
                   responde-se pelo cartão). O do chat e o da Amazon (com o balão do
                   link) ficam do lado do Enviar desde 16/11/2026 (naoPrecisaDoRodape). -->
              <Button
                v-if="canalExterno === 'comentario'"
                size="sm"
                variant="outline"
                class="h-7 px-2 text-xs"
                :disabled="!!acao"
                :title="conversa.sem_resposta_necessaria ? 'desfazer: volta para a fila' : 'não precisa de resposta (elogio, emoji): sai do Falta responder, continua no Mídia'"
                :aria-label="conversa.sem_resposta_necessaria ? 'precisa de resposta' : 'não precisa de resposta'"
                @click="naoPrecisa"
              >{{ conversa.sem_resposta_necessaria ? 'Precisa de resposta' : 'Não precisa' }}</Button>
              <Button
                size="sm"
                variant="outline"
                class="h-7 px-2 text-xs"
                :disabled="!!acao"
                :title="conversa.situacao === 'fechada' ? 'reabrir a conversa' : 'fechar a conversa (sai da fila; pede confirmação)'"
                @click="fecharOuReabrir"
              >{{ conversa.situacao === 'fechada' ? 'Reabrir' : 'Fechar' }}</Button>
            </template>
            <!-- Não lida (03/11/2026): a bolinha e o "Falta responder" voltam para todos.
                 Some na conversa do número (16/11/2026, `naoLidaVisivel`): quem traz a
                 bolinha de volta ali é o "Precisa de resposta" do rodapé. No e-mail, fica. -->
            <Button
              v-if="naoLidaVisivel"
              size="sm"
              variant="outline"
              class="h-7 px-2 text-xs"
              :disabled="marcandoNaoLida"
              title="marcar como não lida: a bolinha e o Falta responder voltam para todos"
              aria-label="Marcar como não lida"
              data-nao-lida
              @click="marcarNaoLida"
            >Não lida</Button>
            <span v-if="tracoDaBarra" class="mx-1 h-4 w-px shrink-0 bg-border" aria-hidden="true" data-barra-traco />
            <AtendimentoEmailVenda
              ref="emailsVendaRef"
              v-if="!conversa.email && conversa.plataforma !== 'site' && !canalExterno"
              :conversa-id="conversa.id"
              :pedido="conversa.pedido_marketplace"
              :sinal="emailsSinal"
              toolbar
            />
            <!-- Só abre o caso na Amazon (outra aba): vale até para quem só lê. -->
            <Button
              v-if="amazon.caso"
              as="a"
              size="sm"
              variant="outline"
              class="h-7 px-2 text-xs"
              :href="amazon.caso"
              target="_blank"
              rel="noopener noreferrer"
              title="abrir este caso no Seller Central (outra aba)"
              aria-label="Abrir no Seller Central"
            >Seller Central</Button>
            <!-- Temu/AliExpress: a tela de chat do Seller Center (a lista de
                 conversas — não há link por conversa), onde se responde. -->
            <Button
              v-else-if="sellerCenter"
              as="a"
              size="sm"
              variant="outline"
              class="h-7 px-2 text-xs"
              :href="sellerCenter.url"
              target="_blank"
              rel="noopener noreferrer"
              :title="`responder no ${sellerCenter.nome}: abre a tela de chat de lá (outra aba; se pedir login, abra pelo perfil da conta no AdsPower)`"
              aria-label="Abrir no Seller Center"
            >Seller Center</Button>
            <!-- Magalu: a tela da caixa no Portal do Seller (a lista daquela
                 caixa — não há link por conversa). Vale até para quem só lê. -->
            <Button
              v-else-if="portal"
              as="a"
              size="sm"
              variant="outline"
              class="h-7 px-2 text-xs"
              :href="portal.url"
              target="_blank"
              rel="noopener noreferrer"
              :title="`abrir a caixa ${canalLabel(conversa.canal) || ''} no ${portal.nome} (outra aba) — lá a conversa se acha pelo comprador`"
              aria-label="Abrir no portal"
            >Portal</Button>
            <!-- Ver anúncio (03/11/2026): a página pública do anúncio, a que o
                 comprador vê, numa aba nova deste navegador (sem AdsPower). Vale
                 até para quem só lê. Lendo o painel ou sem anúncio, não aparece. -->
            <AtendimentoVerAnuncio
              v-if="!conversa.somente_leitura && !semPainelDePedido"
              :anuncios="painelDados?.anuncios ?? null"
              :carregando="painelCarregando"
            />
            <!-- 🖥 AdsPower: o perfil da loja desta conversa, no computador de quem
                 clicou (RF11). Desligado com o porquê quando não há perfil. -->
            <AtendimentoAdsPower
              v-if="!conversa.somente_leitura && !semPainelDePedido"
              :conversa-id="conversa.id"
              :perfil="painelDados?.adspower ?? null"
              :carregando="painelCarregando"
              :can-edit="canEdit"
            />
            <!-- Carrinho/comentário: não há pedido — o botão recolhe e mostra o
                 cartão do topo. -->
            <Button
              v-if="canalExterno"
              size="sm"
              variant="outline"
              class="h-7 px-2 text-xs"
              :title="cartaoExternoAberto ? 'recolher o cartão' : 'mostrar o cartão'"
              :aria-expanded="cartaoExternoAberto"
              data-alternar-cartao
              @click="cartaoExternoAberto = !cartaoExternoAberto"
            >{{ canalExterno === 'carrinho' ? 'Carrinho' : 'Publicação' }}</Button>
            <!-- Só com o painel fechado (aberto, quem fecha é o X dele). O Zap
                 (19/10/2026) não tem pedido: nem o botão, nem o painel. -->
            <Button v-else-if="!semPainelDePedido && !pedidoVisivel" size="sm" variant="outline" class="h-7 px-2 text-xs" title="mostrar o pedido" @click="alternarPedido">Pedido</Button>
          </div>
        </div>

        <!-- Caixa Humano (09/10/2026): a conversa precisa de pessoa — por que a
             IA não responde esta (os motivos da triagem; o motivo inteiro da IA,
             quando ela sugeriu, fica no painel da sugestão). Some quando alguém
             responde. Da loja fora dos modos da Caixa Humano (14/10/2026: em
             Observar, o Duoke responde) ela não está lá: "Precisa de pessoa".
             Laranja quando é a espera da IA ("A IA não respondeu", 14/10/2026).
             Recolhe pelo nome (28/10/2026): fica numa linha, com os primeiros
             motivos. -->
        <div
          v-if="conversa.humano"
          class="flex shrink-0 items-start gap-1 border-b px-3 py-1 text-xs"
          :class="corHumano(conversa.humano).faixa"
          role="note"
          :title="conversa.humano.na_caixa === false ? tituloForaDaCaixaHumano : undefined"
          data-faixa-humano
        >
          <button
            type="button"
            class="-ml-1 inline-flex shrink-0 items-center gap-1 rounded px-1 font-semibold hover:bg-amber-500/10 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary"
            :aria-expanded="caixaHumanoAberta"
            :title="caixaHumanoAberta ? 'minimizar (fica numa linha, a conversa ganha altura)' : 'mostrar todos os motivos'"
            data-faixa-humano-alternar
            @click="alternarCaixaHumano"
          >
            <ChevronDown v-if="caixaHumanoAberta" class="size-3.5 shrink-0" aria-hidden="true" />
            <ChevronRight v-else class="size-3.5 shrink-0" aria-hidden="true" />
            <UserRound class="size-3.5 shrink-0" aria-hidden="true" />
            <span>{{ faixaHumano(conversa.humano).nome }}</span>
          </button>
          <span v-show="caixaHumanoAberta" class="min-w-0 flex-1" data-faixa-humano-corpo>— {{ faixaHumano(conversa.humano).frase }}: {{ rotulosHumano(conversa.humano).join(' · ') }}</span>
          <span
            v-if="!caixaHumanoAberta"
            class="min-w-0 flex-1 cursor-pointer truncate"
            :title="rotulosHumano(conversa.humano).join(' · ')"
            data-faixa-humano-resumo
            @click="alternarCaixaHumano"
          >{{ resumoHumano(conversa.humano) }}</span>
          <!-- Reembolso fora da plataforma (3/6, 17/11/2026): abre a aba Pedido no bloco. -->
          <button
            v-if="atalhoReembolso"
            type="button"
            class="ml-auto inline-flex shrink-0 items-center gap-1 rounded px-1 underline hover:bg-amber-500/10 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary"
            title="abre a aba Pedido no bloco Reembolso ao cliente (lançar o reembolso pelo pedido)"
            data-atalho-reembolso
            @click="verReembolsoNoPedido"
          >
            <HandCoins class="size-3.5" aria-hidden="true" /> lançar reembolso
          </button>
        </div>
        <!-- faixas: bloqueio, janela, fechada, não precisa, Ag. cancelamento -->
        <!-- Conversa da reclamação/mediação (canal 'reclamacao'). Desde 28/10/2026
             a MENSAGEM sai por aqui (ao comprador ou ao mediador, o que o ML
             liberar); as ações (reembolso, devolução, abrir mediação) seguem na
             plataforma. Bloqueada = o ML não deixa a loja escrever agora — a
             frase diz por quê; "reabrir" não faz sentido aqui. -->
        <div v-if="conversa.canal === 'reclamacao'" class="shrink-0 border-b border-red-500/30 bg-red-500/10 px-3 py-1.5 text-xs text-red-700 dark:text-red-300" data-faixa-reclamacao>
          <template v-if="destinosReclamacao.length">
            <ShieldCheck class="mr-1 inline size-3.5" />Reclamação: a mensagem sai pela própria reclamação, {{ destinosReclamacao.length > 1 ? 'para quem você escolher na caixa' : destinosReclamacao[0].chave === 'mediador' ? 'só para o mediador (na mediação o ML não deixa falar direto com o comprador)' : 'para o comprador' }}. Reembolso, devolução e abrir mediação: {{ abrirEm(conversa.plataforma, plataformaInfo(conversa.plataforma).nome).replace(/^Abrir /, '') }} (botão "{{ abrirEm(conversa.plataforma, plataformaInfo(conversa.plataforma).nome) }}" no cartão).
          </template>
          <!-- Devolução do TikTok (18/11/2026): a decisão sai pelo bloco da aba Pedido. -->
          <template v-else-if="conversa.plataforma === 'tiktok'">
            <Lock class="mr-1 inline size-3.5" />{{ FAIXA_DEVOLUCAO_TIKTOK }}
            <button v-if="!semPainelDePedido" type="button" class="underline hover:opacity-80" data-faixa-ver-bloco @click="verBlocoDaDevolucao">ver o bloco</button>
          </template>
          <template v-else>
            <Lock class="mr-1 inline size-3.5" />{{ conversa.situacao === 'bloqueada' && conversa.bloqueio_motivo ? conversa.bloqueio_motivo : 'Reclamação: o Mercado Livre não liberou mensagem da loja agora.' }} Ações: botão "{{ abrirEm(conversa.plataforma, plataformaInfo(conversa.plataforma).nome) }}" no cartão abre no perfil da conta.
          </template>
        </div>
        <!-- Conversa da avaliação de venda (canal 'avaliacao', RF8): a resposta é
             PÚBLICA; no ML ela nasce bloqueada porque a opinião não tem resposta
             pela API — não é a plataforma que fechou, e "reabrir" não serve. -->
        <div v-else-if="conversa.canal === 'avaliacao'" class="shrink-0 border-b border-yellow-500/40 bg-yellow-400/15 px-3 py-1.5 text-xs text-yellow-900 dark:text-yellow-200" data-faixa-avaliacao>
          <template v-if="conversa.situacao === 'bloqueada'">
            <Lock class="mr-1 inline size-3.5" />Avaliação {{ plataformaInfo(conversa.plataforma).de }} — {{ conversa.bloqueio_motivo || 'a plataforma não deixa responder a avaliação pela API.' }} O botão fica no cartão acima; se for o caso, fale com o comprador pelo pós-venda.
          </template>
          <template v-else>
            <Globe class="mr-1 inline size-3.5" />Avaliação de venda: a resposta é PÚBLICA — aparece no anúncio, para qualquer comprador.
          </template>
        </div>
        <!-- Carrinho abandonado do site (RF9): só leitura POR ESCOLHA — nada vai
             ao lojista pelo DaVinci (sem lembrete por enquanto). -->
        <div v-else-if="canalExterno === 'carrinho'" class="shrink-0 border-b border-teal-500/30 bg-teal-500/10 px-3 py-1.5 text-xs text-teal-900 dark:text-teal-200" data-faixa-carrinho>
          <Lock class="mr-1 inline size-3.5" />Carrinho abandonado no site {{ conversa.conta || '' }}: só leitura — nada é mandado ao lojista pelo DaVinci. Fale com ele pelo contato do cartão e, depois, marque como resolvido.
        </div>
        <!-- Comentário/menção das redes (RF7): a resposta é PÚBLICA e sai pelo
             cartão da publicação (atrás do envio, como a avaliação). -->
        <div v-else-if="canalExterno === 'comentario'" class="shrink-0 border-b border-pink-500/30 bg-pink-500/10 px-3 py-1.5 text-xs text-pink-900 dark:text-pink-200" data-faixa-comentario>
          <Globe class="mr-1 inline size-3.5" />{{ ehMencao ? 'Menção' : 'Comentário' }} no {{ plataformaInfo(conversa.plataforma).nome }}: a resposta é PÚBLICA — aparece na publicação, para qualquer pessoa. Responda pelo cartão da publicação ("Direct" manda uma mensagem privada).<template v-if="flags && !flags.envio_ativo"> Por enquanto o envio pelo DaVinci está desligado: responda pelo app do {{ plataformaInfo(conversa.plataforma).nome }}.</template>
        </div>
        <div v-else-if="conversa.situacao === 'bloqueada'" class="shrink-0 border-b border-red-500/30 bg-red-500/10 px-3 py-1.5 text-xs text-red-700 dark:text-red-300">
          <Lock class="mr-1 inline size-3.5" />A plataforma não deixa mais responder esta conversa<template v-if="conversa.bloqueio_motivo">: <span :title="conversa.bloqueio_motivo">{{ bloqueioLegivel(conversa.bloqueio_motivo) }}</span></template>.
          <!-- Reabrir à mão vale para a bloqueada também (a plataforma liberou). -->
          <button v-if="canEdit && !conversa.somente_leitura" type="button" class="ml-1 underline disabled:opacity-50" :disabled="!!acao" @click="patch({ situacao: 'aberta' }, 'fechar', 'Conversa reaberta')">a plataforma liberou? reabrir</button>
        </div>
        <div v-else-if="janela" class="shrink-0 border-b px-3 py-1.5 text-xs" :class="janela.cls">{{ janela.texto }}</div>
        <div v-if="conversa.situacao === 'fechada'" class="shrink-0 border-b bg-muted/50 px-3 py-1.5 text-xs text-muted-foreground">
          Conversa fechada por alguém da equipe. Se o comprador escrever de novo, ela volta para a fila.
        </div>
        <!-- Amazon sem conta: sem ela não há por onde responder nem modo. -->
        <div v-if="semConta" class="shrink-0 border-b border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-900 dark:text-amber-200">
          <div class="flex flex-wrap items-center gap-1.5">
            <TriangleAlert class="size-3.5 shrink-0" />
            <span>Qual conta Amazon é esta? O e-mail chegou sem dizer de qual conta é.</span>
            <template v-if="canEdit">
              <select
                v-model="contaEscolhida"
                class="h-7 min-w-[180px] rounded-md border bg-background px-1.5 text-xs text-foreground disabled:opacity-60"
                aria-label="Qual conta Amazon é esta?"
                :disabled="!!acao || !contasAmazon.length"
                @change="escolherConta"
              >
                <option value="">{{ contasAmazon.length ? 'escolher a conta…' : 'nenhuma conta Amazon integrada' }}</option>
                <option v-for="l in contasAmazon" :key="l.integration_id" :value="l.integration_id">{{ l.conta || 'sem nome' }}</option>
              </select>
              <Loader2 v-if="acao === 'conta'" class="size-3.5 animate-spin" />
            </template>
            <span v-else class="text-muted-foreground">(peça a quem pode editar o Atendimento)</span>
          </div>
        </div>
        <AtendimentoAmazonCopia v-if="conversa.plataforma === 'amazon'" :conversa="conversa" :pode-mexer="canEdit" :link-caso="amazon.caso" @recarregar="carregar(conversa.id, true)" />
        <div v-if="conversa.sem_resposta_necessaria" class="shrink-0 border-b bg-muted/50 px-3 py-1.5 text-xs text-muted-foreground">
          Marcada como "não precisa de resposta".<template v-if="canalExterno === 'comentario' && ehMencao"> A menção chega assim: a Meta não deixa o DaVinci ler os comentários do post de outra pessoa, então a resposta da marca pelo app não volta para cá. Se precisar de atenção, use "Precisa de resposta".</template><template v-if="conversa.plataforma === 'amazon'">
            <!-- O link fica aqui também: a aba pode ter sido fechada antes de a Amazon confirmar. -->
            <template v-if="amazon.semResposta"> Se ainda não marcou na Amazon:
              <a :href="amazon.semResposta" target="_blank" rel="noopener noreferrer" class="inline-flex items-center gap-0.5 underline hover:text-foreground">abrir "Não é necessária resposta"<ExternalLink class="size-3" /></a>
              (marca o caso como resolvido na Amazon).</template>
            <template v-else> Na Amazon, marque também "Não é necessária resposta" no Seller Central.</template>
          </template>
        </div>
        <!-- Aguardando Cancelamento (item 4): o porquê do 83955 em UMA linha (o
             mesmo bloco do painel) e se pode falar em cancelamento; o cartão
             completo fica no painel do pedido. -->
        <div
          v-if="agCancelamento"
          class="flex shrink-0 items-center gap-1.5 border-b px-3 py-1.5 text-xs"
          :class="CLS_AG_CANCELAMENTO[agCancelamento.tom].faixa"
          :title="agCancelamento.faixa"
          data-faixa-ag-cancelamento
        >
          <Ban class="size-3.5 shrink-0" />
          <span class="min-w-0 flex-1 truncate">{{ agCancelamento.faixa }}</span>
          <button v-if="!pedidoVisivel && !semPainelDePedido" type="button" class="shrink-0 underline hover:opacity-80" title="abrir o painel do pedido, com o motivo completo" @click="alternarPedido">ver no pedido</button>
        </div>

        <!-- Cartão da reclamação/mediação/devolução da plataforma (item 1): nº,
             motivo, status e prazo; só leitura. Montado sempre (ele mesmo busca);
             a faixa só aparece quando há alguma. Rola sozinho se forem várias. -->
        <div
          v-if="temCartaoReclamacao"
          v-show="reclamacoesQtd > 0"
          class="max-h-[38vh] shrink-0 overflow-y-auto border-b px-3 py-2"
        >
          <AtendimentoReclamacao ref="reclamacaoRef" :conversa-id="conversa.id" :perfil="painelDados?.adspower ?? null" @carregado="aoCarregarReclamacoes" @ver-no-pedido="verDevolucaoNoPedido" />
        </div>

        <!-- Cartão da avaliação de venda (RF8): estrelas, texto, fotos, resposta
             da loja e "Responder em público". Montado sempre (ele mesmo busca); a
             faixa só aparece quando o pedido tem avaliação. -->
        <div
          v-if="temCartaoReclamacao"
          v-show="avaliacoesDoPedidoQtd > 0"
          class="max-h-[34vh] shrink-0 overflow-y-auto border-b px-3 py-2"
          data-cartao-avaliacao
        >
          <AtendimentoAvaliacao
            ref="avaliacaoRef"
            :perfil="painelDados?.adspower ?? null"
            :conversa-id="conversa.id"
            :canal-conversa="conversa.canal"
            :can-edit="canEdit"
            @carregado="aoCarregarAvaliacoes"
            @mudou="aoMudarAvaliacao"
            @abrir-imagem="abrirImagem"
            @abrir-conversa="(id: string) => emit('abrirConversa', id)"
          />
        </div>

        <!-- Cartão do carrinho do site (RF9) ou da publicação das redes (RF7),
             02/10/2026: no topo, como o da reclamação. Cada um busca o seu (GET
             /conversas/{id}/carrinho | /publicacao), rola por dentro e avisa
             `mudou` quando uma ação muda a conversa (a etiqueta, a fila).
             Recolher só esconde: a resposta em digitação não se perde. -->
        <div
          v-if="canalExterno"
          v-show="cartaoExternoAberto"
          class="flex max-h-[62vh] min-h-0 shrink-0 flex-col border-b bg-card"
          data-cartao-externo
        >
          <AtendimentoCarrinho
            v-if="canalExterno === 'carrinho'"
            :key="`carrinho-${conversa.id}`"
            :conversa="conversa"
            :can-edit="canEdit"
            topo
            @fechar="cartaoExternoAberto = false"
            @mudou="aoMudarPainelExterno"
            @abrir-imagem="abrirImagem"
          />
          <AtendimentoPublicacao
            v-else
            :key="`publicacao-${conversa.id}`"
            :conversa="conversa"
            :can-edit="canEdit"
            topo
            @fechar="cartaoExternoAberto = false"
            @mudou="aoMudarPainelExterno"
            @resolver="patch({ situacao: 'fechada' }, 'fechar', 'Marcada como resolvida')"
            @abrir-imagem="abrirImagem"
          />
        </div>

        <!-- E-mail: o chamado do site (RF6) — protocolo, tipo e o "agrupar" -->
        <AtendimentoEmailChamado
          v-if="chamadoNaTela?.chamado"
          :key="chamadoNaTela.chamado.conversa_id"
          :chamado="chamadoNaTela.chamado"
          :outros="chamadoNaTela.outros_chamados || []"
          :pode-mexer="canEdit && mexeNaCaixa"
          @agrupado="aoAgruparChamado"
          @abrir="(id: string) => emit('abrirConversa', id)"
          @recusado="aoRecusarAgrupar"
        />

        <!-- mensagens -->
        <div ref="rolagem" class="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain bg-muted/40 px-3 py-3 dark:bg-muted/20">
          <!-- Abas (RF2): a página das mais antigas daquela aba -->
          <div v-if="abaAtual?.tem_mais" class="flex justify-center" data-abas-mais-antigas>
            <button type="button" class="inline-flex items-center gap-1 rounded-full bg-background px-2.5 py-0.5 text-[11px] text-muted-foreground shadow-sm hover:text-foreground disabled:opacity-60" :disabled="carregandoAntigas" @click="carregarAntigas">
              <Loader2 v-if="carregandoAntigas" class="size-3 animate-spin" />
              carregar mensagens mais antigas{{ naAbaDaConversa ? ' das outras conversas' : '' }} desta aba
            </button>
          </div>
          <div v-if="esperandoAbas" class="flex justify-center py-10 text-muted-foreground" data-abas-pendentes aria-label="separando as mensagens por aba"><Loader2 class="size-4 animate-spin" /></div>
          <div v-else-if="!linhas.length" class="py-10 text-center text-sm text-muted-foreground">{{ abasDaBarra.length > 1 && detalhe.mensagens.length ? 'Nada nesta parte — as mensagens desta conversa estão nas outras abas, embaixo.' : 'Sem mensagens gravadas ainda.' }}</div>
          <template v-for="l in (esperandoAbas ? [] : linhas)" :key="l.chave">
            <div v-if="l.tipo === 'dia'" class="flex justify-center py-1">
              <span class="rounded-full bg-background px-2.5 py-0.5 text-[10px] font-medium text-muted-foreground shadow-sm">{{ l.texto }}</span>
            </div>
            <!-- mudança de etiqueta: no meio, como o aviso do sistema, com a cor da nova -->
            <div v-else-if="l.tipo === 'etiqueta'" class="flex justify-center" data-etiqueta-mudou>
              <div class="max-w-[85%] px-3 py-0.5 text-center text-[11px] text-muted-foreground" :title="fmtDataHora(l.h.em)">
                <div class="inline-flex items-center gap-1.5 font-medium text-foreground/80">
                  <span class="inline-block size-2 shrink-0 rounded-full" :class="pontoDaEtiqueta(l.h)" aria-hidden="true" />
                  {{ frasesDaEtiqueta(l.h).titulo }}
                  <span class="font-normal text-muted-foreground">· {{ fmtDiaHora(l.h.em) }}</span>
                </div>
                <div v-if="frasesDaEtiqueta(l.h).detalhe" class="break-words">{{ frasesDaEtiqueta(l.h).detalhe }}</div>
              </div>
            </div>
            <!-- Abas (RF2): de qual conversa vêm as mensagens daqui para baixo -->
            <div v-else-if="l.tipo === 'origem'" class="flex items-center gap-2 py-0.5 text-[11px] text-muted-foreground" data-origem-aba>
              <span class="h-px flex-1 bg-border" aria-hidden="true" />
              <span class="max-w-[75%] truncate" :title="l.texto">{{ l.aberta ? l.texto : `De: ${l.texto}` }}</span>
              <button v-if="!l.aberta" type="button" class="shrink-0 underline hover:text-foreground" title="abrir esta conversa" @click="emit('abrirConversa', l.id)">abrir</button>
              <span class="h-px flex-1 bg-border" aria-hidden="true" />
            </div>
            <!-- a mensagem na fila de envio: o balão no lugar dela até virar linha no servidor -->
            <AtendimentoFilaBalao
              v-else-if="l.tipo === 'fila'"
              :item="l.item"
              :parada="filaDaConversaParada"
              :motivo-parada="filaDaConversa[0]?.id === l.item.id ? motivoDaParada : ''"
              :pode-soltar="filaDaConversa[0]?.id === l.item.id && podeSoltarFila"
              @tentar="tentarItemDeNovo(l.item)"
              @editar="editarItem(l.item)"
              @descartar="descartarItem(l.item)"
              @soltar="soltarFila(l.item.conversaId)"
            />
            <!-- nota interna: amarela, só a equipe vê -->
            <div v-else-if="lado(l.m) === 'nota'" :data-msg-id="l.m.id">
              <AtendimentoNota :mensagem="l.m" />
            </div>
            <div
              v-else-if="lado(l.m) === 'sistema'"
              class="flex justify-center rounded-md"
              :class="destacadaId === l.m.id ? 'ring-2 ring-primary/70' : ''"
              :data-msg-id="l.m.id"
            >
              <!-- e-mail que é aviso (da plataforma, de vendas, resposta automática): o cartão do e-mail, no meio -->
              <div v-if="l.m.email && ehCartaoDeEmail(l.m.email)" class="w-full max-w-[85%] rounded-lg border bg-background px-3 py-2 md:max-w-[75%]" :title="fmtDataHora(l.m.enviada_em)">
                <AtendimentoEmailCartao
                  :email="l.m.email"
                  :cartao="cartaoDe(l.m)"
                  mostrar-texto
                  :texto="l.m.texto"
                  :pode-responder="podeResponderEmail(l.de)"
                  :respondendo="!!l.m.email.message_id && emailResponder === l.m.email.message_id"
                  @responder="responderEmail"
                />
              </div>
              <div v-else class="max-w-[85%] whitespace-pre-wrap break-words px-3 py-1 text-center text-xs text-muted-foreground" :title="fmtDataHora(l.m.enviada_em)">{{ l.m.texto || TIPO_LABEL[l.m.tipo] || '' }}</div>
            </div>
            <div v-else class="flex flex-col" :class="lado(l.m) === 'cliente' || lado(l.m) === 'mediador' || lado(l.m) === 'afiliado' ? 'items-start' : 'items-end'" :data-msg-id="l.m.id">
              <div v-if="lado(l.m) === 'mediador'" class="mb-0.5 px-1 text-[11px] font-medium text-violet-700 dark:text-violet-300" title="a plataforma falando na reclamação (mediação)">Mediador · {{ plataformaInfo(conversa.plataforma).nome }}</div>
              <!-- o afiliado da Shopee: conta no número; desde 29/10/2026 a pessoa responde por aqui -->
              <div v-else-if="lado(l.m) === 'afiliado'" class="mb-0.5 px-1 text-[11px] font-medium text-amber-800 dark:text-amber-300" title="afiliado da Shopee (criador de conteúdo) — conta no número da Caixa; responda por aqui (só pessoa: a IA e as automações não entram)" data-msg-afiliado>{{ origemLabel(l.m, conversa.plataforma) }}</div>
              <!-- por onde a resposta da loja saiu (o Duoke mostra o atendente aqui) -->
              <div v-else-if="lado(l.m) === 'loja'" class="mb-0.5 flex max-w-[85%] items-center gap-1 px-1 text-[11px] md:max-w-[75%]" :class="autorCls(l.m)" :title="origemHint(l.m)">
                <Bot v-if="l.m.origem === 'davinci_ia'" class="size-3 shrink-0" />
                <span class="truncate">{{ origemLabel(l.m, conversa.plataforma) }}</span>
                <!-- reclamação do ML: a quem a loja escreveu -->
                <span v-if="l.m.para" class="shrink-0 rounded px-1" :class="l.m.para === 'mediador' ? 'bg-violet-500/15 text-violet-700 dark:text-violet-300' : 'bg-muted text-muted-foreground'" data-msg-para>→ {{ l.m.para === 'mediador' ? 'Mercado Livre (mediador)' : 'comprador' }}</span>
              </div>
              <div class="max-w-[85%] rounded-lg px-3 py-2 transition-shadow md:max-w-[75%]" :class="[balaoCls(l.m), destacadaId === l.m.id ? 'ring-2 ring-primary/70' : '']">
                <div v-if="seloDaMsg(l.m)" class="mb-1">
                  <span class="inline-flex items-center gap-1 rounded px-1.5 py-px text-[11px]" :class="seloDaMsg(l.m)!.cls" :title="seloDaMsg(l.m)!.hint" :data-msg-apagada="l.m.apagada ? '' : undefined">
                    <Loader2 v-if="l.m.status === 'enviando'" class="size-3 animate-spin" />
                    <Trash2 v-else-if="l.m.apagada" class="size-3" />
                    <TriangleAlert v-else class="size-3" />
                    {{ seloDaMsg(l.m)!.label }}
                  </span>
                </div>
                <!-- e-mail: a pasta, o destinatário → loja, o remetente, o assunto e o e-mail inteiro -->
                <AtendimentoEmailCartao
                  v-if="l.m.email && ehCartaoDeEmail(l.m.email)"
                  class="mb-1 border-b border-border/60 pb-1"
                  :email="l.m.email"
                  :cartao="cartaoDe(l.m)"
                  :pode-responder="lado(l.m) === 'cliente' && podeResponderEmail(l.de)"
                  :respondendo="!!l.m.email.message_id && emailResponder === l.m.email.message_id"
                  @responder="responderEmail"
                />
                <!-- a mensagem CITADA pelo "responder" (17/11/2026): em cima da fala; o clique leva até ela -->
                <AtendimentoCitada v-if="l.m.citada" :citada="l.m.citada" :de="l.m.id" @ir="irParaCitada" />
                <!-- apagada (03/11/2026): o texto fica para a equipe, riscado -->
                <div v-if="l.m.texto" class="whitespace-pre-wrap break-words text-sm leading-relaxed" :class="l.m.apagada ? 'line-through opacity-60' : ''"><template v-for="(p, i) in partesDaMensagem(l.m)" :key="i"><a v-if="p.t === 'url'" :href="p.v" target="_blank" rel="noopener noreferrer" class="break-all underline">{{ p.v }}</a><strong v-else-if="p.t === 'b'" class="font-semibold">{{ p.v }}</strong><template v-else>{{ p.v }}</template></template></div>
                <div v-else-if="!pecasDaMsg(l.m).length" class="text-sm italic text-muted-foreground">[{{ TIPO_LABEL[l.m.tipo] || 'sem texto' }}]</div>
                <div v-if="pecasDaMsg(l.m).length" class="flex flex-wrap gap-2" :class="[l.m.texto ? 'mt-2' : '', l.m.apagada ? 'opacity-60' : '']">
                  <template v-for="pc in pecasDaMsg(l.m)" :key="pc.chave">
                    <AtendimentoCartaoPedido v-if="pc.tipo === 'pedido'" :cartao="pc.cartao" :plataforma="conversa.plataforma" :retrato="pedidoMkt" />
                    <AtendimentoCartaoProduto v-else-if="pc.tipo === 'produto'" :cartao="pc.cartao" />
                    <button
                      v-else-if="pc.tipo === 'imagem' && !fotoFalhou[pc.chave]"
                      type="button"
                      class="overflow-hidden rounded-md border bg-background"
                      :title="`abrir ${pc.nome}`"
                      @click="imagemAberta = { url: pc.url, nome: pc.nome }"
                    >
                      <img :src="pc.url" :alt="pc.nome" loading="lazy" referrerpolicy="no-referrer" class="size-28 object-cover" @error="fotoFalhou[pc.chave] = true" />
                    </button>
                    <!-- Zap (Onda 3): a nossa cópia — o vídeo só carrega no play; o áudio já traz a duração
                         (09/11/2026, o dono: "0:00" parecia quebrado); o documento baixa (nunca abre aqui). -->
                    <audio v-else-if="pc.tipo === 'audio'" :src="pc.url" controls preload="metadata" class="h-10 w-64 max-w-full" :title="pc.nome" data-midia-zap="audio" />
                    <video v-else-if="pc.tipo === 'video' && RE_MIDIA_ZAP.test(pc.url)" :src="pc.url" controls preload="none" playsinline class="max-h-64 w-64 max-w-full rounded-md border bg-black" :title="pc.nome" data-midia-zap="video" />
                    <!-- O vídeo da plataforma (19/11/2026): toca aqui; se não carregar (link vencido), volta o link. -->
                    <video v-else-if="pc.tipo === 'video' && !fotoFalhou[pc.chave]" :src="pc.url" controls preload="none" playsinline class="max-h-64 w-64 max-w-full rounded-md border bg-black" :title="pc.nome" data-midia="video" @error="fotoFalhou[pc.chave] = true" />
                    <a v-else-if="pc.tipo === 'video'" :href="pc.url" target="_blank" rel="noopener noreferrer" class="max-w-[220px] truncate rounded border bg-background px-2 py-0.5 text-xs underline">{{ pc.nome }}</a>
                    <a
                      v-else-if="pc.tipo === 'documento'"
                      :href="pc.url"
                      download
                      rel="noopener noreferrer"
                      class="inline-flex max-w-[260px] items-center gap-1.5 rounded border bg-background px-2 py-1 text-xs hover:bg-muted"
                      :title="`baixar ${pc.nome}`"
                      data-midia-zap="documento"
                    >
                      <FileText class="size-4 shrink-0" />
                      <span class="truncate underline">{{ pc.nome }}</span>
                      <span v-if="pc.tamanho" class="shrink-0 text-muted-foreground">· {{ pc.tamanho }}</span>
                    </a>
                    <a v-else-if="pc.tipo === 'link'" :href="pc.url" target="_blank" rel="noopener noreferrer" class="max-w-[220px] truncate rounded border bg-background px-2 py-0.5 text-xs underline">{{ pc.nome }}</a>
                    <span v-else class="rounded border bg-background px-2 py-0.5 text-xs text-muted-foreground">{{ pc.nome }}</span>
                  </template>
                </div>
                <!-- A foto e o vídeo do cliente no chamado do SITE (25/11/2026): vêm anexados ao
                     aviso; a miniatura abre no visor grande e o vídeo toca (convertido para MP4). -->
                <AtendimentoEmailMidias v-if="l.m.email && cartaoDe(l.m)" :cartao="cartaoDe(l.m)!" :class="l.m.apagada ? 'opacity-60' : ''" @abrir="abrirImagem" />
                <!-- A frase diz o que fazer; o código cru (para o suporte) fica no title. -->
                <div v-if="l.m.status === 'falhou' && !l.m.apagada" class="mt-1 rounded bg-red-500/10 px-1.5 py-0.5 text-[11px] text-red-700 dark:text-red-300" :title="l.m.erro || ''">
                  {{ erroDoBalao(l.m) }}
                  <!-- Só com o envio ligado e só na última tentativa (não reenvia sozinho). -->
                  <button
                    v-if="!l.de && podeTentarDeNovo(l.m)"
                    type="button"
                    class="ml-1 inline-flex items-center gap-0.5 rounded border border-red-500/40 bg-background px-1.5 py-px font-medium hover:bg-red-500/10 disabled:opacity-50"
                    :disabled="!!tentandoId"
                    title="mandar o mesmo texto de novo (pede confirmação)"
                    @click="tentarDeNovo(l.m)"
                  >
                    <Loader2 v-if="tentandoId === l.m.id" class="size-3 animate-spin" /><RotateCcw v-else class="size-3" /> tentar de novo
                  </button>
                  <span v-else-if="(l.m.tipo === 'imagem' || l.m.tipo === 'arquivo') && lado(l.m) === 'loja' && l.m.origem === 'davinci_humano'" class="ml-1 opacity-80">— anexe de novo para tentar outra vez.</span>
                </div>
                <div v-if="l.m.status === 'revisar' && lado(l.m) === 'loja' && !l.de" class="mt-1 space-y-1 rounded bg-amber-500/10 px-1.5 py-1 text-[11px] text-amber-900 dark:text-amber-200">
                  <div class="font-medium">Não sabemos se chegou ao comprador.</div>
                  <!-- Zap: não há caixa da Meta onde conferir; o aviso de entrega concilia (revisão, 26/10/2026). -->
                  <div v-if="ehZap" data-zap-revisar>{{ ZAP_REVISAR.balao }}</div>
                  <!-- Chat de afiliado (29/10/2026): a Shopee devolveu OUTRA conversa — saiu, mas no chat de comprador da mesma pessoa. -->
                  <div v-else-if="l.m.erro === 'shopee afiliado_outro_chat'" data-afiliado-outro-chat>A Shopee pôs esta resposta no chat de comprador desta pessoa, não no chat de afiliado. Confira no Seller Center e marque aqui — o DaVinci não manda de novo sozinho.</div>
                  <div v-else>A plataforma não confirmou o envio. Confira lá e marque aqui — o DaVinci não manda de novo sozinho.</div>
                  <div v-if="canEdit" class="flex flex-wrap gap-1 pt-0.5">
                    <button
                      type="button"
                      class="inline-flex items-center gap-1 rounded border bg-background px-1.5 py-0.5 text-emerald-700 hover:bg-emerald-500/10 disabled:opacity-50 dark:text-emerald-300"
                      title="a resposta aparece na plataforma: chegou ao comprador"
                      :disabled="!!conferindo"
                      @click="conferir(l.m, true)"
                    >
                      <Loader2 v-if="conferindo === l.m.id" class="size-3 animate-spin" /><Check v-else class="size-3" /> Saiu
                    </button>
                    <button
                      v-if="!ehZap || zapPodeMarcarNaoSaiu(l.m, agora)"
                      type="button"
                      class="inline-flex items-center gap-1 rounded border bg-background px-1.5 py-0.5 text-red-700 hover:bg-red-500/10 disabled:opacity-50 dark:text-red-300"
                      title="a resposta NÃO aparece na plataforma: libera responder de novo"
                      :disabled="!!conferindo"
                      @click="conferir(l.m, false)"
                    >
                      <X class="size-3" /> Não saiu
                    </button>
                  </div>
                </div>
              </div>
              <div class="mt-0.5 flex items-center gap-1 px-1 text-[10px] text-muted-foreground" :title="fmtDataHora(l.m.enviada_em)">
                {{ fmtDiaHora(l.m.enviada_em) }}
                <!-- Zap (26/10/2026): os tiques do WhatsApp — ✓ enviada · ✓✓ entregue · ✓✓ azul lida. -->
                <template v-if="ehZap && lado(l.m) === 'loja' && tiqueDoZap(l.m)">
                  <span class="inline-flex items-center" :title="tiqueDoZap(l.m)!.titulo" :aria-label="tiqueDoZap(l.m)!.titulo" data-tique-zap>
                    <Check v-if="tiqueDoZap(l.m)!.tipo === 'um'" class="size-3" />
                    <CheckCheck v-else class="size-3" :class="tiqueDoZap(l.m)!.tipo === 'azul' ? 'text-sky-500' : ''" />
                  </span>
                  <span v-if="l.m.retida_pela_meta && tiqueDoZap(l.m)!.tipo === 'um'" class="text-amber-700 dark:text-amber-300">segurada pela Meta</span>
                </template>
                <CheckCheck v-else-if="l.m.status === 'enviada' && lado(l.m) === 'loja'" class="size-3" />
                <!-- "apagar" (03/11/2026, o "Retirar" do Duoke): só onde o servidor deixa, com a contagem -->
                <AtendimentoApagar
                  v-if="podeApagar(l.m, l.de)"
                  :ate="l.m.pode_apagar_ate!"
                  :apagando="apagandoId === l.m.id"
                  :disabled="!!apagandoId"
                  @apagar="apagar(l.m)"
                />
              </div>
              <!-- IA × equipe: o que a IA teria dito no lugar desta resposta -->
              <AtendimentoIaTeria
                v-for="sg in comparacoes.mapa.get(l.m.id) || []"
                :key="sg.id"
                class="mt-1"
                :sugestao="sg"
                :can-edit="canAvaliar"
                @avaliada="(a: AvaliacaoIa) => aoAvaliar(sg.id, a)"
              />
            </div>
          </template>
          <!-- comparações cuja resposta real não está na tela (não somem) -->
          <div v-if="comparacoes.soltas.length && naAbaDaConversa" class="flex flex-col items-end gap-1">
            <AtendimentoIaTeria
              v-for="sg in comparacoes.soltas"
              :key="sg.id"
              :sugestao="sg"
              :can-edit="canAvaliar"
              @avaliada="(a: AvaliacaoIa) => aoAvaliar(sg.id, a)"
            />
          </div>
        </div>

        <!-- Abas (RF2): Pré-venda · Pós-venda · Reclamação · Mediador · E-mail ·
             Zap · Avaliação do mesmo comprador e pedido (só as com conteúdo) -->
        <AtendimentoAbas
          v-if="abasDaBarra.length"
          :abas="abasDaBarra"
          :ativa="abaAtiva"
          :da-conversa="abaDaConversa"
          @trocar="trocarAba"
        />

        <!-- resposta -->
        <!-- Soltar arquivos aqui = anexar (03/11/2026). -->
        <div
          class="shrink-0 space-y-2 border-t bg-background p-2"
          :class="arrastando ? 'ring-2 ring-inset ring-primary' : ''"
          @dragover="aoArrastarSobre"
          @dragleave.self="arrastando = false"
          @drop="aoSoltar"
        >
          <div v-if="atualizacaoFalhou" class="text-[11px] text-muted-foreground">Não consegui atualizar agora — tento de novo em instantes.</div>

          <!-- Responder × Nota interna (a nota vale até no modo observação: não sai
               para ninguém) e o botão de foto. Quem só lê (fase de observação)
               não escreve nada aqui: fica o "o que a IA responderia". -->
          <div v-if="!conversa.somente_leitura && canEdit" class="flex items-center gap-1 text-xs" role="tablist" aria-label="caixa de resposta">
            <!-- Reclamação do ML: uma aba por destino liberado (no lugar do "Responder"). -->
            <template v-if="destinosReclamacao.length">
              <button
                v-for="dst in destinosReclamacao"
                :key="dst.chave"
                type="button"
                role="tab"
                :aria-selected="modoCaixa === 'responder' && destinoCaixa === dst.chave"
                class="rounded-md px-2 py-1"
                :class="modoCaixa === 'responder' && destinoCaixa === dst.chave ? (dst.chave === 'mediador' ? 'bg-violet-100 font-medium text-violet-900 dark:bg-violet-900/30 dark:text-violet-200' : 'bg-muted font-medium text-foreground') : 'text-muted-foreground hover:bg-muted/60'"
                :title="dst.chave === 'mediador' ? 'a mensagem vai para o mediador do Mercado Livre, dentro da reclamação' : 'a mensagem vai para o comprador, dentro da reclamação'"
                :data-destino="dst.chave"
                @click="escolherDestino(dst.chave)"
              >{{ dst.rotulo }}</button>
            </template>
            <button
              v-else
              type="button"
              role="tab"
              :aria-selected="modoCaixa === 'responder'"
              class="rounded-md px-2 py-1"
              :class="modoCaixa === 'responder' ? 'bg-muted font-medium text-foreground' : 'text-muted-foreground hover:bg-muted/60'"
              @click="modoCaixa = 'responder'"
            >Responder</button>
            <button
              type="button"
              role="tab"
              :aria-selected="modoCaixa === 'nota'"
              class="inline-flex items-center gap-1 rounded-md px-2 py-1"
              :class="modoCaixa === 'nota' ? 'bg-amber-100 font-medium text-amber-900 dark:bg-amber-900/30 dark:text-amber-200' : 'text-muted-foreground hover:bg-muted/60'"
              title="recado para a equipe — não vai para o comprador"
              @click="modoCaixa = 'nota'"
            ><StickyNote class="size-3.5" /> Nota interna</button>
            <template v-if="modoCaixa === 'responder' && !canalExterno">
              <!-- Na aba em que responde OUTRA conversa, a foto não sai (ela é desta). -->
              <template v-if="!respondePorOutra">
              <!-- O vídeo entra no seletor SEMPRE: onde a plataforma não aceita, a escolha diz por quê. -->
              <input ref="fotoInput" type="file" accept="image/jpeg,image/png,application/pdf,video/mp4,video/quicktime,video/3gpp" :multiple="maxAnexos > 1" class="hidden" aria-hidden="true" tabindex="-1" @change="aoEscolherFoto" />
              <Button
                size="sm"
                variant="outline"
                class="ml-auto h-7 px-2 text-xs"
                :disabled="!!motivoSemFoto || enviandoFoto || anexosCheios"
                :title="tituloAnexar"
                aria-label="anexar foto, PDF ou vídeo"
                @click="escolherFoto"
              >
                <ImagePlus class="size-3.5" /><span class="ml-1">Anexar</span>
              </Button>
              <!-- Sempre clicável: sem anexo na plataforma, o clique diz o caminho dela. -->
              <Button
                size="sm"
                variant="outline"
                class="h-7 px-2 text-xs"
                :disabled="carregandoNf || enviandoFoto || anexosCheios || temNfAnexada"
                :title="tituloNf"
                aria-label="anexar a NF deste pedido"
                data-anexar-nf
                @click="anexarNf"
              >
                <Loader2 v-if="carregandoNf" class="size-3.5 animate-spin" /><FileText v-else class="size-3.5" /><span class="ml-1">NF</span>
              </Button>
              </template>
            </template>
          </div>

          <!-- fotos ou PDF anexados: prévia de cada um (com o "tirar" e o estado),
               texto (ML) / legenda (Zap) e enviar/descartar -->
          <div v-if="modoCaixa === 'responder' && anexos.length && !respondePorOutra" class="space-y-2 rounded-md border bg-muted/40 p-2 text-xs" data-anexos :data-anexo-pdf="anexos.some((a) => a.pdf) ? '' : undefined">
            <ul class="flex flex-wrap gap-2" aria-label="anexos">
              <li
                v-for="(a, i) in anexos"
                :key="a.id"
                class="relative w-16 shrink-0"
                :data-anexo-estado="a.estado"
                :title="`${i + 1}. ${a.arquivo.name} · ${(a.arquivo.size / 1024).toFixed(0)} KB${a.erro ? ` — ${a.erro}` : ''}`"
              >
                <a v-if="a.pdf" :href="a.previa" target="_blank" rel="noopener" class="flex size-16 flex-col items-center justify-center gap-0.5 rounded border bg-background text-muted-foreground hover:bg-muted" title="abrir o PDF para conferir">
                  <FileText class="size-6" /><span class="text-[10px] underline">abrir</span>
                </a>
                <!-- O vídeo: o 1º quadro (sem som, sem tocar sozinho); o "▶" diz que é vídeo. -->
                <template v-else-if="a.video">
                  <video :src="a.previa" muted playsinline preload="metadata" class="size-16 rounded border bg-black object-cover" :class="a.estado === 'enviada' ? 'opacity-60' : ''" :aria-label="`vídeo ${i + 1}`" data-anexo-video />
                  <span class="pointer-events-none absolute bottom-0.5 left-0.5 rounded bg-black/70 px-1 text-[10px] leading-4 text-white">▶ vídeo</span>
                </template>
                <img v-else :src="a.previa" :alt="`anexo ${i + 1}`" class="size-16 rounded border object-cover" :class="a.estado === 'enviada' ? 'opacity-60' : ''" />
                <span class="absolute left-0.5 top-0.5 rounded bg-background/90 px-1 text-[10px] font-medium leading-4">{{ i + 1 }}</span>
                <span v-if="a.estado === 'enviando'" class="absolute inset-0 flex items-center justify-center rounded bg-background/60"><Loader2 class="size-4 animate-spin" /></span>
                <span v-else-if="a.estado === 'enviada'" class="absolute bottom-0.5 right-0.5 rounded-full bg-emerald-600 p-0.5 text-white" title="saiu"><Check class="size-3" /></span>
                <span v-else-if="a.estado === 'falhou'" class="absolute bottom-0.5 right-0.5 rounded-full bg-red-600 p-0.5 text-white" title="não saiu"><X class="size-3" /></span>
                <span v-else-if="a.estado === 'incerta'" class="absolute bottom-0.5 right-0.5 rounded-full bg-amber-500 px-1 text-[10px] font-bold leading-4 text-white" title="pode ter saído — confira na plataforma">?</span>
                <button
                  v-if="a.estado === 'pendente' || a.estado === 'falhou'"
                  type="button"
                  class="absolute -right-1.5 -top-1.5 rounded-full border bg-background p-0.5 text-muted-foreground shadow-sm hover:text-foreground disabled:opacity-50"
                  :disabled="enviandoFoto"
                  :aria-label="`tirar o anexo ${i + 1} (${a.arquivo.name})`"
                  title="tirar este anexo (nada foi enviado)"
                  @click="tirarAnexo(a.id)"
                ><X class="size-3" /></button>
              </li>
            </ul>
            <div class="text-muted-foreground">
              {{ anexos.length === 1 ? `${anexos[0].arquivo.name} · ${tamanhoLegivel(anexos[0].arquivo.size)} · ` : `${anexos.length} anexos · ` }}{{ ehEmail ? (anexos.length > 1 ? 'vão todos no mesmo e-mail, junto do texto abaixo' : 'vai no e-mail, junto do texto abaixo') : envioFoto?.legenda_obrigatoria ? (anexos.length > 1 ? 'vão todos numa mensagem, junto do texto abaixo' : 'vai junto do texto abaixo') : anexos.length > 1 ? `cada um vai numa mensagem, na ordem${envioFoto?.legenda_permitida ? ' (a legenda vai com o último)' : ''}` : envioFoto?.legenda_permitida ? 'pode ir com uma legenda (opcional)' : anexos[0].video ? 'vai sozinho (o texto vai pela caixa, separado)' : 'vai sozinha (o texto vai pela caixa, separado)' }}
            </div>
            <div v-if="anexos.some((a) => a.pdf)" class="text-muted-foreground" data-pdf-como>{{ envioFoto?.pdf === 'imagem' ? 'Este chat não aceita PDF: o PDF vai como IMAGEM (as páginas, até 3).' : 'Vai como arquivo PDF.' }}</div>
            <div v-if="anexos.some((a) => a.video && a.estado !== 'enviada')" class="text-muted-foreground" data-video-como>O vídeo vai como MP4 (até 720p, até {{ Math.round((envioFoto?.video_max_s || 180) / 60) }} min): o DaVinci prepara antes de sair — pode levar alguns segundos.</div>
            <!-- O que não saiu (ou pode ter saído), um por linha; no chat, reenvia só ele. -->
            <ul v-if="anexos.some((a) => a.erro)" class="space-y-0.5" data-anexos-erros>
              <li v-for="a in anexos.filter((x) => x.erro)" :key="a.id" class="flex items-start gap-1.5" :class="a.estado === 'falhou' ? 'text-red-700 dark:text-red-300' : 'text-muted-foreground'">
                <span class="min-w-0 flex-1"><b>{{ anexos.indexOf(a) + 1 }}.</b> {{ a.arquivo.name }}: {{ a.erro }}</span>
                <button
                  v-if="a.estado === 'falhou' && !anexosNumaMensagem"
                  type="button"
                  class="shrink-0 rounded border bg-background px-1.5 font-medium hover:bg-muted disabled:opacity-50"
                  :disabled="!!motivoSemFoto || enviandoFoto"
                  :data-reenviar-anexo="anexos.indexOf(a) + 1"
                  @click="enviarFoto({ so: a.id })"
                >reenviar</button>
              </li>
            </ul>
            <!-- E-mail (02/12/2026): o texto é o CORPO do e-mail que leva o anexo — várias linhas;
                 a assinatura e a citação entram sozinhas, como na resposta de texto. -->
            <textarea
              v-if="envioFoto?.legenda_permitida && ehEmail"
              v-model="legendaFoto"
              rows="4"
              :maxlength="envioFoto?.legenda_max || limite || LIMITE_RESPOSTA_EMAIL"
              class="w-full resize-y rounded-md border bg-background px-2 py-1 text-xs"
              placeholder="Texto do e-mail que vai junto do anexo (obrigatório) — a assinatura e a citação entram sozinhas"
              aria-label="texto do e-mail que vai junto do anexo"
              data-legenda-email
            />
            <input
              v-else-if="envioFoto?.legenda_permitida"
              v-model="legendaFoto"
              :maxlength="envioFoto?.legenda_max || limite || 350"
              class="h-7 w-full rounded-md border bg-background px-2 text-xs"
              :placeholder="envioFoto?.legenda_obrigatoria ? 'Texto que vai junto do anexo (obrigatório aqui)' : anexos[anexos.length - 1]?.video ? 'Legenda (opcional) — vai junto do vídeo' : 'Legenda (opcional) — vai junto da foto'"
              aria-label="texto que vai junto do anexo"
            />
            <div v-if="motivoSemFoto" class="text-amber-800 dark:text-amber-300">{{ motivoSemFoto }}</div>
            <div class="flex flex-wrap items-center justify-end gap-1">
              <Button size="sm" variant="ghost" class="h-7 px-2 text-xs" :disabled="enviandoFoto" title="descartar os anexos que não saíram (nada deles foi enviado)" @click="descartarFoto"><X class="mr-1 size-3.5" /> {{ anexos.some((a) => a.estado === 'enviada') ? 'Limpar' : 'Descartar' }}</Button>
              <Button
                v-if="aEnviar.length"
                size="sm"
                class="h-7 px-2 text-xs"
                :disabled="!!motivoSemFoto || enviandoFoto || (!!envioFoto?.legenda_obrigatoria && !legendaFoto.trim())"
                :title="aEnviar.length > 1 ? 'mandar os anexos ao comprador, na ordem' : aEnviar[0].video ? 'mandar o vídeo ao comprador' : aEnviar[0].pdf ? 'mandar o PDF ao comprador' : 'mandar a foto ao comprador'"
                data-enviar-anexos
                @click="enviarFoto()"
              >
                <Loader2 v-if="enviandoFoto" class="mr-1 size-3.5 animate-spin" /> {{ aEnviar.some((a) => a.estado === 'falhou') && aEnviar.every((a) => a.estado === 'falhou') ? (aEnviar.length > 1 ? 'Reenviar os que falharam' : 'Reenviar') : rotuloEnviarAnexos(aEnviar) }}
              </Button>
            </div>
          </div>

          <!-- nota interna (só a equipe vê) -->
          <AtendimentoNota
            v-if="modoCaixa === 'nota' && !conversa.somente_leitura"
            caixa
            :conversa-id="conversa.id"
            :can-edit="canEdit"
            @criada="aoCriarNota"
          />

          <!-- Abas (RF2): nesta aba quem responde é OUTRA conversa (ou ninguém:
               Mediador) — a caixa da aba, com as travas daquela conversa. -->
          <AtendimentoAbaResposta
            v-else-if="respondePorOutra && abaAtual"
            :key="`aba-${abaAtual.chave}`"
            :aba="abaAtual"
            :can-edit="canEdit"
            :plataforma="conversa.plataforma"
            :aviso-publica="avaliacoesDados?.aviso ?? null"
            :mail-message-id="emailResponder"
            @enviada="aoResponderPelaAba"
            @abrir-conversa="(id: string) => emit('abrirConversa', id)"
            @responder-mais-novo="emailResponder = null"
          />

          <!-- Carrinho/comentário: nada sai por esta caixa (nem a IA sugere) —
               o aviso de onde se trata; a nota interna continua na outra aba. -->
          <div
            v-else-if="canalExterno"
            class="flex items-start gap-1.5 rounded-md border border-dashed px-2.5 py-1.5 text-xs text-muted-foreground"
            data-caixa-externa
          >
            <ShoppingCart v-if="canalExterno === 'carrinho'" class="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            <Globe v-else class="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            <span class="flex-1">
              <template v-if="canalExterno === 'carrinho'">Nada é mandado ao lojista por aqui (sem lembrete por WhatsApp ou e-mail por enquanto). O contato dele está no cartão do carrinho, acima; quando tratar, use "Marcar como resolvido".</template>
              <template v-else>Responda pelo cartão da publicação, acima: "Comentário (público)" ou "Direct (privado)".</template>
              Recado para a equipe: aba Nota interna.
            </span>
            <button v-if="!cartaoExternoAberto" type="button" class="shrink-0 underline hover:text-foreground" @click="cartaoExternoAberto = true">mostrar o cartão</button>
          </div>

          <template v-else>
          <!-- modo observação: quem responde é o Duoke; aqui, o que a IA responderia
               (e, embaixo, só o "Não precisa de resposta" da linha de ação) -->
          <AtendimentoObservacao
            v-if="observacao"
            :sugestao="sugestaoAtual"
            :can-edit="canAvaliar"
            :pode-sugerir="podeSugerir"
            :gerando="gerando"
            :sem-sugestao-motivo="semSugestaoMotivo"
            :tem-mais-nova="temSugestaoMaisNova"
            :agora="agora"
            :plataforma="conversa?.plataforma"
            :canal="conversa?.canal"
            @sugerir="sugerir"
            @avaliada="aoAvaliar"
          />

          <template v-else>
          <div v-if="faixaDoBloqueio" class="flex items-start gap-1.5 rounded-md border border-amber-500/40 bg-amber-500/10 px-2.5 py-1.5 text-xs text-amber-900 dark:text-amber-200">
            <Lock class="mt-0.5 size-3.5 shrink-0" />
            <span class="flex-1">{{ faixaDoBloqueio }}</span>
            <!-- M-731 (10/12/2026): o botão "abrir Contas e modo" saiu com a aba (o Modo saiu da tela). -->
          </div>

          <!-- sugestão da IA. Recolhe pelo título (28/10/2026): ficam o assunto,
               a confiança, o "precisa de pessoa", o selo dos avisos e os botões
               (usar, copiar, descartar); o motivo do descarte fica fora da
               parte que recolhe. -->
          <div v-if="rascunho" class="space-y-1 rounded-md border border-violet-300/60 bg-violet-50/60 px-2.5 py-1.5 text-xs dark:border-violet-800/60 dark:bg-violet-900/15" data-sugestao-ia>
            <div class="flex flex-wrap items-center gap-x-1.5 gap-y-1">
              <button
                type="button"
                class="-ml-1 inline-flex items-center gap-1 rounded px-1 font-medium text-violet-700 hover:bg-violet-500/10 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary dark:text-violet-300"
                :aria-expanded="sugestaoIaAberta"
                :title="sugestaoIaAberta ? 'minimizar o porquê e os avisos da sugestão (a conversa ganha altura)' : 'mostrar o porquê e os avisos da sugestão'"
                data-sugestao-ia-alternar
                @click="alternarSugestaoIa"
              >
                <ChevronDown v-if="sugestaoIaAberta" class="size-3.5 shrink-0" aria-hidden="true" />
                <ChevronRight v-else class="size-3.5 shrink-0" aria-hidden="true" />
                <Sparkles class="size-3.5" /> Sugestão da IA
              </button>
              <span v-if="rascunho.categoria" class="text-muted-foreground">· {{ categoriaLabel(rascunho.categoria) }}</span>
              <!-- A régua (13/11/2026, o Eduardo): o número que vale é a aprovação da EQUIPE no
                   assunto; com ela ligada, a certeza que o modelo declara sai da tela. Com menos
                   de 20 decisões (`regua.MIN_DECISOES`) a % ainda não é medida — ele viu "0%"
                   com 1 decisão: a etiqueta diz quantas há. O assunto que a equipe da loja já
                   soltou com menos de 20 (03/12/2026, `regua.MIN_DECISOES_EQUIPE`) mostra a %. -->
              <span
                v-if="rascunho.aprovacao"
                class="text-muted-foreground"
                :title="`das últimas ${rascunho.aprovacao.decisoes} decisões da equipe neste assunto, ${rascunho.aprovacao.acertos} saíram iguais ou só com ajuste de forma; sai sozinha com ${Math.round(rascunho.aprovacao.limiar * 100)}%`"
                data-sugestao-aprovacao
              >· {{ rascunho.aprovacao.decisoes >= 20 || rascunho.aprovacao.liberado ? `${Math.round(rascunho.aprovacao.fracao * 100)}% de aprovação da equipe` : `medindo: ${rascunho.aprovacao.decisoes} de 20 decisões da equipe` }}</span>
              <span v-else-if="rascunho.confianca !== null && rascunho.confianca !== undefined" class="text-muted-foreground">· {{ Math.round(rascunho.confianca * 100) }}% de confiança</span>
              <!-- O selo só na sugestão do turno ATUAL (14/10/2026, a régua da
                   Caixa Humano): a de antes da última mensagem do cliente ganha
                   o aviso discreto no lugar. -->
              <span
                v-if="seloPrecisaDePessoa(rascunho)"
                class="rounded bg-amber-500/20 px-1.5 text-amber-800 dark:text-amber-300"
                title="a IA marcou que este assunto precisa de uma pessoa (dinheiro, troca, reclamação, pedido sem dado…) — confira com cuidado"
              >precisa de pessoa</span>
              <span
                v-else-if="sugestaoDeAntes(rascunho)"
                class="rounded bg-muted px-1.5 text-muted-foreground"
                title="o cliente escreveu de novo depois da mensagem que esta sugestão responde — confira se ela ainda serve"
                data-sugestao-de-antes
              >de antes da última mensagem</span>
              <span
                v-if="!sugestaoIaAberta && avisosDaSugestao(rascunho)"
                class="inline-flex cursor-pointer items-center gap-0.5 rounded bg-amber-500/20 px-1.5 text-[11px] text-amber-900 dark:text-amber-200"
                title="avisos escondidos — clique para mostrar"
                data-sugestao-ia-avisos-selo
                @click="alternarSugestaoIa"
              ><TriangleAlert class="size-3" aria-hidden="true" />{{ rotuloDosAvisos(avisosDaSugestao(rascunho)) }}</span>
              <span class="ml-auto flex flex-wrap items-center gap-1">
                <button v-if="rascunho.texto && !usandoSugestao" type="button" class="rounded border border-violet-300/70 bg-background px-1.5 py-0.5 hover:bg-muted" @click="usarSugestao">usar sugestão</button>
                <button v-if="rascunho.texto" type="button" class="rounded p-1 hover:bg-muted" title="copiar o texto da sugestão (para colar no Duoke, por exemplo)" @click="copiarTexto(rascunho.texto, 'Texto da sugestão')"><Copy class="size-3.5" /></button>
                <template v-if="canEdit">
                  <button type="button" class="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-muted-foreground hover:bg-red-500/10 hover:text-red-700" title="descartar a sugestão (pede o motivo)" @click="descarte.aberto = !descarte.aberto">
                    <Trash2 class="size-3.5" /> Descartar sugestão
                  </button>
                </template>
              </span>
            </div>
            <!-- A LINHA DA DÚVIDA (13/11/2026): por que ela não saiu sozinha, à vista mesmo com a
                 sugestão recolhida (a última decisão do portão, `duvida.py` da API). -->
            <div v-if="rascunho.duvida" class="flex items-start gap-1 text-[11px] text-amber-800 dark:text-amber-300" data-sugestao-duvida>
              <TriangleAlert class="mt-px size-3.5 shrink-0" aria-hidden="true" />{{ rascunho.duvida }}
            </div>
            <div v-show="sugestaoIaAberta" class="max-h-[22vh] space-y-1 overflow-y-auto overscroll-contain" data-sugestao-ia-corpo>
              <div v-if="!rascunho.texto" class="italic text-muted-foreground">A IA não escreveu uma resposta que possa sair — responda você.</div>
              <div v-if="rascunho.motivo" class="text-muted-foreground"><span class="font-medium">Por quê:</span> {{ rascunho.motivo }}</div>
              <div v-if="rascunho.agente" class="flex items-start gap-1 text-[11px] text-indigo-700 dark:text-indigo-300" data-rastro-agente><Bot class="mt-px size-3.5 shrink-0" />{{ linhaDoAgente(rascunho.agente) }}</div>
              <ul v-if="rascunho.validador_erros?.length" class="list-inside list-disc text-amber-800 dark:text-amber-300">
                <li v-for="(v, i) in rascunho.validador_erros" :key="i">{{ v }}</li>
              </ul>
            </div>
            <!-- O cliente pediu a NF (28/10/2026): o agente oferece o anexo; a pessoa confere e manda.
                 Fora do corpo recolhível: a oferta fica à vista mesmo com a sugestão recolhida. -->
            <div v-if="nfNoRascunho(rascunho) && canEdit && !respondePorOutra" class="flex flex-wrap items-center gap-1.5 rounded border border-indigo-300/60 bg-background/70 px-2 py-1 text-[11px]" data-nf-no-rascunho>
              <FileText class="size-3.5 shrink-0 text-indigo-700 dark:text-indigo-300" />
              <span v-if="motivoSemFoto" class="text-amber-800 dark:text-amber-300">{{ motivoSemFoto }}</span>
              <span v-else-if="envioFoto?.nf_numero">A NF nº {{ envioFoto.nf_numero }} deste pedido está no DaVinci{{ envioFoto.pdf === 'imagem' ? ' — este chat não aceita PDF, ela vai como imagem' : '' }}.</span>
              <span v-else class="text-amber-800 dark:text-amber-300">{{ envioFoto?.nf_motivo || 'Conferindo a NF do pedido…' }}</span>
              <button v-if="!motivoSemFoto && envioFoto?.nf_numero" type="button" class="ml-auto inline-flex items-center gap-1 rounded border border-indigo-300/70 bg-background px-1.5 py-0.5 hover:bg-muted disabled:opacity-50" :disabled="carregandoNf || enviandoFoto || anexosCheios || temNfAnexada" @click="anexarNf">
                <Loader2 v-if="carregandoNf" class="size-3 animate-spin" /> Anexar a NF
              </button>
            </div>
            <div v-if="descarte.aberto" class="space-y-1 pt-1" data-sugestao-ia-descarte>
              <div class="flex flex-wrap gap-1">
                <button v-for="m in MOTIVOS_DESCARTE" :key="m" type="button" class="rounded-full border bg-background px-2 py-0.5 hover:bg-muted" :class="descarte.motivo === m ? 'border-primary text-primary' : ''" @click="descarte.motivo = m">{{ m }}</button>
              </div>
              <div class="flex flex-wrap items-end gap-1.5">
                <input v-model="descarte.motivo" :maxlength="MAX_MOTIVO" class="h-7 min-w-[220px] flex-1 rounded-md border bg-background px-2 text-xs" placeholder="por que a sugestão não serve?" aria-label="motivo do descarte da sugestão" @keydown.enter.prevent="confirmarDescarte" />
                <Button size="sm" variant="destructive" class="h-7 text-xs" :disabled="!descarte.motivo.trim() || !!descarte.salvando" @click="confirmarDescarte">
                  <Loader2 v-if="descarte.salvando === rascunho.id" class="mr-1 size-3.5 animate-spin" /> descartar
                </Button>
                <Button size="sm" variant="ghost" class="h-7 px-2" @click="descarte.aberto = false"><X class="size-3.5" /></Button>
              </div>
            </div>
          </div>

          <!-- O "a sugestão estava boa?" depois do envio SAIU (13/11/2026, o Eduardo: "as msgs já
               vão pro banco quando enviadas"): mandar igual já é a aprovação; a edição, o juiz
               separa forma de conteúdo (`juiz_edicao`); o que a pessoa escreveu ou ajustou entra
               no banco na hora. O 👍/👎 fica na revisão diária do que saiu sozinho. -->

          <!-- Avaliação (RF8): a resposta sai no anúncio, para qualquer comprador. -->
          <div v-if="conversa.canal === 'avaliacao' && podeDigitar" class="flex items-start gap-1.5 px-0.5 text-[11px] leading-4 text-amber-800 dark:text-amber-300" data-aviso-publica>
            <Globe class="mt-px size-3.5 shrink-0" aria-hidden="true" />
            <span>{{ avaliacoesDados?.aviso || AVISO_RESPOSTA_PUBLICA }}</span>
          </div>

          <!-- E-mail da ponte: como a resposta vai sair (De, Para, Assunto, assinatura, citação) e as travas -->
          <AtendimentoEmailResposta
            v-if="ehEmail && canEdit && !conversa.somente_leitura && !respondePorOutra"
            v-model:confirmou-nao-responde="confirmouNaoResponde"
            ref="previaEmailRef"
            v-model:trava="travaEmail"
            :conversa-id="conversa.id"
            :mail-message-id="emailResponder"
            :versao="detalhe.mensagens.length"
            @responder-mais-novo="emailResponder = null"
          />

          <!-- Magalu: a resposta não chega direto — a moderação decide. -->
          <div v-if="moderacao && podeDigitar" class="flex items-start gap-1.5 px-0.5 text-[11px] leading-4 text-sky-800 dark:text-sky-300">
            <ShieldCheck class="mt-px size-3.5 shrink-0" aria-hidden="true" />
            <span>{{ AVISO_MODERACAO_MAGALU }}</span>
          </div>

          <div class="relative">
            <!-- O atalho "/": a lista abre em cima da caixa, dentro da própria
                 conversa (sem portal: vale igual na tela cheia). -->
            <div
              v-if="atalhoAberto"
              class="absolute bottom-full left-0 z-[60] mb-1 w-[380px] max-w-full rounded-md border bg-background p-1 shadow-lg"
              data-atalho-prontas
            >
              <div class="px-2 pb-1 pt-0.5 text-[10px] text-muted-foreground">Respostas prontas · ↑↓ escolhe · Enter insere · Esc fecha</div>
              <ul v-if="listaAtalho.length" id="atalho-prontas" role="listbox" aria-label="respostas prontas" class="max-h-64 space-y-0.5 overflow-y-auto">
                <li v-for="(m, i) in listaAtalho" :id="`atalho-pronta-${i}`" :key="m.id" role="option" :aria-selected="i === atalhoIdx">
                  <button
                    type="button"
                    tabindex="-1"
                    class="w-full rounded px-2 py-1 text-left"
                    :class="i === atalhoIdx ? 'bg-muted' : 'hover:bg-muted/60'"
                    @mousedown.prevent="usarDoAtalho(m)"
                    @mousemove="atalhoIdx = i"
                  >
                    <div class="flex items-center gap-1.5 text-xs font-medium">
                      <span class="truncate">{{ m.titulo }}</span>
                      <span v-if="m.equipe_nome" class="shrink-0 rounded-full bg-sky-500/15 px-1.5 text-[10px] font-normal text-sky-800 dark:text-sky-300">{{ m.equipe_nome }}</span>
                    </div>
                    <div class="line-clamp-1 text-[11px] text-muted-foreground">{{ m.texto }}</div>
                  </button>
                </li>
              </ul>
              <div v-else class="px-2 py-2 text-xs text-muted-foreground">
                {{ buscaAtalho ? `Nenhuma resposta pronta com “${buscaAtalho}”.` : `Nenhuma resposta pronta para ${plataformaInfo(conversa.plataforma).nome}.` }}
              </div>
            </div>
            <textarea
              ref="caixa"
              v-model="texto"
              rows="3"
              :disabled="!podeDigitar || caixaPresa"
              class="block max-h-[40vh] min-h-[76px] w-full resize-y rounded-md border bg-background px-2.5 py-2 text-sm [field-sizing:content] focus:outline-none focus:ring-1 focus:ring-primary disabled:cursor-not-allowed disabled:opacity-60"
              :placeholder="podeDigitar ? (conversa.canal === 'avaliacao' ? `Escreva a resposta PÚBLICA à avaliação… (${dicaDoEnvio})` : rotuloDestino ? `${rotuloDestino}: escreva a mensagem… (${dicaDoEnvio})` : `Escreva a resposta… (${dicaDoEnvio})`) : 'Resposta desabilitada nesta conversa'"
              aria-label="resposta ao comprador"
              :aria-expanded="atalhoAberto"
              :aria-controls="atalhoAberto && listaAtalho.length ? 'atalho-prontas' : undefined"
              :aria-activedescendant="atalhoAberto && listaAtalho.length ? `atalho-pronta-${atalhoIdx}` : undefined"
              @keydown="aoTeclar"
              @paste="aoColar"
              @blur="atalhoFechado = true"
              @focus="atalhoFechado = false"
            />
          </div>

          <div v-if="erroEnvio" class="rounded-md border border-red-500/40 bg-red-500/10 px-2.5 py-1.5 text-xs text-red-700 dark:text-red-300">
            <div class="flex items-start gap-2">
              <span class="flex-1 font-medium">{{ erroEnvio.texto }}<template v-if="erroEnvio.motivos.length">:</template></span>
              <button type="button" class="shrink-0 opacity-70 hover:opacity-100" title="fechar" @click="erroEnvio = null"><X class="size-3.5" /></button>
            </div>
            <ul v-if="erroEnvio.motivos.length" class="mt-0.5 list-inside list-disc">
              <li v-for="(mo, i) in erroEnvio.motivos" :key="i">{{ mo }}</li>
            </ul>
            <!-- Alguém respondeu enquanto a pessoa escrevia: a conversa já foi
                 relida acima; ela confere e decide. -->
            <button
              v-if="erroEnvio.confirmar && podeEnviar"
              type="button"
              class="mt-1 rounded border border-red-500/40 bg-background px-1.5 py-0.5 font-medium hover:bg-red-500/10"
              :title="erroEnvio.naoResponde ? 'você sabe que o endereço é de não responder e quer mandar mesmo assim' : 'você viu a resposta que já saiu e quer mandar a sua também'"
              @click="enviar(erroEnvio.naoResponde ? { confirmarNaoResponde: true } : { confirmar: true })"
            >Conferi — enviar mesmo assim</button>
          </div>
          <div v-else-if="lacunas.length && podeDigitar" class="text-[11px] text-amber-800 dark:text-amber-300">
            Troque {{ lacunas.join(', ') }} pelo dado antes de enviar.
          </div>
          </template>

          <!-- A linha de ação. Na observação (sem caixa nem Enviar) fica só o "Não
               precisa de resposta", logo abaixo do painel "O que a IA responderia". -->
          <div v-if="!observacao || naoPrecisaNoRodape" class="flex flex-wrap items-center gap-1.5" data-linha-de-acao>
            <template v-if="!observacao">
            <!-- Ao fechar, o foco fica na caixa de resposta (onde a resposta
                 pronta entrou), não volta para o botão do menu. -->
            <PopoverRoot v-if="modelosQueServem.length" v-model:open="menuModelos">
              <PopoverTrigger as-child>
                <Button size="sm" variant="outline" class="h-8 px-2 text-xs" :disabled="!podeDigitar">
                  <MessageSquareText class="mr-1 size-3.5" /> Respostas prontas <ChevronDown class="ml-0.5 size-3.5" />
                </Button>
              </PopoverTrigger>
              <PopoverPortal>
                <PopoverContent
                  side="top"
                  align="start"
                  :side-offset="4"
                  :collision-padding="8"
                  class="z-[70] w-[380px] max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
                  @close-auto-focus="(e: Event) => e.preventDefault()"
                >
                  <input v-model="buscaModelo" class="mb-1.5 h-8 w-full rounded-md border bg-background px-2 text-sm" placeholder="buscar resposta pronta… (↑↓ e Enter)" aria-label="buscar resposta pronta" @keydown="teclaDoMenu" />
                  <ul v-if="modelosDaConversa.length" class="max-h-72 space-y-0.5 overflow-y-auto">
                    <li v-for="(m, i) in modelosDaConversa" :key="m.id">
                      <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-muted" :class="{ 'bg-muted': i === menuIdx }" @click="inserirModelo(m)">
                        <div class="flex items-center gap-1.5 text-xs font-medium">
                          <span>{{ m.titulo }}</span>
                          <span v-if="m.equipe_nome" class="shrink-0 rounded-full bg-sky-500/15 px-1.5 text-[10px] font-normal text-sky-800 dark:text-sky-300">{{ m.equipe_nome }}</span>
                        </div>
                        <div class="line-clamp-2 text-[11px] text-muted-foreground">{{ m.texto }}</div>
                      </button>
                    </li>
                  </ul>
                  <div v-else class="px-2 py-3 text-center text-xs text-muted-foreground">
                    {{ buscaModelo ? 'Nada com essa busca.' : `Nenhuma resposta pronta para ${plataformaInfo(conversa.plataforma).nome}.` }}
                    <button type="button" class="mt-1 block w-full underline" @click="menuModelos = false; emit('abrirAba', 'modelos')">cadastrar em Respostas prontas</button>
                  </div>
                </PopoverContent>
              </PopoverPortal>
            </PopoverRoot>
            <!-- E-mail da ponte: a IA nunca responde e-mail — o botão nem aparece (o
                 servidor recusa com a mesma frase, MOTIVO_EMAIL_SO_PESSOA). -->
            <Button v-if="podeSugerir && !ehEmail" size="sm" variant="outline" class="h-8 px-2 text-xs" :disabled="gerando" title="pedir uma sugestão de resposta à IA agora" @click="sugerir">
              <Loader2 v-if="gerando" class="mr-1 size-3.5 animate-spin" />
              <Sparkles v-else class="mr-1 size-3.5" />
              Sugerir resposta
            </Button>
            </template>
            <!-- À direita, juntos (o ml-auto é do grupo; sem caber, descem juntos para a
                 linha de baixo): o contador, o "Não precisa de resposta", o microfone e o
                 Enviar. Se nem assim couber (celular estreito), o grupo quebra a linha. -->
            <div class="ml-auto flex flex-wrap items-center justify-end gap-1.5" data-acoes-do-envio>
              <span
                v-if="!observacao && limite && podeDigitar"
                class="text-[11px] tabular-nums"
                :class="acimaDoLimite ? 'font-semibold text-red-600 dark:text-red-400' : tamanho > limite * 0.9 ? 'text-amber-700 dark:text-amber-300' : 'text-muted-foreground'"
                :title="`limite de ${limite} caracteres neste canal${variasCaixas(conversa.plataforma) ? ` (${canalLabel(conversa.canal)})` : ''}, contados como a plataforma conta (espaços repetidos não contam${conversa.plataforma === 'ml' ? '; emoji sai e … vira ...' : ''})`"
              >{{ tamanho }}/{{ limite }}</span>
              <!-- NÃO PRECISA DE RESPOSTA (16/11/2026, o dono: "um botao n precisa de
                   resposta q bota do lado do enviar msg"): tira a bolinha sem responder;
                   vale com a caixa travada. Amazon com o link "Solucionar o caso": o
                   balão explica, e o link de verdade abre a Amazon e marca aqui
                   (naoPrecisaComLink) — o único balão do `balaoNaoPrecisa`. -->
              <PopoverRoot v-if="naoPrecisaComBalao" v-model:open="balaoNaoPrecisa">
                <PopoverTrigger as-child>
                  <Button
                    size="sm"
                    variant="outline"
                    class="h-8 px-2 text-xs"
                    :disabled="!!acao"
                    :title="tituloNaoPrecisa"
                    aria-label="Não precisa de resposta"
                    data-nao-precisa
                  >
                    <Loader2 v-if="acao === 'nao_precisa'" class="size-3.5 animate-spin" />
                    <MailX v-else class="size-3.5" />
                    <span class="ml-1 sm:hidden">Não precisa</span>
                    <span class="ml-1 hidden sm:inline">Não precisa de resposta</span>
                  </Button>
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent
                    side="top"
                    align="end"
                    :side-offset="4"
                    :collision-padding="8"
                    class="z-[70] w-[320px] max-w-[calc(100vw-16px)] rounded-md border bg-background p-3 text-xs shadow-lg"
                    data-balao-nao-precisa
                  >
                    <p class="text-sm font-medium">Não precisa de resposta?</p>
                    <p class="mt-1 text-muted-foreground">
                      A conversa sai da fila de aguardando. O link abre a Amazon numa aba nova e marca o caso como resolvido na Amazon
                      ("Não é necessária resposta") — sem isso a Amazon conta a mensagem como atrasada.
                    </p>
                    <div class="mt-2.5 flex flex-wrap items-center justify-end gap-1.5">
                      <button type="button" class="rounded px-1.5 py-1 text-muted-foreground underline hover:text-foreground" @click="naoPrecisaSoAqui">só marcar aqui</button>
                      <Button as="a" size="sm" class="h-7 px-2 text-xs" :href="amazon.semResposta" target="_blank" rel="noopener noreferrer" @click="naoPrecisaComLink">
                        <ExternalLink class="mr-1 size-3.5" /> Marcar e abrir na Amazon
                      </Button>
                    </div>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <Button
                v-else-if="naoPrecisaNoRodape"
                size="sm"
                variant="outline"
                class="h-8 px-2 text-xs"
                :disabled="!!acao"
                :title="tituloNaoPrecisa"
                :aria-label="conversa.sem_resposta_necessaria ? 'Precisa de resposta' : 'Não precisa de resposta'"
                data-nao-precisa
                @click="naoPrecisaDoRodape"
              >
                <Loader2 v-if="acao === 'nao_precisa'" class="size-3.5 animate-spin" />
                <Undo2 v-else-if="conversa.sem_resposta_necessaria" class="size-3.5" />
                <MailX v-else class="size-3.5" />
                <span v-if="conversa.sem_resposta_necessaria" class="ml-1">Precisa de resposta</span>
                <template v-else>
                  <span class="ml-1 sm:hidden">Não precisa</span>
                  <span class="ml-1 hidden sm:inline">Não precisa de resposta</span>
                </template>
              </Button>
              <!-- M-891: o microfone que escreve. O texto entra no cursor ao Parar; nada é enviado. -->
              <Button
                v-if="mostraMicrofone"
                size="sm"
                variant="outline"
                :class="ditado === 'parado' ? 'h-8 w-8 p-0' : ditado === 'gravando' ? 'h-8 border-red-500/40 bg-red-500/10 px-2 text-xs text-red-700 hover:bg-red-500/20 hover:text-red-700 dark:text-red-300 dark:hover:text-red-300' : 'h-8 px-2 text-xs'"
                :disabled="(ditado === 'parado' && caixaPresa) || ditado === 'transcrevendo'"
                :title="ditado === 'parado' ? 'Microfone' : ditado === 'gravando' ? 'Parar' : 'Transcrevendo…'"
                :aria-label="ditado === 'parado' ? 'Microfone' : ditado === 'gravando' ? 'Parar' : 'Transcrevendo…'"
                data-microfone
                @click="alternarDitado()"
              >
                <Mic v-if="ditado === 'parado'" class="size-4" aria-hidden="true" />
                <template v-else-if="ditado === 'gravando'">
                  <span class="mr-1 size-2 animate-pulse rounded-full bg-red-600" aria-hidden="true" /><Mic class="mr-1 size-3.5" aria-hidden="true" />Parar
                </template>
                <!-- No celular, só o giro: com o texto, o Enviar saía da tela. -->
                <template v-else><Loader2 class="size-3.5 animate-spin sm:mr-1" aria-hidden="true" /><span class="hidden sm:inline">Transcrevendo…</span></template>
              </Button>
              <Button
                v-if="!observacao"
                size="sm"
                class="h-8"
                :disabled="!podeEnviar"
                :title="incertos.has(conversaId) ? 'travado até a conversa mostrar se o último envio saiu' : `enviar (${ehEmail ? 'Ctrl+Enter' : 'Enter'})`"
                data-enviar-resposta
                @click="enviar()"
              >
                <Loader2 v-if="caixaPresa" class="mr-1.5 size-4 animate-spin" />
                Enviar
              </Button>
            </div>
          </div>
          </template>
        </div>
      </template>
    </div>

    <!-- pedido -->
    <div v-if="gaveta && !telaLarga && !semPainelDePedido" class="fixed inset-0 z-40 bg-black/40" @click="gaveta = false" />
    <!-- Carrinho/comentário (02/10/2026): sem pedido — o cartão deles é o do
         topo. O Zap (19/10/2026) também não tem pedido (até a Onda 6). -->
    <aside
      v-if="detalhe && pedidoVisivel && !semPainelDePedido"
      class="flex min-h-0 flex-col border-l bg-card"
      :class="telaLarga ? 'w-[340px] shrink-0' : 'fixed inset-y-0 right-0 z-50 w-[min(380px,92vw)] shadow-2xl'"
    >
      <AtendimentoPedido
        :key="detalhe.conversa.id"
        ref="painelPedidoRef"
        :conversa="detalhe.conversa"
        :contexto="detalhe.contexto"
        :pedido-mkt="pedidoMkt"
        :produto="produtoAnuncio"
        :produtos-conversa="produtosConversa"
        :can-edit="canEdit"
        :cliente="cliente"
        :leitura-ativa="flags?.leitura_ativa !== false"
        :atualizavel="detalhe.pedido_atualizavel ?? null"
        :painel="painelDados"
        :painel-carregando="painelCarregando"
        :painel-erro="painelErro"
        :avaliacoes="avaliacoesDados"
        :reclamacoes="reclamacoesDados"
        :garantia="garantiaSituacao"
        :garantia-carregando="garantiaCarregando"
        :garantia-erro="garantiaErro"
        :garantia-acesso="garantiaAcesso"
        :emails-sinal="emailsSinal"
        :termo-busca="termoBusca"
        @vincular-garantia="vincularAberto = true"
        @recarregar-garantia="carregarGarantia(detalhe!.conversa.id)"
        @fechar="alternarPedido"
        @atualizado="aoAtualizarPedido"
        @ir-para="irPara"
        @abrir-imagem="abrirImagem"
        @devolucao-respondida="aoResponderDevolucao"
        @recarregar-painel="(atualizar: boolean) => carregarPainel(detalhe!.conversa.id, atualizar)"
      />
    </aside>

    <!-- Vincular à garantia (§5.1) -->
    <GarantiaVincular
      v-if="vincularAberto && detalhe && podeVincularGarantia"
      :key="detalhe.conversa.id"
      :conversa="detalhe.conversa"
      :mensagens="detalhe.mensagens"
      :situacao="garantiaSituacao"
      @fechar="vincularAberto = false"
      @vinculado="aoVincularGarantia"
    />

    <!-- foto do cliente, grande -->
    <div
      v-if="imagemAberta"
      class="fixed inset-0 z-[80] flex items-center justify-center bg-black/80 p-4"
      role="dialog"
      aria-modal="true"
      :aria-label="imagemAberta.nome"
      @click.self="imagemAberta = null"
    >
      <video v-if="imagemAberta.tipo === 'video' && !visorFalhou" :src="imagemAberta.url" :aria-label="imagemAberta.nome" controls autoplay playsinline class="max-h-[88vh] max-w-full rounded-md bg-black shadow-2xl" data-visor-video @error="visorFalhou = true" />
      <!-- O vídeo que não carregou (25/11/2026): dizer, em vez da tela preta parada. -->
      <div v-else-if="imagemAberta.tipo === 'video'" class="max-w-sm rounded-md bg-white/10 px-4 py-3 text-center text-sm text-white" role="alert" data-visor-erro>
        Não deu para tocar este vídeo aqui. O arquivo original continua na mensagem (no e-mail: "ver o e-mail inteiro" › Anexos).
      </div>
      <img v-else :src="imagemAberta.url" :alt="imagemAberta.nome" referrerpolicy="no-referrer" class="max-h-[88vh] max-w-full rounded-md object-contain shadow-2xl" />
      <div class="absolute right-3 top-3 flex items-center gap-2">
        <a :href="imagemAberta.url" target="_blank" rel="noopener noreferrer" class="rounded-md bg-white/15 px-2 py-1 text-xs text-white hover:bg-white/25">abrir original</a>
        <button ref="fecharVisorRef" type="button" class="rounded-md bg-white/15 p-1.5 text-white hover:bg-white/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white" title="fechar (Esc)" aria-label="fechar (Esc)" @click="imagemAberta = null"><X class="size-4" aria-hidden="true" /></button>
      </div>
    </div>
  </div>
</template>
