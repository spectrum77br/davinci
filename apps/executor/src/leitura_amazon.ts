/**
 * Ads da Amazon por dia (M-436, 04/12/2026), pela consulta que o próprio console de anúncios faz. Não
 * cria relatório e não clica em nada: abre a lista de campanhas, vê com que cabeçalhos a página
 * consulta e repete a consulta, um dia por vez, com todas as campanhas (Products, Brands e Display;
 * pausadas e arquivadas também).
 *
 * O número do dia é o total da conta (SUMMARY). Conta com mais de um centro de custo leva também os
 * anúncios, que trazem o SKU; o que o total tem a mais (Brands de coleção) fica sem SKU no servidor.
 */
import type { Page } from "puppeteer-core";
import { Parada, TIMEOUT_FETCH_MS, _ritmo } from "./conferencia";
import { ddmm } from "./conferencia_util";
import type { Item, Leitor, Numeros } from "./leitura";

const SITE = "https://advertising.amazon.com.br";
const PAGINA = `${SITE}/campaign-manager/all-campaigns`;
const CONSULTA = `${SITE}/a9g-api-gateway/campaign-manager/retrieveReport`;

// O resto dos cabeçalhos o navegador põe sozinho.
const CABECALHO_DO_NAVEGADOR =
  /^(sec-|:|x-amzn-trace)|^(user-agent|referer|origin|host|cookie|content-length|accept-encoding)$/i;

/** O nosso nome → o do console. */
const METRICAS = {
  vendas: "sales",
  impressoes: "impressions",
  cliques: "clicks",
  pedidos: "orders",
  investimento: "spend",
} as const;
type Metrica = keyof typeof METRICAS;
const NOMES = Object.keys(METRICAS) as Metrica[];

// Os campos que o console pede; foi com eles que a consulta respondeu.
const CAMPOS = [
  "ad.id", "ad.name", "ad.deliveryStatus", "statusName", "programType", "dateValue", "marketplaceId",
  "advertiserId", "advertiserCfId", "globalAccountId", "campaignExternalId", "adGroupExternalId",
  "statusReasons", "imageUrl", "advertisedProduct.id", "adId", "campaignId", "adGroupId", "asinPrice",
  "advertisedProduct.sku", "campaign.type", "campaignTargetingType", "campaign.country", "impressions",
  "clicks", "ctr", "currencyCode", "cpc", "metric.cpcConverted", "spend", "metric.totalCostConverted",
  "orders", "sales", "acos", "roas", "campaign.startDate", "internalProgramType",
];

/** O que a página usou na consulta dela. Fica só aqui na memória. */
interface Acesso {
  cabecalhos: Record<string, string>;
  contas: unknown[];
}

/** Uma página do relatório de um dia. */
interface Relatorio {
  numberOfRecords: number;
  data: Record<string, unknown>[];
  timeUnitsData?: { SUMMARY?: Record<string, unknown[]> };
  tokenPagination?: { nextPageToken?: string | null } | null;
}

function corpoDaConsulta(acesso: Acesso, dia: string, token?: string) {
  return {
    reportConfig: {
      reportId: "UnifiedCreativeReportSyncAPI",
      fields: CAMPOS,
      filter: {
        and: [
          {
            field: "programType",
            values: ["SP", "HSA", "SB2", "SBV", "DA", "DA_SDP"],
            comparisonOperator: "IN",
            not: false,
          },
        ],
      },
      startDate: dia,
      endDate: dia,
      timeUnits: ["SUMMARY", "DAILY"],
      tokenPagination: token ? { size: 50, nextPageToken: token } : { size: 50 },
      currencyOfView: "BRL",
      sort: { sortField: "campaign.startDate", sortOrder: "DESC" },
      columnsByTimeUnit: {
        SUMMARY: [
          "impressions", "clicks", "ctr", "metric.cpcConverted", "metric.totalCostConverted",
          "orders", "sales", "acos", "roas", "spend",
        ],
        DAILY: ["spend", "sales", "roas"],
      },
    },
    accessRequestedAccounts: acesso.contas,
  };
}

/** Do erro só volta o nome: a mensagem pode trazer o que foi na chamada. */
function scriptDaConsulta(acesso: Acesso, corpo: unknown): string {
  return `(async () => {
  const c = new AbortController();
  const t = setTimeout(() => c.abort(), ${TIMEOUT_FETCH_MS});
  try {
    const r = await fetch(${JSON.stringify(CONSULTA)}, {
      method: "POST", credentials: "include", redirect: "manual", signal: c.signal,
      headers: ${JSON.stringify(acesso.cabecalhos)},
      body: ${JSON.stringify(JSON.stringify(corpo))},
    });
    return { status: r.status, body: await r.json().catch(() => null) };
  } catch (e) {
    return { status: -1, erro: String(e && e.name) };
  } finally {
    clearTimeout(t);
  }
})()`;
}

const noConsole = (page: Page) => page.url().startsWith(`${SITE}/campaign-manager`);

/** A página não consultou nada: diz por quê. `true` = a conta não tem Ads. */
function semConsulta(endereco: string): true {
  const { hostname, pathname } = new URL(endereco);
  if (!/(^|\.)amazon\.com(\.br)?$/.test(hostname)) throw new Parada("erro", "o console de anúncios não abriu");
  if (/captcha/i.test(pathname)) throw new Parada("bloqueada", "a Amazon pediu verificação");
  if (pathname.startsWith("/ap/")) throw new Parada("deslogada", "conta deslogada no perfil");
  // O convite para criar a conta de anúncios: para aqui, sem seguir para o cadastro.
  if (hostname.startsWith("advertising.") && /regist|sign-?up|onboard|enroll/i.test(pathname)) return true;
  if (pathname.startsWith("/campaign-manager")) throw new Parada("erro", "o console abriu e não mostrou as campanhas");
  // Só o começo do caminho: o resto pode ter o número da sessão.
  const onde = `${hostname}/${pathname.split("/")[1]}`;
  throw new Parada("deslogada", `o console não abriu a conta e caiu em ${onde}`);
}

/** Sem deixar sair o erro do JSON, que copia um pedaço do texto. */
function contasDoPedido(corpo: string | undefined): unknown[] {
  try {
    return JSON.parse(corpo!).accessRequestedAccounts ?? [];
  } catch {
    return [];
  }
}

const numero = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? Math.round(v * 100) / 100 : null);

/** As nossas métricas; `valor` busca pelo nome do console. */
const metricas = (valor: (campo: string) => unknown) =>
  Object.fromEntries(NOMES.map((m) => [m, numero(valor(METRICAS[m]))])) as Record<Metrica, number | null>;

export const lerAmazon: Leitor = async (job, page, s, avisos) => {
  const primeira = page
    .waitForRequest((r) => r.method() === "POST" && r.url().startsWith(CONSULTA), { timeout: 60_000 })
    .catch(() => null);
  await page.goto(PAGINA, { waitUntil: "domcontentloaded", timeout: 60_000 }).catch(() => null);
  const pedido = await primeira;
  s.marcar();
  if (!pedido) return { semAds: semConsulta(page.url()) };

  const acesso: Acesso = {
    cabecalhos: Object.fromEntries(
      Object.entries(pedido.headers()).filter(([nome]) => !CABECALHO_DO_NAVEGADOR.test(nome))
    ),
    contas: contasDoPedido(pedido.postData() ?? (await pedido.fetchPostData().catch(() => undefined))),
  };
  if (!acesso.contas.length) throw new Parada("erro", "o console não disse qual é a conta de anúncios");

  const consultar = async (dia: string, token?: string): Promise<Relatorio> => {
    const chamar = () =>
      s.avaliar(scriptDaConsulta(acesso, corpoDaConsulta(acesso, dia, token)), () => {
        if (!noConsole(page)) throw new Parada("deslogada", "a página saiu do console de anúncios (caiu no login?)");
      });
    let r = await chamar();
    // Logo depois de abrir, a página ainda pode estar se redirecionando e derrubar a chamada.
    if (r.status === -1) {
      await _ritmo.sleep(3000);
      r = await chamar();
    }
    // 0 = a consulta foi redirecionada, e ela só vai para o login.
    if (r.status === 0 || r.status === 401) throw new Parada("deslogada", "a Amazon pediu login no meio da leitura");
    if (r.status === 403 || r.status === 429) throw new Parada("bloqueada", `a Amazon recusou a consulta (HTTP ${r.status})`);
    if (r.status === -1) throw new Error(`sem resposta do console (${r.erro})`);
    const relatorio = r.body?.report;
    if (r.status !== 200 || !Array.isArray(relatorio?.data)) throw new Error(`o console respondeu sem o relatório (HTTP ${r.status})`);
    return relatorio;
  };

  /** Os anúncios do dia com movimento, de todas as páginas. */
  const lerItens = async (dia: string, pagina: Relatorio, total: Numeros): Promise<Item[]> => {
    const linhas = [...pagina.data];
    const repetida = JSON.stringify(linhas[0]);
    while (linhas.length < pagina.numberOfRecords) {
      const token = pagina.tokenPagination?.nextPageToken;
      if (token) pagina = await consultar(dia, token);
      if (!token || !pagina.data.length || JSON.stringify(pagina.data[0]) === repetida) break;
      linhas.push(...pagina.data);
    }
    if (linhas.length !== pagina.numberOfRecords) {
      throw new Error(`vieram ${linhas.length} de ${pagina.numberOfRecords} anúncios`);
    }
    const itens = linhas
      .map((l) => ({ chave: String(l["advertisedProduct.sku"] ?? "").trim() || null, ...metricas((c) => l[c]) }))
      .filter((i) => NOMES.some((m) => i[m]));
    for (const m of ["investimento", "vendas"] as const) {
      const soma = itens.reduce((t, i) => t + (i[m] ?? 0), 0);
      // Cada anúncio é arredondado ao centavo.
      const folga = 0.01 * (itens.length + 1);
      if (total[m] != null && soma > total[m] + folga) {
        throw new Error(`${m}: os anúncios somam ${soma.toFixed(2)} e o total do dia é ${total[m].toFixed(2)}`);
      }
    }
    return itens;
  };

  return {
    lerDia: async (dia) => {
      const pagina = await consultar(dia);
      const resumo = pagina.timeUnitsData?.SUMMARY;
      // Dia em que a conta não tinha anúncio nenhum: o total vem vazio, e é zero.
      const semAnuncio = pagina.numberOfRecords === 0 && resumo && !Object.values(resumo).some((v) => v?.length);
      const total = metricas((c) => (semAnuncio ? 0 : resumo?.[c]?.[0]));
      const faltam = NOMES.filter((m) => total[m] === null);
      if (faltam.length === NOMES.length) throw new Error("o console não trouxe o total do dia");
      const itens = job.por_item ? await lerItens(dia, pagina, total) : null;
      if (faltam.length) avisos.push(`${ddmm(dia)}: o console não trouxe ${faltam.join(", ")}`);
      return { ads: { total, itens } };
    },
  };
};
