'use strict';
// Título limpo (Produtos 2, 30/11/2026): a Cor e o AVULSO/SALVADO deixam de depender do título e
// passam a morar nos campos do DaVinci (Cor e Condição de Cadastros › Produtos). O nome guardado no ERP
// e no Bling NÃO muda — o Bling continua mandando no nome; isto é só como a tela escreve a Descrição.
// tituloLimpo(nome, corNome, condicoesNomes) → {texto, tirouCor, tirouCondicao}. Função pura (não lê a
// tela nem o state), usada pela lista de Produtos (product-list.js, catalog.js) e pela aba Produto x
// Anúncio (produto-anuncio.js). Só tira do título o que o campo JÁ guarda — nunca esconde informação:
//  a) do FIM saem as palavras SALVADO e AVARIADO (repetidas também) só com a condição Salvado marcada;
//     sem ela ficam onde estavam, e o parêntese final (o do fornecedor) fica no fim.
//     M-462 (04/12/2026): não existe mais produto avulso — o AVULSO do fim sai sempre, com qualquer
//     condição ou sem nenhuma (dg1000.pi "Uranyx C2 4+256 Roxo AVULSO" → "Uranyx C2 4+256");
//  b) a cor sai só com o campo Cor preenchido E o texto do título dizendo essa MESMA cor (sem acento,
//     sem diferenciar maiúsculas, aceitando o feminino: Branca = Branco, Cinza Escura = Cinza Escuro).
//     Onde está a cor: depois do último " - " da parte antes do primeiro " + "; só quando essa parte
//     não tem " - " nenhum, a(s) última(s) palavra(s) dela. Com traço, o texto depois dele tem de ser a
//     cor inteira: "Relógio Y - Preto Dourado" com Cor = Dourado fica como está (tirar só o fim deixava
//     a tela dizendo "Preto"). "Lote ABS zABS-03 - 2 Mala 28 + …" e "… micras - 3kg" não têm cor ali;
//  c) o que vem depois do " + " (os acessórios do kit) fica;
//  d) nada tirado = o nome igualzinho (nem os espaços mudam).
// A regra de leitura é a do leitor conferido contra os 2.374 produtos ativos em 30/11; a última palavra
// só sem traço é mais estrita que a dele e, nesses 2.374 títulos, dá o mesmo resultado.
// Modelo da mala (30/11/2026): tituloLimpo(nome, corNome, condicoesNomes, china) — o 4º argumento,
// OPCIONAL, são os dados da China do produto ({modelo, cor, fornecedor}, os da Importação que o DaVinci
// devolve). Com ele, a mesma regra vale para o parêntese do fornecedor, o do fim do título, com as
// partes separadas por " - ": "(DT - DTLG014 - DT17)". Sai só a parte que o campo JÁ guarda:
//  e) o modelo da China e a cor da China, comparados sem acento, maiúsculas, espaços e hífens
//     ("DTLG014" = "DT-LG014", "PPDT804" = "PP-DT804", "Grey Blue" = "grey blue"). A parte tem de ser o
//     campo INTEIRO: "Champagn" não é "champagne" e fica. Só o modelo vale também quando o título o
//     escreve sem a sigla do fornecedor, que já é a primeira parte: "(DT - XS5426 - DT14)" com o
//     modelo "DT-XS5426" (DT + XS5426);
//  f) a sigla do fornecedor, quando é a PRIMEIRA parte, o nome do fornecedor começa por ela (DT de
//     DT Luggage, OM de Omaska) e o modelo ou a cor saiu;
//  g) sobrou alguma parte, o parêntese fica só com ela: "(OM - PPB810 - Black - Premium - Extensiva /
//     Roda Removivel)" → "(Premium - Extensiva / Roda Removivel)"; não sobrou nada, o parêntese sai.
// Sem o 4º argumento (ou sem modelo e cor nele) o resultado é o de sempre, e quem não o passa não muda.
// A resposta ganha `tirouChina`.
// Apelidos da cor (01/12/2026, pedido do dono): o título do Bling às vezes escreve a cor com outro nome
// que o campo Cor — "Tiffany" com a Cor "Azul Tiffany" (Listrada M1) e "Bordo"/"Bordô" com a Cor
// "Burgundy" (Sorriso M6, Chanfrada M3). Com o campo nessa cor, o apelido também sai do título, pela mesma
// regra b (depois do traço é o texto inteiro; sem traço, a(s) última(s) palavra(s)). Só nesse sentido e
// só esses pares: o campo já guarda a cor, nada se esconde; "Verde Tiffany" continua não sendo "Azul
// Tiffany", e a Cor "Tiffany" (se um dia existir) não tira "Azul Tiffany" do título.
const tituloNorm=v=>String(v??'').normalize('NFD').replace(/[̀-ͯ]/g,'').toLowerCase().replace(/\s+/g,' ').trim();
// As palavras que a condição tira do título (a chave é o nome dela, sem acento e minúsculo); AVULSO sai sempre.
const TITULO_CONDICOES={salvado:['SALVADO','AVARIADO']};
// Chave = a Cor do campo; valores = os outros nomes que o título usa; os dois sem acento e minúsculos.
const TITULO_COR_APELIDOS={'azul tiffany':['tiffany'],burgundy:['bordo']};
const TITULO_COND_FIM=/\s+(AVULSO|SALVADO|AVARIADO)$/i,TITULO_PAREN_FIM=/\s*\([^()]*\)$/;
// Para comparar uma parte do parêntese com o campo: tituloNorm sem espaços e sem hífens.
const tituloChave=v=>tituloNorm(v).replace(/[\s-]+/g,'');
// O parêntese do fornecedor sem o que os dados da China já guardam (regras e–g): o texto novo — '' quando
// não sobra parte nenhuma — ou null quando nada sai (o parêntese fica igualzinho).
function tituloParenChina(paren,china){
 const modelo=tituloChave(china?.modelo),cor=tituloChave(china?.cor),fornecedor=tituloChave(china?.fornecedor);
 const partes=paren.slice(1,-1).split(' - ').map(x=>x.trim()),fica=partes.map(()=>true);
 const sigla=tituloChave(partes[0]),temSigla=sigla.length>1&&fornecedor.startsWith(sigla);
 let tirou=false;
 for(const [campo,comSigla] of [[modelo,temSigla],[cor,false]]){
  const i=campo?partes.findIndex((x,n)=>fica[n]&&(tituloChave(x)===campo||comSigla&&n>0&&sigla+tituloChave(x)===campo)):-1;
  if(i>=0){fica[i]=false;tirou=true;}
 }
 if(!tirou)return null;
 if(fica[0]&&temSigla)fica[0]=false;
 const sobra=partes.filter((_,n)=>fica[n]);
 return sobra.length?`(${sobra.join(' - ')})`:'';
}
// "Branca" é Branco e "Cinza Escura" é Cinza Escuro: palavra a palavra, igual ou com o "a" do feminino
// no lugar do "o" final. Cores diferentes ("Azul" × "Azul Escuro", "Rosa" × "Rose Gold") nunca casam.
function tituloMesmaCor(texto,cor){
 const a=tituloNorm(texto).split(' '),b=tituloNorm(cor).split(' ');
 return !!b[0]&&a.length===b.length&&a.every((w,i)=>w===b[i]||(w.length>1&&w.endsWith('a')&&b[i].endsWith('o')&&w.slice(0,-1)===b[i].slice(0,-1)));
}
function tituloLimpoBase(nome,corNome,condicoesNomes,china){
 const original=String(nome??''),igual={texto:original,tirouCor:false,tirouCondicao:false,tirouChina:false};
 const cor=tituloNorm(corNome),marcadas=new Set((Array.isArray(condicoesNomes)?condicoesNomes:[]).map(tituloNorm));
 const tira=new Set(['AVULSO',...Object.keys(TITULO_CONDICOES).filter(k=>marcadas.has(k)).flatMap(k=>TITULO_CONDICOES[k])]);
 const comChina=!!china&&typeof china==='object'&&!!(tituloChave(china.modelo)||tituloChave(china.cor));
 let t=original.replace(/\s+/g,' ').trim(),tirouCor=false,tirouCondicao=false,tirouChina=false,paren=false;
 // O fim do título, de trás para a frente: as palavras de condição ("… (fornecedor) AVULSO SALVADO" ou
 // "… AVULSO (fornecedor)") e UM parêntese. `fim` guarda, na ordem do título, o que volta para o fim.
 const fim=[];
 for(;;){
  let m=TITULO_COND_FIM.exec(t);
  if(m){if(tira.has(m[1].toUpperCase()))tirouCondicao=true;else fim.unshift(m[1]);t=t.slice(0,m.index);continue;}
  m=paren?null:TITULO_PAREN_FIM.exec(t);
  if(m){
   paren=true;let texto=m[0].trim();
   const semChina=comChina?tituloParenChina(texto,china):null;
   if(semChina!==null){tirouChina=true;texto=semChina;}
   if(texto)fim.unshift(texto);
   t=t.slice(0,m.index);continue;
  }
  break;
 }
 if(cor){
  const mais=t.indexOf(' + '),principal=mais<0?t:t.slice(0,mais),resto=mais<0?'':t.slice(mais),traco=principal.lastIndexOf(' - ');
  let sem=null;
  // A cor do campo e os apelidos dela (TITULO_COR_APELIDOS), cada um com o próprio número de palavras.
  const cores=[cor,...(TITULO_COR_APELIDOS[cor]??[])];
  // Com " - " na parte principal a cor é o texto INTEIRO depois do último traço, ou não há cor a tirar
  // (título de duas cores, tamanho, "2 Mala 28"); a última palavra só vale para o título sem traço.
  if(traco>=0){if(cores.some(c=>tituloMesmaCor(principal.slice(traco+3),c)))sem=principal.slice(0,traco);}
  else{
   const palavras=principal.split(' ');
   for(const c of cores){
    const n=c.split(' ').length;
    if(palavras.length>n&&tituloMesmaCor(palavras.slice(-n).join(' '),c)){sem=palavras.slice(0,-n).join(' ').replace(/[\s-]+$/,'');break;}
   }
  }
  if(sem!==null&&sem.trim()){t=sem.trimEnd()+resto;tirouCor=true;}
 }
 if(!tirouCor&&!tirouCondicao&&!tirouChina||!t.trim())return igual;
 return {texto:[t.trim(),...fim].join(' '),tirouCor,tirouCondicao,tirouChina};
}

// M-515 (06/12/2026, pedido do dono, Prévia 100): a Descrição das malas sem o Produto modelo e sem o parêntese do
// fabricante — o Produto modelo e o Produto modelo fabricante já guardam isso. SÓ no Centro de custo Mala; os outros
// centros (e quem não passa o 5º argumento) ficam como hoje. O Nome não muda (nota, busca e pedidos usam o Nome).
// tituloLimpo(nome, corNome, condicoesNomes, china, produto) — `produto` = {modelo, centro, composto}: o Produto
// modelo (o nome, "P2 Arco"), o Centro de custo que vale no produto e se ele é kit (Formato Composto). Na mala:
//  0) ANTES da regra de hoje: sai a palavra solta "dt" (fora de parêntese) e um "tamanho N" repetido no fim do nome
//     ("…(LAP-DT2588 - Black - Trava Tripla) tamanho 20"), para o parêntese e a cor saírem pela regra de hoje;
//  1) DEPOIS dela: saem as palavras do Produto modelo (fora de parêntese), palavra inteira, sem diferenciar
//     maiúscula e acento, em qualquer ordem ("P2 Arco" tira "Arco" e "P2"; "sinal P8" sai). Sem Produto modelo, nada;
//  2) cada parêntese sai inteiro, menos as características (TITULO_MALA_CARACTERISTICAS, as partes separadas por
//     " - "): "(Premium - Extensiva / Roda Removivel)" → "(Premium)"; "(LAP-DT2588 - Black - Trava Tripla)" →
//     "(Trava Tripla)"; "(Champagn)" e "(DT - PPDT804 - DT07)" somem;
//  3) kit (composto) cuja Descrição começa por "Mala tamanho" com número com ponto (14.24): "Mala" vira "Kit Malas";
//  4) espaços repetidos viram um. "Polegadas" e "+ Acessórios" ficam.
// Sobrou nada: a Descrição de hoje (nunca vazia). A resposta ganha `tirouMala` (true = a regra da mala mudou algo).
const TITULO_MALA_CARACTERISTICAS=['premium','trava tripla','trava dupla','duplo'];
const TITULO_MALA_DT=/\([^()]*\)|(^|\s)dt(?=\s|$)/gi,TITULO_MALA_TAMANHO_FIM=/\s+tamanho\s+([0-9]+(?:\.[0-9]+)*)\s*$/i;
const TITULO_MALA_PECAS=/\([^()]*\)|[^\s()]+/g,TITULO_MALA_KIT=/^Mala(\s+tamanho\s+[0-9]+(?:\.[0-9]+)+)(?=\s|$)/i;
const tituloDaMala=produto=>!!produto&&typeof produto==='object'&&tituloNorm(produto.centro)==='mala';
// Passo 0.
function tituloMalaAntes(nome){
 const t=nome.replace(TITULO_MALA_DT,(m,antes)=>m.startsWith('(')?m:antes),m=TITULO_MALA_TAMANHO_FIM.exec(t);
 return m&&new RegExp(`(^|\\s)tamanho\\s+${m[1].replace(/\./g,'\\.')}(?=\\s|$)`,'i').test(t.slice(0,m.index))?t.slice(0,m.index):t;
}
// Passos 1 a 4, sobre a Descrição de hoje.
function tituloMalaDepois(texto,produto){
 const palavras=new Set(tituloNorm(produto.modelo).split(' ').filter(Boolean));
 const t=texto.replace(TITULO_MALA_PECAS,m=>{
  if(!m.startsWith('('))return palavras.has(tituloNorm(m))?'':m;
  const fica=m.slice(1,-1).split(' - ').map(x=>x.trim()).filter(x=>TITULO_MALA_CARACTERISTICAS.includes(tituloNorm(x)));
  return fica.length?`(${fica.join(' - ')})`:'';
 }).replace(/\s+/g,' ').trim();
 return produto.composto?t.replace(TITULO_MALA_KIT,'Kit Malas$1'):t;
}
function tituloLimpo(nome,corNome,condicoesNomes,china,produto){
 const hoje={...tituloLimpoBase(nome,corNome,condicoesNomes,china),tirouMala:false};
 if(!tituloDaMala(produto))return hoje;
 const original=String(nome??''),antes=tituloMalaAntes(original);
 const base=antes===original?hoje:tituloLimpoBase(antes,corNome,condicoesNomes,china);
 const texto=tituloMalaDepois(base.texto,produto);
 return texto&&texto!==hoje.texto?{...base,texto,tirouMala:true}:hoje;
}
