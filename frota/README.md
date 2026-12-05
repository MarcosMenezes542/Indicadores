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
| **Usuários e perfis** | Administrador, Supervisor e Vigilante. |
| **Localização GPS** | Cada check list registra onde o celular estava (latitude/longitude e precisão), com mapa e link para o Google Maps. Pode ser opcional ou obrigatório (Configurações). |
| **Uso em rua (4G)** | Rascunho do check list salvo no celular (não perde nada se o sinal cair), aviso de sem internet e fotos reduzidas automaticamente. |
| **Backup** | Automático 1x por dia em `dados/backups` (mantém 60) e botão de backup manual. |

### Perfis
- **Vigilante**: faz check list e vê apenas os próprios check lists.
- **Supervisor**: tudo do vigilante + veículos, manutenções, alertas e relatórios.
- **Administrador**: tudo + cadastro de veículos, planos preventivos, usuários e configurações.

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
- **Proteção contra perda:** como os dados ficam em uma única máquina, mantenha o backup em **outro disco físico**
  (`FROTA_BACKUP` em `configuracao.txt`) e, periodicamente, uma cópia em HD externo/pendrive guardado em outro local.

## Endereços de acesso (links)

O sistema roda no servidor da empresa, então os links dependem da instalação. Depois de instalado:

| Quem | Aparelho | Endereço |
|---|---|---|
| Administrador | No próprio servidor | `http://localhost:5000` |
| Administrador | Outro PC/tablet na rede da empresa | `http://IP-DO-SERVIDOR:5000` (ex.: `http://192.168.0.10:5000`) |
| Administrador | PC/tablet fora da empresa | Endereço HTTPS do túnel (abaixo) |
| Supervisores e vigilantes | **Somente celular**, de qualquer lugar | Endereço HTTPS do túnel: `https://frota.suaempresa.com.br` (Cloudflare) ou `https://servidor.xxxx.ts.net` (Tailscale) |

O endereço HTTPS é criado ao configurar o túnel — veja [ACESSO_REMOTO.md](ACESSO_REMOTO.md).

**Restrição por aparelho:** supervisores e vigilantes só conseguem entrar pelo **celular**; computador e tablet
são bloqueados para eles e liberados apenas para administradores (pode ser desligado em Configurações).
A identificação é feita pelo navegador do aparelho: impede o uso no dia a dia, mas não é uma barreira
contra quem altera o navegador de propósito.

## Instalação no servidor (Windows 10/11) — automática

1. Baixe o sistema e **descompacte** o ZIP. (Se o Windows avisar sobre arquivo da internet, clique com o botão direito
   no ZIP → Propriedades → marque **Desbloquear** → OK, antes de descompactar.)
2. Abra a pasta `frota` e dê **dois cliques em `INSTALAR.bat`**. Aceite a permissão de administrador.
3. Responda às poucas perguntas (todas têm resposta padrão — basta ENTER). O instalador faz sozinho:

| Etapa | O que faz |
|---|---|
| 1. Cópia | Instala em `C:\CMSegFrota` (fora do OneDrive, para os dados não irem à nuvem) |
| 2. Python | Instala o Python 3.12 se não houver |
| 3. Componentes | Instala Flask/Waitress |
| 4. Backup | Se houver um 2º disco, oferece guardar os backups nele |
| 5. Servidor | Firewall, desativa suspensão na tomada, **inicia junto com o Windows** (mesmo sem ninguém logado) e reinicia sozinho se cair |
| 6. Celulares | Instala o Tailscale e cria o **link HTTPS** dos celulares (você só faz o login na conta) |
| 7. Atalhos | Atalho **"CMSeg Frota"** e arquivo **"CMSeg Frota - Links.txt"** com todos os endereços na Área de Trabalho |

4. Ao final o navegador abre o sistema. Primeiro acesso: usuário **`admin`**, senha **`admin123`** (o sistema obriga a trocar).

**Atualizar o sistema:** baixe a nova versão e rode o `INSTALAR.bat` dela — os dados e configurações são mantidos.
**Trocar de máquina:** instale na nova máquina e copie a pasta `C:\CMSegFrota\dados` da antiga (com o sistema parado).
**Esqueceu a senha do admin:** `RESETAR-SENHA.bat` (no servidor) volta para `admin` / `admin123`.
**Problemas:** `DIAGNOSTICO.bat` gera um relatório na Área de Trabalho.
**Desinstalar:** `DESINSTALAR.bat` (mantém os dados, a menos que você digite APAGAR).
**Registro de funcionamento:** `C:\CMSegFrota\dados\sistema.log` · Registro da instalação: `%TEMP%\cmseg_frota_instalacao.log`.

### Instalação manual (alternativa / Linux)
`iniciar_windows.bat` (ou `./iniciar_linux.sh`) liga o sistema sem instalar como serviço — útil para um teste rápido.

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
Já configurado pelo `INSTALAR.bat`: o sistema inicia sozinho quando o servidor liga, mesmo sem ninguém logado,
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

## Backup e segurança dos dados
- Todos os dados ficam em `dados/` (banco `frota.db`, fotos em `dados/fotos`, backups em `dados/backups`).
- Copie a pasta `dados/` periodicamente para outro disco, pendrive ou nuvem da empresa.
- Para restaurar: pare o sistema, substitua `dados/frota.db` pelo backup desejado e inicie novamente.
