// Ajuda do Produtos 2 (M-145, 28/11/2026): em que tela o ERP embutido do Produtos 2 está. A moldura
// não sabe a tela do ERP; ele só marca no próprio <body> data-product-editor="true|false" e
// data-products-tab="products|listings" a cada desenho (chrome.js, applyBlingLayout). A moldura
// (ErpTelas) lê essas marcas dentro do quadro (mesmo endereço) e acompanha as mudanças; a página
// erp-produtos escolhe a ajuda por esta tela. Estado único via useState (como o useAjuda).
// M-256 (02/12/2026): a aba Movimentação (data-products-tab="movimentacao") tem a ajuda dela.
export type TelaErpProdutos = 'lista' | 'cadastro' | 'anuncios' | 'movimentacao'

/** A tela do Produtos 2 agora. Começa como lista (marca ainda não lida). */
export function useTelaErpProdutos() {
  return useState<TelaErpProdutos>('erp:produtosTela', () => 'lista')
}

/**
 * Lê as marcas do <body> do ERP, nesta ordem: produto aberto → cadastro; aba Anúncios → anuncios;
 * aba Movimentação → movimentacao;
 * lista, ou marca que não deu para ler (sem body, outra tela do ERP, valor estranho) → lista.
 */
export function telaDasMarcas(corpo: { dataset?: Record<string, string | undefined> } | null | undefined): TelaErpProdutos {
  const marcas = corpo?.dataset
  if (marcas?.productEditor === 'true') return 'cadastro'
  if (marcas?.productsTab === 'listings') return 'anuncios'
  if (marcas?.productsTab === 'movimentacao') return 'movimentacao'
  return 'lista'
}
