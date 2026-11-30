'use strict';
// Título limpo (Produtos 2, 30/11/2026): a Cor e o AVULSO/SALVADO deixam de depender do título e
// passam a morar nos campos do DaVinci (Cor e Condição de Cadastros › Produtos). O nome guardado no ERP
// e no Bling NÃO muda — o Bling continua mandando no nome; isto é só como a tela escreve a Descrição.
// tituloLimpo(nome, corNome, condicoesNomes) → {texto, tirouCor, tirouCondicao}. Função pura (não lê a
// tela nem o state), usada pela lista de Produtos (product-list.js, catalog.js) e pela aba Produto x
// Anúncio (produto-anuncio.js). Só tira do título o que o campo JÁ guarda — nunca esconde informação:
//  a) do FIM saem as palavras AVULSO e SALVADO/AVARIADO (repetidas também) só das condições que o
//     produto tem marcadas (Avulso → AVULSO; Salvado → SALVADO e AVARIADO). A palavra de uma condição
//     que não está marcada fica onde estava, e o parêntese final (o do fornecedor) fica no fim;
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
const tituloNorm=v=>String(v??'').normalize('NFD').replace(/[̀-ͯ]/g,'').toLowerCase().replace(/\s+/g,' ').trim();
// As palavras que cada condição tira do título (a chave é o nome da condição, sem acento e minúsculo).
const TITULO_CONDICOES={avulso:['AVULSO'],salvado:['SALVADO','AVARIADO']};
const TITULO_COND_FIM=/\s+(AVULSO|SALVADO|AVARIADO)$/i,TITULO_PAREN_FIM=/\s*\([^()]*\)$/;
// "Branca" é Branco e "Cinza Escura" é Cinza Escuro: palavra a palavra, igual ou com o "a" do feminino
// no lugar do "o" final. Cores diferentes ("Azul" × "Azul Escuro", "Rosa" × "Rose Gold") nunca casam.
function tituloMesmaCor(texto,cor){
 const a=tituloNorm(texto).split(' '),b=tituloNorm(cor).split(' ');
 return !!b[0]&&a.length===b.length&&a.every((w,i)=>w===b[i]||(w.length>1&&w.endsWith('a')&&b[i].endsWith('o')&&w.slice(0,-1)===b[i].slice(0,-1)));
}
function tituloLimpo(nome,corNome,condicoesNomes){
 const original=String(nome??''),igual={texto:original,tirouCor:false,tirouCondicao:false};
 const cor=tituloNorm(corNome),marcadas=new Set((Array.isArray(condicoesNomes)?condicoesNomes:[]).map(tituloNorm));
 const tira=new Set(Object.keys(TITULO_CONDICOES).filter(k=>marcadas.has(k)).flatMap(k=>TITULO_CONDICOES[k]));
 if(!cor&&!tira.size)return igual;
 let t=original.replace(/\s+/g,' ').trim(),tirouCor=false,tirouCondicao=false,paren=false;
 // O fim do título, de trás para a frente: as palavras de condição ("… (fornecedor) AVULSO SALVADO" ou
 // "… AVULSO (fornecedor)") e UM parêntese. `fim` guarda, na ordem do título, o que volta para o fim.
 const fim=[];
 for(;;){
  let m=TITULO_COND_FIM.exec(t);
  if(m){if(tira.has(m[1].toUpperCase()))tirouCondicao=true;else fim.unshift(m[1]);t=t.slice(0,m.index);continue;}
  m=paren?null:TITULO_PAREN_FIM.exec(t);
  if(m){paren=true;fim.unshift(m[0].trim());t=t.slice(0,m.index);continue;}
  break;
 }
 if(cor){
  const mais=t.indexOf(' + '),principal=mais<0?t:t.slice(0,mais),resto=mais<0?'':t.slice(mais),traco=principal.lastIndexOf(' - ');
  let sem=null;
  // Com " - " na parte principal a cor é o texto INTEIRO depois do último traço, ou não há cor a tirar
  // (título de duas cores, tamanho, "2 Mala 28"); a última palavra só vale para o título sem traço.
  if(traco>=0){if(tituloMesmaCor(principal.slice(traco+3),cor))sem=principal.slice(0,traco);}
  else{
   const palavras=principal.split(' '),n=cor.split(' ').length;
   if(palavras.length>n&&tituloMesmaCor(palavras.slice(-n).join(' '),cor))sem=palavras.slice(0,-n).join(' ').replace(/[\s-]+$/,'');
  }
  if(sem!==null&&sem.trim()){t=sem.trimEnd()+resto;tirouCor=true;}
 }
 if(!tirouCor&&!tirouCondicao||!t.trim())return igual;
 return {texto:[t.trim(),...fim].join(' '),tirouCor,tirouCondicao};
}
