/** Client do control plane do DaVinci (superfície /api/marketing/agent).
 *  Todas as chamadas levam o header X-Agent-Token; o DaVinci recusa com 401 se
 *  o token não bater (ou se estiver vazio nas settings dele). */
import { cfg } from "./config";
import type { JobConferencia, ResultadoConferencia } from "./conferencia";
import type { JobLeitura, ResultadoLeitura } from "./leitura";

/** Um comando entregue por /agent/lease, já enriquecido com o perfil AdsPower
 *  que o executor precisa abrir. */
export interface LeasedCommand {
  id: string;
  account_id: string;
  account_name: string;
  adspower_user_id: string | null;
  platform: string;
  action: string; // "pause" | "resume"
  payload: Record<string, unknown>;
  campaign_external_id: string | null;
}

/** Comando do robô da Logística (/api/logistica/agent/lease): hoje só
 *  `melhorenvio_suspender` — suspender a entrega de um envio postado. */
export interface LeasedLogisticaCommand {
  id: string;
  logistica_id: string;
  acao: string;
  payload: Record<string, unknown>;
  attempts: number;
}

export interface HeartbeatPayload {
  agent_name: string;
  version?: string;
  adspower_ok?: boolean | null;
  accounts_online?: number | null;
  info?: Record<string, unknown>;
}

/** Erro HTTP do DaVinci (o status deixa quem chamou decidir se tenta de novo). */
export class DavinciHttpError extends Error {
  constructor(
    readonly status: number,
    msg: string
  ) {
    super(msg);
    this.name = "DavinciHttpError";
  }
}

/** POST com prazo: sem ele, um servidor que aceita a conexão e não responde
 *  deixava o tick preso pra sempre (`ticking` nunca voltava a false). */
async function post<T>(path: string, body: unknown, timeoutMs = 60_000): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${cfg.davinciApiUrl}${path}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Agent-Token": cfg.agentToken,
      },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (e: any) {
    throw new Error(
      `DaVinci inacessível em ${cfg.davinciApiUrl}${path}: ${e?.message || e}`
    );
  }
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new DavinciHttpError(
      res.status,
      `DaVinci ${path} HTTP ${res.status}${text ? `: ${text.slice(0, 300)}` : ""}`
    );
  }
  return (await res.json()) as T;
}

/** Reivindica até `limit` comandos 'browser' pendentes (o servidor os marca
 *  como 'claimed' atomicamente). Retorna [] quando não há trabalho. */
export async function lease(limit: number): Promise<LeasedCommand[]> {
  const data = await post<{ commands: LeasedCommand[] }>(
    "/api/marketing/agent/lease",
    { limit }
  );
  return data.commands ?? [];
}

/** Reporta o desfecho. Em 'done' de um pause/resume da loja inteira, o DaVinci
 *  espelha o resultado em applied_state (o estado ACTUAL que o reconciler lê). */
export async function reportResult(
  commandId: string,
  status: "done" | "failed",
  result?: string
): Promise<void> {
  await post(`/api/marketing/agent/commands/${commandId}/result`, {
    status,
    result: result ?? null,
  });
}

/** Comandos pendentes do robô da Logística (mesmo token M2M). `acoes` = só
 *  as que esta máquina faz — o servidor não entrega as outras. */
export async function leaseLogistica(
  limit: number,
  acoes: string[]
): Promise<LeasedLogisticaCommand[]> {
  const data = await post<{ comandos: LeasedLogisticaCommand[] }>(
    "/api/logistica/agent/lease",
    { limit, acoes }
  );
  return data.comandos ?? [];
}

export async function reportLogistica(
  commandId: string,
  status: "done" | "failed",
  result?: string
): Promise<void> {
  await post(`/api/logistica/agent/comandos/${commandId}/resultado`, {
    status,
    result: result ?? null,
  });
}

/** Foto do produto da tarefa `tiktok_senha` (o servidor só entrega a da
 *  tarefa que está com este executor). null = a tarefa não tem foto. */
export async function baixarFotoLogistica(
  commandId: string
): Promise<{ dados: Buffer; tipo: string } | null> {
  const res = await fetch(`${cfg.davinciApiUrl}/api/logistica/agent/comandos/${commandId}/foto`, {
    headers: { "X-Agent-Token": cfg.agentToken },
  });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`DaVinci foto HTTP ${res.status}`);
  return {
    dados: Buffer.from(await res.arrayBuffer()),
    tipo: res.headers.get("content-type") || "image/jpeg",
  };
}

/** Sinal de vida — alimenta o badge ONLINE/OFFLINE + saúde do AdsPower no
 *  dashboard (o DaVinci considera ONLINE quando o último heartbeat < 120s). */
export async function heartbeat(payload: HeartbeatPayload): Promise<void> {
  await post("/api/marketing/agent/heartbeat", payload);
}

/** Sinal de vida do robô do Melhor Envio — quem olha é a Ouvidoria (Vigia
 *  Robô Melhor Envio), separado do badge do Marketing. */
export async function heartbeatLogistica(payload: HeartbeatPayload): Promise<void> {
  await post("/api/logistica/agent/heartbeat", {
    agent_name: payload.agent_name,
    version: payload.version,
    adspower_ok: payload.adspower_ok,
    info: payload.info ?? {},
  });
}

/** Conferência Shopee: reivindica UMA coleta (uma loja). null = nada a fazer
 *  agora (sem execução coletando, lojas reagendadas pra depois, ou passou do
 *  corte). */
export async function leaseConferencia(agente: string): Promise<JobConferencia | null> {
  const data = await post<{ job: JobConferencia | null }>(
    "/api/marketing/conferencia-shopee/agent/lease",
    { agente, por_dia: true }, // este robô sabe ler por dia (M-434)
    30_000
  );
  return data?.job ?? null;
}

/** Entrega o resultado de uma loja (status + dados; até ~3 MB — o servidor
 *  recusa acima disso com 413). perfil_em_uso/aguardando_afiliados fazem o
 *  servidor devolver a loja pra fila. */
export async function resultadoConferencia(
  coletaId: string,
  body: ResultadoConferencia
): Promise<void> {
  await post(
    `/api/marketing/conferencia-shopee/agent/coletas/${encodeURIComponent(coletaId)}/resultado`,
    body,
    120_000
  );
}

/** Leituras por dia (M-435 a M-437): reivindica UMA conta. null = nada a ler
 *  agora (fila vazia, Shopee coletando, outra leitura em andamento ou pausa). */
export async function leaseLeitura(agente: string): Promise<JobLeitura | null> {
  const data = await post<{ job: JobLeitura | null }>(
    "/api/marketing/conferencia-shopee/agent/leituras/lease",
    { agente },
    30_000
  );
  return data?.job ?? null;
}

/** Entrega os dias lidos de uma conta (mesmo limite de ~3 MB). */
export async function resultadoLeitura(coletaId: string, r: ResultadoLeitura): Promise<void> {
  await post(
    `/api/marketing/conferencia-shopee/agent/leituras/${encodeURIComponent(coletaId)}/resultado`,
    { status: r.status, erro: r.erro, ...r.dados },
    120_000
  );
}
