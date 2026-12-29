# OCI A1 一次性 UEFI 诊断（实验版）

只验证固件交给 ARM64 应用的 EL、计时器、MPIDR、MMFR0 和内存布局。没有加载 XNU，没有安装任何系统。未在 OCI 或 ARM64 固件中运行过。请优先用备用实例。先确认 OCI 串口可交互，记录原启动项，有可恢复的备份并暂停任务。没有恢复通道时只运行 check。

## 执行

将本目录 a1_once.py 保存到 root 私有目录。只需这一个文件，内含校验过的 EFI 镜像。需要 Python 3.8+、systemd、efibootmgr、util-linux、可写 efivarfs 及挂载于 /boot/efi 的 GPT FAT ESP。脚本不联网。

1. 以 root 执行 `python3 -I a1_once.py check`。只检查，不写入或重启。若停止，请保留提示。Secure Boot 状态未知时固件有可能拒绝未签名镜像。已知开启时会停止，请保持原设置。
2. 准备好后执行 `python3 -I a1_once.py reboot`。在交互提示键入 `REBOOT-A1` 才会修改系统并发起重启。SSH 将断开。不要反复执行。
3. 重连后执行 `cat /var/lib/a1-once/report.json`。如果文件缺失，先看 `systemctl status a1-once.service --no-pager`，若确认已经重启且服务没有运行，可在同一启动周期执行 `python3 -I /var/lib/a1-once/collect.py collect`。不要为了找报告再次重启。

## 工作原理和恢复

- 新建 EFI/A1Probe2/probe.efi，efibootmgr -C 创建独立启动项，仅设置一次 BootNext，检查 BootOrder 未变。不会覆盖 BOOTAA64.EFI 或 GRUB。记录屏幕上的原 Boot 编号。
- 固件程序使用 64 KiB 临时内存获取内存表，读取最大单段 16 KiB 对齐可用区间（起点和字节数，仅快照），并在控制台打印六个十六进制数。它将这六个数写入自定义易失 EFI 变量 A1Probe2，随后返回 EFI_ABORTED，让标准 EDK2 继续原 BootOrder。若看到 Aborted，先观察是否继续引导。日志仅包含本次探测结果，不是固件的完整历史日志。
- 固件可能忽略 BootNext、清掉启动项、拒绝镜像、无法保存变量或停在启动菜单。若停在菜单，使用 OCI 串口 Boot Manager 选择先前正常的 Linux 启动项。若固件卡死，可能需要从 OCI 控制台重置并选择原系统，必要时从备用实例恢复启动卷。自动返回没有保证。
- /etc/systemd/system/a1-once.service 及其 multi-user.target.wants 链接在下次 Linux 启动时负责读取变量、尝试删除临时启动项、EFI 文件和服务。原始脚本、状态与报告留在 /var/lib/a1-once。只有 cleanup 为 done 时才表示脚本完成了清理。否则先核对 efibootmgr -v，不要盲删启动项。无数据不代表不支持 16 KiB。报告不会自动上传。
- TGran16 为 1 或 2 表示具备相应地址转换粒度。EL1 仍需另写启动路径。无法据此认定 macOS 可用。

## 本地复核

`python3 test_once.py` 使用临时目录和模拟固件变量，替换全部外部命令及主机预检。不会重启。用 Linux 上的 libLLVM-19.so 及 Python 运行 `python3 build.py` 可从 probe.s 生成 A1Probe.efi。用 `python3 -c 'import a1_once as a; assert a.IMAGE == open("A1Probe.efi","rb").read()'` 复核。测试不执行 ARM64 机器码。

参考 [EDK2 BootNext 处理](https://github.com/tianocore/edk2/blob/master/MdeModulePkg/Universal/BdsDxe/BdsEntry.c) 和 [Oracle 串口控制台](https://docs.oracle.com/en-us/iaas/Content/Compute/References/serialconsole.htm)。
