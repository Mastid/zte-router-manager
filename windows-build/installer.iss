#define AppName "中兴路由管家"
#define AppVersion "1.0.0"
#define AppExeName "ZteRouterManager.exe"
#define SrcDir "dist\ZteRouterManager"
#define OutName "中兴路由管家-v1.0.0-Setup"

[Setup]
AppId={{C3A9E7B1-4F2D-4B6A-9E58-1D7C3A8F502E}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=XiaoYa Router Tools
DefaultDirName={localappdata}\Programs\ZteRouterManager
DefaultGroupName={#AppName}
OutputDir=output
OutputBaseFilename={#OutName}
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
SetupIconFile=app.ico
UninstallDisplayIcon={app}\app.ico
DisableProgramGroupPage=no
; 显式开启「选择目标位置」页（含浏览按钮），允许用户自定义安装目录（含 D 盘等其他分区）
DisableDirPage=no
UsePreviousAppDir=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "chs"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式："
Name: "startup"; Description: "开机自动启动（托盘常驻）"; GroupDescription: "其他："
Name: "widget"; Description: "挂载桌面组件（桌面状态卡片，可随时在托盘开关）"; GroupDescription: "其他："; Flags: checkedonce

[Registry]
Root: HKCU; Subkey: "Software\ZteRouterManager"; ValueType: dword; ValueName: "Widget"; ValueData: "1"; Flags: uninsdeletekey; Tasks: widget
Root: HKCU; Subkey: "Software\ZteRouterManager"; ValueType: dword; ValueName: "Widget"; ValueData: "0"; Flags: uninsdeletekey; Tasks: not widget

[Files]
Source: "{#SrcDir}\{#AppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SrcDir}\bin\cloudflared.exe"; DestDir: "{app}\bin"; Flags: ignoreversion skipifsourcedoesntexist
Source: "app.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\app.ico"; Comment: "中兴路由管家 Windows 版"
Name: "{group}\卸载 {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon; IconFilename: "{app}\app.ico"
Name: "{userstartup}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: startup; IconFilename: "{app}\app.ico"

[Run]
Filename: "{app}\{#AppExeName}"; Description: "立即启动 {#AppName}"; Flags: nowait postinstall skipifsilent
