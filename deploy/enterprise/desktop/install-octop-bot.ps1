<#
.SYNOPSIS
  静默安装 Octop Bot 桌面端，并预置公司服务器（Windows，管理员权限运行）。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File install-octop-bot.ps1 `
    -Installer .\Octop-Bot-Setup-1.0.8-x64.exe -Server https://octop.corp.example -Name "示例公司"

  -Unlocked   员工可以切换到其他服务器或本机（默认锁定只连公司服务器）
  -ConfigOnly 只写预配置文件，不运行安装包（已装好的电脑）

  预配置文件写到 %ProgramData%\Octop Bot\octop-enterprise.json，对这台电脑上的所有用户生效。
  安装包以 /S 静默安装到当前用户；用组策略或 MDM 以用户身份分发时同样适用。
#>
param(
  [string]$Installer,
  [Parameter(Mandatory = $true)][string]$Server,
  [string]$Name = "",
  [switch]$Unlocked,
  [switch]$ConfigOnly
)
$ErrorActionPreference = "Stop"

$uri = [System.Uri]$Server
if ($uri.Scheme -ne "https" -and $uri.Scheme -ne "http") { throw "Server 必须是 http(s):// 地址" }
$origin = "{0}://{1}" -f $uri.Scheme, $uri.Authority

$dir = Join-Path $env:ProgramData "Octop Bot"
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$config = [ordered]@{ server = $origin; lock = -not $Unlocked.IsPresent }
if ($Name) { $config.name = $Name }
$json = $config | ConvertTo-Json
# UTF-8 without BOM: the app also accepts a BOM, other tools may not.
[System.IO.File]::WriteAllText((Join-Path $dir "octop-enterprise.json"), $json, (New-Object System.Text.UTF8Encoding $false))
Write-Host "已写入 $dir\octop-enterprise.json"

if (-not $ConfigOnly) {
  if (-not $Installer) { throw "需要 -Installer <安装包路径>，或用 -ConfigOnly" }
  $proc = Start-Process -FilePath $Installer -ArgumentList "/S" -Wait -PassThru
  if ($proc.ExitCode -ne 0) { throw "安装包退出码 $($proc.ExitCode)" }
  Write-Host "Octop Bot 已静默安装"
}
