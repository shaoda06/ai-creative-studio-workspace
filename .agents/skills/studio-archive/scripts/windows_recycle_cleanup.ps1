#requires -Version 7.0

<#
.SYNOPSIS
检查或接续单个已确认对象的 Windows 回收站清理。
.DESCRIPTION
默认只读；Recycle/Purge 只有指定 -Execute 才操作。用户授权、备份与依赖核对由调用 Agent 按 studio-archive 完成。
.PARAMETER Action
Inspect 只读检查；Recycle 移入或接续 prepared/recycled 记录；Purge 精确清理已核实条目。默认 Inspect。
.PARAMETER ApprovedRoot
用户本次确认范围的本地绝对路径根；不能是整盘根目录，不从 receipt 推断授权。
.PARAMETER LiteralPath
首次 Inspect/Recycle 的文件或目录绝对路径；接续已有 receipt 时可省略。
.PARAMETER ReceiptPath
项目目录外、本对象专用的操作 JSON。复用以接续同一对象，不覆盖为新任务。
.PARAMETER Execute
实际执行 Recycle/Purge。未指定时仅输出计划，不写记录或移动文件。
.EXAMPLE
./windows_recycle_cleanup.ps1 -Action Inspect -ApprovedRoot 'D:\workspace\project' -LiteralPath 'D:\workspace\project\assets' -ReceiptPath 'D:\archive-ops\assets.json'
#>
[CmdletBinding()]
param(
    [ValidateSet('Inspect','Recycle','Purge')][string]$Action='Inspect',
    [Parameter(Mandatory)][string]$ApprovedRoot,
    [string]$LiteralPath,
    [Parameter(Mandatory)][string]$ReceiptPath,
    [switch]$Execute
)
$ErrorActionPreference='Stop'
if (-not $IsWindows) { throw '仅支持本地 Windows 交互式会话' }
function FullPath([string]$Path) {
    if ($Path -notmatch '^[A-Za-z]:[\\/]') { throw '必须提供本地磁盘的绝对路径' }
    [IO.Path]::GetFullPath($Path).TrimEnd('\')
}
$root=FullPath $ApprovedRoot
if ($root -eq [IO.Path]::GetPathRoot($root).TrimEnd('\')) { throw '批准范围不能是整盘根目录' }
$receiptFile=FullPath $ReceiptPath
if ($receiptFile -eq $root -or $receiptFile.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)) { throw '操作记录必须位于项目目录外' }
function AssertScope([string]$Path) {
    if ($Path -ne $root -and -not $Path.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)) { throw '目标超出本次批准范围' }
}
function AssertNoReparse([string]$Path) {
    $item=Get-Item -LiteralPath $Path -Force
    while ($null -ne $item) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw '路径含重解析点，先单独核对' }
        $item=if ($item -is [IO.DirectoryInfo]) { $item.Parent } else { $item.Directory }
    }
}
function AssertReceiptLocation {
    $existing=[IO.Path]::GetDirectoryName($receiptFile)
    while (-not (Test-Path -LiteralPath $existing)) { $existing=[IO.Path]::GetDirectoryName($existing) }
    AssertNoReparse $existing
    if (Test-Path -LiteralPath $receiptFile) { AssertNoReparse $receiptFile }
}
function Inventory([string]$Path) {
    AssertNoReparse $Path
    $top=Get-Item -LiteralPath $Path -Force
    $items=@($top)
    if ($top.PSIsContainer) { $items+=@(Get-ChildItem -LiteralPath $Path -Recurse -Force) }
    foreach ($item in ($items | Sort-Object FullName)) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw '对象内含重解析点，先单独核对' }
        [pscustomobject]@{
            relativePath=if ($item.FullName -eq $Path) { '.' } else { $item.FullName.Substring($Path.Length+1) }
            kind=if ($item.PSIsContainer) { 'directory' } else { 'file' }
            length=if ($item.PSIsContainer) { [long]0 } else { [long]$item.Length }
            lastWriteUtcTicks=if ($item.PSIsContainer) { [long]0 } else { $item.LastWriteTimeUtc.Ticks }
            sha256=if ($item.PSIsContainer) { $null } else { (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash }
        }
    }
}
function AssertInventory($Expected,[string]$Path) {
    $actual=@(Inventory $Path)
    $difference=Compare-Object -ReferenceObject @($Expected) -DifferenceObject $actual -Property relativePath,kind,length,lastWriteUtcTicks,sha256
    if ($difference) { throw '文件清单或版本发生变化，先核对备份与确认范围' }
}
function BinMatches([string]$Original) {
    $shell=New-Object -ComObject Shell.Application
    $parent=[IO.Path]::GetDirectoryName($Original); $name=[IO.Path]::GetFileName($Original)
    @($shell.Namespace(10).Items() | Where-Object {
        $_.ExtendedProperty('System.Recycle.DeletedFrom') -eq $parent -and $_.ExtendedProperty('System.FileName') -eq $name
    } | ForEach-Object { $_.Path })
}
function SaveReceipt([hashtable]$Value) {
    $parent=[IO.Path]::GetDirectoryName($receiptFile)
    AssertReceiptLocation
    [IO.Directory]::CreateDirectory($parent) | Out-Null
    AssertNoReparse $parent
    $temporary=Join-Path $parent ('.archive-receipt-'+[guid]::NewGuid().ToString('N')+'.tmp')
    try {
        $Value | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $temporary -Encoding utf8
        [IO.File]::Move($temporary,$receiptFile,$true)
    } finally { if (Test-Path -LiteralPath $temporary) { [IO.File]::Delete($temporary) } }
}
function FreeBytes { ([IO.DriveInfo]::new([IO.Path]::GetPathRoot($original))).AvailableFreeSpace }
function DeleteNative([string]$Path,[string]$Option) {
    if ((Get-Item -LiteralPath $Path -Force).PSIsContainer) {
        [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($Path,'OnlyErrorDialogs',$Option,'ThrowException')
    } else { [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($Path,'OnlyErrorDialogs',$Option,'ThrowException') }
}
# 所有删除前共用同一处条目路径/元信息身份核对。
function ValidateBinPaths([hashtable]$Record) {
    $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $parent=Join-Path ([IO.Path]::GetPathRoot($original)) ('$RECYCLE.BIN\'+$sid)
    $data=FullPath $Record.dataPath; $leaf=[IO.Path]::GetFileName($data)
    if ([IO.Path]::GetDirectoryName($data) -ne $parent -or $leaf -notmatch '^\$R.+') { throw '条目不属于预期磁盘与当前用户回收站' }
    $meta=Join-Path $parent ('$I'+$leaf.Substring(2))
    if ($Record.metadataPath -and $Record.metadataPath -ne $meta) { throw '配套元信息路径不一致' }
    $Record.metadataPath=$meta
    if (Test-Path -LiteralPath $data) { AssertNoReparse $data }
    if (Test-Path -LiteralPath $meta) { AssertNoReparse $meta }
}
function ValidateMetadata([hashtable]$Record) {
    ValidateBinPaths $Record
    $meta=Get-Item -LiteralPath $Record.metadataPath -Force
    if ($Record.metadataCreatedUtcTicks -and $meta.CreationTimeUtc.Ticks -ne $Record.metadataCreatedUtcTicks) { throw '元信息身份发生变化' }
    $reader=[IO.BinaryReader]::new([IO.File]::OpenRead($meta.FullName))
    try {
        $version=$reader.ReadInt64(); $null=$reader.ReadInt64(); $null=$reader.ReadInt64()
        if ($version -ne 2) { throw '不支持的回收站元信息结构，改用 Windows 回收站界面' }
        $chars=$reader.ReadInt32()
        if ($chars -lt 1 -or $chars -gt 32768 -or $chars*2 -gt $reader.BaseStream.Length-$reader.BaseStream.Position) { throw '元信息路径长度无效' }
        $metaOriginal=[Text.Encoding]::Unicode.GetString($reader.ReadBytes($chars*2)).TrimEnd([char]0)
        if ((FullPath $metaOriginal) -ne $original) { throw '元信息原位置不一致' }
    } finally { $reader.Dispose() }
    $Record.metadataCreatedUtcTicks=$meta.CreationTimeUtc.Ticks
}
function VerifyAbsent([hashtable]$Record) {
    if ((Test-Path -LiteralPath $Record.dataPath) -or (Test-Path -LiteralPath $Record.metadataPath)) { throw '本批条目尚未清理完' }
    if (@(BinMatches $original) -contains $Record.dataPath) { throw '回收站仍返回本批条目' }
}
AssertReceiptLocation
$record=$null
if (Test-Path -LiteralPath $receiptFile) {
    AssertNoReparse $receiptFile
    $record=Get-Content -LiteralPath $receiptFile -Raw | ConvertFrom-Json -AsHashtable
    $original=FullPath $record.originalPath
    if ($LiteralPath -and (FullPath $LiteralPath) -ne $original) { throw '已有记录对应其他对象，不覆盖' }
    if ($record.phase -notin @('prepared','recycled','purged')) { throw '操作记录状态不识别' }
} else {
    if (-not $LiteralPath -or $Action -eq 'Purge') { throw '首次 Inspect/Recycle 需要 LiteralPath；Purge 需要已有记录' }
    $original=FullPath $LiteralPath
}
AssertScope $original
if ($Action -eq 'Inspect' -or -not $Execute) {
    $result=@{action=$Action;execute=$false;originalPath=$original;receiptPath=$receiptFile;phase=if($record){$record.phase}else{'notStarted'}}
    if (Test-Path -LiteralPath $original) { $result.inventory=@(Inventory $original) }
    if ($record -and $record.dataPath) { ValidateBinPaths $record; $result.dataExists=Test-Path -LiteralPath $record.dataPath; $result.metadataExists=Test-Path -LiteralPath $record.metadataPath }
    $result | ConvertTo-Json -Depth 8
    return
}
Add-Type -AssemblyName Microsoft.VisualBasic
if ($record -and $record.phase -ne 'prepared' -and (Test-Path -LiteralPath $original)) { throw '原位置重新出现资料，先核对版本和范围' }
if ($Action -eq 'Recycle') {
    if ($record -and $record.phase -eq 'purged') {
        ValidateBinPaths $record; VerifyAbsent $record
    } elseif ($record -and $record.phase -eq 'recycled') {
        ValidateMetadata $record; AssertInventory $record.inventory $record.dataPath
    } else {
        if (-not $record) {
            $inventory=@(Inventory $original)
            $record=@{phase='prepared';originalPath=$original;isDirectory=(Get-Item -LiteralPath $original -Force).PSIsContainer;inventory=$inventory;recordedAt=[DateTimeOffset]::Now.ToString('o');priorEntries=@(BinMatches $original)}
            SaveReceipt $record
        }
        $movedNow=$false
        if (Test-Path -LiteralPath $original) {
            $fresh=@(BinMatches $original | Where-Object { $record.priorEntries -notcontains $_ })
            if ($fresh.Count) { throw '原位置与新增回收条目同时存在，先核对实际状态' }
            AssertInventory $record.inventory $original
            $freeBefore=FreeBytes
            DeleteNative $original 'SendToRecycleBin'
            $movedNow=$true
        }
        $matches=@(BinMatches $original | Where-Object { $record.priorEntries -notcontains $_ })
        if ((Test-Path -LiteralPath $original) -or $matches.Count -ne 1) { throw '移动结果未核实，保留 prepared 记录，不重做或继续删除' }
        $record.dataPath=$matches[0]
        ValidateMetadata $record; AssertInventory $record.inventory $record.dataPath
        $record.phase='recycled'; $record.moveReleasedBytes=if($movedNow){(FreeBytes)-$freeBefore}else{$null}
        $record.moveMeasurementIncomplete=-not $movedNow
        SaveReceipt $record
    }
} elseif ($Action -eq 'Purge') {
    if ($record.phase -eq 'prepared') { throw '先用 Recycle 接续 prepared 记录并核实移动结果' }
    ValidateBinPaths $record
    $dataExists=Test-Path -LiteralPath $record.dataPath
    $metaExists=Test-Path -LiteralPath $record.metadataPath
    if ($record.phase -eq 'purged') { VerifyAbsent $record }
    elseif (-not $dataExists -and -not $metaExists) {
        VerifyAbsent $record
        $record.phase='purged'; $record.purgeReleasedBytes=$null; $record.purgeMeasurementIncomplete=$true
        SaveReceipt $record
    } else {
        ValidateMetadata $record
        if ($dataExists) { AssertInventory $record.inventory $record.dataPath }
        $freeBefore=FreeBytes
        if ($dataExists) { DeleteNative $record.dataPath 'DeletePermanently' }
        DeleteNative $record.metadataPath 'DeletePermanently'
        VerifyAbsent $record
        $record.phase='purged'; $record.purgeReleasedBytes=(FreeBytes)-$freeBefore; $record.purgeMeasurementIncomplete=-not $dataExists
        SaveReceipt $record
    }
}
$record | ConvertTo-Json -Depth 8
