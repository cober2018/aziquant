; Windows 安装程序（Inno Setup 6）。先跑 pyinstaller，再：iscc /DVersion=0.1.0 packaging\windows.iss
; 要签名时：iscc /DSign "/Szs=signtool sign /fd sha256 /tr http://timestamp.digicert.com /td sha256 /a $f" …，证书在系统里，不写在这里
#ifndef Version
  #error 要写 /DVersion=版本号
#endif

[Setup]
AppId={{6E0B2B0F-6C0C-4C3E-9C57-3C1F5B7D2A41}
AppName=知数回测
AppVersion={#Version}
AppVerName=知数回测 {#Version}
AppPublisher=知数回测
; 装在用户自己的目录，不需要管理员权限
PrivilegesRequired=lowest
DefaultDirName={autopf}\zhishu-backtest
DisableProgramGroupPage=yes
DisableDirPage=auto
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; 软件开着时不让装、不让卸，名字和 zsbt/win.py 里的一样
AppMutex=zhishu-backtest-running
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\zhishu-backtest.exe
OutputDir=..\dist
OutputBaseFilename=zhishu-backtest-{#Version}-windows-x64-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
#ifdef Sign
SignTool=zs
#endif

[Languages]
Name: "zh"; MessagesFile: "ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
; 装新版本时先清掉旧版本的程序文件。用户的数据不在这里
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\zhishu-backtest\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "webview2-setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: NeedWebView2

[Icons]
Name: "{autoprograms}\知数回测"; Filename: "{app}\zhishu-backtest.exe"
Name: "{autodesktop}\知数回测"; Filename: "{app}\zhishu-backtest.exe"; Tasks: desktopicon

[Run]
; 微软的 WebView2，软件的窗口要用。Windows 11 和大部分 Windows 10 已经有了。没装成的话，软件打开时会说明怎么装
Filename: "{tmp}\webview2-setup.exe"; Parameters: "/silent /install"; StatusMsg: "正在安装微软的 WebView2（要联网）…"; Check: NeedWebView2
Filename: "{app}\zhishu-backtest.exe"; Description: "{cm:LaunchProgram,知数回测}"; Flags: nowait postinstall skipifsilent

[Code]
const
  EdgeKey = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function HasVersion(Root: Integer; Key: String): Boolean;
var V: String;
begin
  Result := RegQueryStringValue(Root, Key, 'pv', V) and (V <> '') and (V <> '0.0.0.0');
end;

function NeedWebView2: Boolean;
begin
  Result := not (HasVersion(HKLM, 'SOFTWARE\WOW6432Node\' + EdgeKey) or HasVersion(HKCU, 'Software\' + EdgeKey));
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Data: String;
  Remove: Boolean;
  Code: Integer;
begin
  if Step <> usPostUninstall then exit;
  Data := ExpandConstant('{localappdata}\zhishu-backtest');
  Remove := ExpandConstant('{param:removedata|0}') = '1';
  if not UninstallSilent and DirExists(Data) then
    Remove := MsgBox('软件已经删掉。要保留导入的行情和「我的记录」吗？' + #13#10#13#10 +
      '选「是」：保留，以后重新安装还能接着用。' + #13#10 + '选「否」：全部删掉，找不回来。',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON1) = IDNO;
  if Remove then begin
    DelTree(Data, True, True, True);
    { 存在凭据管理器里的 Key 也一起删 }
    Exec(ExpandConstant('{sys}\cmdkey.exe'), '/delete:zhishu-backtest', '', SW_HIDE, ewWaitUntilTerminated, Code);
  end;
end;
