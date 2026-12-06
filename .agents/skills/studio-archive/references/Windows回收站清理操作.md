# Windows 回收站清理操作

用于本地 Windows 交互式会话中，已确认清理范围的归档资料。普通删除受只读属性或工具故障影响时，可使用 Windows 原生回收站操作；也可在用户已说明的清理方案中直接采用。归档授权、备份条件及完成判据统一见 [SKILL 的清理授权与执行结果](../SKILL.md#清理授权与执行结果)。本说明不授予删除权限，删除动作或目标被明确禁止、或权限不足时停止，不以更换执行方式绕过；仅工具不可用或某种调用形式不受支持时，在动作本身获准的范围内选择可用方式。

## 先判断能否接续

- 区分只读属性、在用文件、权限不足、路径失效及命令调用错误。占用或在用依赖未解决时保留；不自动停止其他任务、取得所有权、修改 ACL、关闭安全检查或添加强制删除参数。
- 使用本机当前用户的真实绝对路径，核实批准范围、保留项及目录中的链接。存在符号链接、目录联接或其他重解析点时先单独核对，不递归进入链接目标。硬链接可影响实际释放量，不改用逻辑容量报告腾盘。
- 备份核对必须返回业务成功并覆盖当前版本。先检查核对结果，再顺序清理；返回失败、超时或未知时停止后续清理。每个代码块确认成功后才运行下一个，不把所有步骤无条件串接执行。
- 首次运行记录原位置和清单，移动后保留实际回收站条目定位信息；记录放在待删对象之外。跨会话接续从现有记录开始，不覆盖原记录再重做移动。
- 以下示例对单个已确认文件或目录操作。多对象逐项处理并保存各自记录。子工作区项目保留根目录和 README；不得把项目根目录整体传入删除。独立项目只有在整目录均获确认且无保留项时才可整体处理。

## 1. 准备变量

在实际所属工作区执行，先替换以下三个绝对路径。`receiptPath` 放在项目目录外，后续将必要字段写入项目现行 README 或独立项目的原归档对话；它不另立一套归档台账。

```powershell
$approvedRoot = 'D:\制作工作区\项目示例'
$targetPath = Join-Path $approvedRoot '资源'
$receiptPath = 'D:\归档操作记录\本批回收站.json'
```

## 2. 只读预览

本段不移动或删除。核对输出与已确认范围完全相符；若用户只允许移入回收站，后续只执行第 3 步。

```powershell
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName Microsoft.VisualBasic
$rootPath = [IO.Path]::GetFullPath($approvedRoot).TrimEnd('\')
$originalPath = [IO.Path]::GetFullPath($targetPath).TrimEnd('\')
if ($rootPath -eq [IO.Path]::GetPathRoot($rootPath).TrimEnd('\')) { throw '批准范围不能是整盘根目录' }
if ($originalPath -ne $rootPath -and !$originalPath.StartsWith($rootPath+'\', [StringComparison]::OrdinalIgnoreCase)) { throw '目标超出批准范围' }
if ([IO.Path]::GetFullPath($receiptPath).StartsWith($rootPath+'\', [StringComparison]::OrdinalIgnoreCase)) { throw '操作记录必须放在项目外' }
if (Test-Path -LiteralPath $receiptPath) { throw '已有操作记录：先核对接续状态，不覆盖重做' }
$target = Get-Item -LiteralPath $originalPath -Force
$walk = $target
while ($null -ne $walk) {
    if ($walk.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw '目标或其上级包含重解析点，先单独核对' }
    $walk = if ($walk -is [IO.DirectoryInfo]) { $walk.Parent } else { $walk.Directory }
}
$children = if ($target.PSIsContainer) { @(Get-ChildItem -LiteralPath $originalPath -Recurse -Force) } else { @($target) }
if ($children | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }) { throw '目标内部含重解析点，先单独核对' }
$files = @($children | Where-Object { !$_.PSIsContainer })
$logicalBytes = [long](($files | Measure-Object Length -Sum).Sum)
[pscustomobject]@{ originalPath=$originalPath; isDirectory=$target.PSIsContainer; fileCount=$files.Count; logicalBytes=$logicalBytes }
```

## 3. 移入并核对回收站

仅在本次用户确认及备份核对有效时执行。使用 `Microsoft.VisualBasic.FileIO.FileSystem` 的回收站选项，不修改只读属性。API 不可用、用户取消、系统提示无法回收或移动失败时，保存错误与实际状态，不自行同意扩大为永久删除。

```powershell
$shell = New-Object -ComObject Shell.Application
$priorEntries = @($shell.Namespace(10).Items() | ForEach-Object { $_.Path })
$drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($originalPath))
$freeBefore = $drive.AvailableFreeSpace
$receipt = @{ phase='prepared'; originalPath=$originalPath; isDirectory=[bool]$target.PSIsContainer; fileCount=$files.Count; logicalBytes=$logicalBytes; recordedAt=[DateTimeOffset]::Now.ToString('o'); priorEntries=$priorEntries }
[IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($receiptPath))) | Out-Null
$receipt | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $receiptPath -Encoding utf8
if ($target.PSIsContainer) {
    [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($originalPath, 'OnlyErrorDialogs', 'SendToRecycleBin', 'ThrowException')
} else {
    [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($originalPath, 'OnlyErrorDialogs', 'SendToRecycleBin', 'ThrowException')
}
$sourceParent = [IO.Path]::GetDirectoryName($originalPath)
$sourceName = [IO.Path]::GetFileName($originalPath)
$matches = @((New-Object -ComObject Shell.Application).Namespace(10).Items() | Where-Object {
    $_.ExtendedProperty('System.Recycle.DeletedFrom') -eq $sourceParent -and
    $_.ExtendedProperty('System.FileName') -eq $sourceName -and $priorEntries -notcontains $_.Path
})
if ((Test-Path -LiteralPath $originalPath) -or $matches.Count -ne 1) { throw '移动结果未核实：保留 prepared 记录，检查实际状态，不重做或继续删除' }
$dataPath = $matches[0].Path
$dataName = [IO.Path]::GetFileName($dataPath)
if ($dataName -notmatch '^\$R.+') { throw '回收站存储结构不适用本例，改用 Windows 回收站界面核对' }
# 仅从已观测条目寻找相同标识的配套元信息，不猜测其他条目的路径。
$metadataPath = Join-Path ([IO.Path]::GetDirectoryName($dataPath)) ('$I'+$dataName.Substring(2))
$metadata = Get-Item -LiteralPath $metadataPath -Force
$movedFiles = if ($target.PSIsContainer) { @(Get-ChildItem -LiteralPath $dataPath -Recurse -Force -File) } else { @(Get-Item -LiteralPath $dataPath -Force) }
if ($movedFiles.Count -ne $files.Count -or [long](($movedFiles | Measure-Object Length -Sum).Sum) -ne $logicalBytes) { throw '回收站内容核对不一致，保留现状' }
$receipt.phase='recycled'; $receipt.dataPath=$dataPath; $receipt.metadataPath=$metadataPath
$receipt.metadataCreatedUtcTicks=$metadata.CreationTimeUtc.Ticks
$receipt.moveReleasedBytes=([IO.DriveInfo]::new($drive.Name).AvailableFreeSpace-$freeBefore)
$receipt | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $receiptPath -Encoding utf8
$receipt | Select-Object originalPath,dataPath,fileCount,logicalBytes,moveReleasedBytes
```

回收移动的空间差值照实记录，不能据此填腾盘完成。`prepared` 记录表示尚未确认移动结果；用原位置、移动前条目标识及新条目核实后补齐记录，不能直接进入永久清理。

## 4. 仅永久清理本批对应条目

用户确认已覆盖此步、且刚刚复核备份成功后，才执行。也可在 Windows 回收站界面中，按记录中的原位置及条目标识选中本批对象后执行“删除”；核对实际结果，不点击整个回收站的“清空”。没有可用桌面控制时，下面的原生文件操作仅用于当前用户、本地磁盘上已核实的条目。

本例识别 Windows 回收站 v2 的配套元信息，再调用 Windows 原生删除方法。结构不识别或身份核对失败时停止，改用 Windows 回收站界面；不扫描删除其他 `$R`/`$I` 文件，不把单删数据目录视为完整条目已清理。数据已删但元信息未删的中断，可用同一记录核对后仅补清理配套元信息。

```powershell
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName Microsoft.VisualBasic
$receipt = Get-Content -LiteralPath $receiptPath -Raw | ConvertFrom-Json
if ($receipt.phase -ne 'recycled') { throw '只接续已核实的 recycled 记录；完成或 prepared 状态先检查实际结果' }
$rootPath = [IO.Path]::GetFullPath($approvedRoot).TrimEnd('\')
$originalPath = [IO.Path]::GetFullPath($receipt.originalPath).TrimEnd('\')
if ($originalPath -ne $rootPath -and !$originalPath.StartsWith($rootPath+'\', [StringComparison]::OrdinalIgnoreCase)) { throw '原位置超出本次批准范围' }
if (Test-Path -LiteralPath $originalPath) { throw '原位置重新出现资料，先重新核对版本和范围' }
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$expectedParent = Join-Path ([IO.Path]::GetPathRoot($originalPath)) ('$RECYCLE.BIN\'+$sid)
$dataPath = [IO.Path]::GetFullPath($receipt.dataPath)
$dataName = [IO.Path]::GetFileName($dataPath)
if ([IO.Path]::GetDirectoryName($dataPath) -ne $expectedParent -or $dataName -notmatch '^\$R.+') { throw '条目不属于预期磁盘与当前用户回收站' }
$metadataPath = Join-Path $expectedParent ('$I'+$dataName.Substring(2))
if ($metadataPath -ne $receipt.metadataPath) { throw '配套元信息路径不一致' }
$metadata = Get-Item -LiteralPath $metadataPath -Force
if (($metadata.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $metadata.CreationTimeUtc.Ticks -ne $receipt.metadataCreatedUtcTicks) { throw '元信息身份发生变化' }
$walk=$metadata.Directory
while ($null -ne $walk) {
    if ($walk.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw '回收站上级包含重解析点，先单独核对' }
    $walk=$walk.Parent
}
$reader = [IO.BinaryReader]::new([IO.File]::OpenRead($metadataPath))
try {
    $version=$reader.ReadInt64(); $null=$reader.ReadInt64(); $null=$reader.ReadInt64()
    if ($version -eq 2) { $chars=$reader.ReadInt32(); if ($chars -lt 1 -or $chars -gt 32768 -or $chars*2 -gt $reader.BaseStream.Length-$reader.BaseStream.Position) { throw '元信息路径长度无效' }; $pathBytes=$reader.ReadBytes($chars*2) }
    else { throw '不支持的回收站元信息结构，改用 Windows 界面' }
    $recordedOriginal=[Text.Encoding]::Unicode.GetString($pathBytes).TrimEnd([char]0)
    if ([IO.Path]::GetFullPath($recordedOriginal).TrimEnd('\') -ne $originalPath) { throw '元信息原位置不一致' }
} finally { $reader.Dispose() }
if (Test-Path -LiteralPath $dataPath) {
    $data=Get-Item -LiteralPath $dataPath -Force
    $tree=if ($data.PSIsContainer) { @($data)+@(Get-ChildItem -LiteralPath $dataPath -Recurse -Force) } else { @($data) }
    if ($tree | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }) { throw '回收条目含重解析点，先单独核对' }
    $currentFiles=@($tree | Where-Object { !$_.PSIsContainer })
    if ($currentFiles.Count -ne $receipt.fileCount -or [long](($currentFiles | Measure-Object Length -Sum).Sum) -ne $receipt.logicalBytes) { throw '回收站内容数量或大小发生变化' }
}
$freeBefore=([IO.DriveInfo]::new([IO.Path]::GetPathRoot($originalPath))).AvailableFreeSpace
if (Test-Path -LiteralPath $dataPath) {
    if ($receipt.isDirectory) { [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($dataPath, 'OnlyErrorDialogs', 'DeletePermanently', 'ThrowException') }
    else { [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($dataPath, 'OnlyErrorDialogs', 'DeletePermanently', 'ThrowException') }
}
[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($metadataPath, 'OnlyErrorDialogs', 'DeletePermanently', 'ThrowException')
if ((Test-Path -LiteralPath $dataPath) -or (Test-Path -LiteralPath $metadataPath)) { throw '本批条目尚未清理完' }
$remaining=@((New-Object -ComObject Shell.Application).Namespace(10).Items() | Where-Object { $_.Path -eq $dataPath })
if ($remaining.Count -ne 0) { throw '回收站仍返回本批条目，核对后再记完成' }
$receipt.phase='purged'
$receipt | Add-Member -NotePropertyName purgeReleasedBytes -NotePropertyValue (([IO.DriveInfo]::new([IO.Path]::GetPathRoot($originalPath))).AvailableFreeSpace-$freeBefore)
$receipt | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $receiptPath -Encoding utf8
$receipt | Select-Object originalPath,phase,purgeReleasedBytes
```

## 5. 记录和收尾

- 把实际原位置、条目标识、数量及大小、移动与永久清理的结果、失败后剩余对象、同盘空间测量、确认范围和恢复入口补回原归档记录。复工仍按登记的网盘包取回，回收站不代替归档备份。
- 核实其他回收站条目未被本次操作处理。只清理本批对应条目及其已验证的配套元信息，不能为了剩余空间或清除旧提示扩大到其他条目。
- 移动和永久清理分次进行时分别记录实测值，再按同一次清理汇总；上传临时包及验证副本的空间单独记录。中断导致某轮缺少测量时，注明该部分无法追溯，不用逻辑容量补造实测数。完成记录按 SKILL 填写，不能仅依据原目录为空判定全部腾盘完成。
- 所有结果写回并核实后，清理已用完的本次操作临时记录及测试副本，保留仍需接续的记录。中断或失败时先核对 `phase`、原位置、数据条目及配套元信息，再补做未完成的已授权动作。

接口：[Windows 原生目录删除与回收站选项](https://learn.microsoft.com/en-us/dotnet/api/microsoft.visualbasic.fileio.filesystem.deletedirectory)、[文件删除](https://learn.microsoft.com/en-us/dotnet/api/microsoft.visualbasic.fileio.filesystem.deletefile)。非交互服务、网络路径或没有上述能力的环境不套用本例，保留未完成状态并选择当前可用的受支持方式。
