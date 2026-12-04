/**
 * Leituras por dia do robô do Mac (M-435 a M-437, 04/12/2026): Ads da Amazon, afiliados do Mercado
 * Livre e TikTok, lidos na página logada de cada conta. O DaVinci divide por centro de custo e guarda
 * no histórico; aqui não há relatório nem decisão. O contrato está em
 * apps/api/app/routers/marketing_conferencia_leituras.py.
 *
 * Uma conta por vez, e só sem loja da Shopee na fila nem rodando (encherConferencia, em index.ts).
 *
 * Só LÊ: nenhum clique que crie, ative ou mude campanha, lance ou orçamento, e nenhuma senha digitada.
 * Cabeçalho, cookie e token da página não saem dela: nem em log, erro, arquivo ou resultado.
 */
import fs from "node:fs";
import type { Page } from "puppeteer-core";
import { cfg } from "./config";
import * as davinci from "./davinci";
import { log } from "./log";
import * as u from "./conferencia_util";
import {
  comPerfil,
  comPrazo,
  falhaDe,
  FALHAS_SEGUIDAS_MAX,
  Parada,
  secao,
  Sessao,
  _ritmo,
  type ResultadoConferencia,
} from "./conferencia";
import { lerAmazon } from "./leitura_amazon";
import { lerMl } from "./leitura_ml";
import { lerTiktok } from "./leitura_tiktok";

/** Uma leitura entregue por POST /agent/leituras/lease. */
export interface JobLeitura {
  coleta_id: string;
  plataforma: string; // "amazon" | "ml" | "tiktok"
  conta: string;
  adspower_user_id: string;
  de: string; // YYYY-MM-DD; os dois dias entram
  ate: string;
  por_item: boolean; // conta com mais de um centro de custo: mandar também os itens
}

/** null (ou sem o campo) = não lido; 0 = lido e zero. */
export interface Numeros {
  vendas?: number | null; // R$
  impressoes?: number | null;
  cliques?: number | null;
  pedidos?: number | null;
  unidades?: number | null;
  investimento?: number | null; // R$: o gasto em Ads ou a comissão de afiliados
}

export interface Item extends Numeros {
  // Amazon: o SKU (null = anúncio sem SKU). ML: o anúncio ("MLB…"). TikTok: o id da categoria.
  chave: string | null;
  titulo?: string | null;
}

export interface Bloco {
  total: Numeros; // o da conta no dia, inteiro
  itens?: Item[] | null; // [] = lido e sem item nenhum
}

/** O que se leu de um dia. Bloco null (ou fora) = não lido: o que está gravado fica. */
export interface DiaLido {
  afiliados?: Bloco | null;
  ads?: Bloco | null;
}

export interface DadosLeitura {
  sem_ads: boolean;
  loja?: string;
  avisos: string[];
  dias: ({ dia: string } & DiaLido)[];
}

export type ResultadoLeitura = ResultadoConferencia<DadosLeitura>;

/**
 * Uma plataforma: abre a página da conta, confere o login e devolve como ler UM dia.
 *
 *  - Deslogada, bloqueada → lançar Parada. Os dias já lidos vão assim mesmo.
 *  - Outro erro em `lerDia` → só aquele dia fica sem leitura.
 *  - Só uma parte do dia falhou → o bloco vai null e o motivo entra em `avisos` (`secao` faz isso).
 *  - `semAds` = a conta não tem Ads na plataforma: não é erro. Sem `lerDia`, não há o que ler.
 *  - `loja` = o número da loja que a página abriu. O DaVinci recusa os dias se ela não for a da conta.
 *  - `fim` roda depois do último dia: lança ali a Parada que só atingiu uma parte da leitura.
 *  - Chamar a página por `s.avaliar`; depois de navegar, `s.marcar()`.
 */
export type Leitor = (
  job: JobLeitura,
  page: Page,
  s: Sessao,
  avisos: string[]
) => Promise<{ semAds?: boolean; loja?: string; lerDia?: (dia: string) => Promise<DiaLido>; fim?: () => void }>;

/** Cada leitor mora em leitura_<plataforma>.ts, que importa daqui só tipos (`import type`). */
export const LEITORES: Record<string, Leitor | undefined> = { amazon: lerAmazon, ml: lerMl, tiktok: lerTiktok };

const LIMITE_MS = 15 * 60_000; // uma conta
// Logo depois de abrir o perfil o Chrome recusa a conexão por alguns segundos.
const CONEXOES = 5;

/** Depois do "?" ou do "#" de um endereço pode haver token da sessão. */
const semToken = (texto: string) => texto.replace(/(https?:\/\/[^\s?#]+)[?#]\S*/g, "$1");

/** Lê os dias pedidos, do mais novo para o mais antigo, com o perfil já aberto numa aba nossa. */
export async function lerNaPagina(ler: Leitor, job: JobLeitura, page: Page): Promise<ResultadoLeitura> {
  const dados: DadosLeitura = { sem_ads: false, avisos: [], dias: [] };
  let falha: ReturnType<typeof falhaDe> | null = null;
  try {
    const s = new Sessao(page, LIMITE_MS);
    const { semAds, loja, lerDia, fim } = await ler(job, page, s, dados.avisos);
    dados.sem_ads = semAds === true;
    if (loja) dados.loja = loja;
    let seguidas = 0;
    for (let dia = job.ate; lerDia && dia >= job.de; dia = u.somarDias(dia, -1)) {
      s.conferirPrazo();
      const lido = await secao(dados.avisos, u.ddmm(dia), () => lerDia(dia));
      if (lido) dados.dias.push({ dia, ...lido });
      seguidas = lido ? 0 : seguidas + 1;
      if (seguidas >= FALHAS_SEGUIDAS_MAX) {
        throw new Parada("parcial", `${seguidas} dias seguidos sem leitura — ${dados.avisos.at(-1)}`);
      }
    }
    fim?.();
  } catch (e) {
    falha = falhaDe(e);
  }
  if (!falha && dados.avisos.length) falha = { status: "parcial", erro: dados.avisos.join("; ").slice(0, 500) };
  if (falha?.status === "parcial" && !dados.dias.length) falha.status = "erro";
  dados.avisos = dados.avisos.map(semToken);
  return { status: falha?.status ?? "ok", erro: falha ? semToken(falha.erro) : null, dados };
}

/** Lê UMA conta pelo perfil dela. Não lança. */
export async function lerConta(job: JobLeitura): Promise<ResultadoLeitura> {
  const ler = LEITORES[job.plataforma];
  if (!ler) return { status: "erro", erro: `este robô não lê ${job.plataforma} (falta atualizar?)`, dados: null };
  try {
    return await comPerfil(
      job.adspower_user_id,
      (page) => comPrazo(lerNaPagina(ler, job, page), _ritmo.leituraMs, "a leitura travou"),
      CONEXOES
    );
  } catch (e) {
    return { ...falhaDe(e), dados: null };
  }
}

/** Pede uma leitura ao DaVinci, lê a conta e entrega. false = não havia nenhuma. */
export async function umaLeitura(
  entregar: (
    quem: string,
    r: ResultadoLeitura,
    enviar: (corpo: ResultadoLeitura) => Promise<void>
  ) => Promise<boolean>
): Promise<boolean> {
  let job: JobLeitura | null;
  try {
    job = await davinci.leaseLeitura(cfg.agentName);
  } catch (err: any) {
    log.warn(`lease leitura falhou: ${String(err?.message || err)}`);
    return false;
  }
  if (!job) return false;
  const { coleta_id, conta, plataforma, de, ate } = job;
  const quem = `leitura ${plataforma} ${conta}`;
  log.info(`${quem} (${job.adspower_user_id}): começando, ${u.ddmm(de)} a ${u.ddmm(ate)}`);
  const inicio = Date.now();
  const r = await lerConta(job);
  const entregue = await entregar(quem, r, (corpo) => davinci.resultadoLeitura(coleta_id, corpo));
  const msg =
    `${quem} → ${r.status} (${r.dados?.dias.length ?? 0} dia(s), ${Math.round((Date.now() - inicio) / 1000)}s)` +
    (r.erro ? ` — ${r.erro}` : "") +
    (entregue ? "" : " [NÃO entregue]");
  if (r.status === "ok" || r.status === "perfil_em_uso") log.info(msg);
  else log.warn(msg);
  return true;
}

/** `npm start -- --teste-leitura ml k1hnne9i 2026-11-22 2026-11-28 [--json saida.json]`: lê UMA conta
 *  pelo perfil do AdsPower e mostra o total de cada dia — sem o DaVinci, nada é enviado. */
export async function testeLeitura(args: string[]): Promise<void> {
  const [plataforma, perfil, de, ate] = args;
  if (!LEITORES[plataforma] || !perfil || ![de, ate].every((d) => /^\d{4}-\d\d-\d\d$/.test(d))) {
    console.error("uso: npm start -- --teste-leitura <plataforma> <adspower_user_id> <de> <ate> [--json arquivo]");
    console.error(`plataformas: ${Object.keys(LEITORES).join(", ") || "nenhuma ainda"}; datas em AAAA-MM-DD`);
    process.exitCode = 2;
    return;
  }
  const inicio = Date.now();
  const r = await lerConta({ coleta_id: "teste", plataforma, conta: perfil, adspower_user_id: perfil, de, ate, por_item: true });
  console.log(`status: ${r.status}${r.erro ? ` — ${r.erro}` : ""} (${Math.round((Date.now() - inicio) / 1000)}s)`);
  if (r.dados?.sem_ads) console.log("conta sem Ads");
  for (const aviso of r.dados?.avisos ?? []) console.log(`aviso: ${aviso}`);
  for (const { dia, ...canais } of r.dados?.dias ?? []) {
    for (const [canal, bloco] of Object.entries(canais) as [string, Bloco | null][]) {
      console.log(`${dia} ${canal}: ${bloco ? `${JSON.stringify(bloco.total)}, ${bloco.itens?.length ?? "sem"} itens` : "não lido"}`);
    }
  }
  const arquivo = args[args.indexOf("--json") + 1];
  if (args.includes("--json") && arquivo) fs.writeFileSync(arquivo, JSON.stringify(r, null, 1));
}
