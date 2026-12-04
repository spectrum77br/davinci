/**
 * Afiliados do Mercado Livre (M-437) com uma página falsa e respostas reais da Central de afiliados,
 * guardadas em 04/12/2026 (test/afiliados_ml; sem dado de comprador). A 2ª página da Marquezini não
 * foi guardada: aqui ela é inventada, com o que falta para os R$ 4.905,80 do resumo.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { _ritmo } from "../src/conferencia";
import { LEITORES, lerNaPagina, type JobLeitura } from "../src/leitura";

_ritmo.sleep = async () => undefined;

const amostra = (nome: string) =>
  fs.readFileSync(path.join(__dirname, "afiliados_ml", `${nome}.json`), "utf8");

/** O que o endereço mostra: o texto da página (null = a página navegou no meio), e onde parou.
 *  `falha` = a abertura deu erro; sem `url`, a aba fica na página em que estava. */
type Tela = { texto: string | null; status?: number; url?: string; falha?: string };

/** Lê de `de` até 03/12 com uma página que mostra `tela(dia, página)`. */
async function ler(tela: (dia: string, pagina: number) => Tela, job: Partial<JobLeitura> = {}) {
  const pedidos: string[] = [];
  let atual: Tela & { url: string } = { texto: "", url: "about:blank" };
  const page = {
    setCacheEnabled: async () => undefined,
    goto: async (endereco: string) => {
      const url = new URL(endereco);
      const q = Object.fromEntries(url.searchParams);
      assert.equal(url.pathname, "/meliconnect/api/seller-affiliates/dashboard/products");
      assert.deepEqual([q.sales_type, q.campaign_sales, q.date_to], ["net_sales", "false", q.date_from]);
      pedidos.push(`${q.date_from.slice(5)} p${q.page}`);
      const nova = tela(q.date_from, Number(q.page));
      if (!nova.falha || nova.url) atual = { url: endereco, ...nova };
      if (nova.falha) throw new Error(nova.falha);
      return { status: () => atual.status ?? 200 };
    },
    url: () => atual.url,
    evaluate: async (script: string) => {
      if (atual.texto === null) throw new Error("Execution context was destroyed");
      return vm.runInNewContext(script, { document: { body: { innerText: atual.texto } } });
    },
  };
  const r = await lerNaPagina(
    LEITORES.ml!,
    {
      coleta_id: "l1",
      plataforma: "ml",
      conta: "Teste",
      adspower_user_id: "k1teste",
      de: "2026-12-03",
      ate: "2026-12-03",
      por_item: true,
      ...job,
    },
    page as any
  );
  return { ...r, pedidos, dias: r.dados!.dias };
}

test("Atlas e Fiore: o resumo do dia e os produtos, com o número do anúncio", async () => {
  const r = await ler((dia) => ({ texto: amostra(dia === "2026-12-03" ? "atlas_2026-12-01" : "fiore_2026-11-22_a_28") }), {
    de: "2026-12-02",
  });
  assert.deepEqual([r.status, r.erro], ["ok", null]);
  assert.deepEqual(r.pedidos, ["12-03 p0", "12-02 p0"]);
  const [atlas, fiore] = r.dias.map((d) => d.afiliados!);
  assert.deepEqual(atlas.total, { vendas: 2660, pedidos: 1, investimento: 0 });
  assert.deepEqual(atlas.itens!.map((i) => [i.chave, i.vendas]), [["MLB5550296301", 2660]]);
  assert.deepEqual(fiore.total, { vendas: 883, pedidos: 1, investimento: 0 });
  assert.deepEqual(fiore.itens!.map((i) => [i.chave, i.vendas, i.pedidos]), [
    ["MLB5576455023", 883, 1],
    ["MLB5558981441", 0, 0],
  ]);
});

test("conta de um centro só: o resumo basta, com uma chamada por dia", async () => {
  const r = await ler(() => ({ texto: amostra("marquezini_2026-11-22_a_28") }), { por_item: false });
  assert.deepEqual(r.dias, [
    { dia: "2026-12-03", afiliados: { total: { vendas: 4905.8, pedidos: 15, investimento: 89.3048 } } },
  ]);
  assert.deepEqual(r.pedidos, ["12-03 p0"]);
});

test("lista em duas páginas: soma as duas", async () => {
  const segunda = JSON.parse(amostra("marquezini_2026-11-22_a_28"));
  segunda.items.products = Array.from({ length: 6 }, (_, i) => ({
    itemId: i, itemName: "Mala", salesAmount: i ? 0 : 712.4, salesCount: i ? 0 : 4, estimatedCommission: 0,
  }));
  const duas = (pagina: number) => ({ texto: pagina ? JSON.stringify(segunda) : amostra("marquezini_2026-11-22_a_28") });
  const r = await ler((_dia, pagina) => duas(pagina));
  assert.deepEqual([r.status, r.pedidos], ["ok", ["12-03 p0", "12-03 p1"]]);
  const { total, itens } = r.dias[0].afiliados!;
  const soma = (campo: "vendas" | "pedidos" | "investimento") => itens!.reduce((a, i) => a + i[campo]!, 0);
  assert.equal(itens!.length, 16);
  for (const campo of ["vendas", "pedidos", "investimento"] as const) {
    assert.ok(Math.abs(soma(campo) - total[campo]!) < 0.005, campo);
  }

  // A 2ª página veio sem produtos, ou não abriu: o dia fica sem leitura, nunca pela metade.
  segunda.items.products = [];
  const faltou = await ler((_dia, pagina) => duas(pagina));
  assert.deepEqual([faltou.status, faltou.erro, faltou.dias], ["erro", "03/12: só 10 de 16 produtos", []]);
  // A página 0 de novo no lugar da 1: são 20 linhas, mas só 10 anúncios.
  const repetida = await ler(() => duas(0));
  assert.deepEqual([repetida.status, repetida.erro, repetida.dias], ["erro", "03/12: só 10 de 16 produtos", []]);
  const caiu = await ler((_dia, pagina) => (pagina ? { texto: "Erro", status: 404 } : duas(0)));
  assert.deepEqual(
    [caiu.status, caiu.erro, caiu.dias],
    ["erro", "03/12: o Mercado Livre não mostrou os números (HTTP 404)", []]
  );
});

test("dia sem venda é zero, com a lista vazia", async () => {
  const r = await ler(() => ({ texto: amostra("vazio") }));
  assert.equal(r.status, "ok");
  assert.deepEqual(r.dias[0].afiliados, { total: { vendas: 0, pedidos: 0, investimento: 0 }, itens: [] });
});

test("a 1ª abertura redireciona antes de ficar pronta (KFA): abre de novo", async () => {
  let aberturas = 0;
  const r = await ler(() => ({ texto: aberturas++ ? amostra("atlas_2026-12-01") : null }));
  assert.deepEqual([r.status, r.dias.length, r.pedidos], ["ok", 1, ["12-03 p0", "12-03 p0"]]);
});

test("a abertura falha: abre de novo, e nunca lê o dia anterior que ficou na aba", async () => {
  const abortada = { texto: null, falha: "net::ERR_ABORTED" };
  const telas = (falhas: number) => (dia: string) => {
    if (dia === "2026-12-03") return { texto: amostra("atlas_2026-12-01") };
    return falhas-- > 0 ? abortada : { texto: amostra("fiore_2026-11-22_a_28") };
  };
  const r = await ler(telas(1), { de: "2026-12-02" });
  assert.deepEqual([r.status, r.pedidos], ["ok", ["12-03 p0", "12-02 p0", "12-02 p0"]]);
  assert.deepEqual(r.dias.map((d) => d.afiliados!.total.vendas), [2660, 883]);

  const semDia = await ler(telas(2), { de: "2026-12-02" });
  assert.deepEqual([semDia.status, semDia.erro], ["parcial", "02/12: net::ERR_ABORTED"]);
  assert.deepEqual(semDia.dias.map((d) => d.dia), ["2026-12-03"]);
});

test("deslogada, com a tela de login que não assenta: o motivo é o login", async () => {
  const r = await ler(
    () => ({ texto: "", url: "https://www.mercadolivre.com.br/login/?go=x", falha: "Navigation timeout of 60000 ms exceeded" }),
    { de: "2026-11-04" }
  );
  assert.deepEqual([r.status, r.erro, r.pedidos.length], ["deslogada", "conta deslogada no perfil", 2]);
});

test("deslogada: para na hora, com o motivo, e os dias já lidos vão", async () => {
  const login = { texto: "Digite seu e-mail", url: "https://www.mercadolivre.com.br/login/?go=x&token=SEGREDO" };
  const r = await ler((dia) => (dia === "2026-12-03" ? { texto: amostra("atlas_2026-12-01") } : login), { de: "2026-11-04" });
  assert.deepEqual([r.status, r.erro], ["deslogada", "conta deslogada no perfil"]);
  assert.deepEqual(r.dias.map((d) => d.dia), ["2026-12-03"]);
  assert.equal(r.pedidos.length, 3);
  assert.ok(!JSON.stringify(r).includes("SEGREDO"));
});

test("403: para na 1ª abertura, sem dia nenhum zerado", async () => {
  const r = await ler(() => ({ texto: "Forbidden", status: 403 }), { de: "2026-11-04" });
  assert.deepEqual([r.status, r.erro], ["bloqueada", "o Mercado Livre não mostrou os números (HTTP 403)"]);
  assert.deepEqual([r.dias, r.pedidos.length], [[], 1]);
});

test("resposta sem um dos números é erro, não zero", async () => {
  const torta = JSON.parse(amostra("atlas_2026-12-01"));
  delete torta.summary.fee.value;
  const r = await ler(() => ({ texto: JSON.stringify(torta) }));
  assert.deepEqual([r.status, r.dias], ["erro", []]);
  assert.match(r.erro!, /sem um dos números/);
});
