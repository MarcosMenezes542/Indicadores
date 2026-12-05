; ============================================================================
;  CMSeg Frota - Instalador para Windows 10/11
;  Gerado por setup/gerar_instalador.sh  ->  dist/CMSeg-Frota-Setup.exe
; ============================================================================
Unicode true
ManifestDPIAware true
SetCompressor /SOLID lzma

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"
!include "x64.nsh"

!ifndef VERSAO
  !define VERSAO  "1.0.0"
!endif
!ifdef CLIENTES
  ; Edição para clientes (makensis -DCLIENTES): nome genérico, instala ao lado da CMSeg sem interferir
  !define APP       "Sistema de Frota"
  !define EMPRESA   "Sistema de Frota"
  !define URL       "http://localhost:5001/"
  !define REGUNINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\SistemaFrota"
  !define SETUPEXE  "Sistema-Frota-Setup.exe"
  !define PASTA     "C:\SistemaFrota"
  !define LOGINST   "sistema_frota_instalacao.log"
  !define ICONE     "$INSTDIR\icone.ico"
  !define PARAR_ARGS '-Porta 5001 -Tarefa "Sistema de Frota" -Pasta "$INSTDIR"'
!else
  !define APP       "CMSeg Frota"
  !define EMPRESA   "CMSeg"
  !define URL       "http://localhost:5000/"
  !define REGUNINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\CMSegFrota"
  !define SETUPEXE  "CMSeg-Frota-Setup.exe"
  !define PASTA     "C:\CMSegFrota"
  !define LOGINST   "cmseg_frota_instalacao.log"
  !define ICONE     "$INSTDIR\static\favicon.ico"
  !define PARAR_ARGS ""
!endif
!define PS        '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass'

Name "${APP}"
Caption "${APP} ${VERSAO} - Instalação"
OutFile "build\${SETUPEXE}"
InstallDir "${PASTA}"
RequestExecutionLevel admin
ShowInstDetails show
ShowUninstDetails show
!ifdef CLIENTES
  BrandingText "${APP} ${VERSAO}"
!else
  BrandingText "CMSeg - A segurança que você precisa"
!endif

VIProductVersion "${VERSAO}.0"
VIAddVersionKey /LANG=1046 "ProductName" "${APP}"
VIAddVersionKey /LANG=1046 "CompanyName" "${EMPRESA}"
VIAddVersionKey /LANG=1046 "FileDescription" "Instalador do ${APP}"
VIAddVersionKey /LANG=1046 "FileVersion" "${VERSAO}"
VIAddVersionKey /LANG=1046 "ProductVersion" "${VERSAO}"
VIAddVersionKey /LANG=1046 "LegalCopyright" "${EMPRESA}"

Var Navegador

; ---------------------------------------------------------------- Aparência
!ifdef CLIENTES
  !define ARQ_ICO "neutro.ico"
  !define ARQ_LATERAL "lateral-neutro.bmp"
  !define ARQ_CABECALHO "cabecalho-neutro.bmp"
!else
  !define ARQ_ICO "..\static\favicon.ico"
  !define ARQ_LATERAL "lateral.bmp"
  !define ARQ_CABECALHO "cabecalho.bmp"
!endif
!define MUI_ICON   "${ARQ_ICO}"
!define MUI_UNICON "${ARQ_ICO}"
!define MUI_WELCOMEFINISHPAGE_BITMAP   "${ARQ_LATERAL}"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "${ARQ_LATERAL}"
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_RIGHT
!define MUI_HEADERIMAGE_BITMAP   "${ARQ_CABECALHO}"
!define MUI_HEADERIMAGE_UNBITMAP "${ARQ_CABECALHO}"
!define MUI_ABORTWARNING
!define MUI_ABORTWARNING_TEXT "Deseja cancelar a instalação do ${APP}?"

!define MUI_WELCOMEPAGE_TITLE "Bem-vindo ao ${APP}"
!ifdef CLIENTES
  !define TXT_BEMVINDO "Este assistente vai instalar (ou atualizar) o sistema de controle de frota."
!else
  !define TXT_BEMVINDO "Este assistente vai instalar (ou atualizar) o sistema de controle de frota da CMSeg."
!endif
!define MUI_WELCOMEPAGE_TEXT "${TXT_BEMVINDO}$\r$\n$\r$\n\
• Os dados ficam SOMENTE neste computador.$\r$\n\
• Os dados já registrados são mantidos (é feito backup antes).$\r$\n\
• O sistema passa a iniciar junto com o Windows.$\r$\n$\r$\n\
Mantenha a internet ligada durante a instalação.$\r$\n$\r$\nClique em Instalar para continuar."
!define MUI_PAGE_CUSTOMFUNCTION_SHOW BotaoInstalar
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES

!define MUI_FINISHPAGE_TITLE "${APP} instalado!"
!ifdef CLIENTES
!define MUI_FINISHPAGE_TEXT "O sistema está funcionando e inicia sozinho junto com o Windows.$\r$\n$\r$\n\
Primeiro acesso: abra o sistema NESTE computador. Um assistente pede o nome da empresa, o logo e as cores e cria o administrador.$\r$\n$\r$\n\
Atalhos: Área de Trabalho e Menu Iniciar > ${APP}."
!else
!define MUI_FINISHPAGE_TEXT "O sistema está funcionando e inicia sozinho junto com o Windows.$\r$\n$\r$\n\
Primeiro acesso: usuário admin / senha admin123$\r$\n(o sistema pede para criar uma senha nova).$\r$\n$\r$\n\
Atalhos: Área de Trabalho e Menu Iniciar > CMSeg Frota."
!endif
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Abrir o ${APP}"
!define MUI_FINISHPAGE_RUN_FUNCTION AbrirSistema
!define MUI_FINISHPAGE_SHOWREADME
!define MUI_FINISHPAGE_SHOWREADME_TEXT "Configurar agora o acesso pelos celulares"
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION ConfigurarCelulares
!define MUI_FINISHPAGE_SHOWREADME_NOTCHECKED
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "PortugueseBR"

; ---------------------------------------------------------------- Funções
Function BotaoInstalar
  GetDlgItem $0 $HWNDPARENT 1
  SendMessage $0 ${WM_SETTEXT} 0 "STR:&Instalar"
FunctionEnd

Function AcharNavegador
  StrCpy $Navegador ""
  ${If} ${FileExists} "$PROGRAMFILES32\Microsoft\Edge\Application\msedge.exe"
    StrCpy $Navegador "$PROGRAMFILES32\Microsoft\Edge\Application\msedge.exe"
  ${ElseIf} ${FileExists} "$PROGRAMFILES64\Microsoft\Edge\Application\msedge.exe"
    StrCpy $Navegador "$PROGRAMFILES64\Microsoft\Edge\Application\msedge.exe"
  ${ElseIf} ${FileExists} "$PROGRAMFILES64\Google\Chrome\Application\chrome.exe"
    StrCpy $Navegador "$PROGRAMFILES64\Google\Chrome\Application\chrome.exe"
  ${ElseIf} ${FileExists} "$PROGRAMFILES32\Google\Chrome\Application\chrome.exe"
    StrCpy $Navegador "$PROGRAMFILES32\Google\Chrome\Application\chrome.exe"
  ${EndIf}
FunctionEnd

; Atalho que abre o sistema em janela própria (modo aplicativo do Edge/Chrome)
!macro AtalhoSistema ARQUIVO
  ${If} $Navegador != ""
    CreateShortCut "${ARQUIVO}.lnk" "$Navegador" "--app=${URL} --window-size=1300,860" "${ICONE}" 0 SW_SHOWNORMAL "" "Abrir o ${APP}"
  ${Else}
    WriteINIStr "${ARQUIVO}.url" "InternetShortcut" "URL" "${URL}"
    WriteINIStr "${ARQUIVO}.url" "InternetShortcut" "IconFile" "${ICONE}"
    WriteINIStr "${ARQUIVO}.url" "InternetShortcut" "IconIndex" "0"
  ${EndIf}
!macroend

!macro AtalhoScript ARQUIVO SCRIPT DESCRICAO
  CreateShortCut "${ARQUIVO}.lnk" "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" \
'-NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\instalador\${SCRIPT}"' "${ICONE}" 0 SW_SHOWNORMAL "" "${DESCRICAO}"
!macroend

Function AbrirSistema
  ; Abre pelo Explorer para o sistema não rodar como administrador
  SetShellVarContext all
  ${If} ${FileExists} "$DESKTOP\${APP}.lnk"
    Exec '"$WINDIR\explorer.exe" "$DESKTOP\${APP}.lnk"'
  ${Else}
    Exec '"$WINDIR\explorer.exe" "${URL}"'
  ${EndIf}
FunctionEnd

; Coloca "1" na pilha se este .exe tiver o pacote de dados no fim (marca CMSEGFROTADADOS1)
Function TemPacoteDados
  Push $0
  Push $2
  StrCpy $2 "0"
  ClearErrors
  FileOpen $0 "$EXEPATH" r
  ${IfNot} ${Errors}
    FileSeek $0 -16 END
    FileRead $0 $1 16
    FileClose $0
    ${If} $1 == "CMSEGFROTADADOS1"
      StrCpy $2 "1"
    ${EndIf}
  ${EndIf}
  StrCpy $1 $2
  Pop $2
  Pop $0
  Push $1
FunctionEnd

Function ConfigurarCelulares
  ${DisableX64FSRedirection}
  Exec '${PS} -File "$INSTDIR\instalador\celulares.ps1"'
  ${EnableX64FSRedirection}
FunctionEnd

Function .onInit
  SetShellVarContext all
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "O ${APP} requer Windows 10 ou 11 de 64 bits." /SD IDOK
    Abort
  ${EndIf}
  ; Atualização: usa a pasta da instalação existente
  ReadRegStr $0 HKLM "${REGUNINST}" "InstallLocation"
  ${If} $0 != ""
    StrCpy $INSTDIR $0
  ${EndIf}
FunctionEnd

; ---------------------------------------------------------------- Instalação
Section "${APP}" SecPrincipal
  SectionIn RO
  SetShellVarContext all
  InitPluginsDir

  ${DisableX64FSRedirection}
  DetailPrint "Parando a versão em execução (se houver)..."
  SetOutPath "$PLUGINSDIR"
  File "..\instalador\parar.ps1"
  nsExec::ExecToLog '${PS} -File "$PLUGINSDIR\parar.ps1" ${PARAR_ARGS}'
  Pop $0

  DetailPrint "Copiando os arquivos do sistema..."
  ; Nunca toca na pasta "dados" (banco, fotos e backups)
  RMDir /r "$INSTDIR\templates"
  RMDir /r "$INSTDIR\static"
  RMDir /r "$INSTDIR\instalador"
  RMDir /r "$INSTDIR\wheels"
  SetOutPath "$INSTDIR"
  File "..\app.py"
  File "..\migracao.py"
  File "..\requirements.txt"
  SetOverwrite off
  File "..\configuracao.txt"
  SetOverwrite on
!ifdef CLIENTES
  ; Marca a edição para clientes (lida pelo app.py e pelos scripts) e o ícone neutro dos atalhos
  FileOpen $0 "$INSTDIR\edicao.txt" w
  FileWrite $0 "clientes"
  FileClose $0
  File /oname=icone.ico "neutro.ico"
!else
  Delete "$INSTDIR\edicao.txt"
!endif
  SetOutPath "$INSTDIR\templates"
  File /r "..\templates\*.*"
  SetOutPath "$INSTDIR\static"
  File /r "..\static\*.*"
  SetOutPath "$INSTDIR\instalador"
  File "..\instalador\*.ps1"
  File "..\instalador\*.py"
  SetOutPath "$INSTDIR\wheels"
  File "build\wheels\*.whl"
  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Desinstalar.exe"
  ; Guarda uma cópia deste instalador: o sistema a usa para gerar o "instalador com os dados" (levar para outra máquina)
  ${If} "$EXEPATH" != "$INSTDIR\${SETUPEXE}"
    CopyFiles /SILENT "$EXEPATH" "$INSTDIR\${SETUPEXE}"
  ${EndIf}

  DetailPrint "Configurando o sistema (pode levar alguns minutos)..."
  nsExec::ExecToLog '${PS} -File "$INSTDIR\instalador\configurar.ps1" -Destino "$INSTDIR"'
  Pop $0
  ${EnableX64FSRedirection}
  ${If} $0 != 0
    MessageBox MB_ICONSTOP|MB_OK "Não foi possível concluir a configuração do ${APP}.$\r$\n$\r$\n\
Nenhum dado foi apagado. Veja as mensagens na janela de instalação$\r$\n\
e o registro em $TEMP\${LOGINST}$\r$\n$\r$\n\
Depois de corrigir (ex.: conectar à internet), execute o instalador novamente." /SD IDOK
    Abort "Instalação não concluída."
  ${EndIf}

  ; Instalador com os dados (gerado pelo sistema em outra máquina): restaura os dados, pedindo a senha
  Call TemPacoteDados
  Pop $1
  ${If} $1 == "1"
    DetailPrint "Este instalador traz dados de outra máquina: restaurando (informe a senha na janela que abriu)..."
    ${DisableX64FSRedirection}
    ExecWait '${PS} -File "$INSTDIR\instalador\importar_dados.ps1" -Pacote "$EXEPATH" -Destino "$INSTDIR"'
    ${EnableX64FSRedirection}
  ${EndIf}

  DetailPrint "Criando atalhos..."
  Call AcharNavegador
  !insertmacro AtalhoSistema "$DESKTOP\${APP}"
  CreateDirectory "$SMPROGRAMS\${APP}"
  !insertmacro AtalhoSistema "$SMPROGRAMS\${APP}\${APP}"
  !insertmacro AtalhoScript "$SMPROGRAMS\${APP}\Configurar acesso pelos celulares" "celulares.ps1" "Cria o link HTTPS para supervisores e vigilantes"
  !insertmacro AtalhoScript "$SMPROGRAMS\${APP}\Manter ativo com a tampa fechada" "energia.ps1" "Notebook continua acessível pelos celulares com a tampa fechada"
  !insertmacro AtalhoScript "$SMPROGRAMS\${APP}\Diagnóstico" "diagnostico.ps1" "Verifica o funcionamento do sistema"
  !insertmacro AtalhoScript "$SMPROGRAMS\${APP}\Redefinir senha do administrador" "resetar_senha.ps1" "Volta a senha do admin para admin123"
  CreateShortCut "$SMPROGRAMS\${APP}\Parar o sistema.lnk" "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" \
'-NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\instalador\parar_iniciar.ps1" -Acao parar' "${ICONE}" 0 SW_SHOWNORMAL "" "Para o sistema (para restaurar um backup)"
  CreateShortCut "$SMPROGRAMS\${APP}\Iniciar o sistema.lnk" "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" \
'-NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\instalador\parar_iniciar.ps1" -Acao iniciar' "${ICONE}" 0 SW_SHOWNORMAL "" "Inicia o sistema novamente"
  CreateShortCut "$SMPROGRAMS\${APP}\Endereços de acesso.lnk" "$WINDIR\notepad.exe" '"$INSTDIR\LINKS-DE-ACESSO.txt"' "$WINDIR\notepad.exe" 0
  CreateShortCut "$SMPROGRAMS\${APP}\Pasta de dados e backups.lnk" "$WINDIR\explorer.exe" '"$INSTDIR\dados"' "$WINDIR\explorer.exe" 0
  CreateShortCut "$SMPROGRAMS\${APP}\Desinstalar ${APP}.lnk" "$INSTDIR\Desinstalar.exe" "" "$INSTDIR\Desinstalar.exe" 0

  ; Aparece em Configurações > Aplicativos > Aplicativos instalados
  WriteRegStr HKLM "${REGUNINST}" "DisplayName" "${APP}"
  WriteRegStr HKLM "${REGUNINST}" "DisplayVersion" "${VERSAO}"
  WriteRegStr HKLM "${REGUNINST}" "Publisher" "${EMPRESA}"
  WriteRegStr HKLM "${REGUNINST}" "DisplayIcon" "${ICONE}"
  WriteRegStr HKLM "${REGUNINST}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${REGUNINST}" "UninstallString" '"$INSTDIR\Desinstalar.exe"'
  WriteRegStr HKLM "${REGUNINST}" "QuietUninstallString" '"$INSTDIR\Desinstalar.exe" /S'
  WriteRegDWORD HKLM "${REGUNINST}" "NoModify" 1
  WriteRegDWORD HKLM "${REGUNINST}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K /G=0" $0 $1 $2
  WriteRegDWORD HKLM "${REGUNINST}" "EstimatedSize" $0

  DetailPrint "Pronto!"
SectionEnd

; ---------------------------------------------------------------- Desinstalação
Section "Uninstall"
  SetShellVarContext all
  DetailPrint "Parando e removendo o serviço..."
  ${DisableX64FSRedirection}
  nsExec::ExecToLog '${PS} -File "$INSTDIR\instalador\remover.ps1"'
  Pop $0
  ${EnableX64FSRedirection}

  Delete "$DESKTOP\${APP}.lnk"
  Delete "$DESKTOP\${APP}.url"
  RMDir /r "$SMPROGRAMS\${APP}"
  DeleteRegKey HKLM "${REGUNINST}"

  RMDir /r "$INSTDIR\templates"
  RMDir /r "$INSTDIR\static"
  RMDir /r "$INSTDIR\instalador"
  RMDir /r "$INSTDIR\wheels"
  RMDir /r "$INSTDIR\.venv"
  RMDir /r "$INSTDIR\__pycache__"
  Delete "$INSTDIR\app.py"
  Delete "$INSTDIR\migracao.py"
  Delete "$INSTDIR\${SETUPEXE}"
  Delete "$INSTDIR\edicao.txt"
  Delete "$INSTDIR\icone.ico"
  Delete "$INSTDIR\requirements.txt"
  Delete "$INSTDIR\LINKS-DE-ACESSO.txt"
  Delete "$INSTDIR\Desinstalar.exe"

  MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 \
"Deseja APAGAR também todos os DADOS?$\r$\n(veículos, check lists, KM, manutenções, fotos e backups)$\r$\n$\r$\n\
Escolha NÃO para manter os dados em $INSTDIR\dados$\r$\n(eles voltam a ser usados se o sistema for reinstalado)." \
/SD IDNO IDNO manter
  MessageBox MB_YESNO|MB_ICONSTOP|MB_DEFBUTTON2 "Tem certeza? Os dados apagados NÃO poderão ser recuperados." /SD IDNO IDNO manter
    RMDir /r "$INSTDIR"
    Goto fim
  manter:
    DetailPrint "Dados mantidos em $INSTDIR\dados"
  fim:
SectionEnd
