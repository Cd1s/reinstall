# A1 · Darwin 内核启动实验

目标是在 Linux 上构建普通 ARM64 XNU，取得真实的内核启动日志，再验证 APFS 测试根和 PID 1。实验使用 QEMU TCG，一颗模拟 Neoverse N1，25 MHz 计时器、GICv3、6 GiB 内存和 UEFI。无需 KVM。它不会替换 Debian、设置 BootNext、访问宿主机引导分区或加载宿主内核模块。不会启动完整 macOS，也不能证明原生 OCI 引导可行。

## 运行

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
