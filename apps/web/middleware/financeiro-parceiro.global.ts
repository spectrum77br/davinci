// M-1103 (Financeiro passo 3, 18/12/2026, prévias 189/190): Fornecedor e Cliente de Cadastros › Financeiro
// viraram o Parceiro, e Fornecedor modelo e Cliente modelo o Parceiro modelo. Quem abrir um endereço
// antigo (favorito, link, a Contas de antes) vai para a aba nova, sem página de erro; a permissão é a
// mesma (middleware `admin` da página). Como o vue-router casava a página: sem diferença de maiúsculas
// e com ou sem a barra no fim. Molde: bancos-conta-financeira.global.ts.
// M-1121 (Prévia 204, 19/12/2026): a aba Regra de lançamento saiu; o endereço dela leva a Cadastros › Financeiro (o
// clique no grupo: a subaba Parceiro).
const PARA: Record<string, string> = {
  '/cadastros/financeiro-fornecedor': '/cadastros/financeiro-parceiro',
  '/cadastros/financeiro-cliente': '/cadastros/financeiro-parceiro',
  '/cadastros/financeiro-fornecedor-modelo': '/cadastros/financeiro-parceiro-modelo',
  '/cadastros/financeiro-cliente-modelo': '/cadastros/financeiro-parceiro-modelo',
  '/cadastros/financeiro-regra-lancamento': '/cadastros/financeiro-parceiro',
}

export default defineNuxtRouteMiddleware((to) => {
  const destino = PARA[to.path.toLowerCase().replace(/\/+$/, '')]
  if (!destino) return
  return navigateTo(destino, { replace: true })
})
