# A1 · Darwin 内核启动实验

目标是在 Linux 上构建普通 ARM64 XNU，取得真实的内核启动日志，再验证 APFS 测试根和 PID 1。实验使用 QEMU TCG，一颗模拟 Neoverse N1，25 MHz 计时器、GICv3、6 GiB 内存和 UEFI。无需 KVM。单独运行 lab.py 不会替换 Debian、设置 BootNext、访问宿主机引导分区或加载宿主内核模块。不会启动完整 macOS，也不能证明原生 OCI 引导可行。

[ARM64 上的隔离构建和两次模拟启动记录](https://github.com/Cd1s/reinstall/actions/runs/52850667650/job/163607215282)包含串口选段和 FAT 回读结果。该测试使用 QEMU 的单核 Neoverse N1 模型，未连接任何 OCI 实例。

## 在已测过的 A1 上准备

只使用经过上一轮 EL1 测试的 4 核 A1，保存本目录的 `trial.py` 到 root 私有目录。在空闲时间以 root 交互运行。优先选择有备份的测试实例。系统盘至少空出 12 GiB，内存至少空出 10 GiB。

```sh
python3 -I trial.py prepare
```

`prepare` 读取上一轮 `/var/lib/a1-el1/report.json`、ACPI、PCI、ESP 和启动变量。匹配后将固定版本、校验过 SHA-256 的 lab.py 保存在新建的 /root/a1-build-* 目录，按下文两种 Linux 模式之一执行。没有 Docker 时会提示是否在宿主安装依赖。这一步不设置 BootNext，不复制文件到 ESP，不会重启。完成后会复核 EFI 文件摘要、内嵌 XNUP、串口判定和 FAT 回读结果，并显示 `READY FOR REVIEW` 及构建标识。若断开 SSH，可用它输出的 status 命令查询。重新核对已完成的同一次构建用 `python3 -I trial.py check 构建标识`，标识是 a1-lab- 开头的实际容器名或 systemd。

## 已经完成一次引导后

运行 `python3 -I -B review.py` 只读复核已有结果。它核对 `/var/lib/a1-darwin-once/` 下的 state.json、report.json、receipt.bin 和 kernel.log，检查启动周期变化和内核日志中的里程碑顺序。它不启动容器，不读写磁盘设备或 EFI 文件，不重启，不联网。只提供字段摘要，不输出完整日志和启动 ID。摘要可帮助检查本次记录的一致性，不能认证固件或证明交互式登录可用。

- `xnu_shell_and_timed_return_in_order` 检查内核版本、PID 1、测试 shell、定时器和返回。值为 false 时先保留记录并查看 `failed_trial_checks` 列出的原因，截断或缺失的日志也可能影响解析。板型名称 qemu-virt 来自该内核使用的板级配置。
- 保存的 kernel.log 按加载器、内核两个缓冲区拼接。加载器的返回行在整个内核段之前。PID 1 可先输出自己的横幅，再读取并打印内核版本，最后进入测试 shell。返回时内核还会追加启动消息，因此 APFS 挂载行可能出现在定时器之后。复核脚本按缓冲区分别判断顺序，单独出现在回放段里的版本号不能通过。
- `linux_pci` 是 Debian 重启后看到的 PCI 布局。只读取 Linux sysfs 的 vendor、device、resource 和两个目标型号的前 256 字节配置空间，并检查网卡的 iommu_group 链接是否存在。不访问 BAR 内的设备寄存器。依据 [VirtIO 1.2 第 4.1.4 节](https://docs.oasis-open.org/virtio/virtio/v1.2/virtio-v1.2.html)，regions 依次给出类型、BAR 索引、相对偏移和字节长度。notify 末尾附乘数。缺少访问权限时可能显示 unavailable。这个字段不代表 XNU 已驱动网卡或硬盘。
- 网卡的 `netlab.linux_layout_matches` 仅比较 Debian 当前的 PCI 布局与[隔离网卡测试](netlab/README.md)的假设。它还检查 BAR4 是否为 64 位内存、大小及对齐是否符合 16 KiB 页、配置地址和 [Linux resource](https://docs.kernel.org/PCI/sysfs-pci.html) 是否一致，以及地址是否在实验范围内。只输出匹配结果。另列的 `iommu_group_link_seen` 只代表是否看到链接，不能确定 DMA 映射模式。两个字段均不能证明 UEFI 启动期间的设备分配。

### 已经验证定时返回后

[网卡只读对照实验](pcicheck/README.md)使用独立的目录和构建。它在 UEFI 交接前、XNU 运行中、UEFI 返回后对照目标 PCI 网卡的状态。原来的 `trial.py` 不包含这项检查。看到 Linux 下的布局匹配时，下一步可以单独准备该实验。请保留之前的全部记录。

### 可选的真机实验有失联风险

**不要在业务主机操作。** 此阶段执行本机刚编译的第三方 UEFI 代码，具有完整的客机固件权限。构建摘要只能检出不一致，不能证明第三方代码可信。仅在已经备份、可以丢弃的测试实例上考虑。先验证可通过 OCI 控制台查看串口、重置实例和恢复引导卷。确保能识别原 Debian 启动项。停掉工作负载，避免有其他人在串口操作。不要关闭安全启动。即使模拟测试通过，真实机器也可能在内核定时器启动前挂死。

单独执行 `python3 -I trial.py reboot 构建标识` 后，还需要在本机交互输入含本次镜像摘要前缀的确认词。脚本复查相同构建和启动状态，创建专用 EFI/A1DARWIN 目录、trial.efi、A1LOG.BIN、一次性启动项和 Debian 收集服务，用 BootNext 试一次。它不替换已有引导文件，不主动更改 BootOrder。SSH 将断开。启动失败可能需要手动在 OCI 重置，选择原来的 Debian 启动项或使用备份恢复。不要连续安排新的试跑。

预期内核运行约 30 秒后交还控制权，UEFI 写入上述专用日志文件并复位。Debian 正常启动后运行以下命令。

```sh
cat /var/lib/a1-darwin-once/report.json
```

- `not_measured` 表示没有开始记录，`incomplete` 表示未证实按时返回。二者都不能当作内核启动成功。
- `returned` 表示记录中存在定时器和回到固件的标记。分别检查 darwin_marker、pid1_marker 和 shell_marker，不能由返回标记推断进程启动。报告可能不完整，原始日志仅保留尾部，串口更适合查早期故障。
- `cleanup=done` 表示已清理临时启动项、EFI 文件、服务及链接。构建目录、报告和诊断日志保留在本机。清理未完成时检查 `efibootmgr -v` 和 `journalctl -u a1-darwin-once --no-pager`，不要删除不认识的选项。若服务未执行，在确认机器已重新引导、ESP 已挂载、服务未在运行且尚无报告后，可执行 `python3 -I /var/lib/a1-darwin-once/collect.py collect`。

真正的 macOS 仍缺少可用的系统用户空间及支持。测试根的 /sbin/launchd 是上游的开源测试程序。此次试跑不会安装桌面系统。

## 只运行隔离的 Linux 实验

保存本目录的 lab.py。在有 Docker 的 Linux 环境，或有 systemd 的 Debian 13 上执行：

```sh
python3 -I lab.py start
```

- 优先使用本地 Docker。脚本启动 Debian 13 容器并在其中安装依赖，容器不挂载宿主目录、块设备或 Docker 套接字。如果使用远程 Docker 上下文，请先切回本地。保留容器便于查看日志。
- 没有可用 Docker 时，仅支持 Debian 13 的 root 终端。会列出所缺软件包。只有输入 INSTALL 后才会调用 apt 更新索引和安装依赖，先检查 apt 提示。构建本身由低优先级临时 systemd 服务执行，使用动态非特权用户，限制内存、CPU、设备访问和目录写入。没有永久开机服务。
- 两种情况都会联网下载第三方工具链、SDK 头文件及开源源码，使用前确认可以使用相应 SDK。请在空闲测试环境运行，至少预留 12 GiB 磁盘、10 GiB 可用内存。每次 start 都会创建新的构建目录或容器。首次下载依赖和编译可能较久。
- 若 SSH 断开，运行 `python3 -I lab.py status`。不要重复启动。Docker 可用脚本打印的容器名执行 `docker logs --tail 40 容器名`。systemd 模式使用 `journalctl -u a1-darwin -n 40 --no-pager`。收集完成后可查看 `/var/lib/a1-darwin/latest.json`，Docker 模式下该路径在容器内。
- 目录 `/var/lib/a1-darwin/<run>/` 保留 result.json、build.log、serial.log（若已执行到引导）、root.img、xnu/BUILD/obj/mach.development.bcm2837 等。无需对外上传源码、SDK、完整日志或内核。截取 JSON 和错误行即可。不要把实验文件放入实际 EFI 分区。

## 两次独立引导

1. 基线使用上游的 QEMU 内存预加载方式，在 `serial.log` 采集串口。
2. 单文件实验把同一份 XNU 和 APFS RAM 盘放进 ARM64 UEFI 应用的只读区，检查 PE 头、内存属性和负载内容。仅在模拟器内，固件通过 PCI VirtIO SCSI 读取临时 FAT 卷上的 EFI 应用，关闭图形显示和网络。取消 QEMU 预加载、ramfb 和上游的原始分区日志写入。先查固件内存表，再尝试从 Batam 实测的起始地址 `0x48000000` 分配 2 GiB，失败即停止内核引导。使用 `efi-serial.log` 记录。第二次启动时内核请求 30 秒后返回，要求看到交回固件、定时器到期的内核日志和固件复位标记，并检查 QEMU 在 `-no-reboot` 下自行正常退出。

单文件引导前会在临时 FAT 卷创建 64 KiB 的 `EFI/A1DARWIN/A1LOG.BIN`，以本次 XNUP 内容的 SHA-256 十六进制摘要标识。固件只在自身来源卷上打开现有文件，验证长度、标识和阶段后写入。启动前和交回固件后各记一次。模拟器退出后从这个镜像复制为 `receipt.bin` 复核，检查定时器和返回标记。这个标识只用于匹配构建，不能认证来源。EFI 访问模拟 SCSI 磁盘成功也不能证明 XNU 有 OCI 硬盘驱动。

内核定时器依赖内核自身能够正常运行，早期挂死时无法保证返回。模拟器外层另有超时保护。两次都只使用临时 UEFI 变量文件，未测试 OCI BootNext、云端复位或自动回到 Debian。

## 通过条件

两次都要依次看到 EL1 与 25 MHz 实测标记、加载器跳转、Darwin 内核版本、PID 1 和测试 shell。内核识别板型和挂载 APFS 的输出都必须在内核版本之后、PID 1 之前出现，二者先后顺序不限。PID 1 也要确认板型、单个 CPU 和 arm64 架构。检查启动器正常退出且没有内核崩溃信号。脚本不会把一条 EFI 输出当成内核日志。首个进程是上游的开源测试程序，没有 Apple 桌面和用户数据。可单独使用 `python3 -I lab.py analyze serial.log` 在假定启动器退出码为零的情况下复核基线文本，不能用它判定单文件引导和复位。用 `python3 -m unittest -v` 执行主机端模拟测试。

## 选型依据

- [xnulinux](https://github.com/AFK-surf/xnulinux/tree/e1aacf6ce3018139ac3457b0e540056818fd3af1) 需要 PAC，目前 A1 Linux 没有暴露 PACA/PACG。
- [HakiOS 源码及其许可证](https://github.com/oosexgang/hakios-xnu-kernel/tree/af2c28996adea7dabcc63fe323a8170e1e8b9dd3) 的普通 arm64 内核与测试根。基线增加实测 CurrentEL 和 CNTFRQ_EL0 的日志，核对 GICD、GICR、UART 与 HVC 配置。构建使用 [Apple XNU 12377.121.6](https://github.com/apple-oss-distributions/xnu/tree/ac9718fb1af618d5ce8678d0dc6e8a58f252216f) 和 LLVM 19。上游自带的构建过程另取依赖和 SDK 头文件。
- 当前只测试单核与 RAM 根，不覆盖 XNU 直接访问 OCI VirtIO PCI SCSI、网络、GPU、多核和原生启动失败后的恢复。
