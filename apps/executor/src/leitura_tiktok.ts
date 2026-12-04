/**
 * TikTok por dia (M-435, 04/12/2026), pelas consultas que o próprio painel da loja faz: o robô abre a
 * página, vê com que endereço ela consulta e repete a consulta. São três páginas: Afiliados (venda e
 * comissão), Ads (GMV Max) e Tráfego (impressões e cliques de afiliado).
 *
 * Não clica em nada e NUNCA abre /ads-creation: só abrir essa página já cria a conta de Ads da loja.
 */
import type { HTTPRequest, Page } from "puppeteer-core";
import { Parada, secao, TIMEOUT_FETCH_MS, _ritmo } from "./conferencia";
import { ddmm, epochInicioDia, hojeBRT, reais, somarDias } from "./conferencia_util";
import type { Bloco, Item, Leitor, Numeros } from "./leitura";

const SELLER = "https://seller-br.tiktok.com";
const AFILIADOS = "/api/v1/oec/affiliate/compass/";
const ADS = "/oec_ads/shopping/v1/oec/";

/** `consulta`: a que a página faz sozinha ao abrir. */
const PAGINAS = {
  afiliados: {
    endereco: "https://affiliate.tiktok.com/insights/transaction-analysis?shop_region=BR",
    consulta: `${AFILIADOS}transaction/core_performance/get`,
  },
  ads: { endereco: `${SELLER}/affiliate/platform/homepage`, consulta: `${ADS}get_onboard_info` },
  trafego: {
    endereco: `${SELLER}/compass/product-traffic-analysis`,
    consulta: "/api/v1/insights/seller/ttp/product/traffic/shop/total/list",
  },
};

// A assinatura só vale para o pedido da página; sem ela o TikTok responde igual.
const ASSINATURA = ["msToken", "X-Bogus", "X-Gnarly", "X-Tts-Oec-Bsid", "_signature"];
const LOGIN = /login|passport|sign-?in|register/i;
// Os campos que a tela de afiliados pede.
const METRICAS_DO_TOTAL = [1, 2, 3, 12, 16, 18, 5, 6, 20, 10, 24, 22, 19, 25, 28, 27, 26, 29, 4, 11];
const ORIGEM_AFILIADO = 3;
// Por dia, as telas pedem uma semana de cada vez.
const JANELA = 7;

type Consultar = (rota: string, corpo?: unknown, busca?: Record<string, string>) => Promise<any>;

/** Barra a página que cria a conta de Ads, e o que ela pediria se o painel a abrisse por dentro. */
async function barrarCriacaoDeAds(page: Page): Promise<void> {
  const proibido = (r: HTTPRequest) =>
    /ads-creation/i.test(r.url()) || (!r.isNavigationRequest() && /ads-creation/i.test(r.frame()?.url() ?? ""));
  // Pedido que sai pelo service worker não passa pela barreira.
  await page.setBypassServiceWorker(true);
  await page.setRequestInterception(true);
  page.on("request", (r) => void (proibido(r) ? r.abort() : r.continue()).catch(() => undefined));
}

/** Do erro só volta o nome: a mensagem pode trazer o endereço da chamada. */
function scriptDaConsulta(endereco: string, corpo: unknown): string {
  return `(async () => {
  const c = new AbortController();
  const t = setTimeout(() => c.abort(), ${TIMEOUT_FETCH_MS});
  try {
    const r = await fetch(${JSON.stringify(endereco)}, {
      method: ${JSON.stringify(corpo ? "POST" : "GET")}, credentials: "include", signal: c.signal,
      headers: { "content-type": "application/json" },
      body: ${corpo ? JSON.stringify(JSON.stringify(corpo)) : "undefined"},
    });
    return { status: r.status, body: await r.json().catch(() => null) };
  } catch (e) {
    return { status: -1, erro: String(e && e.name) };
  } finally {
    clearTimeout(t);
  }
})()`;
}

const numero = (v: unknown) => {
  const n = reais(v);
  if (n === null) throw new Error("o TikTok respondeu sem um dos números");
  return n;
};

/** Os dias de uma janela que termina em `fim`. */
const diasAte = (fim: string) => Array.from({ length: JANELA }, (_, i) => somarDias(fim, i - JANELA + 1));

/** Venda, comissão e pedidos de afiliado. `porCategoria`: também a venda de cada categoria. */
async function lerAfiliados(
  consultar: Consultar,
  fim: string,
  porCategoria: boolean,
  avisos: string[]
): Promise<[string, Bloco][]> {
  const dias = diasAte(fim);
  const pedir = async (rota: string, parametros: object) => {
    const time_descriptor = {
      timezone_offset: -10800,
      start_time: epochInicioDia(dias[0]),
      end_time: epochInicioDia(somarDias(fim, 1)), // não entra no período
      granularity_type: 2, // por dia
      time_option_type: 3,
      time_context: "101",
    };
    const corpo = { params: [{ time_descriptor, ...parametros }], locale: "pt-BR" };
    return (await consultar(`${AFILIADOS}transaction/${rota}/get`, corpo)).segments[0];
  };
  const doDia = (lista: any[], dia: string) => {
    const achado = lista.find((x) => x.time_descriptor.start_time === epochInicioDia(dia));
    if (!achado) throw new Error(`o TikTok não trouxe ${ddmm(dia)}`);
    return achado.metrics;
  };

  const total = await pedir("core_performance", { metric_types: METRICAS_DO_TOTAL });
  const categorias = porCategoria ? await pedir("decomposition", { dimension_type: 3, metric_types: [1] }) : null;
  const lidos: [string, Bloco][] = [];
  for (const dia of dias) {
    const m = doDia(total.time_split_metrics_list, dia);
    const vendas = numero(m.affiliate_gmv.amount);
    const ticket = reais(m.average_order_value?.amount);
    const itens: Item[] | null =
      categorias &&
      // Semana sem nenhuma venda de afiliado vem sem a lista.
      (categorias.dimension_split_metrics_list ?? [])
        .map((c: any) => ({
          chave: String(c.product_category_id),
          vendas: numero(doDia(c.time_split_metrics_list, dia).affiliate_gmv.amount),
        }))
        .filter((i: Item) => i.vendas);
    const soma = (itens ?? []).reduce((t, i) => t + i.vendas!, 0);
    // Pode sobrar venda sem categoria; nenhuma, ou mais que o total, é categoria lida errada.
    if (itens && (soma > vendas + 0.01 || (vendas && !soma))) {
      avisos.push(`afiliados ${ddmm(dia)}: as categorias somam ${soma.toFixed(2)} e o dia, ${vendas.toFixed(2)}`);
      continue;
    }
    const pedidos = vendas && ticket ? Math.round(vendas / ticket) : vendas ? null : 0;
    lidos.push([dia, { total: { vendas, investimento: numero(m.estimated_commission.amount), pedidos }, itens }]);
  }
  return lidos;
}

async function lerAds(consultar: Consultar, aadvid: string, fim: string): Promise<[string, Bloco][]> {
  const dias = diasAte(fim);
  const metricas = {
    investimento: "cost",
    pedidos: "onsite_roi2_shopping_sku",
    vendas: "onsite_roi2_shopping_value",
    impressoes: "show_cnt",
    cliques: "click_cnt",
  };
  const corpo = {
    query_list: Object.values(metricas),
    start_time: dias[0],
    end_time: fim,
    campaign_shop_automation_type: 2,
    external_type_list: ["307", "304", "305"],
  };
  const { chart } = await consultar(`${ADS}stat/post_overview_stat`, corpo, { aadvid });
  return dias.map((dia) => {
    const i = chart.categories.indexOf(dia);
    const total: Numeros = Object.fromEntries(
      Object.entries(metricas).map(([nosso, deles]) => [
        nosso,
        numero(chart.series.find((s: any) => s.name === deles)?.data[i]),
      ])
    );
    return [dia, { total, itens: null }];
  });
}

async function lerTrafego(consultar: Consultar, dia: string): Promise<Numeros> {
  const { items } = await consultar(PAGINAS.trafego.consulta, {
    request: {
      time_descriptor: { start: dia, end: somarDias(dia, 1) }, // o fim não entra no período
      compare_time_descriptor: { start: somarDias(dia, -1), end: dia }, // sem ele o TikTok recusa
      filter: {},
      list_control: { pagination: { page: 0, size: 10 }, rules: [{ field: "gmv", direction: 2 }] },
    },
  });
  const { stats } = items.find((i: any) => i.meta.channel_type === ORIGEM_AFILIADO);
  return { impressoes: numero(stats.product_impression_pv), cliques: numero(stats.product_click_pv) };
}

export const lerTiktok: Leitor = async (job, page, s, avisos) => {
  await barrarCriacaoDeAds(page);
  let loja: string | null = null;

  const abrir = async ({ endereco, consulta }: { endereco: string; consulta: string }): Promise<Consultar> => {
    const deslogada = () => LOGIN.test(new URL(page.url()).pathname);
    const primeira = page.waitForRequest((r) => r.url().includes(consulta), { timeout: 80_000 }).catch(() => null);
    await page.goto(endereco, { waitUntil: "networkidle2", timeout: 60_000 }).catch(() => null);
    const pedido = deslogada() ? null : await primeira;
    s.marcar();
    if (deslogada()) throw new Parada("deslogada", "conta deslogada no perfil");
    if (!pedido) throw new Error("a página abriu e não consultou nada");

    const base = new URL(pedido.url());
    for (const nome of ASSINATURA) base.searchParams.delete(nome);
    const daPagina = base.searchParams.get("oec_seller_id");
    if (!daPagina) throw new Error("a página não disse de que loja é");
    // Duas lojas na mesma leitura: nenhum número serve.
    if (loja && loja !== daPagina) throw new Parada("erro", "o perfil trocou de loja no meio da leitura");
    loja = daPagina;

    return async (rota, corpo, busca = {}) => {
      const url = new URL(rota, base);
      url.search = String(new URLSearchParams([...base.searchParams, ...Object.entries(busca)]));
      const chamar = () =>
        s.avaliar(scriptDaConsulta(url.href, corpo), () => {
          if (deslogada()) throw new Parada("deslogada", "conta deslogada no perfil");
        });
      let r = await chamar();
      // Logo depois de abrir, a página ainda pode estar se redirecionando e derrubar a chamada.
      if (r.status === -1) {
        await _ritmo.sleep(3000);
        r = await chamar();
      }
      if (r.status === 401) throw new Parada("deslogada", "conta deslogada no perfil");
      if (r.status === 403 || r.status === 429) throw new Parada("bloqueada", `o TikTok recusou a consulta (HTTP ${r.status})`);
      if (r.status === -1) throw new Error(`sem resposta do TikTok (${r.erro})`);
      if (r.body?.code !== 0 || !r.body.data) throw new Error(`o TikTok recusou a consulta (HTTP ${r.status}, código ${r.body?.code})`);
      return r.body.data;
    };
  };

  let parada: Parada | null = null;
  /** Uma parte da leitura: se falhar, vira aviso e o resto segue. Se o login cair ou o TikTok recusar,
   *  nada mais é pedido, mas o que já foi lido vai. */
  const parte = async <T>(rotulo: string, ler: () => Promise<T>): Promise<T | null> => {
    if (parada) return null;
    try {
      return await secao(avisos, rotulo, () =>
        ler().catch((e) => {
          throw e instanceof TypeError ? new Error("o TikTok respondeu num formato que o robô não conhece") : e;
        })
      );
    } catch (e) {
      // `secao` só deixa passar Parada. "erro" é a loja trocada: aí nada do que foi lido serve.
      if ((e as Parada).status === "erro") throw e;
      parada = e as Parada;
      return null;
    }
  };

  /** De 7 em 7 dias, do mais novo para o mais antigo. */
  const porJanela = async (rotulo: string, ate: string, ler: (fim: string) => Promise<[string, Bloco][]>) => {
    const dias = new Map<string, Bloco>();
    for (let fim = ate; fim >= job.de; fim = somarDias(fim, -JANELA)) {
      const lidos = await parte(`${rotulo} até ${ddmm(fim)}`, () => ler(fim));
      for (const [dia, bloco] of lidos ?? []) dias.set(dia, bloco);
    }
    return dias;
  };

  const afiliados = await parte("afiliados", async () => {
    const consultar = await abrir(PAGINAS.afiliados);
    // Dia que o TikTok ainda não fechou responde zero: não é zero, é "não lido".
    const { available_time_range_list: prontos } = await consultar(`${AFILIADOS}available_date/get`, {
      module_types: [101, 102],
      locale: "pt-BR",
    });
    // O 101 anuncia um dia a mais que os outros; as consultas da própria página param no menor.
    const fim = numero(Math.min(...prontos.map((p: any) => p.end_time))); // não entra no período
    const ultimo = hojeBRT(new Date((fim - 1) * 1000));
    const ate = ultimo < job.ate ? ultimo : job.ate;
    // Só o último dia em aberto é o normal do TikTok: a leitura de amanhã traz.
    if (ate < somarDias(job.ate, -1)) avisos.push(`afiliados: o TikTok só fechou até ${ddmm(ate)}`);
    return porJanela("afiliados", ate, (fim) => lerAfiliados(consultar, fim, job.por_item, avisos));
  });

  let semAds = false;
  const ads = await parte("Ads", async () => {
    const consultar = await abrir(PAGINAS.ads);
    const conta = await consultar(PAGINAS.ads.consulta);
    // Só o "não" do TikTok quer dizer loja sem conta de Ads; qualquer outra resposta é falha.
    semAds = conta.finish_set_up === false;
    if (semAds) return null;
    if (conta.finish_set_up !== true) throw new Error("o TikTok não disse se a loja tem conta de Ads");
    return porJanela("Ads", job.ate, (fim) => lerAds(consultar, String(conta.primary_adv_id), fim));
  });

  const trafego = await parte("impressões e cliques", () => abrir(PAGINAS.trafego));
  const fim = () => {
    if (parada) throw parada;
  };
  if (!afiliados?.size && !ads?.size && !trafego) return { semAds, fim };

  return {
    semAds,
    loja: loja!,
    fim,
    lerDia: async (dia) => {
      const venda = afiliados?.get(dia);
      const visitas =
        trafego && (await parte(`impressões e cliques ${ddmm(dia)}`, () => lerTrafego(trafego, dia)));
      return {
        afiliados:
          venda || visitas ? { total: { ...venda?.total, ...visitas }, itens: venda ? venda.itens : [] } : null,
        ads: ads?.get(dia) ?? null,
      };
    },
  };
};
