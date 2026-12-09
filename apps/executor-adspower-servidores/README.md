# Servidores novos do AdsPower

Quando alguém cria um perfil no AdsPower, ele precisa estar em **Cadastros › Contas servidor**
para aparecer em "selecione um servidor disponível" (Empresas › nova conta). Este serviço faz isso
sozinho (pedido do dono em 09/12/2026: "para quando cair aparecer lá").

Roda neste Mac porque a API do AdsPower só responde na máquina onde ele está aberto. A cada
2 minutos ele lê a lista de perfis do AdsPower e manda ao DaVinci
(`POST /api/agent/adspower/servidores-novos`, com o mesmo token do serviço do IP). Quem decide o
que entra é o DaVinci.

## O que entra

Perfil criado a partir de 09/12/2026, que ainda não tem cadastro, fora dos grupos
**Contabilidade** (perfis do robô do A Receber) e **Administrativo**. Entra como servidor ativo,
com o número do perfil no Código e o `k1...` no rótulo, igual ao cadastro feito à mão.

## O que ele nunca faz

- Não muda nada no AdsPower: só lê a lista.
- Não manda proxy (IP, usuário ou senha) ao DaVinci: só número, `k1...`, nome, grupo e data.
- Não apaga nem muda cadastro. Servidor que uma pessoa apagou não volta.
- Não cadastra perfil antigo (os sem cadastro de antes de 09/12/2026 ficam como estão).
- Não cadastra se o número já está em Cadastros com outro perfil (o número do AdsPower muda):
  avisa no log com "NÃO cadastrado" para uma pessoa olhar.

## Instalar, parar, testar

```bash
./instalar.sh        # instala e liga (pode repetir)
./desinstalar.sh     # para; nada muda
/usr/bin/python3 adspower_servidores_sync.py --simular   # mostra o que entraria, sem gravar
/usr/bin/python3 -m unittest -v test_adspower_servidores_sync
```

Log: `~/DaVinci/executor-adspower-servidores/logs/servico.log`.
