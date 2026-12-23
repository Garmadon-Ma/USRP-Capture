# USRP 采集

USRP 采集独立版，支持自动任务队列、模拟采集、实时监测与 I/Q 数据导出。

[下载 Windows 64 位程序和源码](https://github.com/Garmadon-Ma/USRP-Capture/releases/download/v0.2.29/USRP-Capture-0.2.29-win64-source.zip) · [共用数据集](https://modelscope.cn/datasets/coastlinemoq/USRP-Studio-Dataset) · [使用说明](README.txt)

## 快速开始

1. 下载 v0.2.29 发布包，完整解压到可写目录，保留 _internal 文件夹。
2. 双击 USRP 采集.exe。运行便携版无需安装 Python。真实硬件收发需要安装 NI-USRP 驱动并设置网口与设备地址。请在获得授权的实验环境内发射。
3. 在「设置」中添加或导入任务，在「采集」中运行队列，在「数据」中预览或导出 I/Q。没有设备时可先试用「模拟采集」。



## 放置数据集

从 [USRP-Studio-Dataset](https://modelscope.cn/datasets/coastlinemoq/USRP-Studio-Dataset) 下载数据包，把解压得到的 data 文件夹放在 EXE 旁边。用源码运行时放在 app.py 旁边。确认路径为：

    data/USRPStudio_Recovered_1024/manifest.json

三款软件可以共用同一份数据。将采集版和识别版的程序文件夹放进完整版目录，与 data 并列。详见[目录示例](使用与数据集放置说明.txt)。

## 从源码启动

在 Windows 64 位、Python 3.11 环境下，从本仓库根目录运行以下 PowerShell 命令。

    py -3.11 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe app.py

仓库根目录对应发布包的 source 目录。开发测试依赖的部分参考样本未随包分发。第三方组件许可见 [licenses](licenses)。

## 相关项目

[USRP Studio](https://github.com/Garmadon-Ma/USRP-Studio) · [USRP 采集](https://github.com/Garmadon-Ma/USRP-Capture) · [USRP 识别](https://github.com/Garmadon-Ma/USRP-Recognition)
