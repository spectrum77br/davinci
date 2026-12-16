// As equipes de venda (M-922, Prévia 165, 15/12/2026). A lista é a de Cadastros › Venda › Equipe, lida
// de GET /api/equipes ([{ id, numero, nome }], todo logado); aqui ficam o tipo, a reserva das 3 de
// hoje (a mesma do servidor, services/equipes.py) e as contas de nome. Sem Vue e sem `~/`, para os
// testes carregarem o arquivo de verdade.
//
// `numero` (1, 2, 3, 4…) é o que se grava na conta (commercial_team; na pessoa saiu na M-977); `id`
// (101, 102, 103, 104…) é o código do acesso às contas (sales_team, sales_teams). Os dois nunca mudam:
// só o Nome.
export type Equipe = { id: number; numero: number; nome: string }

// Vale enquanto a lista não foi lida (ou se a leitura falhou).
export const EQUIPES_RESERVA: readonly Equipe[] = [
  { id: 101, numero: 1, nome: 'Equipe 1' },
  { id: 102, numero: 2, nome: 'Equipe 2' },
  { id: 103, numero: 3, nome: 'Equipe 3' },
]

// A–Z sem diferenciar maiúscula nem acento, com o número pelo valor ("Equipe 2" antes de "Equipe 10").
const AZ = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' })
export const compararNomes = (a: string, b: string): number => AZ.compare(a, b)

const inteiroPositivo = (v: unknown): v is number => typeof v === 'number' && Number.isInteger(v) && v > 0

// O que veio de GET /api/equipes, em A–Z e só com o que serve; null = nada que preste (não é lista,
// veio vazia ou sem nenhum item bom): quem chama continua com a lista que já tinha.
export function equipesDaApi(dados: unknown): Equipe[] | null {
  if (!Array.isArray(dados)) return null
  const boas: Equipe[] = []
  for (const d of dados) {
    const nome = typeof d?.nome === 'string' ? d.nome.trim() : ''
    if (inteiroPositivo(d?.id) && inteiroPositivo(d?.numero) && nome) boas.push({ id: d.id, numero: d.numero, nome })
  }
  return boas.length ? boas.sort((a, b) => AZ.compare(a.nome, b.nome)) : null
}

// O Nome da equipe da conta ou da pessoa: sem equipe, "—"; número fora da lista (a leitura falhou),
// "Equipe N".
export function nomePeloNumero(lista: readonly Equipe[], n: number | null | undefined): string {
  if (n == null) return '—'
  return lista.find((e) => e.numero === n)?.nome ?? `Equipe ${n}`
}

// Os nomes das equipes da pessoa como o servidor manda (o aviso do Controle de Estoque e o do NF
// Faturador, M-942): como estão no cadastro, sem vazio nem repetido, em A–Z. Nenhum nome = '' (sem aviso).
export function rotuloEquipe(nomes: readonly string[]): string {
  return [...new Set(nomes.map((n) => (n ?? '').trim()).filter(Boolean))].sort(compararNomes).join(', ')
}

// A equipe de um código de acesso (101 → Equipe 1); null = o código não é de equipe (201, 10001).
export function equipePeloCodigo(lista: readonly Equipe[], codigo: number | null | undefined): Equipe | null {
  return lista.find((e) => e.id === codigo) ?? null
}
