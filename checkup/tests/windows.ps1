# 照用户的步骤在 Windows 上走一遍。每一步不对就停。
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$home1 = Join-Path $env:RUNNER_TEMP '我的 策略 文件夹'   # 中文加空格
New-Item -ItemType Directory -Force $home1, shots | Out-Null
python checkup/tools/pack.py
if ($LASTEXITCODE) { throw '打包失败' }
Get-ChildItem checkup/dist/*.sha256 | Get-Content -Encoding UTF8
$zip = (Get-ChildItem checkup/dist/*.zip | Where-Object Name -notlike '*AI*').FullName
Expand-Archive -LiteralPath $zip $home1 -Force   # 和右键「全部解压缩」一样，看文件名有没有乱
$check = (Get-ChildItem -Recurse $home1 -Filter check.py).FullName
Get-ChildItem -Recurse $home1 | ForEach-Object FullName
if (-not (Test-Path -LiteralPath (Join-Path (Split-Path $check) 'examples/1_偷看未来数据.py'))) { throw '解压后中文文件名不对' }

$src = "# 我的策略，中文注释`r`nimport pandas as pd`r`ndf = pd.read_csv('行情.csv')`r`nfee = 0.001`r`ndf['pos'] = df['close'].shift(-1) > df['close']`r`ndf['ret'] = df['close'].pct_change() * df['pos'] - fee`r`nnav = (1 + df['ret']).cumprod()`r`n"
[Text.Encoding]::RegisterProvider([Text.CodePagesEncodingProvider]::Instance)
[IO.File]::WriteAllText((Join-Path $home1 'GBK 策略.py'), $src, [Text.Encoding]::GetEncoding(936))
[IO.File]::WriteAllText((Join-Path $home1 '带BOM 策略.py'), $src, [Text.UTF8Encoding]::new($true))

# 用户在三种窗口里都可能输入；拖文件进窗口，得到的就是带引号的完整路径
Set-Location $home1
$cases = @{ '示例' = @(); 'GBK' = @((Join-Path $home1 'GBK 策略.py')); 'BOM' = @((Join-Path $home1 '带BOM 策略.py')); '文件夹' = @($home1) }
foreach ($exe in 'python', 'py') {
  foreach ($k in $cases.Keys) {
    $line = "$exe `"$check`"" + (($cases[$k] | ForEach-Object { " `"$_`"" }) -join '')
    foreach ($shell in 'cmd', 'powershell') {
      if ($shell -eq 'cmd') {
        Set-Content run.bat "@chcp 936 >nul`r`n@$line" -Encoding ([Text.Encoding]::GetEncoding(936))
        $out = (cmd /c run.bat 2>&1) -join "`n"
      } else {
        $out = (powershell -NoProfile -Command "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $($line -replace '"', "'")" 2>&1) -join "`n"
      }
      if ($out -notmatch '汇总|确定有问题' -or $out -match 'Traceback|读不懂') { Write-Output $out; throw "$exe / $shell / $k 不对" }
      if ($k -ne '示例' -and $out -notmatch '确定有问题') { Write-Output $out; throw "$exe / $shell / $k 没查出来" }
      Write-Output "通过：$exe  $shell  $k"
    }
  }
}
Remove-Item run.bat

# 真窗口里中文显示成什么样：旧的中文代码页 936 和 PowerShell 各截一张
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
function Shot($name) {
  $b = [Windows.Forms.Screen]::PrimaryScreen.Bounds
  $m = New-Object Drawing.Bitmap $b.Width, $b.Height
  [Drawing.Graphics]::FromImage($m).CopyFromScreen(0, 0, 0, 0, $m.Size)
  $m.Save("$env:GITHUB_WORKSPACE/shots/$name.png")
}
$p = Start-Process conhost.exe "cmd.exe /k chcp 936 & mode con cols=130 lines=45 & python `"$check`" `"$(Join-Path $home1 'GBK 策略.py')`"" -PassThru
Start-Sleep 12; Shot 'cmd窗口'; Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
$p = Start-Process conhost.exe "powershell.exe -NoProfile -NoExit -Command python '$check'" -PassThru
Start-Sleep 12; Shot 'powershell窗口'; Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue

# AI 技能那一包也解开跑一次
$ai = (Get-ChildItem "$env:GITHUB_WORKSPACE/checkup/dist/*AI*.zip").FullName
$home2 = Join-Path $env:RUNNER_TEMP 'AI 技能'
Expand-Archive -LiteralPath $ai $home2 -Force
$out = (python (Join-Path $home2 'strategy-checkup/scripts/check.py') (Join-Path $home1 'GBK 策略.py') 2>&1) -join "`n"
if ($out -notmatch '确定有问题') { Write-Output $out; throw 'AI 技能包里的脚本不对' }
Write-Output '通过：AI 技能包'

# 云端机器第一次开 Edge 会弹欢迎页，挡住报告；用户自己的电脑不用管
New-Item -Force 'HKLM:\SOFTWARE\Policies\Microsoft\Edge' | Out-Null
Set-ItemProperty 'HKLM:\SOFTWARE\Policies\Microsoft\Edge' HideFirstRunExperience 1 -Type DWord
# 报告：双击走的是系统默认打开方式
$html = Get-ChildItem -Recurse $home1 -Filter *.html | Sort-Object LastWriteTime | Select-Object -Last 1
if (-not $html) { throw '没有生成报告' }
if ((Get-Content -Raw -Encoding UTF8 -LiteralPath $html.FullName) -notmatch '确定有问题|没发现问题') { throw '报告内容不对' }
Start-Process -FilePath $html.FullName
Start-Sleep 15; Shot '报告'
Write-Output "报告：$($html.FullName)"
