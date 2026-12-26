param([Parameter(Mandatory=$true)][string]$ServerUrl)
$ErrorActionPreference='Stop'
$address=[Uri]$ServerUrl
if ($address.Scheme -ne 'https' -or $address.UserInfo -or $address.Query -or $address.Fragment -or $address.AbsolutePath -notin @('','/')) {
    throw '请输入不含路径、凭据或查询参数的HTTPS服务根地址'
}
$endpoint=$address.GetLeftPart([UriPartial]::Authority)
$health=Invoke-RestMethod -Uri ($endpoint+'/health') -TimeoutSec 20
if ($health.status -ne 'ok' -or -not $health.version) { throw '服务健康检查失败，请先核对域名和部署状态' }
if ($health.mobile_protocol -ne 2) { throw '服务尚未升级移动资料共享协议，请先部署本次云端服务包' }
$edgePaths=@("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe","${env:ProgramFiles}\Microsoft\Edge\Application\msedge.exe")
$edge=$edgePaths | Where-Object {Test-Path -LiteralPath $_} | Select-Object -First 1
if ($edge) {
    Start-Process -FilePath $edge -ArgumentList @('--app='+$endpoint+'/') -WindowStyle Normal
} else {
    Start-Process $endpoint
}
