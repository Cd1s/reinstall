# OCI A1 · EL1 参数交接测试

这是运行在 UEFI 服务内的 ARM64 实验程序。它不启动 XNU，不退出 Boot Services，不改页表或中断控制器，也不加载外部内核。它检查的是单核入口约定、数据复制、固件串口协议与计数器。通过这些检查不能证明真实内核能接收中断或启动。

## 运行

仅在完成上一版 A1Probe2 且保留 /var/lib/a1-once/report.json 的 A1 测试机运行。将本目录 a1_once.py 下载到 root 私有目录，建议另存为 a1_el1.py。只需这一个文件，内含 EFI 程序。依赖 Linux、Python 3.8+、efibootmgr、util-linux、systemd、可写 efivarfs 和挂在 /boot/efi 的 GPT FAT ESP。

1. 以 root 执行 `python3 -I a1_el1.py check`。若检查失败先停止。Secure Boot 未知时固件有可能拒绝未签名程序。已知开启时脚本会停止，保留原设置。
2. 备份并暂停业务，确认 OCI 串口可交互并记下正常 Linux 启动项。有恢复路径后执行 `python3 -I a1_el1.py reboot`，输入 `REBOOT-EL1` 才会安排重启。SSH 将断开。
3. 如果串口出现 A1 EL1 EFI serial test，说明能看见固件串口标记。正常情况下返回 Debian。重连执行 `cat /var/lib/a1-el1/report.json`，报告留在本机。
4. 若无报告，先用 `systemctl status a1-el1.service --no-pager` 确认状态。确认已重启且服务未运行、报告仍不存在时，在同一启动周期执行 `python3 -I /var/lib/a1-el1/collect.py collect`。再次重启会失去易失变量。

## 恢复

使用 EFI/A1Probe3/probe.efi、单独的 Boot 项和一次性 BootNext，不替换正常引导文件。程序返回 EFI_ABORTED 让 EDK2 尝试原 BootOrder。固件可能拒绝、卡住或停在菜单，自动返回无保证。若停在菜单，选原 Linux 启动项。必要时在 OCI 控制台重置或从备份恢复。不要在没有恢复通道时运行 reboot。

a1-el1.service 在下次启动时尝试移除临时 EFI 文件、启动项、服务文件及链接。若 cleanup 非 done，保留报告，检查 efibootmgr -v，避免盲删。/var/lib/a1-el1 下保留状态、收集程序和报告。不会覆盖上一版目录。

## 结果解释

- 以 EFI 本轮内存图选择 32 MiB 对齐候选地址，在 AllocatePages 成功后才使用 4 个 4 KiB EFI 页。boot_args_fixture_ok 代表以 x0 传入的测试结构及其最小设备树在本地入口校验通过。测试结构用恒等地址，只描述临时内存。allocate_status 和 free_status 为 0x0 表示成功，全 F 表示未尝试。
- counter_us 是 EFI Stall 1000 微秒期间虚拟计数器的增量换算，允许调度延迟。gic_id_field 来自 ID_AA64PFR0_EL1，并未触发中断。
- serial_write_ok 只表示 UEFI Serial I/O 协议报告完整写入，不能证明裸机 UART 或控制台接收成功。xnu_started 固定为 false。

## 构建与测试

Linux + libLLVM-19.so，执行 `python3 build.py` 从 probe.s 和 adt.py 生成 A1Probe.efi，并刷新同目录脚本嵌入的镜像与校验值。执行 `python3 -m unittest -v` 检查主机流程、伪造固件数据、设备树和 PE 结构。测试不重启、不执行 ARM 固件代码。

布局参考 [ARM64 boot_args](https://github.com/apple-oss-distributions/xnu/blob/main/pexpert/pexpert/arm64/boot.h)、[UniXNU QEMU](https://github.com/UniXNU/UniXNU/blob/main/scripts/qemu-entry/make-dt.py)、[EDK2 Serial I/O](https://github.com/tianocore/edk2/blob/master/MdePkg/Include/Protocol/SerialIo.h)。
