/**
 * O TikTok (M-435) com um painel falso, que responde com os números que a Mini tinha em 04/12/2026
 * (tiktok_mini.json; de vendas do Ads só se guardou o total de 08–14/11, posto no último dia). A
 * consulta roda de verdade, com um `fetch` falso. Nada sai deste Mac.
 */
import { test, after } from "node:test";
import assert from "node:assert/strict";
import { _ritmo } from "../src/conferencia";
import { epochInicioDia, somarDias } from "../src/conferencia_util";
import { lerNaPagina, type JobLeitura } from "../src/leitura";
import { lerTiktok } from "../src/leitura_tiktok";
import mini from "./tiktok_mini.json";

_ritmo.sleep = async () => undefined;
const fetchDeVerdade = globalThis.fetch;
after(() => void (globalThis.fetch = fetchDeVerdade));

const JOB: JobLeitura = {
  coleta_id: "t1",
  plataforma: "tiktok",
  conta: "Mini",
  adspower_user_id: "k1teste",
  de: "2026-11-22",
  ate: "2026-11-28",
  por_item: true,
};

const dinheiro = (amount: string) => ({ amount });
/** Os dias [início, fim) em segundos; dia fora da amostra vem zerado, como no TikTok. */
function porDia(p: any, metricas: (real: any) => object) {
  const lista = [];
  for (let t = p.time_descriptor.start_time; t < p.time_descriptor.end_time; t += 86_400) {
    const real = mini.core_performance.find((d) => d.time_descriptor.start_time === t)?.metrics;
    lista.push({ time_descriptor: { start_time: t }, metrics: metricas(real) });
  }
  return lista;
}

/** Até onde o TikTok diz que fechou: o módulo 101 vem sempre com um dia a mais. */
const fechadoAte = (dia: string) => ({
  available_time_range_list: [
    { module_type: 101, end_time: epochInicioDia(somarDias(dia, 2)) },
    { module_type: 102, end_time: epochInicioDia(somarDias(dia, 1)) },
  ],
});

/** O que o TikTok responde a cada consulta. `categorias`: a fatia da venda do dia de cada uma. */
function responder(rota: string, corpo: any, categorias: Record<string, number>): any {
  const p = corpo?.params?.[0];
  if (rota.endsWith("/available_date/get")) return fechadoAte("2026-12-02");
  if (rota.endsWith("/core_performance/get")) {
    const zero = { affiliate_gmv: dinheiro("0"), estimated_commission: dinheiro("0"), average_order_value: dinheiro("0") };
    return { segments: [{ time_split_metrics_list: porDia(p, (real) => real ?? zero) }] };
  }
  if (rota.endsWith("/decomposition/get")) {
    const lista = Object.entries(categorias).map(([product_category_id, fatia]) => ({
      product_category_id,
      time_split_metrics_list: porDia(p, (real) => ({
        affiliate_gmv: dinheiro((Number(real?.affiliate_gmv.amount ?? 0) * fatia).toFixed(2)),
      })),
    }));
    return { segments: [{ dimension_split_metrics_list: lista }] };
  }
  if (rota.endsWith("/traffic/shop/total/list")) {
    const { start, end } = corpo.request.time_descriptor;
    assert.deepEqual([end, corpo.request.compare_time_descriptor], [somarDias(start, 1), { start: somarDias(start, -1), end: start }]);
    const zero = [{ meta: { channel_type: 3 }, stats: { product_impression_pv: "0", product_click_pv: "0" } }];
    return { items: (mini.trafego as any)[start] ?? zero };
  }
  if (rota.endsWith("/get_onboard_info")) return { finish_set_up: true, primary_adv_id: "777" };
  if (rota.endsWith("/post_overview_stat")) {
    const categories: string[] = [];
    for (let d = corpo.start_time; d <= corpo.end_time; d = somarDias(d, 1)) categories.push(d);
    const series = corpo.query_list.map((name: string) => ({
      name,
      data: categories.map((d) => mini.ads.series.find((s) => s.name === name)!.data[mini.ads.categories.indexOf(d)] ?? "0"),
    }));
    return { chart: { categories, series } };
  }
  throw new Error(`consulta que não devia sair: ${rota}`);
}

interface Opcoes {
  job?: Partial<JobLeitura>;
  categorias?: Record<string, number>;
  /** Troca a resposta de uma consulta: {data}, {code}, {status} ou um erro de rede. */
  trocar?: (rota: string, corpo: any, n: number) => { data?: any; code?: number; status?: number } | Error | undefined;
  /** Onde a página cai depois de aberta. */
  cair?: (endereco: string) => string;
  loja?: (endereco: string) => string;
}

async function ler({ job = {}, categorias = { "601739": 1, "600942": 0 }, trocar, cair = (e) => e, loja = () => "4242" }: Opcoes = {}) {
  const passos: string[] = [];
  const pedidos: { url: URL; metodo: string; corpo: any }[] = [];
  let ouvinte: (r: any) => void = () => undefined;
  let aberta = "about:blank";
  let espera: { servir: (r: any) => boolean; resolver: (r: any) => void; desistir: (e: Error) => void };

  globalThis.fetch = (async (endereco: string, init: any) => {
    const url = new URL(endereco);
    const corpo = init.body && JSON.parse(init.body);
    pedidos.push({ url, metodo: init.method, corpo });
    const r = trocar?.(url.pathname, corpo, pedidos.length);
    if (r instanceof Error) throw r;
    const data = r ? r.data : responder(url.pathname, corpo, categorias);
    return { status: r?.status ?? 200, json: async () => ({ code: r?.code ?? 0, data }) };
  }) as any;

  /** Um pedido da página passando pela barreira: "passou" ou "barrado". */
  const pedir = (url: string, quadro = aberta, navegacao = false) => {
    let fim = "sem resposta";
    const marca = (como: string) => async () => void (fim = como);
    ouvinte({ url: () => url, frame: () => ({ url: () => quadro }), isNavigationRequest: () => navegacao, abort: marca("barrado"), continue: marca("passou") });
    return fim;
  };
  const pagina = {
    url: () => aberta,
    setBypassServiceWorker: async () => void passos.push("sem service worker"),
    setRequestInterception: async () => void passos.push("barreira"),
    on: (_: string, f: typeof ouvinte) => void (ouvinte = f),
    evaluate: (script: string) => (0, eval)(script),
    waitForRequest: (servir: any) => new Promise((resolver, desistir) => (espera = { servir, resolver, desistir })),
    goto: async (endereco: string) => {
      passos.push(new URL(endereco).pathname);
      aberta = cair(endereco);
      const consultas = [
        "https://affiliate.tiktok.com/api/v1/oec/affiliate/compass/transaction/core_performance/get",
        "https://seller-br.tiktok.com/oec_ads/shopping/v1/oec/get_onboard_info",
        "https://seller-br.tiktok.com/api/v1/insights/seller/ttp/product/traffic/shop/total/list",
      ];
      for (const c of aberta === endereco ? consultas : []) {
        const r = { url: () => `${c}?language=pt-BR&oec_seller_id=${loja(endereco)}&msToken=SEGREDO&X-Bogus=SEGREDO&X-Gnarly=SEGREDO` };
        if (espera.servir(r)) return espera.resolver(r);
      }
      espera.desistir(new Error("Timeout"));
    },
  };
  const r = await lerNaPagina(lerTiktok, { ...JOB, ...job }, pagina as any);
  assert.ok(!JSON.stringify(r).includes("SEGREDO"), "token da página no resultado");
  assert.ok(!pedidos.some((p) => p.url.href.includes("SEGREDO")), "assinatura da página repetida");
  return { ...r, dias: r.dados!.dias, passos, pedidos, pedir };
}

const soma = (dias: any[], canal: string, metrica: string) =>
  Math.round(dias.reduce((t, d) => t + d[canal].total[metrica], 0) * 100) / 100;

test("Mini, 22–28/11: os dias somam a semana do painel", async () => {
  const r = await ler();
  assert.deepEqual([r.status, r.erro, r.dados!.sem_ads, r.dados!.loja, r.dias.length], ["ok", null, false, "4242", 7]);
  assert.deepEqual(
    ["vendas", "investimento", "impressoes", "cliques"].map((m) => soma(r.dias, "afiliados", m)),
    [48945.56, 1829.67, 338815, 38110]
  );
  assert.deepEqual(r.dias[0], {
    dia: "2026-11-28",
    afiliados: {
      total: { vendas: 8529.49, investimento: 336.64, pedidos: 8, impressoes: 61187, cliques: 6790 },
      itens: [{ chave: "601739", vendas: 8529.49 }],
    },
    ads: { total: { investimento: 0, pedidos: 0, vendas: 0, impressoes: 0, cliques: 0 }, itens: null },
  });
});

test("Ads da Mini, 08–14/11: 108,03 de gasto e 17.083,34 de venda", async () => {
  const r = await ler({ job: { de: "2026-11-08", ate: "2026-11-14" } });
  assert.deepEqual(
    ["investimento", "vendas", "pedidos", "impressoes", "cliques"].map((m) => soma(r.dias, "ads", m)),
    [108.03, 17083.34, 11, 9536, 548]
  );
  const { url, corpo } = r.pedidos.find((p) => p.url.pathname.endsWith("post_overview_stat"))!;
  assert.deepEqual([url.searchParams.get("aadvid"), corpo.start_time, corpo.end_time], ["777", "2026-11-08", "2026-11-14"]);
  // Nunca o dollar_cost da loja.
  assert.deepEqual(corpo.query_list, ["cost", "onsite_roi2_shopping_sku", "onsite_roi2_shopping_value", "show_cnt", "click_cnt"]);
});

test("dia sem venda é zero, não traço", async () => {
  const r = await ler({ job: { de: "2026-11-14", ate: "2026-11-14" } });
  assert.deepEqual([r.status, r.dias[0].afiliados], [
    "ok",
    { total: { vendas: 0, investimento: 0, pedidos: 0, impressoes: 0, cliques: 0 }, itens: [] },
  ]);
});

test("VR antes da primeira venda de afiliado: a semana vem sem categorias e é zero", async () => {
  const trocar = (rota: string) => (rota.endsWith("/decomposition/get") ? { data: { segments: [{ dimension_type: 3 }] } } : undefined);
  const r = await ler({ job: { de: "2026-08-02", ate: "2026-08-08" }, trocar });
  assert.deepEqual([r.status, r.erro], ["ok", null]);
  assert.deepEqual(r.dados!.dias.map((d) => [d.afiliados!.total.vendas, d.afiliados!.itens]), Array(7).fill([0, []]));
  // Com venda no dia, faltar a lista é leitura errada.
  assert.equal((await ler({ trocar })).status, "parcial");
});

test("31 dias: as semanas cobrem o período sem repetir, e só voltam os dias pedidos", async () => {
  const r = await ler({ job: { de: "2026-11-02", ate: "2026-12-02" } });
  assert.deepEqual([r.status, r.dias.length, r.dias[0].dia, r.dias[30].dia], ["ok", 31, "2026-12-02", "2026-11-02"]);
  const janelas = r.pedidos.filter((p) => p.url.pathname.endsWith("core_performance/get")).map((p) => p.corpo.params[0].time_descriptor);
  assert.deepEqual(janelas.map((t) => (t.end_time - t.start_time) / 86_400), [7, 7, 7, 7, 7]);
  assert.equal(soma(r.dias, "afiliados", "vendas"), 48945.56);
});

test("conta só de Mala: sem pedir as categorias", async () => {
  const r = await ler({ job: { por_item: false } });
  assert.deepEqual([r.status, r.dias[0].afiliados!.itens], ["ok", null]);
  assert.ok(!r.pedidos.some((p) => p.url.pathname.includes("decomposition")));
});

test("categoria que o robô não conhece vai junto: o DaVinci põe em outros", async () => {
  const r = await ler({ categorias: { "601739": 0.5, "999": 0.25 }, job: { de: "2026-11-27", ate: "2026-11-28" } });
  assert.deepEqual([r.status, r.dias[1].afiliados!.itens], [
    "ok",
    [
      { chave: "999", vendas: 4291.67 },
      { chave: "601739", vendas: 8583.33 },
    ],
  ]);
});

test("categorias que não explicam a venda do dia: sem venda, nunca número errado", async () => {
  for (const categorias of [{ "601739": 0 }, { "601739": 1, "600942": 0.2 }] as Record<string, number>[]) {
    const r = await ler({ categorias, job: { de: "2026-11-28" } });
    assert.equal(r.status, "parcial");
    assert.match(r.erro!, /^afiliados 22\/11: as categorias somam [\d.]+ e o dia, 6334\.54/);
    assert.deepEqual(r.dias[0].afiliados, { total: { impressoes: 61187, cliques: 6790 }, itens: [] });
  }
});

test("ontem ainda não fechou no TikTok: fica sem leitura, não zero, e não é falha", async () => {
  // Os valores reais de 04/12/2026 às 13:50: o 101 ia até 03/12 e os outros, até 02/12.
  assert.deepEqual(fechadoAte("2026-12-02").available_time_range_list.map((p) => p.end_time), [1796353200, 1796266800]);
  const r = await ler({ job: { de: "2026-12-01", ate: "2026-12-03" } });
  assert.deepEqual([r.status, r.erro], ["ok", null]);
  assert.deepEqual(r.dias.map((d) => d.afiliados!.total.vendas), [undefined, 0, 0]);
  assert.deepEqual(r.dias[0].afiliados, { total: { impressoes: 0, cliques: 0 }, itens: [] });
});

test("TikTok atrasado mais que isso: os dias em aberto ficam sem leitura, com o motivo", async () => {
  const r = await ler({ trocar: (rota) => (rota.endsWith("available_date/get") ? { data: fechadoAte("2026-11-26") } : undefined) });
  assert.deepEqual([r.status, r.erro], ["parcial", "afiliados: o TikTok só fechou até 26/11"]);
  assert.deepEqual(r.dias.map((d) => d.afiliados!.total.vendas), [undefined, undefined, 2160.3, 6391.23, 6751.76, 1611.57, 6334.54]);

  const semData = await ler({ trocar: (rota) => (rota.endsWith("available_date/get") ? { data: { available_time_range_list: [] } } : undefined) });
  assert.equal(semData.erro, "afiliados: o TikTok respondeu sem um dos números");
});

test("Jlas e Poofy, sem conta de Ads: não é erro, e nada de Ads é aberto nem pedido", async () => {
  const r = await ler({ trocar: (rota) => (rota.endsWith("get_onboard_info") ? { data: { finish_set_up: false } } : undefined) });
  assert.deepEqual([r.status, r.erro, r.dados!.sem_ads, r.dias.length], ["ok", null, true, 7]);
  assert.ok(r.dias.every((d) => d.ads === null && d.afiliados));
  assert.deepEqual(r.pedidos.filter((p) => p.url.pathname.includes("oec_ads")).map((p) => p.url.pathname), ["/oec_ads/shopping/v1/oec/get_onboard_info"]);
  assert.ok(!r.passos.some((p) => /ads-creation|onboarding/.test(p)));
});

test("sem o sim nem o não do TikTok sobre o Ads: é falha, nunca conta sem Ads", async () => {
  const r = await ler({ trocar: (rota) => (rota.endsWith("get_onboard_info") ? { data: {} } : undefined) });
  assert.deepEqual([r.status, r.erro, r.dados!.sem_ads], ["parcial", "Ads: o TikTok não disse se a loja tem conta de Ads", false]);
  assert.ok(!r.pedidos.some((p) => p.url.pathname.includes("post_overview_stat")));
});

test("/ads-creation é barrada antes de abrir qualquer página, também por dentro do painel", async () => {
  const r = await ler();
  assert.deepEqual(r.passos, [
    "sem service worker",
    "barreira",
    "/insights/transaction-analysis",
    "/affiliate/platform/homepage",
    "/compass/product-traffic-analysis",
  ]);
  const criar = "https://seller-br.tiktok.com/ads-creation/onboarding";
  assert.equal(r.pedir(criar, undefined, true), "barrado");
  assert.equal(r.pedir("https://seller-br.tiktok.com/oec_ads/create", criar), "barrado");
  assert.equal(r.pedir("https://seller-br.tiktok.com/oec_ads/shopping"), "passou");
  assert.equal(r.pedir("https://seller-br.tiktok.com/homepage", criar, true), "passou"); // sair de lá pode
});

test("VR e Inova, deslogadas: erro com o motivo, nenhuma consulta e nada digitado", async () => {
  const r = await ler({ cair: () => "https://seller-br.tiktok.com/account/login?redirect_url=SEGREDO" });
  assert.deepEqual([r.status, r.erro, r.dias, r.pedidos.length], ["deslogada", "conta deslogada no perfil", [], 0]);
});

test("o login cai ou o TikTok recusa no meio: nada mais é pedido e o que já foi lido vai", async () => {
  for (const [http, status, erro] of [
    [401, "deslogada", "conta deslogada no perfil"],
    [429, "bloqueada", "o TikTok recusou a consulta (HTTP 429)"],
  ] as const) {
    let lidos = 0;
    const r = await ler({ trocar: (rota) => (rota.endsWith("total/list") && ++lidos === 3 ? { status: http } : undefined) });
    assert.deepEqual([r.status, r.erro, r.dias.length, lidos], [status, erro, 7, 3]);
    assert.deepEqual(r.dias.map((d) => d.afiliados!.total.impressoes !== undefined), [true, true, false, false, false, false, false]);
    assert.equal(soma(r.dias, "afiliados", "vendas"), 48945.56);
  }
});

test("só o Ads ou o tráfego recusado: os afiliados não se perdem", async () => {
  const casos: [string, Opcoes, string][] = [
    ["post_overview_stat", { trocar: (rota) => (rota.endsWith("post_overview_stat") ? { status: 403 } : undefined) }, "bloqueada"],
    ["get_onboard_info", { trocar: (rota) => (rota.endsWith("get_onboard_info") ? { status: 401 } : undefined) }, "deslogada"],
    ["tráfego", { cair: (e) => (e.includes("product-traffic") ? "https://seller-br.tiktok.com/account/login" : e) }, "deslogada"],
  ];
  for (const [onde, opcoes, status] of casos) {
    const r = await ler(opcoes);
    assert.deepEqual([r.status, r.dias.length, r.dados!.sem_ads, r.dados!.loja], [status, 7, false, "4242"], onde);
    assert.deepEqual([soma(r.dias, "afiliados", "vendas"), soma(r.dias, "afiliados", "investimento")], [48945.56, 1829.67], onde);
    assert.ok(!r.pedidos.some((p) => p.url.pathname.endsWith("total/list")), onde);
  }
});

test("recusado já na primeira consulta: nenhum dia", async () => {
  for (const http of [401, 403]) {
    const r = await ler({ trocar: () => ({ status: http }) });
    assert.deepEqual([r.status, r.dias, r.pedidos.length], [http === 401 ? "deslogada" : "bloqueada", [], 1]);
  }
});

test("a página de outra loja no meio da leitura: nenhum número vai", async () => {
  const r = await ler({ loja: (endereco) => (endereco.includes("product-traffic") ? "9999" : "4242") });
  assert.deepEqual([r.status, r.erro, r.dias], ["erro", "o perfil trocou de loja no meio da leitura", []]);
});

test("uma parte falha e o resto vai", async () => {
  const semTrafego = await ler({ trocar: (rota) => (rota.endsWith("total/list") ? { code: 98001004 } : undefined), job: { de: "2026-11-28" } });
  assert.deepEqual([semTrafego.status, semTrafego.erro], ["parcial", "impressões e cliques 28/11: o TikTok recusou a consulta (HTTP 200, código 98001004)"]);
  assert.deepEqual(semTrafego.dias[0].afiliados!.total, { vendas: 8529.49, investimento: 336.64, pedidos: 8 });

  const semAfiliados = await ler({ trocar: (rota) => (rota.endsWith("core_performance/get") ? { data: { outra: 1 } } : undefined), job: { de: "2026-11-28" } });
  assert.equal(semAfiliados.erro, "afiliados até 28/11: o TikTok respondeu num formato que o robô não conhece");
  assert.deepEqual(semAfiliados.dias[0].afiliados, { total: { impressoes: 61187, cliques: 6790 }, itens: [] });
});

test("nenhuma das páginas abriu: erro, sem dia nenhum", async () => {
  const r = await ler({ cair: (endereco) => `${endereco}&outra=1` });
  assert.deepEqual([r.status, r.dias], ["erro", []]);
  assert.match(r.erro!, /^afiliados: a página abriu e não consultou nada; Ads: /);
});

test("chamada que cai uma vez é repetida; a mensagem do erro não sai da página", async () => {
  const uma = await ler({ trocar: (_, __, n) => (n === 1 ? new TypeError("SEGREDO") : undefined) });
  assert.equal(uma.status, "ok");
  const sempre = await ler({ trocar: (rota) => (rota.endsWith("total/list") ? new TypeError("SEGREDO") : undefined), job: { de: "2026-11-28" } });
  assert.equal(sempre.erro, "impressões e cliques 28/11: sem resposta do TikTok (TypeError)");
});
