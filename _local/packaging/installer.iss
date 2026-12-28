; 发运单生成器 Inno Setup 脚本（Inno Setup 6.3+，{autopf} 需要 6.3）
;
; 构建：
;   iscc /DAppVersion=2.8.4 "_local\packaging\installer.iss"
; 或直接用 Inno Setup Compiler 打开编译。
;
; 前提：先构建 onedir 产物 dist\ShippingOrderGenerator<版本>\（含 EXE 与 _internal\）。
; 产物输出到 dist\installer\，不提交 setup.exe。

#define AppName "发运单生成器"
#ifndef AppVersion
  #define AppVersion "2.8.4"          ; 与 version.py 手工同步点（静态测试兜底）
#endif
#define AppExeName "ShippingOrderGenerator.exe"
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
; 必须使用纯 ASCII 文件名：GitHub Release 附件会自动剥除中文字符，
; 且 Windows 代码签名/命令行工具对纯 ASCII 路径兼容性最佳
OutputBaseFilename=ShippingOrderGenerator-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
; 允许无管理员权限的用户在安装向导中选择“仅为我安装”（装入用户目录，无需提权）
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Uninstallable=yes
UninstallDisplayIcon={app}\{#AppExeName}
SetupIconFile=..\..\assets\app.ico
CloseApplications=yes
UsePreviousAppDir=yes

[Files]
; 仅排除运行期日志与锁文件；根目录 config/progress 由构建流程在编译前清理并强校验不存在，
; _internal\config 为只读出厂种子必须保留（不可用 config\* 排除，会误伤 _internal\config）。
; 安装/覆盖升级只更新程序文件与出厂种子，绝不覆盖用户数据目录（%APPDATA%\ShippingOrderGenerator）
; 及任何已有本地发运配置。
Source: "{#SourceDir}\*"; DestDir: "{app}"; \
  Excludes: "error.log,app.lock"; \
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
; 应用内静默一键升级完成后自动重启新版（仅在 /SILENT /AUTOSTART=1 时触发）
Filename: "{app}\{#AppExeName}"; \
  Flags: nowait runasoriginaluser; Check: ShouldLaunchAfterSilentUpdate
; 安装完成后可选查看使用说明（默认不勾选）
Filename: "{win}\notepad.exe"; Parameters: """{app}\docs\使用说明.md"""; \
  Description: "查看使用说明"; Flags: postinstall nowait skipifsilent unchecked

[InstallDelete]
; 覆盖升级时清理历史带版本号的旧主程序（如 ShippingOrderGenerator2.8.3.exe）
Type: files; Name: "{app}\ShippingOrderGenerator2.*.exe"

[UninstallDelete]
; 仅清理安装器写入的 installed.flag 标记，绝不删除用户数据目录或额外文件
Type: files; Name: "{app}\installed.flag"

[Code]
function ShouldLaunchAfterSilentUpdate: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:AUTOSTART|0}') = '1');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  FlagFile: String;
begin
  if CurStep = ssPostInstall then
  begin
    // 写入安装版标记：程序据此始终将用户数据（config/progress/app.lock/error.log）
    // 存于 %APPDATA%\ShippingOrderGenerator，避免管理员/普通用户数据分裂与权限问题。
    FlagFile := ExpandConstant('{app}\installed.flag');
    SaveStringToFile(FlagFile, 'installed=1' + #13#10, False);
  end;
end;
