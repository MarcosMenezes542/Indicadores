# Sistema de Gestão de Frotas

Sistema web para controle da frota (viaturas/VTR): **check list pelo celular**, **KM rodado**,
**manutenções preventivas e corretivas** e **pop-up de alerta** quando um veículo precisa de manutenção.

Os dados ficam **salvos localmente** em um arquivo SQLite (`dados/frota.db`) na máquina/servidor da empresa.
Supervisores e vigilantes acessam pelo **navegador do celular**, sem instalar nada.

## Funcionalidades

| Módulo | O que faz |
|---|---|
| **Check list (celular)** | Vigilante escolhe a VTR, informa KM do odômetro, combustível, marca cada item como OK / Problema / N/A, anexa fotos. Saída e retorno de turno. |
| **Corretiva automática** | Qualquer item marcado como "Problema" abre automaticamente uma **manutenção corretiva** e gera alerta para o supervisor. |
| **KM rodado** | Cada check list atualiza o KM do veículo. Bloqueia KM menor que o anterior e pede confirmação em saltos acima de 5.000 km. Relatório por período. |
| **Preventiva** | Cada veículo tem planos (troca de óleo, filtros, pneus, freios, correia...) com intervalo em **km e/ou dias**. O que vencer primeiro dispara o alerta. |
| **Alertas (pop-up)** | Ao entrar no sistema (e a cada 5 min), supervisores/admin veem um pop-up com preventivas **vencidas**, **próximas** e **corretivas pendentes**. O vigilante recebe pop-up ao escolher uma VTR com pendência. |
| **Manutenções** | Registro com oficina, custo, KM e status (Aberta / Em andamento / Concluída). Ao concluir uma preventiva, a contagem é reiniciada. |
| **Relatórios** | KM rodado, custos preventiva/corretiva, custo por km — exporta CSV (abre no Excel). |
| **Abastecimentos (celular)** | Supervisor e vigilante registram cada abastecimento pelo celular: VTR, data, KM, litros, preço do litro (o valor total é calculado automaticamente), combustível e posto. Bloqueia KM menor que o anterior. |
| **Supervisor responsável** | Cada veículo tem um supervisor responsável; os gastos de combustível e manutenção entram na conta dele. |
| **Relatórios → Custos detalhados (só administrador)** | Gráficos e totais por mês, veículo e supervisor: gasto, litros, km rodado, custo por km, consumo (km/l) e preço médio do litro, com comparação ao período anterior, filtros e exportação para Excel. |
| **Cadastros (administrador)** | Aba única com: **usuários** (perfil, matrícula, telefone, senha, ativar/desativar), **perfis de acesso** (o que supervisor e vigilante podem fazer: abastecimentos, acesso pelo computador, ver valores), **veículos**, **tipos de manutenção** (preventivos com intervalo em km/dias e corretivos, com opção de aplicar à frota toda), **oficinas e postos**, **tipos de combustível** e **itens do check list**. |
| **Localização GPS** | Cada check list registra onde o celular estava (latitude/longitude e precisão), com mapa e link para o Google Maps. Pode ser opcional ou obrigatório (Configurações). |
| **Uso em rua (4G)** | Rascunho do check list salvo no celular (não perde nada se o sinal cair), aviso de sem internet e fotos reduzidas automaticamente. |
| **Backup** | Automático 1x por dia (banco + fotos) em `dados/backups` (mantém 60), **cópia extra automática em outro disco/HD externo/pendrive**, botão de backup manual e botão **📤 Exportar backups** para pendrive/HD externo. |

### Menu lateral (sem itens repetidos)

| Quem | Menu |
|---|---|
| Administrador (e perfis que veem valores) | **Painel** (tela inicial) · Frota: Veículos, Check lists, Manutenções, Abastecimentos · Gestão: Relatórios (abas *KM rodado e exportações* e *Custos detalhados*) · Cadastros e configurações |
| Supervisor | Início · Operação: Novo check list, Registrar abastecimento, Check lists · Frota: Veículos, Manutenções · Relatórios |
| Vigilante | Início · Novo check list · Registrar abastecimento · Meus check lists |

Novo check list e novo abastecimento, para o administrador, ficam nos botões "+ Novo" das listas.
Configurações e backup ficam em *Cadastros e configurações*, na aba ⚙.

### Painel (primeiro item do menu lateral)

Visão geral com **indicadores** (gasto total, combustível, manutenção, KM rodado, custo por km, consumo médio,
veículos, check lists, manutenções em aberto e preventivas vencidas) e **gráficos**: gasto e KM por veículo,
KM e gastos por mês, custo por km, litros por veículo, manutenções por tipo de serviço e por situação,
preventivas por veículo, check lists por mês e por veículo e itens com mais problemas.
**Filtros:** veículo e mês.
Visível apenas para perfis com a permissão de valores (administrador, por padrão).

### Alertas de manutenção (pop-up piscando)

- Cada veículo tem planos preventivos (troca de óleo, filtros, pneus…) com intervalo em **KM** e/ou **dias** e a
  **data e KM da última realização** (Veículos → Planos preventivos, ou automaticamente ao concluir a manutenção).
- O **KM informado no check list** (e nos abastecimentos) atualiza o veículo. Quando faltar **300 km** (ou 15 dias)
  para o limite, o serviço vira **próximo**; ao passar, **vencido**. A antecedência é ajustável em Configurações.
- **Pop-up piscando** no canto da tela (laranja = próximo; vermelho = vencido, corretiva ou solicitação) para quem
  recebe alertas; o aviso grande também pisca. Opcional: **aviso do Windows** (botão no pop-up).
- Logo após o check list, o vigilante/supervisor vê um aviso piscando com o que está próximo/vencido daquela
  VTR e um botão **Solicitar** (já preenchido).
- Painel: seção **Alertas de manutenção** no topo, com solicitações, vencidas, corretivas e próximas.

### Solicitação de manutenção (vigilante e supervisor)

No celular, **Solicitar manutenção**: placa do veículo, KM atual, tipo de manutenção desejada (lista de
*Tipos de manutenção*, ou "Outro") e o motivo. O pedido aparece no topo de **Manutenções** (e no aviso de
alertas) para quem cuida da frota, que **aprova** (abre a ordem de manutenção já preenchida) ou **recusa**
com uma resposta. O solicitante acompanha a situação em *Minhas solicitações*. Permissão própria em
*Perfis de acesso* ("Solicitar manutenção").

### Tema claro / escuro

Botão **☾ Tema escuro / ☀ Tema claro** no menu lateral (no celular, o ícone ☀/☾ no topo). Os dois temas usam a
paleta CMSeg (preto, grafite, laranja e branco), incluindo os gráficos. A escolha fica guardada no aparelho;
a impressão sai sempre no fundo branco.

### Excluir registros e impressão

- **Excluir (somente administrador):** botão 🗑 em check list (apaga também itens e fotos), manutenção,
  abastecimento, usuário e veículo. Sempre pede confirmação. Para veículo é preciso digitar a placa, e todo o
  histórico dele é apagado (prefira status *Inativo* se ele só saiu da frota). Usuários com registros não são
  excluídos, para não perder o histórico: desmarque *Usuário ativo*.
- **Imprimir:** permissão própria em *Perfis de acesso*. Vigilante e supervisor vêm **sem** impressão: o botão
  some e a impressão pelo navegador sai em branco com o aviso "Impressão não permitida".

### Perfis de acesso
O sistema vem com três perfis: **Administrador** (acesso total, inclusive Cadastros e Configurações), **Supervisor** e **Vigilante**.
Em **Cadastros → Perfis de acesso** o administrador pode **criar novos perfis** (ex.: Gestor de frota, Financeiro, Motorista),
copiando as permissões de um perfil existente, e ligar/desligar para cada perfil:

| Permissão | Padrão Supervisor | Padrão Vigilante |
|---|---|---|
| Fazer check list da VTR | ✅ | ✅ |
| Registrar abastecimentos | ✅ | ✅ |
| Acessar pelo computador ou tablet | — | — |
| Ver registros de toda a equipe | ✅ | — |
| Receber alertas de manutenção | ✅ | — |
| Relatório de KM rodado | ✅ | — |
| Ver valores (R$), gráficos e painel de gestão | — | — |
| Pode ser responsável por veículos | ✅ | — |
| Consultar veículos | ✅ | — |
| Cadastrar e editar veículos | — | — |
| Abrir e atualizar manutenções | ✅ | — |

Cadastros, Configurações e backup são sempre exclusivos do Administrador. Perfis criados podem ser renomeados e excluídos
(desde que não tenham usuários); os três perfis padrão não podem ser excluídos.

## Onde ficam os dados

**Todos os dados ficam somente no servidor/computador da empresa.** Nenhum banco de dados, foto ou relatório é
guardado em serviço de hospedagem ou nuvem.

| O quê | Onde fica |
|---|---|
| Banco de dados (veículos, check lists, KM, manutenções, usuários) | `dados/frota.db` no servidor |
| Fotos dos check lists | `dados/fotos/` no servidor |
| Backups automáticos (1x por dia) | `dados/backups/` — ou outro disco, configurável em `configuracao.txt` (`FROTA_BACKUP`) |
| Celular do vigilante | Guarda **apenas o rascunho** do check list em preenchimento; é apagado ao enviar (e expira em 24 h) |

- **Túnel (acesso pelo 4G):** só transporta a conexão criptografada entre o celular e o servidor; não armazena dados.
  O sistema envia a instrução *"não guardar em cache"* em todas as páginas, fotos e relatórios.
- **Mapa:** por padrão o sistema **não** envia coordenadas a serviços de mapa (Google/OpenStreetMap) — a localização
  aparece só como números. O administrador pode ligar o mapa em Configurações, ciente de que as coordenadas serão
  enviadas a esses serviços ao visualizar.
- **Sem dependências externas:** telas, fontes, ícones e logo são servidos pelo próprio servidor.
- **Proteção contra perda:** como os dados ficam em uma única máquina, ative a **cópia extra** em outro disco/HD externo
  (*Cadastros e configurações → ⚙ Configurações e backup*) e, periodicamente, use **📤 Exportar backups** para levar
  uma cópia num pendrive/HD guardado em outro local.

## Endereços de acesso (links)

O sistema roda no servidor da empresa, então os links dependem da instalação. Depois de instalado:

| Quem | Aparelho | Endereço |
|---|---|---|
| Administrador | No próprio servidor | `http://localhost:5000` |
| Administrador | Outro PC/tablet na rede da empresa | `http://IP-DO-SERVIDOR:5000` (ex.: `http://192.168.0.10:5000`) |
| Administrador | PC/tablet fora da empresa | Endereço HTTPS do túnel (abaixo) |
| Supervisores e vigilantes | **Somente celular**, de qualquer lugar | Endereço HTTPS do túnel: `https://frota.suaempresa.com.br` (Cloudflare) ou `https://servidor.xxxx.ts.net` (Tailscale) |

O endereço HTTPS é criado ao configurar o túnel — veja [ACESSO_REMOTO.md](ACESSO_REMOTO.md).

### Link pronto para a equipe (Cadastros → 📱 Acesso pelo celular)

Depois do túnel configurado, o sistema **detecta o link sozinho** e a página mostra:

- **QR Code** para apontar a câmera do celular, **Copiar link** e **mensagem pronta para o WhatsApp** (grupo da equipe);
- botões de **WhatsApp por usuário** (usa o telefone do cadastro);
- **cartaz para imprimir** com logo, QR Code e passo a passo (para a portaria/base).

Ao **criar um usuário** ou **trocar a senha** dele, aparece a mensagem pronta com link, usuário e senha inicial
para enviar pelo WhatsApp. A senha aparece **só nesse momento** (não fica guardada). Se usar outro endereço
(ex.: domínio próprio), informe-o em *Avançado* na mesma página.

**Restrição por aparelho:** supervisores e vigilantes só conseguem entrar pelo **celular**; computador e tablet
são bloqueados para eles e liberados apenas para administradores (pode ser desligado em Configurações).
A identificação é feita pelo navegador do aparelho: impede o uso no dia a dia, mas não é uma barreira
contra quem altera o navegador de propósito.

## Instalação no servidor (Windows 10/11 64 bits)

1. Execute **`CMSeg-Frota-Setup.exe`** e clique em **Instalar** (se o Windows mostrar "O Windows protegeu o
   computador", clique em *Mais informações → Executar assim mesmo*).
2. O instalador faz tudo sozinho: instala o Python (se faltar), os componentes, configura o início automático com o
   Windows, firewall, energia e backup em 2º disco (se houver), e **localiza e mantém os dados já registrados**
   (com backup antes de qualquer troca).
3. Na tela final, marque **"Configurar agora o acesso pelos celulares"** para criar o link HTTPS (Tailscale).

Depois de instalado:
- **Área de Trabalho:** atalho **CMSeg Frota** — abre o sistema em janela própria, como um aplicativo.
- **Menu Iniciar → CMSeg Frota:** o sistema, *Configurar acesso pelos celulares*, *Endereços de acesso*,
  *Diagnóstico*, *Manter ativo com a tampa fechada*, *Redefinir senha do administrador*, *Parar o sistema*, *Iniciar o sistema*, *Pasta de dados e backups* e *Desinstalar*.
- Aparece em **Configurações do Windows → Aplicativos instalados** como "CMSeg Frota".
- **Atualizar:** execute o `CMSeg-Frota-Setup.exe` da nova versão — dados e configurações são mantidos.
- **Desinstalar:** pergunta se deve apagar os dados (padrão: **manter**).
- Registros: `C:\CMSegFrota\dados\sistema.log` e `%TEMP%\cmseg_frota_instalacao.log`.

**Gerar o instalador** (para desenvolvedores, em Linux com `makensis`): `setup/gerar_instalador.sh` →
`setup/build/CMSeg-Frota-Setup.exe`.

## Edição para clientes (Sistema de Frota — sem a marca CMSeg)

Versão genérica para instalar em outras empresas. Cada cliente usa o seu próprio computador/servidor: os dados ficam
**somente na máquina do cliente** (nada em nuvem ou hospedagem) e os dados de uma empresa nunca vão para outra.

- Instalador: **`Sistema-Frota-Setup.exe`** → instala em `C:\SistemaFrota`, endereço **http://localhost:5001**
  (a versão CMSeg continua em `C:\CMSegFrota`, porta 5000 — as duas podem ficar no mesmo computador sem interferir).
- **Primeiro acesso (assistente):** ao abrir o sistema **no próprio computador** onde foi instalado, um assistente pede
  os dados da empresa (razão social, nome, CNPJ, endereço, telefone, e-mail), o **logo**, o ícone (opcional), as **cores**
  (sugeridas a partir do logo), cria o **administrador** (sem senha padrão) e define os alertas. Pelo celular ou pela
  rede o assistente não abre — só no computador do sistema.
- Depois: **Cadastros → 🏢 Identidade da empresa** para trocar logo, cores e dados (aparecem no menu, login,
  cabeçalho das impressões, ícone do celular).
- Rodapé e instalador mostram apenas **"Sistema de Frota"** (sem o nome CMSeg).
- Link dos celulares (Tailscale Funnel) usa a porta **8443** (`https://computador.xxx.ts.net:8443`), para não
  conflitar com a versão CMSeg.
- Gerar: `setup/gerar_instalador.sh clientes` → `setup/build/Sistema-Frota-Setup.exe`. A pasta do sistema recebe o
  arquivo `edicao.txt` com `clientes`, que ativa esta edição (para testes: variável `FROTA_EDICAO=clientes`).

### Execução manual (testes)
`iniciar_windows.bat` (ou `./iniciar_linux.sh`) liga o sistema sem instalar como serviço.

### Acesso na rede local da empresa
- Quem estiver na **mesma rede (Wi-Fi) do servidor** pode abrir `http://IP-DO-SERVIDOR:5000`.
- No Windows, libere a porta no firewall (PowerShell como administrador):
  ```
  New-NetFirewallRule -DisplayName "Sistema de Frotas" -Direction Inbound -Protocol TCP -LocalPort 5000 -Action Allow
  ```
- Fixe o IP do servidor (IP estático ou reserva DHCP no roteador) para o endereço não mudar.
- No celular, use "Adicionar à tela inicial" para o sistema virar um ícone como um aplicativo.

### Acesso de outros locais (4G / outras redes) — IMPORTANTE
Supervisores e vigilantes em outros locais acessam por um **endereço HTTPS fixo** criado por um túnel seguro
(Cloudflare Tunnel ou Tailscale Funnel), **sem abrir portas no roteador** e com os dados continuando no servidor da empresa.
**Passo a passo completo em [ACESSO_REMOTO.md](ACESSO_REMOTO.md).**

### Iniciar automaticamente com o Windows
Já configurado pelo instalador: o sistema inicia sozinho quando o servidor liga, mesmo sem ninguém logado,
e é reiniciado automaticamente se parar.

## Configurações úteis
Em **Configurações** (admin):
- Nome da empresa;
- Antecedência dos alertas (padrão: **1.000 km** ou **15 dias** antes do vencimento);
- Lista de itens do check list (um por linha);
- Backup manual e download dos backups.

Em **Veículos → Planos preventivos**, ajuste para cada VTR os intervalos e quando cada serviço foi feito pela última vez.
**Importante:** ao cadastrar um veículo, informe a data/KM real da última troca de óleo e demais serviços, para os alertas ficarem corretos.

Configurações do servidor (pasta dos dados, pasta dos backups, porta) ficam no arquivo **`configuracao.txt`** — basta tirar o `#` da linha desejada e reiniciar o sistema.

## Levar o sistema para outra máquina (instalador com os dados)
Em *Cadastros e configurações → ⚙ Configurações e backup → 🚚 Levar o sistema para outra máquina*, o administrador
escolhe o pendrive/HD externo e define uma senha. O sistema gera **um único arquivo**
`CMSeg-Frota-Instalador-com-dados-AAAAMMDD_HHMM.exe` = instalador + dados (banco, fotos, usuários e senhas)
**criptografados com AES-256** (chave derivada da senha com scrypt). Na máquina nova, basta executar esse arquivo:
ele instala o sistema e abre uma janela pedindo a senha para restaurar os dados (5 tentativas).
- Se a máquina nova já tiver cadastros, eles são guardados em `dados-anterior-AAAAMMDD_HHMMSS` (nada é apagado).
- O destino da cópia extra de backup é zerado (cada máquina tem seus discos): configure-o de novo.
- Requer a versão 2.2.4+ instalada na máquina de origem (o instalador guarda uma cópia de si em `C:\CMSegFrota`).
- O arquivo leva os dados do momento em que foi gerado: depois disso, não lance mais nada na máquina antiga.

## Notebook como servidor (tampa fechada)
O instalador ajusta a energia do Windows para o sistema continuar acessível pelos celulares **mesmo com a tampa fechada**,
na tomada ou na bateria: fechar a tampa = *Nada a fazer*, sem suspensão/hibernação por tempo parado, placa de rede sem
economia de energia. A tela apaga sozinha (10 min na tomada / 5 min na bateria) e pede a senha do Windows ao voltar —
para bloquear na hora, use **Windows + L**. Com a bateria crítica, o Windows hiberna/desliga com segurança (protege o banco);
ao religar, o sistema volta sozinho. Para reaplicar: Menu Iniciar → CMSeg Frota → *Manter ativo com a tampa fechada*.

## Backup e segurança dos dados
- Todos os dados ficam em `dados/` (banco `frota.db`, fotos em `dados/fotos`, backups em `dados/backups`).
- Copie a pasta `dados/` periodicamente para outro disco, pendrive ou nuvem da empresa.
- **Cópia extra automática:** em *⚙ Configurações e backup*, escolha outro disco, HD externo ou pendrive. Todo backup
  (diário ou manual) é copiado também para `<disco>\CMSeg-Frota-Backup` (banco + fotos). Se o disco estiver desconectado,
  o sistema tenta de novo a cada 30 minutos e mostra um aviso no Painel.
- **📤 Exportar backups:** copia a pasta de backups inteira (todas as cópias do banco + fotos) para um pendrive/HD externo,
  na pasta `CMSeg-Frota-Backup-Exportado-AAAAMMDD_HHMM`, com um `LEIA-ME.txt` explicando como restaurar.
  Antes de copiar, um backup novo é feito.
- Para restaurar: Menu Iniciar → CMSeg Frota → *Parar o sistema*; renomeie `dados/frota.db` para `frota-antigo.db`;
  copie o backup desejado com o nome `frota.db` e as fotos para `dados/fotos`; depois *Iniciar o sistema*.
