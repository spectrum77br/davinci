/**
 * Afiliados do Mercado Livre (M-437, 04/12/2026): a venda líquida, os pedidos e o que se pagou aos
 * afiliados em cada dia. Não há API: o endereço que a Central de afiliados usa, aberto no perfil
 * logado, devolve o JSON na própria página. Só GET.
 */
import type { Page } from "puppeteer-core";
import { Parada, type Sessao } from "./conferencia";
import type { Leitor } from "./leitura";

const PRODUTOS =
  "https://vendedores.mercadolivre.com.br/meliconnect/api/seller-affiliates/dashboard/products" +
  "?sales_type=net_sales&campaign_sales=false";

// No login, e em página de erro, o texto não é JSON.
const SCRIPT = `(() => {
  try { return { status: 200, body: JSON.parse(document.body.innerText) }; } catch { return { status: 200 }; }
})()`;

/** Uma página da lista de produtos do dia; o resumo do dia vem em todas. */
async function abrir(page: Page, s: Sessao, dia: string, pagina: number): Promise<any> {
  for (let tentativa = 1; ; tentativa++) {
    try {
      // A 1ª abertura pode passar por outras páginas antes desta (a KFA passa): esperar assentar.
      const resposta = await page.goto(`${PRODUTOS}&date_from=${dia}&date_to=${dia}&page=${pagina}`, {
        waitUntil: "networkidle2",
        timeout: 60_000,
      });
      s.marcar();
      const { body } = await s.avaliar(SCRIPT, () => undefined);
      if (body?.summary && body.items) return body;
      const http = resposta?.status() ?? 0;
      const erro = `o Mercado Livre não mostrou os números (HTTP ${http})`;
      // Bloqueio não se tenta de novo: insistir piora.
      throw [403, 429].includes(http) ? new Parada("bloqueada", erro) : new Error(erro);
    } catch (e) {
      // Se a abertura falhou, a aba pode estar no dia anterior: só abrindo de novo.
      if (e instanceof Parada) throw e;
      if (tentativa === 1) continue;
      if (/\/login\b/.test(page.url().split("?")[0])) throw new Parada("deslogada", "conta deslogada no perfil");
      throw e;
    }
  }
}

/** Número que não veio é erro: nunca vira zero. */
function numero(valor: unknown): number {
  if (typeof valor !== "number") throw new Error("a resposta do Mercado Livre veio sem um dos números");
  return valor;
}

export const lerMl: Leitor = async (job, page, s) => {
  await page.setCacheEnabled(false); // os mesmos dias são relidos todo dia
  return {
    lerDia: async (dia) => {
      const { summary, items } = await abrir(page, s, dia, 0);
      const total = {
        vendas: numero(summary.totalSales?.value),
        pedidos: numero(summary.salesCount),
        investimento: numero(summary.fee?.value),
      };
      if (!job.por_item) return { afiliados: { total } };
      const produtos: any[] = [...items.products];
      for (let pagina = 1; pagina < items.pagination.pages; pagina++) {
        produtos.push(...(await abrir(page, s, dia, pagina)).items.products);
      }
      // Anúncios diferentes: uma página repetida completaria a conta das linhas.
      const anuncios = new Set(produtos.map((p) => p.itemId)).size;
      if (anuncios < items.pagination.total) throw new Error(`só ${anuncios} de ${items.pagination.total} produtos`);
      return {
        afiliados: {
          total,
          itens: produtos.map((p) => ({
            chave: `MLB${p.itemId}`,
            titulo: p.itemName,
            vendas: numero(p.salesAmount),
            pedidos: numero(p.salesCount),
            investimento: numero(p.estimatedCommission),
          })),
        },
      };
    },
  };
};
