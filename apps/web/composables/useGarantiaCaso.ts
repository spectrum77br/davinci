// A leitura do caso aberto na aba Garantia do Atendimento (Prévia 162, 15/12/2026): a ficha do pedido
// (M-902), os e-mails (M-899) e o laudo (M-900), UMA vez por caso, para a coluna do meio e o resumo
// usarem a mesma. Relê tudo quando o caso, a venda dele (`garantia_id`) ou o `tique` (o Atualizar da
// aba) mudar; a resposta atrasada de outro caso não entra. `dados` é null até a 1ª resposta e quando
// a leitura não deu certo; ao reler, o de antes fica até a resposta nova.
import { onScopeDispose, reactive, watch, type Ref } from 'vue'
import { rotaDosEmails, SEM_ACESSO_EMAILS, type EmailTrocado, type Formulario } from '~/components/AtendimentoAbaGarantia.vue'
import { statusDoErro } from '~/components/AtendimentoPlataforma.vue'
import type { FichaPedido } from '~/lib/fichaPedido'
import { fraseDoErro, rotaDoCaso } from '~/lib/garantiaCaso'
import type { Entrega, Prazo } from '~/lib/garantias'

export type QualLeitura = 'ficha' | 'emails' | 'laudo'
export type LeituraDoCaso<T> = { estado: 'lendo' | 'ok' | 'erro' | 'sem_acesso'; dados: T | null; erro: string | null }

// O bloco "garantia" da ficha (GarantiaFichaOut, M-902); null sem venda.
export type BlocoGarantia = {
  garantia_id: number
  pedido: string | null
  pedido_loja: string | null
  plataforma: string | null
  conta: string | null
  nf_numero: string | null
  nf_serie: string | null
  entrega: Entrega | null
  prazo_meses: number | null
  fim_garantia: string | null
  hardware: Prazo | null
  software: Prazo | null
  conserto: { situacao: string | null; rotulo: string | null; vencido: boolean } | null
}
export type FichaDaGarantia = FichaPedido & { garantia: BlocoGarantia | null }
// GET /api/garantias/sac/{id}/laudo (M-900).
export type LaudoDaGarantia = {
  laudo_diagnostico: string | null
  laudo_tecnico: string | null
  laudo_status: 'rascunho' | 'salvo' | null
  laudo_gerado_em: string | null
  laudo_gerado_por: string | null
  laudo_salvo_em: string | null
  laudo_salvo_por: string | null
  linha_do_agente: string | null
  pode_editar: boolean
}

// Cada leitura é `reactive`: `leitura.ficha.estado` vale igual no script, no template e passada por prop.
export type LeituraDaGarantia = {
  ficha: LeituraDoCaso<FichaDaGarantia>
  emails: LeituraDoCaso<EmailTrocado[]>
  laudo: LeituraDoCaso<LaudoDaGarantia>
  // `quieta`: se a leitura falhar, fica o que já estava na tela (a busca da resposta que acabou de sair).
  reler: (qual?: QualLeitura, quieta?: boolean) => Promise<void>
}

const PADRAO: Record<QualLeitura, string> = {
  ficha: 'Não consegui ler o pedido',
  emails: 'Não consegui carregar os e-mails',
  laudo: 'Não consegui ler o laudo',
}

export function useGarantiaCaso(caso: Ref<Formulario | null>, tique: Ref<number>): LeituraDaGarantia {
  const { api } = useApi()
  const nova = <T>() => reactive({ estado: 'lendo', dados: null, erro: null }) as LeituraDoCaso<T>
  const leituras = { ficha: nova<FichaDaGarantia>(), emails: nova<EmailTrocado[]>(), laudo: nova<LaudoDaGarantia>() }
  // Só a última pedida de cada uma entra: trocar de caso, reler ou sair da aba vence as de antes.
  const pedido: Record<QualLeitura, number> = { ficha: 0, emails: 0, laudo: 0 }

  function limpar(qual: QualLeitura) {
    pedido[qual]++
    Object.assign(leituras[qual], { estado: 'lendo', dados: null, erro: null })
  }
  // Na releitura, o que já estava na tela fica até a resposta chegar.
  // `doErp`: a ficha sai do ERP, e não da cópia que o servidor guarda por 1 minuto.
  async function ler(qual: QualLeitura, doErp = false, quieta = false) {
    const id = caso.value?.id
    if (id === undefined) return
    const meu = ++pedido[qual]
    const alvo = leituras[qual]
    Object.assign(alvo, { estado: 'lendo', erro: null })
    try {
      const r = await api<any>(qual === 'emails' ? rotaDosEmails(id) : rotaDoCaso(id, qual === 'ficha' && doErp ? 'ficha?atualizar=1' : qual))
      if (pedido[qual] !== meu) return
      Object.assign(alvo, { estado: 'ok', dados: qual === 'emails' ? (r?.itens ?? []) : r })
    } catch (e) {
      if (pedido[qual] !== meu) return
      const semAcesso = statusDoErro(e) === 403
      if (quieta && !semAcesso && alvo.dados) {
        alvo.estado = 'ok'
        return
      }
      Object.assign(alvo, {
        estado: semAcesso ? 'sem_acesso' : 'erro',
        dados: null,
        erro: semAcesso && qual === 'emails' ? SEM_ACESSO_EMAILS : fraseDoErro(e, PADRAO[qual]),
      })
    }
  }
  const TODAS: QualLeitura[] = ['ficha', 'emails', 'laudo']
  async function reler(qual?: QualLeitura, doErp = false, quieta = false) {
    await Promise.all((qual ? [qual] : TODAS).map((q) => ler(q, doErp, quieta)))
  }

  watch([() => caso.value?.id, () => caso.value?.garantia_id, tique], ([id, garantia, vez], [idAntes, garantiaAntes, vezAntes]) => {
    if (id !== idAntes) TODAS.forEach(limpar)
    // Vinculou a venda: a ficha de antes era a do caso sem venda.
    else if (garantia !== garantiaAntes) limpar('ficha')
    // Só o Atualizar relê o ERP; abrir e trocar de caso usam a cópia do servidor.
    void reler(undefined, id === idAntes && vez !== vezAntes)
  }, { immediate: true })
  onScopeDispose(() => TODAS.forEach((q) => { pedido[q]++ }))

  return { ...leituras, reler: (qual, quieta) => reler(qual, false, quieta) }
}
