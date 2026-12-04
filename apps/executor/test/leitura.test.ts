/**
 * As leituras por dia (M-435 a M-437) com um leitor falso, e o laço de verdade (src/index.ts num
 * processo à parte) contra um DaVinci e um AdsPower falsos. Nada sai deste Mac.
 */
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { Parada, _ritmo } from "../src/conferencia";
import { periodoConferencia } from "../src/conferencia_util";
import { lerConta, lerNaPagina, type DiaLido, type JobLeitura, type Leitor } from "../src/leitura";

_ritmo.sleep = async () => undefined;
const MIN = 60_000;
const relogio = Date.now;
let agora = relogio();
before(() => void (Date.now = () => agora));
after(() => void (Date.now = relogio));

const JOB: JobLeitura = {
  coleta_id: "l1",
  plataforma: "falsa",
  conta: "Teste",
  adspower_user_id: "k1teste",
  de: "2026-11-28",
  ate: "2026-12-03",
  por_item: false,
};
const dia = (vendas: number): DiaLido => ({ ads: { total: { vendas } } });

/** Lê com uma página falsa: `lerDia` recebe quantos dias já foram pedidos. */
async function ler(lerDia: (n: number, s: Parameters<Leitor>[2], avisos: string[]) => Promise<DiaLido>) {
  let n = 0;
  const r = await lerNaPagina(
    async (_job, _page, s, avisos) => ({ lerDia: () => lerDia(++n, s, avisos) }),
    JOB,
    { evaluate: async () => ({ status: 200, body: {} }) } as any
  );
  return { ...r, dias: r.dados!.dias.map((d) => d.dia.slice(5)), pedidos: n };
}

test("lê do dia mais novo para o mais antigo", async () => {
  const r = await lerNaPagina(async () => ({ lerDia: async (d) => dia(Number(d.slice(8))) }), JOB, {} as any);
  assert.equal(r.status, "ok");
  assert.equal(r.erro, null);
  assert.deepEqual(r.dados!.dias[0], { dia: "2026-12-03", ads: { total: { vendas: 3 } } });
  assert.deepEqual(r.dados!.dias.map((d) => d.dia.slice(5)), ["12-03", "12-02", "12-01", "11-30", "11-29", "11-28"]);
});

test("um dia que falha fica de fora e os outros vão: parcial", async () => {
  const r = await ler(async (n) => {
    if (n === 2) throw new Error("HTTP 500");
    return dia(n);
  });
  assert.deepEqual([r.status, r.erro], ["parcial", "02/12: HTTP 500"]);
  assert.deepEqual(r.dias, ["12-03", "12-01", "11-30", "11-29", "11-28"]);
});

test("5 dias seguidos com falha: para de chamar a página", async () => {
  const r = await ler(async () => {
    throw new Error("HTTP 500");
  });
  assert.deepEqual([r.status, r.erro], ["erro", "5 dias seguidos sem leitura — 29/11: HTTP 500"]);
  assert.equal(r.pedidos, 5);
});

test("caiu no login no meio: vão os dias já lidos", async () => {
  const r = await ler(async (n) => {
    if (n === 3) throw new Parada("deslogada", "conta deslogada no perfil");
    return dia(n);
  });
  assert.deepEqual([r.status, r.erro], ["deslogada", "conta deslogada no perfil"]);
  assert.deepEqual(r.dias, ["12-03", "12-02"]);
});

test("o Mac dormiu: vão os dias lidos antes", async () => {
  const r = await ler(async (n, s) => {
    if (n === 3) agora += 5 * MIN;
    await s.avaliar("1", () => undefined);
    return dia(n);
  });
  assert.equal(r.status, "interrompida");
  assert.match(r.erro!, /o relógio pulou 5 min/);
  assert.deepEqual(r.dias, ["12-03", "12-02"]);
});

test("passou de 15 min: vão os dias já lidos", async () => {
  const r = await ler(async (n) => {
    agora += 6 * MIN;
    return dia(n);
  });
  assert.deepEqual([r.status, r.erro], ["parcial", "a leitura passou de 15 min"]);
  assert.deepEqual(r.dias, ["12-03", "12-02", "12-01"]);

  // No meio do dia também: o dia pela metade não vai.
  const meio = await ler(async (n, s) => {
    for (let i = 0; i < 20; i++) {
      agora += MIN;
      await s.avaliar("1", () => undefined);
    }
    return dia(n);
  });
  assert.deepEqual([meio.status, meio.dias], ["erro", []]);
});

test("conta sem Ads não é erro", async () => {
  const r = await lerNaPagina(async () => ({ semAds: true }), JOB, {} as any);
  assert.deepEqual(r, { status: "ok", erro: null, dados: { sem_ads: true, avisos: [], dias: [] } });
});

test("o que vem depois do ? de um endereço não sai no erro nem nos avisos", async () => {
  const r = await ler(async (n, _s, avisos) => {
    if (n === 2) throw new Parada("deslogada", "caiu em https://login.teste/entrar?token=SEGREDO#SEGREDO e parou");
    avisos.push("afiliados: https://x.teste/a?t=SEGREDO");
    return dia(n);
  });
  assert.equal(r.erro, "caiu em https://login.teste/entrar e parou");
  assert.ok(!JSON.stringify(r).includes("SEGREDO"));
});

test("plataforma que este robô não conhece: erro, sem abrir o perfil", async () => {
  const r = await lerConta(JOB);
  assert.deepEqual(r, { status: "erro", erro: "este robô não lê falsa (falta atualizar?)", dados: null });
});

test("o laço: a Shopee primeiro, uma leitura por vez e nenhuma loja junto dela", { timeout: 60_000 }, async () => {
  const passos: string[] = [];
  const espera = (ms: number) => new Promise((r) => setTimeout(r, ms));
  const agoraMesmo = new Date(relogio());
  const p = periodoConferencia("semanal", agoraMesmo);
  const loja = {
    ...p,
    coleta_id: "s1",
    conta: "Loja",
    adspower_user_id: "k1loja",
    esperar_afiliados_ate: agoraMesmo.toISOString(),
    corte: new Date(relogio() + 3600_000).toISOString(),
  };
  const filas: Record<string, unknown[]> = { shopee: [loja], leitura: [JOB, { ...JOB, coleta_id: "l2" }] };
  let pronto = () => {};
  const acabou = new Promise<void>((r) => (pronto = r));

  const servidor = http.createServer(async (req, res) => {
    let corpo = "";
    for await (const parte of req) corpo += parte;
    const url = req.url!;
    let json: unknown = { code: 0 };
    if (url.startsWith("/api/v1/browser/active")) {
      json = { code: 0, data: { status: "Inactive" } };
    } else if (url.startsWith("/api/v1/browser/")) {
      await espera(1000); // a loja da Shopee demora: o laço gira várias vezes com ela rodando
      json = { code: -1, msg: "perfil de teste não abre" };
    } else if (url.endsWith("/lease")) {
      const fila = url.includes("/leituras/") ? "leitura" : "shopee";
      const job = filas[fila].shift() ?? null;
      passos.push(job ? `${fila} entregue` : `${fila} vazia`);
      json = { job };
    } else if (url.endsWith("/resultado")) {
      if (url.includes("/leituras/")) await espera(500);
      passos.push(`resultado ${url.split("/").at(-2)}: ${corpo}`);
      if (url.includes("/l2/")) pronto();
    }
    res.setHeader("content-type", "application/json");
    res.end(JSON.stringify(json));
  });
  await new Promise<void>((r) => servidor.listen(0, "127.0.0.1", r));
  const base = `http://127.0.0.1:${(servidor.address() as any).port}`;
  const indice = path.join(__dirname, "../src/index.ts");
  const robo = spawn(process.execPath, ["--import", pathToFileURL(require.resolve("tsx")).href, indice], {
    cwd: os.tmpdir(), // longe de qualquer .env
    env: {
      PATH: process.env.PATH,
      DAVINCI_API_URL: base,
      ADSPOWER_API_BASE: base,
      ADSPOWER_APP: "",
      EXECUTOR_FILAS: "conferencia",
      MARKETING_AGENT_TOKEN: "teste",
      POLL_INTERVAL_MS: "100",
      PROFILE_GAP_MS: "100",
    },
    stdio: "ignore",
  });
  try {
    await acabou;
  } finally {
    robo.kill();
    servidor.close();
    servidor.closeAllConnections();
  }

  const antesDaLeitura = passos.slice(0, passos.indexOf("leitura entregue"));
  assert.equal(antesDaLeitura[0], "shopee entregue");
  assert.ok(antesDaLeitura.some((x) => x.startsWith("resultado s1")), "leitura com loja da Shopee rodando");
  assert.ok(!antesDaLeitura.includes("leitura vazia"));
  const erro = '{"status":"erro","erro":"este robô não lê falsa (falta atualizar?)"}';
  assert.deepEqual(passos.slice(antesDaLeitura.length, antesDaLeitura.length + 5), [
    "leitura entregue",
    `resultado l1: ${erro}`,
    "shopee vazia",
    "leitura entregue",
    `resultado l2: ${erro}`,
  ]);
});
