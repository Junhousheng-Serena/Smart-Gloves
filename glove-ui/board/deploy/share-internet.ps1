#Requires -RunAsAdministrator
param(
    [ValidateSet('Enable', 'Disable', 'Status')]
    [string]$Mode = 'Status',
    [switch]$Report
)

$ErrorActionPreference = 'Stop'
$name = 'GloveBoard-Direct'
$prefix = '192.168.50.0/24'
$result = [ordered]@{ Mode = $Mode; Name = $name; Success = $false }
try {
    $nats = @(Get-NetNat)
    $ours = $nats | Where-Object Name -eq $name
    if ($ours -and $ours.InternalIPInterfaceAddressPrefix -ne $prefix) {
        throw 'The existing named NAT uses another network. No changes made.'
    }
    if ($Mode -eq 'Enable') {
        $inside = @(Get-NetIPAddress -AddressFamily IPv4 -IPAddress '192.168.50.1' -AddressState Preferred)
        if ($inside.Count -ne 1 -or $inside[0].PrefixLength -ne 24) {
            throw 'Expected a single direct interface with 192.168.50.1/24.'
        }
        $uplink = Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' |
            Sort-Object { $_.RouteMetric + $_.InterfaceMetric } | Select-Object -First 1
        if (-not $uplink -or $uplink.InterfaceIndex -eq $inside[0].InterfaceIndex) {
            throw 'No separate internet connection found.'
        }
        $result['Inside'] = $inside[0].InterfaceAlias
        $result['Uplink'] = $uplink.InterfaceAlias
        if (-not $ours) {
            if ($nats.Count) { throw 'Another NAT exists. No changes made.' }
            $share = New-Object -ComObject HNetCfg.HNetShare
            foreach ($entry in $share.EnumEveryConnection) {
                if ($share.INetSharingConfigurationForINetConnection.Invoke($entry).SharingEnabled) {
                    throw 'Internet Connection Sharing is already active. No changes made.'
                }
            }
            New-NetNat -Name $name -InternalIPInterfaceAddressPrefix $prefix | Out-Null
        }
        $ours = Get-NetNat -Name $name
        if (-not $ours.Active) { throw 'NAT is not active.' }
    }
    if ($Mode -eq 'Disable' -and $ours) {
        Remove-NetNat -Name $name -Confirm:$false
        $ours = $null
    }
    $result['Active'] = [bool]$ours.Active
    $result['Prefix'] = $ours.InternalIPInterfaceAddressPrefix
    $result['Success'] = $true
} catch {
    $result['Error'] = $_.Exception.Message
} finally {
    $text = $result | ConvertTo-Json -Compress
    if ($Report) {
        $text | Set-Content -LiteralPath (Join-Path $PSScriptRoot '.nat-status.json') -Encoding UTF8
    }
    Write-Output $text
}
if (-not $result.Success) { exit 1 }
