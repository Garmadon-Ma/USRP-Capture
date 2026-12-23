USRP 采集   0.2.29
请解压整个文件夹，在 64 位 Windows 中双击 USRP 采集.exe。保留 _internal 目录。
程序优先读取本目录下的 data\USRPStudio_Recovered_1024，其次读取与程序文件夹并列的 USRPStudio_Recovered_1024。压缩包不含实验数据。
设置、设备、采集和数据四个页面分别用于编辑任务、连接硬件、运行与预览、导出 NPY 或 CSV。
计划在 plans 下，默认输出到本程序的 captures 目录。模拟采集无需连接设备。真实收发需要 NI-USRP 驱动和相应网络配置。
双机使用时请重新设置双方一致的连接密钥并保存配置。
源码放在 source 中。使用 Python 3.11 x64 在源码目录运行 python -m pip install -r requirements-build.txt 后，可用 python app.py 启动，或在 PowerShell 7 运行 .\build.ps1 重新打包。
