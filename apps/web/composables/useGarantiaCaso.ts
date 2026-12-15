// A leitura do caso aberto na aba Garantia do Atendimento (Prévia 162, 15/12/2026): a ficha do pedido
// (M-902), os e-mails (M-899) e o laudo (M-900), UMA vez por caso, para a coluna do meio e o resumo
// usarem a mesma. Relê tudo quando o caso, a venda dele (`garantia_id`) ou o `tique` (o Atualizar da
// aba) mudar; a resposta atrasada de outro caso não entra.
import { reactive, type Ref } from 'vue'
import type { EmailTrocado, Formulario } from '~/components/AtendimentoAbaGarantia.vue'
import type { FichaPedido } from '~/lib/fichaPedido'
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
  reler: (qual?: QualLeitura) => Promise<void>
}

export function useGarantiaCaso(_caso: Ref<Formulario | null>, _tique: Ref<number>): LeituraDaGarantia {
  const nova = <T>() => reactive({ estado: 'lendo', dados: null, erro: null }) as LeituraDoCaso<T>
  // M-904: aqui entram as três leituras.
  return {
    ficha: nova<FichaDaGarantia>(),
    emails: nova<EmailTrocado[]>(),
    laudo: nova<LaudoDaGarantia>(),
    reler: async () => {},
  }
}
