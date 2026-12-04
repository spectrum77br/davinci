/**
 * O Ads da Amazon (M-436) com um console falso. A consulta roda de verdade, com um `fetch` falso, então
 * o teste vê o pedido que sairia da página. Nada sai deste Mac.
 */
import { test, after } from "node:test";
import assert from "node:assert/strict";
import { _ritmo } from "../src/conferencia";
import { lerNaPagina, type JobLeitura } from "../src/leitura";
import { lerAmazon } from "../src/leitura_amazon";

_ritmo.sleep = async () => undefined;
const fetchDeVerdade = globalThis.fetch;
after(() => void (globalThis.fetch = fetchDeVerdade));

const CONSOLE = "https://advertising.amazon.com.br/campaign-manager/all-campaigns?entityId=SEGREDO";
const JOB: JobLeitura = {
  coleta_id: "a1",
  plataforma: "amazon",
  conta: "Kia",
  adspower_user_id: "k1teste",
  de: "2026-11-28",
  ate: "2026-11-28",
  por_item: true,
};

type Anuncio = [sku: string | null, spend: number, sales: number, impressions?: number, clicks?: number, orders?: number];
const linha = ([sku, spend, sales, impressions = 0, clicks = 0, orders = 0]: Anuncio, i: number) => ({
  "ad.id": `ad${i}`,
  "advertisedProduct.sku": sku,
  spend,
  sales,
  impressions,
  clicks,
  orders,
});

/** O relatório de um dia: os anúncios de 50 em 50 e o total de todos, mais `marca` (sem anúncio). */
function relatorio(anuncios: Anuncio[], corpo: any, marca = 0) {
  const linhas = anuncios.map(linha);
  const de = Number(corpo.reportConfig.tokenPagination.nextPageToken ?? 0);
  const soma = (c: "spend" | "sales" | "impressions" | "clicks" | "orders") => [linhas.reduce((t, l) => t + l[c], 0)];
  return {
    numberOfRecords: linhas.length,
    data: linhas.slice(de, de + 50),
    timeUnitsData: {
      SUMMARY: {
        spend: [soma("spend")[0] + marca],
        sales: soma("sales"),
        impressions: soma("impressions"),
        clicks: soma("clicks"),
        orders: soma("orders"),
      },
    },
    tokenPagination: de + 50 < linhas.length ? { nextPageToken: String(de + 50), size: 50 } : null,
  };
}

/** Lê com o console falso; `responder` recebe o corpo de cada consulta. */
async function ler(
  responder: (corpo: any, n: number) => { status?: number; report?: unknown } | Error,
  { job = {}, url = CONSOLE, consulta = true }: { job?: Partial<JobLeitura>; url?: string; consulta?: boolean } = {}
) {
  const pedidos: { headers: Record<string, string>; corpo: any }[] = [];
  globalThis.fetch = (async (endereco: string, init: any) => {
    assert.equal(endereco, "https://advertising.amazon.com.br/a9g-api-gateway/campaign-manager/retrieveReport");
    const corpo = JSON.parse(init.body);
    pedidos.push({ headers: init.headers, corpo });
    const r = responder(corpo, pedidos.length);
    if (r instanceof Error) throw r;
    return { status: r.status ?? 200, json: async () => ({ report: r.report }) };
  }) as any;
  const pagina = {
    url: () => url,
    goto: async () => null,
    evaluate: (script: string) => (0, eval)(script),
    waitForRequest: async () => {
      if (!consulta) throw new Error("Timeout");
      return {
        headers: () => ({
          "amazon-ads-account-id": "SEGREDO",
          "content-type": "application/json",
          cookie: "SEGREDO",
          "sec-ch-ua": "x",
          "user-agent": "x",
          "x-amzn-trace-id": "x",
        }),
        postData: () => JSON.stringify({ accessRequestedAccounts: [{ accountId: "SEGREDO" }] }),
      };
    },
  };
  const r = await lerNaPagina(lerAmazon, { ...JOB, ...job }, pagina as any);
  assert.ok(!JSON.stringify(r).includes("SEGREDO"), "cabeçalho, conta ou endereço da página no resultado");
  return { ...r, dia: r.dados!.dias[0]?.ads, pedidos };
}

test("conta de dois centros: o total do dia e os anúncios com movimento, pelo SKU", async () => {
  const r = await ler((corpo) => ({
    report: relatorio([["dg017.pi", 61.11, 1783, 5910, 162, 1], ["uaf002m1.110", 42.61, 855, 100, 5, 1], ["dg001", 0, 0]], corpo),
  }));
  assert.deepEqual([r.status, r.erro], ["ok", null]);
  assert.deepEqual(r.dia, {
    total: { vendas: 2638, impressoes: 6010, cliques: 167, pedidos: 2, investimento: 103.72 },
    itens: [
      { chave: "dg017.pi", vendas: 1783, impressoes: 5910, cliques: 162, pedidos: 1, investimento: 61.11 },
      { chave: "uaf002m1.110", vendas: 855, impressoes: 100, cliques: 5, pedidos: 1, investimento: 42.61 },
    ],
  });
});

test("um dia por consulta, com os cabeçalhos da página menos os do navegador", async () => {
  const r = await ler((corpo) => ({ report: relatorio([["dg017.pi", 1, 0]], corpo) }), { job: { de: "2026-11-27" } });
  const { headers, corpo } = r.pedidos[0];
  assert.deepEqual(headers, { "amazon-ads-account-id": "SEGREDO", "content-type": "application/json" });
  assert.deepEqual(corpo.accessRequestedAccounts, [{ accountId: "SEGREDO" }]);
  assert.deepEqual(
    r.pedidos.map((p) => [p.corpo.reportConfig.startDate, p.corpo.reportConfig.endDate]),
    [["2026-11-28", "2026-11-28"], ["2026-11-27", "2026-11-27"]]
  );
  // Todas as campanhas: só o tipo filtra, sem estado.
  assert.deepEqual(corpo.reportConfig.filter.and.map((f: any) => f.field), ["programType"]);
});

test("68 anúncios: lê a segunda página, onde está a arquivada com gasto", async () => {
  const anuncios: Anuncio[] = Array.from({ length: 68 }, (_, i) => [`dg${i}`, i === 60 ? 78.38 : 0, 0]);
  const r = await ler((corpo) => ({ report: relatorio(anuncios, corpo) }));
  assert.equal(r.status, "ok");
  assert.deepEqual(r.pedidos.map((p) => p.corpo.reportConfig.tokenPagination), [{ size: 50 }, { size: 50, nextPageToken: "50" }]);
  assert.deepEqual(r.dia!.itens!.map((i) => [i.chave, i.investimento]), [["dg60", 78.38]]);
});

test("segunda página que não vem, ou vem repetida: o dia fica sem leitura", async () => {
  const anuncios: Anuncio[] = Array.from({ length: 68 }, (_, i) => [`dg${i}`, 1, 0]);
  const repetida = await ler((corpo) => {
    delete corpo.reportConfig.tokenPagination.nextPageToken;
    return { report: relatorio(anuncios, corpo) };
  });
  assert.deepEqual([repetida.status, repetida.erro], ["erro", "28/11: vieram 50 de 68 anúncios"]);
  const semToken = await ler((corpo) => ({ report: { ...relatorio(anuncios, corpo), tokenPagination: null } }));
  assert.deepEqual([semToken.status, semToken.erro], ["erro", "28/11: vieram 50 de 68 anúncios"]);
});

test("anúncios que somam mais que o total do dia: o dia fica sem leitura", async () => {
  const r = await ler((corpo) => ({ report: relatorio([["dg1", 60, 0], ["dg2", 40, 0]], corpo, -30) }));
  assert.equal(r.erro, "28/11: investimento: os anúncios somam 100.00 e o total do dia é 70.00");
  assert.equal(r.dia, undefined);
});

test("anúncio sem SKU e gasto sem anúncio (Brands) ficam no total", async () => {
  const r = await ler((corpo) => ({ report: relatorio([["dg1", 10, 0], [null, 5, 0]], corpo, 7) }));
  assert.equal(r.dia!.total.investimento, 22);
  assert.deepEqual(r.dia!.itens!.map((i) => [i.chave, i.investimento]), [["dg1", 10], [null, 5]]);
});

test("conta de um centro: só o total, numa consulta", async () => {
  const anuncios: Anuncio[] = Array.from({ length: 68 }, () => ["hm11pro", 1, 0]);
  const r = await ler((corpo) => ({ report: relatorio(anuncios, corpo) }), { job: { por_item: false } });
  assert.deepEqual([r.status, r.pedidos.length], ["ok", 1]);
  assert.deepEqual([r.dia!.total.investimento, r.dia!.itens], [68, null]);
});

test("dia sem movimento é zero, não traço", async () => {
  const r = await ler((corpo) => ({ report: relatorio([["dg1", 0, 0]], corpo) }));
  assert.deepEqual([r.status, r.dia], [
    "ok",
    { total: { vendas: 0, impressoes: 0, cliques: 0, pedidos: 0, investimento: 0 }, itens: [] },
  ]);
});

test("dia em que a conta não tinha anúncio (a Kia em agosto): o total vem vazio e é zero", async () => {
  for (const SUMMARY of [{}, { spend: [], sales: [] }]) {
    const r = await ler(() => ({ report: { numberOfRecords: 0, data: [], timeUnitsData: { SUMMARY } } }), {
      job: { de: "2026-11-20" },
    });
    assert.deepEqual([r.status, r.dados!.dias.length], ["ok", 9]);
    assert.deepEqual(r.dia, { total: { vendas: 0, impressoes: 0, cliques: 0, pedidos: 0, investimento: 0 }, itens: [] });
  }
});

test("só o gasto lido (Poofy): o resto vai null e a leitura é parcial", async () => {
  const r = await ler(() => ({ report: { numberOfRecords: 0, data: [], timeUnitsData: { SUMMARY: { spend: [29.16] } } } }), {
    job: { por_item: false },
  });
  assert.deepEqual([r.status, r.erro], ["parcial", "28/11: o console não trouxe vendas, impressoes, cliques, pedidos"]);
  assert.deepEqual(r.dia!.total, { vendas: null, impressoes: null, cliques: null, pedidos: null, investimento: 29.16 });
});

test("resposta sem o total do dia: não lido, nunca zero", async () => {
  const r = await ler(() => ({ report: { numberOfRecords: 0, data: [] } }));
  assert.deepEqual([r.status, r.erro, r.dados!.dias], ["erro", "28/11: o console não trouxe o total do dia", []]);
});

test("onde a conta caiu: deslogada com motivo, bloqueada, ou sem Ads", async () => {
  const casos: [string, string, string | null][] = [
    ["https://www.amazon.com.br/ap/signin/123-SEGREDO?x=SEGREDO", "deslogada", "conta deslogada no perfil"],
    ["https://advertising.amazon.com.br/choose-account/SEGREDO", "deslogada", "o console não abriu a conta e caiu em advertising.amazon.com.br/choose-account"],
    ["https://www.amazon.com.br/errors/validateCaptcha?x=SEGREDO", "bloqueada", "a Amazon pediu verificação"],
    [CONSOLE, "erro", "o console abriu e não mostrou as campanhas"],
    ["chrome-error://chromewebdata/", "erro", "o console de anúncios não abriu"],
    ["https://advertising.amazon.com.br/register", "ok", null],
  ];
  for (const [url, status, erro] of casos) {
    const r = await ler(() => new Error("não era para consultar"), { url, consulta: false });
    assert.deepEqual([r.status, r.erro, r.dados!.sem_ads, r.pedidos.length], [status, erro, status === "ok", 0], url);
  }
});

test("a sessão cai no meio: para com o motivo e leva os dias já lidos", async () => {
  for (const [http, status, erro] of [
    [401, "deslogada", "a Amazon pediu login no meio da leitura"],
    [0, "deslogada", "a Amazon pediu login no meio da leitura"],
    [429, "bloqueada", "a Amazon recusou a consulta (HTTP 429)"],
  ] as const) {
    const r = await ler((corpo, n) => (n === 2 ? { status: http } : { report: relatorio([["dg1", 1, 0]], corpo) }), {
      job: { de: "2026-11-25" },
    });
    assert.deepEqual([r.status, r.erro, r.dados!.dias.length, r.pedidos.length], [status, erro, 1, 2]);
  }
});

test("chamada que cai uma vez é repetida; a mensagem do erro não sai da página", async () => {
  const uma = await ler((corpo, n) => (n === 1 ? new TypeError("SEGREDO") : { report: relatorio([["dg1", 1, 0]], corpo) }));
  assert.deepEqual([uma.status, uma.pedidos.length], ["ok", 2]);
  const sempre = await ler(() => new TypeError("SEGREDO"));
  assert.deepEqual([sempre.status, sempre.erro], ["erro", "28/11: sem resposta do console (TypeError)"]);
});
