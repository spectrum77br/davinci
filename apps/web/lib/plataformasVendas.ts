// Vendas segue o cadastro de Plataforma (M-768 e M-769, 11/12/2026; a base é a M-756).
// O código gravado na Vendas continua o de hoje: o "ml" do cadastro é "mercadolivre" aqui
// (services/store_departments.py, STORE_TO_PRICING_PLATFORM) e os outros são iguais. Gravar,
// comparar, filtrar e guardar ordem seguem com o código da Vendas; só o NOME vem do cadastro.
// O Site fica fora da Vendas (MANUAL_DEPARTMENT_PLATFORMS: sem tabela de preços).
// A troca fica só aqui (a mesma do servidor: store_departments.py, plataformas_da_vendas/nome_na_vendas).
import type { Plataforma } from '~/composables/usePlataformas'

/** As plataformas do cadastro que não têm tabela de preços. */
export const FORA_DA_VENDAS: ReadonlySet<string> = new Set(['site'])
/** A ordem de quem não está no cadastro: no fim. */
export const FORA_DO_CADASTRO = 9999

/** O código do cadastro como a Vendas grava: 'ml' → 'mercadolivre'; o resto igual. */
export function codigoNaVendas(codigo: string): string {
  const c = (codigo || '').trim().toLowerCase()
  return c === 'ml' ? 'mercadolivre' : c
}

/** O que a Vendas lê do usePlataformas() (a lista do cadastro, já na ordem dele e reativa). */
export type LeituraDoCadastro = { lista: () => readonly Plataforma[] }

export type PlataformaDaVendas = { value: string; label: string }

/**
 * As três leituras da Vendas sobre o cadastro (chame no setup, com o usePlataformas() da tela):
 * - plataformasDaVendas(): {value: código da Vendas, label: Nome} na ordem do cadastro, sem o Site;
 * - nomeNaVendas(valor): o Nome do cadastro ('mercadolivre' → o do ml); fora dele, o próprio código;
 * - ordemNaVendas(valor): a posição no cadastro (0, 1, …); fora dele, FORA_DO_CADASTRO.
 * Lidas dentro de computed/template, seguem o cadastro na hora (a lista é reativa).
 */
export function plataformasVendas(cadastro: LeituraDoCadastro) {
  function plataformasDaVendas(): PlataformaDaVendas[] {
    const saida: PlataformaDaVendas[] = []
    const vistas = new Set<string>()
    for (const p of cadastro.lista()) {
      const value = codigoNaVendas(p.codigo)
      if (!value || FORA_DA_VENDAS.has(value) || vistas.has(value)) continue
      vistas.add(value)
      saida.push({ value, label: p.nome || value })
    }
    return saida
  }
  function nomeNaVendas(valor: string): string {
    const v = codigoNaVendas(valor)
    return cadastro.lista().find((p) => codigoNaVendas(p.codigo) === v)?.nome || valor
  }
  function ordemNaVendas(valor: string): number {
    const i = plataformasDaVendas().findIndex((p) => p.value === codigoNaVendas(valor))
    return i < 0 ? FORA_DO_CADASTRO : i
  }
  return { plataformasDaVendas, nomeNaVendas, ordemNaVendas }
}
