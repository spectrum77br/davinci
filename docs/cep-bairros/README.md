# Bairro pelo CEP (IBGE)

`apps/api/app/erp_local/cep_bairros.tsv.gz` traz uma linha por CEP: CEP, código IBGE da cidade e
bairro. Vem do Cadastro Nacional de Endereços para Fins Estatísticos do Censo 2022 (CNEFE, dado
público do IBGE). Para cada CEP, o bairro é a localidade da maioria dos endereços do Censo nele. Só
entram os CEPs em que essa localidade reúne a parte mínima dos endereços (`PARTE`, padrão 0,9).
CEPs que cobrem uma cidade inteira ficam de fora.

`apps/api/app/erp_local/cep_cidades.tsv.gz` (08/12/2026) traz os CEPs que ficaram de fora dessa
primeira tabela: CEP e código IBGE da cidade, onde a mesma parte mínima dos endereços do CEP está
numa cidade só. É o caso do CEP geral de uma cidade pequena ou de um distrito: não tem um bairro
só, mas tem uma cidade só. São 170.342 dos 170.381 CEPs que ficaram de fora (0,46 MB).

**Uso no ERP:** completar o bairro quando a loja não manda nenhum. Hoje isso acontece na Amazon pelo
UpSeller (`upseller_import._neighborhood_from_cep`). O bairro do CEP só entra se o CEP for da mesma
cidade do comprador e nunca substitui o que o comprador escreveu. O CEP do comprador não sai do ERP:
a tabela é lida em memória.

**Cidade pelo CEP** (`cep_bairros.city`, usada em `channel_recipients._finish`): quando a loja manda
um distrito no campo cidade (Mercado Livre: "Monte Verde" para um CEP de Camanducaia/MG), o nome
não está na lista oficial de municípios e a leitura do comprador parava em "município sem código
oficial". O CEP diz o município: primeiro a tabela de bairros, depois a de cidades, e por último,
para um CEP que o Censo não viu, a cidade dos dois CEPs vizinhos (nas duas tabelas juntas) quando
os dois lados concordam. Só vale município da UF que a loja mandou. Entre duas cidades ninguém
chuta: a leitura continua parada com o motivo.

Conferido contra o município de 6.090 CEPs das notas emitidas de 24/10 a 08/12/2026: tabela de
bairros 3.019 certos e 1 errado (outra UF, recusado); tabela de cidades 2.365 certos e 2 errados
(duas cidades de Mato Grosso que o Censo gravou com o CEP da cidade seguinte); vizinhos 508 certos
e 2 errados; 193 sem resposta.

**Remontar** (cerca de 3,7 GB baixados do IBGE, um estado por vez; cada zip é lido sem descompactar
e apagado em seguida):

```bash
sh docs/cep-bairros/baixar_e_montar.sh /caminho/para/uma/pasta/vazia
```

Fonte: <https://ftp.ibge.gov.br/Cadastro_Nacional_de_Enderecos_para_Fins_Estatisticos/Censo_Demografico_2022/Arquivos_CNEFE/CSV/UF/>
