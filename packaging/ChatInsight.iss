#ifndef Payload
#define Payload "..\_work\payload"
#endif
[Setup]
AppId={{7D1BB623-51D2-4A15-87CE-19F5E135AF0C}
AppName=Chat Insight
AppVersion=1.0.0
AppVerName=Chat Insight 1.0.0
AppPublisher=Chat Insight
AppPublisherURL=https://github.com/hellowinter2025/chat-insight
VersionInfoVersion=1.0.0.0
DefaultDirName={localappdata}\Programs\Chat Insight
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.22000
WizardStyle=modern
DisableWelcomePage=no
DisableProgramGroupPage=yes
DisableDirPage=no
OutputDir=..\dist
OutputBaseFilename=ChatInsight-1.0.0-win11-x64-setup
SetupIconFile=..\static\images\app-icon.ico
UninstallDisplayIcon={app}\ChatInsight.exe
UninstallDisplayName=Chat Insight
Compression=lzma2/fast
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
SetupLogging=no
ChangesAssociations=no
[Languages]
Name: "zhcn"; MessagesFile: "..\_work\deps\ChineseSimplified.isl"
[Messages]
WelcomeLabel2=将在当前用户下安装 [name/ver]。安装包内含 Python、.NET 桌面运行时和 WebView2，无需联网下载组件。%n%n聊天记录和配置单独保存在当前用户的本地应用数据目录，卸载程序会保留这些数据。
[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; Flags: unchecked
[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{userprograms}\Chat Insight"; Filename: "{app}\ChatInsight.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\Chat Insight"; Filename: "{app}\ChatInsight.exe"; WorkingDir: "{app}"; Tasks: desktopicon
[Run]
Filename: "{app}\ChatInsight.exe"; Description: "启动 Chat Insight"; Flags: nowait postinstall skipifsilent

