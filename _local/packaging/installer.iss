; 发运单生成器 Inno Setup 脚本（Inno Setup 6.3+，{autopf} 需要 6.3）
;
; 构建：
;   iscc /DAppVersion=2.8.1 "_local\packaging\installer.iss"
; 或直接用 Inno Setup Compiler 打开编译。
;
; 前提：先构建 onedir 产物 dist\ShippingOrderGenerator<版本>\（含 EXE 与 _internal\）。
; 产物输出到 dist\installer\，不提交 setup.exe。

#define AppName "发运单生成器"
#ifndef AppVersion
  #define AppVersion "2.8.1"          ; 与 version.py 手工同步点（静态测试兜底）
#endif
#define AppExeName "ShippingOrderGenerator" + AppVersion + ".exe"
#define SourceDir  "..\..\dist\ShippingOrderGenerator" + AppVersion

[Setup]
; AppId 必须永久固定：它决定“覆盖升级”还是“并列安装”
AppId={{6F1D7A2B-3C4E-4F5A-9B8C-1D2E3F4A5B6C}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=WJH
DefaultDirName={autopf}\ShippingOrderGenerator
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=..\..\dist\installer
OutputBaseFilename=发运单生成器-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Uninstallable=yes
UninstallDisplayIcon={app}\{#AppExeName}
SetupIconFile=..\..\assets\app.ico
CloseApplications=yes
UsePreviousAppDir=yes

[Files]
; 仅排除运行期日志；根目录 config 由构建流程在编译前清理，
; _internal\config 为出厂配置必须保留（不可用 config\* 排除，会误伤 _internal\config）
Source: "{#SourceDir}\*"; DestDir: "{app}"; \
  Excludes: "error.log"; \
  Flags: ignoreversion recursesubdirs createallsubdirs
; 用户文档：使用说明、配置说明、更新日志、README 随安装包提供
Source: "..\..\docs\使用说明.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "..\..\docs\配置保存说明.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "..\..\CHANGELOG.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "..\..\README.md"; DestDir: "{app}\docs"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"
Name: "{group}\使用说明"; Filename: "{win}\notepad.exe"; \
  Parameters: """{app}\docs\使用说明.md"""; WorkingDir: "{app}\docs"
Name: "{group}\卸载 {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"

[Run]
; runasoriginaluser：提权安装后“立即运行”以原用户身份启动，数据与普通启动一致走 APPDATA
Filename: "{app}\{#AppExeName}"; Description: "运行 {#AppName}"; \
  Flags: nowait postinstall skipifsilent runasoriginaluser
; 安装完成后可选查看使用说明（默认不勾选）
Filename: "{win}\notepad.exe"; Parameters: """{app}\docs\使用说明.md"""; \
  Description: "查看使用说明"; Flags: postinstall nowait skipifsilent unchecked
