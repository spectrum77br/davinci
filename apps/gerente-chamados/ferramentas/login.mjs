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
// recusou | sem_campo | usuario_nao_cabe | host_fora | nao_sei | erro.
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
// Saiu do login? Sem caixa de senha e fora de endereço de login. Se sobrou UMA caixa de texto,
// só vale quando a página é outra: a lista de devoluções da Temu tem uma caixa de busca, que a
// leitura toma por "usuário" (15/12/2026, 10:40: a Barbosa entrou e a resposta foi "nao_sei").
const caminho = (u) => {
  try {
    const x = new URL(u);
    return x.host + x.pathname;
  } catch {
    return String(u);
  }
};
const saiuDoLogin = (s, deOnde) => !s.senha && !s.naLogin && (!s.usuario || caminho(s.endereco) !== deOnde);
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
  // A caixa está NA FRENTE (dá para clicar nela) ou tem outra coisa por cima? A Temu mostra o
  // login numa janela por cima de outro formulário igual: a caixa de trás é "visível" mas quem
  // recebe o clique é a janela (15/12/2026: a senha foi parar no formulário de trás).
  // true = na frente; false = coberta; null = fora da janela, não deu para testar.
  const visto = new Map();
  const frente = (e) => {
    if (visto.has(e)) return visto.get(e);
    const meio = () => {
      const q = e.getBoundingClientRect();
      return [q, q.left + q.width / 2, q.top + q.height / 2];
    };
    let [b, x, y] = meio();
    if (!(x >= 0 && y >= 0 && x < innerWidth && y < innerHeight)) {
      e.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
      [b, x, y] = meio();
    }
    let r = null;
    if (x >= 0 && y >= 0 && x < innerWidth && y < innerHeight) {
      let alvo = document.elementFromPoint(x, y);
      while (alvo?.shadowRoot) {
        const dentro = alvo.shadowRoot.elementFromPoint(x, y);
        if (!dentro || dentro === alvo) break;
        alvo = dentro;
      }
      if (alvo === e) r = true;
      else if (alvo) {
        // enfeite do próprio campo por cima da caixa (rótulo flutuante, ícone): pequeno, sem
        // controle dentro e vizinho da caixa. Qualquer outra coisa por cima = coberta.
        const a = alvo.getBoundingClientRect();
        const controle = "input,button,select,textarea,a,[role=button]";
        const enfeite =
          alvo.closest("label")?.control === e ||
          (a.width <= b.width * 1.2 + 40 &&
            a.height <= b.height * 1.5 + 20 &&
            !alvo.matches(controle) &&
            !alvo.querySelector(controle) &&
            Boolean((e.parentElement?.parentElement || e.parentElement)?.contains(alvo)));
        r = Boolean(enfeite);
      }
    }
    visto.set(e, r);
    return r;
  };
  const candidatos = textos.filter((e) => !eCodigo(e) && !eBusca(e) && frente(e) !== false);
  let senha = null;
  let aviso = null;
  // autocomplete="new-password" = cadastro ou troca de senha (a Temu abre assim para quem ela
  // não reconhece, com o login atrás de "Faça login"): ali não se digita a senha da loja.
  const nova = (e) => (e.getAttribute("autocomplete") || "").toLowerCase() === "new-password";
  const deLogin = senhas.filter((e) => !nova(e));
  const naFrente = deLogin.filter((e) => frente(e) === true);
  if (naFrente.length === 1) senha = naFrente[0];
  else if (naFrente.length > 1) {
    // duas à vista: só serve se uma (e só uma) estiver numa janela de diálogo; senha + confirmar
    // senha no mesmo formulário é troca de senha ou cadastro, e ali não se digita nada
    const emJanela = naFrente.filter((e) => e.closest('[role="dialog"],[aria-modal="true"],dialog'));
    if (emJanela.length === 1) senha = emJanela[0];
    else aviso = "mais de uma caixa de senha à vista (troca de senha ou cadastro?)";
  } else if (deLogin.length === 1 && frente(deLogin[0]) === null) senha = deLogin[0];
  else if (deLogin.length) aviso = "a caixa de senha está coberta por outra coisa (janela de idioma, de cookies ou aviso?)";
  else if (senhas.some((e) => frente(e) !== false)) aviso = "a tela na frente é de cadastro ou de troca de senha, não de login";
  else if (senhas.length) aviso = "a caixa de senha está coberta por outra coisa (janela de idioma, de cookies ou aviso?)";
  // O que a caixa do usuário aceita: "telefone", "email", "email_ou_telefone" ou "qualquer"
  // (também nome de usuário). Vale o texto que a pessoa lê (texto de ajuda e rótulo da caixa):
  // "telefone / nome do usuário / e-mail" (Shopee) aceita tudo mesmo numa caixa type=email;
  // "e-mail ou número de telefone" (Temu) não aceita nome de usuário. Sem texto nenhum, vale o
  // type (tel/email). "autocomplete=username" não quer dizer nada.
  const quer = (e) => {
    const raiz = e.getRootNode();
    const rotulos = [...(e.labels || [])].map((l) => l.innerText || "");
    const apontados = (e.getAttribute("aria-labelledby") || "")
      .split(/\s+/)
      .filter(Boolean)
      .map((id) => raiz.getElementById?.(id)?.innerText || "");
    const sobre = (s) => {
      s = s.toLowerCase();
      return {
        fone: /phone|telefone|celular|mobile/.test(s),
        mail: /e-?mail/.test(s),
        nome: /usu[aá]rio|username|user ?name|user ?id|apelido|nickname/.test(s),
      };
    };
    let d = sobre([e.placeholder, e.getAttribute("aria-label"), ...rotulos, ...apontados].filter(Boolean).join(" ").slice(0, 400));
    if (!d.fone && !d.mail && !d.nome) {
      // caixa sem texto próprio: o que o formulário diz logo em volta dela (título, rótulo solto)
      const perto = e.closest("form") || e.parentElement?.parentElement?.parentElement;
      d = sobre((perto?.innerText || "").slice(0, 400));
    }
    if (d.nome) return "qualquer";
    if (d.fone && d.mail) return "email_ou_telefone";
    if (d.fone || (!d.mail && tipo(e) === "tel")) return "telefone";
    if (d.mail || tipo(e) === "email") return "email";
    return "qualquer";
  };
  let usuario = null;
  if (senha) {
    // a última caixa de texto que vem ANTES da senha na página
    usuario = candidatos.filter((e) => senha.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_PRECEDING).pop() || null;
  } else if (!senhas.length) {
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
    pede: usuario ? quer(usuario) : null,
    codigo:
      codigos.length > 0 ||
      // código OU outra verificação que só a pessoa faz (link, SMS, aplicativo, QR, rosto)
      /c[oó]digo de verifica|verification code|enviamos um c[oó]digo|c[oó]digo enviado|digite o c[oó]digo|insira o c[oó]digo|enter the code|verifica[cç][aã]o em duas|two-step|2-step|autentica[cç][aã]o de dois|verifica[cç][aã]o de seguran[cç]a|m[eé]todo de verifica|verifique sua identidade|verificar (por|com|via) (link|e-?mail|sms|whatsapp)|confirme que [eé] voc[eê]|escaneie o c[oó]digo qr/i.test(texto),
    recusa: /senha (incorreta|inv[aá]lida|errada)|incorrect password|wrong password|usu[aá]rio ou senha|conta ou senha|login ou senha|dados incorretos|credenciais inv[aá]lidas|password is incorrect|n[aã]o confere/i.test(texto),
    aviso,
    caixas: visiveis
      .slice(0, 12)
      .map((e) => `${tipo(e)}: ${pista(e).slice(0, 60)}${visto.get(e) === false ? " (coberta)" : e === senha ? " (escolhida)" : ""}`),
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

// Roda NA PÁGINA: marca (data-gc-login="modo") o atalho que troca o login para e-mail ou para
// telefone ("Iniciar sessão com o e-mail", no TikTok Shop). Devolve se achou.
function atalhoDoModo(para) {
  const alvo = para === "email" ? /e-?mail/i : /telefone|celular|phone/i;
  const verbo = /iniciar sess|entrar|login|log in|sign in|usar|use /i;
  const fora = /sms|c[oó]digo|code|esquec|forgot|cadastr|registr|sign up/i;
  for (const e of document.querySelectorAll('[data-gc-login="modo"]')) e.removeAttribute("data-gc-login");
  for (const e of document.querySelectorAll("a, button, span, div, p")) {
    if (e.children.length) continue;
    const s = (e.innerText || "").trim().replace(/\s+/g, " ");
    if (!s || s.length > 60 || !alvo.test(s) || !verbo.test(s) || fora.test(s)) continue;
    const b = e.getBoundingClientRect();
    if (b.width < 8 || b.height < 8) continue;
    const a = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
    if (!a || !(a === e || e.contains(a) || a.contains(e))) continue;
    e.setAttribute("data-gc-login", "modo");
    return true;
  }
  return false;
}

// Tela "como você quer entrar" (Mercado Livre, /login/challenges, 15/12/2026: Senha, Chave de
// acesso, Código QR, Reconhecimento facial, Google Authenticator, SMS, WhatsApp, E-mail). Recebe
// os textos curtos da tela e devolve o índice da opção que é SÓ "Senha"; -1 se não for essa tela.
// Só vale com UMA "Senha" e pelo menos outro método conhecido à vista: "Esqueci minha senha", o
// rótulo da caixa de senha e qualquer método de código ficam de fora (esses são de uma pessoa).
const OUTRO_METODO = /^(sms|whatsapp|e-?mail|c[oó]digo qr|qr code|google authenticator|chave de acesso|passkey|reconhecimento facial)$/;
const opcaoSenha = (textos) => {
  const t = (textos || []).map((x) => String(x || "").trim().replace(/\s+/g, " ").toLowerCase());
  const senhas = t.map((x, i) => (/^(senha|password|contraseña)$/.test(x) ? i : -1)).filter((i) => i >= 0);
  return senhas.length === 1 && t.some((x) => OUTRO_METODO.test(x)) ? senhas[0] : -1;
};

// Roda NA PÁGINA: os textos curtos que estão à vista e na frente (o texto PRÓPRIO de cada
// elemento, sem o dos filhos), cada elemento marcado com data-gc-opcao="<n>".
function textosDaTela() {
  for (const e of document.querySelectorAll("[data-gc-opcao]")) e.removeAttribute("data-gc-opcao");
  const lista = [];
  for (const e of document.querySelectorAll("a, button, span, div, p, li, label, h1, h2, h3, h4, strong, b")) {
    const s = [...e.childNodes]
      .filter((n) => n.nodeType === 3)
      .map((n) => n.textContent)
      .join(" ")
      .trim()
      .replace(/\s+/g, " ");
    if (!s || s.length > 40) continue;
    const b = e.getBoundingClientRect();
    if (b.width < 8 || b.height < 8) continue;
    const a = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
    if (!a || !(a === e || e.contains(a) || a.contains(e))) continue;
    e.setAttribute("data-gc-opcao", String(lista.length));
    lista.push(s);
    if (lista.length >= 200) break;
  }
  return lista;
}

// Roda NA PÁGINA: marca (data-gc-login="enviar") o botão do formulário da caixa `qual`
// ("Continuar", "Entrar", "Fazer login"), para quando o Enter não envia. O texto tem de ser
// SÓ isso: "Entrar com o Google" ou "Fazer login com a conta do TikTok" ficam de fora.
function botaoDeEnviar(qual) {
  const acha = (raiz) => {
    for (const e of raiz.querySelectorAll("*")) {
      if (e.getAttribute("data-gc-login") === qual) return e;
      const r = e.shadowRoot && acha(e.shadowRoot);
      if (r) return r;
    }
    return null;
  };
  const caixa = acha(document);
  if (!caixa) return false;
  // tira a marca de uma chamada anterior (login em dois passos marca dois botões diferentes)
  const desmarca = (raiz) => {
    for (const e of raiz.querySelectorAll("*")) {
      if (e.getAttribute("data-gc-login") === "enviar") e.removeAttribute("data-gc-login");
      if (e.shadowRoot) desmarca(e.shadowRoot);
    }
  };
  desmarca(document);
  const bom = /^(continuar|entrar|fazer login|login|log in|sign in|iniciar sess[aã]o|acessar|avan[cç]ar|pr[oó]ximo|seguinte|next|continue)$/i;
  const texto = (e) => (e.innerText || e.value || e.getAttribute("aria-label") || "").trim().replace(/\s+/g, " ");
  const naFrente = (e) => {
    const b = e.getBoundingClientRect();
    if (b.width < 8 || b.height < 8) return false;
    const a = e.getRootNode().elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
    return Boolean(a && (a === e || e.contains(a)));
  };
  let no = caixa.parentElement ?? caixa.getRootNode().host;
  for (let i = 0; i < 8 && no; i++) {
    const botao = [...no.querySelectorAll('button, [role="button"], input[type="submit"]')].find(
      (b) => !b.disabled && bom.test(texto(b)) && caixa.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING && naFrente(b),
    );
    if (botao) {
      botao.setAttribute("data-gc-login", "enviar");
      return true;
    }
    no = no.parentElement ?? no.getRootNode().host;
  }
  return false;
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

let bidi = false;
async function conectar(url) {
  const puppeteer = require("puppeteer-core");
  if (!/\/session\/?$/.test(url)) {
    try {
      return await puppeteer.connect({ browserWSEndpoint: url, defaultViewport: null });
    } catch {
      /* não é Chrome: tenta o BiDi (FlowerBrowser) */
    }
  }
  bidi = true;
  return puppeteer.connect({ browserWSEndpoint: url, defaultViewport: null, protocol: "webDriverBiDi" });
}

// As abas de verdade, na mesma ordem do `tela.mjs` (cópia do `abas` de lá: manter igual). No
// FlowerBrowser (Firefox/BiDi) o puppeteer devolve como "página" também cada iframe, quase todos
// about:blank. Shopee Oliveira, perfil 94, 15/12/2026 13:46: sem este filtro a página lida foi
// um iframe em branco no lugar do login, e o login foi recusado por `host_fora`.
async function abas(browser) {
  const todas = (await browser.pages()).filter((p) => !/^(chrome|moz)-extension:/.test(p.url()));
  if (!bidi) return todas;
  const topo = await Promise.all(todas.map((p) => p.evaluate(() => window.top === window).catch(() => false)));
  return todas.filter((_p, i) => topo[i]);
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
  return melhor || { quadro: page.mainFrame(), host: hostDe(page.url()), senha: false, usuario: false, pede: null, codigo: false, recusa: false, aviso: null, caixas: [] };
}

async function digitar(page, quadro, qual, texto) {
  const h = (await quadro.evaluateHandle(caixaMarcada, qual)).asElement();
  if (!h) throw new Error(`não achei a caixa de ${qual}`);
  await h.evaluate((e) => e.scrollIntoView({ block: "center", behavior: "instant" }));
  const b = await h.boundingBox();
  if (!b) throw new Error(`a caixa de ${qual} não tem posição na tela`);
  await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
  // O clique tem de ter caído na caixa. Se o foco foi para OUTRO campo, tem coisa por cima dela:
  // para aqui, antes de digitar (forçar o foco é como a senha foi parar no formulário de trás).
  const foco = await h.evaluate((e) => {
    const raiz = e.getRootNode();
    const ativo = raiz.activeElement;
    if (ativo === e) return "ok";
    if (ativo && ativo !== document.body && ativo.matches?.("input,textarea,select,[contenteditable]")) return "outro";
    e.focus(); // o clique caiu num enfeite do campo (rótulo, ícone) que não passa o foco
    return raiz.activeElement === e ? "ok" : "sem";
  });
  if (foco !== "ok") throw new Error(`o clique na caixa de ${qual} não caiu nela (tem outra coisa por cima)`);
  await h.evaluate((e) => e.select?.());
  await page.keyboard.press("Backspace");
  await page.keyboard.type(texto, { delay: 35 });
  // confere pelo TAMANHO (o valor não sai da página). A caixa do usuário pode pôr máscara
  // (telefone com espaço ou traço): ali basta não ter ficado vazia.
  // O erro não diz quantos caracteres: o tamanho da senha também não é para aparecer.
  const n = await h.evaluate((e) => (e.value || "").length);
  if (qual === "senha" ? n !== texto.length : n === 0) throw new Error(`a caixa de ${qual} não ficou com o texto inteiro`);
}

// Clica (com o mouse, como uma pessoa) no que a função de página marcou.
async function clicarMarcado(page, quadro, qual) {
  const h = (await quadro.evaluateHandle(caixaMarcada, qual)).asElement();
  const b = h && (await h.boundingBox());
  if (!b) return false;
  await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
  return true;
}

// E-mail, telefone ou nome de usuário? Só o TIPO sai daqui, nunca o valor.
// A tela é a de escolha do método e tem a opção "Senha"? Só olha, não clica.
async function temEscolhaDeSenha(page) {
  for (const q of [page.mainFrame(), ...page.frames().filter((f) => f !== page.mainFrame())]) {
    const lista = await q.evaluate(textosDaTela).catch(() => null);
    if (lista && opcaoSenha(lista) >= 0) return true;
  }
  return false;
}

// Na tela de escolha do método, clica em "Senha" (uma vez) e espera a caixa de senha, até 10 s.
// Devolve o estado novo, ou null se a tela não é a de escolha (nada foi clicado).
async function escolherSenha(page) {
  for (const q of [page.mainFrame(), ...page.frames().filter((f) => f !== page.mainFrame())]) {
    const lista = await q.evaluate(textosDaTela).catch(() => null);
    const i = lista ? opcaoSenha(lista) : -1;
    if (i < 0) continue;
    const h = await q.$(`[data-gc-opcao="${i}"]`).catch(() => null);
    const b = h && (await h.boundingBox());
    if (!b) return null;
    await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
    let e = null;
    for (let k = 0; k < 10; k++) {
      await espera(1000);
      const c = await page.evaluate(captchaNaPagina).catch(() => null);
      e = await quadroDoLogin(page, true);
      if (c) return { ...e, captcha: c };
      if (e.senha) return e;
    }
    return e;
  }
  return null;
}

const tipoDoLogin = (v) => (/@/.test(v) ? "email" : /^\+?[\d\s().-]{8,}$/.test(v) ? "telefone" : "usuario");

async function estado(page) {
  const captcha = await page.evaluate(captchaNaPagina).catch(() => null);
  const f = await quadroDoLogin(page, false);
  return { captcha, ...f, endereco: page.url(), naLogin: LOGIN.test(page.url()) };
}

// A página de login ainda está montando (Mercado Livre, 15/12/2026: a 1ª leitura veio com
// `caixas: []`): em endereço de login, sem caixa, sem código e sem quebra-cabeça, olha de novo
// de segundo em segundo, até 10 s. Fora do login não espera (a loja está logada).
async function estadoPronto(page) {
  let e = await estado(page);
  for (let i = 0; i < 10 && e.naLogin && !e.senha && !e.usuario && !e.codigo && !e.captcha && !e.aviso; i++) {
    await espera(1000);
    e = await estado(page).catch(() => e);
  }
  // Conta lembrada (Mercado Livre): a página abre direto na escolha do método, sem caixa. Só olha.
  if (e.naLogin && !e.senha && !e.usuario && !e.captcha) e.escolhe_senha = await temEscolhaDeSenha(page);
  return e;
}

const resumo = (e) => ({
  host: e.host,
  endereco: e.endereco.split("?")[0].slice(0, 160),
  captcha: e.captcha,
  tem_senha: e.senha,
  tem_usuario: e.usuario,
  ...(e.pede ? { usuario_pede: e.pede } : {}),
  pede_codigo: e.codigo,
  ...(e.escolhe_senha ? { escolhe_senha: true } : {}),
  ...(e.aviso ? { aviso: e.aviso } : {}),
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
  const paginas = await abas(browser);
  let n = fs.existsSync(ABA) ? Number(fs.readFileSync(ABA, "utf8")) : -1;
  if (!(n >= 0 && n < paginas.length)) n = paginas.length - 1;
  const page = paginas[n];
  if (!page) throw new Error("o perfil não tem aba aberta");

  let e = await estadoPronto(page);
  if (modo === "olhar") {
    await browser.disconnect();
    fim({ ok: true, ...resumo(e) });
  } else {
    let digitouSenha = false;
    let escolheuSenha = false; // clicou em "Senha" na tela de escolha do método
    const sair = async (resultado, mais = {}) => {
      if (resultado === "captcha") await page.bringToFront().catch(() => {});
      // Print para quem for olhar (pessoa ou agente). A foto não pode mostrar a senha (olho de
      // "mostrar senha" ligado) nem contar quantos caracteres ela tem (as bolinhas contam): se
      // a senha ficou na caixa e a loja não entrou, ela é apagada antes; e não sai foto enquanto
      // alguma caixa tiver texto desse tamanho. Só o TAMANHO vai para a página, nunca a senha.
      let foto = null;
      if (digitouSenha && ["nao_sei", "recusou", "sem_campo", "host_fora"].includes(resultado)) {
        const h = (await e.quadro.evaluateHandle(caixaMarcada, "senha").catch(() => null))?.asElement();
        if (h) {
          await h.evaluate((c) => {
            c.focus();
            c.select?.();
          }).catch(() => {});
          await page.keyboard.press("Backspace").catch(() => {});
        }
      }
      const aVista = digitouSenha
        ? await e.quadro
            .evaluate((n) => {
              const todas = [];
              const anda = (raiz) => {
                for (const i of raiz.querySelectorAll("input")) todas.push(i);
                for (const x of raiz.querySelectorAll("*")) if (x.shadowRoot) anda(x.shadowRoot);
              };
              anda(document);
              return todas.some((i) => (i.value || "").length === n || (i.type === "password" && (i.value || "").length > 0));
            }, dados.senha.length)
            .catch(() => true)
        : false;
      if (!aVista) {
        fs.mkdirSync(path.dirname(FOTO), { recursive: true });
        // com a janela escondida o print pode demorar: não segura a resposta por mais de 15 s
        await Promise.race([page.screenshot({ path: FOTO }).then(() => (foto = FOTO)).catch(() => {}), espera(15000)]);
      }
      const agora = await estado(page).catch(() => e);
      await browser.disconnect();
      fim(
        { resultado, ...resumo(agora), ...(foto ? { foto } : {}), ...(escolheuSenha ? { escolheu_senha: true } : {}), ...mais },
        resultado === "entrou" ? 0 : 2,
      );
    };

    // conta lembrada: a loja abre direto na escolha do método, sem caixa nenhuma
    if (!e.captcha && hostServe(e.host, dados.hosts) && !e.senha && !e.usuario) {
      const n = await escolherSenha(page);
      if (n) {
        e = { ...e, ...n };
        escolheuSenha = true;
      }
    }
    if (e.captcha) await sair("captcha");
    else if (!hostServe(e.host, dados.hosts)) await sair("host_fora");
    else if (!e.senha && !e.usuario) await sair(e.codigo ? "pede_codigo" : "sem_campo");
    else {
      e = await quadroDoLogin(page, true); // marca as caixas
      // O login do cadastro cabe na caixa? (TikTok Shop abre pedindo telefone; e-mail fica atrás
      // de "Iniciar sessão com o e-mail".) Se não couber nem trocando o modo, para SEM digitar.
      const tenho = tipoDoLogin(dados.usuario);
      const aceita = { email: ["email"], telefone: ["telefone"], email_ou_telefone: ["email", "telefone"] };
      const cabe = () => !e.usuario || !aceita[e.pede] || aceita[e.pede].includes(tenho);
      if (!cabe() && tenho !== "usuario" && (await e.quadro.evaluate(atalhoDoModo, tenho).catch(() => false))) {
        await clicarMarcado(page, e.quadro, "modo");
        await espera(1500);
        e = await quadroDoLogin(page, true);
      }
      const parou = !cabe();
      if (parou) await sair("usuario_nao_cabe", { cadastro_tem: tenho });
      else if (e.usuario) await digitar(page, e.quadro, "usuario", dados.usuario);
      if (!parou && !e.senha) {
        // login em dois passos: usuário, Enter, e a senha aparece na tela seguinte
        await page.keyboard.press("Enter");
        let clicou = false;
        for (let i = 0; i < 12 && !e.senha; i++) {
          await espera(1000);
          const c = await page.evaluate(captchaNaPagina).catch(() => null);
          if (c) {
            e = { ...e, captcha: c };
            break;
          }
          // o Enter não levou a lugar nenhum em 4 s: clica no botão do formulário, uma vez
          if (i >= 4 && !clicou) {
            clicou = true;
            if (await e.quadro.evaluate(botaoDeEnviar, "usuario").catch(() => false)) await clicarMarcado(page, e.quadro, "enviar");
          }
          e = await quadroDoLogin(page, true);
        }
      }
      // Mercado Livre: depois do e-mail vem a escolha do método; "Senha" é uma das opções
      if (!parou && !e.captcha && !e.senha && hostServe(hostDe(page.url()), dados.hosts)) {
        const n = await escolherSenha(page);
        if (n) {
          e = n;
          escolheuSenha = true;
        }
      }
      if (parou) {
        /* já saiu: o login do cadastro não cabe na caixa */
      } else if (e.captcha) await sair("captcha");
      else if (!e.senha) await sair(e.codigo ? "pede_codigo" : "sem_campo", { passo: "depois do usuário" });
      else if (!hostServe(e.host, dados.hosts)) await sair("host_fora", { passo: "antes da senha" });
      else {
        digitouSenha = true;
        const deOnde = caminho(page.url());
        await digitar(page, e.quadro, "senha", dados.senha);
        await page.keyboard.press("Enter");
        // Espera a loja responder: até 25 s, olhando de segundo em segundo. "Entrou" só vale
        // depois de 3 olhadas seguidas fora do login (a página troca mais de uma vez).
        let resultado = "nao_sei";
        let fora = 0;
        let clicou = false;
        for (let i = 0; i < 25; i++) {
          await espera(1000);
          const s = await estado(page).catch(() => null);
          if (!s) continue; // a página está trocando
          if (s.captcha) resultado = "captcha";
          else if (s.codigo && !s.senha) resultado = "pede_codigo";
          else if (s.senha && s.recusa) resultado = "recusou";
          if (resultado !== "nao_sei") break;
          // 5 s e a mesma tela de senha, sem recusa: o Enter não enviou (Temu, 15/12/2026).
          // Clica no botão do formulário ("Continuar"), uma vez só.
          if (i >= 4 && !clicou && s.senha) {
            clicou = true;
            if (await e.quadro.evaluate(botaoDeEnviar, "senha").catch(() => false)) await clicarMarcado(page, e.quadro, "enviar");
            continue;
          }
          fora = saiuDoLogin(s, deOnde) ? fora + 1 : 0;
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
