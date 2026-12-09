import { isoDateBrt, isoDaysAgo, isoToday } from '~/lib/date'

// As duas listas consultam o mesmo período de expedição, inclusive com os limites invertidos.
export function periodoExpedicao(de: string, ate: string) {
  const inicio = de || isoToday()
  const fim = ate || isoToday()
  return inicio <= fim ? { inicio, fim } : { inicio: fim, fim: inicio }
}

type CortePedido = {
  loja?: string | null
  ship_deadline?: string | null
  ship_deadline_agenda?: { vendido_ate: string; envie_ate: string } | null
}

export const horaExpedicaoBrt = new Intl.DateTimeFormat('pt-BR', {
  timeZone: 'America/Sao_Paulo', hour: '2-digit', minute: '2-digit',
})

// A dica do "envio dd/mm hh:mm": de onde veio o horário. ML de agência com
// agenda (dono, 30/11/2026): o "envie até / vendido até" da conta no ML.
export function corteTitulo(row: CortePedido): string {
  const ag = row.ship_deadline_agenda
  if (ag) return `Agenda da conta no ML: envie até ${ag.envie_ate} o que foi vendido até ${ag.vendido_ate}`
  return 'Despachar até (prazo do marketplace)'
}

// Dia da previsão pelo corte: 'hoje' = corte hoje ou atrasado (sai JÁ);
// 'amanha' = corte amanhã (dá pra ir adiantando). Eduardo, 2026-08-26:
// "os de hoje... e os de amanha pra ja ir adiantando". O corte é por
// pedido (replicado nos itens). Sem deadline não rola em previsão (o
// backend exige corte na janela), mas na dúvida conta como hoje.
export function previsaoDia(row: CortePedido): 'hoje' | 'amanha' {
  if (!row.ship_deadline) return 'hoje'
  const dl = new Date(row.ship_deadline)
  const diaCorte = isoDateBrt(dl)
  if (diaCorte <= isoToday()) return 'hoje'
  // Prazo pela AGENDA da conta no ML (30/11/2026): o dia já é o de verdade
  // ("envie até 13:00" de amanhã é adiantamento) — a folga abaixo não vale.
  if (row.ship_deadline_agenda) return 'amanha'
  // ML de AGÊNCIA SEM agenda: o SLA do ML vem 23:59 e o backend soma +1 dia no corte
  // salvo (folga de "posta na manhã seguinte" — vale pro card de atrasados,
  // ver _ml_corte_agencia). Pra SEPARAÇÃO isso invertia o dia: o ML manda
  // enviar hoje/24h e a tela dizia "amanhã" (Eduardo, 2026-08-27: "tem dois
  // com a previsao amanha e esta para enviar hoje, em 24 horas"). Agência
  // (corte amanhã às 23:59) conta como HOJE; coleta de amanhã (hora real,
  // ex. 13:30) segue como adiantamento.
  const ehML = (row.loja || '').trim().toUpperCase().startsWith('ML')
  if (ehML && diaCorte === isoDaysAgo(-1) && horaExpedicaoBrt.format(dl) === '23:59') return 'hoje'
  return 'amanha'
}

export const avisoEtiquetaRestrita = 'Impressão pela equipe autorizada'

export function podeImprimirEtiqueta(pedido: { etiqueta_disponivel?: boolean; etiqueta_restrita?: boolean }): boolean {
  return pedido.etiqueta_disponivel === true && pedido.etiqueta_restrita !== true
}
