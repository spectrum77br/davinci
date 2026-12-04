/**
 * Abrir e fechar o perfil do AdsPower (comPerfil) com o AdsPower e o Chrome falsos: o que a loja da
 * Shopee devolve em cada caso, e que só se fecha o perfil que abrimos. Sem rede, sem AdsPower.
 */
import { test, beforeEach, after } from "node:test";
import assert from "node:assert/strict";
import net from "node:net";
import puppeteer from "puppeteer-core";
import { coletarConferencia, comPerfil, _ritmo, type JobConferencia } from "../src/conferencia";
import { periodoConferencia } from "../src/conferencia_util";
import { lerConta, LEITORES } from "../src/leitura";

const real = { fetch: globalThis.fetch, now: Date.now, connect: puppeteer.connect };
after(() => {
  globalThis.fetch = real.fetch;
  Date.now = real.now;
  puppeteer.connect = real.connect;
});
_ritmo.sleep = async () => undefined;
// O relógio anda 2 s por consulta: o espaçamento de 1 s do AdsPower não segura o teste.
let agora = Date.now();
Date.now = () => (agora += 2000);

let passos: string[];
let aberto: boolean[]; // o que cada consulta de "active" responde (depois: fechado)
let start: unknown;
let recusas: number; // quantas vezes o Chrome recusa a conexão
let versao: string;

beforeEach(() => {
  passos = [];
  aberto = [];
  start = { code: 0, data: { ws: { puppeteer: "ws://falso" } } };
  recusas = 0;
  versao = "Chrome/130";
  globalThis.fetch = (async (url: string) => {
    const acao = url.match(/browser\/(\w+)/)![1];
    passos.push(acao);
    if (start === "fora do ar") throw new TypeError("fetch failed");
    const json = acao === "active" ? { code: 0, data: { status: aberto.shift() ? "Active" : "Inactive" } } : acao === "start" ? start : { code: 0 };
    return { ok: true, json: async () => json };
  }) as any;
  const pagina = {
    url: () => "https://accounts.shopee.com.br/seller/login",
    goto: async () => undefined,
    close: async () => void passos.push("fecha aba"),
  };
  puppeteer.connect = (async () => {
    passos.push("conecta");
    if (recusas-- > 0) throw new Error("ECONNREFUSED");
    return {
      version: async () => versao,
      newPage: async () => pagina,
      disconnect: async () => void passos.push("desconecta"),
    };
  }) as any;
});

async function coletar() {
  const p = periodoConferencia("semanal", new Date(agora));
  const job: JobConferencia = {
    coleta_id: "c1",
    execucao_id: "e1",
    conta: "Teste",
    adspower_user_id: "k1teste",
    grupo: "celular",
    semanas: p.semanas,
    afiliados_ate: p.afiliados_ate,
    esperar_afiliados_ate: new Date(agora).toISOString(),
    corte: new Date(agora + 3600_000).toISOString(),
    login_auto: false,
    tentativa: 1,
  };
  const r = await coletarConferencia(job);
  assert.equal(r.dados, null);
  return `${r.status}: ${r.erro}`;
}

test("perfil livre: aba nova, coleta e fecha tudo o que abriu", async () => {
  assert.match(await coletar(), /^deslogada: loja deslogada/);
  assert.deepEqual(passos, ["active", "start", "conecta", "fecha aba", "desconecta", "stop", "active"]);
});

test("perfil aberto por outra pessoa: espera 3 vezes e não mexe nele", async () => {
  aberto = [true, true, true, true];
  assert.equal(await coletar(), "perfil_em_uso: perfil aberto por outra pessoa — tento de novo depois");
  assert.deepEqual(passos, ["active", "active", "active", "active"]);
});

test("perfil que acabou de ser fechado: espera e segue", async () => {
  aberto = [true, true];
  assert.match(await coletar(), /^deslogada/);
  assert.deepEqual(passos.slice(0, 5), ["active", "active", "active", "start", "conecta"]);
});

test("perfil aberto em outra máquina: perfil_em_uso, sem fechar", async () => {
  start = { code: -1, msg: "Profile is being used by another device" };
  assert.match(await coletar(), /^perfil_em_uso: perfil em uso noutra máquina: AdsPower: Profile/);
  assert.deepEqual(passos, ["active", "start"]);
});

test("o AdsPower não abre o perfil: erro, sem fechar", async () => {
  start = { code: -1, msg: "proxy failed" };
  assert.equal(await coletar(), "erro: AdsPower não abriu o perfil: AdsPower: proxy failed (code -1)");
  assert.deepEqual(passos, ["active", "start"]);
});

test("AdsPower fora do ar: erro depois de 3 tentativas", async () => {
  start = "fora do ar";
  assert.match(await coletar(), /^erro: AdsPower não respondeu: AdsPower inacessivel/);
  assert.deepEqual(passos, ["active", "active", "active"]);
});

test("núcleo Firefox (sem porta, conexão recusada ou versão): sem_automacao e fecha o perfil", async () => {
  start = { code: 0, data: {} };
  assert.match(await coletar(), /^sem_automacao: o perfil não aceita automação \(núcleo Firefox\?\): AdsPower nao/);
  assert.deepEqual(passos, ["active", "start", "stop", "active"]);

  passos = [];
  start = { code: 0, data: { ws: { puppeteer: "ws://falso" } } };
  recusas = 9;
  assert.equal(await coletar(), "sem_automacao: o perfil não aceita automação (núcleo Firefox?): ECONNREFUSED");
  assert.deepEqual(passos, ["active", "start", "conecta", "conecta", "stop", "active"]);

  passos = [];
  recusas = 0;
  versao = "Firefox/128";
  assert.equal(await coletar(), "sem_automacao: o perfil usa Firefox/128 (só Chromium é automatizado)");
  assert.deepEqual(passos, ["active", "start", "conecta", "desconecta", "stop", "active"]);
});

test("o Chrome demora a aceitar a conexão: quem pede mais tentativas espera", async () => {
  recusas = 4;
  assert.equal(await comPerfil("k1teste", async () => "leu", 5), "leu");
  assert.equal(passos.filter((x) => x === "conecta").length, 5);
});

test("Chrome travado aceita a conexão e não responde: erro em 30 s, e fecha o perfil", async () => {
  const conexoes: net.Socket[] = [];
  const travado = net.createServer((s) => void conexoes.push(s.on("error", () => undefined)));
  await new Promise<void>((r) => travado.listen(0, "127.0.0.1", r));
  const ws = `ws://127.0.0.1:${(travado.address() as net.AddressInfo).port}/x`;
  start = { code: 0, data: { ws: { puppeteer: ws } } };
  const falso = puppeteer.connect;
  puppeteer.connect = ((o: any) => (passos.push("conecta"), real.connect.call(puppeteer, o))) as any;
  _ritmo.conexaoMs = 50;
  try {
    assert.equal(await coletar(), "erro: o navegador do perfil abriu e não respondeu");
    assert.deepEqual(passos, ["active", "start", "conecta", "conecta", "stop", "active"]);
  } finally {
    _ritmo.conexaoMs = 30_000;
    puppeteer.connect = falso;
    conexoes.forEach((s) => s.destroy());
    travado.close();
  }
});

test("leitura que trava: erro, e fecha o perfil", async () => {
  LEITORES.travada = () => new Promise(() => undefined);
  _ritmo.leituraMs = 50;
  const job = { coleta_id: "l1", plataforma: "travada", conta: "Teste", adspower_user_id: "k1teste", de: "2026-12-03", ate: "2026-12-03", por_item: false };
  assert.deepEqual(await lerConta(job), { status: "erro", erro: "a leitura travou", dados: null });
  assert.deepEqual(passos.slice(-4), ["fecha aba", "desconecta", "stop", "active"]);
});
