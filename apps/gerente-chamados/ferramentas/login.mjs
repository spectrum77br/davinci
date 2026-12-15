// Refaz o login da loja no perfil do AdsPower que o gerente de chamados acabou de abrir.
// Marco, 15/12/2026: "daria pra ele logar nas contas pegando os dados da loja no davinci" /
// "Sim, faz". Quem chama é o `login_loja.py` (nunca o agente direto):
//
//   node login.mjs <perfil> olhar        → o que a página de login mostra (sem digitar nada)
//   node login.mjs <perfil> preencher    ← stdin: {"usuario","senha","hosts":[…]}
//
// Regras que este arquivo garante:
//   - o usuário e a senha chegam pela entrada padrão e NUNCA saem daqui: não vão para a
//     saída, para arquivo, nem para o print (qualquer texto que sai passa por `limpo`);
//   - só digita em página cujo host está na lista `hosts` (a da plataforma); confere de novo
//     antes da senha, porque a página pode ter ido para outro site;
//   - CAPTCHA, quebra-cabeça ou código de verificação: para e devolve o nome do que apareceu.
//     Não tenta passar, não pede código de novo, não clica em "reenviar";
//   - só mexe em perfil que o gerente abriu (a mesma lista `estado/perfis-abertos.json` do
//     `tela.mjs`); uma tentativa só, sem repetir a senha se a loja recusar.
//
// Saída: UMA linha de JSON. `resultado` do `preencher`: entrou | pede_codigo | captcha |
// recusou | sem_campo | host_fora | nao_sei | erro.
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const require = createRequire(path.join(process.env.PUPPETEER_DIR || path.join(process.cwd(), "node_modules"), "/"));
const BASE = process.env.ADSPOWER_API_BASE || "http://local.adspower.net:50325";
const [perfil, modo] = process.argv.slice(2);
const PASTA = process.env.DAVINCI_CEREBRO_DIR || process.cwd();
const ABERTOS = path.join(PASTA, "estado", "perfis-abertos.json");
const ABA = path.join(PASTA, "tmp", `.aba-${perfil}`);
const FOTO = path.join(PASTA, "tmp", `login-${perfil}.png`);
const espera = (ms) => new Promise((ok) => setTimeout(ok, ms));

let segredos = [];
const limpo = (o) => {
  let s = typeof o === "string" ? o : JSON.stringify(o);
  for (const x of segredos) if (x && x.length >= 3) s = s.split(x).join("•••");
  return s;
};
const fim = (o, codigo = 0) => {
  console.log(limpo(o));
  setTimeout(() => process.exit(codigo), 300);
};

// Endereço em que a loja fica enquanto a sessão não existe (o mesmo do `entrar.py`).
const LOGIN = /\/login|\/signin|\/sign-in|\/ap\/signin|\/account\/login|\/jms\/[^/]+\/lgz|accounts\.shopee|\/authentication|\/passport|\/verify|\/2fa|\/otp|\/challenge/i;

const hostDe = (u) => {
  try {
    return new URL(u).hostname.toLowerCase();
  } catch {
    return "";
  }
};
const hostServe = (host, lista) => (lista || []).some((s) => host === s || host.endsWith(`.${s}`));

// Roda NA PÁGINA. Cópia do `captchaNaPagina` do tela.mjs da IA de Chamado (manter igual).
function captchaNaPagina() {
  const vis = (e) => {
    const b = e.getBoundingClientRect();
    const s = getComputedStyle(e);
    if (b.width < 30 || b.height < 30 || b.bottom <= 0 || b.right <= 0) return false;
    if (s.visibility === "hidden" || s.display === "none" || Number(s.opacity) === 0) return false;
    return e.checkVisibility ? e.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) : true;
  };
  const frames = [...document.querySelectorAll("iframe")].filter(vis);
  const src = (f) => f.src || "";
  const desafio = /recaptcha\/(api2|enterprise)\/bframe|hcaptcha\.com\/.*(challenge|frame=challenge)|challenges\.cloudflare\.com|geetest|arkoselabs|funcaptcha/;
  if (frames.some((f) => desafio.test(src(f)) && f.getBoundingClientRect().height > 100)) return "desafio";
  if (
    frames.some(
      (f) =>
        (/recaptcha\/(api2|enterprise)\/anchor/.test(src(f)) && !/size=invisible/.test(src(f)) && !f.closest(".grecaptcha-badge")) ||
        /hcaptcha\.com\/.*frame=checkbox/.test(src(f)),
    )
  )
    return "caixa";
  const t = document.body.innerText || "";
  const frase = [
    /n[ãa]o sou (um )?rob[ôo]/i,
    /i'?m not a robot/i,
    /arraste o controle deslizante/i,
    /deslize para completar/i,
    /slide to complete the puzzle/i,
    /complete o quebra-cabe[çc]a/i,
    /arraste para completar/i,
    /verifique para continuar/i,
  ].find((re) => re.test(t));
  return frase ? `texto: ${t.match(frase)[0]}` : null;
}

// Roda NA PÁGINA (e em cada quadro): as caixas de um formulário de login.
// `marcar` = põe data-gc-login="usuario"/"senha" nas duas escolhidas. Nunca lê o valor de caixa.
function caixasDeLogin(marcar) {
  const vis = (e) => {
    const b = e.getBoundingClientRect();
    const s = getComputedStyle(e);
    return b.width > 8 && b.height > 8 && s.visibility !== "hidden" && s.display !== "none" && !e.disabled;
  };
  const todas = [];
  const anda = (raiz) => {
    for (const e of raiz.querySelectorAll("input")) todas.push(e);
    for (const e of raiz.querySelectorAll("*")) if (e.shadowRoot) anda(e.shadowRoot);
  };
  anda(document);
  const tipo = (e) => (e.getAttribute("type") || "text").toLowerCase();
  const pista = (e) =>
    [e.name, e.id, e.getAttribute("autocomplete"), e.placeholder, e.getAttribute("aria-label")]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
  const visiveis = todas.filter(vis);
  const senhas = visiveis.filter((e) => tipo(e) === "password");
  const textos = visiveis.filter((e) => ["text", "email", "tel", "number"].includes(tipo(e)) && !e.readOnly);
  const eCodigo = (e) =>
    /one-time|otp|verif|c[oó]digo|\bcode\b|captcha|token/.test(pista(e)) || (e.maxLength > 0 && e.maxLength <= 8);
  const eBusca = (e) => /search|busca|pesquis|procur/.test(pista(e)) || tipo(e) === "search";
  const codigos = textos.filter(eCodigo);
  const candidatos = textos.filter((e) => !eCodigo(e) && !eBusca(e));
  const senha = senhas[0] || null;
  let usuario = null;
  if (senha) {
    // a última caixa de texto que vem ANTES da senha na página
    usuario = candidatos.filter((e) => senha.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_PRECEDING).pop() || null;
  } else {
    usuario =
      candidatos.find((e) => /user|login|e-?mail|phone|telefone|celular|conta|account|mobile/.test(pista(e))) ||
      (candidatos.length === 1 ? candidatos[0] : null);
  }
  if (marcar) {
    for (const e of todas) e.removeAttribute("data-gc-login");
    if (usuario) usuario.setAttribute("data-gc-login", "usuario");
    if (senha) senha.setAttribute("data-gc-login", "senha");
  }
  const texto = (document.body.innerText || "").slice(0, 20000);
  return {
    senha: Boolean(senha),
    usuario: Boolean(usuario),
    codigo:
      codigos.length > 0 ||
      /c[oó]digo de verifica|verification code|enviamos um c[oó]digo|c[oó]digo enviado|digite o c[oó]digo|insira o c[oó]digo|enter the code|verifica[cç][aã]o em duas|two-step|2-step|autentica[cç][aã]o de dois/i.test(texto),
    recusa: /senha (incorreta|inv[aá]lida|errada)|incorrect password|wrong password|usu[aá]rio ou senha|conta ou senha|login ou senha|dados incorretos|credenciais inv[aá]lidas|password is incorrect|n[aã]o confere/i.test(texto),
    caixas: visiveis.slice(0, 12).map((e) => `${tipo(e)}: ${pista(e).slice(0, 60)}`),
  };
}

// Roda NA PÁGINA: devolve a caixa marcada, entrando no shadow DOM.
function caixaMarcada(qual) {
  const anda = (raiz) => {
    for (const e of raiz.querySelectorAll("*")) {
      if (e.getAttribute("data-gc-login") === qual) return e;
      const r = e.shadowRoot && anda(e.shadowRoot);
      if (r) return r;
    }
    return null;
  };
  return anda(document);
}

async function sessao() {
  let lista = {};
  try {
    lista = JSON.parse(fs.readFileSync(ABERTOS, "utf8"));
  } catch {
    /* sem lista: nenhum perfil aberto por mim */
  }
  const meu = lista[perfil];
  if (!meu) throw new Error("este perfil não foi aberto pelo gerente nesta rodada (abra com entrar.py)");
  await espera(1200); // limite da API local do AdsPower: ~1 chamada/s
  const r = await (await fetch(`${BASE}/api/v1/browser/active?user_id=${perfil}`)).json();
  const d = r?.data || {};
  const mesma = meu.porta && d.debug_port ? String(meu.porta) === String(d.debug_port) : meu.ws === d.ws?.puppeteer;
  if (d.status !== "Active" || !mesma) throw new Error("PERFIL EM USO ou fechado: a sessão não é a que o gerente abriu");
  return d.ws.puppeteer;
}

async function conectar(url) {
  const puppeteer = require("puppeteer-core");
  if (!/\/session\/?$/.test(url)) {
    try {
      return await puppeteer.connect({ browserWSEndpoint: url, defaultViewport: null });
    } catch {
      /* não é Chrome: tenta o BiDi (FlowerBrowser) */
    }
  }
  return puppeteer.connect({ browserWSEndpoint: url, defaultViewport: null, protocol: "webDriverBiDi" });
}

// O quadro (a página ou um iframe dela) que tem o formulário de login.
async function quadroDoLogin(page, marcar) {
  let melhor = null;
  for (const q of [page.mainFrame(), ...page.frames().filter((f) => f !== page.mainFrame())]) {
    const c = await q.evaluate(caixasDeLogin, marcar).catch(() => null);
    if (!c) continue;
    const r = { quadro: q, host: hostDe(q.url()) || hostDe(page.url()), ...c };
    if (c.senha) return r;
    if (!melhor || (c.usuario && !melhor.usuario)) melhor = r;
  }
  return melhor || { quadro: page.mainFrame(), host: hostDe(page.url()), senha: false, usuario: false, codigo: false, recusa: false, caixas: [] };
}

async function digitar(page, quadro, qual, texto) {
  const h = (await quadro.evaluateHandle(caixaMarcada, qual)).asElement();
  if (!h) throw new Error(`não achei a caixa de ${qual}`);
  await h.evaluate((e) => e.scrollIntoView({ block: "center", behavior: "instant" }));
  const b = await h.boundingBox();
  if (!b) throw new Error(`a caixa de ${qual} não tem posição na tela`);
  await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
  await h.evaluate((e) => {
    if (e.getRootNode().activeElement !== e) e.focus();
    e.select?.();
  });
  await page.keyboard.press("Backspace");
  await page.keyboard.type(texto, { delay: 35 });
  // confere pelo TAMANHO (o valor não sai da página). A caixa do usuário pode pôr máscara
  // (telefone com espaço ou traço): ali basta não ter ficado vazia.
  const n = await h.evaluate((e) => (e.value || "").length);
  if (qual === "senha" ? n !== texto.length : n === 0)
    throw new Error(`a caixa de ${qual} ficou com ${n} caracteres depois de digitar ${texto.length}`);
}

async function estado(page) {
  const captcha = await page.evaluate(captchaNaPagina).catch(() => null);
  const f = await quadroDoLogin(page, false);
  return { captcha, ...f, endereco: page.url(), naLogin: LOGIN.test(page.url()) };
}

const resumo = (e) => ({
  host: e.host,
  endereco: e.endereco.split("?")[0].slice(0, 160),
  captcha: e.captcha,
  tem_senha: e.senha,
  tem_usuario: e.usuario,
  pede_codigo: e.codigo,
  caixas: e.caixas,
});

let browser;
try {
  if (!perfil || !["olhar", "preencher"].includes(modo)) throw new Error("uso: login.mjs <perfil> olhar|preencher");
  let dados = {};
  if (modo === "preencher") {
    dados = JSON.parse(fs.readFileSync(0, "utf8"));
    segredos = [dados.senha, dados.usuario].filter(Boolean);
    if (!dados.usuario || !dados.senha || !Array.isArray(dados.hosts) || !dados.hosts.length)
      throw new Error("entrada incompleta (usuario, senha, hosts)");
  }
  browser = await conectar(await sessao());
  const paginas = (await browser.pages()).filter((p) => !/^(chrome|moz)-extension:/.test(p.url()));
  let n = fs.existsSync(ABA) ? Number(fs.readFileSync(ABA, "utf8")) : -1;
  if (!(n >= 0 && n < paginas.length)) n = paginas.length - 1;
  const page = paginas[n];
  if (!page) throw new Error("o perfil não tem aba aberta");

  let e = await estado(page);
  if (modo === "olhar") {
    await browser.disconnect();
    fim({ ok: true, ...resumo(e) });
  } else {
    let digitouSenha = false;
    const sair = async (resultado, mais = {}) => {
      if (resultado === "captcha") await page.bringToFront().catch(() => {});
      // Print para quem for olhar (pessoa ou agente). Depois de digitar a senha, não sai print
      // se alguma caixa que não é de senha tiver um valor do tamanho dela (olho de "mostrar
      // senha" ligado). Só o TAMANHO vai para a página, nunca a senha.
      let foto = null;
      const aVista = digitouSenha
        ? await page
            .evaluate(
              (n) => [...document.querySelectorAll("input")].some((i) => i.type !== "password" && (i.value || "").length === n),
              dados.senha.length,
            )
            .catch(() => true)
        : false;
      if (!aVista) {
        fs.mkdirSync(path.dirname(FOTO), { recursive: true });
        // com a janela escondida o print pode demorar: não segura a resposta por mais de 15 s
        await Promise.race([page.screenshot({ path: FOTO }).then(() => (foto = FOTO)).catch(() => {}), espera(15000)]);
      }
      const agora = await estado(page).catch(() => e);
      await browser.disconnect();
      fim({ resultado, ...resumo(agora), ...(foto ? { foto } : {}), ...mais }, resultado === "entrou" ? 0 : 2);
    };

    if (e.captcha) await sair("captcha");
    else if (!hostServe(e.host, dados.hosts)) await sair("host_fora");
    else if (!e.senha && !e.usuario) await sair(e.codigo ? "pede_codigo" : "sem_campo");
    else {
      e = await quadroDoLogin(page, true); // marca as caixas
      if (e.usuario) await digitar(page, e.quadro, "usuario", dados.usuario);
      if (!e.senha) {
        // login em dois passos: usuário, Enter, e a senha aparece na tela seguinte
        await page.keyboard.press("Enter");
        for (let i = 0; i < 12 && !e.senha; i++) {
          await espera(1000);
          const c = await page.evaluate(captchaNaPagina).catch(() => null);
          if (c) {
            e = { ...e, captcha: c };
            break;
          }
          e = await quadroDoLogin(page, true);
        }
      }
      if (e.captcha) await sair("captcha");
      else if (!e.senha) await sair(e.codigo ? "pede_codigo" : "sem_campo", { passo: "depois do usuário" });
      else if (!hostServe(e.host, dados.hosts)) await sair("host_fora", { passo: "antes da senha" });
      else {
        digitouSenha = true;
        await digitar(page, e.quadro, "senha", dados.senha);
        await page.keyboard.press("Enter");
        // Espera a loja responder: até 25 s, olhando de segundo em segundo. "Entrou" só vale
        // depois de 3 olhadas seguidas fora do login (a página troca mais de uma vez).
        let resultado = "nao_sei";
        let fora = 0;
        for (let i = 0; i < 25; i++) {
          await espera(1000);
          const s = await estado(page).catch(() => null);
          if (!s) continue; // a página está trocando
          if (s.captcha) resultado = "captcha";
          else if (s.codigo && !s.senha) resultado = "pede_codigo";
          else if (s.senha && s.recusa) resultado = "recusou";
          if (resultado !== "nao_sei") break;
          fora = !s.senha && !s.usuario && !s.naLogin ? fora + 1 : 0;
          if (fora >= 3) {
            resultado = "entrou";
            break;
          }
        }
        await sair(resultado);
      }
    }
  }
} catch (err) {
  try {
    await browser?.disconnect();
  } catch {
    /* já caiu */
  }
  fim({ resultado: "erro", ok: false, detalhe: String(err?.message || err).slice(0, 300) }, 2);
}
