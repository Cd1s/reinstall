# A1 网卡的 UEFI 与 XNU 对照实验

这个版本只观察 `0000:00:06.0` 的 VirtIO PCI 网卡。它不启用网卡、不切换驱动、不配置 IP、不写队列、不读会清除中断状态的 ISR，也不测试网络连通性。上一轮有实际 TCP 流量的 [netlab](../netlab/README.md) 只用于 QEMU。这里没有复用那个主动操作网卡的驱动。

## 准备

仅适用于已完成 [单次 XNU 引导](../README.md) 并保留原始报告的同一台 A1 测试机。需要本地 Docker、约 12 GiB 空闲磁盘和 10 GiB 可用内存。请在空闲时间操作。保存当前目录的 `get.py`，检查来源后以 root 在 Debian 运行 `python3 -I -B get.py`。脚本做以下工作。

1. 下载并核对每份源文件的 SHA-256，在新建的 `/root/a1-pci-*` 私有目录组装两个可检查的脚本。检查上一轮的 EFI 回执、原始日志、清理状态、Linux 下的 PCI 布局和 ACPI 表。
2. 用临时 Debian 13 Docker 容器构建普通 arm64 XNU。构建需联网获取软件包、源码和 SDK 头文件。容器没有宿主设备和目录挂载。QEMU 的测试网卡只接到独立的虚拟集线器。
3. 模拟启动基线和带 2 GiB 内存窗口的单文件 EFI，核对 APFS 内存根、PID 1、测试 shell、30 秒定时返回和模拟磁盘中的网卡记录。检查通过后显示 `READY FOR REVIEW`、容器名和 `Recheck` 命令。

准备阶段会占用本机资源，保留容器和构建文件，不设置 BootNext、不写 ESP、不重启。SSH 断开时用打印的 `docker logs --tail 25` 命令确认构建状态。不要重复启动构建。需要复查时使用本次生成的 `pci_run.py` 和容器名。旧版的 `a1-trial.py` 不适用于这个实验。

## 可选的单次启动

**仅限已备份、可丢弃且能通过 OCI 控制台复位和恢复启动卷的测试实例。** 先停止业务，确认有串口和重置权限。这个测试会执行第三方内核及固件代码，SSH 会断开，有可能卡住。不得关闭安全启动。程序请求 150 秒固件看门狗，能否生效取决于固件。内核定时器也无法处理所有早期故障。若卡住，需手动通过 OCI 控制台重置并确认从原 Debian 启动。

如决定试跑，先用 `Recheck` 原命令复核本次构建。只有明确将其中的 `check` 改为 `reboot` 并在终端输入镜像对应的确认词，脚本才会创建专用 `EFI/A1PCIRO` 目录、临时启动项和 `a1-pci-once.service`，设置一次性 BootNext 后重启。原 BootOrder 应保持不变。本轮不修改或删除之前的 `/var/lib/a1-darwin-once/`。

回到 Debian 后读取新报告。

```sh
cat /var/lib/a1-pci-once/report.json
```

正常情况下 `status` 为 `returned`、`cleanup` 为 `done`。如果出现 `not_measured`、`incomplete`、校验错误或清理失败，先保留日志，检查 `journalctl -u a1-pci-once.service --no-pager` 和 `efibootmgr -v`，不要重复安排试跑。请勿公开上传完整日志、EFI 镜像和设备标识。

## 如何读 pci_observation

| 字段 | 含义 |
| --- | --- |
| efi_before / efi_after | UEFI 在交接前与返回后采样。同一网卡、同一个 BAR 并且各项读数一致才算匹配。 |
| mcfg / found / layout / desc | ECAM 表是否匹配、目标数、配置是否通过、固件的 BAR4 地址与大小是否通过。 |
| firmware_driver_open / firmware_child_open / firmware_exclusive_open | UEFI 对 PCI I/O 协议的驱动、子控制器、独占打开记录。空值表示未知。全为假也不能证明设备可被接管。 |
| cmd / sample / queues / state | PCI 命令寄存器的内存与总线主控位、是否成功采样、可用队列数、VirtIO 设备状态。sample 为 0 时不能解读其余两项为有效读数。 |
| xnu_config_matches | XNU 读到了与 UEFI 匹配的目标配置。MCFG 或设备检查失败时不会映射目标配置。 |
| xnu_bar_read_matches | XNU 还读到了与两次固件采样一致的队列数和设备状态。内存访问未启用、地址有偏移或 UEFI 读取失败时跳过。 |
| bar_read_status | `consistent` 表示三次有效读数一致。`memory_disabled` 表示 PCI 内存访问未启用且三次都跳过了 BAR4。`unverified` 表示证据不足或读数不一致。 |
| pci_observation_passed | 要求能查询协议打开记录，三次配置一致并且没有 panic。只接受实际读数一致或确认禁止访问时均未读取。该项与网卡驱动及联网成功无关。 |
| firmware_watchdog_accepted | UEFI 是否接受本次 150 秒看门狗请求，无法证明固件在内核挂死时一定会复位。 |
| network_traffic_tested | 本阶段固定为 false。 |

当 `bar_read_status` 为 `memory_disabled` 时，`xnu_bar_read_matches` 保持 false。若已启用内存访问却没有有效读数，观察检查失败。

依据 [UEFI PCI 总线协议](https://uefi.org/specs/UEFI/2.11/14_Protocols_PCI_Bus_Support.html)、[EDK II 的 PCI I/O 接口](https://github.com/tianocore/edk2/blob/edk2-stable202502/MdePkg/Include/Protocol/PciIo.h) 与 [VirtIO 1.2 第 4.1.4 节](https://docs.oasis-open.org/virtio/virtio/v1.2/virtio-v1.2.html)。在上级目录运行 `python3 -B -m unittest -v` 可执行本地测试。开发环境中可用 `python3 -I pcicheck/get.py assemble` 离线生成 `out/` 供审阅，不会执行准备或启动。
