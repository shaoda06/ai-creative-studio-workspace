# Windows 回收站清理操作

Windows 本地交互式会话中，需要回收站备选方案时读取。清理授权、备份条件、依赖与完成判据统一按 [SKILL 的清理授权与执行结果](../SKILL.md#清理授权与执行结果)；本说明只维护 Windows 调用和接续方法。操作实现唯一维护在 [windows_recycle_cleanup.ps1](../scripts/windows_recycle_cleanup.ps1)，不复制脚本正文另行修改。

## 环境和适用范围

- 使用 PowerShell 7、当前用户的 Windows Shell 回收站及系统自带 `Microsoft.VisualBasic.FileIO.FileSystem`。不修改文件只读属性，不自动提升权限、停止其他任务或更改安全设置。
- 参数只接受本地磁盘绝对路径。网络路径、非交互服务、明确禁止的删除动作不套用本例。回收站配套元信息仅处理脚本能核实的 v2 结构；不识别或身份不符时停止，改用 Windows 回收站界面核对本批条目。
- 子工作区项目保留根目录和 README，只将已确认的子目录或文件作为目标。独立项目只有整目录均获确认且无保留项时才可整体处理。多对象逐项调用，每个对象使用独立接续记录。
- 脚本只操作指定目标、对应回收站条目及其配套元信息，不使用清空整个回收站的命令。用户只授权移动时，完成 Recycle 后停止。

## 参数与只读预览

在实际工作区根目录调用；替换示例中的三个对象路径。命令路径相对工作区，所有业务参数为绝对路径。

```powershell
$cleanup = Join-Path (Get-Location) '.agents/skills/studio-archive/scripts/windows_recycle_cleanup.ps1'
$approvedRoot = 'D:\制作工作区\项目示例'
$targetPath = Join-Path $approvedRoot '资源'
$receiptPath = 'D:\归档操作记录\本批回收站.json'
Get-Help $cleanup -Full
pwsh -NoProfile -File $cleanup -Action Inspect -ApprovedRoot $approvedRoot -LiteralPath $targetPath -ReceiptPath $receiptPath
```

| 参数 | 含义和默认值 |
| --- | --- |
| `Action` | `Inspect`（默认）只读；`Recycle` 移入或接续；`Purge` 精确永久清理 |
| `ApprovedRoot` | 本次明确确认的范围根，不从操作记录推断授权，不能是整盘根目录 |
| `LiteralPath` | 首次 Inspect/Recycle 的文件或目录绝对路径；接续已有记录可省略，提供时必须与原对象一致 |
| `ReceiptPath` | 项目外、本对象专用的临时 JSON；重复调用用于接续同一对象，不作新任务覆盖 |
| `Execute` | 默认关闭；只有 Recycle/Purge 显式提供此开关才实际操作；Inspect 始终只读 |

输出为 JSON。Inspect/无 Execute 的调用不写记录或移动文件；输出原位置、状态及可检查的文件清单。实际操作输出接续记录；异常或非零退出码表示需要核对实际状态，不能直接串接后续删除。字节字段单位为字节，`null` 表示缺少该轮实测，不是 0。

关键输出字段：

| 字段 | 读取方式 |
| --- | --- |
| `execute=false` | 只读计划，不代表已移动或清理 |
| `phase` | prepared 为待核实，recycled 为已核实移动，purged 为该条目已清理；不直接代表项目腾盘完成 |
| `originalPath`、`dataPath`、`metadataPath` | 原位置和已观测的本批条目定位信息；后两者在核实移动后才齐全 |
| `inventory` | 每个对象的相对路径、类型、文件长度、修改时间和内容摘要；按 kind=file 统计文件数及 length 总和，不能由此推算实际释放量 |
| `moveReleasedBytes`、`purgeReleasedBytes` | 对应操作轮次的实测净增；null 为该轮无法追溯 |
| `moveMeasurementIncomplete`、`purgeMeasurementIncomplete` | 为 true 时须说明测量缺失，不把该轮报告为完整实测 |
| `priorEntries`、`metadataCreatedUtcTicks` | 接续身份依据，保留原值，不用当前条目重新生成后覆盖旧依据 |

脚本核对相对路径、对象类型、文件长度、最后修改时间及文件 SHA-256，内容或版本变化时停止；摘要用于识别保留原大小和修改时间的内容替换。清单核对不代替归档包覆盖范围和业务版本核对；Agent 仍须先检查备份工具的业务结果，再顺序调用本脚本。

## 移入回收站

先核对预览、用户确认及有效备份，随后执行：

```powershell
pwsh -NoProfile -File $cleanup -Action Recycle -ApprovedRoot $approvedRoot -LiteralPath $targetPath -ReceiptPath $receiptPath -Execute
```

首次实际调用先保存 `prepared` 记录，再执行原生回收移动。它保存的移动前回收站标识只涉及同一原位置，不收集其他条目的记录。移动后按真实条目和文件清单核实，成功才记为 `recycled`。取消、无法回收或移动失败时保留记录，不自行同意永久删除。

同一原位置已有旧回收条目时，以本次移动前后的真实标识区分。数量、身份或内容不能唯一核实时停止，不选择“同名的第一个”。

## 永久清理本批条目

仅在原确认范围包含此步、当前备份核对成功且依赖条件仍有效时执行：

```powershell
pwsh -NoProfile -File $cleanup -Action Purge -ApprovedRoot $approvedRoot -ReceiptPath $receiptPath
pwsh -NoProfile -File $cleanup -Action Purge -ApprovedRoot $approvedRoot -ReceiptPath $receiptPath -Execute
```

首行只读，次行实际操作；先检查首行结果。脚本核实当前用户和磁盘、原位置、配套元信息身份及内容清单，再删除本批数据与配套元信息。它不会仅因数据目录消失就认定整个条目已清理。

使用桌面时，可在 Windows 回收站界面按记录选中同一批对象执行“删除”，不要点击整个回收站的“清空”；操作后仍核对同一条目的实际结果。任一方式遇到明确权限或安全拒绝时停止，按主技能记录未完成范围。

## 中断、重试和跨会话接续

先从唯一归档记录找到 ReceiptPath，读取现有记录及原确认范围，重新核对备份和依赖。不要删除旧 JSON 以重跑首次操作。旧版或人工记录缺少清单、内容摘要等字段时，不按当前回收站内容补写为已核实版本；从原归档记录和 Windows 界面核实后接续。常用只读与接续命令：

```powershell
pwsh -NoProfile -File $cleanup -Action Inspect -ApprovedRoot $approvedRoot -ReceiptPath $receiptPath
pwsh -NoProfile -File $cleanup -Action Recycle -ApprovedRoot $approvedRoot -ReceiptPath $receiptPath -Execute
```

第二行仅用于下表允许的 Recycle 接续；不能对所有状态无条件串接执行。

| 现有状态或实际结果 | 处理 |
| --- | --- |
| `prepared`，原对象仍在且无本次新增回收条目 | 按现有清单核对版本，Recycle 可重试原移动；不覆盖旧清单或旧标识 |
| `prepared`，原位置已无资料且唯一新增条目可核实 | Recycle 仅补核实移动结果并写回 recycled，不重复移动；缺失的移动测量记未知 |
| `recycled`，数据和配套元信息完整 | Recycle 只核对；Purge 可按授权清理，其他条目保留 |
| `recycled`，仅数据已删、配套元信息仍在 | Purge 核实同一元信息后仅补清理它；已缺失的数据删除测量记明不完整 |
| `recycled`，数据与元信息均已无，状态尚未写回 | Purge 核实该条目已无后仅补完成记录，不再删除；缺失实测不补造 |
| `purged`，对应条目仍不存在 | 重复调用只核对完成结果，不重复计量或删除 |
| 原位置重新出现资料、记录对象不符、条目身份变化或数据在而元信息缺失 | 停止，核对版本、范围与实际状态，不按旧记录继续删除 |

JSON 是操作接续凭据，不是第二份项目管理状态。按主技能把原位置、实际条目标识、清单、确认范围、备份入口、接续记录位置及结果写回原归档入口。`prepared` / `recycled` 时保留 JSON 供接续；核实永久清理或恢复完成、必要结果写回后，才清理已用完的临时记录。

`purged` 只代表本对象条目已清理。项目腾盘完成与网页登记仍按 SKILL 判定；测量不完整时说明已测部分与缺失限制，不把逻辑容量、未知值或目录为空写成完整腾盘实测。上传临时包及测试副本的空间单独记录。

接口依据：[Windows 原生目录回收/删除](https://learn.microsoft.com/en-us/dotnet/api/microsoft.visualbasic.fileio.filesystem.deletedirectory)、[文件回收/删除](https://learn.microsoft.com/en-us/dotnet/api/microsoft.visualbasic.fileio.filesystem.deletefile)。
