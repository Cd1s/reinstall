# XNU 的 VirtIO PCI 网卡实验

这套测试只在 GitHub Actions 的临时 ARM64 容器内运行。它不修改已有的 `trial.py` 引导流程，也不提供给 OCI 部署的 EFI 镜像。

## 怎样判断通过

- [构建任务](../../.github/workflows/a1-pci-net-once.yml) 校验入口文件的 SHA-256，在 Debian 13 容器安装依赖，再以无特权用户编译。使用 [HakiOS 固定版本](https://github.com/oosexgang/hakios-xnu-kernel/tree/af2c28996adea7dabcc63fe323a8170e1e8b9dd3) 的开源 XNU、网卡队列和测试用户空间。引导、驱动和测试进程的改动只应用到临时源码树。
- QEMU TCG 提供单核 Neoverse N1、25 MHz 定时器、GICv3 和一张现代 VirtIO PCI 网卡。只查 `0000:00:06.0`，要求 `1af4:1041`、BAR4 的四个 4 KiB 区域、通知乘数 4 和 6 个 MSI-X 向量。驱动轮询队列，不启用 MSI-X。
- 验证 EL1、内核启动、APFS 内存根、PID 1 和测试 shell。还要检查 XNU 建立 en0、链路就绪、地址设置成功。QEMU 用户网络启用 `restrict=on`，两次引导的端口只绑定在容器内部的 `127.0.0.1:18080` 和 `127.0.0.1:18081`，未映射到运行器或云服务器。
- 容器内客户端通过这张网卡读取测试进程的 `/bytes/262144`，验证 HTTP 200、长度 262144 和每个字节的值 `(7 * i) % 251`。检查结果中 `test_passed` 必须为真。日志里只有设备名称、分配的地址或 shell 提示均不够。

## 两次独立引导

1. [首轮串口交互测试](https://github.com/Cd1s/reinstall/actions/runs/52900143953/job/163772670733)使用预加载的内核和内存根。测试程序在串口输入 ifconfig 和启动一次性服务的命令，容器内从端口 18080 请求数据。
2. 第二次启动使用同一次编译的内核和单文件 EFI，从临时 VirtIO SCSI FAT 镜像引导。模拟器有 6 GiB 内存，XNU 使用从 `0x48000000` 开始的 2 GiB 窗口。测试 PID 1 在内存根中自行配置 en0 并服务一次请求，无需输入。客户端在端口 18081 独立复验数据。
3. 等待 30 秒定时器，网卡复位后回读 PCI 命令寄存器。必须从 FAT 的 A1LOG.BIN 读回有效的本次记录，在内核段看到超时、网卡复位和命令寄存器还原，并看到固件复位和模拟器正常退出。单靠串口文本不能通过。

## 范围

PCI ECAM、BAR 地址范围和设备号都绑定到这台模拟器。尚未验证 OCI 固件分配的地址、DMA 映射、平台中断或公网连接。实验没有测试 XNU 挂载 OCI 系统盘，也没有运行完整 macOS。在 OCI 实例上看到的 Debian PCI 信息只能用于选择模拟配置。

在上级 `a1-darwin` 目录运行 `python3 -B -m unittest -v` 可执行本地用例。有 C 编译器时也会在内存中模拟配置空间和寄存器。它们不访问 PCI 设备，也不替代 ARM64 启动测试。
