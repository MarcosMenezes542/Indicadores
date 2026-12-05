# Acesso pela internet (supervisores e vigilantes em outros locais)

O sistema e os dados continuam **no servidor da empresa**. Para os celulares acessarem de qualquer lugar
(4G, Wi-Fi de outro posto, etc.) usamos um **túnel seguro**: um pequeno programa no servidor cria uma
conexão de saída até um serviço de túnel, que entrega um **endereço HTTPS fixo** para os celulares.

Vantagens:
- **Não precisa abrir porta no roteador** nem ter IP fixo (funciona inclusive com a internet de operadoras que usam CGNAT).
- Conexão **criptografada (HTTPS)** — senhas e dados não trafegam abertos.
- Os celulares não instalam nada: só abrem o endereço no navegador (e podem "Adicionar à tela inicial").
- Se a internet do servidor cair, o sistema continua funcionando na rede local; o acesso externo volta sozinho quando a internet volta.

```
 Celular (4G)  ──HTTPS──►  Cloudflare ou Tailscale  ◄──túnel──  Servidor da empresa (app + banco de dados)
```

**Os dados continuam armazenados somente no servidor da empresa.** O serviço de túnel apenas transporta a conexão;
não guarda banco de dados, fotos nem relatórios.

> **Mais fácil:** use **Menu Iniciar → CMSeg Frota → Configurar acesso pelos celulares** (ou marque a opção na
> tela final do instalador): a Opção B (Tailscale) é configurada automaticamente e o link é copiado.
> Os passos abaixo são para quem preferir configurar manualmente.

Escolha **uma** das opções abaixo. Diferença importante sobre privacidade:

| | Tailscale Funnel | Cloudflare Tunnel |
|---|---|---|
| Criptografia | **Ponta a ponta**: o HTTPS é aberto só no servidor da empresa; a Tailscale não consegue ler o conteúdo | O HTTPS é aberto nos servidores da Cloudflare e recriptografado até o servidor; a Cloudflare tecnicamente vê o conteúdo em trânsito (não armazena) |
| Domínio próprio | Não precisa (`...ts.net`) | Precisa (ex.: `frota.cmseg.com.br`) |
| Custo | Gratuito | Gratuito + domínio |

Se a prioridade é que **nenhum terceiro tenha acesso ao conteúdo**, prefira a **Opção B (Tailscale Funnel)**.

---

## Opção A — Cloudflare Tunnel (endereço com domínio próprio)

**Custo:** gratuito. Só precisa de um **domínio próprio** (ex.: `suaempresa.com.br`, cerca de R$ 40/ano no registro.br).
Se a empresa já tem site/domínio, dá para usar um subdomínio como `frota.suaempresa.com.br`.

1. Crie uma conta gratuita em https://dash.cloudflare.com e adicione o domínio
   (a Cloudflare indica os *nameservers* para trocar no registro.br).
2. No painel, vá em **Zero Trust → Networks → Tunnels → Create a tunnel**, escolha **Cloudflared** e dê um nome (ex.: `frota`).
3. Escolha **Windows** e copie o comando de instalação mostrado (algo como `cloudflared.exe service install eyJ...`).
   Baixe o `cloudflared` pelo link da própria página, abra o Prompt de Comando **como administrador** e cole o comando.
   Ele fica instalado como **serviço do Windows** e liga sozinho com o computador.
4. Na etapa de rota/hostname público (*Public Hostname*), configure:
   - Subdomain: `frota` · Domain: `suaempresa.com.br`
   - Service: **HTTP** · URL: `localhost:5000`
5. Pronto: o endereço para os celulares é **https://frota.suaempresa.com.br**

**Proteção extra (opcional):** em *Zero Trust → Access → Applications* é possível exigir um código enviado por
e-mail antes de abrir o sistema, ou limitar o acesso ao Brasil.

---

## Opção B — Tailscale Funnel (sem domínio, gratuito, criptografia ponta a ponta)

**Custo:** gratuito. Não precisa comprar domínio. O endereço fica no formato
`https://nome-do-servidor.nome-aleatorio.ts.net`.

1. Instale o Tailscale no servidor: https://tailscale.com/download (crie a conta da empresa e faça login).
2. Abra o Prompt de Comando **como administrador** e execute:
   ```
   tailscale funnel --bg 5000
   ```
   Na primeira vez ele mostra um link para **habilitar o HTTPS/Funnel** na conta — abra, autorize e execute de novo.
3. O comando mostra o endereço público (`https://....ts.net`). Esse é o endereço dos celulares.
   O `--bg` faz o túnel continuar ativo mesmo após reiniciar o computador.

Para conferir: `tailscale funnel status`. Para desligar: `tailscale funnel --https=443 off`.

---

## Depois de configurar o túnel

1. **Deixe o servidor sempre ligado** (desative suspensão/hibernação nas opções de energia do Windows).
2. O instalador já deixa o sistema iniciando sozinho com o Windows.
3. Teste do celular **com o Wi-Fi desligado** (só 4G): abra o endereço HTTPS e faça login.
4. Envie o endereço aos supervisores e vigilantes e peça para tocarem em **⋮ → Adicionar à tela inicial**.

## Segurança já embutida no sistema
- Cada pessoa tem login e senha próprios (mínimo 8 caracteres); troca obrigatória no primeiro acesso.
- **5 senhas erradas seguidas bloqueiam o login por 15 minutos** (contra tentativas de adivinhação).
- Cookie de sessão protegido (Secure/HttpOnly) quando acessado por HTTPS; sessão expira em 12 horas.
- Vigilante vê apenas os próprios check lists; telas de gestão só para supervisor/administrador.
- Desative imediatamente o usuário de quem sair da empresa (**Usuários → desmarcar "Ativo"**).

## Pensado para o uso em rua (4G)
- **Rascunho automático:** o check list vai sendo salvo no próprio celular enquanto é preenchido.
  Se o sinal cair ou a página fechar, ao abrir de novo aparece *"Recuperamos um check list que não foi enviado"*.
- **Aviso de sem internet:** o sistema avisa quando o celular está sem conexão e não deixa perder o preenchimento.
- **Fotos reduzidas** automaticamente antes do envio (economia de dados e envio mais rápido).

## Localização GPS do check list
- O celular registra a localização no momento do check list (latitude, longitude e precisão em metros).
- Na primeira vez, o navegador pergunta **"Permitir que o site acesse sua localização?"** — oriente a equipe a tocar em **Permitir**.
- O GPS do celular precisa estar ligado. A localização **só funciona pelo endereço HTTPS** (túnel); pela rede local (`http://`) ela não é capturada.
- Em **Configurações** o administrador escolhe se a localização é **obrigatória** (sem ela o check list não é enviado)
  ou **opcional** (registra quando disponível e anota o motivo quando não houver, ex.: "Usuário não permitiu a localização").
- O local aparece no check list (coordenadas e precisão), na lista de check lists (📍), na lista de veículos
  (último local registrado) e no relatório CSV.
- Por padrão **nenhuma coordenada é enviada a serviços de mapa**. Se quiser ver o mapa dentro do sistema, ligue
  "Mostrar mapa" em Configurações (as coordenadas passam a ser enviadas ao OpenStreetMap/Google Maps ao visualizar).

## Opcional: só acesso pelo túnel
Se não quiser acesso direto pela rede local, inicie com a variável `FROTA_HOST=127.0.0.1`
— assim o sistema só aceita conexões vindas do próprio servidor (o túnel).
